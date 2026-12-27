"""Prelabeling without torch: training labels from reviews, Viterbi decoding, the predicted hierarchy and scores.

Everything works in steps, the feature resolution: step t covers frames [4t, 4t+4) (features.FRAMES_PER_STEP).
Class 0 is background (between steps, or an idle span), class 1 is other (an action that is not one of the task's
steps, never training data), and classes 2 onwards are the taxonomy's subtask labels in order.
"""
import numpy as np

from . import reviews
from .features import FRAMES_PER_STEP, n_steps
from .models import PredictedSegment, PredictionFile, ReviewFile, Taxonomy, live

BACKGROUND = 0
OTHER = 1
FIRST_SUBTASK = 2
IGNORE = -1  # not reviewed yet: no loss, no score
MODEL = "vjepa21-tcn"
OTHER_TEXT = "Not part of the task"


def classes(taxonomy: Taxonomy) -> list[str]:
    return ["background", "other", *taxonomy.subtask_labels()]


def normalize(text: str) -> str:
    """Case, spacing and trailing full stops don't change a label: "Fold the bag opening. ." matches."""
    return " ".join(text.lower().split()).rstrip(". ")


def class_of(taxonomy: Taxonomy) -> dict[str, int]:
    """Normalized text -> class id, for every label and alias."""
    ids = {normalize(label): FIRST_SUBTASK + i for i, label in enumerate(taxonomy.subtask_labels())}
    return ids | {normalize(alias): ids[normalize(label)] for alias, label in taxonomy.aliases.items()}


# ---------------------------------------------------------------- training labels

def labels_from_review(doc: ReviewFile, taxonomy: Taxonomy) -> tuple[np.ndarray, list[tuple[str, str]]]:
    """One class per step, from what the reviewer decided, and the approved (id, text) pairs with no label.

    A review with no pending subtask or other segment is finished, and the whole video is labelled; otherwise
    only the reviewed stretch, up to the end of the last approved subtask or other segment. In it, approved
    subtasks get their class, approved other segments the other class (idle ones of either count as
    background), and the rest is background, except where nothing is decided yet: a pending subtask or other
    segment, an approved text with no label, or a live episode with no approved subtask. Those steps and
    everything after the stretch are IGNORE. So are a rejected step nothing replaced (wrong as given: a real step
    sits there, its name or edges unfixed) and a rejected episode nothing replaced (unusable), with everything
    inside it. A deleted segment, a rejected one the reviewer added, and one split, merged or overlapped by a live
    segment are out of the way (reviews.covered): not real, so only what replaced them counts.
    """
    reviews.refresh(doc)
    n = doc.video.num_frames
    frames = np.full(n, IGNORE, dtype=np.int64)
    alive = live(doc.segments)
    replaced = reviews.covered(doc)
    unfixed = [s for s in doc.segments if s.review.status == "rejected" and s.id not in replaced]
    unusable = [e for e in unfixed if e.level == "episode"]
    steps = [s for s in alive if s.level in ("subtask", "other") and not any(reviews.contains(e, s) for e in unusable)]
    decided = [s for s in steps if s.review.status == "approved"]
    if decided:
        finished = all(s.review.status == "approved" for s in steps)  # live steps are approved or pending
        frames[:n if finished else max(s.end_frame for s in decided)] = BACKGROUND
    decided_ids = {s.id for s in decided}
    decided_episodes = {s.parent_id for s in decided if s.level == "subtask"}
    for s in [*alive, *unfixed]:
        if (s.level == "episode" and s.id not in decided_episodes) or (
                s.level in ("subtask", "other") and s.id not in decided_ids):
            frames[s.start_frame:s.end_frame] = IGNORE
    ids, unmapped = class_of(taxonomy), []
    for s in decided:
        if s.idle or s.level == "other":
            cls = BACKGROUND if s.idle else OTHER
        else:
            cls = ids.get(normalize(s.text), IGNORE)
            if cls == IGNORE:
                unmapped.append((s.id, s.text))
        frames[s.start_frame:s.end_frame] = cls
    for e in unusable:  # a step that only partly overlaps one (a flagged layout) is not learned inside it
        frames[e.start_frame:e.end_frame] = IGNORE
    return at_step_centres(frames), unmapped


def at_step_centres(frames: np.ndarray) -> np.ndarray:
    """Per-frame classes -> one class per step, taken at the step's centre frame."""
    n = len(frames)
    return frames[np.minimum(np.arange(n_steps(n)) * FRAMES_PER_STEP + FRAMES_PER_STEP // 2, n - 1)]


def prediction_labels(pred: PredictionFile, taxonomy: Taxonomy, num_frames: int) -> tuple[np.ndarray, list[str]]:
    """One class per step from a prediction file, to score it against labels_from_review: other segments get
    the other class, subtasks their label's class (case, spacing and aliases don't matter), the rest is
    background. A subtask text not on the list gets one extra class that no review label has, so it always
    counts as wrong; those texts are returned."""
    frames = np.full(num_frames, BACKGROUND, dtype=np.int64)
    ids, unlisted = class_of(taxonomy), []
    for s in (s for s in pred.segments if s.level == "other"):
        frames[s.start_frame:s.end_frame] = OTHER
    for s in (s for s in pred.segments if s.level == "subtask"):
        cls = ids.get(normalize(s.text))
        if cls is None:
            unlisted.append(s.text)
            cls = len(classes(taxonomy))
        frames[s.start_frame:s.end_frame] = cls
    return at_step_centres(frames), unlisted


# ---------------------------------------------------------------- decoding

def runs(labels: np.ndarray) -> list[tuple[int, int, int]]:
    """(class, first step, end step) for each run of equal labels."""
    if len(labels) == 0:
        return []
    cuts = np.flatnonzero(np.diff(labels)) + 1
    starts, ends = np.r_[0, cuts], np.r_[cuts, len(labels)]
    return [(int(labels[s]), int(s), int(e)) for s, e in zip(starts, ends)]


def fit_priors(label_seqs: list[np.ndarray], n_classes: int) -> dict:
    """Step counts, mean run lengths and run-to-run transition counts per class; IGNORE breaks runs apart."""
    steps, trans = np.zeros(n_classes), np.zeros((n_classes, n_classes))
    lengths = [[] for _ in range(n_classes)]
    for labels in label_seqs:
        rs = runs(labels)
        for c, s, e in rs:
            if c != IGNORE:
                steps[c] += e - s
                lengths[c].append(e - s)
        for (a, _, _), (b, _, _) in zip(rs, rs[1:]):
            if IGNORE not in (a, b):
                trans[a, b] += 1
    return {"steps": steps.tolist(), "mean_len": [float(np.mean(x)) if x else 0.0 for x in lengths],
            "transitions": trans.tolist()}


def log_transitions(priors: dict) -> np.ndarray:
    """A hidden Markov model's step-to-step log probabilities: a class stays with 1 - 1/mean run length, and
    leaves in proportion to the counted transitions plus one, among classes seen in training."""
    seen = np.array(priors["steps"]) > 0
    leave = 1 / np.maximum(np.array(priors["mean_len"]), 1)
    switch = (np.array(priors["transitions"]) + 1) * np.outer(seen, seen)
    np.fill_diagonal(switch, 0)
    switch = switch / np.maximum(switch.sum(axis=1, keepdims=True), 1e-12)
    a = leave[:, None] * switch + np.diag(1 - leave)
    with np.errstate(divide="ignore"):
        return np.where(np.outer(seen, seen), np.log(a), -np.inf)


def viterbi(log_emission: np.ndarray, log_trans: np.ndarray) -> np.ndarray:
    """The most likely class path for [T, K] log emissions, starting anywhere."""
    t_len, k = log_emission.shape
    score, back = log_emission[0].copy(), np.zeros((t_len, k), dtype=np.int64)
    for t in range(1, t_len):
        cand = score[:, None] + log_trans  # [from, to]
        back[t] = cand.argmax(axis=0)
        score = cand[back[t], np.arange(k)] + log_emission[t]
    path = np.empty(t_len, dtype=np.int64)
    path[-1] = score.argmax()
    for t in range(t_len - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    return path


def decode(probs: np.ndarray, priors: dict) -> np.ndarray:
    """The class per step: Viterbi over the head's log posteriors. A class with no training steps is never
    predicted. Posteriors are not divided by class frequency, as a hybrid HMM would: on held-out footage that
    turned background, the most frequent class, into rare steps (frame accuracy 62 -> 47; 67 without it)."""
    seen = np.array(priors["steps"]) > 0
    return viterbi(np.where(seen, np.log(np.maximum(probs, 1e-12)), -np.inf), log_transitions(priors))


# ---------------------------------------------------------------- the predicted hierarchy

def prediction(video_id: str, path: np.ndarray, probs: np.ndarray, taxonomy: Taxonomy, num_frames: int,
               version: str) -> PredictionFile:
    """Subtasks from the decoded path, grouped into episodes and cycles by the taxonomy's order, and other segments.

    A new episode starts when the episode type changes or the step goes back in its episode's order (step 7,
    then step 1). A new cycle starts when the episode type goes back in its cycle's order, or after other
    (the packer leaves to fetch a new stack): other between episodes becomes one other segment, outside every
    cycle as the hierarchy rules require. Other inside an episode, with its steps going on after it, is left as
    a gap. Each episode and cycle spans its children, so containment always holds.
    Confidence: a segment's mean posterior for its class; an episode's or cycle's, the mean of its children.
    """
    place = {}  # class id -> (cycle type, episode type, position in the episode)
    for ci, cycle in enumerate(taxonomy.cycles):
        for ei, episode in enumerate(cycle.episodes):
            for si, label in enumerate(episode.subtasks):
                place[FIRST_SUBTASK + len(place)] = (ci, ei, si)

    def frame(step):
        return min(step * FRAMES_PER_STEP, num_frames)

    def other(spans):  # other runs with only background between them: one segment
        steps = np.concatenate([np.arange(s, e) for s, e in spans])
        return PredictedSegment(level="other", start_frame=frame(spans[0][0]), end_frame=frame(spans[-1][1]),
                                text=OTHER_TEXT, confidence=round(float(probs[steps, OTHER].mean()), 3))

    cycles = []  # [cycle type, [episode]]; episode = [episode type, last position, [subtask]]
    others, waiting = [], []  # waiting: other runs not placed yet
    for c, s, e in runs(path):
        if c == BACKGROUND:
            continue
        if c == OTHER:
            waiting.append((s, e))
            continue
        ci, ei, si = place[c]
        sub = PredictedSegment(level="subtask", start_frame=frame(s), end_frame=frame(e),
                               text=classes(taxonomy)[c], confidence=round(float(probs[s:e, c].mean()), 3))
        last = cycles[-1][1][-1] if cycles else None
        split = bool(waiting) and not (last and last[0] == (ci, ei) and si >= last[1])
        if split:
            others.append(other(waiting))
        waiting = []
        if split or not cycles or cycles[-1][0] != ci or ei < cycles[-1][1][-1][0][1]:
            cycles.append([ci, []])
        episodes = cycles[-1][1]
        if not episodes or episodes[-1][0] != (ci, ei) or si < episodes[-1][1]:
            episodes.append([(ci, ei), si, []])
        episodes[-1][1] = si
        episodes[-1][2].append(sub)

    def parent(level, text, children):
        return PredictedSegment(level=level, start_frame=children[0].start_frame, end_frame=children[-1].end_frame,
                                text=text, confidence=round(float(np.mean([c.confidence for c in children])), 3))

    if waiting:
        others.append(other(waiting))
    segments = others
    for ci, episodes in cycles:
        eps = [parent("episode", taxonomy.cycles[ci].episodes[ei].text, subs) for (_, ei), _, subs in episodes]
        segments += [parent("cycle", taxonomy.cycles[ci].text, eps), *eps,
                     *(sub for _, _, subs in episodes for sub in subs)]
    return PredictionFile(video_id=video_id, model=MODEL, version=version, segments=segments)


# ---------------------------------------------------------------- scores

def scores(pred: np.ndarray, truth: np.ndarray) -> dict[str, float]:
    """Frame accuracy (MoF), Edit and F1@{10,25,50} in percent, on steps whose truth is known. Edit and F1
    leave out background segments, as in MS-TCN's evaluation."""
    known = truth != IGNORE
    p, g = pred[known], truth[known]
    p_seg = [r for r in runs(p) if r[0] != BACKGROUND]
    g_seg = [r for r in runs(g) if r[0] != BACKGROUND]
    out = {"MoF": 100 * float(np.mean(p == g)) if len(g) else 0.0, "Edit": _edit(p_seg, g_seg)}
    for k in (10, 25, 50):
        out[f"F1@{k}"] = _f1(p_seg, g_seg, k / 100)
    return out


def bootstrap(stat, n: int, resamples: int = 2000, seed: int = 0) -> tuple[float, float] | None:
    """The 95% interval (2.5th to 97.5th percentile) of stat over episode-level resamples, seeded so it repeats (Dec 17
    R5). stat takes an array of n episode indices drawn with replacement and returns a number, or None where it is
    undefined (say, no boundary errors in that resample); None if it never is defined."""
    rng = np.random.default_rng(seed)
    vals = [v for v in (stat(rng.integers(0, n, n)) for _ in range(resamples)) if v is not None]
    if not vals:
        return None
    lo, hi = np.percentile(vals, [2.5, 97.5])
    return float(lo), float(hi)


def _edit(p_seg, g_seg) -> float:
    a, b = [c for c, _, _ in p_seg], [c for c, _, _ in g_seg]
    if not a and not b:
        return 100.0
    d = np.arange(len(b) + 1, dtype=float)
    for i, x in enumerate(a, 1):
        prev, d[0] = d.copy(), i
        for j, y in enumerate(b, 1):
            d[j] = min(prev[j] + 1, d[j - 1] + 1, prev[j - 1] + (x != y))
    return 100 * (1 - d[-1] / max(len(a), len(b)))


def _f1(p_seg, g_seg, overlap) -> float:
    tp = hits(p_seg, g_seg, overlap)
    precision, recall = tp / max(len(p_seg), 1), tp / max(len(g_seg), 1)
    return 100 * 2 * precision * recall / (precision + recall) if tp else 0.0


def hits(p_seg, g_seg, overlap) -> int:
    """Predicted segments (class, start, end) matched one-to-one to a true segment of the same class whose overlap
    (IoU) is at least overlap. Give every segment the same class to match by time alone."""
    hit = [False] * len(g_seg)
    tp = 0
    for c, s, e in p_seg:
        ious = [max(0, min(e, ge) - max(s, gs)) / (max(e, ge) - min(s, gs)) if gc == c else 0.0
                for gc, gs, ge in g_seg]
        best = int(np.argmax(ious)) if ious else -1
        if best >= 0 and ious[best] >= overlap and not hit[best]:
            hit[best], tp = True, tp + 1
    return tp
