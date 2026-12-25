"""A small data folder for the learning loop: one task of six steps' worth of synthetic features, no video. Each step
name has its own feature direction, so a small network learns it in seconds."""
import json

import numpy as np

from robocheck import features, lerobot, names, overview, reviews, tasks
from robocheck.models import EpisodeRecord, PredictedSegment

CAMERA, TASK, DATASET = "observation.images.top", "Restock", "owner/set"
FRAMES = 240
STEPS = [(0, 80, "pick food"), (80, 160, "open fridge"), (160, 240, "place food")]
WRONG = [(0, 80, "pick food"), (80, 200, "open door"), (200, 240, "place food")]
DIM = 16


def vid(i):
    return f"owner__set__ep{i:06d}__top"


def segments(steps):
    return [PredictedSegment(level="subtask", start_frame=a, end_frame=b, text=t) for a, b, t in steps]


def folder(root, episodes=8, labels_by="machine", steps=STEPS, given=WRONG):
    """episodes imported with the dataset's labels (given); features that show steps."""
    for d in ("episodes", "predictions", "imports", "reviews", "features"):
        (root / d).mkdir(exist_ok=True)
    rng = np.random.default_rng(0)
    directions = {t: rng.normal(size=DIM) for t in sorted({names.group(t) for _, _, t in steps})}
    for i in range(episodes):
        record = EpisodeRecord(file="v.mp4", start_frame=0, num_frames=FRAMES, fps=30, task=TASK, dataset=DATASET,
                               episode_index=i, camera=CAMERA)
        (root / "episodes" / f"{vid(i)}.json").write_text(record.model_dump_json())
        if given is not None:
            text = lerobot.episode_prediction(vid(i), record, segments(given), "dataset", "1").model_dump_json()
            for d in ("predictions", "imports"):
                (root / d / f"{vid(i)}.dataset.json").write_text(text)
        frames = np.zeros((FRAMES, DIM))
        for a, b, t in steps:
            frames[a:b] = directions[names.group(t)] + 0.5 * np.linspace(-1, 1, b - a)[:, None]  # it moves within a step
        feats = frames[features.FRAMES_PER_STEP // 2::features.FRAMES_PER_STEP] + rng.normal(scale=0.1, size=(FRAMES // 4, DIM))
        path = root / "features" / f"{vid(i)}.{features.ENCODER}.npy"
        np.save(path, feats.astype(np.float16))
        path.with_suffix(".json").write_text(json.dumps({"file": "v.mp4", "start_frame": 0, "num_frames": FRAMES}))
    return tasks.add(root, DATASET, TASK, CAMERA, {i: vid(i) for i in range(episodes)}, labels_by)


def review(root, i, steps=STEPS, pending=0, reject=False, draft="dataset"):
    """Save episode i's review: started from a draft that already has the right steps, every one approved but the last
    `pending`."""
    record = EpisodeRecord.model_validate_json((root / "episodes" / f"{vid(i)}.json").read_text())
    doc = reviews.from_prediction(lerobot.episode_prediction(vid(i), record, segments(steps), draft, "1"),
                                  FRAMES, 30, f"{vid(i)}.{draft}.json")
    subs = [s for s in doc.segments if s.level == "subtask"]
    for s in subs[:len(subs) - pending]:
        s.review.status = "approved"
    if reject:
        next(s for s in doc.segments if s.level == "episode").review.status = "rejected"
    path = root / "reviews" / f"{vid(i)}.json"
    doc.revision = json.loads(path.read_text())["revision"] + 1 if path.exists() else 1
    reviews.save_atomic(doc, path)
    return doc


def model_files_for(root, key, number, steps, tests=(3, 7), **run):
    """A kept model's files, without the network: its labels for the test episodes and its run.json."""
    folder_ = overview.model_dir(root, key, number)
    (folder_ / "test").mkdir(parents=True)
    for i in tests:
        record = EpisodeRecord.model_validate_json((root / "episodes" / f"{vid(i)}.json").read_text())
        (folder_ / "test" / f"{vid(i)}.json").write_text(
            lerobot.episode_prediction(vid(i), record, segments(steps), "model", str(number)).model_dump_json())
    (folder_ / "run.json").write_text(json.dumps(
        {"trained_on": 3, "compared_with": None, "learned_from": {"reviews": {}, "names": ""}, **run}))
