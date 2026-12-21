"""robocheck report: a prediction scored against its review, and the reviewer's changes (numpy only, no torch)."""
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from robocheck import cli, reviews, segmenter
from robocheck.features import FRAMES_PER_STEP as STEP
from robocheck.models import PredictionFile, Taxonomy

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
    monkeypatch.setattr("sys.argv", ["robocheck", "report", "--root", str(root), "--taxonomy", str(root / "t.json"), *args])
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


def test_report_runs_without_loading_torch(root):
    # report needs numpy only (AGENTS.md); a fresh interpreter, so torch imported by other tests can't hide an import.
    save(root, reviewed(), PRED)
    code = ("import sys; from robocheck import cli; "
            f"sys.argv = ['robocheck', 'report', '--root', {str(root)!r}, '--taxonomy', {str(root / 't.json')!r}]; "
            "rc = cli.main(); assert 'torch' not in sys.modules, 'report loaded torch'; sys.exit(rc)")
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert "MoF 100.0" in done.stdout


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


def test_a_rejected_step_nobody_fixed_is_left_out_of_the_score_and_counted(root, monkeypatch, capsys):
    # Regression: a rejected step is skipped in training and scoring (founder, 2026-12-21), so say so, or rejecting
    # the model's mistakes would quietly raise its score.
    save(root, reviewed(), PRED)
    _, out = run(monkeypatch, capsys, root)
    assert "(30 steps)" in out and "rejected subtasks" not in out
    doc = reviewed()
    subtask(doc, 40).review.status = "rejected"
    save(root, doc, PRED)
    _, out = run(monkeypatch, capsys, root)
    assert "(20 steps)" in out and "not scored: 1 rejected subtasks not fixed or deleted yet" in out
    subtask(doc, 40).review.deleted = True  # not a real step: scored as no step, so nothing to say
    save(root, doc, PRED)
    _, out = run(monkeypatch, capsys, root)
    assert "(30 steps)" in out and "rejected subtasks" not in out
    with_other = prediction(*PRED.segments, seg("other", 120, 160, "Walk away"))
    doc = reviewed(with_other, num_frames=160)
    next(s for s in doc.segments if s.level == "other").review.status = "rejected"  # counted like a subtask
    save(root, doc, with_other)
    _, out = run(monkeypatch, capsys, root)
    assert "(30 steps)" in out and "not scored: 1 rejected subtasks not fixed or deleted yet" in out


def test_a_rejected_episode_is_counted_as_not_scored_and_its_open_steps_are_not_pending(root, monkeypatch, capsys):
    # Regression (pre-landing review, 2026-12-21): the report said nothing about unusable episodes and kept listing
    # their undecided steps as pending, though they can never be scored.
    two = prediction(seg("episode", 0, 60, "Pack"), seg("subtask", 0, 60, "take"),
                     seg("episode", 60, 120, "Pack"), seg("subtask", 60, 120, "insert"))
    doc = reviewed(two)
    unusable = next(s for s in doc.segments if s.level == "episode" and s.start_frame == 60)
    unusable.review.status = "rejected"
    subtask(doc, 60).review.status = "pending"
    save(root, doc, two)
    _, out = run(monkeypatch, capsys, root)
    assert "(15 steps)" in out and "not scored: 1 rejected (unusable) episodes" in out and "partial" not in out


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


def test_no_reviews_says_to_review_first(root, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["robocheck", "report", "--root", str(root), "--taxonomy", str(root / "t.json")])
    with pytest.raises(SystemExit, match="no reviews in .*reviews; review and save a video first"):
        cli.main()


@pytest.mark.parametrize("command", ["report", "train"])
def test_the_label_list_must_be_named(command, tmp_path, monkeypatch, capsys):
    # No default taxonomy ships with the repo, so train and report refuse to guess one.
    monkeypatch.setattr("sys.argv", ["robocheck", command, "--root", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    assert exit_info.value.code == 2 and "the following arguments are required: --taxonomy" in capsys.readouterr().err
