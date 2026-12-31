"""One run of the learning loop for a task: learn from its finished reviews, score the new model against the last one,
and draft labels for episodes with no review. The app's Update model button and `make update` both run this.

A run is its own process, so review stays usable and closing the app leaves it alone. It holds models/run.lock for its
whole life, so there is one at a time whoever starts it, and tells the page how far it is in models/run.json. A state
that says "running" while nobody holds the lock is a run that died.

Order: features, training, scores, the model gets its name (models/<key>/<n>/) and comes into use, then the drafts one
by one. So stopping before the model is named changes nothing, and stopping later keeps the drafts written so far.
torch is imported only inside a run.
"""
import contextlib
import importlib
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from . import features, lerobot, library, names, overview, reviews, segmenter, tasks
from .models import PredictedSegment, PredictionFile, ReviewFile
from .segmenter import BACKGROUND, FIRST_SUBTASK

PACKAGES = ("torch", "timm", "einops")
INSTALL = "make install-ml"
TERMINAL = "in the terminal it was started from"  # where a run from the command line prints its log
UPDATES = 6000  # head updates per training, whatever the number of episodes (as in the Armnet benchmark)
DRAFTS_PER_RUN = 20
MAX_MODEL_BYTES = 50_000_000
SPEED = 0.76  # seconds to read one second of 30 fps video, measured on an M1 Pro (features.extract)


class Refused(Exception):
    """The run can't start or go on; the message says what to do."""


# ---------------------------------------------------------------- the lock and the state

def lock_file(root: Path) -> Path:
    return root / tasks.MODELS / "run.lock"


def take_lock(root: Path):
    """The open lock file, held until the process that has it ends; None if a run is on."""
    import fcntl  # not on Windows, where the review app and the demo still run

    path = lock_file(root)
    path.parent.mkdir(exist_ok=True)
    f = open(path, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


def write_state(root: Path, **fields) -> None:
    tasks.write_atomic(root / tasks.MODELS / "run.json", json.dumps(fields, indent=1))


def state(root: Path) -> dict | None:
    """The last run: {status: running, stopped, failed or done; key, stage, detail, pid, log, ...}, None if none ever
    ran. Running with a free lock means it died without a word: stopped, by the button or otherwise."""
    path = root / tasks.MODELS / "run.json"
    if not path.exists():
        return None
    found = json.loads(path.read_text())
    if found["status"] == "running" and (free := take_lock(root)):
        free.close()
        found = json.loads(path.read_text())  # it may have finished between the two looks
        if found["status"] == "running":
            found["status"] = "stopped"
    return found


def missing_packages() -> list[str]:
    importlib.invalidate_caches()  # they may have been installed since the app started
    return [p for p in PACKAGES if importlib.util.find_spec(p) is None]


def start(root: Path, key: str, drafts_only: bool = False) -> None:
    """Start a run in its own process and return. It inherits the lock taken here, so two presses can't both start."""
    if missing := missing_packages():
        raise Refused(f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not installed; run {INSTALL}")
    spawn(root, key, "robocheck.learn", log_path(root, key), ["drafts"] * drafts_only)


def spawn(root: Path, key: str, module: str, log: Path, extra: list[str], **about) -> None:
    """Run a module's command line, (root, key, lock's file number, *extra), as the one run. about goes in its state."""
    lock = take_lock(root)
    if lock is None:
        raise Refused("A run is already on")
    with lock:
        log.parent.mkdir(parents=True, exist_ok=True)
        # Written before the process starts, so it never overwrites what the run says; the run fills in its pid.
        write_state(root, status="running", key=key, stage="Starting", detail="", pid=None, log=relative(root, log),
                    **about)
        with open(log, "w") as out:
            subprocess.Popen(
                [sys.executable, "-m", module, str(root), key, str(lock.fileno()), *extra],
                stdin=subprocess.DEVNULL, stdout=out, stderr=out, pass_fds=[lock.fileno()], start_new_session=True,
                cwd=Path(__file__).resolve().parents[1])


def stop(root: Path) -> None:
    """End the run and wait until it is gone. Its state stays "running" with a free lock, which reads as stopped."""
    for _ in range(100):
        found = state(root)
        if not found or found["status"] != "running":
            return
        if found["pid"]:  # it holds the lock, so the pid is still its own
            with contextlib.suppress(ProcessLookupError):
                os.kill(found["pid"], signal.SIGTERM)
        time.sleep(0.1)
    raise Refused(f"the run (process {found['pid']}) did not stop; see {found['log']}")


def log_path(root: Path, key: str) -> Path:
    return root / tasks.MODELS / key / "log.txt"


def relative(root: Path, path: Path) -> str:
    return str(path.relative_to(root))


# ---------------------------------------------------------------- what a run reads and writes

def step_labels(doc: ReviewFile, listed: names.Names) -> np.ndarray:
    """One class per feature step: background, or a name. Each name has two classes, taken in turn by steps of one name
    in a row, so that "put cap into bin" twice over is two steps and not one long one."""
    labels, _ = segmenter.labels_from_review(doc, names.taxonomy(listed))
    resolve = names.resolver(listed, False)
    odd, last, turn = np.zeros(doc.video.num_frames, dtype=np.int64), None, 0
    for a, b, text in overview.steps_of(doc):
        turn = 1 - turn if resolve(text) == last else 0
        last = resolve(text)
        odd[a:b] = turn
    return np.where(labels >= FIRST_SUBTASK, labels + segmenter.at_step_centres(odd) * len(listed), labels)


def n_classes(step_names: list[str]) -> int:
    return FIRST_SUBTASK + 2 * len(step_names)


def predict(net, meta: dict, feats: np.ndarray, num_frames: int) -> list[PredictedSegment]:
    from . import head

    probs = head.predict(net, feats)
    out = []
    for c, s, e in segmenter.runs(segmenter.decode(probs, meta["priors"])):
        if c >= FIRST_SUBTASK:
            out.append(PredictedSegment(level="subtask", start_frame=s * features.FRAMES_PER_STEP,
                                        end_frame=min(e * features.FRAMES_PER_STEP, num_frames),
                                        text=meta["names"][(c - FIRST_SUBTASK) % len(meta["names"])],
                                        confidence=round(float(probs[s:e, c].mean()), 3)))
    return out


def to_draft(root: Path, video_id: str, steps: list[PredictedSegment], number: int) -> PredictionFile:
    return lerobot.episode_prediction(video_id, library.read_record(root, video_id), steps, "model", str(number))


def undrafted(root: Path, task: tasks.TaskFile, number: int) -> list[str]:
    """Episodes model number would draft: imported, not for testing, with no saved review and no draft of its own, and
    with no labels where people wrote them. In import order."""
    return [e.video_id for e in task.episodes if not e.test
            and not (root / "reviews" / f"{e.video_id}.json").exists()
            and not tasks.draft_path(root, task.key, number, e.video_id).exists()
            and not (task.labels_by == "people" and (root / "predictions" / f"{e.video_id}.{tasks.DATASET}.json").exists())]


def seconds_to_read(root: Path, video_ids: list[str]) -> float:
    """How long the videos not read yet take, on the Mac this was measured on."""
    todo = [library.read_record(root, v) for v in video_ids
            if not (root / "features" / f"{v}.{features.ENCODER}.npy").exists()]
    return SPEED * sum(r.num_frames for r in todo) / 30


def estimate(root: Path, key: str) -> dict:
    """What pressing the button costs: the download, if any, and minutes of reading video before the model is ready and
    for the drafts after it. The page shows it before the press."""
    task = tasks.load(root, key)
    docs, _ = overview.read_reviews(root, task)
    usable = [v for v, d in docs.items() if reviews.left_out(d) is None]
    number = (tasks.model_numbers(root, key) or [0])[-1] + 1
    drafts = undrafted(root, task, number)[:DRAFTS_PER_RUN]
    return {"download_gb": 0 if features.weights_path().exists() else round(features.WEIGHTS_BYTES / 1e9, 1),
            "minutes": round(seconds_to_read(root, usable) / 60), "drafts": len(drafts),
            "draft_minutes": round(seconds_to_read(root, drafts) / 60), "missing": missing_packages(), "install": INSTALL}


# ---------------------------------------------------------------- the run

def run(root: Path, key: str, drafts_only: bool = False, updates: int = UPDATES, log: str = TERMINAL) -> dict:
    """The run itself; the caller holds the lock. log: where what it prints goes. Returns {number, verdict, drafts}."""

    def say(stage: str, detail: str = "") -> None:
        print(f"{time.strftime('%H:%M:%S')} {stage}{': ' * bool(detail)}{detail}", flush=True)
        write_state(root, status="running", key=key, stage=stage, detail=detail, pid=os.getpid(), log=log)

    say("Starting")
    task = tasks.load(root, key)
    if task is None:
        raise Refused(f"no task file {tasks.TASKS}/{key}.json; import the task first (make import-labels)")
    if missing := missing_packages():
        raise Refused(f"{', '.join(missing)} not installed; run {INSTALL}")

    def read(video_ids: list[str]) -> dict[str, np.ndarray]:
        if not features.weights_path().exists() and seconds_to_read(root, video_ids):
            say("Getting the video model", f"{features.WEIGHTS_BYTES / 1e9:.1f} GB, once")
            features.fetch_weights()
        out = {}
        for i, v in enumerate(video_ids, 1):
            say("Reading video", f"{i} of {len(video_ids)}")
            out[v] = features.load_or_extract(root, v)
        return out

    from . import head

    if drafts_only:
        number, outcome = tasks.current_model(root, key), None
        if number is None:
            raise Refused("no model in use yet")
    else:
        number, outcome = train(root, task, read, say, updates)
    in_use = tasks.current_model(root, key)
    todo = undrafted(root, task, in_use)[:DRAFTS_PER_RUN] if in_use else []  # none if the first model did worse
    if todo:
        net, meta = head.load(overview.model_dir(root, key, in_use) / "model.pt")
    for i, v in enumerate(todo, 1):
        say("Writing drafts", f"{i} of {len(todo)}")
        steps = predict(net, meta, features.load_or_extract(root, v), library.read_record(root, v).num_frames)
        tasks.write_atomic(tasks.draft_path(root, key, in_use, v), to_draft(root, v, steps, in_use).model_dump_json(indent=1))
    result = {"number": number, "verdict": outcome, "drafts": len(todo)}
    write_state(root, status="done", key=key, stage="", detail="", pid=os.getpid(), log=log, **result)
    return result


def train(root: Path, task: tasks.TaskFile, read, say, updates: int) -> tuple[int, str]:
    """A new model from the finished reviews, scored and put into use unless it did worse. (its number, the verdict)"""
    from . import head

    key, grouped = task.key, task.labels_by == "people"
    docs, unreadable = overview.read_reviews(root, task)
    for u in unreadable:
        print(f"left out: {u['problem']}", flush=True)
    usable = {v: d for v, d in docs.items() if reviews.left_out(d) is None}
    test_ids = {e.video_id for e in task.episodes if e.test}
    learn = {v: d for v, d in usable.items() if v not in test_ids}
    if len(usable) < overview.MIN_REVIEWED or len(learn) < 2:
        raise Refused(f"{len(usable)} episodes are reviewed, {len(learn)} of them not for testing; the first model needs "
                      f"{overview.MIN_REVIEWED} and 2")
    listed = names.add(names.load(root, key), [t for d in usable.values() for _, _, t in overview.steps_of(d)], grouped)
    names.save(root, key, listed)
    numbers, before = tasks.model_numbers(root, key), tasks.current_model(root, key)
    feats = read(list(usable))

    say("Training", f"on {len(learn)} episodes")
    step_names = list(listed)
    data = [(feats[v], step_labels(d, listed)) for v, d in learn.items()]
    net = head.fit(data, n_classes(step_names), steps=-(-updates // len(data)))
    meta = {"dataset": task.dataset, "task": task.task, "camera": task.camera, "names": step_names,
            "groups": listed, "priors": segmenter.fit_priors([y for _, y in data], n_classes(step_names)),
            "encoder": features.ENCODER, "frames_per_step": features.FRAMES_PER_STEP,
            "trained_on": len(learn)}

    say("Scoring")
    number = (numbers or [0])[-1] + 1
    folder = root / tasks.MODELS / key / f"{number}.unfinished"
    shutil.rmtree(folder, ignore_errors=True)  # a stopped run's
    test = [v for v in usable if v in test_ids]

    def decode_tests(where: Path, net_, meta_: dict, n: int) -> None:
        for v in test:
            path = where / "test" / f"{v}.json"
            if not path.exists():
                steps = predict(net_, meta_, feats[v], docs[v].video.num_frames)
                tasks.write_atomic(path, to_draft(root, v, steps, n).model_dump_json(indent=1))

    decode_tests(folder, net, meta, number)
    head.save(folder / "model.pt", net, meta)
    for n in numbers:  # so that every kept model is scored on the same episodes
        old = overview.model_dir(root, key, n)
        if any(not (old / "test" / f"{v}.json").exists() for v in test):
            decode_tests(old, *head.load(old / "model.pt"), n)
    tasks.write_atomic(folder / "run.json", json.dumps({
        "trained_on": len(learn), "trained_at": reviews.now(), "compared_with": before,
        "learned_from": overview.learned_from(usable, listed)}, indent=1))
    resolve = names.resolver(listed, grouped)
    test_docs = {v: docs[v] for v in test}
    mine = overview.scores(test_docs, lambda v: PredictionFile.model_validate_json((folder / "test" / f"{v}.json").read_text()), resolve)
    given = overview.scores(test_docs, lambda v: overview.given_labels(root, v), resolve)
    theirs = overview.scores(test_docs, lambda v: overview.test_labels(root, key, before, v), resolve) if before else (
        given or overview.scores(test_docs, lambda v: overview.ai_labels(root, key, v), resolve))
    outcome = overview.verdict(mine, theirs)[0]
    # A first model takes the place of drafts made from the user's guide only when it is better, or when the user says so.
    over_ai = before is None and not given and bool(tasks.ai_runs(root, key))
    folder.rename(overview.model_dir(root, key, number))
    if outcome == "better" or outcome != "worse" and not over_ai:
        use(root, key, number)
    return number, outcome


def use(root: Path, key: str, number: int) -> None:
    if number not in tasks.model_numbers(root, key):
        raise Refused(f"there is no Model {number}")
    tasks.write_atomic(root / tasks.MODELS / key / "current", f"{number}\n")


def add_shared(root: Path, file: Path) -> tuple[str, int]:
    """Add a model someone shared (their models/<key>/<n>/model.pt) as this task's next model and put it into use.
    Refused, changing nothing, unless it is a robocheck model for a task imported here. (its key and number)"""
    from . import head

    if file.stat().st_size > MAX_MODEL_BYTES:
        raise Refused(f"{file.name} is {file.stat().st_size / 1e6:.0f} MB; a robocheck model is about 1 MB")
    try:  # torch reads it as plain data (weights_only), and load refuses missing, extra or misshaped weights
        net, meta = head.load(file)
        listed, right = meta["names"], {"encoder": features.ENCODER, "frames_per_step": features.FRAMES_PER_STEP}
        good = isinstance(listed, list) and listed and all(isinstance(n, str) for n in listed)
        if net.inp.in_channels != features.DIM:
            raise ValueError(f"it reads {net.inp.in_channels} numbers per step, not {features.DIM}")
        if not good or net.out.out_channels != n_classes(listed) or len(meta["priors"]["steps"]) != n_classes(listed):
            raise ValueError("its step names don't fit its size")
        if wrong := [k for k, v in right.items() if meta[k] != v]:
            raise ValueError(f"it was made with another {wrong[0]} ({meta[wrong[0]]}, here {right[wrong[0]]})")
        about = (meta["dataset"], meta["task"], meta["camera"])
        groups, trained_on = {str(k): [str(t) for t in v] for k, v in meta["groups"].items()}, int(meta["trained_on"])
    except Exception as err:  # torch.load raises many kinds on a file that is not a model
        raise Refused(f"{file.name} is not a robocheck model this version can use: {err}") from err
    key = tasks.key(*about)
    if tasks.load(root, key) is None:
        have = ", ".join(f"{t.dataset}, {t.task!r}, {t.camera}" for t in tasks.load_all(root).values()) or "none"
        raise Refused(f"{file.name} is for {about[0]}, task {about[1]!r}, camera {about[2]}, which is not imported here "
                      f"(imported: {have}); import that task first (make import-labels)")
    if not names.load(root, key):
        names.save(root, key, groups)
    number = (tasks.model_numbers(root, key) or [0])[-1] + 1
    folder = root / tasks.MODELS / key / f"{number}.unfinished"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    shutil.copyfile(file, folder / "model.pt")
    tasks.write_atomic(folder / "run.json", json.dumps({
        "trained_on": trained_on, "trained_at": None, "compared_with": tasks.current_model(root, key), "shared": True,
        "learned_from": {"reviews": {}, "names": ""}}, indent=1))
    folder.rename(overview.model_dir(root, key, number))
    use(root, key, number)
    return key, number


def main(root: Path, key: str, drafts_only: bool = False, log: str = TERMINAL) -> int:
    """A run whose caller holds the lock; a failure is told to the page and printed in full to the log."""
    try:
        result = run(root, key, drafts_only, log=log)
    except BaseException as err:  # KeyboardInterrupt too: Ctrl-C in the terminal is a Stop
        stopped = isinstance(err, KeyboardInterrupt)
        last = json.loads((root / tasks.MODELS / "run.json").read_text())
        write_state(root, **{**last, "status": "stopped" if stopped else "failed", "error": str(err) or type(err).__name__})
        if stopped:
            return 130
        if isinstance(err, Refused):
            print(f"FAILED: {err}", flush=True)
            return 1
        raise
    print(f"Model {result['number']}: {result['verdict'] or 'in use'}; {result['drafts']} drafts written", flush=True)
    return 0


if __name__ == "__main__":  # started by start(), which passes the lock it holds
    with contextlib.closing(os.fdopen(int(sys.argv[3]), "a")):
        folder = Path(sys.argv[1])
        sys.exit(main(folder, sys.argv[2], sys.argv[4:] == ["drafts"], relative(folder, log_path(folder, sys.argv[2]))))
