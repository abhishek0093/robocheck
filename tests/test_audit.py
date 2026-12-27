import json
import re

import pytest

from robocheck import audit, cli
from robocheck.models import PredictionFile
from robocheck.reviews import apply_edit, from_prediction, save_atomic

pq = pytest.importorskip("pyarrow.parquet")

FPS, N = 10.0, 100  # each synthetic episode: 100 frames at 10 fps
REVISION = "0123456789abcdef0123456789abcdef01234567"


def vid_of(index):
    return f"o__s__ep{index:06d}__top"


def edit(doc, op, seg_id=None, **fields):
    return apply_edit(doc, {"op": op, **({"id": seg_id} if seg_id else {}), **fields}, "rev")


def sub(doc, text):
    return next(s for s in doc.segments if s.level == "subtask" and s.text == text and s.review.status != "rejected")


def approve_all(doc):
    for s in [s for s in doc.segments if s.level == "subtask" and s.review.status == "pending"]:
        doc = edit(doc, "set_status", s.id, status="approved")
    return doc


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def make_folder(root, episodes, task="Fold the towel", walk_extra=()):
    """A data folder after import-labels and review: episodes is [(index, [(text, start, end)], review or None,
    skipped notes)]; review turns the opened doc into the saved one."""
    for index, steps, review, skipped in episodes:
        vid = vid_of(index)
        pred = PredictionFile(video_id=vid, model="dataset", version=REVISION, segments=[
            {"level": "episode", "start_frame": 0, "end_frame": N, "text": task},
            *[{"level": "subtask", "start_frame": a, "end_frame": b, "text": t} for t, a, b in steps]])
        write(root / "imports" / f"{vid}.dataset.json", pred.model_dump_json(indent=1))
        if skipped:
            write(root / "imports" / f"{vid}.dataset.skipped.json", json.dumps(skipped))
        write(root / "episodes" / f"{vid}.json", json.dumps({
            "file": "downloads/o/s/videos/file-000.mp4", "start_frame": 0, "num_frames": N, "fps": FPS,
            "task": task, "dataset": "o/s", "episode_index": index, "camera": "observation.images.top"}))
        if review:
            doc = review(from_prediction(pred, N, FPS, f"{vid}.dataset.json"))
            doc.revision, doc.saved_by, doc.saved_at = 1, "rev", f"2027-01-0{index % 9 + 1}T10:00:00+00:00"
            save_atomic(doc, root / "reviews" / f"{vid}.json")
    walk = [{"episode": i, "result": "sampled"} for i, *_ in episodes] + list(walk_extra)
    write(root / "imports" / "o__s.sample.json", json.dumps({
        "dataset": "o/s", "camera": "observation.images.top", "layout": "language_persistent", "seed": 0,
        "size": len(episodes), "codebase_version": "v3.0", "walk": walk, "revision": REVISION,
        "coverage": {"episodes": 40, "unlabelled": 3, "data_files": ["data/chunk-000/file-000.parquet"]},
        "sampled": [vid_of(i) for i, *_ in episodes]}))


def renamed_and_moved(doc):  # b renamed (wrong name, middle); c starts 2.5 s late (boundary, last)
    doc = edit(doc, "set_text", sub(doc, "b").id, text="b2")
    doc = edit(doc, "set_bounds", sub(doc, "c").id, start_frame=85, end_frame=100)
    return approve_all(doc)


def deleted_and_missed(doc):  # b is not a real step (invented); m was missed (added by the reviewer)
    doc = edit(doc, "delete", sub(doc, "b").id)
    doc = edit(doc, "add", level="subtask", text="m", start_frame=50, end_frame=100)
    return approve_all(doc)


def rejected_episode(doc):
    return edit(doc, "set_status", next(s.id for s in doc.segments if s.level == "episode"), status="rejected")


SKIPPED = [{"text": "z", "start_s": 9.99, "end_s": 9.99, "reason": "shorter than a frame", "kept": False}]
SAMPLE = [(1, [("a", 0, 30), ("b", 30, 60), ("c", 60, 100)], renamed_and_moved, None),
          (2, [("a", 0, 50), ("b", 50, 100)], deleted_and_missed, None),
          (4, [("a", 0, 50), ("b", 50, 100)], approve_all, SKIPPED),
          (3, [("a", 0, 100)], rejected_episode, None)]
REFUSED = [{"episode": 9, "result": "refused", "reason": "lists 2 tasks ['a', 'b']; robocheck reviews one task per episode"},
           {"episode": 7, "result": "no labels"}]


def test_md_escapes_every_markdown_character_and_keeps_one_line():
    assert audit.md("a|b <c> [d] `e` *f* _g_ \\h\nnext") == r"a\|b \<c\> \[d\] \`e\` \*f\* \_g\_ \\h next"


def test_each_episode_counts_its_error_types_names_time_matches_and_boundary_sizes(tmp_path):
    make_folder(tmp_path, SAMPLE, walk_extra=REFUSED)
    result = audit.read(tmp_path, "o/s")
    by = {e["episode"]: e for e in result["episodes"]}
    assert result["unusable"] == [3] and sorted(by) == [1, 2, 4]
    assert {k: v for k, v in by[1]["types"].items() if v} == {"wrong_name": 1, "boundary": 1}
    assert {k: v for k, v in by[2]["types"].items() if v} == {"invented": 1, "missed": 1}
    assert {k: v for k, v in by[4]["types"].items() if v} == {"malformed": 1}
    assert (by[1]["named"], by[1]["misnamed"], by[2]["named"], by[2]["misnamed"]) == (3, 1, 2, 1)
    assert (by[1]["matched"], by[2]["matched"], by[4]["matched"]) == (2, 2, 2)  # c's IoU is 15/40; m matches b's time
    assert by[1]["boundary_s"] == [2.5]
    assert by[1]["positions"] == {"middle": 1, "last": 1} and by[2]["positions"] == {"last": 2}


def test_figures_pool_over_episodes_with_seeded_repeatable_intervals(tmp_path):
    make_folder(tmp_path, SAMPLE)
    episodes = audit.read(tmp_path, "o/s")["episodes"]
    figs = audit.figures(episodes)
    assert figs["n"] == 3 and figs["errors"]["any"]["episodes"] == 3 and figs["errors"]["any"]["subtasks"] == 5
    assert figs["errors"]["out_of_order"] == {"episodes": 0, "value": 0.0, "ci": (0.0, 0.0), "subtasks": 0}
    assert figs["name_accuracy"]["value"] == pytest.approx(100 * 5 / 7) and figs["name_accuracy"]["over"] == 7
    assert figs["f1"]["value"] == pytest.approx(100 * 2 * 6 / 14)
    assert figs["median_boundary_s"]["value"] == 2.5 and figs["median_boundary_s"]["edges"] == 1
    lo, hi = figs["errors"]["wrong_name"]["ci"]
    assert 0 <= lo <= 1 / 3 <= hi <= 1
    assert audit.figures(episodes) == figs  # the bootstrap is seeded
    assert audit.figures(episodes, seed=1)["errors"]["wrong_name"]["ci"] is not None


def test_the_page_states_every_figure_the_exclusions_and_the_lower_bound_wording(tmp_path):
    make_folder(tmp_path, SAMPLE, task="Fold | stack <cups>", walk_extra=REFUSED)
    result = audit.read(tmp_path, "o/s")
    text = audit.page(result, audit.figures(result["episodes"]), "abc1234", 4, 1)
    assert "Error rates from one reviewer correcting VLM drafts, likely a lower bound; an independent spot check " \
           "of 4 episodes found 1 disagreement." in text
    assert f"[o/s](https://huggingface.co/datasets/o/s) at revision `{REVISION[:12]}`" in text
    assert "robocheck commit `abc1234`" in text and "Reviewed by rev from 2027-01-02 to 2027-01-05" in text
    assert "| Wrong name | 1 of 3 |" in text and "| Malformed span (from import) | 1 of 3 |" in text
    assert "| Out of order | 0 of 3 | 0% (0%-0%) | 0 |" in text
    assert "| Name accuracy | 71% (" in text and "| Boundary F1@50, names ignored | 85.7 (" in text
    assert "| Median boundary error | 2.5 s (2.5 s-2.5 s) | 1 edge off by more than 1 s |" in text
    assert "first step 0, middle steps 1, last step 3" in text
    assert "Most common errors: wrong name, invented step, missed step, boundary and malformed span (1 each, of 5)." \
        in text  # a tie names every type in it, never just the first
    assert "episode 9: lists 2 tasks \\['a', 'b'\\]; robocheck reviews one task per episode" in text
    assert "Unusable (the reviewer rejected the whole episode; left out of every figure): episode 3." in text
    assert "Walked 6 episodes: 4 drawn, 1 without labels, 1 refused." in text
    assert "- Audited episodes: 1, 2, 4." in text
    row = next(line for line in text.splitlines() if line.startswith('| <a id="episode-1">'))
    assert r"Fold \| stack \<cups\>" in row
    assert len(re.split(r"(?<!\\)\|", row)) == 8  # six cells: the label's "|" stays inside its cell


def test_a_sample_with_no_errors_says_so():
    episode = {"episode": 1, "task": "t", "saved_by": "rev", "saved_at": None, "types": dict.fromkeys(audit.ERRORS, 0),
               "granularity": 0, "named": 2, "misnamed": 0, "dataset_subtasks": 2, "reviewed_subtasks": 2,
               "matched": 2, "boundary_s": [], "positions": {}}
    figs = audit.figures([episode])
    assert figs["median_boundary_s"] == {"value": None, "ci": None, "edges": 0}
    draw = {"dataset": "o/s", "revision": "local", "seed": 0, "size": 1, "layout": "language_persistent",
            "camera": "c", "codebase_version": None, "walk": [{"episode": 1, "result": "sampled"}],
            "coverage": {"episodes": 1, "unlabelled": 0, "data_files": ["d"]}, "sampled": ["v"]}
    text = audit.page({"draw": draw, "episodes": [episode], "unusable": []}, figs, "abc", 1, 0)
    assert "No errors found in this sample." in text and "| Median boundary error | none |" in text
    episode["types"] = {**episode["types"], "missed": 2, "boundary": 1}
    one = audit.page({"draw": draw, "episodes": [episode], "unusable": []}, audit.figures([episode]), "abc", 1, 0)
    assert "Most common error: missed step (2, of 3)." in one
    assert "o/s, a local copy (no Hub revision)" in text and "found 0 disagreements" in text


@pytest.mark.parametrize("f1, name, met", [
    ((86.0, 95.0), (91.0, 97.0), True),
    ((85.0, 95.0), (90.0, 97.0), True),   # the bar itself counts as cleared
    ((84.9, 95.0), (91.0, 97.0), False),  # F1 below
    ((86.0, 95.0), (89.0, 99.0), False),  # straddling: the point estimate is above, the lower end is not
    (None, (91.0, 97.0), False)])
def test_the_quality_bar_reads_the_lower_end_of_both_intervals(f1, name, met):
    assert audit.meets_bar({"f1": {"ci": f1}, "name_accuracy": {"ci": name}}) is met


def test_the_audit_refuses_unfinished_reviews_and_names_each_problem(tmp_path):
    def rejected_unfixed(doc):
        return edit(approve_all(doc), "set_status", sub(doc, "b").id, status="rejected")

    make_folder(tmp_path, [(1, [("a", 0, 50), ("b", 50, 100)], lambda d: d, None),
                           (2, [("a", 0, 50), ("b", 50, 100)], rejected_unfixed, None),
                           (5, [("a", 0, 100)], None, None)])
    other = tmp_path / "reviews" / f"{vid_of(6)}.json"
    with pytest.raises(audit.Refused) as err:
        audit.read(tmp_path, "o/s")
    msg = str(err.value)
    assert msg.startswith("4 problems; the audit counts finished reviews only:")
    assert f'{vid_of(1)}: subtask "a" (f0-f50) is pending' in msg
    assert f'{vid_of(2)}: subtask "b" (f50-f100) is rejected with nothing in its place' in msg
    assert f"{vid_of(5)}: not reviewed yet" in msg
    assert not other.exists()
    with pytest.raises(audit.Refused, match="imports/x__y.sample.json not found; run make import-labels"):
        audit.read(tmp_path, "x/y")


def test_a_review_made_from_another_prediction_is_refused(tmp_path):
    make_folder(tmp_path, [(1, [("a", 0, 100)], approve_all, None)])
    path = tmp_path / "reviews" / f"{vid_of(1)}.json"
    data = json.loads(path.read_text())
    data["prediction_set"]["file"] = f"{vid_of(1)}.vjepa21-tcn.json"
    path.write_text(json.dumps(data))
    with pytest.raises(audit.Refused, match=r"was made from o__s__ep000001__top.vjepa21-tcn.json, not the dataset"):
        audit.read(tmp_path, "o/s")


def test_every_drawn_episode_unusable_is_nothing_to_audit(tmp_path):
    make_folder(tmp_path, [(3, [("a", 0, 100)], rejected_episode, None)])
    with pytest.raises(audit.Refused, match="nothing to audit: every drawn episode is unusable"):
        audit.read(tmp_path, "o/s")


def test_the_audit_command_writes_the_page_and_prints_the_bar(tmp_path, monkeypatch, capsys):
    make_folder(tmp_path, SAMPLE)
    monkeypatch.setattr("sys.argv", ["robocheck", "audit", "o/s", "--root", str(tmp_path), "--spot-checked", "3",
                                     "--disagreements", "0"])
    assert cli.main() == 0
    text = (tmp_path / "audits" / "o__s.md").read_text()
    assert text.startswith("# Subtask label audit: o/s") and "spot check of 3 episodes found 0 disagreements" in text
    out = capsys.readouterr().out
    assert "o/s: 3 episodes audited, 1 unusable" in out and "episodes with an error: 3 of 3" in out
    assert "reviewed labels -> " in out and out.rstrip().count("o__s.labels.parquet") == 1
    labels = pq.read_table(tmp_path / "audits" / "o__s.labels.parquet")
    assert labels.num_rows == 7 and {k.decode(): v.decode() for k, v in labels.schema.metadata.items()
                                     if k.startswith(b"robocheck.")} == {
        "robocheck.dataset": "o/s", "robocheck.revision": REVISION, "robocheck.commit": cli.robocheck_commit()}
    assert "quality bar (lower ends: boundary F1@50 >= 85, name accuracy >= 90%): not met (F1@50 " in out
    (tmp_path / "reviews" / f"{vid_of(1)}.json").unlink()
    with pytest.raises(SystemExit, match="audit refused: 1 problems"):
        cli.main()


def split_and_redrawn(doc):  # b split in two (granularity); c rejected and redrawn as c2 (wrong name); d out of order
    doc = edit(doc, "split", sub(doc, "b").id, at_frame=40)
    doc = edit(doc, "set_status", sub(doc, "c").id, status="rejected")
    doc = edit(doc, "add", level="subtask", text="c2", start_frame=50, end_frame=80)
    doc = edit(doc, "set_error_type", sub(doc, "d").id, error_type="out_of_order")
    return approve_all(doc)


def test_sidecar_rows_are_the_reviewed_labels_with_what_was_wrong(tmp_path):
    make_folder(tmp_path, SAMPLE[:3] + [(5, [("a", 0, 30), ("b", 30, 50), ("c", 50, 80), ("d", 80, 100)],
                                         split_and_redrawn, None)])
    rows = audit.sidecar_rows(audit.read(tmp_path, "o/s")["episodes"])
    assert [(r["episode_index"], r["start_frame"], r["end_frame"], r["text"], r["source"], r["error_type"])
            for r in rows] == [
        (1, 0, 30, "a", "dataset", []), (1, 30, 60, "b2", "human-reviewed", ["wrong_name"]),
        (1, 85, 100, "c", "human-reviewed", ["boundary"]),
        (2, 0, 50, "a", "dataset", []), (2, 50, 100, "m", "human-reviewed", ["missed"]),  # b deleted: no row
        (4, 0, 50, "a", "dataset", []), (4, 50, 100, "b", "dataset", []),
        (5, 0, 30, "a", "dataset", []), (5, 30, 40, "b", "human-reviewed", ["granularity"]),
        (5, 40, 50, "b", "human-reviewed", ["granularity"]), (5, 50, 80, "c2", "human-reviewed", ["wrong_name"]),
        (5, 80, 100, "d", "dataset", ["out_of_order"])]
