// Guided-walk navigation (design D6) over the walk order the server computes, plus tree moves.
import { paintOrder } from "./blocks";
import type { ReviewFile, Segment, VideoItem, WalkLevel } from "./types";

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

/** A frame range [from, to) of the zoom strip. */
export interface Span { from: number; to: number }

/** What the zoom strip shows instead of the selection's window (null: that window), and whether it follows the
 *  playhead. It follows only once the playhead has been in view since the last selection or scroll, so a stale
 *  playhead (at video open, or a frame presented after J) never moves the strip (plan 2026-10-12 #4). */
export interface Follow { page: Span | null; armed: boolean }

const within = (w: Span, f: number) => w.from <= f && f < w.to;

function spanAt(from: number, span: number, numFrames: number): Span {
  const start = Math.max(0, Math.min(Math.round(from), numFrames - span));
  return { from: start, to: start + span };
}

/** The strip's state after a selection or a bounds edit: the selection's window. */
export function followReset(base: Span, playhead: number): Follow {
  return { page: null, armed: within(base, playhead) };
}

/** After the playhead moved: keep the window it is in; when it leaves, show the selection's window if it holds the
 *  playhead, else a page of the same width with the playhead 2% in from the side it left by (from the left when
 *  playing on, from the right when stepping back). Returns `state` itself when nothing changes. */
export function followPlayhead(state: Follow, base: Span, playhead: number, numFrames: number): Follow {
  const shown = state.page ?? base;
  if (within(shown, playhead)) return state.armed ? state : { ...state, armed: true };
  if (!state.armed) return state;
  if (within(base, playhead)) return { page: null, armed: true };
  const span = base.to - base.from, lead = Math.round(span * 0.02);
  const from = playhead >= shown.to ? playhead - lead : playhead + lead + 1 - span;
  return { page: spanAt(from, span, numFrames), armed: true };
}

/** A scroll on the strip (plan 2026-10-12 #5): the shown window moves by `frames`, kept inside the video. It follows
 *  the playhead again only while the playhead stays in view. Returns `state` itself at either end of the video. */
export function scrollWindow(state: Follow, base: Span, frames: number, playhead: number, numFrames: number): Follow {
  const shown = state.page ?? base;
  const page = spanAt(shown.from + frames, shown.to - shown.from, numFrames);
  return page.from === shown.from ? state : { page, armed: within(page, playhead) };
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

/** The New subtask panel's frame (plan 2026-10-11 #1): the live steps before and after the new one, the strip's
 *  span (from the first one's start to the second one's end, or the parent's edge), and the limits that leave
 *  each neighbour a frame: the new step stays inside [min, max). */
export interface PanelContext {
  level: "subtask" | "other";
  parentId: string | null;
  before: string | null;
  after: string | null;
  from: number;
  to: number;
  min: number;
  max: number;
}

/** The new step's span as marked so far; null until [ or ] (or a drag) marks it. */
export interface Draft { start: number | null; end: number | null }

const live = (s: Segment) => s.review.status !== "rejected";
const inside = (s: Segment, f: number) => s.start_frame <= f && f < s.end_frame;

/** The room a segment of `level` has at frame f: its parent's span for a subtask or episode, else the stretch
 *  between the live cycles and episodes around f (an other segment may not overlap them). */
function room(doc: ReviewFile, level: Segment["level"], parentId: string | null, f: number): [number, number] {
  const parent = parentId ? doc.segments.find((s) => s.id === parentId) : undefined;
  if (parent) return [parent.start_frame, parent.end_frame];
  let lo = 0, hi = doc.video.num_frames;
  if (level === "other") {
    for (const w of doc.segments.filter((s) => live(s) && (s.level === "cycle" || s.level === "episode"))) {
      if (w.end_frame <= f) lo = Math.max(lo, w.end_frame);
      else if (w.start_frame > f) hi = Math.min(hi, w.start_frame);
    }
  }
  return [lo, hi];
}

function panel(doc: ReviewFile, level: "subtask" | "other", parentId: string | null, before: Segment | null,
  after: Segment | null, f: number): PanelContext {
  const [lo, hi] = room(doc, level, parentId, f);
  const from = before ? before.start_frame : lo, to = after ? after.end_frame : hi;
  return { level, parentId, before: before?.id ?? null, after: after?.id ?? null, from, to,
    min: before ? before.start_frame + 1 : from, max: after ? after.end_frame - 1 : to };
}

/** Add above / below a step: the panel between it and its previous or next live sibling. Only a gap between
 *  them is marked up front; nothing is cut until the reviewer marks it (gate choice T-B). */
export function besidePanel(doc: ReviewFile, seg: Segment, side: "after" | "before"): { ctx: PanelContext; draft: Draft } {
  const sibs = doc.segments.filter((s) => s.id !== seg.id && live(s) && s.level === seg.level && s.parent_id === seg.parent_id);
  const after = side === "after"
    ? sibs.filter((s) => s.start_frame >= seg.end_frame).sort(byTime)[0] ?? null : seg;
  const before = side === "before"
    ? sibs.filter((s) => s.end_frame <= seg.start_frame).sort((a, b) => b.end_frame - a.end_frame)[0] ?? null : seg;
  const ctx = panel(doc, seg.level as "subtask" | "other", seg.parent_id, before, after,
    side === "after" ? seg.end_frame - 1 : seg.start_frame);
  const start = before ? before.end_frame : ctx.from, end = after ? after.start_frame : ctx.to;
  return { ctx, draft: end > start ? { start, end } : { start: null, end: null } };
}

export type InsertAction =
  | { kind: "panel"; ctx: PanelContext; draft: Draft }
  | { kind: "add"; level: Segment["level"]; parentId: string | null; range: { start_frame: number; end_frame: number } }
  | { kind: "refuse"; message: string };

const PANEL_LEVELS = new Set<Segment["level"]>(["subtask", "other"]);

/** What `+` does (plan 2026-10-11 #1): inside the selected live subtask or other, open the panel marked from the
 *  playhead to its end; in a gap, open it with the whole gap marked (the gap menu's span); inside another segment of
 *  that level, refuse rather than cut a step the reviewer is not looking at. A cycle or an episode fills the gap at
 *  the playhead (plan 2026-10-11, gap parents). An episode selected in the subtask walk adds subtasks. */
export function insertAction(doc: ReviewFile, covered: ReadonlySet<string>, chip: WalkLevel, sel: Segment | null,
  playhead: number, nameOf: (s: Segment) => string): InsertAction {
  const level: Segment["level"] = sel
    ? (sel.level === "episode" && chip === "subtask" ? "subtask" : sel.level)
    : (chip === "cycle" ? "cycle" : chip);
  if (PANEL_LEVELS.has(level)) {
    const liveSel = sel && live(sel) && sel.level === level ? sel : null;
    if (liveSel && playhead === liveSel.start_frame)
      return { kind: "refuse", message: `Move the playhead past the first frame of ${nameOf(liveSel)} to insert there` };
    if (liveSel && inside(liveSel, playhead)) {
      const { ctx } = besidePanel(doc, liveSel, "after");
      return { kind: "panel", ctx, draft: { start: playhead, end: liveSel.end_frame } };
    }
    const under = doc.segments.find((s) => s.level === level && live(s) && inside(s, playhead));
    if (under) return { kind: "refuse", message: `The playhead is in ${nameOf(under)}; select it to insert there` };
    const gap = gapAt(doc, covered, level, playhead);
    if (!gap) return { kind: "refuse", message: "No room for a new segment at the playhead" };
    if ("blocked" in gap)
      return { kind: "refuse", message: level === "subtask" ? "No episode at the playhead: press 2, then + adds one" : gap.blocked };
    const sibs = doc.segments.filter((s) => live(s) && s.level === level && s.parent_id === gap.parentId);
    const before = sibs.filter((s) => s.end_frame <= playhead).sort((a, b) => b.end_frame - a.end_frame)[0] ?? null;
    const after = sibs.filter((s) => s.start_frame > playhead).sort(byTime)[0] ?? null;
    return { kind: "panel", ctx: panel(doc, level as "subtask" | "other", gap.parentId, before, after, playhead),
      draft: { start: gap.start, end: gap.end } };
  }
  const gap = gapAt(doc, covered, level, playhead);
  if (gap && !("blocked" in gap))
    return { kind: "add", level, parentId: gap.parentId, range: { start_frame: gap.start, end_frame: gap.end } };
  if (gap) return { kind: "refuse", message: "No cycle at the playhead: press 1, then + adds one" };
  const under = doc.segments.find((s) => s.level === level && !covered.has(s.id) && inside(s, playhead));
  return { kind: "refuse", message: under ? `${nameOf(under)} is already here; move the playhead to an empty stretch`
    : "No room for a new segment at the playhead" };
}

/** `[` (start) or `]` (end, after the frame on screen) in the panel: refused with the reason, never clamped
 *  silently, when it would leave a neighbour no frame or the span would be empty (plan 2026-10-11 DS-6). */
export function markDraft(ctx: PanelContext, draft: Draft, which: "start" | "end", f: number,
  names: { before?: string; after?: string; parent?: string }): { draft: Draft } | { refuse: string } {
  if (f < ctx.from || f >= ctx.to)
    return { refuse: `The playhead is outside ${[names.before, names.after].filter(Boolean).join(" and ") || names.parent}` };
  const keep = (who?: string) => ({ refuse: `${who} must keep at least one frame; merge them instead (M)` });
  if (which === "start") {
    if (f < ctx.min) return keep(names.before);
    if (f >= ctx.max) return keep(names.after);
    if (draft.end !== null && f >= draft.end) return { refuse: "The start must come before the end" };
    return { draft: { ...draft, start: f } };
  }
  const end = f + 1;
  if (end > ctx.max) return keep(names.after);
  if (end <= ctx.min) return keep(names.before);
  if (draft.start !== null && end <= draft.start) return { refuse: "The end must come after the start" };
  return { draft: { ...draft, end } };
}

/** What adding [start, end) with trim does to the live steps of its level, mirroring the server: each overlapping
 *  one loses its tail or its head; a new step strictly inside one leaves the rest of it without a step. */
export function draftEffects(doc: ReviewFile, level: Segment["level"], start: number, end: number) {
  const shapes: Record<string, [number, number]> = {};
  const cuts: { id: string; frames: number }[] = [];
  let leftover: [number, number] | null = null;
  for (const s of doc.segments.filter((x) => live(x) && x.level === level && x.start_frame < end && start < x.end_frame).sort(byTime)) {
    const shape: [number, number] = s.start_frame < start ? [s.start_frame, start] : [end, s.end_frame];
    if (s.start_frame < start && end < s.end_frame) leftover = [end, s.end_frame];
    shapes[s.id] = shape;
    cuts.push({ id: s.id, frames: s.end_frame - s.start_frame - (shape[1] - shape[0]) });
  }
  return { shapes, cuts, leftover };
}

/** What plays when playback starts at frame f outside the selection (QA 2026-12-19): the block of `level` a click
 *  at f would pick (the top one, never a covered one), which becomes the selection; in a gap of that level, the gap,
 *  from the block before it to the next block or the video's end. */
export function playSpan(doc: ReviewFile, covered: ReadonlySet<string>, selectedId: string | null,
                         level: Segment["level"], f: number): { seg: Segment | null; start: number; end: number } {
  const blocks = doc.segments.filter((s) => s.level === level && !covered.has(s.id));
  const seg = paintOrder(blocks, selectedId, covered).filter((s) => inside(s, f)).pop();
  if (seg) return { seg, start: seg.start_frame, end: seg.end_frame };
  let [start, end] = [0, doc.video.num_frames];
  for (const s of blocks) {
    if (s.end_frame <= f) start = Math.max(start, s.end_frame);
    else end = Math.min(end, s.start_frame);
  }
  return { seg: null, start, end };
}

/** A span with no block of its level, where the gap menu adds a segment (plan 2026-10-11 #3). */
export interface Gap { level: Segment["level"]; parentId: string | null; start: number; end: number }

/** The gap at frame f in a timeline row of `level`: between the nearest blocks of that level drawn full height
 *  (live, or rejected and not covered; approved or not doesn't matter), inside the parent there (a live episode
 *  for a subtask, a live cycle for an episode, outside every live cycle and episode for other). A cycle gap also
 *  stops at other segments, which may not overlap a cycle. Null on a block. */
export function gapAt(doc: ReviewFile, covered: ReadonlySet<string>, level: Segment["level"], f: number): Gap | { blocked: string } | null {
  if (f < 0 || f >= doc.video.num_frames) return null;
  const blocks = doc.segments.filter((s) => s.level === level && !covered.has(s.id));
  const walls = level === "cycle" ? [...blocks, ...doc.segments.filter((s) => s.level === "other" && !covered.has(s.id))] : blocks;
  if (walls.some((s) => inside(s, f))) return null;
  let parentId: string | null = null;
  if (level === "subtask" || level === "episode") {
    const parent = doc.segments.find((s) => s.level === (level === "subtask" ? "episode" : "cycle") && live(s) && inside(s, f));
    if (!parent) return { blocked: level === "subtask" ? "No episode here; subtasks live inside episodes" : "No cycle here; episodes live inside cycles" };
    parentId = parent.id;
  } else if (level === "other") {
    if (doc.segments.some((s) => (s.level === "cycle" || s.level === "episode") && live(s) && inside(s, f))) return null;
  }
  let [lo, hi] = room(doc, level, parentId, f);
  for (const s of walls) {
    if (s.end_frame <= f) lo = Math.max(lo, s.end_frame);
    else if (s.start_frame > f) hi = Math.min(hi, s.start_frame);
  }
  return hi > lo ? { level, parentId, start: lo, end: hi } : null;
}

const PARENT_LEVEL: Partial<Record<Segment["level"], Segment["level"]>> = { subtask: "episode", episode: "cycle" };

/** What the gap menu offers at frame f in a timeline row of `level` (plan 2026-10-11, gap parents): the gap of that
 *  level, or, where the level has no parent there, the gap of the missing parent (an episode, then a cycle). The
 *  "Cycle + other" row offers a cycle and an other segment. With nothing to offer, the first reason. */
export function gapOffers(doc: ReviewFile, covered: ReadonlySet<string>, level: Segment["level"], f: number):
  { gaps: Gap[]; blocked?: string } {
  const open = (g: Gap | { blocked: string } | null): g is Gap => g !== null && !("blocked" in g);
  if (level === "cycle") return { gaps: [gapAt(doc, covered, "cycle", f), gapAt(doc, covered, "other", f)].filter(open) };
  let reason: string | undefined;
  for (let l: Segment["level"] | undefined = level; l; l = PARENT_LEVEL[l]) {
    const g = gapAt(doc, covered, l, f);
    if (g === null) break;
    if (open(g)) return { gaps: [g] };
    reason ??= g.blocked;
  }
  return reason ? { gaps: [], blocked: reason } : { gaps: [] };
}

/** The first episode of the same task that is not Reviewed, in episode order, other than the current one. */
export function nextEpisode(videos: VideoItem[], current: VideoItem): VideoItem | null {
  const group = (v: VideoItem) => v.task_key ?? `${v.dataset}\n${v.task ?? ""}`;
  return videos.find((v) => v.video_id !== current.video_id && !v.problem && v.status !== "reviewed"
    && group(v) === group(current)) ?? null;
}
