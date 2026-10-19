"""roboreview report: a prediction scored against its review, and the reviewer's changes (numpy only, no torch)."""
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from roboreview import cli, reviews, segmenter
from roboreview.features import FRAMES_PER_STEP as STEP
from roboreview.models import PredictionFile, Taxonomy

ROOT = Path(__file__).resolve().parent.parent
TAX = Taxonomy(name="t", videos="v*", cycles=[{"text": "Cycle", "episodes": [
    {"text": "Pack", "subtasks": ["take", "insert", "seal"]}]}], aliases={"Put it in the bag": "insert"})
TAKE, INSERT, SEAL = 2, 3, 4


def seg(level, start, end, text):
    return {"level": level, "start_frame": start, "end_frame": end, "text": text}


def prediction(*segments, video_id="v", model="m", version="1"):
    return PredictionFile(video_id=video_id, model=model, version=version, segments=list(segments))


# ---------------------------------------------------------------- prediction -> per-step labels

def test_a_prediction_becomes_one_class_per_step():
    pred = prediction(seg("other", 0, 40, "Not part of the task"), seg("subtask", 40, 80, "take"),
                      seg("subtask", 80, 120, " put it in the BAG. "), seg("subtask", 160, 200, "dance"))
    labels, unlisted = segmenter.prediction_labels(pred, TAX, num_frames=200)
    assert len(labels) == 200 // STEP
    assert labels[0] == segmenter.OTHER and labels[40 // STEP] == TAKE and labels[80 // STEP] == INSERT
    assert labels[120 // STEP] == segmenter.BACKGROUND  # the gap
    assert labels[160 // STEP] == len(segmenter.classes(TAX)) and unlisted == ["dance"]  # its own class: never right


def test_an_unlisted_predicted_step_counts_as_wrong():
    truth = np.array([TAKE] * 10)
    pred, _ = segmenter.prediction_labels(prediction(seg("subtask", 0, 10 * STEP, "dance")), TAX, 10 * STEP)
    assert segmenter.scores(pred, truth)["MoF"] == 0.0


# ---------------------------------------------------------------- the reviewer's changes

def review(*segments, num_frames=300):
    return reviews.from_prediction(prediction(*segments), num_frames=num_frames, fps=30.0, file_name="v.m.json")


def subtask(doc, start):
    return next(s for s in doc.segments if s.level == "subtask" and s.start_frame == start)


def test_changes_count_each_predicted_subtask_once():
    doc = review(seg("episode", 0, 300, "Pack"), *(seg("subtask", a, a + 30, "take") for a in range(0, 300, 30)))
    for s in doc.segments:
        s.review.status = "approved"
    subtask(doc, 30).start_frame = 33  # moved by 3 frames
    subtask(doc, 60).text = "insert"  # renamed
    subtask(doc, 90).text, subtask(doc, 90).end_frame = "seal", 135  # both
    subtask(doc, 120).start_frame = 135
    subtask(doc, 150).text = "Take."  # same label: not a rename
    subtask(doc, 180).review.status, subtask(doc, 180).review.deleted = "rejected", True
    subtask(doc, 210).review.status = "rejected"  # split into the two pieces below
    subtask(doc, 240).review.status = "rejected"
    subtask(doc, 270).review.status = "pending"
    doc.segments += [reviews._human(doc, "subtask", 210, 225, "take", derived_from=[subtask(doc, 210).id]),
                     reviews._human(doc, "subtask", 225, 240, "insert", derived_from=[subtask(doc, 210).id]),
                     reviews._human(doc, "subtask", 240, 250, "seal"),
                     reviews._human(doc, "subtask", 250, 260, "Idle", idle=True)]
    c = reviews.changes(doc, lambda text: segmenter.normalize(text))
    assert {k: c[k] for k in ("predicted", "as_predicted", "edited", "edges_moved", "renamed", "deleted",
                              "replaced", "rejected", "pending", "added", "pieces")} == {
        "predicted": 10, "as_predicted": 2, "edited": 4, "edges_moved": 3, "renamed": 2, "deleted": 1,
        "replaced": 1, "rejected": 1, "pending": 1, "added": 1, "pieces": 2}
    assert c["shift_s"] == 15 / 30  # moved edges 3, 15, 15 frames: median 15


def test_changes_without_moved_edges_have_no_shift():
    doc = review(seg("subtask", 0, 30, "take"))
    assert reviews.changes(doc)["shift_s"] is None and reviews.changes(doc)["pending"] == 1


# ---------------------------------------------------------------- the command

@pytest.fixture
def root(tmp_path):
    (tmp_path / "reviews").mkdir()
    (tmp_path / "predictions").mkdir()
    (tmp_path / "t.json").write_text(TAX.model_dump_json())
    return tmp_path


def save(root, doc, pred=None):
    reviews.save_atomic(doc, root / "reviews" / f"{doc.video.video_id}.json")
    if pred is not None:
        (root / "predictions" / doc.prediction_set.file).write_text(pred.model_dump_json())


def run(monkeypatch, capsys, root, *args):
    monkeypatch.setattr("sys.argv", ["roboreview", "report", "--root", str(root), "--taxonomy", str(root / "t.json"), *args])
    code = cli.main()
    return code, capsys.readouterr().out


PRED = prediction(seg("episode", 0, 120, "Pack"), seg("subtask", 0, 40, "take"), seg("subtask", 40, 80, "insert"),
                  seg("subtask", 80, 120, "seal"))


def reviewed(pred=PRED, status="approved", num_frames=120):
    doc = reviews.from_prediction(pred, num_frames=num_frames, fps=30.0, file_name="v.m.json")
    for s in doc.segments:
        s.review.status = status
    return doc


def test_report_scores_a_review_against_its_prediction(root, monkeypatch, capsys):
    save(root, reviewed(), PRED)
    code, out = run(monkeypatch, capsys, root)
    assert code == 0
    assert "v: review revision 0, made from this prediction" in out and "  version     1" in out
    assert "MoF 100.0" in out and "(30 steps)" in out
    assert "      -  other  (0 steps)" in out  # no true steps: no recall, no division by zero
    assert "approved as predicted 3, edited 0" in out


def test_a_review_with_nothing_approved_is_not_scored(root, monkeypatch, capsys):
    save(root, reviewed(status="pending"), PRED)
    code, out = run(monkeypatch, capsys, root)
    assert code == 0 and "nothing approved yet; not scored" in out and "MoF" not in out


def test_a_partial_review_says_how_much_was_scored(root, monkeypatch, capsys):
    doc = reviewed(status="pending")
    subtask(doc, 0).review.status = "approved"
    save(root, doc, PRED)
    _, out = run(monkeypatch, capsys, root)
    assert "partial: scored 10 of 30 steps; 2 subtasks pending" in out


def test_a_review_not_made_from_a_prediction_still_counts_changes(root, monkeypatch, capsys):
    doc = reviewed()
    doc.prediction_set = None
    save(root, doc)
    code, out = run(monkeypatch, capsys, root)
    assert code == 0 and "not made from a prediction file; pass --prediction FILE" in out
    assert "approved as predicted 3" in out


def test_prediction_scores_a_review_not_made_from_a_prediction(root, monkeypatch, capsys):
    # The command the line above suggests: hand-drafted labels scored against a model's prediction.
    doc = reviewed()
    doc.prediction_set = None
    save(root, doc)
    (root / "other.json").write_text(PRED.model_dump_json())
    code, out = run(monkeypatch, capsys, root, "--prediction", str(root / "other.json"), "v")
    assert code == 0 and "v: review revision 0, not made from a prediction file, scoring other.json" in out
    assert "MoF 100.0" in out and "changes to the 3 predicted subtasks: approved as predicted 3" in out


def test_a_damaged_prediction_or_review_fails_with_the_reason(root, monkeypatch, capsys):
    save(root, reviewed())
    (root / "predictions" / "v.m.json").write_text("{not json")
    code, out = run(monkeypatch, capsys, root)
    assert (code, out) == (1, "v: FAILED, predictions/v.m.json can't be read: not valid JSON at line 1, column 2\n")
    (root / "reviews" / "v.json").write_text("{")
    code, out = run(monkeypatch, capsys, root)
    assert code == 1 and out.startswith("v.json: FAILED, can't be read: not valid JSON")


def test_a_missing_prediction_file_fails_and_names_the_fix(root, monkeypatch, capsys):
    save(root, reviewed())
    code, out = run(monkeypatch, capsys, root)
    assert code == 1 and "FAILED, predictions/v.m.json not found; move it back or pass --prediction FILE" in out


def test_a_replaced_prediction_file_is_scored_with_a_warning(root, monkeypatch, capsys):
    save(root, reviewed(), prediction(*PRED.segments, version="2"))
    code, out = run(monkeypatch, capsys, root)
    assert code == 0 and "WARNING: the review was made from m '1'; this file is m '2'" in out


def test_another_videos_prediction_or_one_past_the_end_is_refused(root, monkeypatch, capsys):
    save(root, reviewed(), prediction(*PRED.segments, video_id="w"))
    assert run(monkeypatch, capsys, root) == (1, "v: FAILED, predictions/v.m.json is a prediction for w\n")
    save(root, reviewed(), prediction(*PRED.segments, seg("subtask", 100, 130, "seal")))
    code, out = run(monkeypatch, capsys, root)
    assert code == 1 and "has segments past frame 120" in out


def test_prediction_scores_another_file_and_needs_exactly_one_video(root, monkeypatch, capsys):
    save(root, reviewed(), PRED)
    other = root / "other.json"
    other.write_text(prediction(seg("subtask", 0, 120, "take"), model="n").model_dump_json())
    code, out = run(monkeypatch, capsys, root, "--prediction", str(other), "v")
    assert code == 0 and "made from v.m.json, scoring other.json" in out and "MoF  33.3" in out
    assert "changes to the 3 predicted subtasks of v.m.json" in out  # the change line is about the review's file
    with pytest.raises(SystemExit) as exit_info:
        run(monkeypatch, capsys, root, "--prediction", str(other))
    assert exit_info.value.code == 2 and "name exactly one VIDEO_ID" in capsys.readouterr().err


def test_off_list_texts_are_counted_and_a_named_video_is_never_skipped_quietly(root, monkeypatch, capsys):
    doc = reviewed()
    subtask(doc, 40).text = "Insert and fold"  # two steps in one: not a label
    save(root, doc, PRED)
    _, out = run(monkeypatch, capsys, root)
    assert "not scored: 1 approved subtasks with text not on the list" in out
    other = reviewed()
    other.video.video_id = "x"
    save(root, other)
    code, out = run(monkeypatch, capsys, root, "x")
    assert code == 1 and "x: not a t video (v*), skipped" in out
    code, out = run(monkeypatch, capsys, root, "nope")
    assert code == 1 and "nope: FAILED, no review at reviews/nope.json" in out


def test_no_reviews_points_to_the_published_example(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["roboreview", "report", "--root", str(tmp_path)])
    with pytest.raises(SystemExit, match="no reviews in .*reviews; the published example is under --root examples"):
        cli.main()


def test_the_published_numbers_reproduce_from_the_repo_without_torch():
    # The README's headline: the 6-clip model on held-out clip 3, from examples/ alone.
    code = ("import sys; from roboreview import cli; sys.argv = ['roboreview', 'report', '--root', 'examples', "
            "'factory002_worker007_00001_chunk3']; rc = cli.main(); print('torch loaded:', 'torch' in sys.modules); "
            "sys.exit(rc)")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert "MoF  92.5  Edit  93.9  F1@10/25/50  96.9  96.9  93.8  (2250 steps)" in done.stdout
    assert ("approved as predicted 47, edited 16 (edges moved 16, median 1.0 s; renamed 0), deleted 1, "
            "replaced 0, rejected 0, pending 0; added 3") in done.stdout
    assert "torch loaded: False" in done.stdout


def test_the_example_review_and_prediction_are_the_held_out_clip():
    pred = reviews.read_model(ROOT / "examples" / "predictions" / "factory002_worker007_00001_chunk3.vjepa21-tcn.json",
                              PredictionFile)
    assert "00001_chunk3" not in pred.version and "00001_chunk2" in pred.version  # trained on 6 clips, not on this one
