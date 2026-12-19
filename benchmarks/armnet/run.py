"""Armnet subtask benchmark: robocheck's model against Macrodata's VLM baseline (Terra) and their own model.

Our model is the same as `make train`: frozen V-JEPA 2.1 features per 4-frame step of the top camera, a small TCN head
and Viterbi decoding, limited to the episode's task. It learns from the benchmark's human (gold) labels in 4-fold
cross-validation and writes predictions in the benchmark's own format, which Macrodata's grader scores on the 140
policy rollouts. Macrodata did not publish their folds, so ours are fixed here (seeded, stratified by task and cohort).

    python benchmarks/armnet/run.py drafts   # Terra's labels -> predictions/<video_id>.terra.json, to review in the app
    python benchmarks/armnet/run.py cv       # 4 folds x train sizes x seeds -> benchmarks/armnet/predictions/
    python benchmarks/armnet/run.py failures # rate each predicted attempt success or failed, in those files
    python benchmarks/armnet/run.py grade    # the grader on the rollouts -> benchmarks/armnet/results/

Before: download the benchmark (BENCH_REPO at BENCH_REVISION) into downloads/, and the dataset's top-camera files
(DATASET at DATASET_REVISION), then import its episodes (make import). cv needs make install-ml. The gold labels are
read in place and never copied into the repo or reviews/ (the benchmark's licence); only scores and our own
predictions are written.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from robocheck import features, library, lerobot, segmenter  # noqa: E402

BENCH_REPO, BENCH_REVISION = "macrodata/armnet-subtask-benchmark", "1a64e1b3aeaf4d8c5ca6a0da23f1a6131515c8bf"
DATASET, DATASET_REVISION = "armnet/armnetbench_v01_lerobot_bimanual_so101", "c4841758bd3fd8a7144105930c16c9aa2b4e6920"
CAMERA = "observation.images.top"
BENCH = ROOT / "downloads" / BENCH_REPO
HERE = Path(__file__).resolve().parent
MODEL = "vjepa21-tcn"
FOLDS = 4
ALL_FAILED = "-allfailed"  # the control: each variant's viterbi n30 seed 0 segments, every attempt marked failed
UPDATES = 6000  # head updates per fit, whatever the train size (epochs = UPDATES / episodes), fixed before scoring


def gold_lines() -> list[dict]:
    return [json.loads(line) for f in sorted((BENCH / "gold").glob("*.jsonl")) for line in f.open()]


def lines_in(folder: Path) -> list[dict]:
    return [json.loads(line) for f in sorted(folder.glob("*.jsonl")) for line in f.open()]


def video_id_of(line: dict) -> str:
    return lerobot.video_id(DATASET, int(line["episode"].rsplit("-", 1)[1]), CAMERA)


def record_of(line: dict):
    record = library.read_record(ROOT, video_id_of(line))
    if record is None:
        sys.exit(f"{line['episode']}: no episode record; download the dataset and run make import first")
    if record.num_frames != round(line["duration_sec"] * record.fps):
        sys.exit(f"{line['episode']}: the record has {record.num_frames} frames, the benchmark {line['duration_sec']} s")
    return record


# ---------------------------------------------------------------- drafts for the review app

def cmd_drafts(args) -> int:
    """Terra's labels (it labelled all 1,219 episodes) for each imported episode, as the prediction file the app opens
    when there is no review."""
    out_dir = ROOT / "predictions"
    out_dir.mkdir(exist_ok=True)
    dropped = written = 0
    for line in lines_in(BENCH / "baselines" / "terra"):
        vid = video_id_of(line)
        if library.read_record(ROOT, vid) is None:
            continue  # not imported
        record = record_of(line)
        if (ROOT / "reviews" / f"{vid}.json").exists():
            continue  # the app opens the review; never replace what it was made from
        others = [p.name for p in out_dir.glob(f"{vid}.*.json") if p.name != f"{vid}.terra.json"]
        if others:
            sys.exit(f"predictions/{others[0]} exists; the app opens one prediction file per episode")
        subtasks, n = lerobot.segments_from_seconds(
            [(s["label"], s["start_sec"], s["end_sec"]) for s in line["subtasks"]], record.fps, record.num_frames)
        dropped += n
        pred = lerobot.episode_prediction(vid, record, subtasks, "terra",
                                          f"{BENCH_REPO}@{BENCH_REVISION[:8]} baselines/terra")
        (out_dir / f"{vid}.terra.json").write_text(pred.model_dump_json(indent=1))
        written += 1
    print(f"{written} episodes -> predictions/*.terra.json; {dropped} labels shorter than a frame left out")
    return 0


# ---------------------------------------------------------------- cross-validation

def keys_of(line: dict, retries: bool) -> list[tuple]:
    """Each subtask's class: (task, label), or with retries (task, label, parity), the parity alternating along
    back-to-back attempts of one step, so the decoder can end an attempt and start its retry (a run of one class is
    one attempt)."""
    out, prev, parity = [], None, 0
    for x in line["subtasks"]:
        parity = 1 - parity if x["label"] == prev else 0
        prev = x["label"]
        out.append((line["task"], x["label"], parity) if retries else (line["task"], x["label"]))
    return out


def step_labels(line: dict, record, class_of: dict, retries: bool = False) -> np.ndarray:
    """The gold class at each step's centre frame (segmenter.at_step_centres), as a class id."""
    centres = (np.minimum(np.arange(features.n_steps(record.num_frames)) * features.FRAMES_PER_STEP
                          + features.FRAMES_PER_STEP // 2, record.num_frames - 1) + 0.5) / record.fps
    out = np.full(len(centres), segmenter.IGNORE, dtype=np.int64)
    for s, key in zip(line["subtasks"], keys_of(line, retries)):
        out[(centres >= s["start_sec"]) & (centres < s["end_sec"])] = class_of[key]
    return out


def fold_of(lines: list[dict]) -> dict[str, int]:
    """Episode -> fold, 10 per task in each: per task, the rollouts then the teleop demos, each shuffled (seed 0), dealt
    round robin, so every fold holds 8 or 9 rollouts and 1 or 2 demos of each task."""
    rng, out = np.random.default_rng(0), {}
    for task in sorted({x["task"] for x in lines}):
        dealt = 0
        for cohort in ("rollout", "teleop-demo"):
            group = sorted(x["episode"] for x in lines if x["task"] == task and x["cohort"] == cohort)
            for i in rng.permutation(len(group)):
                out[group[i]] = dealt % FOLDS
                dealt += 1
    return out


def subset(rollouts: list[str], demos: list[str], size: int, rng) -> list[str]:
    """Macrodata's recipe for `size` training episodes of one task: every 8 are 7 rollouts and 1 teleop demo, nested
    across sizes (one shuffle, a longer prefix); a size of at least the whole pool takes it all."""
    rollouts = [rollouts[i] for i in rng.permutation(len(rollouts))]
    demos = [demos[i] for i in rng.permutation(len(demos))]  # drawn first in every case, so sizes stay nested
    if size >= len(rollouts) + len(demos):
        return sorted(rollouts + demos)
    return sorted(rollouts[:size - size // 8] + demos[:size // 8])


def training_set(by_episode: dict, folds: dict, fold: int, size: int, seed: int) -> list[str]:
    """The training episodes of a fold: `size` per task by subset(), the same for every stage that reuses the fold."""
    rng = np.random.default_rng(1000 * seed + fold)
    train = []
    for t in sorted({x["task"] for x in by_episode.values()}):
        pool = {c: sorted(e for e, f in folds.items() if f != fold and by_episode[e]["task"] == t
                          and by_episode[e]["cohort"] == c) for c in ("rollout", "teleop-demo")}
        train += subset(pool["rollout"], pool["teleop-demo"], size, rng)
    return train


def to_line(line: dict, path: np.ndarray, record, names: list) -> dict:
    """A decoded path as the benchmark's line: one subtask per run, contiguous from 0 to the episode's end."""
    end = record.num_frames / record.fps
    subtasks = [{"start_sec": round(min(s * features.FRAMES_PER_STEP / record.fps, end), 3),
                 "end_sec": round(min(e * features.FRAMES_PER_STEP / record.fps, end), 3), "label": names[c][1]}
                for c, s, e in segmenter.runs(path)]
    subtasks[-1]["end_sec"] = end
    return {"source": line["source"], "episode": line["episode"], "task": line["task"], "subtasks": subtasks}


def cmd_cv(args) -> int:
    from robocheck import head

    lines = gold_lines()
    names = sorted({key for x in lines for key in keys_of(x, args.retries)})  # name[1] is the label either way
    class_of = {name: i for i, name in enumerate(names)}
    variant = MODEL + ("-retries" if args.retries else "")
    data = {}
    for x in lines:
        record = record_of(x)
        feats = features.load_or_extract(ROOT, video_id_of(x))
        data[x["episode"]] = (x, record, feats, step_labels(x, record, class_of, args.retries))
    folds = fold_of(lines)
    tasks = sorted({x["task"] for x in lines})
    for size in args.sizes:
        for seed in args.seeds:
            out = {decode: {t: [] for t in tasks} for decode in ("viterbi", "argmax")}
            for fold in range(FOLDS):
                train = training_set({e: d[0] for e, d in data.items()}, folds, fold, size, seed)
                seqs = [(data[e][2], data[e][3]) for e in train]
                model = head.fit(seqs, len(names), steps=-(-UPDATES // len(seqs)), seed=seed)
                priors = segmenter.fit_priors([y for _, y in seqs], len(names))
                trans = segmenter.log_transitions(priors)
                for e in sorted(e for e, f in folds.items() if f == fold):
                    x, record, feats, _ = data[e]
                    probs = head.predict(model, feats)
                    allowed = np.array([n[0] == x["task"] for n in names]) & (np.array(priors["steps"]) > 0)
                    log_e = np.where(allowed, np.log(np.maximum(probs, 1e-12)), -np.inf)
                    out["viterbi"][x["task"]].append(to_line(x, segmenter.viterbi(log_e, trans), record, names))
                    out["argmax"][x["task"]].append(to_line(x, log_e.argmax(axis=1), record, names))
                print(f"{variant} n{size} seed {seed} fold {fold}: trained on {len(seqs)} episodes", flush=True)
            for decode, by_task in out.items():
                folder = HERE / "predictions" / f"{variant}-{decode}-n{size}-s{seed}"
                folder.mkdir(parents=True, exist_ok=True)
                for t, rows in by_task.items():
                    (folder / f"{t}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return 0


# ---------------------------------------------------------------- failed attempts

def attempt_rows(line: dict, record, feats: np.ndarray, class_of: dict) -> list[tuple[np.ndarray, bool]]:
    """Each attempt of a line (End, the idle tail, left out) as (vector, failed). The vector: the mean video feature
    over the attempt, over its last second and over the second after it; its step name, also crossed with whether it
    is the last attempt (a run that stops before the task's final step failed); its end and length."""
    n, per_s = len(feats), max(1, round(record.fps / features.FRAMES_PER_STEP))
    tries = [x for x in line["subtasks"] if x["label"] != "End"]
    rows = []
    for i, x in enumerate(tries):
        a = min(round(x["start_sec"] * record.fps / features.FRAMES_PER_STEP), n - 1)
        b = max(a + 1, min(round(x["end_sec"] * record.fps / features.FRAMES_PER_STEP), n))
        after = feats[b:b + per_s]
        name = np.zeros(len(class_of))
        name[class_of[(line["task"], x["label"])]] = 1
        last = float(i == len(tries) - 1)
        vec = np.concatenate([feats[a:b].mean(0), feats[max(a, b - per_s):b].mean(0),
                              after.mean(0) if len(after) else np.zeros(feats.shape[1]),
                              name, name * last, [last, b / n, np.log((b - a) / per_s)]])
        rows.append((vec, x.get("rating") == "failed"))
    return rows


def fit_failed(x: np.ndarray, y: np.ndarray, video_dims: int, dims: int = 32, l2: float = 0.1):
    """P(failed) for attempt vectors: the video part reduced to `dims` principal components, then L2-regularised
    logistic regression. Settings fixed before scoring; returns the predict function."""
    mu = x[:, :video_dims].mean(0)
    comps = np.linalg.svd(x[:, :video_dims] - mu, full_matrices=False)[2][:min(dims, len(x) - 1)].T

    def design(v):
        return np.hstack([(v[:, :video_dims] - mu) @ comps, v[:, video_dims:]])

    z = design(x)
    m, sd = z.mean(0), z.std(0) + 1e-6
    z = (z - m) / sd
    w, b = np.zeros(z.shape[1]), 0.0
    for _ in range(1000):
        g = 1 / (1 + np.exp(-(z @ w + b))) - y
        w -= 0.5 * (z.T @ g / len(y) + l2 * w)
        b -= 0.5 * g.mean()
    return lambda v: 1 / (1 + np.exp(-(((design(v) - m) / sd) @ w + b)))


def failure_model(rows: dict, video_dims: int):
    """The model and threshold from one training set ({episode: attempt rows}): the threshold maximises attempt-level
    F1 on out-of-fold probabilities (4 folds of the training episodes), so test episodes never touch it."""
    episodes, probs, truth = sorted(rows), [], []
    for k in range(FOLDS):
        fit_on = [r for i, e in enumerate(episodes) if i % FOLDS != k for r in rows[e]]
        held = [r for i, e in enumerate(episodes) if i % FOLDS == k for r in rows[e]]
        predict = fit_failed(np.array([v for v, _ in fit_on]), np.array([f for _, f in fit_on], float), video_dims)
        probs += list(predict(np.array([v for v, _ in held])))
        truth += [f for _, f in held]
    probs, truth = np.array(probs), np.array(truth)

    def f1(t):
        hit = int(((probs >= t) & truth).sum())
        return 2 * hit / max(1, int((probs >= t).sum()) + int(truth.sum()))

    threshold = max(np.arange(0.05, 0.96, 0.05), key=f1)
    every = [r for e in episodes for r in rows[e]]
    return fit_failed(np.array([v for v, _ in every]), np.array([f for _, f in every], float), video_dims), threshold


def cmd_failures(args) -> int:
    """Rate every predicted attempt in the cv folders: a classifier per fold, trained on the gold attempts of the same
    training subset as the segmenter, rates each predicted subtask (End stays unrated, which counts as success)."""
    lines = gold_lines()
    by_episode = {x["episode"]: x for x in lines}
    names = sorted({(x["task"], s["label"]) for x in lines for s in x["subtasks"]})
    class_of = {name: i for i, name in enumerate(names)}
    data = {e: (record_of(x), features.load_or_extract(ROOT, video_id_of(x)).astype(np.float32))
            for e, x in by_episode.items()}
    gold_rows = {e: attempt_rows(by_episode[e], *data[e], class_of) for e in by_episode}
    video_dims = 3 * next(iter(data.values()))[1].shape[1]
    folds, models = fold_of(lines), {}
    for folder in sorted((HERE / "predictions").iterdir()):
        found = re.fullmatch(rf"{MODEL}(-retries)?-(viterbi|argmax)-n(\d+)-s(\d+)", folder.name)
        if not found:
            continue
        size, seed = int(found[3]), int(found[4])
        preds = lines_in(folder)
        for line in preds:
            fold = folds[line["episode"]]
            if (size, seed, fold) not in models:
                train = training_set(by_episode, folds, fold, size, seed)
                models[size, seed, fold] = failure_model({e: gold_rows[e] for e in train}, video_dims)
            predict, threshold = models[size, seed, fold]
            rows = attempt_rows(line, *data[line["episode"]], class_of)
            p = predict(np.array([v for v, _ in rows])) if rows else []
            for x, q in zip([x for x in line["subtasks"] if x["label"] != "End"], p):
                x["rating"] = "failed" if q >= threshold else "excellent"
        write_lines(folder, preds)
        print(f"{folder.name}: rated", flush=True)
        if found[2] == "viterbi" and size == 30 and seed == 0:
            for line in preds:
                for x in line["subtasks"]:
                    if x["label"] != "End":
                        x["rating"] = "failed"
            write_lines(HERE / "predictions" / f"{folder.name}{ALL_FAILED}", preds)
    return 0


def write_lines(folder: Path, lines: list[dict]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for t in sorted({x["task"] for x in lines}):
        (folder / f"{t}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines if x["task"] == t))


# ---------------------------------------------------------------- grading

def grade(preds: list[Path], out: Path, resamples: int) -> dict:
    cmd = [sys.executable, str(BENCH / "grader" / "grade.py"), "--gold", str(BENCH / "gold"), "--cohort", "rollout",
           "--seg-tol", "1", "--resamples", str(resamples), "--out", str(out)]
    for p in preds:
        cmd += ["--pred", str(p)]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return json.loads(out.read_text())


def cmd_grade(args) -> int:
    """The grader on the 140 rollouts at segment F1 within 1 s, the benchmark's headline: first the published
    predictions alone (they must give the published 78.3 and 47.2), then ours beside them."""
    results = HERE / "results"
    results.mkdir(exist_ok=True)
    terra, theirs = BENCH / "baselines" / "terra", BENCH / "predictions" / "held-out"
    check = grade([theirs, terra], results / "reproduce.json", args.resamples)["results"]
    published = {theirs: {"seg_f1_iou80": 78.3, "failed_f1": 66.2}, terra: {"seg_f1_iou80": 47.2, "failed_f1": 59.4}}
    for p, wants in published.items():
        for metric, want in wants.items():
            got = 100 * check[str(p)]["all"][metric]["value"]
            if abs(got - want) > 0.05:
                sys.exit(f"reproduce FAILED: {p.name} {metric} {got:.1f}, published {want}; check the grader and gold")
    print("reproduced: Macrodata 78.3 segment F1 / 66.2 failure F1, Terra 47.2 / 59.4")
    rows = []
    for folder in sorted((HERE / "predictions").iterdir()):
        r = grade([folder, terra, theirs], results / f"{folder.name}.json", args.resamples)
        a, d = r["results_common"][str(folder)]["all"], r["deltas"][f"{terra} - {folder}"]["all"]
        rows.append({"predictions": folder.name, "n": a["n"], "seg_f1_1s": a["seg_f1_iou80"],
                     "boundary_err_s": a["boundary_err_s"], "boundary_recall": a["boundary_recall"],
                     "failed_f1": a["failed_f1"], "terra_minus_ours": d["seg_f1_iou80"],
                     "terra_minus_ours_failed": d["failed_f1"]})
        print(f"{folder.name:32} seg-F1@1s {100 * a['seg_f1_iou80']['value']:5.1f} "
              f"[{100 * a['seg_f1_iou80']['lo']:.1f}, {100 * a['seg_f1_iou80']['hi']:.1f}]  "
              f"boundary err {a['boundary_err_s']['value']:.2f} s  failure F1 {100 * a['failed_f1']['value']:5.1f}  "
              f"n={a['n']}")
    (results / "summary.json").write_text(json.dumps(rows, indent=1))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="armnet")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("drafts").set_defaults(func=cmd_drafts)
    cv = sub.add_parser("cv")
    cv.add_argument("--sizes", type=int, nargs="+", default=[8, 16, 24, 30], help="train episodes per task")
    cv.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    cv.add_argument("--retries", action="store_true", help="alternate classes along retries of one step (keys_of)")
    cv.set_defaults(func=cmd_cv)
    sub.add_parser("failures").set_defaults(func=cmd_failures)
    g = sub.add_parser("grade")
    g.add_argument("--resamples", type=int, default=2000)
    g.set_defaults(func=cmd_grade)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
