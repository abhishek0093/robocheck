import json
import os

import numpy as np
import pytest
from pydantic import ValidationError

from robocheck import cli, features, reviews, segmenter
from robocheck.models import PredictionFile, Taxonomy
from robocheck.segmenter import BACKGROUND, IGNORE, OTHER

STEP = features.FRAMES_PER_STEP

# Two cycle-level episode types around a three-step episode; subtask class ids 2..6 in this order.
TAX = Taxonomy(name="t", videos="[vw]", cycles=[{"text": "Cycle", "episodes": [
    {"text": "Fetch", "subtasks": ["fetch"]},
    {"text": "Pack", "subtasks": ["take", "insert", "seal"]},
    {"text": "Carry", "subtasks": ["carry"]},
]}], aliases={"Put it in the bag": "insert"})
FETCH, TAKE, INSERT, SEAL, CARRY = 2, 3, 4, 5, 6
N = len(segmenter.classes(TAX))


def seg(level, start, end, text):
    return {"level": level, "start_frame": start, "end_frame": end, "text": text}


def review_doc(*segments, num_frames=400):
    pred = PredictionFile(video_id="v", model="m", version="1", segments=list(segments))
    return reviews.from_prediction(pred, num_frames=num_frames, fps=30.0, file_name="v.m.json")


def decide(doc, start, status="approved", idle=False):
    s = next(s for s in doc.segments if s.level == "subtask" and s.start_frame == start)
    s.review.status, s.idle = status, idle


def at(labels, frame):
    return labels[frame // STEP]


# ---------------------------------------------------------------- taxonomy

def test_taxonomy_refuses_repeated_labels_and_aliases_to_unknown_labels():
    with pytest.raises(ValidationError, match="repeated"):
        Taxonomy(name="t", cycles=[{"text": "c", "episodes": [{"text": "e", "subtasks": ["a", "a"]}]}])
    with pytest.raises(ValidationError, match="not subtasks"):
        Taxonomy(name="t", cycles=[{"text": "c", "episodes": [{"text": "e", "subtasks": ["a"]}]}],
                 aliases={"x": "b"})


# ---------------------------------------------------------------- labels from a review

def test_labels_come_from_approved_subtasks_and_unreviewed_footage_is_ignored():
    doc = review_doc(seg("episode", 0, 200, "Pack"),
                     seg("subtask", 0, 40, "take"), seg("subtask", 48, 100, "Put it in the bag. "),
                     seg("subtask", 100, 140, "seal"), seg("subtask", 140, 160, "Idle"),
                     seg("subtask", 160, 200, "a merged step"),
                     seg("episode", 240, 320, "Pack"), seg("subtask", 240, 320, "take"))
    decide(doc, 0)
    decide(doc, 48)                 # alias, matched despite case, spacing and the full stop
    decide(doc, 100, "pending")     # not decided yet
    decide(doc, 140, idle=True)     # idle counts as background
    decide(doc, 160)                # approved, but no such label
    labels, unmapped = segmenter.labels_from_review(doc, TAX)
    assert len(labels) == features.n_steps(400)
    assert at(labels, 20) == TAKE and at(labels, 44) == BACKGROUND and at(labels, 60) == INSERT
    assert at(labels, 120) == IGNORE and at(labels, 150) == BACKGROUND and at(labels, 180) == IGNORE
    assert [text for _, text in unmapped] == ["a merged step"]
    assert at(labels, 220) == IGNORE and at(labels, 260) == IGNORE  # after the last approved subtask


def test_trailing_full_stops_and_spaces_do_not_change_a_label():
    """Regression: "Fold the opening of polybag. .\\n" kept ". " after one full stop was stripped, so it matched nothing."""
    assert segmenter.normalize(" Fold the opening of polybag. .\n") == segmenter.normalize("Fold the opening of polybag")
    assert segmenter.normalize("Pick up a polybag") != segmenter.normalize("Pick up the polybag")


def test_approved_other_segments_are_the_other_class_and_pending_ones_are_ignored():
    doc = review_doc(seg("other", 0, 40, "Walk away"), seg("other", 40, 80, "Pause"), seg("other", 80, 120, "?"),
                     seg("episode", 120, 200, "Pack"), seg("subtask", 120, 200, "take"))
    for s in doc.segments:
        s.review.status = "approved"
    doc.segments[1].idle = True                  # idle other: nothing happens, so background
    doc.segments[2].review.status = "pending"    # not decided yet
    labels, unmapped = segmenter.labels_from_review(doc, TAX)
    assert at(labels, 20) == OTHER and at(labels, 60) == BACKGROUND and at(labels, 100) == IGNORE
    assert at(labels, 150) == TAKE and unmapped == []


def test_an_approved_other_segment_extends_the_reviewed_stretch():
    doc = review_doc(seg("episode", 0, 40, "Pack"), seg("subtask", 0, 40, "take"), seg("other", 80, 120, "Walk away"),
                     seg("episode", 300, 340, "Pack"), seg("subtask", 300, 340, "take"))
    for s in doc.segments:
        s.review.status = "approved"
    decide(doc, 300, "pending")  # not finished: the stretch ends at the other segment
    labels, _ = segmenter.labels_from_review(doc, TAX)
    assert at(labels, 60) == BACKGROUND and at(labels, 100) == OTHER and at(labels, 200) == IGNORE


def test_a_finished_review_labels_the_whole_video_and_an_unfinished_one_stops_at_its_last_approved_step():
    doc = review_doc(seg("episode", 0, 200, "Pack"), seg("subtask", 0, 40, "take"), seg("subtask", 40, 80, "seal"),
                     seg("subtask", 120, 160, "insert"))
    decide(doc, 0)
    decide(doc, 40, "rejected")
    decide(doc, 120, "pending")
    labels, _ = segmenter.labels_from_review(doc, TAX)
    assert at(labels, 20) == TAKE and at(labels, 60) == IGNORE and at(labels, 140) == IGNORE  # after the stretch
    decide(doc, 120, "rejected")  # nothing pending: finished, so unmarked footage is background
    labels, _ = segmenter.labels_from_review(doc, TAX)
    assert at(labels, 20) == TAKE and at(labels, 100) == BACKGROUND and at(labels, 399) == BACKGROUND
    assert at(labels, 60) == IGNORE and at(labels, 140) == IGNORE  # rejected steps are skipped, as below


# Regression: rejected steps and episodes were learned (founder, 2026-12-21). A rejected step taught "no step here"
# though a real step with a wrong name or edge sits there, and an unusable (rejected) episode's approved steps were
# still learned while export left them out.

def test_a_rejected_step_is_skipped_and_a_deleted_one_teaches_that_no_step_is_there():
    doc = review_doc(seg("episode", 0, 200, "Pack"), seg("subtask", 0, 40, "take"), seg("subtask", 40, 80, "seal"),
                     seg("subtask", 80, 120, "insert"), seg("subtask", 120, 160, "insert"),
                     seg("other", 200, 240, "Walk away"))
    next(s for s in doc.segments if s.level == "other").review.status = "rejected"  # other segments too
    decide(doc, 0)
    decide(doc, 40, "rejected")     # wrong as given, not fixed yet
    decide(doc, 80, "rejected")
    decide(doc, 120, "rejected")
    deleted = next(s for s in doc.segments if s.start_frame == 120 and s.level == "subtask")
    deleted.review.deleted = True   # not a real step
    fixed = reviews._human(doc, "subtask", 80, 120, "insert")  # the reviewer's replacement for the rejected 80-120
    fixed.review.status = "approved"
    doc.segments.append(fixed)
    labels, _ = segmenter.labels_from_review(doc, TAX)
    assert at(labels, 60) == IGNORE and at(labels, 100) == INSERT and at(labels, 140) == BACKGROUND
    assert at(labels, 220) == IGNORE and at(labels, 300) == BACKGROUND


def test_a_split_or_merged_step_and_a_deleted_added_one_teach_that_no_step_is_there():
    doc = review_doc(seg("episode", 0, 200, "Pack"), seg("subtask", 0, 80, "take"))
    decide(doc, 0, "rejected")  # split: the original is rejected and its pieces replace it
    original = next(s for s in doc.segments if s.level == "subtask")
    first = reviews._human(doc, "subtask", 0, 40, "take", derived_from=[original.id])
    first.review.status = "approved"
    doc.segments.append(first)
    second = reviews._human(doc, "subtask", 40, 80, "take", derived_from=[original.id])
    second.review.status = "rejected"  # rejecting a piece the reviewer made deletes it
    doc.segments.append(second)
    labels, _ = segmenter.labels_from_review(doc, TAX)
    assert at(labels, 20) == TAKE and at(labels, 60) == BACKGROUND


def test_nothing_inside_a_rejected_episode_is_learned():
    doc = review_doc(seg("episode", 0, 100, "Pack"), seg("subtask", 0, 40, "take"),
                     seg("episode", 100, 200, "Pack"), seg("subtask", 100, 140, "take"),
                     seg("subtask", 140, 200, "a merged step"),
                     seg("episode", 240, 320, "Pack"), seg("subtask", 240, 320, "take"))
    for s in doc.segments:
        s.review.status = "approved"
    unusable = next(s for s in doc.segments if s.level == "episode" and s.start_frame == 100)
    unusable.review.status = "rejected"
    not_real = [s for s in doc.segments if s.start_frame == 240]  # a deleted episode takes its steps with it
    for s in not_real:
        s.review.status, s.review.deleted = "rejected", True
    labels, unmapped = segmenter.labels_from_review(doc, TAX)
    assert at(labels, 20) == TAKE and at(labels, 120) == IGNORE and at(labels, 170) == IGNORE
    assert unmapped == []  # the unusable episode's unlisted step is not reported either
    assert at(labels, 280) == BACKGROUND and at(labels, 399) == BACKGROUND  # finished: the rest is background


def test_steps_inside_a_rejected_episode_neither_keep_the_review_open_nor_leak_out_of_it():
    # Regression (pre-landing review, 2026-12-21): a pending step in an unusable episode kept the review unfinished,
    # and an approved step that only partly overlaps one was learned inside it.
    doc = review_doc(seg("episode", 0, 100, "Pack"), seg("subtask", 0, 40, "take"),
                     seg("episode", 200, 300, "Pack"), seg("subtask", 200, 240, "take"),
                     seg("subtask", 180, 220, "seal"))
    decide(doc, 0)
    decide(doc, 180)  # flagged layout: it starts before the unusable episode
    for s in doc.segments:
        if s.level == "episode":
            s.review.status = "rejected" if s.start_frame == 200 else "approved"
    labels, _ = segmenter.labels_from_review(doc, TAX)
    assert at(labels, 220) == IGNORE and at(labels, 399) == BACKGROUND  # 200-240 waits, but nothing else does
    assert at(labels, 190) == SEAL and at(labels, 210) == IGNORE


def test_a_video_whose_only_episode_is_rejected_gives_no_labels():
    doc = review_doc(seg("episode", 0, 400, "Pack"), seg("subtask", 0, 200, "take"), seg("subtask", 200, 400, "seal"))
    for s in doc.segments:
        s.review.status = "rejected" if s.level == "episode" else "approved"
    labels, unmapped = segmenter.labels_from_review(doc, TAX)
    assert (labels == IGNORE).all() and unmapped == []


def test_an_episode_with_no_approved_subtask_is_ignored_not_background():
    doc = review_doc(seg("episode", 0, 100, "Fetch"), seg("episode", 100, 200, "Pack"),
                     seg("subtask", 100, 200, "take"))
    next(s for s in doc.segments if s.level == "episode" and s.start_frame == 0).review.status = "approved"
    decide(doc, 100)
    labels, _ = segmenter.labels_from_review(doc, TAX)
    assert at(labels, 50) == IGNORE and at(labels, 150) == TAKE


def test_a_review_with_nothing_approved_gives_no_labels():
    labels, unmapped = segmenter.labels_from_review(review_doc(seg("subtask", 0, 40, "take")), TAX)
    assert (labels == IGNORE).all() and unmapped == []


# ---------------------------------------------------------------- decoding

def priors_for(*label_seqs, n=N):
    return segmenter.fit_priors([np.array(seq) for seq in label_seqs], n)


def test_viterbi_removes_flicker_that_argmax_keeps():
    truth = np.array([TAKE] * 30 + [INSERT] * 30 + [SEAL] * 30)
    priors = priors_for((truth.tolist() + [CARRY] * 30) * 3)
    probs = np.full((90, N), 0.05)
    probs[np.arange(90), truth] = 0.3
    probs[[10, 40, 70], CARRY] = 0.45  # one-step blips that win the argmax by a small margin
    assert segmenter.runs(probs.argmax(axis=1)) != segmenter.runs(truth)
    assert segmenter.runs(segmenter.decode(probs, priors)) == segmenter.runs(truth)


def test_a_frequent_class_keeps_the_steps_it_wins_against_a_rare_one():
    """Regression: dividing posteriors by class frequency turned background into rare steps."""
    priors = priors_for(([BACKGROUND] * 80 + [SEAL] * 10) * 3)
    probs = np.full((40, N), 0.02)
    probs[:, BACKGROUND], probs[:, SEAL] = 0.6, 0.3
    assert (segmenter.decode(probs, priors) == BACKGROUND).all()


def test_a_class_never_seen_in_training_is_never_predicted():
    priors = priors_for([TAKE] * 20 + [INSERT] * 20)
    probs = np.full((40, N), 0.01)
    probs[:, FETCH] = 0.95  # confidently the unseen class
    probs[:20, TAKE], probs[20:, INSERT] = 0.04, 0.04
    assert FETCH not in segmenter.decode(probs, priors)


def test_priors_count_transitions_between_runs_but_not_across_ignored_steps():
    priors = priors_for([TAKE, TAKE, INSERT, IGNORE, SEAL, SEAL])
    trans = np.array(priors["transitions"])
    assert trans[TAKE, INSERT] == 1 and trans[INSERT, SEAL] == 0
    assert priors["steps"][TAKE] == 2 and priors["mean_len"][SEAL] == 2


# ---------------------------------------------------------------- the predicted hierarchy

def path_of(*runs_):
    return np.array([c for c, n in runs_ for _ in range(n)])


def predict(path, num_frames):
    probs = np.full((len(path), N), 0.1)
    probs[np.arange(len(path)), path] = 0.5
    return segmenter.prediction("v", path, probs, TAX, num_frames, "test")


def spans(pred, level):
    return [(s.start_frame, s.end_frame, s.text) for s in pred.segments if s.level == level]


def test_steps_group_into_episodes_and_cycles_in_the_taxonomy_order():
    path = path_of((BACKGROUND, 2), (FETCH, 2), (TAKE, 2), (INSERT, 2), (BACKGROUND, 1), (SEAL, 2),
                   (TAKE, 2), (SEAL, 2),               # back to the first step: a second shirt
                   (CARRY, 2), (FETCH, 2), (TAKE, 2))  # fetch after carry: a new cycle
    pred = predict(path, num_frames=len(path) * STEP)
    assert [(s // STEP, e // STEP) for s, e, _ in spans(pred, "cycle")] == [(2, 17), (17, 21)]
    assert [(s // STEP, e // STEP, t) for s, e, t in spans(pred, "episode")] == [
        (2, 4, "Fetch"), (4, 11, "Pack"), (11, 15, "Pack"), (15, 17, "Carry"), (17, 19, "Fetch"), (19, 21, "Pack")]
    assert [t for _, _, t in spans(pred, "subtask")] == [
        "fetch", "take", "insert", "seal", "take", "seal", "carry", "fetch", "take"]


def test_a_step_repeated_after_a_pause_stays_in_its_episode():
    pred = predict(path_of((TAKE, 2), (INSERT, 2), (BACKGROUND, 1), (INSERT, 2), (SEAL, 2)), num_frames=36)
    assert len(spans(pred, "episode")) == 1 and len(spans(pred, "subtask")) == 4


def test_a_cycle_restarts_when_packing_follows_carrying():
    pred = predict(path_of((TAKE, 2), (CARRY, 2), (TAKE, 2)), num_frames=24)
    assert len(spans(pred, "cycle")) == 2


def test_other_between_shirts_is_an_other_segment_that_ends_the_cycle():
    path = path_of((TAKE, 2), (SEAL, 2), (OTHER, 3), (BACKGROUND, 1), (OTHER, 2), (TAKE, 2), (SEAL, 2), (OTHER, 2))
    pred = predict(path, num_frames=len(path) * STEP)
    assert [(s // STEP, e // STEP, t) for s, e, t in spans(pred, "other")] == [
        (4, 10, segmenter.OTHER_TEXT), (14, 16, segmenter.OTHER_TEXT)]  # runs split by background: one segment
    assert [(s // STEP, e // STEP) for s, e, _ in spans(pred, "cycle")] == [(0, 4), (10, 14)]
    doc = reviews.from_prediction(pred, len(path) * STEP, 30.0, "v.json")
    assert [s.validation_error for s in doc.segments if s.validation_error] == []


def test_other_inside_a_shirt_is_left_as_a_gap():
    pred = predict(path_of((TAKE, 2), (INSERT, 2), (OTHER, 2), (INSERT, 2), (SEAL, 2)), num_frames=40)
    assert spans(pred, "other") == [] and len(spans(pred, "cycle")) == 1 and len(spans(pred, "episode")) == 1
    assert [t for _, _, t in spans(pred, "subtask")] == ["take", "insert", "insert", "seal"]


def test_the_last_segment_ends_at_the_video_end_and_the_file_opens_without_errors():
    path = path_of((TAKE, 3), (INSERT, 3), (SEAL, 3))
    num_frames = len(path) * STEP - 3  # the last step is one frame of video
    pred = predict(path, num_frames)
    assert max(s.end_frame for s in pred.segments) == num_frames
    doc = reviews.from_prediction(PredictionFile.model_validate_json(pred.model_dump_json()), num_frames, 30.0, "v.json")
    assert [s.validation_error for s in doc.segments if s.validation_error] == []
    assert all(s.provenance.confidence == 0.5 for s in doc.segments)


def test_background_only_predicts_nothing():
    assert predict(np.zeros(10, dtype=int), num_frames=40).segments == []


# ---------------------------------------------------------------- scores

def test_scores_are_perfect_for_the_truth_and_skip_ignored_steps():
    truth = path_of((BACKGROUND, 5), (TAKE, 10), (INSERT, 10), (IGNORE, 5))
    pred = truth.copy()
    pred[-5:] = SEAL  # predictions where nothing is known don't count
    assert segmenter.scores(pred, truth) == {"MoF": 100.0, "Edit": 100.0, "F1@10": 100.0, "F1@25": 100.0,
                                             "F1@50": 100.0}


def test_scores_count_a_wrong_segment_against_every_measure():
    truth = path_of((TAKE, 10), (INSERT, 10), (SEAL, 10))
    pred = path_of((TAKE, 10), (CARRY, 10), (SEAL, 10))
    s = segmenter.scores(pred, truth)
    assert round(s["MoF"], 1) == 66.7 and round(s["Edit"], 1) == 66.7 and round(s["F1@50"], 1) == 66.7


# ---------------------------------------------------------------- prelabel

def test_prelabel_refuses_a_reviewed_video_and_one_with_another_prediction(tmp_path):
    (tmp_path / "reviews").mkdir()
    (tmp_path / "predictions").mkdir()
    assert cli.prelabel_blocker(tmp_path, "v") is None
    (tmp_path / "predictions" / f"v.{segmenter.MODEL}.json").write_text("{}")
    assert cli.prelabel_blocker(tmp_path, "v") is None  # its own earlier prediction may be replaced
    (tmp_path / "predictions" / "v.seed-v0.json").write_text("{}")
    assert "v.seed-v0.json exists" in cli.prelabel_blocker(tmp_path, "v")
    (tmp_path / "reviews" / "v.json").write_text("{}")
    assert "reviews/v.json exists" in cli.prelabel_blocker(tmp_path, "v")


def test_prelabel_with_no_trained_model_says_to_train_first(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["robocheck", "prelabel", "--root", str(tmp_path)])
    with pytest.raises(SystemExit, match="no model at .*; run make train first"):
        cli.main()


def test_features_steps_cover_every_frame():
    assert features.n_steps(35999) == 9000 and features.n_steps(36000) == 9000 and features.n_steps(36001) == 9001


def add_episode(root, video_id, num_frames, feats=None, made_from=None, **fields):
    """An episode record and, with feats, its cached features and their sidecar (made_from overrides its fields)."""
    (root / "episodes").mkdir(exist_ok=True)
    record = {"file": f"videos/{video_id}.mp4", "start_frame": 0, "num_frames": num_frames, "fps": 30.0, **fields}
    (root / "episodes" / f"{video_id}.json").write_text(json.dumps(record))
    if feats is not None:
        (root / "features").mkdir(exist_ok=True)
        np.save(root / "features" / f"{video_id}.{features.ENCODER}.npy", feats)
        made = {"file": record["file"], "start_frame": record["start_frame"], "num_frames": num_frames, **(made_from or {})}
        (root / "features" / f"{video_id}.{features.ENCODER}.json").write_text(json.dumps(made))


@pytest.mark.parametrize("steps, made_from", [
    (5, None),  # the wrong length
    (25, {"start_frame": 40}),  # another episode of the same packed file
    (25, {"file": "videos/other.mp4"}),
    (25, "no sidecar"),
])
def test_cached_features_not_made_from_the_episodes_frames_are_refused(tmp_path, steps, made_from):
    add_episode(tmp_path, "v", 100, np.zeros((steps, 3), dtype=np.float16), None if made_from == "no sidecar" else made_from)
    if made_from == "no sidecar":
        (tmp_path / "features" / f"v.{features.ENCODER}.json").unlink()
    with pytest.raises(ValueError, match="was not made from the episode's frames.*delete it to extract again"):
        features.load_or_extract(tmp_path, "v")


def test_cached_features_of_the_episode_load_without_reading_the_video(tmp_path):
    add_episode(tmp_path, "v", 100, np.ones((25, 3), dtype=np.float16), start_frame=40)
    assert features.load_or_extract(tmp_path, "v").shape == (25, 3)
    with pytest.raises(FileNotFoundError, match="no episode record episodes/w.json; import the episode first"):
        features.load_or_extract(tmp_path, "w")


# ---------------------------------------------------------------- with torch: the head, train and prelabel

def synthetic_features(path, dim=8, seed=0):
    """Features that name their class (plus noise), so the head has something to learn."""
    rng = np.random.default_rng(seed)
    feats = rng.normal(0, 0.3, (len(path), dim))
    feats[np.arange(len(path)), path] += 3
    return feats.astype(np.float16)


def test_the_head_learns_classes_from_features():
    pytest.importorskip("torch")
    from robocheck import head

    truth = path_of((BACKGROUND, 20), (TAKE, 20), (INSERT, 20), (SEAL, 20)).repeat(2)
    model = head.fit([(synthetic_features(truth), truth)], n_classes=N, steps=150)
    probs = head.predict(model, synthetic_features(truth, seed=1))
    assert probs.shape == (len(truth), N) and np.allclose(probs.sum(axis=1), 1)
    assert np.mean(probs.argmax(axis=1) == truth) > 0.9


def test_train_then_prelabel_writes_a_prediction_the_app_opens(tmp_path, monkeypatch, capsys):
    pytest.importorskip("torch")
    from robocheck import head

    monkeypatch.setattr(head, "fit", lambda seqs, n, steps=500, seed=0, fit=head.fit: fit(seqs, n, steps=100))
    one_shirt = [(BACKGROUND, 5), (TAKE, 10), (INSERT, 10), (SEAL, 10)]
    path = path_of(*one_shirt * 6)
    num_frames = len(path) * STEP
    (tmp_path / "reviews").mkdir()
    for video_id in ("v", "w", "x"):  # x is another task's video: the taxonomy covers only v and w
        add_episode(tmp_path, video_id, num_frames, synthetic_features(path))  # no video file: features are cached
    names = segmenter.classes(TAX)
    subtasks = [seg("subtask", s * STEP, e * STEP, names[c]) for c, s, e in segmenter.runs(path) if c != BACKGROUND]
    doc = review_doc(seg("episode", 0, num_frames, "Pack"), *subtasks, num_frames=num_frames)
    for s in doc.segments:
        s.review.status = "approved"
    reviews.save_atomic(doc, tmp_path / "reviews" / "v.json")
    other = review_doc(seg("subtask", 0, 40, "take"), num_frames=num_frames)
    other.video.video_id = "x"
    other.segments[0].review.status = "approved"
    reviews.save_atomic(other, tmp_path / "reviews" / "x.json")
    taxonomy = tmp_path / "t.json"
    taxonomy.write_text(TAX.model_dump_json())

    monkeypatch.setattr("sys.argv", ["robocheck", "train", "--root", str(tmp_path), "--taxonomy", str(taxonomy)])
    assert cli.main() == 0
    out = capsys.readouterr().out
    assert "viterbi" in out and "x: not a t video ([vw]), not used" in out
    monkeypatch.setattr("sys.argv", ["robocheck", "prelabel", "--root", str(tmp_path)])
    assert cli.main() == 0
    out = capsys.readouterr().out
    assert f"model: {os.path.relpath(tmp_path / 'models' / f'{segmenter.MODEL}.pt', cli.ROOT)}" in out
    assert "v: skipped, reviews/v.json exists" in out and f"predictions/w.{segmenter.MODEL}.json" in out
    assert "x:" not in out and not (tmp_path / "predictions" / f"x.{segmenter.MODEL}.json").exists()
    pred = reviews.read_model(tmp_path / "predictions" / f"w.{segmenter.MODEL}.json", PredictionFile)
    assert [s.text for s in pred.segments if s.level == "subtask"][:3] == ["take", "insert", "seal"]
    doc = reviews.from_prediction(pred, num_frames, 30.0, "w.json")
    assert [s.validation_error for s in doc.segments if s.validation_error] == []

    # A video asked for by name is never skipped quietly: each reason names the fix.
    add_episode(tmp_path, "y", num_frames, fps=0)
    monkeypatch.setattr("sys.argv", ["robocheck", "prelabel", "--root", str(tmp_path), "y", "gone"])
    assert cli.main() == 1
    out = capsys.readouterr().out
    assert "y: skipped, episodes/y.json is not a valid episode record: " in out and "import the episode again" in out
    assert "gone: skipped, no episode record episodes/gone.json" in out


def test_train_refuses_a_review_saved_for_other_timing_than_its_episode_record(tmp_path, monkeypatch):
    pytest.importorskip("torch")
    doc = review_doc(seg("subtask", 0, 40, "take"), num_frames=120)
    doc.segments[0].review.status = "approved"
    reviews.save_atomic(doc, tmp_path / "reviews" / "v.json")
    add_episode(tmp_path, "v", 100)
    taxonomy = tmp_path / "t.json"
    taxonomy.write_text(TAX.model_dump_json())
    monkeypatch.setattr("sys.argv", ["robocheck", "train", "--root", str(tmp_path), "--taxonomy", str(taxonomy)])
    with pytest.raises(SystemExit, match="reviews/v.json was saved for 120 frames at 30.0 fps, but its episode record "
                                         "now says 100 frames at 30.0 fps; run make frames .*, then train again"):
        cli.main()
