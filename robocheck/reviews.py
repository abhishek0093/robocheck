"""Hierarchy rules, edits and the review view: the one implementation the review app, save and export share.

Rules (parent design data contract plus eng review D5, D6, D8, D10):
- every range lies in [0, num_frames); end past the video end is flagged
- rejected segments are ignored by every rule below (D5)
- same-level live segments never overlap anywhere in the video (D10)
- a subtask's parent is the single live episode that fully contains it; none or several is an error (D6)
- an episode's parent is the single live cycle that fully contains it, or none; a partial overlap is an error
- an "other" segment may not overlap a live cycle or episode
Rule breakers are kept and flagged with validation_error, never dropped (D8).

Decisions are reversible: a rejected segment can be reshaped freely (it is outside the rules) and restored to
pending or approved, which brings it back under the rules, so a restore that would break one is blocked with
the fix. Idle marks a subtask or other segment where nothing useful happens; it is a label, not a rejection.
"""
import json
import os
import secrets
import statistics
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ValidationError

from typing import get_args

from .models import (IDLE_LEVELS, Comment, EpisodeRecord, ErrorType, Original, PredictionFile, Provenance, Review, ReviewFile, Segment,
                     VideoInfo, live)

LEVEL_NAMES = {"cycle": "Cycle", "episode": "Episode", "subtask": "Subtask", "other": "Other"}
PARENT_LEVEL = {"subtask": "episode", "episode": "cycle"}


class BlockedEdit(Exception):
    """An edit that would add a rule violation (design review D14). The message names the fix."""


class LoadError(ValueError):
    """A reviews or prediction file that can't be read. The message says where and why (eng D8, DX-3)."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def contains(outer: Segment, inner: Segment) -> bool:
    return outer.start_frame <= inner.start_frame and inner.end_frame <= outer.end_frame


def overlaps(a: Segment, b: Segment) -> bool:
    return a.start_frame < b.end_frame and b.start_frame < a.end_frame


def by_time(segments):
    return sorted(segments, key=lambda s: (s.start_frame, s.end_frame, s.id))


# ---------------------------------------------------------------- revision 0

def from_prediction(pred: PredictionFile, num_frames: int, fps: float, file_name: str) -> ReviewFile:
    """Revision 0: every predicted segment, pending, with ids in time order per level and parents by containment."""
    counters = {"cycle": 0, "episode": 0, "subtask": 0, "other": 0}
    segments = []
    for p in sorted(pred.segments, key=lambda p: (p.start_frame, p.end_frame)):
        counters[p.level] += 1
        segments.append(Segment(
            id=f"{p.level[0]}{counters[p.level]:03d}",
            level=p.level, start_frame=p.start_frame, end_frame=p.end_frame, text=p.text, outcome=p.outcome,
            provenance=Provenance(model=pred.model, version=pred.version, confidence=p.confidence),
            review=Review(original=Original(start_frame=p.start_frame, end_frame=p.end_frame, text=p.text,
                                            outcome=p.outcome)),
        ))
    doc = ReviewFile(video=VideoInfo(video_id=pred.video_id, fps=fps, num_frames=num_frames),
                     prediction_set={"file": file_name, "model": pred.model, "version": pred.version},
                     segments=segments)
    refresh(doc)
    return doc


def empty_review(video_id: str, num_frames: int, fps: float) -> ReviewFile:
    return ReviewFile(video=VideoInfo(video_id=video_id, fps=fps, num_frames=num_frames), segments=[])


def load(path: Path) -> ReviewFile:
    """Raises LoadError; callers show the error state (eng D8)."""
    return read_model(path, ReviewFile)


def read_model(path: Path, model: type[BaseModel]):
    """Parse a JSON file into model; any failure is a LoadError saying where (line, segment, field) and why."""
    try:
        data = json.loads(path.read_text())
    except UnicodeDecodeError as err:
        raise LoadError(f"not UTF-8 text (byte {err.start})") from err
    except json.JSONDecodeError as err:
        raise LoadError(f"not valid JSON at line {err.lineno}, column {err.colno}") from err
    try:
        return model.model_validate(data)
    except ValidationError as err:
        raise LoadError(_validation_reason(err, data)) from err


def _validation_reason(err: ValidationError, data) -> str:
    """The first validation error in reviewer terms: "segment c001: idle can only mark ...". Pydantic locates a
    segment by its list index, so the id comes from the raw JSON (prediction segments have none: "segment 4")."""
    first = err.errors()[0]
    loc, msg = list(first["loc"]), first["msg"].removeprefix("Value error, ")
    where = ""
    if len(loc) >= 2 and loc[0] == "segments" and isinstance(loc[1], int):
        raw = data.get("segments") if isinstance(data, dict) else None
        item = raw[loc[1]] if isinstance(raw, list) and loc[1] < len(raw) else None
        seg_id = item.get("id") if isinstance(item, dict) else None
        where, loc = (f"segment {seg_id}" if isinstance(seg_id, str) else f"segment {loc[1] + 1}"), loc[2:]
    field = ".".join(str(part) for part in loc)
    place = ", ".join(part for part in (where, field) if part)
    more = f" (and {err.error_count() - 1} more)" if err.error_count() > 1 else ""
    return f"{place}: {msg}{more}" if place else f"{msg}{more}"


def save_atomic(doc: ReviewFile, path: Path) -> None:
    """Write the whole file or nothing: each writer has its own temp file next to path, renamed over it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        with open(tmp, "x", encoding="utf-8") as f:  # "x": a new file with the usual permissions
            f.write(doc.model_dump_json(indent=1))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------- rules

def timing_mismatch(doc: ReviewFile, info: dict | None) -> str | None:
    """Why a saved review no longer fits its episode record's timing ({"num_frames", "fps"}), or None. Shared by the
    server and the CLI, so a review the app refuses is never exported or trained on."""
    if info is None or (doc.video.num_frames, doc.video.fps) == (info["num_frames"], info["fps"]):
        return None
    return (f"reviews/{doc.video.video_id}.json was saved for {doc.video.num_frames} frames at {doc.video.fps} fps, "
            f"but its episode record now says {info['num_frames']} frames at {info['fps']} fps")


def assign_parents(doc: ReviewFile) -> dict[str, list[tuple[str, str | None]]]:
    """Set parent_id by containment for live segments and return the issues found, as (code, other_id) per id.

    A rejected segment moves to the single live parent that fully contains it, so the outline, the walk and
    the zoom strip nest it where it sits now. Otherwise it keeps its last parent_id while that parent (of any
    status) still contains it, which a blocked restore uses to name the fix ("Restore Episode 1.1 first"), and
    has none once it has been cropped out of it, so close-out counts never count it (ENG-1).
    """
    issues: dict[str, list[tuple[str, str | None]]] = {s.id: [] for s in doc.segments}
    alive = live(doc.segments)
    by_id = {s.id: s for s in doc.segments}
    for s in doc.segments:
        if s.review.status == "rejected" and s.level in PARENT_LEVEL:
            parents = [p for p in alive if p.level == PARENT_LEVEL[s.level] and contains(p, s)]
            last = by_id.get(s.parent_id)
            if len(parents) == 1:
                s.parent_id = parents[0].id
            elif last is None or not contains(last, s):
                s.parent_id = None
    for s in alive:
        if s.level in ("cycle", "other"):
            s.parent_id = None
            continue
        parents = [p for p in alive if p.level == PARENT_LEVEL[s.level] and contains(p, s)]
        if len(parents) == 1:
            s.parent_id = parents[0].id
            continue
        s.parent_id = None
        if len(parents) > 1:
            issues[s.id].append(("several_parents", parents[0].id))
        elif s.level == "subtask":
            only = [e for e in doc.segments if e.level == "episode"]
            if (len(only) == 1 and only[0].review.status == "rejected"
                    and (only[0].start_frame, only[0].end_frame) == (0, doc.video.num_frames)):
                s.parent_id = only[0].id  # a LeRobot episode rejected as unusable keeps its steps; nothing to fix
            else:
                issues[s.id].append(("no_parent", None))
        else:
            partial = [c for c in alive if c.level == "cycle" and overlaps(c, s)]
            if partial:
                issues[s.id].append(("partial_parent", partial[0].id))
    return issues


def find_issues(doc: ReviewFile) -> dict[str, list[tuple[str, str | None]]]:
    issues = assign_parents(doc)
    n = doc.video.num_frames
    for s in doc.segments:
        if s.end_frame > n:
            issues[s.id].append(("past_end", None))
    alive = live(doc.segments)
    for level in ("cycle", "episode", "subtask", "other"):
        widest = None  # the segment reaching furthest right so far, in start order
        for s in by_time([x for x in alive if x.level == level]):
            if widest is not None and s.start_frame < widest.end_frame:
                issues[s.id].append(("overlap", widest.id))
                issues[widest.id].append(("overlap", s.id))
            if widest is None or s.end_frame > widest.end_frame:
                widest = s
    for o in (x for x in alive if x.level == "other"):
        for t in alive:
            if t.level in ("cycle", "episode") and overlaps(o, t):
                issues[o.id].append(("other_overlap", t.id))
    return {k: sorted(set(v), key=str) for k, v in issues.items()}


def describe(code: str, other: str | None, names: dict[str, str], doc: ReviewFile) -> str:
    other_name = names.get(other, other) if other else ""
    return {
        "no_parent": "No episode contains this subtask",
        "several_parents": f"Inside more than one parent, including {other_name}",
        "partial_parent": f"Partly overlaps {other_name}",
        "past_end": f"Ends past the video end (frame {doc.video.num_frames:,})",
        "overlap": f"Overlaps {other_name}",
        "other_overlap": f"Overlaps {other_name}; other segments may not overlap cycles or episodes",
    }[code]


def refresh(doc: ReviewFile) -> dict[str, list[tuple[str, str | None]]]:
    """Re-parent by containment and rewrite every validation_error. Run after every edit (eng review D6)."""
    issues = find_issues(doc)
    names = display_names(doc)
    for s in doc.segments:
        s.validation_error = "; ".join(describe(c, o, names, doc) for c, o in issues[s.id]) or None
    return issues


# ---------------------------------------------------------------- labels and the review view

def display_labels(doc: ReviewFile, hidden: set[str] | None = None) -> dict[str, str]:
    """Position labels in time order: cycle "2", episode "2.3", subtask "2.3.4"; "–" stands for no cycle or episode.
    A doc with no cycles at all (a LeRobot episode) numbers its episodes "1", so its subtasks read "1.2", not "–.1.2".

    Only segments that are not covered take a number, so numbers match the steps a reviewer sees: a merged, split,
    deleted or replaced segment gets "" (its name is just "Subtask"). An uncovered segment whose parent is covered
    is numbered with the parentless "–." prefix."""
    hidden = covered(doc) if hidden is None else hidden
    labels: dict[str, str] = {s.id: "" for s in doc.segments if s.id in hidden}
    segs = [s for s in doc.segments if s.id not in hidden]
    numbered = {s.id for s in segs}

    def number(children, prefix):
        for i, s in enumerate(by_time(children), start=1):
            labels[s.id] = f"{prefix}{i}"

    def orphans(level):
        return [s for s in segs if s.level == level and s.parent_id not in numbered]

    number([s for s in segs if s.level == "cycle"], "")
    number([s for s in segs if s.level == "other"], "")
    for c in [s for s in segs if s.level == "cycle"]:
        number([s for s in segs if s.level == "episode" and s.parent_id == c.id], f"{labels[c.id]}.")
    number(orphans("episode"), "–." if any(s.level == "cycle" for s in doc.segments) else "")
    for e in [s for s in segs if s.level == "episode"]:
        number([s for s in segs if s.level == "subtask" and s.parent_id == e.id], f"{labels[e.id]}.")
    number(orphans("subtask"), "–.")
    return labels


def display_names(doc: ReviewFile, hidden: set[str] | None = None) -> dict[str, str]:
    labels = display_labels(doc, hidden)
    return {s.id: f"{LEVEL_NAMES[s.level]} {labels[s.id]}".strip() for s in doc.segments}


def is_edited(s: Segment) -> bool:
    o = s.review.original
    return o is not None and (o.start_frame, o.end_frame, o.text, o.outcome) != (s.start_frame, s.end_frame, s.text,
                                                                                 s.outcome)


def covered(doc: ReviewFile) -> set[str]:
    """Rejected segments that are out of the way: a live same-level segment overlaps them by a frame or more,
    a segment was split or merged from them, a reviewer added them (review.original is None; rejecting is how an
    added segment is deleted, ENG-2), or they were deleted (not a real step). The screen draws these as a thin
    bar, gives them no number and the walk and counts skip them; an uncovered rejected segment, a model's
    prediction nothing replaced, stays visible and walkable so it can be restored."""
    alive = live(doc.segments)
    split_from = {d for s in doc.segments for d in s.review.derived_from}
    return {s.id for s in doc.segments if s.review.status == "rejected"
            and (s.review.deleted or s.review.original is None or s.id in split_from
                 or any(o.level == s.level and overlaps(o, s) for o in alive))}


def changes(doc: ReviewFile, label=lambda text: text) -> dict:
    """What the reviewer did to the predicted subtasks (those with review.original), each counted once:
    deleted, replaced (rejected and split or merged into others), rejected, pending, approved as predicted, or
    edited (approved with other frames, text or outcome). An edited subtask also counts toward edges_moved, renamed
    and/or rerated (its outcome changed); label maps a text to its canonical label, so an alias is not a rename. shift_s: the median
    |current - original| of the moved edges, in seconds. Live subtasks without an original are added by the
    reviewer, or pieces of a split or merge (derived_from set); idle marks are neither."""
    split_from = {d for s in doc.segments for d in s.review.derived_from}
    out = dict.fromkeys(["predicted", "as_predicted", "edited", "edges_moved", "renamed", "deleted", "replaced",
                         "rerated", "rejected", "pending", "added", "pieces"], 0)
    shifts = []
    for s in (s for s in doc.segments if s.level == "subtask"):
        o, status = s.review.original, s.review.status
        if o is None:
            if status != "rejected" and not s.idle:
                out["pieces" if s.review.derived_from else "added"] += 1
            continue
        out["predicted"] += 1
        moved = [abs(a - b) for a, b in ((s.start_frame, o.start_frame), (s.end_frame, o.end_frame)) if a != b]
        renamed = label(s.text) != label(o.text)
        rerated = s.outcome != o.outcome
        if status == "rejected":
            out["deleted" if s.review.deleted else "replaced" if s.id in split_from else "rejected"] += 1
        elif status == "pending":
            out["pending"] += 1
        elif moved or renamed or rerated:
            out["edited"] += 1
            out["edges_moved"] += bool(moved)
            out["renamed"] += renamed
            out["rerated"] += rerated
            shifts += moved
        else:
            out["as_predicted"] += 1
    out["shift_s"] = statistics.median(shifts) / doc.video.fps if shifts else None
    return out


BOUNDARY_S = 1.0  # an edge moved by more than this many seconds is a boundary error (audit rubric, Dec 17 R1)
UNRESOLVED = "unresolved"  # a predicted subtask still pending, or rejected with nothing in its place: no type yet
GRANULARITY = "granularity"  # split or merged into pieces: reported, not an error


def compared_with(doc: ReviewFile) -> dict[str, Segment]:
    """Each predicted subtask whose review kept a step in its place, mapped to the step it is compared with (Dec 17
    R1): an approved one to itself, with its current frames and text; a rejected one (not deleted, split or merged)
    to the live subtask the reviewer drew over it, the one overlapping it most. Pending ones, and rejected ones with
    nothing in their place, are left out."""
    subs = [s for s in doc.segments if s.level == "subtask"]
    split_from = {d for s in subs for d in s.review.derived_from}
    drawn = [a for a in live(subs) if not a.idle and a.review.original is None and not a.review.derived_from]
    out = {}
    for s in subs:
        if s.review.original is None or s.review.status == "pending":
            continue
        if s.review.status == "approved":
            out[s.id] = s
            continue
        if s.review.deleted or s.id in split_from:
            continue
        over = [a for a in drawn if overlaps(a, s)]
        if over:
            out[s.id] = max(over, key=lambda a: min(a.end_frame, s.end_frame) - max(a.start_frame, s.start_frame))
    return out


def edge_shifts(s: Segment, target: Segment, fps: float) -> list[float]:
    """How far, in seconds, each edge of a predicted subtask's original moved to the step it is compared with."""
    o = s.review.original
    return [abs(target.start_frame - o.start_frame) / fps, abs(target.end_frame - o.end_frame) / fps]


def derived_errors(doc: ReviewFile, label=lambda text: text) -> dict[str, list[str]]:
    """The label mistakes each subtask's review record shows (Dec 17 R1), before any Review.error_type override.
    [] means correct. Predicted subtasks (review.original set):
    - pending, or rejected with nothing overlapping it in its place: [UNRESOLVED];
    - deleted (not a real step): invented; split or merged into pieces: granularity;
    - otherwise compared with the step in its place (compared_with): wrong_name when the label changed, boundary
      when an edge moved by more than BOUNDARY_S.
    A live subtask the reviewer added is missed, unless it replaces a rejected prediction it overlaps. Split and
    merge pieces and idle marks carry nothing: the predicted subtask they came from holds the type. label maps a
    text to its canonical label, so an alias is not a rename."""
    subs = [s for s in doc.segments if s.level == "subtask"]
    split_from = {d for s in subs for d in s.review.derived_from}
    targets = compared_with(doc)
    replacements = {t.id for sid, t in targets.items() if t.id != sid}
    out = {}
    for s in subs:
        o = s.review.original
        if o is None:
            missed = s.review.status != "rejected" and not s.idle and not s.review.derived_from
            out[s.id] = ["missed"] if missed and s.id not in replacements else []
        elif s.review.status == "rejected" and s.review.deleted:
            out[s.id] = ["invented"]
        elif s.id in split_from and s.review.status == "rejected":
            out[s.id] = [GRANULARITY]
        elif s.id not in targets:
            out[s.id] = [UNRESOLVED]
        else:
            out[s.id] = changed_kinds(s, targets[s.id], doc.video.fps, label)
    return out


def changed_kinds(s: Segment, target: Segment, fps: float, label=lambda text: text) -> list[str]:
    """What comparing a predicted subtask's original with the step in its place shows: wrong_name when the label
    changed, boundary when an edge moved by more than BOUNDARY_S."""
    return (["wrong_name"] if label(target.text) != label(s.review.original.text) else []) + \
        (["boundary"] if max(edge_shifts(s, target, fps)) > BOUNDARY_S else [])


def mistake_preview(doc: ReviewFile) -> dict[str, list[str]]:
    """derived_errors for the label mistake line: a pending predicted subtask the reviewer already renamed or moved also
    shows what that edit will count as once decided, after UNRESOLVED (the audit still refuses it)."""
    out = derived_errors(doc)
    for s in doc.segments:
        if s.level == "subtask" and s.review.status == "pending" and s.review.original is not None:
            out[s.id] = [UNRESOLVED, *changed_kinds(s, s, doc.video.fps)]
    return out


def errors(doc: ReviewFile, label=lambda text: text) -> dict[str, list[str]]:
    """derived_errors with each reviewer's choice applied: a Review.error_type replaces the derived list ("none":
    no mistake), except on a subtask still unresolved, which needs a decision first."""
    out = derived_errors(doc, label)
    for s in doc.segments:
        chosen = s.review.error_type
        if s.id in out and chosen is not None and out[s.id] != [UNRESOLVED]:
            out[s.id] = [] if chosen == "none" else [chosen]
    return out


def walk_order(doc: ReviewFile, level: str, hidden: set[str] | None = None) -> list[str]:
    """Guided walk (design review D6), including uncovered rejected segments; covered ones are skipped."""
    hidden = covered(doc) if hidden is None else hidden
    walkable = [s for s in doc.segments if s.id not in hidden]
    if level in ("cycle", "episode"):
        return [s.id for s in by_time([s for s in walkable if s.level in (level, "other")])]
    units = []  # (start, [ids]) in time order: an episode's subtasks then its close-out row
    for e in (s for s in live(doc.segments) if s.level == "episode"):
        kids = by_time([s for s in walkable if s.level == "subtask" and s.parent_id == e.id and contains(e, s)])
        units.append((e.start_frame, [k.id for k in kids] + [e.id]))
    placed = {i for _, ids in units for i in ids}
    for s in by_time(walkable):
        if s.level in ("other", "subtask") and s.id not in placed:
            units.append((s.start_frame, [s.id]))
    return [i for _, ids in sorted(units, key=lambda u: u[0]) for i in ids]


def counts(doc: ReviewFile, hidden: set[str] | None = None) -> dict[str, list[int]]:
    """[decided, total] per level, for the video list and the header chips. Covered segments are left out, so a
    merge, split or delete never inflates "decided"."""
    hidden = covered(doc) if hidden is None else hidden
    out = {}
    for level in ("cycle", "episode", "subtask"):
        segs = [s for s in doc.segments if s.level == level and s.id not in hidden]
        out[level] = [sum(s.review.status != "pending" for s in segs), len(segs)]
    return out


def child_counts(doc: ReviewFile, hidden: set[str]) -> dict[str, list[int]]:
    """[decided, total] children per cycle and episode, leaving out covered ones: what a close-out row shows."""
    children = {}
    for p in doc.segments:
        if p.level in ("cycle", "episode"):
            kids = [s for s in doc.segments if s.parent_id == p.id and s.id not in hidden]
            children[p.id] = [sum(s.review.status != "pending" for s in kids), len(kids)]
    return children


def view(doc: ReviewFile) -> dict:
    """Everything the screen derives from the document, computed once here so screen and export agree."""
    hidden = covered(doc)
    labels = display_labels(doc, hidden)
    children = child_counts(doc, hidden)
    subtask_walk = walk_order(doc, "subtask", hidden)
    by_id = {s.id: s for s in doc.segments}
    return {
        "labels": labels,
        "edited": {s.id: is_edited(s) for s in doc.segments},
        "walk": {lvl: walk_order(doc, lvl, hidden) for lvl in ("cycle", "episode")} | {"subtask": subtask_walk},
        "counts": counts(doc, hidden),
        "children": children,
        "errors": sum(s.validation_error is not None for s in doc.segments),
        "covered": sorted(hidden),
        "first_pending": next((i for i in subtask_walk if by_id[i].review.status == "pending"), None),
        "mistakes": mistake_preview(doc),  # per subtask, before Review.error_type (the "From your edits" choice)
    }


def status(doc: ReviewFile) -> str:
    """"not-started" (never saved), "in-progress" (steps still pending) or "reviewed" (every step decided, or the
    episode rejected as unusable): the one rule the picker, Next episode, the Overview and training share."""
    if doc.revision == 0:
        return "not-started"
    done, total = counts(doc)["subtask"]
    return "reviewed" if rejected_episode(doc) or (total > 0 and done == total) else "in-progress"


def rejected_episode(doc: ReviewFile) -> bool:
    """A LeRobot episode the reviewer rejected as a whole: it is unusable, whatever its steps say."""
    episodes = [s for s in doc.segments if s.level == "episode"]
    return len(episodes) == 1 and episodes[0].review.status == "rejected"


def left_out(doc: ReviewFile) -> str | None:
    """Why a LeRobot episode's review neither trains nor scores a model, or None when it does both."""
    if status(doc) != "reviewed":
        return "not finished"
    if rejected_episode(doc):
        return "episode rejected"
    if not any(s.level == "subtask" and s.review.status == "approved" and not s.idle for s in doc.segments):
        return "no approved steps"
    return None


# ---------------------------------------------------------------- edits

def _next_human_id(doc: ReviewFile) -> str:
    nums = [int(s.id[1:]) for s in doc.segments if s.id.startswith("h") and s.id[1:].isdecimal()]
    return f"h{max(nums, default=0) + 1:03d}"


def _human(doc, level, start, end, text, derived_from=(), idle=False, outcome=None):
    return Segment(id=_next_human_id(doc), level=level, start_frame=start, end_frame=end, text=text, idle=idle,
                   outcome=outcome,
                   provenance=Provenance(model="human", version=""),
                   review=Review(original=None, derived_from=list(derived_from)))


def _blocked_message(code, other, seg_id, target_id, before_doc, names):
    """Turn the first new violation into a message that names the fix (design review D14)."""
    before = {s.id: s for s in before_doc.segments}
    seg = before.get(seg_id)
    if code == "other_overlap" and seg_id != target_id and seg is not None:
        # A cycle or episode pushed over an other segment: the other one is what is in the way (plan 2026-10-12 B).
        return f"{names[seg_id]} ({_frames(seg)}) sits between the cycles; delete it first (⌘⌫)"
    if code in ("no_parent", "partial_parent") and seg_id != target_id and seg is not None:
        return f"{names[seg_id]} would fall outside; move it first"
    if code == "no_parent" and seg is not None and seg.parent_id:
        return f"Extend {names[seg.parent_id]} first"
    if code == "no_parent":
        return "Move it inside an episode first"
    if code == "partial_parent":
        return f"Extend {names.get(other, 'the cycle')} first"
    if code == "past_end":
        return f"Frames must stay between 0 and {before_doc.video.num_frames:,}"
    if code in ("overlap", "other_overlap"):
        return f"Would overlap {names.get(other, 'a neighbour')}; move that boundary first"
    return f"Would put {names.get(seg_id, 'a segment')} in more than one parent"


_MISSING = object()


def _field(edit: dict, name: str, kind: type, default=_MISSING):
    """One edit field, type-checked: a wrong or missing field is the client's mistake (422 naming the field),
    never an internal error, so the server need not catch KeyError or TypeError around apply_edit (ENG-4)."""
    if name not in edit or (edit[name] is None and default is not _MISSING):
        if default is _MISSING:
            raise BlockedEdit(f"Malformed edit: {name} is missing")
        return default
    value = edit[name]
    if kind is bool and not isinstance(value, bool):
        raise BlockedEdit(f"{name} must be true or false")
    if kind is int and (isinstance(value, bool) or not isinstance(value, int)):
        raise BlockedEdit(f"Malformed edit: {name} must be a whole frame number")
    if kind is str and not isinstance(value, str):
        raise BlockedEdit(f"Malformed edit: {name} must be text")
    return value


def _frames(s: Segment) -> str:
    """A range as the reviewer sees it: first and last frame (ends are exclusive in the file)."""
    return f"frames {s.start_frame:,} to {s.end_frame - 1:,}"


def _side_message(target: Segment, n: Segment, name: str) -> str:
    """How to crop target clear of a same-level neighbour, in frames that [ and ] can follow literally:
    [ starts at the frame on screen, ] ends after it (ENG-5)."""
    if target.start_frame <= n.start_frame and n.end_frame <= target.end_frame:
        return f"Would cover {name} ({_frames(n)}); crop this one to one side of it first"
    if n.start_frame <= target.start_frame and target.end_frame <= n.end_frame:
        return f"Sits inside {name} ({_frames(n)}); move this one outside it first"
    if n.start_frame > target.start_frame:  # the neighbour starts inside this one
        last = n.start_frame - 1
        return (f"Would overlap {name}, which starts at frame {n.start_frame:,}; "
                f"this one's last frame must be {last:,} or earlier (] on frame {last:,})")
    return (f"Would overlap {name}, whose last frame is {n.end_frame - 1:,}; "
            f"start this one at frame {n.end_frame:,} or later ([ on frame {n.end_frame:,})")


def _restore_message(added, target_id: str, before_doc: ReviewFile, after_doc: ReviewFile, names: dict) -> str:
    """Why a rejected segment can't come back, as the fix on the segment the reviewer holds. Ranked, not sorted
    by issue code (ENG-9): a split original first (no crop can clear its pieces), then a same-level overlap
    (the earliest-starting neighbour, the one the crop guide outlines first), then a missing parent, then a
    clash with another level."""
    target = next(s for s in after_doc.segments if s.id == target_id)
    before = {s.id: s for s in before_doc.segments}
    others = [s for s in live(after_doc.segments) if s.id != target_id]
    pieces = by_time([s for s in others if target_id in s.review.derived_from])
    merged = [p for p in pieces if len(p.review.derived_from) > 1]
    if merged:
        return f"Merged into {names[merged[0].id]}; reject it first (or ⌘Z the merge)"
    if pieces:
        labels = display_labels(before_doc)
        named = [names[pieces[0].id]] + [labels[p.id] for p in pieces[1:]]
        which = " and ".join(named) if len(named) == 2 else ", ".join(named)
        them = {1: "it", 2: "both"}.get(len(pieces), "them")  # a piece may have been rejected already
        return f"Split into {which}; reject {them} first (or ⌘Z the split)"
    same = by_time([s for s in others if s.level == target.level and overlaps(s, target)])
    if same:
        return _side_message(target, same[0], names[same[0].id])
    codes = {code for i, (code, _) in added if i == target_id}
    if "no_parent" in codes:
        parent = before.get(before[target_id].parent_id)
        if (parent is not None and parent.review.status == "rejected" and contains(parent, before[target_id])
                and parent.id not in covered(before_doc)):
            return f"Restore {names[parent.id]} first (Esc selects it)"
        return "Move it inside an episode first"
    for i, (code, other) in added:  # a clash with another level, whichever side the flag landed on
        x = other if i == target_id else i
        if x in before and x != target_id:
            return f"Would overlap {names[x]} ({_frames(before[x])}); crop this one first"
    i, (code, other) = added[0]
    return f"{names.get(i, 'This segment')}: {describe(code, other, names, after_doc)}"


PUSH_LEVELS = ("subtask", "other")  # levels that trim and merge; every level pushes (plan 2026-10-12 B)


def _sibling(doc: ReviewFile, seg: Segment, after: bool) -> Segment | None:
    """The live segment of the same level and parent right after (or before) seg in time order."""
    sibs = [s for s in live(doc.segments) if s.id != seg.id and s.level == seg.level and s.parent_id == seg.parent_id]
    if after:
        later = [s for s in sibs if s.start_frame >= seg.end_frame]
        return min(later, key=lambda s: (s.start_frame, s.end_frame), default=None)
    earlier = [s for s in sibs if s.end_frame <= seg.start_frame]
    return max(earlier, key=lambda s: (s.end_frame, s.start_frame), default=None)


def _push_neighbours(doc: ReviewFile, target: Segment, start: int, end: int, names: dict, shrunk) -> None:
    """Shared boundaries: moving an edge into the next (or previous) sibling moves that sibling's touching edge,
    as long as it keeps a frame. Moving an edge away never pulls a sibling along. Cycles and episodes share their
    boundaries too (plan 2026-10-12 B): their children follow by containment, and one left straddling the new
    boundary blocks the edit through the rule check."""
    nxt, prv = _sibling(doc, target, after=True), _sibling(doc, target, after=False)
    merges = target.level in PUSH_LEVELS

    def cover(n: Segment, select: str) -> str:
        if merges:
            return f"Would cover {names[n.id]}; {select}press M to merge them"
        return f"Would cover {names[n.id]} completely; it must keep a frame"

    if nxt is not None and end > nxt.start_frame:
        if end >= nxt.end_frame:
            raise BlockedEdit(cover(nxt, ""))
        nxt.start_frame = end
        shrunk(nxt)
    if prv is not None and start < prv.end_frame:
        if start <= prv.start_frame:
            raise BlockedEdit(cover(prv, "select it and "))
        prv.end_frame = start
        shrunk(prv)


def _trim_siblings(doc: ReviewFile, level: str, start: int, end: int, names: dict, user: str) -> None:
    """Make room for a new segment over [start, end): each live segment of its level that overlaps loses only the
    frames the new one covers (its tail, or its head). One the new segment would cover completely is refused."""
    if level not in PUSH_LEVELS:
        raise BlockedEdit("Only subtasks and other segments can be placed between others")
    for s in live(doc.segments):
        if s.level != level or not (s.start_frame < end and start < s.end_frame):
            continue
        if start <= s.start_frame and s.end_frame <= end:
            raise BlockedEdit(f"Would cover {names[s.id]} completely; leave it at least one frame")
        if s.start_frame < start:
            s.end_frame = start
        else:
            s.start_frame = end
        if s.review.status != "pending":
            s.review.reviewer, s.review.reviewed_at = user, now()


def lock_problem(doc: ReviewFile, record: EpisodeRecord) -> str | None:
    """Why a document can't be the review of this LeRobot episode, or None. The dataset fixes the episode's bounds and
    task, so a review is that one episode with subtasks inside. Records without a dataset are free."""
    if not is_locked(record):
        return None
    episodes = [s for s in doc.segments if s.level == "episode"]
    if [(e.start_frame, e.end_frame, e.text) for e in episodes] != [(0, record.num_frames, record.task or "Episode")]:
        return "The episode's bounds and task are set by the dataset; reload the episode"
    if extra := next((s for s in doc.segments if s.level in ("cycle", "other")), None):
        return f"A LeRobot episode has only subtasks, but {extra.id} is a {LEVEL_NAMES[extra.level].lower()}; reload the episode"
    return None


def is_locked(record: EpisodeRecord) -> bool:
    return record.dataset is not None and record.episode_index is not None


def _check_lock(doc: ReviewFile, edit: dict) -> None:
    """Refuse an edit a LeRobot episode does not allow: its episode can only be approved, rejected or commented on,
    only subtasks can be added, and the steps of a rejected (unusable) episode are frozen until it is restored."""
    target = next((s for s in doc.segments if s.id == edit.get("id")), None)
    if target is not None and target.level == "episode":
        if edit.get("op") not in ("set_status", "comment"):
            raise BlockedEdit("Set by the dataset; edit its subtasks instead. R marks the whole episode unusable")
        return
    if edit.get("op") == "add" and edit.get("level") != "subtask":
        raise BlockedEdit("A LeRobot episode has only subtasks; add a subtask instead")
    if rejected_episode(doc):
        raise BlockedEdit("The episode is rejected; restore it first (select it, then A)")


def apply_edit(doc: ReviewFile, edit: dict, user: str, locked: bool = False) -> ReviewFile:
    """Apply one edit (see _apply_edit) and return the new document; the input is not modified. An edit that
    decides the last open subtask of a pending episode approves the episode too (_close_out). locked: the review of a
    LeRobot episode, whose bounds and task the dataset sets (is_locked)."""
    if locked:
        _check_lock(doc, edit)
    new = _apply_edit(doc, edit, user)
    _close_out(doc, new, user)
    return new


def _close_out(before: ReviewFile, after: ReviewFile, user: str) -> None:
    """Approve each pending episode whose subtasks this edit left all decided, approved or rejected, as its
    close-out row counts them (founder, QA 2026-12-20). Only on that change, and only for an episode that was
    already pending before the edit: one the reviewer sets back to pending (U, even from rejected) stays pending
    until a step is decided again, a rejected (unusable) one is never touched, and an episode the edit creates
    (split, merge, add) starts pending."""
    def episode_counts(doc):
        doc = doc.model_copy(deep=True)
        refresh(doc)  # parents as the rules see them
        return child_counts(doc, covered(doc))
    def all_decided(counts, seg_id):
        done, total = counts.get(seg_id, [0, 0])
        return total > 0 and done == total
    was, is_ = episode_counts(before), episode_counts(after)
    pending_before = {s.id for s in before.segments if s.level == "episode" and s.review.status == "pending"}
    for e in after.segments:
        if (e.id in pending_before and e.review.status == "pending" and all_decided(is_, e.id)
                and not all_decided(was, e.id)):
            e.review.status, e.review.reviewer, e.review.reviewed_at = "approved", user, now()


def _apply_edit(doc: ReviewFile, edit: dict, user: str) -> ReviewFile:
    """Apply one edit and return the new document; the input is not modified. A no-op edit (a status the
    segment already has, unchanged text or bounds) returns an unchanged copy, which the server reports as
    changed: false.

    Boundary changes, adds, splits, merges and restores (rejected -> pending or approved) that would add a rule
    violation raise BlockedEdit (D14, parent D8). Rejecting, deleting, approving a live segment, text and comment
    edits are never blocked: rejecting an episode may leave its subtasks flagged, which is the visible signal that
    they need a new episode, while deleting one deletes its subtasks too (plan 2026-10-12 #3). A bounds or text edit on a decided segment records the editor as its reviewer, since
    they are the last to see its decided shape (CEO F8). An approved segment that a push shortens goes back to
    pending: the reviewer did not look at its new shape (plan 2026-10-11 T1). An add with trim (the New subtask
    panel) takes only the frames it covers from its live siblings, which keep their status: the reviewer set those
    boundaries while looking at them (plan 2026-10-11 #1, gate choice T-A).
    """
    new = doc.model_copy(deep=True)
    segs = {s.id: s for s in new.segments}
    op = edit.get("op")
    seg_id = edit.get("id")
    target = segs.get(seg_id) if isinstance(seg_id, str) else None
    if op != "add" and target is None:
        raise BlockedEdit("That segment no longer exists; reload the video")

    def decided_by_editor():
        if target.review.status != "pending":
            target.review.reviewer, target.review.reviewed_at = user, now()

    def shrunk_by_editor(s: Segment):
        """An approved segment changed by an edit aimed at another one goes back to pending (T1)."""
        if s.review.status == "approved":
            s.review.status, s.review.reviewer, s.review.reviewed_at = "pending", user, now()

    if op == "set_status":
        status = _field(edit, "status", str)
        if status not in ("pending", "approved", "rejected"):
            raise BlockedEdit(f"Unknown status {status!r}; use pending, approved or rejected")
        if status == target.review.status:
            return new
        if status == "approved" and not target.text.strip():
            raise BlockedEdit("Describe it first (E)")  # an approved step without a name is a useless export row
        restoring = target.review.status == "rejected"
        target.review.status = status
        target.review.reviewer, target.review.reviewed_at = user, now()
        # Rejecting a segment a reviewer added is deleting it: it was never a prediction to score.
        target.review.deleted = status == "rejected" and target.review.original is None
        if not restoring:
            refresh(new)
            return new
    if op == "delete":
        if target.review.status == "rejected" and target.review.deleted:
            return new
        # An episode that is not real takes its steps with it (plan 2026-10-12 #3): its subtasks, as the rules see
        # them now, plus the live subtasks it holds that have no episode (a rejected episode parents none). A
        # subtask another live episode also holds has no parent_id either (several parents); it stays with that one.
        assign_parents(new)
        other_episodes = [e for e in live(new.segments) if e.level == "episode" and e.id != target.id]
        steps = [s for s in new.segments if target.level == "episode" and s.level == "subtask" and not s.review.deleted
                 and (s.parent_id == target.id
                      or (s.review.status != "rejected" and s.parent_id is None and contains(target, s)
                          and not any(contains(e, s) for e in other_episodes)))]
        for s in [target, *steps]:
            s.review.status, s.review.reviewer, s.review.reviewed_at = "rejected", user, now()
            s.review.deleted = True
        refresh(new)
        return new
    if op == "set_text":
        text = _field(edit, "text", str)
        if text == target.text:
            return new
        if not text.strip() and target.review.status == "approved":
            raise BlockedEdit("An approved step needs a name; mark it pending first (U)")
        target.text = text
        decided_by_editor()
        refresh(new)
        return new
    if op == "set_outcome":
        outcome = _field(edit, "outcome", str)
        if outcome not in ("success", "failed"):
            raise BlockedEdit(f"Unknown outcome {outcome!r}; use success or failed")
        if target.level != "subtask":
            raise BlockedEdit("Only subtasks are attempts that succeed or fail")
        if target.review.status == "rejected":
            raise BlockedEdit("Restore it first")
        if outcome == target.outcome:
            return new
        target.outcome = outcome
        decided_by_editor()
        return new
    if op == "set_error_type":
        # The label mistake list (design review DR10): None is "From your edits", the derived type.
        chosen = _field(edit, "error_type", str, None)
        if chosen is not None and chosen not in get_args(ErrorType):
            raise BlockedEdit(f"Unknown label mistake {chosen!r}; use one of {', '.join(get_args(ErrorType))}")
        if target.level != "subtask":
            raise BlockedEdit("Only subtasks have a label mistake")
        if chosen == target.review.error_type:
            return new
        target.review.error_type = chosen
        decided_by_editor()
        return new
    if op == "comment":
        text = _field(edit, "text", str).strip()
        if not text:
            raise BlockedEdit("A comment needs some text")
        target.review.comments.append(Comment(author=user, at=now(), text=text))
        return new

    # Geometry edits and restores: compare violations before and after; block any new one.
    before = {(i, issue) for i, lst in find_issues(doc.model_copy(deep=True)).items() for issue in lst}
    names = display_names(doc)
    # New segments that stand in for others (split pieces, a merged segment) inherit their violations, so those
    # are not new.
    renamed: dict[str, set[str]] = {}
    if op == "set_status":
        pass  # a restore: the status change above is the whole edit
    elif op == "set_bounds":
        start, end = _field(edit, "start_frame", int), _field(edit, "end_frame", int)
        push = _field(edit, "push", bool, False)
        if end <= start:
            raise BlockedEdit("The end must come after the start")
        if start < 0 or end > doc.video.num_frames:  # explicit: a range already past the end would pass the diff
            raise BlockedEdit(f"Frames must stay between 0 and {doc.video.num_frames:,}")
        if (start, end) == (target.start_frame, target.end_frame):
            return new
        if push and target.review.status != "rejected":
            _push_neighbours(new, target, start, end, names, shrunk_by_editor)
        target.start_frame, target.end_frame = start, end
        decided_by_editor()
    elif op == "add":
        start, end = _field(edit, "start_frame", int), _field(edit, "end_frame", int)
        level = _field(edit, "level", str)
        idle = _field(edit, "idle", bool, False)
        status = _field(edit, "status", str, "pending")
        text = _field(edit, "text", str, "")
        trim = _field(edit, "trim", bool, False)
        if level not in LEVEL_NAMES:
            raise BlockedEdit(f"Unknown level {level!r}")
        if idle and level not in IDLE_LEVELS:  # checked here so the model validator never answers first
            raise BlockedEdit("Idle can only mark a subtask or an other segment")
        if status not in ("pending", "approved"):
            raise BlockedEdit(f"Unknown status {status!r}; use pending or approved")
        if status == "approved" and not idle and not text.strip():
            raise BlockedEdit("Describe it first (E)")
        if start < 0 or end <= start:
            raise BlockedEdit("The new segment needs a start before its end, inside the video")
        if trim:
            _trim_siblings(new, level, start, end, names, user)
        target = _human(new, level, start, end, text or ("Idle" if idle else ""), idle=idle)
        if status == "approved":
            target.review.status, target.review.reviewer, target.review.reviewed_at = status, user, now()
        new.segments.append(target)
    elif op == "split":
        at = _field(edit, "at_frame", int)
        if not target.start_frame < at < target.end_frame:
            raise BlockedEdit("Move the playhead inside the segment to split it")
        if target.review.status == "rejected":
            raise BlockedEdit("Crop it with [ and ] instead, then approve it; "
                              "to keep two parts, approve one and add the other with +")
        left = _human(new, target.level, target.start_frame, at, target.text, [target.id], idle=target.idle,
                      outcome=target.outcome)
        new.segments.append(left)
        right = _human(new, target.level, at, target.end_frame, target.text, [target.id], idle=target.idle,
                       outcome=target.outcome)
        new.segments.append(right)
        target.review.status, target.review.reviewer, target.review.reviewed_at = "rejected", user, now()
        renamed = {left.id: {target.id}, right.id: {target.id}}
    elif op == "merge":
        other = segs.get(_field(edit, "with_id", str))
        if other is None:
            raise BlockedEdit("That segment no longer exists; reload the video")
        if target.review.status == "rejected":
            raise BlockedEdit("Restore it first")
        if other.review.status == "rejected":
            raise BlockedEdit(f"{names[other.id]} is rejected; restore it first")
        if target.level not in PUSH_LEVELS:
            raise BlockedEdit("Only subtasks and other segments can be merged")
        if other.id != getattr(_sibling(new, target, after=True), "id", None):
            raise BlockedEdit(f"{names[other.id]} is not the next segment after {names[target.id]}")
        texts = list(dict.fromkeys(t.strip() for t in (target.text, other.text) if t.strip()))
        merged = _human(new, target.level, target.start_frame, other.end_frame, "; ".join(texts),
                        [target.id, other.id], idle=target.idle and other.idle,
                        outcome=target.outcome if target.outcome == other.outcome else None)
        for original in (target, other):
            original.review.status, original.review.reviewer, original.review.reviewed_at = "rejected", user, now()
        new.segments.append(merged)
        renamed = {merged.id: {target.id, other.id}}
    else:
        raise BlockedEdit(f"Unknown edit {op!r}")

    def stand_ins(seg_id):
        return renamed.get(seg_id, {seg_id})

    after = refresh(new)
    added = [(i, (code, other)) for i, lst in after.items() for code, other in lst
             if not any((a, (code, o)) in before for a in stand_ins(i) for o in stand_ins(other))]
    if added:
        if op == "set_status":
            raise BlockedEdit(_restore_message(added, target.id, doc, new, names))
        # The edited segment's own issue first, and a missing or partial parent before an overlap: an episode
        # pushed into the next cycle needs its cycle extended, which no overlap message would say.
        parent_first = ("no_parent", "partial_parent")
        seg_id, (code, other) = sorted(added, key=lambda a: (a[0] != target.id, a[1][0] not in parent_first))[0]
        raise BlockedEdit(_blocked_message(code, other, seg_id, target.id, doc, names))
    return new


# ---------------------------------------------------------------- export

def export_rows(doc: ReviewFile) -> tuple[list[dict], dict]:
    """Training rows: approved subtasks whose parent episode is approved (parent design export).

    Returns the rows and the counts export prints: idle subtasks (never training rows, checked first),
    flagged segments, and approved subtasks skipped because their episode is pending or rejected (eng D13). The rules
    are checked again here, never read from the file's stored errors.
    """
    refresh(doc)
    segs = {s.id: s for s in doc.segments}
    fps = doc.video.fps
    rows, skipped_parent, flagged, idle = [], [], [], []
    for s in by_time([s for s in doc.segments if s.level == "subtask" and s.review.status == "approved"]):
        if s.idle:
            idle.append(s.id)
            continue
        if s.validation_error:
            flagged.append(s.id)
            continue
        ep = segs.get(s.parent_id)
        if ep is None or ep.review.status != "approved":
            skipped_parent.append(s.id)
            continue
        rows.append({
            "video_id": doc.video.video_id, "subtask_id": s.id,
            "start_frame": s.start_frame, "end_frame": s.end_frame,
            "start_s": round(s.start_frame / fps, 6), "end_s": round(s.end_frame / fps, 6),
            "subtask_text": s.text, "episode_id": ep.id, "episode_task": ep.text,
            "cycle_id": ep.parent_id, "model": s.provenance.model, "edited": is_edited(s), "outcome": s.outcome,
        })
    return rows, {"flagged": flagged, "skipped_parent": skipped_parent, "idle": idle}
