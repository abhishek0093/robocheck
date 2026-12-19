"""Armnet subtask benchmark: robocheck's model against Macrodata's VLM baseline (Terra) and their own model.

Our model is the same as `make train`: frozen V-JEPA 2.1 features per 4-frame step of the top camera, a small TCN head
and Viterbi decoding, limited to the episode's task. It learns from the benchmark's human (gold) labels in 4-fold
cross-validation and writes predictions in the benchmark's own format, which Macrodata's grader scores on the 140
policy rollouts. Macrodata did not publish their folds, so ours are fixed here (seeded, stratified by task and cohort).

    python benchmarks/armnet/run.py drafts   # Terra's labels -> predictions/<video_id>.terra.json, to review in the app
    python benchmarks/armnet/run.py cv       # 4 folds x train sizes x seeds -> benchmarks/armnet/predictions/
    python benchmarks/armnet/run.py grade    # the grader on the rollouts -> benchmarks/armnet/results/

Before: download the benchmark (BENCH_REPO at BENCH_REVISION) into downloads/, and the dataset's top-camera files
(DATASET at DATASET_REVISION), then import its episodes (make import). cv needs make install-ml. The gold labels are
read in place and never copied into the repo or reviews/ (the benchmark's licence); only scores and our own
predictions are written.
"""
import argparse
import json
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

def step_labels(line: dict, record, class_of: dict) -> np.ndarray:
    """The gold label at each step's centre frame (segmenter.at_step_centres), as a class id."""
    centres = (np.minimum(np.arange(features.n_steps(record.num_frames)) * features.FRAMES_PER_STEP
                          + features.FRAMES_PER_STEP // 2, record.num_frames - 1) + 0.5) / record.fps
    out = np.full(len(centres), segmenter.IGNORE, dtype=np.int64)
    for s in line["subtasks"]:
        out[(centres >= s["start_sec"]) & (centres < s["end_sec"])] = class_of[(line["task"], s["label"])]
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
    names = sorted({(x["task"], s["label"]) for x in lines for s in x["subtasks"]})
    class_of = {name: i for i, name in enumerate(names)}
    data = {}
    for x in lines:
        record = record_of(x)
        feats = features.load_or_extract(ROOT, video_id_of(x))
        data[x["episode"]] = (x, record, feats, step_labels(x, record, class_of))
    folds = fold_of(lines)
    tasks = sorted({x["task"] for x in lines})
    for size in args.sizes:
        for seed in args.seeds:
            out = {decode: {t: [] for t in tasks} for decode in ("viterbi", "argmax")}
            for fold in range(FOLDS):
                rng = np.random.default_rng(1000 * seed + fold)
                train = []
                for t in tasks:
                    pool = {c: sorted(e for e, f in folds.items() if f != fold and data[e][0]["task"] == t
                                      and data[e][0]["cohort"] == c) for c in ("rollout", "teleop-demo")}
                    train += subset(pool["rollout"], pool["teleop-demo"], size, rng)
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
                print(f"n{size} seed {seed} fold {fold}: trained on {len(seqs)} episodes", flush=True)
            for decode, by_task in out.items():
                folder = HERE / "predictions" / f"{MODEL}-{decode}-n{size}-s{seed}"
                folder.mkdir(parents=True, exist_ok=True)
                for t, rows in by_task.items():
                    (folder / f"{t}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return 0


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
    published = {"held-out": 78.3, "terra": 47.2}
    for p, want in zip((theirs, terra), published.values()):
        got = 100 * check[str(p)]["all"]["seg_f1_iou80"]["value"]
        if abs(got - want) > 0.05:
            sys.exit(f"reproduce FAILED: {p.name} scores {got:.1f}, published {want}; check the grader and gold revision")
    print(f"reproduced: Macrodata {published['held-out']}, Terra {published['terra']}")
    rows = []
    for folder in sorted((HERE / "predictions").iterdir()):
        r = grade([folder, terra, theirs], results / f"{folder.name}.json", args.resamples)
        a, d = r["results_common"][str(folder)]["all"], r["deltas"][f"{terra} - {folder}"]["all"]
        rows.append({"predictions": folder.name, "n": a["n"], "seg_f1_1s": a["seg_f1_iou80"],
                     "boundary_err_s": a["boundary_err_s"], "boundary_recall": a["boundary_recall"],
                     "terra_minus_ours": d["seg_f1_iou80"]})
        print(f"{folder.name:32} seg-F1@1s {100 * a['seg_f1_iou80']['value']:5.1f} "
              f"[{100 * a['seg_f1_iou80']['lo']:.1f}, {100 * a['seg_f1_iou80']['hi']:.1f}]  "
              f"boundary err {a['boundary_err_s']['value']:.2f} s  n={a['n']}")
    (results / "summary.json").write_text(json.dumps(rows, indent=1))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="armnet")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("drafts").set_defaults(func=cmd_drafts)
    cv = sub.add_parser("cv")
    cv.add_argument("--sizes", type=int, nargs="+", default=[8, 16, 24, 30], help="train episodes per task")
    cv.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    cv.set_defaults(func=cmd_cv)
    g = sub.add_parser("grade")
    g.add_argument("--resamples", type=int, default=2000)
    g.set_defaults(func=cmd_grade)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
