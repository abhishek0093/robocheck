import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from egoreview.models import PredictionFile
from egoreview.reviews import (BlockedEdit, apply_edit, export_rows, from_prediction, load, save_atomic, view,
                               walk_order)

SEED = Path(__file__).resolve().parent.parent / "predictions" / "factory002_worker007_00000.seed-v0.json"
N = 1000  # frames in the synthetic video


def seg(level, start, end, text=None):
    return {"level": level, "start_frame": start, "end_frame": end, "text": text or f"{level} {start}"}


def doc_of(*segments, num_frames=N):
    pred = PredictionFile(video_id="v", model="m", version="1", segments=list(segments))
    return from_prediction(pred, num_frames=num_frames, fps=30.0, file_name="v.m.json")


def by_start(doc, level, start):
    return next(s for s in doc.segments if s.level == level and s.start_frame == start)


def errors(doc):
    return {(s.level, s.start_frame): s.validation_error for s in doc.segments if s.validation_error}


# One cycle [0, 600) with episodes [0, 300) and [300, 600); subtasks inside them.
BASE = [seg("cycle", 0, 600), seg("episode", 0, 300), seg("episode", 300, 600),
        seg("subtask", 0, 100), seg("subtask", 100, 200), seg("subtask", 300, 400), seg("other", 600, 1000)]


# ---------------------------------------------------------------- revision 0 and the rules

def test_revision_zero_is_pending_with_containment_parents_and_no_errors():
    doc = doc_of(*BASE)
    assert doc.revision == 0 and errors(doc) == {}
    assert all(s.review.status == "pending" and s.review.original is not None for s in doc.segments)
    cycle, ep1 = by_start(doc, "cycle", 0), by_start(doc, "episode", 0)
    assert ep1.parent_id == cycle.id
    assert by_start(doc, "subtask", 100).parent_id == ep1.id
    assert by_start(doc, "other", 600).parent_id is None


def test_rule_breakers_are_imported_and_flagged_not_dropped():
    doc = doc_of(seg("episode", 0, 300), seg("episode", 200, 400),  # overlap
                 seg("subtask", 500, 550),                            # outside every episode
                 seg("other", 900, 1200), num_frames=N)               # runs past the end
    assert len(doc.segments) == 4
    errs = errors(doc)
    assert "Overlaps Episode" in errs[("episode", 0)] and "Overlaps Episode" in errs[("episode", 200)]
    assert errs[("subtask", 500)] == "No episode contains this subtask"
    assert errs[("other", 900)] == "Ends past the video end (frame 1,000)"


@pytest.mark.parametrize("frames, ok", [((0, N), True), ((0, N + 1), False)])
def test_ranges_must_end_inside_the_video(frames, ok):
    doc = doc_of(seg("other", *frames))
    assert (errors(doc) == {}) is ok


@pytest.mark.parametrize("bad", [seg("subtask", 10, 10), seg("subtask", -1, 10)])
def test_empty_or_negative_ranges_fail_the_schema(bad):
    with pytest.raises(ValidationError):
        doc_of(bad)


def test_overlap_is_checked_across_the_whole_video_not_per_parent():
    doc = doc_of(seg("cycle", 0, 300), seg("cycle", 300, 600),
                 seg("episode", 0, 300), seg("episode", 250, 600))  # partly in cycle 2, overlaps episode 1
    errs = errors(doc)
    assert "Overlaps Episode" in errs[("episode", 0)]
    assert "Partly overlaps Cycle" in errs[("episode", 250)]


def test_episode_fully_inside_a_cycle_is_reparented_and_parentless_episode_is_allowed():
    doc = doc_of(seg("cycle", 0, 300), seg("episode", 10, 200), seg("episode", 400, 500))
    assert by_start(doc, "episode", 10).parent_id == by_start(doc, "cycle", 0).id
    assert by_start(doc, "episode", 400).parent_id is None and errors(doc) == {}


def test_other_may_not_overlap_a_cycle_or_episode():
    doc = doc_of(seg("episode", 0, 300), seg("other", 250, 400))
    assert "other segments may not overlap" in errors(doc)[("other", 250)]


def test_rejected_segments_are_ignored_by_the_rules():
    doc = doc_of(seg("episode", 0, 300), seg("episode", 0, 300, "duplicate"))
    assert sum(s.validation_error is not None for s in doc.segments) == 2
    dup = next(s for s in doc.segments if s.text == "duplicate")
    doc = apply_edit(doc, {"op": "set_status", "id": dup.id, "status": "rejected"}, "ann")
    assert all(s.validation_error is None for s in doc.segments)


# ---------------------------------------------------------------- edits

def test_approve_records_reviewer_and_does_not_touch_the_input_document():
    doc = doc_of(*BASE)
    sub = by_start(doc, "subtask", 0)
    new = apply_edit(doc, {"op": "set_status", "id": sub.id, "status": "approved"}, "ann")
    s = by_start(new, "subtask", 0)
    assert s.review.status == "approved" and s.review.reviewer == "ann" and s.review.reviewed_at
    assert by_start(doc, "subtask", 0).review.status == "pending"


def test_rejecting_an_episode_is_allowed_and_flags_its_subtasks():
    doc = doc_of(*BASE)
    ep = by_start(doc, "episode", 0)
    new = apply_edit(doc, {"op": "set_status", "id": ep.id, "status": "rejected"}, "ann")
    assert errors(new)[("subtask", 0)] == "No episode contains this subtask"


@pytest.mark.parametrize("start, end, message", [
    (0, 350, "Extend Episode 1.1 first"),                                   # subtask leaves its episode
    (0, 150, "Would overlap Subtask 1.1.2; move that boundary first"),      # runs into its neighbour
    (-5, 100, "Frames must stay between 0 and 1,000"),
    (100, 50, "The end must come after the start"),
])
def test_boundary_edits_that_break_a_rule_are_blocked_with_the_fix(start, end, message):
    doc = doc_of(*BASE)
    sub = by_start(doc, "subtask", 0)
    with pytest.raises(BlockedEdit, match=message):
        apply_edit(doc, {"op": "set_bounds", "id": sub.id, "start_frame": start, "end_frame": end}, "ann")


def test_shrinking_an_episode_past_its_subtask_names_the_subtask():
    doc = doc_of(*BASE)
    ep = by_start(doc, "episode", 0)
    with pytest.raises(BlockedEdit, match="Subtask 1.1.2 would fall outside; move it first"):
        apply_edit(doc, {"op": "set_bounds", "id": ep.id, "start_frame": 0, "end_frame": 150}, "ann")


def test_moving_a_subtask_fully_into_another_episode_reparents_it():
    doc = doc_of(*BASE)
    sub = by_start(doc, "subtask", 100)
    new = apply_edit(doc, {"op": "set_bounds", "id": sub.id, "start_frame": 450, "end_frame": 500}, "ann")
    assert by_start(new, "subtask", 450).parent_id == by_start(new, "episode", 300).id
    assert view(new)["edited"][sub.id] is True


def test_add_creates_a_human_segment_inside_its_parent_or_is_blocked():
    doc = doc_of(*BASE)
    new = apply_edit(doc, {"op": "add", "level": "subtask", "start_frame": 220, "end_frame": 280, "text": ""}, "ann")
    added = by_start(new, "subtask", 220)
    assert added.provenance.model == "human" and added.review.original is None and added.review.status == "pending"
    assert added.parent_id == by_start(new, "episode", 0).id and view(new)["edited"][added.id] is False
    with pytest.raises(BlockedEdit, match="Move it inside an episode first"):
        apply_edit(doc, {"op": "add", "level": "subtask", "start_frame": 650, "end_frame": 700}, "ann")


def test_split_rejects_the_original_and_records_derived_from():
    doc = doc_of(*BASE)
    ep = by_start(doc, "episode", 0)
    new = apply_edit(doc, {"op": "split", "id": ep.id, "at_frame": 100}, "ann")
    original = next(s for s in new.segments if s.id == ep.id)
    pieces = [s for s in new.segments if s.review.derived_from == [ep.id]]
    assert original.review.status == "rejected"
    assert [(p.start_frame, p.end_frame) for p in pieces] == [(0, 100), (100, 300)]
    assert all(p.provenance.model == "human" and p.text == ep.text for p in pieces)
    assert by_start(new, "subtask", 100).parent_id == pieces[1].id  # children follow containment
    assert errors(new) == {}


def test_split_inside_a_child_is_blocked_and_split_at_an_edge_is_refused():
    doc = doc_of(*BASE)
    ep = by_start(doc, "episode", 0)
    with pytest.raises(BlockedEdit, match="Subtask 1.1.1 would fall outside"):
        apply_edit(doc, {"op": "split", "id": ep.id, "at_frame": 50}, "ann")
    with pytest.raises(BlockedEdit, match="inside the segment"):
        apply_edit(doc, {"op": "split", "id": ep.id, "at_frame": 0}, "ann")


def test_splitting_an_already_flagged_segment_is_not_a_new_violation():
    doc = doc_of(seg("subtask", 0, 100))  # no episode: flagged at import
    new = apply_edit(doc, {"op": "split", "id": doc.segments[0].id, "at_frame": 50}, "ann")
    assert len(new.segments) == 3


def test_text_edit_marks_edited_and_reverting_clears_it():
    doc = doc_of(*BASE)
    sub = by_start(doc, "subtask", 0)
    new = apply_edit(doc, {"op": "set_text", "id": sub.id, "text": "Fold the shirt"}, "ann")
    assert view(new)["edited"][sub.id] is True
    back = apply_edit(new, {"op": "set_text", "id": sub.id, "text": sub.text}, "ann")
    assert view(back)["edited"][sub.id] is False


def test_comments_append_and_empty_comments_are_refused():
    doc = doc_of(*BASE)
    sub = by_start(doc, "subtask", 0)
    new = apply_edit(doc, {"op": "comment", "id": sub.id, "text": "Starts when the hand leaves the bag"}, "ann")
    assert [c.author for c in by_start(new, "subtask", 0).review.comments] == ["ann"]
    with pytest.raises(BlockedEdit):
        apply_edit(doc, {"op": "comment", "id": sub.id, "text": "  "}, "ann")


def test_unknown_segment_or_operation_is_refused():
    doc = doc_of(*BASE)
    with pytest.raises(BlockedEdit, match="no longer exists"):
        apply_edit(doc, {"op": "set_status", "id": "nope", "status": "approved"}, "ann")
    with pytest.raises(BlockedEdit, match="Unknown edit"):
        apply_edit(doc, {"op": "merge", "id": doc.segments[0].id}, "ann")


# ---------------------------------------------------------------- walk, counts, export

def test_guided_walk_visits_subtasks_then_the_episode_close_out_in_time_order():
    doc = doc_of(*BASE)
    ids = lambda pairs: [by_start(doc, lvl, start).id for lvl, start in pairs]  # noqa: E731
    assert walk_order(doc, "subtask") == ids([("subtask", 0), ("subtask", 100), ("episode", 0),
                                              ("subtask", 300), ("episode", 300), ("other", 600)])
    assert walk_order(doc, "episode") == ids([("episode", 0), ("episode", 300), ("other", 600)])
    assert walk_order(doc, "cycle") == ids([("cycle", 0), ("other", 600)])


def test_walk_skips_rejected_and_view_counts_decisions():
    doc = doc_of(*BASE)
    sub = by_start(doc, "subtask", 0)
    doc = apply_edit(doc, {"op": "set_status", "id": sub.id, "status": "rejected"}, "ann")
    v = view(doc)
    assert sub.id not in v["walk"]["subtask"]
    assert v["counts"]["subtask"] == [1, 3]
    assert v["children"][by_start(doc, "episode", 0).id] == [1, 2]
    assert v["first_pending"] == by_start(doc, "subtask", 100).id
    assert v["labels"][by_start(doc, "subtask", 100).id] == "1.1.2"


def test_export_takes_approved_subtasks_under_approved_episodes_and_counts_the_rest():
    doc = doc_of(*BASE)
    for start in (0, 100, 300):
        doc = apply_edit(doc, {"op": "set_status", "id": by_start(doc, "subtask", start).id, "status": "approved"}, "a")
    doc = apply_edit(doc, {"op": "set_status", "id": by_start(doc, "episode", 0).id, "status": "approved"}, "a")
    rows, skipped = export_rows(doc)
    assert [(r["start_frame"], r["end_frame"]) for r in rows] == [(0, 100), (100, 200)]
    assert rows[1]["start_s"] == pytest.approx(100 / 30) and rows[0]["episode_task"] == "episode 0"
    assert rows[0]["cycle_id"] == by_start(doc, "cycle", 0).id and rows[0]["edited"] is False
    assert skipped == {"flagged": [], "skipped_parent": [by_start(doc, "subtask", 300).id]}


def test_export_skips_flagged_subtasks():
    doc = doc_of(seg("episode", 0, 300), seg("episode", 300, 600), seg("subtask", 250, 350))
    sub = by_start(doc, "subtask", 250)
    doc = apply_edit(doc, {"op": "set_status", "id": sub.id, "status": "approved"}, "a")
    rows, skipped = export_rows(doc)
    assert rows == [] and skipped["flagged"] == [sub.id]


# ---------------------------------------------------------------- files

def test_save_is_atomic_and_round_trips(tmp_path):
    doc = doc_of(*BASE)
    path = tmp_path / "reviews" / "v.json"
    save_atomic(doc, path)
    assert load(path) == doc and not path.with_name("v.json.tmp").exists()


def test_damaged_files_raise_instead_of_loading(tmp_path):
    bad_json, bad_schema = tmp_path / "a.json", tmp_path / "b.json"
    bad_json.write_text("<<<<<<< HEAD\n{")
    bad_schema.write_text(json.dumps({"video": {"video_id": "v"}, "segments": []}))
    with pytest.raises(ValueError):
        load(bad_json)
    with pytest.raises(ValidationError):
        load(bad_schema)


def test_demo_seed_has_the_required_shape_and_no_rule_breaks():
    pred = PredictionFile.model_validate(json.loads(SEED.read_text()))
    doc = from_prediction(pred, num_frames=35999, fps=30.0, file_name=SEED.name)
    assert errors(doc) == {}
    cycles = [s for s in doc.segments if s.level == "cycle"]
    assert 5 <= len(cycles) <= 6
    for c in cycles:
        episodes = [s for s in doc.segments if s.parent_id == c.id]
        assert 3 <= len(episodes) <= 4
        for e in episodes:
            assert 5 <= sum(s.parent_id == e.id for s in doc.segments) <= 6
