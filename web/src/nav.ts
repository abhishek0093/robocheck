// Guided-walk navigation (design D6) over the walk order the server computes, plus tree moves.
import type { ReviewFile, Segment, WalkLevel } from "./types";

export function byId(doc: ReviewFile): Map<string, Segment> {
  return new Map(doc.segments.map((s) => [s.id, s]));
}

const byTime = (a: Segment, b: Segment) => a.start_frame - b.start_frame || a.end_frame - b.end_frame;

/** Next (dir 1) or previous (dir -1) item in the walk. A selection outside the walk (say a rejected
 *  segment) continues from its start: J goes to the first item at or after it, K to the last item
 *  before it. An episode close-out row sits at its episode's end, after its subtasks. Stops at the
 *  ends instead of wrapping. */
export function step(walk: string[], doc: ReviewFile, current: string | null, dir: 1 | -1): string | null {
  if (walk.length === 0) return null;
  if (current === null) return dir === 1 ? walk[0] : walk[walk.length - 1];
  const i = walk.indexOf(current);
  if (i >= 0) return walk[Math.min(walk.length - 1, Math.max(0, i + dir))];
  const segs = byId(doc);
  const at = segs.get(current)?.start_frame ?? 0;
  const inWalk = new Set(walk);
  const isCloseOut = (s: Segment) =>
    s.level === "episode" && doc.segments.some((c) => c.parent_id === s.id && inWalk.has(c.id));
  const keys = walk.map((id) => {
    const s = segs.get(id)!;
    return isCloseOut(s) ? s.end_frame : s.start_frame;
  });
  if (dir === 1) return walk[keys.findIndex((k) => k >= at)] ?? walk[walk.length - 1];
  const before = keys.map((k, n) => (k < at ? n : -1)).filter((n) => n >= 0);
  return before.length ? walk[before[before.length - 1]] : walk[0];
}

/** The next pending item after the current one in walk order, wrapping once around the video. */
export function nextPending(walk: string[], doc: ReviewFile, current: string | null): string | null {
  const segs = byId(doc);
  const from = current === null ? -1 : walk.indexOf(current);
  for (let k = 1; k <= walk.length; k++) {
    const id = walk[(from + k + walk.length) % walk.length];
    if (segs.get(id)?.review.status === "pending") return id;
  }
  return null;
}

/** Enter: the first child in time order, including uncovered rejected ones, which the walk visits too. */
export function firstChild(doc: ReviewFile, id: string, covered: ReadonlySet<string>): string | null {
  const kids = doc.segments.filter((s) => s.parent_id === id && !covered.has(s.id)).sort(byTime);
  return kids[0]?.id ?? null;
}

export function children(doc: ReviewFile, id: string | null, level: Segment["level"]): Segment[] {
  return doc.segments.filter((s) => s.level === level && s.parent_id === id).sort(byTime);
}

export function ancestors(doc: ReviewFile, id: string | null): Segment[] {
  const segs = byId(doc);
  const out: Segment[] = [];
  let cur = id ? segs.get(id) : undefined;
  while (cur?.parent_id) {
    cur = segs.get(cur.parent_id);
    if (cur) out.unshift(cur);
  }
  return out;
}

export function walkLevelFor(level: Segment["level"]): WalkLevel {
  return level === "other" ? "subtask" : level;
}

/** The zoom-strip window (design D3): the selected episode ±5 s; a subtask shows its episode; a cycle
 *  shows itself. A rejected subtask shows its episode only while that episode is live and holds it (its
 *  parent_id can be stale), else itself. Returns frames and the level of the blocks to draw. */
export function zoomWindow(doc: ReviewFile, selected: Segment | null) {
  const pad = Math.round(5 * doc.video.fps);
  const segs = byId(doc);
  let anchor = selected;
  if (selected?.level === "subtask" && selected.parent_id) {
    const parent = segs.get(selected.parent_id);
    const holds = parent && parent.review.status !== "rejected"
      && parent.start_frame <= selected.start_frame && selected.end_frame <= parent.end_frame;
    if (parent && (selected.review.status !== "rejected" || holds)) anchor = parent;
  }
  const level: Segment["level"] = anchor?.level === "cycle" ? "episode" : "subtask";
  const from = Math.max(0, (anchor?.start_frame ?? 0) - pad);
  const to = Math.min(doc.video.num_frames, (anchor?.end_frame ?? Math.min(doc.video.num_frames, 60 * doc.video.fps)) + pad);
  return { from, to, level, anchor };
}

/** Frames for "+" and "I": about 2 s at the playhead, inside the parent, before the next same-level segment;
 *  an "other" segment also stops before the next cycle or episode, which it may not overlap. */
export function addRange(doc: ReviewFile, level: Segment["level"], parentId: string | null, playhead: number) {
  const segs = byId(doc);
  const parent = parentId ? segs.get(parentId) : undefined;
  const stops = (s: Segment) => s.level === level || (level === "other" && (s.level === "cycle" || s.level === "episode"));
  const limit = Math.min(
    parent ? parent.end_frame : doc.video.num_frames,
    ...doc.segments
      .filter((s) => stops(s) && s.review.status !== "rejected" && s.start_frame > playhead)
      .map((s) => s.start_frame),
  );
  const end = Math.min(playhead + Math.round(2 * doc.video.fps), limit);
  return end > playhead ? { start_frame: playhead, end_frame: end } : null;
}

// An episode is one unit of work, so no message may suggest stretching one over idle time (CEO F7).
export const IDLE_IN_CYCLE_GAP = "Nothing to mark: time between episodes already counts as no task";

/** Where "I" puts an idle segment: a subtask of the live episode at the playhead, an other segment outside
 *  every live cycle and episode, and nowhere inside a cycle between its episodes. */
export function idlePlacement(doc: ReviewFile, playhead: number):
  { level: "subtask" | "other"; parentId: string | null } | { blocked: string } {
  const at = (s: Segment) => s.review.status !== "rejected" && s.start_frame <= playhead && playhead < s.end_frame;
  const episode = doc.segments.find((s) => s.level === "episode" && at(s));
  if (episode) return { level: "subtask", parentId: episode.id };
  if (doc.segments.some((s) => s.level === "cycle" && at(s))) return { blocked: IDLE_IN_CYCLE_GAP };
  return { level: "other", parentId: null };
}

export type InsertAction =
  | { kind: "insert"; id: string; at: number }
  | { kind: "add"; level: Segment["level"]; parentId: string | null; range: { start_frame: number; end_frame: number } }
  | { kind: "refuse"; message: string };

const INSERT_LEVELS = new Set<Segment["level"]>(["subtask", "other"]);

/** What `+` does (plan 2026-10-11 C1): with the playhead strictly inside the selected live subtask or other, start
 *  a new step there (the selection ends at the playhead); in a gap, add about 2 s as before; inside another segment
 *  of that level, refuse rather than cut a segment the reviewer is not looking at (padded playback usually leaves
 *  the playhead in the next one). An episode selected in the subtask walk adds subtasks. */
export function insertAction(doc: ReviewFile, chip: WalkLevel, sel: Segment | null, playhead: number,
  nameOf: (s: Segment) => string): InsertAction {
  const level: Segment["level"] = sel
    ? (sel.level === "episode" && chip === "subtask" ? "subtask" : sel.level)
    : (chip === "cycle" ? "cycle" : chip);
  const liveSel = sel && sel.review.status !== "rejected" && sel.level === level ? sel : null;
  if (liveSel && INSERT_LEVELS.has(level)) {
    if (playhead === liveSel.start_frame)
      return { kind: "refuse", message: `Move the playhead past the first frame of ${nameOf(liveSel)} to insert there` };
    if (liveSel.start_frame < playhead && playhead < liveSel.end_frame) return { kind: "insert", id: liveSel.id, at: playhead };
  }
  if (INSERT_LEVELS.has(level)) {
    const under = doc.segments.find((s) => s.level === level && s.review.status !== "rejected"
      && s.start_frame <= playhead && playhead < s.end_frame);
    if (under) return { kind: "refuse", message: `The playhead is in ${nameOf(under)}; select it to insert there` };
  }
  const parentLevel = level === "subtask" ? "episode" : level === "episode" ? "cycle" : null;
  const parent = parentLevel ? doc.segments.find((x) => x.level === parentLevel && x.review.status !== "rejected"
    && x.start_frame <= playhead && playhead < x.end_frame) : undefined;
  const range = addRange(doc, level, parent?.id ?? null, playhead);
  if (!range) return { kind: "refuse", message: "No room for a new segment at the playhead" };
  return { kind: "add", level, parentId: parent?.id ?? null, range };
}

/** Where "Add above" / "Add below" split a segment: the new step takes its first (above) or last (below) 2 s, or
 *  half of it when it is shorter than 4 s. Null when it is too short to share. */
export function insertPoint(seg: Segment, side: "after" | "before", fps: number): number | null {
  const length = seg.end_frame - seg.start_frame;
  if (length < 2) return null;
  const two = Math.round(2 * fps);
  if (length < 2 * two) return seg.start_frame + Math.floor(length / 2);
  return side === "after" ? seg.end_frame - two : seg.start_frame + two;
}
