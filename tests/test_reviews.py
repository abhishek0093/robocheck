import json
import os
import threading

import pytest
from pydantic import ValidationError

from types import SimpleNamespace

from robocheck import cli, reviews
from robocheck.models import PredictionFile
from robocheck.reviews import (BlockedEdit, LoadError, apply_edit, covered, export_rows, from_prediction, load,
                               read_model, save_atomic, view, walk_order)

N = 1000  # frames in the synthetic video


def seg(level, start, end, text=None, **extra):
    return {"level": level, "start_frame": start, "end_frame": end, "text": text or f"{level} {start}", **extra}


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
        apply_edit(doc, {"op": "explode", "id": doc.segments[0].id}, "ann")


# ---------------------------------------------------------------- walk, counts, export

def test_guided_walk_visits_subtasks_then_the_episode_close_out_in_time_order():
    doc = doc_of(*BASE)
    ids = lambda pairs: [by_start(doc, lvl, start).id for lvl, start in pairs]  # noqa: E731
    assert walk_order(doc, "subtask") == ids([("subtask", 0), ("subtask", 100), ("episode", 0),
                                              ("subtask", 300), ("episode", 300), ("other", 600)])
    assert walk_order(doc, "episode") == ids([("episode", 0), ("episode", 300), ("other", 600)])
    assert walk_order(doc, "cycle") == ids([("cycle", 0), ("other", 600)])


def test_walk_keeps_an_uncovered_rejected_subtask_and_view_counts_decisions():
    doc = doc_of(*BASE)
    sub = by_start(doc, "subtask", 0)
    doc = apply_edit(doc, {"op": "set_status", "id": sub.id, "status": "rejected"}, "ann")
    v = view(doc)
    assert v["walk"]["subtask"][0] == sub.id and v["covered"] == []
    assert v["counts"]["subtask"] == [1, 3]
    assert v["children"][by_start(doc, "episode", 0).id] == [1, 2]
    assert v["first_pending"] == by_start(doc, "subtask", 100).id
    assert v["labels"][by_start(doc, "subtask", 100).id] == "1.1.2"


def test_export_takes_approved_subtasks_under_approved_episodes_and_counts_the_rest():
    doc = doc_of(*BASE)
    for start in (0, 100, 300):
        doc = apply_edit(doc, {"op": "set_status", "id": by_start(doc, "subtask", start).id, "status": "approved"}, "a")
    # Deciding their last subtask approved both episodes; the second goes back to pending, so its subtask is skipped.
    doc = apply_edit(doc, {"op": "set_status", "id": by_start(doc, "episode", 300).id, "status": "pending"}, "a")
    rows, skipped = export_rows(doc)
    assert [(r["start_frame"], r["end_frame"]) for r in rows] == [(0, 100), (100, 200)]
    assert rows[1]["start_s"] == pytest.approx(100 / 30) and rows[0]["episode_task"] == "episode 0"
    assert rows[0]["cycle_id"] == by_start(doc, "cycle", 0).id and rows[0]["edited"] is False
    assert skipped == {"flagged": [], "skipped_parent": [by_start(doc, "subtask", 300).id], "idle": []}


def test_export_skips_flagged_subtasks():
    doc = doc_of(seg("episode", 0, 300), seg("episode", 300, 600), seg("subtask", 250, 350))
    sub = by_start(doc, "subtask", 250)
    doc = apply_edit(doc, {"op": "set_status", "id": sub.id, "status": "approved"}, "a")
    rows, skipped = export_rows(doc)
    assert rows == [] and skipped["flagged"] == [sub.id]


# ---------------------------------------------------------------- reversible decisions (2026-10-10 plan)

def edit(doc, op, seg_id=None, user="ann", **fields):
    return apply_edit(doc, {"op": op, **({"id": seg_id} if seg_id else {}), **fields}, user)


def test_status_goes_back_to_pending_from_approved_and_rejected_and_records_who():
    doc = doc_of(*BASE)
    sub = by_start(doc, "subtask", 0)
    doc = edit(doc, "set_status", sub.id, status="approved")
    doc = edit(doc, "set_status", sub.id, user="bo", status="pending")
    assert by_start(doc, "subtask", 0).review.status == "pending" and by_start(doc, "subtask", 0).review.reviewer == "bo"
    doc = edit(doc, "set_status", sub.id, status="rejected")
    doc = edit(doc, "set_status", sub.id, status="pending")
    assert by_start(doc, "subtask", 0).review.status == "pending"


def test_rejected_segment_can_be_cropped_then_restored_but_not_restored_over_a_live_one():
    doc = doc_of(*BASE)
    old = by_start(doc, "subtask", 0)
    doc = edit(doc, "set_status", old.id, status="rejected")
    doc = edit(doc, "add", level="subtask", start_frame=0, end_frame=60, text="redrawn")  # live, over the rejected one
    for status in ("approved", "pending"):
        with pytest.raises(BlockedEdit, match=r"^Would cover Subtask 1\.1\.1 \(frames 0 to 59\); crop this one to one side of it first$"):
            edit(doc, "set_status", old.id, status=status)
    doc = edit(doc, "set_bounds", old.id, start_frame=60, end_frame=100)  # reshaping a rejected one is free
    doc = edit(doc, "set_status", old.id, status="approved")
    assert errors(doc) == {} and next(s for s in doc.segments if s.id == old.id).review.status == "approved"


def test_restore_names_the_live_segment_the_new_flag_lands_on_with_its_frames():
    doc = doc_of(seg("cycle", 0, 600), seg("episode", 0, 300), seg("episode", 300, 500))
    cycle, ep2 = by_start(doc, "cycle", 0), by_start(doc, "episode", 300)
    doc = edit(doc, "set_status", cycle.id, status="rejected")
    doc = edit(doc, "set_bounds", ep2.id, start_frame=300, end_frame=700)  # allowed: no live cycle now
    with pytest.raises(BlockedEdit, match=r"^Would overlap Episode \S+ \(frames 300 to 699\); crop this one first$"):
        edit(doc, "set_status", cycle.id, status="approved")

    doc = doc_of(seg("episode", 0, 300), seg("episode", 300, 600), seg("other", 600, 1000))
    ep2, other = by_start(doc, "episode", 300), by_start(doc, "other", 600)
    doc = edit(doc, "set_status", ep2.id, status="rejected")
    doc = edit(doc, "set_bounds", other.id, start_frame=500, end_frame=1000)
    with pytest.raises(BlockedEdit, match=r"^Would overlap Other 1 \(frames 500 to 999\); crop this one first$"):
        edit(doc, "set_status", ep2.id, status="approved")


def test_restoring_an_other_into_a_live_cycle_names_the_cycle():
    doc = doc_of(seg("cycle", 0, 600), seg("other", 700, 800))
    other = by_start(doc, "other", 700)
    doc = edit(doc, "set_status", other.id, status="rejected")
    doc = edit(doc, "set_bounds", other.id, start_frame=100, end_frame=200)  # inside the cycle: free while rejected
    with pytest.raises(BlockedEdit, match=r"^Would overlap Cycle 1 \(frames 0 to 599\); crop this one first$"):
        edit(doc, "set_status", other.id, status="approved")


# Each message names a fix that [ (start at the frame on screen) and ] (end after it) can follow literally.
@pytest.mark.parametrize("start, end, message, fix", [
    (150, 250, r"Would overlap Subtask \S+, which starts at frame 200; this one's last frame must be 199 or earlier "
               r"\(\] on frame 199\)", (150, 199 + 1)),
    (250, 350, r"Would overlap Subtask \S+, whose last frame is 299; start this one at frame 300 or later "
               r"\(\[ on frame 300\)", (300, 350)),
    (150, 350, r"Would cover Subtask \S+ \(frames 200 to 299\); crop this one to one side of it first", (150, 200)),
    (220, 280, r"Sits inside Subtask \S+ \(frames 200 to 299\); move this one outside it first", None),
])
def test_same_level_restore_messages_name_the_side_and_a_frame_to_follow(start, end, message, fix):
    doc = doc_of(seg("episode", 0, 600), seg("subtask", 200, 300, "neighbour"), seg("subtask", start, end, "target"))
    target = next(s for s in doc.segments if s.text == "target")
    doc = edit(doc, "set_status", target.id, status="rejected")  # rejecting is never blocked
    with pytest.raises(BlockedEdit, match="^" + message + "$"):
        edit(doc, "set_status", target.id, status="approved")
    if fix:
        doc = edit(doc, "set_bounds", target.id, start_frame=fix[0], end_frame=fix[1])
        assert next(s for s in edit(doc, "set_status", target.id, status="approved").segments
                    if s.id == target.id).review.status == "approved"


def test_restoring_a_split_original_points_to_its_pieces():
    doc = doc_of(*BASE)
    sub = by_start(doc, "subtask", 0)
    doc = edit(doc, "split", sub.id, at_frame=50)
    with pytest.raises(BlockedEdit, match=r"^Split into Subtask 1\.1\.\d and 1\.1\.\d; reject both first \(or ⌘Z the split\)$"):
        edit(doc, "set_status", sub.id, status="approved")
    left = next(s for s in doc.segments if s.review.derived_from and s.start_frame == 0)
    doc = edit(doc, "set_status", left.id, status="rejected")
    with pytest.raises(BlockedEdit, match=r"^Split into Subtask 1\.1\.\d; reject it first \(or ⌘Z the split\)$"):
        edit(doc, "set_status", sub.id, status="approved")


def test_restore_reports_a_same_level_overlap_before_a_missing_parent():
    doc = doc_of(seg("subtask", 0, 100), seg("subtask", 50, 150, "target"))  # no episode at all
    target = next(s for s in doc.segments if s.text == "target")
    doc = edit(doc, "set_status", target.id, status="rejected")
    with pytest.raises(BlockedEdit, match=r"^Would overlap Subtask \S+, whose last frame is 99"):
        edit(doc, "set_status", target.id, status="approved")


def test_restore_without_a_live_episode_names_the_right_fix():
    doc = doc_of(*BASE)
    sub, ep = by_start(doc, "subtask", 0), by_start(doc, "episode", 0)
    doc = edit(doc, "set_status", sub.id, status="rejected")
    doc = edit(doc, "set_status", ep.id, status="rejected")
    with pytest.raises(BlockedEdit, match=r"^Restore Episode 1\.1 first \(Esc selects it\)$"):
        edit(doc, "set_status", sub.id, status="approved")
    cropped = edit(doc, "set_bounds", sub.id, start_frame=610, end_frame=650)  # outside its rejected episode
    with pytest.raises(BlockedEdit, match="^Move it inside an episode first$"):
        edit(cropped, "set_status", sub.id, status="approved")
    lone = doc_of(seg("subtask", 0, 100))
    lone = edit(lone, "set_status", lone.segments[0].id, status="rejected")
    with pytest.raises(BlockedEdit, match="^Move it inside an episode first$"):
        edit(lone, "set_status", lone.segments[0].id, status="pending")


def test_a_covered_rejected_parent_is_not_offered_as_the_fix():
    doc = doc_of(seg("episode", 0, 300), seg("subtask", 0, 100))
    ep, sub = by_start(doc, "episode", 0), by_start(doc, "subtask", 0)
    doc = edit(doc, "set_status", sub.id, status="rejected")
    doc = edit(doc, "set_status", ep.id, status="rejected")
    doc = edit(doc, "add", level="episode", start_frame=200, end_frame=300, text="redrawn")  # covers the old episode
    assert ep.id in covered(doc)
    with pytest.raises(BlockedEdit, match="^Move it inside an episode first$"):
        edit(doc, "set_status", sub.id, status="approved")


def test_restore_ignores_the_video_end_but_reshaping_past_it_stays_blocked():
    doc = doc_of(seg("other", 900, 1200))  # imported past the end, then rejected: restoring keeps the flag
    other = doc.segments[0]
    doc = edit(doc, "set_status", other.id, status="rejected")
    doc = edit(doc, "set_status", other.id, status="approved")
    assert doc.segments[0].validation_error == "Ends past the video end (frame 1,000)"
    inside = doc_of(seg("other", 900, 1000))
    inside = edit(inside, "set_status", inside.segments[0].id, status="rejected")
    with pytest.raises(BlockedEdit, match="Frames must stay between 0 and 1,000"):
        edit(inside, "set_bounds", inside.segments[0].id, start_frame=900, end_frame=1100)
    # Already past the end: moving only its start is blocked too; pulling the end inside fixes it.
    with pytest.raises(BlockedEdit, match="Frames must stay between 0 and 1,000"):
        edit(doc, "set_bounds", other.id, start_frame=950, end_frame=1200)
    fixed = edit(doc, "set_bounds", other.id, start_frame=900, end_frame=1000)
    assert fixed.segments[0].validation_error is None


def test_rejecting_an_episode_with_approved_subtasks_is_never_blocked():
    doc = doc_of(*BASE)
    doc = edit(doc, "set_status", by_start(doc, "subtask", 0).id, status="approved")
    doc = edit(doc, "set_status", by_start(doc, "episode", 0).id, status="rejected")
    assert errors(doc)[("subtask", 0)] == "No episode contains this subtask"


def test_split_on_a_rejected_segment_points_to_cropping():
    doc = doc_of(*BASE)
    sub = by_start(doc, "subtask", 0)
    doc = edit(doc, "set_status", sub.id, status="rejected")
    with pytest.raises(BlockedEdit, match=r"^Crop it with \[ and \] instead, then approve it; "
                                          r"to keep two parts, approve one and add the other with \+$"):
        edit(doc, "split", sub.id, at_frame=50)


def test_rejected_segments_move_to_the_live_episode_that_contains_them_and_renumber_it():
    doc = doc_of(*BASE)
    sub, ep1, ep2 = by_start(doc, "subtask", 0), by_start(doc, "episode", 0), by_start(doc, "episode", 300)
    doc = edit(doc, "set_status", sub.id, status="rejected")
    moved = edit(doc, "set_bounds", sub.id, start_frame=450, end_frame=500)
    assert next(s for s in moved.segments if s.id == sub.id).parent_id == ep2.id
    v = view(moved)
    assert v["labels"][sub.id] == "1.2.2" and v["children"][ep2.id] == [1, 2]
    inside = edit(doc, "set_bounds", sub.id, start_frame=20, end_frame=80)  # its rejected parent still holds it
    doc_r = edit(inside, "set_status", ep1.id, status="rejected")
    assert next(s for s in doc_r.segments if s.id == sub.id).parent_id == ep1.id


def test_a_rejected_segment_cropped_out_of_its_episode_loses_that_parent_and_its_count():
    doc = doc_of(*BASE)
    sub, ep1 = by_start(doc, "subtask", 0), by_start(doc, "episode", 0)
    doc = edit(doc, "set_status", sub.id, status="rejected")
    assert view(doc)["children"][ep1.id] == [1, 2]
    for start, end in ((250, 350), (610, 650)):  # half out of the episode, then out of every episode
        out = edit(doc, "set_bounds", sub.id, start_frame=start, end_frame=end)
        assert next(s for s in out.segments if s.id == sub.id).parent_id is None
        assert view(out)["children"][ep1.id] == [0, 1]


def test_covered_means_a_live_overlap_a_split_original_or_a_reviewer_added_segment():
    doc = doc_of(*BASE)
    a, b = by_start(doc, "subtask", 0), by_start(doc, "subtask", 100)
    doc = edit(doc, "set_status", a.id, status="rejected")
    doc = edit(doc, "set_status", b.id, status="rejected")
    doc = edit(doc, "add", level="subtask", start_frame=120, end_frame=150)  # a 1 s live subtask inside b
    assert covered(doc) == {b.id}
    split = edit(doc_of(*BASE), "split", by_start(doc_of(*BASE), "subtask", 0).id, at_frame=50)
    pieces = [s for s in split.segments if s.review.derived_from]
    original = next(s for s in split.segments if s.review.status == "rejected")
    assert covered(split) == {original.id}
    for piece in pieces:  # rejecting a reviewer-added segment is how it is deleted: out of the way too
        split = edit(split, "set_status", piece.id, status="rejected")
    assert covered(split) == {original.id} | {p.id for p in pieces}
    assert not any(p.id in walk_order(split, "subtask") for p in pieces)


def test_touching_is_not_covering_and_a_model_named_human_is_still_a_model():
    doc = doc_of(seg("episode", 0, 300), seg("subtask", 0, 100), seg("subtask", 100, 200))
    first = by_start(doc, "subtask", 0)
    doc = edit(doc, "set_status", first.id, status="rejected")
    assert covered(doc) == set() and first.id in walk_order(doc, "subtask")
    pred = PredictionFile(video_id="v", model="human", version="1",
                          segments=[seg("episode", 0, 300), seg("subtask", 0, 100)])
    human_model = from_prediction(pred, num_frames=N, fps=30.0, file_name="v.human.json")
    s = by_start(human_model, "subtask", 0)
    human_model = edit(human_model, "set_status", s.id, status="rejected")
    assert covered(human_model) == set()  # review.original marks reviewer-added segments, not the model name


def test_walk_places_uncovered_rejected_segments_where_the_outline_shows_them():
    doc = doc_of(seg("cycle", 0, 600), seg("episode", 0, 300), seg("subtask", 0, 100), seg("subtask", 100, 200),
                 seg("subtask", 120, 180, "second take"), seg("episode", 300, 600), seg("other", 700, 800),
                 seg("subtask", 900, 950, "lone"), seg("cycle", 600, 650, "short cycle"))
    s0, s100, take = by_start(doc, "subtask", 0), by_start(doc, "subtask", 100), by_start(doc, "subtask", 120)
    ep1, ep2, other = by_start(doc, "episode", 0), by_start(doc, "episode", 300), by_start(doc, "other", 700)
    lone, cyc2 = by_start(doc, "subtask", 900), by_start(doc, "cycle", 600)
    for x in (s100, take, other, lone, ep2, cyc2):
        doc = edit(doc, "set_status", x.id, status="rejected")
    walk = walk_order(doc, "subtask")
    # s100 and take overlap each other but nothing live: both stay, in time order, in episode 1's unit
    assert walk[:4] == [s0.id, s100.id, take.id, ep1.id]
    assert other.id in walk and lone.id in walk and walk.index(other.id) < walk.index(lone.id)
    assert ep2.id not in walk  # a rejected episode has no close-out row
    assert walk_order(doc, "episode") == [ep1.id, ep2.id, other.id]
    assert walk_order(doc, "cycle") == [by_start(doc, "cycle", 0).id, cyc2.id, other.id]
    split = edit(doc, "split", s0.id, at_frame=50)
    assert s0.id not in walk_order(split, "subtask")  # the split original is covered


def test_add_can_create_an_approved_idle_subtask_or_other_and_refuses_bad_input():
    doc = doc_of(seg("cycle", 0, 600), seg("episode", 0, 300))
    new = edit(doc, "add", level="subtask", start_frame=220, end_frame=280, text="Idle", idle=True, status="approved")
    idle = by_start(new, "subtask", 220)
    assert idle.idle and idle.review.status == "approved" and idle.review.reviewer == "ann"
    assert idle.parent_id == by_start(new, "episode", 0).id and errors(new) == {}
    other = by_start(edit(doc, "add", level="other", start_frame=700, end_frame=760, idle=True, status="approved"),
                     "other", 700)
    assert other.idle and other.review.status == "approved" and other.text == "Idle"  # empty text becomes "Idle"
    assert by_start(edit(doc, "add", level="subtask", start_frame=220, end_frame=280, status="pending"),
                    "subtask", 220).review.status == "pending"
    for level in ("cycle", "episode"):
        with pytest.raises(BlockedEdit, match="^Idle can only mark a subtask or an other segment$"):
            edit(doc, "add", level=level, start_frame=620, end_frame=680, idle=True)
    with pytest.raises(BlockedEdit, match=r"^Unknown status 'rejected'; use pending or approved$"):
        edit(doc, "add", level="subtask", start_frame=220, end_frame=280, status="rejected")
    with pytest.raises(BlockedEdit, match=r"^Unknown status 'maybe'; use pending, approved or rejected$"):
        edit(doc, "set_status", by_start(doc, "episode", 0).id, status="maybe")


@pytest.mark.parametrize("fields, message", [
    ({"start_frame": True, "end_frame": 280}, "Malformed edit: start_frame must be a whole frame number"),
    ({"start_frame": 220.0, "end_frame": 280}, "Malformed edit: start_frame must be a whole frame number"),
    ({"start_frame": 220, "end_frame": 1.9}, "Malformed edit: end_frame must be a whole frame number"),
    ({"start_frame": "220", "end_frame": 280}, "Malformed edit: start_frame must be a whole frame number"),
    ({"start_frame": 220}, "Malformed edit: end_frame is missing"),
    ({"start_frame": 220, "end_frame": 280, "idle": "false"}, "idle must be true or false"),
    ({"start_frame": 220, "end_frame": 280, "text": 5}, "Malformed edit: text must be text"),
])
def test_edit_fields_are_type_checked_and_named(fields, message):
    doc = doc_of(seg("episode", 0, 300))
    with pytest.raises(BlockedEdit, match="^" + message + "$"):
        apply_edit(doc, {"op": "add", "level": "subtask", **fields}, "ann")
    with pytest.raises(BlockedEdit, match="^That segment no longer exists; reload the video$"):
        apply_edit(doc, {"op": "set_status", "id": ["e001"], "status": "approved"}, "ann")
    with pytest.raises(BlockedEdit, match="^Malformed edit: status is missing$"):
        apply_edit(doc, {"op": "set_status", "id": doc.segments[0].id}, "ann")


def test_no_op_edits_change_nothing_and_edits_to_decided_segments_record_the_editor():
    doc = doc_of(*BASE)
    sub, other = by_start(doc, "subtask", 0), by_start(doc, "subtask", 100)
    approved = edit(doc, "set_status", sub.id, user="ann", status="approved")
    for op, fields in (("set_status", {"status": "approved"}), ("set_text", {"text": sub.text}),
                       ("set_bounds", {"start_frame": 0, "end_frame": 100})):
        assert edit(approved, op, sub.id, user="bo", **fields) == approved  # nothing changed, no reviewer rewrite
    moved = by_start(edit(approved, "set_bounds", sub.id, user="bo", start_frame=0, end_frame=90), "subtask", 0)
    assert moved.review.status == "approved" and moved.review.reviewer == "bo"
    renamed = next(s for s in edit(approved, "set_text", sub.id, user="bo", text="Grab a bag").segments if s.id == sub.id)
    assert renamed.review.reviewer == "bo"
    pending = next(s for s in edit(doc, "set_text", other.id, user="bo", text="x").segments if s.id == other.id)
    assert pending.review.reviewer is None


def test_idle_on_a_cycle_or_episode_fails_to_load_and_predictions_ignore_idle(tmp_path):
    doc = doc_of(*BASE)
    path = tmp_path / "v.json"
    save_atomic(doc, path)
    clean = path.read_text()
    for level, article in (("cycle", "a"), ("episode", "an")):
        data = json.loads(clean)
        bad = next(s for s in data["segments"] if s["level"] == level)
        bad["idle"] = True
        path.write_text(json.dumps(data))
        with pytest.raises(LoadError, match=f"^segment {bad['id']}: idle can only mark a subtask or an other segment, "
                                            f"not {article} {level}$"):
            load(path)
    pred = PredictionFile.model_validate({"video_id": "v", "model": "m", "version": "1",
                                          "segments": [seg("episode", 0, 300, idle=True), seg("subtask", 0, 100, idle=True)]})
    assert not any(s.idle for s in from_prediction(pred, num_frames=N, fps=30.0, file_name="v.m.json").segments)


def test_idle_survives_split_and_old_files_without_it_load(tmp_path):
    doc = doc_of(seg("episode", 0, 300))
    doc = edit(doc, "add", level="subtask", start_frame=0, end_frame=100, idle=True, status="approved")
    sub = by_start(doc, "subtask", 0)
    split = edit(doc, "split", sub.id, at_frame=50)
    assert [s.idle for s in split.segments if s.review.derived_from] == [True, True]
    path = tmp_path / "v.json"
    save_atomic(doc_of(*BASE), path)
    data = json.loads(path.read_text())
    for s in data["segments"]:
        s.pop("idle")
    path.write_text(json.dumps(data))
    assert not any(s.idle for s in load(path).segments)


def test_export_counts_approved_idle_subtasks_as_idle_before_any_other_reason(tmp_path, monkeypatch, capsys):
    doc = doc_of(seg("episode", 0, 300), seg("episode", 300, 600), seg("subtask", 0, 100),
                 seg("subtask", 100, 200, "pause"), seg("subtask", 250, 350, "flagged pause"),
                 seg("subtask", 400, 450, "pause under pending"))
    for s in doc.segments:  # as a saved reviews file would hold them
        s.idle = s.text != "subtask 0" and s.level == "subtask"
    for s in list(doc.segments):
        if s.level == "subtask" or s.start_frame == 0:
            doc = edit(doc, "set_status", s.id, status="approved")
    rows, skipped = export_rows(doc)
    assert [r["start_frame"] for r in rows] == [0]
    assert skipped["idle"] == [by_start(doc, "subtask", st).id for st in (100, 250, 400)]
    assert skipped["flagged"] == [] and skipped["skipped_parent"] == []
    reviews_dir = tmp_path / "reviews"
    save_atomic(doc, reviews_dir / "v.json")
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    assert cli.cmd_export(SimpleNamespace(task=None, video_ids=[], verbose=False, root=tmp_path)) == 0
    assert "0 with validation errors, 3 idle" in capsys.readouterr().out


def test_export_reports_a_bad_file_writes_the_others_and_fails(tmp_path, monkeypatch, capsys):
    reviews_dir = tmp_path / "reviews"
    save_atomic(doc_of(*BASE), reviews_dir / "v.json")
    (reviews_dir / "w.json").write_text("{")
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    assert cli.cmd_export(SimpleNamespace(task=None, video_ids=[], verbose=False, root=tmp_path)) == 1
    out = capsys.readouterr().out
    assert "w.json: FAILED, can't be read: not valid JSON at line 1, column 2" in out
    assert (tmp_path / "exports" / "v.jsonl").exists()
    assert cli.cmd_export(SimpleNamespace(task=None, video_ids=["gone", "v"], verbose=False, root=tmp_path)) == 1
    out = capsys.readouterr().out
    assert "gone.json: FAILED, not found; review and save that video first" in out and "v: " in out


def test_export_refuses_a_review_saved_for_other_timing_than_its_episode_record(tmp_path, monkeypatch, capsys):
    """Regression (review 2026-12-18): after make frames corrected a typed count, export still wrote rows past the end."""
    save_atomic(doc_of(*BASE), tmp_path / "reviews" / "v.json")
    record = tmp_path / "episodes" / "v.json"
    record.parent.mkdir()
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    good = {"file": "videos/v.mp4", "start_frame": 0, "num_frames": N, "fps": 30.0}
    for written, fault in ((json.dumps({**good, "num_frames": N - 5}),
                            f"reviews/v.json was saved for {N} frames at 30.0 fps, but its episode record now says "
                            f"{N - 5} frames at 30.0 fps; run make frames to check the episode and fix whichever file "
                            "is wrong"),
                           ("{", "episodes/v.json is not a valid episode record: not valid JSON")):
        record.write_text(written)
        assert cli.cmd_export(SimpleNamespace(task=None, video_ids=[], verbose=False, root=tmp_path)) == 1
        assert f"v.json: FAILED, {fault}" in capsys.readouterr().out
        assert not (tmp_path / "exports" / "v.jsonl").exists()
    record.write_text(json.dumps({**good, "fps": 30}))  # the same timing, written as an int, still matches
    assert cli.cmd_export(SimpleNamespace(task=None, video_ids=[], verbose=False, root=tmp_path)) == 0
    assert (tmp_path / "exports" / "v.jsonl").exists()


def test_export_root_reads_and_writes_inside_that_data_folder(tmp_path, monkeypatch, capsys):
    data = tmp_path / "examples"
    save_atomic(doc_of(*BASE), data / "reviews" / "v.json")
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    assert cli.cmd_export(SimpleNamespace(task=None, video_ids=[], verbose=False, root=data)) == 0
    assert (data / "exports" / "v.jsonl").exists() and not (tmp_path / "exports").exists()
    assert "-> examples/exports/v.jsonl" in capsys.readouterr().out


# ---------------------------------------------------------------- files

def test_save_is_atomic_and_round_trips(tmp_path):
    doc = doc_of(*BASE)
    path = tmp_path / "reviews" / "v.json"
    save_atomic(doc, path)
    assert load(path) == doc and [p.name for p in path.parent.iterdir()] == ["v.json"]  # no temp file left


def test_two_writers_of_one_reviews_file_never_share_a_temp_file(tmp_path, monkeypatch):
    """Regression (pre-publish review C1): save_atomic wrote one fixed "<name>.tmp", so a second writer replaced the
    first one's temp file and the first rename failed. The first save pauses just before its rename while a second
    save runs to the end; the first must still finish, and its document is the one left."""
    path = tmp_path / "reviews" / "v.json"
    first, second = doc_of(*BASE), doc_of(*BASE)
    first.saved_by, second.saved_by = "ann", "bo"
    real_replace, paused, resume = os.replace, threading.Event(), threading.Event()

    def replace(src, dst):
        if threading.current_thread().name == "first":
            paused.set()
            resume.wait(5)
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    failures = []

    def save_first():
        try:
            save_atomic(first, path)
        except Exception as err:
            failures.append(err)

    writer = threading.Thread(target=save_first, name="first")
    writer.start()
    assert paused.wait(5)
    save_atomic(second, path)
    resume.set()
    writer.join(5)
    assert failures == []
    assert load(path).saved_by == "ann"
    assert [p.name for p in path.parent.iterdir()] == ["v.json"]


def test_damaged_files_raise_a_load_error_that_says_where_and_why(tmp_path):
    bad_json, bad_schema, bad_pred = tmp_path / "a.json", tmp_path / "b.json", tmp_path / "c.json"
    bad_json.write_text("<<<<<<< HEAD\n{")
    bad_schema.write_text(json.dumps({"video": {"video_id": "v"}, "segments": []}))
    bad_pred.write_text(json.dumps({"video_id": "v", "model": "m", "version": "1",
                                    "segments": [seg("episode", 0, 300), {"level": "subtask", "start_frame": 0}]}))
    with pytest.raises(LoadError, match="^not valid JSON at line 1, column 1$"):
        load(bad_json)
    with pytest.raises(LoadError, match=r"^video\.fps: Field required \(and 1 more\)$"):
        load(bad_schema)
    with pytest.raises(LoadError, match="^segment 2, end_frame: Field required"):
        read_model(bad_pred, PredictionFile)


# ---------------------------------------------------------------- insert, merge, delete and push (plan 2026-10-11)

def sub_at(doc, start):
    return by_start(doc, "subtask", start)


def labels_of(doc):
    labels = view(doc)["labels"]
    return {(s.start_frame, s.end_frame): labels[s.id] for s in doc.segments if s.level == "subtask"}


def test_add_with_trim_takes_only_the_frames_it_covers_from_its_neighbours():
    """The New subtask panel (plan 2026-10-11 #1): one edit adds the step and trims the live siblings it overlaps."""
    doc = doc_of(*BASE)  # Episode 1.1 [0, 300): subtasks 0-100 and 100-200, then a gap to 300
    a, b = sub_at(doc, 0), sub_at(doc, 100)
    placed = edit(doc, "add", level="subtask", text="Fold", start_frame=70, end_frame=130, trim=True)
    new = sub_at(placed, 70)
    assert (new.end_frame, new.text, new.review.status, new.review.original) == (130, "Fold", "pending", None)
    assert next(s for s in placed.segments if s.id == a.id).end_frame == 70  # its tail
    assert next(s for s in placed.segments if s.id == b.id).start_frame == 130  # its head
    assert labels_of(placed)[(70, 130)] == "1.1.2" and labels_of(placed)[(130, 200)] == "1.1.3" and errors(placed) == {}
    into_gap = edit(doc, "add", level="subtask", text="", start_frame=180, end_frame=250, trim=True)
    assert next(s for s in into_gap.segments if s.id == b.id).end_frame == 180  # only what it covers
    inside = edit(doc, "add", level="subtask", text="", start_frame=30, end_frame=60, trim=True)
    assert next(s for s in inside.segments if s.id == a.id).end_frame == 30  # 60-100 is left without a step
    assert not [s for s in inside.segments if s.level == "subtask" and s.start_frame < 100 and s.end_frame > 60]


def test_a_trimmed_decided_neighbour_keeps_its_status_and_records_the_editor():
    doc = doc_of(*BASE)
    a = sub_at(doc, 0)
    approved = edit(doc, "set_status", a.id, user="ann", status="approved")
    placed = edit(approved, "add", user="bo", level="subtask", text="", start_frame=70, end_frame=100, trim=True)
    trimmed = next(s for s in placed.segments if s.id == a.id)
    assert (trimmed.review.status, trimmed.review.reviewer) == ("approved", "bo")  # gate choice T-A
    pending = next(s for s in edit(doc, "add", user="bo", level="subtask", text="", start_frame=70, end_frame=100,
                                    trim=True).segments if s.id == a.id)
    assert (pending.review.status, pending.review.reviewer) == ("pending", None)


def test_add_with_trim_refuses_to_cover_a_neighbour_or_leave_the_episode_and_ignores_rejected_ones():
    doc = doc_of(*BASE)
    with pytest.raises(BlockedEdit, match=r"^Would cover Subtask 1\.1\.2 completely; leave it at least one frame$"):
        edit(doc, "add", level="subtask", text="", start_frame=70, end_frame=200, trim=True)
    with pytest.raises(BlockedEdit, match="^Only subtasks and other segments can be placed between others$"):
        edit(doc, "add", level="episode", text="", start_frame=250, end_frame=300, trim=True)
    with pytest.raises(BlockedEdit, match="^Move it inside an episode first$"):  # it would cross into Episode 1.2
        edit(doc, "add", level="subtask", text="", start_frame=250, end_frame=350, trim=True)
    rejected = edit(doc, "set_status", sub_at(doc, 100).id, status="rejected")
    over = edit(rejected, "add", level="subtask", text="", start_frame=120, end_frame=180, trim=True)
    assert (sub_at(over, 100).start_frame, sub_at(over, 100).end_frame) == (100, 200)  # rejected: left alone
    assert sub_at(over, 120).end_frame == 180


def test_the_gap_menu_can_add_a_missing_episode_inside_a_cycle_and_a_missing_cycle_between_cycles():
    """Plan 2026-10-11 (gap parents): where a cycle has no episode, the menu adds one over the gap; outside every
    cycle, a cycle. Both are ordinary adds the rules accept, and the parents follow."""
    doc = doc_of(seg("cycle", 0, 600), seg("episode", 0, 300), seg("subtask", 0, 100), seg("cycle", 800, 1000))
    with_episode = edit(doc, "add", level="episode", text="Carry the stack", start_frame=300, end_frame=600)
    episode = by_start(with_episode, "episode", 300)
    assert episode.parent_id == by_start(with_episode, "cycle", 0).id and errors(with_episode) == {}
    with_subtask = edit(with_episode, "add", level="subtask", text="", start_frame=300, end_frame=600)
    assert sub_at(with_subtask, 300).parent_id == episode.id and errors(with_subtask) == {}
    with_cycle = edit(doc, "add", level="cycle", text="Pack shirts", start_frame=600, end_frame=800)
    assert by_start(with_cycle, "cycle", 600).parent_id is None and errors(with_cycle) == {}


def test_the_old_insert_edit_is_gone():
    doc = doc_of(*BASE)
    with pytest.raises(BlockedEdit, match="^Unknown edit 'insert'$"):
        edit(doc, "insert", sub_at(doc, 0).id, at_frame=70, side="after")


def test_push_moves_the_touching_sibling_and_never_swallows_it():
    doc = doc_of(seg("episode", 0, 600), seg("subtask", 0, 100), seg("subtask", 106, 200), seg("subtask", 200, 300))
    a, b = sub_at(doc, 0), sub_at(doc, 106)
    pushed = edit(doc, "set_bounds", a.id, start_frame=0, end_frame=150, push=True)
    assert (sub_at(pushed, 150).id, sub_at(pushed, 150).end_frame) == (b.id, 200) and errors(pushed) == {}
    back = edit(doc, "set_bounds", b.id, start_frame=50, end_frame=200, push=True)
    assert next(s for s in back.segments if s.id == a.id).end_frame == 50
    with pytest.raises(BlockedEdit, match="^Would overlap Subtask 1.2"):
        edit(doc, "set_bounds", a.id, start_frame=0, end_frame=150)  # without push: refused as before
    with pytest.raises(BlockedEdit, match=r"^Would cover Subtask 1\.2; press M to merge them$"):
        edit(doc, "set_bounds", a.id, start_frame=0, end_frame=200, push=True)
    with pytest.raises(BlockedEdit, match=r"^Would cover Subtask 1\.1; select it and press M to merge them$"):
        edit(doc, "set_bounds", b.id, start_frame=0, end_frame=200, push=True)
    moved_away = edit(doc, "set_bounds", a.id, start_frame=0, end_frame=80, push=True)
    assert sub_at(moved_away, 106).start_frame == 106  # moving away never pulls a neighbour


def test_push_sends_an_approved_neighbour_to_pending_and_skips_rejected_segments():
    doc = doc_of(seg("episode", 0, 300), seg("episode", 300, 600), seg("subtask", 0, 100), seg("subtask", 100, 200))
    a, b = sub_at(doc, 0), sub_at(doc, 100)
    approved = edit(doc, "set_status", b.id, user="ann", status="approved")
    neighbour = sub_at(edit(approved, "set_bounds", a.id, user="bo", start_frame=0, end_frame=150, push=True), 150)
    assert neighbour.review.status == "pending" and neighbour.review.reviewer == "bo"
    rejected = edit(doc, "set_status", a.id, status="rejected")
    over = edit(rejected, "set_bounds", a.id, start_frame=0, end_frame=150, push=True)
    assert sub_at(over, 100).start_frame == 100  # a rejected segment is outside the rules: it pushes nothing
    with pytest.raises(BlockedEdit, match="^Extend Episode"):
        edit(doc, "set_bounds", b.id, start_frame=100, end_frame=350, push=True)  # a parent edge still holds


# ---------------------------------------------------------------- shared cycle and episode boundaries (plan 2026-10-12 B)

# The founder's shape: Cycle 1 [0, 300) and Cycle 2 [350, 900) with a gap; Cycle 2's first episode [360, 500) is
# deleted and its two subtasks are live and parentless; Episode 2.1 starts at 520.
TWO_CYCLES = [seg("cycle", 0, 300), seg("cycle", 350, 900), seg("episode", 10, 290), seg("episode", 360, 500),
              seg("episode", 520, 880), seg("subtask", 360, 430), seg("subtask", 430, 500), seg("subtask", 520, 880)]


def founder_shape():
    doc = doc_of(*TWO_CYCLES)
    head = by_start(doc, "episode", 360)
    for s in doc.segments:  # deleted before deletes took their subtasks along
        if s.id == head.id:
            s.review.status, s.review.deleted = "rejected", True
    reviews.refresh(doc)
    return doc, head


def test_extending_a_cycle_into_the_next_moves_that_cycles_start_and_its_head_episode_with_it():
    doc, head = founder_shape()
    c1, c2 = by_start(doc, "cycle", 0), by_start(doc, "cycle", 350)
    assert errors(doc)[("subtask", 360)] == "No episode contains this subtask"
    moved = edit(doc, "set_bounds", c1.id, start_frame=0, end_frame=500, push=True)
    assert (by_start(moved, "cycle", 0).end_frame, by_start(moved, "cycle", 500).id) == (500, c2.id)
    assert next(s for s in moved.segments if s.id == head.id).parent_id == c1.id
    restored = edit(moved, "set_status", head.id, status="approved")
    assert errors(restored) == {}
    assert {sub_at(restored, 360).parent_id, sub_at(restored, 430).parent_id} == {head.id}
    assert view(restored)["labels"][head.id] == "1.2"


def test_a_pushed_cycle_boundary_never_splits_an_episode_or_swallows_a_cycle_or_an_other():
    doc, _ = founder_shape()
    c1 = by_start(doc, "cycle", 0)
    with pytest.raises(BlockedEdit, match=r"^Episode 2\.1 would fall outside; move it first$"):
        edit(doc, "set_bounds", c1.id, start_frame=0, end_frame=600, push=True)
    with pytest.raises(BlockedEdit, match=r"^Would cover Cycle 2 completely; it must keep a frame$"):
        edit(doc, "set_bounds", c1.id, start_frame=0, end_frame=900, push=True)
    gap = doc_of(*TWO_CYCLES, seg("other", 300, 340))
    with pytest.raises(BlockedEdit, match=r"^Other 1 \(frames 300 to 339\) sits between the cycles; delete it first \(⌘⌫\)$"):
        edit(gap, "set_bounds", by_start(gap, "cycle", 0).id, start_frame=0, end_frame=500, push=True)


def test_an_approved_cycle_or_episode_that_a_push_shortens_goes_back_to_pending_and_the_receiver_stays_approved():
    doc = doc_of(*BASE)  # Episode 1.1 [0, 300) and 1.2 [300, 600) touch
    ep1, ep2 = by_start(doc, "episode", 0), by_start(doc, "episode", 300)
    for e in (ep1, ep2):
        doc = edit(doc, "set_status", e.id, status="approved")
    pushed = edit(doc, "set_bounds", ep1.id, user="bo", start_frame=0, end_frame=400, push=True)
    assert by_start(pushed, "episode", 0).review.status == "approved"
    assert (by_start(pushed, "episode", 400).id, by_start(pushed, "episode", 400).review.status) == (ep2.id, "pending")
    assert sub_at(pushed, 300).parent_id == ep1.id and errors(pushed) == {}  # its subtask moved with the boundary


def test_an_episode_pushed_into_the_next_cycle_says_to_extend_its_cycle_first():
    doc = doc_of(*TWO_CYCLES)
    ep = by_start(doc, "episode", 10)
    with pytest.raises(BlockedEdit, match=r"^Extend Cycle 1 first$"):
        edit(doc, "set_bounds", ep.id, start_frame=10, end_frame=400, push=True)


def test_delete_keeps_the_segment_rejected_and_out_of_the_way_until_restored():
    doc = doc_of(*BASE)
    b = sub_at(doc, 100)
    deleted = edit(doc, "delete", b.id)
    gone = next(s for s in deleted.segments if s.id == b.id)
    assert gone.review.status == "rejected" and gone.review.deleted
    v = view(deleted)
    assert b.id in v["covered"] and b.id not in v["walk"]["subtask"] and v["labels"][b.id] == ""
    assert v["counts"]["subtask"] == [0, 2] and v["children"][by_start(doc, "episode", 0).id] == [0, 1]
    assert edit(deleted, "delete", b.id) == deleted  # deleting twice changes nothing
    restored = next(s for s in edit(deleted, "set_status", b.id, status="pending").segments if s.id == b.id)
    assert restored.review.status == "pending" and not restored.review.deleted


def deleted_ids(doc):
    return {s.id for s in doc.segments if s.review.deleted}


def test_deleting_an_episode_deletes_its_subtasks_in_one_edit():
    """Plan 2026-10-12 #3: an episode that is not real takes its steps with it, instead of leaving them flagged."""
    doc = doc_of(*BASE, seg("subtask", 200, 300))
    ep1, ep2 = by_start(doc, "episode", 0), by_start(doc, "episode", 300)
    a, b, c = sub_at(doc, 0), sub_at(doc, 100), sub_at(doc, 200)
    doc = edit(doc, "set_status", a.id, status="approved")
    doc = edit(doc, "set_status", b.id, status="rejected")  # wrong as given: becomes deleted with its episode
    doc = edit(doc, "delete", c.id, user="bo")  # already deleted: kept as it was
    gone = edit(doc, "delete", ep1.id)
    assert deleted_ids(gone) == {ep1.id, a.id, b.id, c.id}
    assert all(s.review.status == "rejected" and s.review.reviewer == "ann"
               for s in gone.segments if s.id in (ep1.id, a.id, b.id))
    assert next(s for s in gone.segments if s.id == c.id).review.reviewer == "bo"
    assert errors(gone) == {}  # no orphans left flagged
    assert sub_at(gone, 300).review.status == "pending"  # the other episode's subtask is untouched
    assert by_start(gone, "episode", 300).id == ep2.id and not by_start(gone, "episode", 300).review.deleted
    # Restoring the episode brings back the episode only; its subtasks stay deleted, nested in it again.
    back = edit(gone, "set_status", ep1.id, status="approved")
    assert deleted_ids(back) == {a.id, b.id, c.id} and errors(back) == {}
    assert {s.parent_id for s in back.segments if s.id in (a.id, b.id, c.id)} == {ep1.id}


def test_deleting_a_rejected_episode_deletes_the_subtasks_it_holds():
    """A rejected episode parents nothing, so its live subtasks have no parent_id; they still go with it."""
    doc = doc_of(*BASE)
    ep1 = by_start(doc, "episode", 0)
    rejected = edit(doc, "set_status", ep1.id, status="rejected")
    assert sub_at(rejected, 0).parent_id is None
    gone = edit(rejected, "delete", ep1.id)
    assert deleted_ids(gone) == {ep1.id, sub_at(doc, 0).id, sub_at(doc, 100).id}


def test_deleting_one_of_two_overlapping_episodes_keeps_the_subtasks_the_other_holds():
    """Regression (pre-publish review C6): a subtask inside two live episodes has no parent_id (several parents),
    so deleting the duplicate episode deleted it too, approved or not, and left nothing flagged."""
    doc = doc_of(seg("episode", 0, 300), seg("episode", 0, 300, "duplicate"),
                 seg("subtask", 0, 100), seg("subtask", 100, 200))
    keep = next(s for s in doc.segments if s.level == "episode" and s.text != "duplicate")
    duplicate = next(s for s in doc.segments if s.text == "duplicate")
    doc = edit(doc, "set_status", sub_at(doc, 0).id, status="approved")
    gone = edit(doc, "delete", duplicate.id)
    assert deleted_ids(gone) == {duplicate.id}
    assert sub_at(gone, 0).review.status == "approved" and sub_at(gone, 100).review.status == "pending"
    assert {sub_at(gone, 0).parent_id, sub_at(gone, 100).parent_id} == {keep.id}
    assert errors(gone) == {}


def test_a_subtask_held_only_by_rejected_episodes_goes_with_the_deleted_one():
    """The other branch: a rejected episode holds nothing, so it does not keep the subtask back."""
    doc = doc_of(seg("episode", 0, 300), seg("episode", 0, 300, "duplicate"), seg("subtask", 0, 100))
    first = next(s for s in doc.segments if s.level == "episode" and s.text != "duplicate")
    duplicate = next(s for s in doc.segments if s.text == "duplicate")
    doc = edit(edit(doc, "set_status", first.id, status="rejected"), "set_status", duplicate.id, status="rejected")
    assert sub_at(doc, 0).parent_id is None
    gone = edit(doc, "delete", first.id)
    assert deleted_ids(gone) == {first.id, sub_at(doc, 0).id}


def test_deleting_a_cycle_keeps_its_episodes_and_their_subtasks():
    doc = doc_of(*BASE)
    gone = edit(doc, "delete", by_start(doc, "cycle", 0).id)
    assert deleted_ids(gone) == {by_start(doc, "cycle", 0).id}
    assert errors(gone) == {}  # an episode needs no cycle

def test_rejecting_a_reviewer_added_segment_deletes_it():
    doc = doc_of(*BASE)
    doc = edit(doc, "add", level="subtask", start_frame=200, end_frame=250, text="added")
    added = sub_at(doc, 200)
    assert next(s for s in edit(doc, "set_status", added.id, status="rejected").segments
                if s.id == added.id).review.deleted
    model = next(s for s in edit(doc, "set_status", sub_at(doc, 0).id, status="rejected").segments
                 if s.id == sub_at(doc, 0).id)
    assert not model.review.deleted  # a rejected prediction is "wrong as given", not deleted


def merged_of(doc):
    return next(s for s in doc.segments if len(s.review.derived_from) == 2)


def test_merge_joins_the_next_sibling_into_one_human_segment():
    doc = doc_of(seg("episode", 0, 600), seg("subtask", 0, 100, "Insert the shirt"),
                 seg("subtask", 106, 200, "Fold the opening"), seg("subtask", 200, 300, "Seal the bag"))
    a, b = sub_at(doc, 0), sub_at(doc, 106)
    merged_doc = edit(doc, "merge", a.id, with_id=b.id)
    merged = merged_of(merged_doc)
    assert (merged.start_frame, merged.end_frame) == (0, 200) and merged.review.derived_from == [a.id, b.id]
    assert merged.text == "Insert the shirt; Fold the opening" and merged.review.status == "pending"
    v = view(merged_doc)
    assert {a.id, b.id} <= set(v["covered"]) and v["labels"][merged.id] == "1.1"  # no cycles: no "–." prefix
    assert v["labels"][sub_at(merged_doc, 200).id] == "1.2" and v["counts"]["subtask"] == [0, 2]
    with pytest.raises(BlockedEdit, match=r"^Merged into Subtask 1\.1; reject it first \(or ⌘Z the merge\)$"):
        edit(merged_doc, "set_status", a.id, status="approved")


def test_merge_keeps_one_copy_of_a_shared_description():
    doc = doc_of(seg("episode", 0, 300), seg("subtask", 0, 100, "x"), seg("subtask", 100, 200, "x"))
    merged = merged_of(edit(doc, "merge", sub_at(doc, 0).id, with_id=sub_at(doc, 100).id))
    assert merged.text == "x"


def test_merge_keeps_idle_only_when_both_are_idle_and_exports_one_row():
    doc = doc_of(seg("episode", 0, 300), seg("subtask", 0, 100, "a"), seg("subtask", 100, 200, "b"))
    a, b = sub_at(doc, 0), sub_at(doc, 100)
    doc.segments[[s.id for s in doc.segments].index(a.id)].idle = True
    merged_doc = edit(doc, "merge", a.id, with_id=b.id)
    merged = next(s for s in merged_doc.segments if s.review.derived_from)
    assert not merged.idle
    merged_doc = edit(merged_doc, "set_status", merged.id, status="approved")
    merged_doc = edit(merged_doc, "set_status", by_start(doc, "episode", 0).id, status="approved")
    rows, _ = export_rows(merged_doc)
    assert [(r["start_frame"], r["end_frame"]) for r in rows] == [(0, 200)]


def test_merge_refusals_name_the_reason():
    doc = doc_of(*BASE)
    a, b, c = sub_at(doc, 0), sub_at(doc, 100), sub_at(doc, 300)
    with pytest.raises(BlockedEdit, match=r"^Subtask 1\.2\.1 is not the next segment after Subtask 1\.1\.2$"):
        edit(doc, "merge", b.id, with_id=c.id)  # the next subtask is in another episode
    with pytest.raises(BlockedEdit, match=r"^Subtask 1\.1\.1 is not the next segment after Subtask 1\.1\.2$"):
        edit(doc, "merge", b.id, with_id=a.id)  # the previous one, not the next
    with pytest.raises(BlockedEdit, match="^Restore it first$"):
        edit(edit(doc, "set_status", a.id, status="rejected"), "merge", a.id, with_id=b.id)
    with pytest.raises(BlockedEdit, match=r"^Subtask 1\.1\.2 is rejected; restore it first$"):
        edit(edit(doc, "set_status", b.id, status="rejected"), "merge", a.id, with_id=b.id)
    with pytest.raises(BlockedEdit, match="^Only subtasks and other segments can be merged$"):
        edit(doc, "merge", by_start(doc, "episode", 0).id, with_id=by_start(doc, "episode", 300).id)
    with pytest.raises(BlockedEdit, match="^Malformed edit: with_id is missing$"):
        apply_edit(doc, {"op": "merge", "id": a.id}, "ann")


def test_approving_a_segment_without_a_description_is_refused():
    doc = doc_of(*BASE)
    doc = edit(doc, "add", level="subtask", start_frame=200, end_frame=250, text="")
    added = sub_at(doc, 200)
    with pytest.raises(BlockedEdit, match=r"^Describe it first \(E\)$"):
        edit(doc, "set_status", added.id, status="approved")
    named = edit(doc, "set_text", added.id, text="Fold the opening")
    assert next(s for s in edit(named, "set_status", added.id, status="approved").segments
                if s.id == added.id).review.status == "approved"


def test_numbering_skips_covered_segments_and_a_covered_parent_does_not_break_its_children():
    doc = doc_of(seg("episode", 0, 300), seg("subtask", 0, 100), seg("subtask", 100, 200))
    ep, s = by_start(doc, "episode", 0), sub_at(doc, 0)
    doc = edit(doc, "set_status", s.id, status="rejected")  # uncovered: nothing replaced it
    doc = edit(doc, "set_status", ep.id, status="rejected")
    doc = edit(doc, "add", level="episode", start_frame=150, end_frame=300, text="redrawn")  # covers the old one
    v = view(doc)
    assert v["labels"][ep.id] == "" and ep.id in v["covered"]
    assert v["labels"][s.id] == "–.1"  # its parent is covered: numbered as parentless
    with_cycle = doc_of(seg("cycle", 0, 100), seg("episode", 0, 100), seg("episode", 200, 300))
    assert view(with_cycle)["labels"][by_start(with_cycle, "episode", 200).id] == "–.1"  # outside the doc's cycles
    split = edit(doc_of(*BASE), "split", sub_at(doc_of(*BASE), 0).id, at_frame=50)
    assert sorted(labels_of(split).values()) == ["", "1.1.1", "1.1.2", "1.1.3", "1.2.1"]


# ---------------------------------------------------------------- episode close-out (QA 2026-12-20)

def status(doc, level, start):
    return by_start(doc, level, start).review.status


def test_deciding_an_episodes_last_open_subtask_approves_the_episode_and_records_who():
    doc = doc_of(*BASE)
    doc = edit(doc, "set_status", by_start(doc, "subtask", 0).id, status="approved")
    assert status(doc, "episode", 0) == "pending"  # Subtask 100 is still open
    doc = edit(doc, "set_status", by_start(doc, "subtask", 100).id, user="bo", status="rejected")
    ep = by_start(doc, "episode", 0)
    assert ep.review.status == "approved" and ep.review.reviewer == "bo"  # all decided, a rejection included
    assert status(doc, "episode", 300) == "pending"


def test_replaced_and_deleted_subtasks_are_left_out_of_the_close_out_as_its_row_counts_them():
    doc = doc_of(*BASE)
    doc = edit(doc, "merge", by_start(doc, "subtask", 0).id, with_id=by_start(doc, "subtask", 100).id)
    merged = next(s for s in doc.segments if s.level == "subtask" and (s.start_frame, s.end_frame) == (0, 200)
                  and s.review.status == "pending")
    doc = edit(doc, "set_status", merged.id, status="approved")
    assert status(doc, "episode", 0) == "approved"  # the two merged originals are covered, not open
    doc = edit(doc, "delete", by_start(doc, "subtask", 300).id)  # Episode 300's only step was not a real one
    assert status(doc, "episode", 300) == "pending"  # nothing left to decide is not a decided episode


def test_deleting_the_last_open_subtask_decides_it():
    doc = doc_of(*BASE)
    doc = edit(doc, "set_status", by_start(doc, "subtask", 0).id, status="approved")
    doc = edit(doc, "delete", by_start(doc, "subtask", 100).id)
    assert status(doc, "episode", 0) == "approved"


def test_an_episode_set_back_to_pending_stays_so_until_a_step_is_decided_again_and_a_rejected_one_stays_rejected():
    doc = doc_of(*BASE)
    for start in (0, 100):
        doc = edit(doc, "set_status", by_start(doc, "subtask", start).id, status="approved")
    doc = edit(doc, "set_status", by_start(doc, "episode", 0).id, status="pending")
    doc = edit(doc, "set_text", by_start(doc, "subtask", 0).id, text="Pick up the candle")
    assert status(doc, "episode", 0) == "pending"  # every step was decided already: nothing new was decided
    doc = edit(doc, "set_status", by_start(doc, "subtask", 0).id, status="pending")
    doc = edit(doc, "set_status", by_start(doc, "subtask", 0).id, status="approved")
    assert status(doc, "episode", 0) == "approved"
    doc = edit(doc, "set_status", by_start(doc, "episode", 300).id, status="rejected")
    doc = edit(doc, "set_status", by_start(doc, "subtask", 300).id, status="approved")
    assert status(doc, "episode", 300) == "rejected"


# ---------------------------------------------------------------- attempt outcomes (failed attempts, 2026-12-20)

def test_a_models_outcome_is_kept_on_the_subtask_and_as_its_original():
    doc = doc_of(seg("episode", 0, 300), seg("subtask", 0, 100, outcome="failed"), seg("subtask", 100, 200))
    failed, unrated = sub_at(doc, 0), sub_at(doc, 100)
    assert (failed.outcome, failed.review.original.outcome) == ("failed", "failed")
    assert unrated.outcome is None and view(doc)["edited"][failed.id] is False


@pytest.mark.parametrize("level, name", [("cycle", "a cycle"), ("episode", "an episode"), ("other", "an other segment")])
def test_only_subtasks_have_an_outcome(level, name):
    with pytest.raises(ValidationError, match=f"outcome can only rate a subtask, not {name}"):
        doc_of(seg(level, 0, 300, outcome="failed"))


def test_set_outcome_flips_a_subtask_records_who_marks_it_edited_and_exports_it():
    doc = doc_of(seg("episode", 0, 300), seg("subtask", 0, 100, outcome="failed"))
    sub, ep = sub_at(doc, 0), by_start(doc, "episode", 0)
    doc = edit(edit(doc, "set_status", sub.id, user="a", status="approved"), "set_status", ep.id, status="approved")
    assert edit(doc, "set_outcome", sub.id, outcome="failed") == doc  # unchanged: no new revision
    new = edit(doc, "set_outcome", sub.id, outcome="success")
    changed = sub_at(new, 0)
    assert (changed.outcome, changed.review.original.outcome, changed.review.reviewer) == ("success", "failed", "ann")
    assert view(new)["edited"][sub.id] is True and export_rows(new)[0][0]["outcome"] == "success"
    c = reviews.changes(new)
    assert (c["edited"], c["rerated"], c["as_predicted"]) == (1, 1, 0)
    back = edit(new, "set_outcome", sub.id, outcome="failed")
    assert view(back)["edited"][sub.id] is False and reviews.changes(back)["as_predicted"] == 1


def test_set_outcome_is_refused_off_subtasks_on_rejected_ones_and_for_unknown_values():
    doc = doc_of(seg("episode", 0, 300), seg("subtask", 0, 100), seg("subtask", 100, 200))
    with pytest.raises(BlockedEdit, match="^Only subtasks are attempts that succeed or fail$"):
        edit(doc, "set_outcome", by_start(doc, "episode", 0).id, outcome="failed")
    with pytest.raises(BlockedEdit, match="^Unknown outcome 'maybe'; use success or failed$"):
        edit(doc, "set_outcome", sub_at(doc, 0).id, outcome="maybe")
    rejected = edit(doc, "set_status", sub_at(doc, 0).id, status="rejected")
    with pytest.raises(BlockedEdit, match="^Restore it first$"):
        edit(rejected, "set_outcome", sub_at(doc, 0).id, outcome="failed")
    assert sub_at(edit(doc, "set_outcome", sub_at(doc, 100).id, outcome="failed"), 100).outcome == "failed"  # unrated


def test_split_pieces_keep_the_outcome_and_a_merge_keeps_it_only_when_both_agree():
    doc = doc_of(seg("episode", 0, 300), seg("subtask", 0, 100, outcome="failed"),
                 seg("subtask", 100, 200, outcome="failed"), seg("subtask", 200, 300, outcome="success"))
    split = edit(doc, "split", sub_at(doc, 0).id, at_frame=50)
    assert [s.outcome for s in split.segments if s.review.derived_from] == ["failed", "failed"]
    agree = edit(doc, "merge", sub_at(doc, 0).id, with_id=sub_at(doc, 100).id)
    assert merged_of(agree).outcome == "failed"
    differ = edit(doc, "merge", sub_at(doc, 100).id, with_id=sub_at(doc, 200).id)
    assert merged_of(differ).outcome is None  # the reviewer rates the merged attempt


# Regression (pre-landing review, 2026-12-21): close-out approved episodes it never saw pending. U on a rejected
# episode whose steps were decided approved it in the same edit, and split, merged or newly drawn episodes around
# decided steps came back approved, all with no toast.

def test_u_on_a_rejected_episode_with_decided_steps_sets_it_pending_not_approved():
    doc = doc_of(*BASE)
    doc = edit(doc, "set_status", by_start(doc, "episode", 300).id, status="rejected")
    doc = edit(doc, "set_status", by_start(doc, "subtask", 300).id, status="approved")
    doc = edit(doc, "set_status", by_start(doc, "episode", 300).id, status="pending")
    assert status(doc, "episode", 300) == "pending"
    assert export_rows(doc)[0] == []


def test_episodes_an_edit_creates_around_decided_steps_stay_pending():
    doc = doc_of(*BASE)
    for start in (0, 100):
        doc = edit(doc, "set_status", by_start(doc, "subtask", start).id, status="approved")
    doc = edit(doc, "set_status", by_start(doc, "episode", 0).id, status="pending")
    doc = edit(doc, "split", by_start(doc, "episode", 0).id, at_frame=100)
    pieces = [s for s in doc.segments if s.level == "episode" and s.review.original is None]
    assert len(pieces) == 2 and all(p.review.status == "pending" for p in pieces)
    assert export_rows(doc)[0] == []


# ---------------------------------------------------------------- label mistakes (Dec 17 R1, design review DR10)


def mistakes(doc, label=lambda t: t):
    return {(s.start_frame, s.end_frame, s.text): kinds for s in doc.segments
            for i, kinds in reviews.errors(doc, label).items() if i == s.id}


def ep_with_two_steps():
    return doc_of(seg("episode", 0, 300), seg("subtask", 0, 100, "a"), seg("subtask", 100, 200, "b"))


def test_approved_steps_derive_wrong_name_and_boundary_only_past_one_second():
    doc = ep_with_two_steps()
    a, b = sub_at(doc, 0).id, sub_at(doc, 100).id
    doc = edit(doc, "set_status", a, status="approved")
    doc = edit(doc, "set_bounds", b, start_frame=100, end_frame=230)  # 30 frames = 1.0 s at 30 fps: not past it
    doc = edit(doc, "set_status", b, status="approved")
    assert reviews.errors(doc) == {a: [], b: []}
    doc = edit(doc, "set_bounds", b, start_frame=100, end_frame=231)  # 31 frames: 1.03 s
    doc = edit(doc, "set_text", a, text="grab a")
    assert reviews.errors(doc) == {a: ["wrong_name"], b: ["boundary"]}
    doc = edit(doc, "set_text", b, text="c")
    assert reviews.errors(doc)[b] == ["wrong_name", "boundary"]
    assert reviews.errors(doc, label=lambda t: {"grab a": "a"}.get(t, t))[a] == []  # an alias of the same label is no rename


def test_pending_and_rejected_with_nothing_in_place_are_unresolved_and_deleted_is_invented():
    doc = ep_with_two_steps()
    a, b = sub_at(doc, 0).id, sub_at(doc, 100).id
    assert reviews.errors(doc) == {a: ["unresolved"], b: ["unresolved"]}
    doc = edit(edit(doc, "set_status", a, status="rejected"), "delete", b)
    assert reviews.errors(doc) == {a: ["unresolved"], b: ["invented"]}


def test_split_and_merge_are_granularity_on_the_prediction_and_nothing_on_the_pieces():
    doc = ep_with_two_steps()
    a, b = sub_at(doc, 0).id, sub_at(doc, 100).id
    split = edit(doc, "split", a, at_frame=50)
    got = mistakes(split)
    assert got[(0, 100, "a")] == ["granularity"] and got[(0, 50, "a")] == [] and got[(50, 100, "a")] == []
    merged = edit(doc, "merge", a, with_id=b)
    got = mistakes(merged)
    assert got[(0, 100, "a")] == got[(100, 200, "b")] == ["granularity"] and got[(0, 200, "a; b")] == []


def test_added_step_is_missed_unless_it_replaces_a_rejected_prediction():
    doc = ep_with_two_steps()
    a = sub_at(doc, 0).id
    added = edit(doc, "add", level="subtask", start_frame=200, end_frame=300, text="c")
    assert mistakes(added)[(200, 300, "c")] == ["missed"]
    redrawn = edit(edit(doc, "set_status", a, status="rejected"), "add", level="subtask", start_frame=0,
                   end_frame=100, text="z")
    got = mistakes(redrawn)
    assert got[(0, 100, "a")] == ["wrong_name"] and got[(0, 100, "z")] == []
    same = edit(edit(doc, "set_status", a, status="rejected"), "add", level="subtask", start_frame=10,
                end_frame=100, text="a")
    assert mistakes(same)[(0, 100, "a")] == []  # redrawn within a second under the same name: correct


def test_a_chosen_error_type_replaces_the_derived_one_except_on_unresolved_steps():
    doc = ep_with_two_steps()
    a, b = sub_at(doc, 0).id, sub_at(doc, 100).id
    doc = edit(doc, "set_error_type", a, error_type="out_of_order")
    assert reviews.errors(doc)[a] == ["unresolved"]  # still pending: decide it first
    doc = edit(edit(doc, "set_status", a, status="approved"), "set_text", b, text="other")
    doc = edit(doc, "set_status", b, status="approved")
    assert reviews.errors(doc) == {a: ["out_of_order"], b: ["wrong_name"]}
    doc = edit(doc, "set_error_type", b, error_type="none")
    assert reviews.errors(doc)[b] == [] and reviews.derived_errors(doc)[b] == ["wrong_name"]
    added = edit(doc, "add", level="subtask", start_frame=200, end_frame=300, text="c")
    c = sub_at(added, 200).id
    assert reviews.errors(edit(added, "set_error_type", c, error_type="none"))[c] == []


def test_set_error_type_sets_each_value_clears_and_refuses_unknown_values_and_non_subtasks():
    doc = ep_with_two_steps()
    a = sub_at(doc, 0).id
    for value in ("wrong_name", "invented", "missed", "boundary", "out_of_order", "none"):
        assert sub_at(edit(doc, "set_error_type", a, error_type=value), 0).review.error_type == value
    chosen = edit(doc, "set_error_type", a, error_type="boundary")
    assert edit(chosen, "set_error_type", a, error_type="boundary") == chosen  # no-op: no new revision
    assert sub_at(edit(chosen, "set_error_type", a, error_type=None), 0).review.error_type is None
    with pytest.raises(BlockedEdit, match="^Unknown label mistake 'rewording'"):
        edit(doc, "set_error_type", a, error_type="rewording")
    with pytest.raises(BlockedEdit, match="^Only subtasks have a label mistake$"):
        edit(doc, "set_error_type", by_start(doc, "episode", 0).id, error_type="none")


def test_an_approved_step_never_loses_its_name():
    doc = make_named = reviews.from_prediction(PredictionFile.model_validate({"video_id": "v", "model": "m", "version": "1", "segments": [
        {"level": "episode", "start_frame": 0, "end_frame": 90, "text": "Fold"},
        {"level": "subtask", "start_frame": 0, "end_frame": 90, "text": "Grasp"}]}), 90, 30.0, "v.m.json")
    doc = reviews.apply_edit(doc, {"op": "set_status", "id": "s001", "status": "approved"}, "ann")
    with pytest.raises(reviews.BlockedEdit, match="needs a name"):
        reviews.apply_edit(doc, {"op": "set_text", "id": "s001", "text": "  "}, "ann")
    with pytest.raises(reviews.BlockedEdit, match="Describe it first"):
        reviews.apply_edit(make_named, {"op": "add", "level": "other", "start_frame": 0, "end_frame": 9, "text": "", "status": "approved"}, "ann")


def test_export_checks_the_rules_again_instead_of_trusting_the_file():
    doc = reviews.from_prediction(PredictionFile.model_validate({"video_id": "v", "model": "m", "version": "1", "segments": [
        {"level": "episode", "start_frame": 0, "end_frame": 90, "text": "Fold"},
        {"level": "subtask", "start_frame": 0, "end_frame": 60, "text": "Grasp"},
        {"level": "subtask", "start_frame": 40, "end_frame": 90, "text": "Fold"}]}), 90, 30.0, "v.m.json")
    for s in doc.segments:
        s.review.status, s.validation_error = "approved", None  # a file edited by hand hides the overlap
    rows, skipped = reviews.export_rows(doc)
    assert rows == [] and sorted(skipped["flagged"]) == ["s001", "s002"]
