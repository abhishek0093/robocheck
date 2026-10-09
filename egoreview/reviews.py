"""Hierarchy rules, edits and the review view: the one implementation the review app, save and export share.

Rules (parent design data contract plus eng review D5, D6, D8, D10):
- every range lies in [0, num_frames); end past the video end is flagged
- rejected segments are ignored by every rule below (D5)
- same-level live segments never overlap anywhere in the video (D10)
- a subtask's parent is the single live episode that fully contains it; none or several is an error (D6)
- an episode's parent is the single live cycle that fully contains it, or none; a partial overlap is an error
- an "other" segment may not overlap a live cycle or episode
Rule breakers are kept and flagged with validation_error, never dropped (D8).
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from .models import Comment, Original, PredictionFile, Provenance, Review, ReviewFile, Segment, VideoInfo, live

LEVEL_NAMES = {"cycle": "Cycle", "episode": "Episode", "subtask": "Subtask", "other": "Other"}
PARENT_LEVEL = {"subtask": "episode", "episode": "cycle"}


class BlockedEdit(Exception):
    """An edit that would add a rule violation (design review D14). The message names the fix."""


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
            level=p.level, start_frame=p.start_frame, end_frame=p.end_frame, text=p.text,
            provenance=Provenance(model=pred.model, version=pred.version, confidence=p.confidence),
            review=Review(original=Original(start_frame=p.start_frame, end_frame=p.end_frame, text=p.text)),
        ))
    doc = ReviewFile(video=VideoInfo(video_id=pred.video_id, fps=fps, num_frames=num_frames),
                     prediction_set={"file": file_name, "model": pred.model, "version": pred.version},
                     segments=segments)
    refresh(doc)
    return doc


def empty_review(video_id: str, num_frames: int, fps: float) -> ReviewFile:
    return ReviewFile(video=VideoInfo(video_id=video_id, fps=fps, num_frames=num_frames), segments=[])


def load(path: Path) -> ReviewFile:
    """Raises ValueError (JSON) or pydantic ValidationError (schema); callers show the error state (eng D8)."""
    return ReviewFile.model_validate(json.loads(path.read_text()))


def save_atomic(doc: ReviewFile, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(doc.model_dump_json(indent=1))
    tmp.replace(path)


# ---------------------------------------------------------------- rules

def assign_parents(doc: ReviewFile) -> dict[str, list[tuple[str, str | None]]]:
    """Set parent_id by containment for live segments and return the issues found, as (code, other_id) per id.

    Rejected segments keep their last parent_id so the outline can still show where they were.
    """
    issues: dict[str, list[tuple[str, str | None]]] = {s.id: [] for s in doc.segments}
    alive = live(doc.segments)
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

def display_labels(doc: ReviewFile) -> dict[str, str]:
    """Position labels in time order: cycle "2", episode "2.3", subtask "2.3.4"; "–" stands for no cycle or episode."""
    labels: dict[str, str] = {}

    def number(children, prefix):
        for i, s in enumerate(by_time(children), start=1):
            labels[s.id] = f"{prefix}{i}"

    segs = doc.segments
    number([s for s in segs if s.level == "cycle"], "")
    number([s for s in segs if s.level == "other"], "")
    for c in [s for s in segs if s.level == "cycle"]:
        number([s for s in segs if s.level == "episode" and s.parent_id == c.id], f"{labels[c.id]}.")
    number([s for s in segs if s.level == "episode" and s.parent_id is None], "–.")
    for e in [s for s in segs if s.level == "episode"]:
        number([s for s in segs if s.level == "subtask" and s.parent_id == e.id], f"{labels[e.id]}.")
    number([s for s in segs if s.level == "subtask" and s.parent_id is None], "–.")
    return labels


def display_names(doc: ReviewFile) -> dict[str, str]:
    labels = display_labels(doc)
    return {s.id: f"{LEVEL_NAMES[s.level]} {labels[s.id]}" for s in doc.segments}


def is_edited(s: Segment) -> bool:
    o = s.review.original
    return o is not None and (o.start_frame, o.end_frame, o.text) != (s.start_frame, s.end_frame, s.text)


def walk_order(doc: ReviewFile, level: str) -> list[str]:
    """Guided walk (design review D6). Rejected segments are skipped; the outline still shows them."""
    alive = live(doc.segments)
    if level in ("cycle", "episode"):
        return [s.id for s in by_time([s for s in alive if s.level in (level, "other")])]
    units = []  # (start, [ids]) in time order: an episode's subtasks then its close-out row
    for e in (s for s in alive if s.level == "episode"):
        kids = by_time([s for s in alive if s.level == "subtask" and s.parent_id == e.id])
        units.append((e.start_frame, [k.id for k in kids] + [e.id]))
    for s in alive:
        if s.level == "other" or (s.level == "subtask" and s.parent_id is None):
            units.append((s.start_frame, [s.id]))
    return [i for _, ids in sorted(units, key=lambda u: u[0]) for i in ids]


def view(doc: ReviewFile) -> dict:
    """Everything the screen derives from the document, computed once here so screen and export agree."""
    labels = display_labels(doc)
    counts, children = {}, {}
    for level in ("cycle", "episode", "subtask"):
        segs = [s for s in doc.segments if s.level == level]
        counts[level] = [sum(s.review.status != "pending" for s in segs), len(segs)]
    for p in doc.segments:
        if p.level in ("cycle", "episode"):
            kids = [s for s in doc.segments if s.parent_id == p.id]
            children[p.id] = [sum(s.review.status != "pending" for s in kids), len(kids)]
    subtask_walk = walk_order(doc, "subtask")
    by_id = {s.id: s for s in doc.segments}
    return {
        "labels": labels,
        "edited": {s.id: is_edited(s) for s in doc.segments},
        "walk": {lvl: walk_order(doc, lvl) for lvl in ("cycle", "episode")} | {"subtask": subtask_walk},
        "counts": counts,
        "children": children,
        "errors": sum(s.validation_error is not None for s in doc.segments),
        "first_pending": next((i for i in subtask_walk if by_id[i].review.status == "pending"), None),
    }


# ---------------------------------------------------------------- edits

def _next_human_id(doc: ReviewFile) -> str:
    nums = [int(s.id[1:]) for s in doc.segments if s.id.startswith("h") and s.id[1:].isdigit()]
    return f"h{max(nums, default=0) + 1:03d}"


def _human(doc, level, start, end, text, derived_from=()):
    return Segment(id=_next_human_id(doc), level=level, start_frame=start, end_frame=end, text=text,
                   provenance=Provenance(model="human", version=""),
                   review=Review(original=None, derived_from=list(derived_from)))


def _blocked_message(code, other, seg_id, target_id, before_doc, names):
    """Turn the first new violation into a message that names the fix (design review D14)."""
    before = {s.id: s for s in before_doc.segments}
    seg = before.get(seg_id)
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


def apply_edit(doc: ReviewFile, edit: dict, user: str) -> ReviewFile:
    """Apply one edit and return the new document; the input is not modified.

    Boundary changes, adds and splits that would add a rule violation raise BlockedEdit (D14, parent D8).
    Status, text and comment edits are never blocked: rejecting an episode may leave its subtasks
    flagged, which is the visible signal that they need a new episode.
    """
    new = doc.model_copy(deep=True)
    segs = {s.id: s for s in new.segments}
    op = edit.get("op")
    target = segs.get(edit.get("id")) if "id" in edit else None
    if op != "add" and target is None:
        raise BlockedEdit("That segment no longer exists; reload the video")

    if op == "set_status":
        if edit["status"] not in ("pending", "approved", "rejected"):
            raise BlockedEdit(f"Unknown status {edit['status']!r}")
        target.review.status = edit["status"]
        target.review.reviewer, target.review.reviewed_at = user, now()
        refresh(new)
        return new
    if op == "set_text":
        target.text = str(edit["text"])
        refresh(new)
        return new
    if op == "comment":
        text = str(edit["text"]).strip()
        if not text:
            raise BlockedEdit("A comment needs some text")
        target.review.comments.append(Comment(author=user, at=now(), text=text))
        return new

    # Geometry edits: compare violations before and after; block any new one.
    before = {(i, issue) for i, lst in find_issues(doc.model_copy(deep=True)).items() for issue in lst}
    names = display_names(doc)
    renamed = {}  # split pieces stand in for the original, so inherited violations are not new
    if op == "set_bounds":
        start, end = int(edit["start_frame"]), int(edit["end_frame"])
        if end <= start:
            raise BlockedEdit("The end must come after the start")
        if start < 0:
            raise BlockedEdit(f"Frames must stay between 0 and {doc.video.num_frames:,}")
        target.start_frame, target.end_frame = start, end
    elif op == "add":
        start, end = int(edit["start_frame"]), int(edit["end_frame"])
        if edit.get("level") not in LEVEL_NAMES:
            raise BlockedEdit(f"Unknown level {edit.get('level')!r}")
        if start < 0 or end <= start:
            raise BlockedEdit("The new segment needs a start before its end, inside the video")
        target = _human(new, edit["level"], start, end, str(edit.get("text", "")))
        new.segments.append(target)
    elif op == "split":
        at = int(edit["at_frame"])
        if not target.start_frame < at < target.end_frame:
            raise BlockedEdit("Move the playhead inside the segment to split it")
        if target.review.status == "rejected":
            raise BlockedEdit("Rejected segments can't be split")
        left = _human(new, target.level, target.start_frame, at, target.text, [target.id])
        new.segments.append(left)
        right = _human(new, target.level, at, target.end_frame, target.text, [target.id])
        new.segments.append(right)
        target.review.status, target.review.reviewer, target.review.reviewed_at = "rejected", user, now()
        renamed = {left.id: target.id, right.id: target.id}
    else:
        raise BlockedEdit(f"Unknown edit {op!r}")

    def same(seg_id):
        return renamed.get(seg_id, seg_id)

    after = refresh(new)
    added = [(i, (code, other)) for i, lst in after.items() for code, other in lst
             if (same(i), (code, same(other))) not in before]
    if added:
        seg_id, (code, other) = sorted(added, key=lambda a: a[0] != target.id)[0]
        raise BlockedEdit(_blocked_message(code, other, seg_id, target.id, doc, names))
    return new


# ---------------------------------------------------------------- export

def export_rows(doc: ReviewFile) -> tuple[list[dict], dict]:
    """Training rows: approved subtasks whose parent episode is approved (parent design export).

    Returns the rows and the counts export prints: flagged segments skipped and approved subtasks
    skipped because their episode is pending or rejected (eng review D13).
    """
    segs = {s.id: s for s in doc.segments}
    fps = doc.video.fps
    rows, skipped_parent, flagged = [], [], []
    for s in by_time([s for s in doc.segments if s.level == "subtask" and s.review.status == "approved"]):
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
            "cycle_id": ep.parent_id, "model": s.provenance.model, "edited": is_edited(s),
        })
    return rows, {"flagged": flagged, "skipped_parent": skipped_parent}
