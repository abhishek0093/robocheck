"""The Overview of one task: what was wrong in the dataset's labels, how much each draft needed fixing, and how well
each model does. Worked out from the saved files on every call (numpy only, no torch), so an edited review counts at
once. Only finished reviews count (reviews.left_out).
"""
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import lerobot, library, names, reviews, segmenter, tasks
from .models import PredictionFile, ReviewFile, live

MIN_REVIEWED = 4  # finished episodes before the first model
MIN_TEST = 4  # finished test episodes before a model is called better or worse
MARGIN = 1.0  # points of segment F1 that count as no difference on one episode, and on average
AI_DRAFTS = "AI drafts"  # the score table's name for the drafts made from the labelling guide
SAME_STEP = 0.1  # two steps overlapping by less than this (IoU) are not the same step
OVERLAP = 0.5  # segment F1@50
KINDS = {"wrong_name": "Wrong name", "boundary": f"Wrong timing (an edge off by over {reviews.BOUNDARY_S:g} s)",
         "missed": "Missed step", "invented": "Invented step"}
Span = tuple[int, int, str]


# ---------------------------------------------------------------- label errors

def steps_of(doc: ReviewFile) -> list[Span]:
    """The review's own steps, in time order; idle spans are not steps."""
    return sorted((s.start_frame, s.end_frame, s.text) for s in live(doc.segments) if s.level == "subtask" and not s.idle)


def labels_of(pred: PredictionFile) -> list[Span]:
    return sorted((s.start_frame, s.end_frame, s.text) for s in pred.segments if s.level == "subtask")


def match(given: list[Span], truth: list[Span]) -> list[tuple[int, int]]:
    """Pairs (given, truth) of the same step, one to one and in time order: the pairing with the most overlap in all,
    where an equal name breaks near ties (a label deleted beside one that grew over its place)."""
    def worth(i: int, j: int) -> float:
        (a, b, x), (c, d, y) = given[i], truth[j]
        iou = max(0, min(b, d) - max(a, c)) / (max(b, d) - min(a, c))
        return iou + 0.25 * (x == y) if iou >= SAME_STEP else 0.0

    n, m = len(given), len(truth)
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            w = worth(i, j)
            best[i][j] = max(best[i + 1][j], best[i][j + 1], w + best[i + 1][j + 1] if w else 0.0)
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        w = worth(i, j)
        if w and best[i][j] == w + best[i + 1][j + 1]:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    return pairs


def compare(given: PredictionFile, doc: ReviewFile) -> list[tuple[Span | None, Span | None, list[str]]]:
    """(the dataset's label, the reviewed step it stands for, what was wrong) for each label and each step no label
    stands for, by comparing them with the finished review by time, whichever draft the review started from. A
    mistake the reviewer chose for a label counts instead of the one worked out, but only in a review that started from
    the dataset's labels: elsewhere the choice is about another draft's label."""
    a, b = labels_of(given), steps_of(doc)
    pairs = match(a, b)
    chosen = {}
    if doc.prediction_set and doc.prediction_set.file == f"{given.video_id}.{tasks.DATASET}.json":
        chosen = {(s.review.original.start_frame, s.review.original.end_frame, s.review.original.text): s.review.error_type
                  for s in doc.segments if s.level == "subtask" and s.review.original and s.review.error_type}
    out, matched = [], {i: j for i, j in pairs}
    for i, label in enumerate(a):
        step = b[matched[i]] if i in matched else None
        if label in chosen:
            kinds = [] if chosen[label] == "none" else [chosen[label]]
        elif step is None:
            kinds = ["invented"]
        else:
            late = max(abs(label[0] - step[0]), abs(label[1] - step[1])) / doc.video.fps > reviews.BOUNDARY_S
            kinds = ["wrong_name"] * (label[2] != step[2]) + ["boundary"] * late
        out.append((label, step, kinds))
    taken = {j for _, j in pairs}
    return out + [(None, step, ["missed"]) for j, step in enumerate(b) if j not in taken]


def label_errors(given: PredictionFile, doc: ReviewFile) -> list[tuple[str, str, str]]:
    """(kind, dataset text, reviewed text) for each mistake in the dataset's labels."""
    return [(k, label[2] if label else "", step[2] if step else "")
            for label, step, kinds in compare(given, doc) for k in kinds]


def reviewed_labels(root: Path, task: tasks.TaskFile) -> tuple[list[dict], list[str]]:
    """The task's finished reviews as sidecar rows (lerobot.write_sidecar), and why an episode is left out. An episode
    LeRobot's format can't hold (a stretch with no step, or an idle one) is named, never filled in."""
    docs, unreadable = read_reviews(root, task)
    rows, refused = [], [f"episode {u['episode']}: {u['problem']}" for u in unreadable]
    for e in task.episodes:
        doc = docs.get(e.video_id)
        if doc is None:
            continue
        why = reviews.left_out(doc)
        problems = [why] if why else lerobot.gaps(steps_of(doc), doc.video.num_frames)
        if problems:
            refused += [f"episode {e.episode_index}: {p}" for p in problems]
            continue
        given = given_labels(root, e.video_id)
        if given is None:
            found = [(None, step, []) for step in steps_of(doc)]
        else:
            found = compare(given, doc)
        rows += [{"episode_index": e.episode_index, "start_frame": step[0], "end_frame": step[1], "text": step[2],
                  "source": "dataset" if label == step else "human-reviewed", "error_type": kinds}
                 for label, step, kinds in sorted((f for f in found if f[1]), key=lambda f: f[1])]
    return rows, refused


def fixes(doc: ReviewFile) -> int:
    """Steps the reviewer had to change in the draft this review started from: edited, removed or added. A step drawn
    over a rejected one is one fix, not two."""
    done = reviews.changes(doc)
    drawn_over = {t.id for i, t in reviews.compared_with(doc).items() if t.id != i}
    return done["predicted"] - done["as_predicted"] + done["added"] - len(drawn_over)


# ---------------------------------------------------------------- scores

def f1(pred: list[Span], truth: list[Span], resolve) -> float:
    """Segment F1 in percent: a step counts when its name is right and it overlaps the reviewed one by half (IoU)."""
    ids = {}
    spans = lambda steps: [(ids.setdefault(resolve(t), len(ids)), a, b) for a, b, t in steps]  # noqa: E731
    return segmenter._f1(spans(pred), spans(truth), OVERLAP)


def mean(values) -> float | None:
    values = list(values)
    return sum(values) / len(values) if values else None


def verdict(new: dict[str, float], old: dict[str, float]) -> tuple[str, int, int]:
    """(better, worse, close or few; the episodes that side won; the episodes compared). Better needs a higher mean and
    a win on three quarters of the test episodes, worse the opposite; under a point is no difference."""
    both = sorted(set(new) & set(old))
    if len(both) < MIN_TEST:
        return "few", 0, len(both)
    diffs = [new[v] - old[v] for v in both]
    for word, sign in (("better", 1), ("worse", -1)):
        won = sum(sign * d >= MARGIN for d in diffs)
        if sign * mean(diffs) >= MARGIN and won >= 0.75 * len(both):
            return word, won, len(both)
    return "close", 0, len(both)


# ---------------------------------------------------------------- the task's files

def names_hash(names_: dict) -> str:
    return hashlib.sha256(json.dumps(names_).encode()).hexdigest()[:12]


def read_reviews(root: Path, task: tasks.TaskFile) -> tuple[dict[str, ReviewFile], list[dict]]:
    """The task's saved reviews, and those that can't be used with what to do about each."""
    docs, unreadable = {}, []
    for e in task.episodes:
        path = root / "reviews" / f"{e.video_id}.json"
        if not path.exists():
            continue
        try:
            doc = reviews.load(path)
            record = library.read_record(root, e.video_id)
            problem = record and reviews.timing_mismatch(doc, {"num_frames": record.num_frames, "fps": record.fps})
        except (reviews.LoadError, ValueError) as err:
            problem = f"reviews/{path.name} can't be used: {err}. Fix or move the file"
        if problem:
            unreadable.append({"episode": e.episode_index, "test": e.test, "problem": problem})
        else:
            docs[e.video_id] = doc
    return docs, unreadable


def model_dir(root: Path, key: str, number: int) -> Path:
    return root / tasks.MODELS / key / str(number)


def run_file(root: Path, key: str, number: int) -> dict:
    return json.loads((model_dir(root, key, number) / "run.json").read_text())


def test_labels(root: Path, key: str, number: int, video_id: str) -> PredictionFile | None:
    path = model_dir(root, key, number) / "test" / f"{video_id}.json"
    return PredictionFile.model_validate_json(path.read_text()) if path.exists() else None


def given_labels(root: Path, video_id: str) -> PredictionFile | None:
    path = root / "imports" / f"{video_id}.{tasks.DATASET}.json"
    return PredictionFile.model_validate_json(path.read_text()) if path.exists() else None


def scores(docs: dict[str, ReviewFile], labels, resolve) -> dict[str, float]:
    """{video_id: F1} of labels(video_id), a PredictionFile or None, against each review."""
    found = {v: labels(v) for v in docs}
    return {v: f1(labels_of(p), steps_of(docs[v]), resolve) for v, p in found.items() if p is not None}


def learned_from(docs: dict[str, ReviewFile], names_: dict) -> dict:
    """What a run would learn from and score on; equal to the newest model's means there is nothing new."""
    return {"reviews": {v: d.revision for v, d in sorted(docs.items())}, "names": names_hash(names_)}


def overview(root: Path, key: str) -> dict:
    """Everything the Overview page shows, except the state of a run (learn.state)."""
    task = tasks.load(root, key)
    if task is None:
        raise FileNotFoundError(f"{tasks.TASKS}/{key}.json")
    docs, unreadable = read_reviews(root, task)
    usable = {v: d for v, d in docs.items() if reviews.left_out(d) is None}
    done = [d for d in docs.values() if reviews.status(d) == "reviewed"]
    test_ids = {e.video_id for e in task.episodes if e.test}
    test = {v: d for v, d in usable.items() if v in test_ids}
    index = {e.video_id: e.episode_index for e in task.episodes}
    grouped = task.labels_by == "people"
    numbers, current = tasks.model_numbers(root, key), tasks.current_model(root, key)
    try:
        listed, names_problem = names.load(root, key), None
    except ValueError as err:
        listed, names_problem = {}, str(err)
    listed_now = names.add(listed, [t for d in usable.values() for _, _, t in steps_of(d)], grouped)
    resolve = names.resolver(listed_now, grouped)

    # The dataset's labels against the reviews
    kinds, renamed, labelled = Counter(), Counter(), 0
    for v, doc in usable.items():
        given = given_labels(root, v)
        if given is None:
            continue
        labelled += 1
        for kind, before, after in label_errors(given, doc):
            kinds[kind] += 1
            if kind == "wrong_name":
                renamed[before, after] += 1
    by_draft = defaultdict(list)
    for v, doc in usable.items():
        if doc.prediction_set:
            by_draft[draft_name(v, doc.prediction_set.file)].append(fixes(doc))

    rows = [{"name": "Dataset labels", "number": None, "scores": scores(test, lambda v: given_labels(root, v), resolve)},
            {"name": "Claude", "number": None, "scores": scores(test, lambda v: claude_labels(root, v), resolve)},
            {"name": AI_DRAFTS, "number": None, "scores": scores(test, lambda v: ai_labels(root, key, v), resolve)}]
    rows += [{"name": f"Model {n}", "number": n, "scores": scores(test, lambda v, n=n: test_labels(root, key, n, v), resolve),
              "trained_on": run_file(root, key, n)["trained_on"]} for n in numbers]
    rows = [r for r in rows if r["scores"] or r["number"]]
    outcome = None
    if numbers:
        newest = run_file(root, key, numbers[-1])
        first = "Dataset labels" if any(r["name"] == "Dataset labels" for r in rows) else AI_DRAFTS  # what a first model is up against
        before = next((r for r in rows if r["number"] == newest["compared_with"]
                       and (r["number"] is not None or r["name"] == first)), None)
        if before:
            word, won, of = verdict(rows[-1]["scores"], before["scores"])
            outcome = {"verdict": word, "won": won, "of": of, "new": rows[-1]["name"], "old": before["name"],
                       "in_use": current == numbers[-1]}
    for r in rows:
        r["mean"], r["episodes"] = mean(r["scores"].values()), len(r["scores"])
        r["scores"] = {str(index[v]): s for v, s in r["scores"].items()}
        r["in_use"] = r["number"] is not None and r["number"] == current

    train = [v for v in usable if v not in test_ids]
    reason = None
    if names_problem:
        reason = names_problem
    elif len(usable) < MIN_REVIEWED:
        reason = f"Review {MIN_REVIEWED - len(usable)} more episode{'s' * (MIN_REVIEWED - len(usable) != 1)} to train the first model"
    elif len(train) < 2:
        reason = f"Review {2 - len(train)} more episode{'s' * (len(train) == 0)} that {'are' if len(train) == 0 else 'is'} not for testing"
    elif numbers and run_file(root, key, numbers[-1])["learned_from"] == learned_from(usable, listed_now):
        reason = f"No new reviews since Model {numbers[-1]}"
    given_any = any((root / "imports" / f"{e.video_id}.{tasks.DATASET}.json").exists() for e in task.episodes)
    drafted = {e.video_id for e in task.episodes if ai_labels(root, key, e.video_id)}
    seen = run_file(root, key, numbers[-1])["learned_from"]["reviews"] if numbers else {}
    uses = Counter(resolve(t) for d in usable.values() for _, _, t in steps_of(d))
    return {
        "key": key, "dataset": task.dataset, "task": task.task, "camera": task.camera, "labels_by": task.labels_by,
        "episodes": len(task.episodes), "reviewed": len(done), "new": sum(seen.get(v) != d.revision for v, d in usable.items()),
        "left_out": len(done) - len(usable), "test": sorted(index[v] for v in test), "min_test": MIN_TEST,
        "newest": numbers[-1] if numbers else None, "current": current, "blocked": reason, "verdict": outcome,
        "unreadable": unreadable, "finished": len(usable),
        "labelled": given_any, "to_review": len(drafted - set(docs)),  # AI drafts with no saved review
        "errors": {"episodes": labelled, "kinds": [[label, kinds[k]] for k, label in KINDS.items()]
                   + [["Out of order", kinds["out_of_order"]]] * bool(kinds["out_of_order"])},
        "renamed": [[a, b, n] for (a, b), n in renamed.most_common(10)],
        "fixes": [[name, len(n), sum(n) / len(n)] for name, n in sorted(by_draft.items())],
        "scores": rows, "names": [[name, uses[name], texts] for name, texts in listed_now.items()],
        "names_file": f"{names.NAMES}/{key}.json" if listed else None,
    }


def ai_labels(root: Path, key: str, video_id: str) -> PredictionFile | None:
    """The episode's newest draft made from the labelling guide."""
    path = next((p for n in reversed(tasks.ai_runs(root, key)) if (p := tasks.ai_path(root, key, n, video_id)).exists()), None)
    return PredictionFile.model_validate_json(path.read_text()) if path else None


def claude_labels(root: Path, video_id: str) -> PredictionFile | None:
    path = root / "predictions" / f"{video_id}.{tasks.CLAUDE}.json"
    return PredictionFile.model_validate_json(path.read_text()) if path.exists() else None


def draft_name(video_id: str, file: str) -> str:
    source = file.removeprefix(f"{video_id}.").removesuffix(".json")
    if source.startswith("model") and source[5:].isdecimal():
        return f"Model {source[5:]}"
    if source.startswith("ai") and source[2:].isdecimal():
        return f"AI draft {source[2:]}"
    return {tasks.DATASET: "Dataset labels", tasks.CLAUDE: "Claude"}.get(source, source)
