// How segment blocks look and are named in the lanes, the zoom strip and the editor, kept out of the components so
// it can be unit-tested.
import { LEVEL_NAMES, type ReviewFile, type Segment, type Snapshot, type View } from "./types";

/** CSS classes for a block: its status (a flagged block shows "error"; a rejected one keeps "rejected" too, so
 *  its hatch still shows), "other", "idle", "failed" (a failed attempt) and "sel". */
export function blockClass(s: Segment, selectedId: string | null): string {
  const flagged = s.validation_error !== null;
  const status = flagged ? (s.review.status === "rejected" ? "rejected error" : "error") : s.review.status;
  return [status, s.level === "other" && "other", s.idle && "idle", s.outcome === "failed" && "failed",
    s.id === selectedId && "sel"]
    .filter(Boolean).join(" ");
}

export type ZoomKind = "live" | "raised" | "full" | "thin";

/** A rejected zoom-strip block is raised on top when selected (so it can be cropped), full height when nothing
 *  replaced it, and a thin bar under the live blocks that replaced it (view.covered). */
export function zoomBlockKind(s: Segment, selectedId: string | null, covered: ReadonlySet<string>): ZoomKind {
  if (s.review.status !== "rejected") return "live";
  if (s.id === selectedId) return "raised";
  return covered.has(s.id) ? "thin" : "full";
}

/** Paint order, later on top: covered rejected, live, uncovered rejected, the selected rejected block; time order within. */
export function paintOrder(segs: Segment[], selectedId: string | null, covered: ReadonlySet<string>): Segment[] {
  const rank = { thin: 0, live: 1, full: 2, raised: 3 } as const;
  const r = (s: Segment) => rank[zoomBlockKind(s, selectedId, covered)];
  return [...segs].sort((a, b) => r(a) - r(b) || a.start_frame - b.start_frame || a.end_frame - b.end_frame);
}

/** Tooltip and accessible name: the description, with "Idle" for idle segments, "Failed" for failed attempts and
 *  "Deleted" for deleted ones. */
export function blockTitle(s: Segment): string {
  if (s.review.deleted) return `Deleted: ${s.text}`;
  const text = s.idle && s.text !== "Idle" ? `Idle: ${s.text}` : s.text;
  return s.outcome === "failed" ? `Failed: ${text}` : text;
}

/** "Subtask 2.3.4", "Other 3": the same names the server's messages use (ENG-11). */
export function segmentName(view: View, s: Segment): string {
  return `${LEVEL_NAMES[s.level]} ${view.labels[s.id] ?? ""}`.trim();
}

const HOVER_CUT = 80;

/** A timeline block's hover text (plan 2026-10-12 #2): "Subtask 1.2.3 · Insert the shirt into the polybag", with a
 *  rejected one marked like a deleted one and the description, prefix included, cut at 80 characters. */
export function hoverTitle(view: View, s: Segment): string {
  const text = blockTitle(s) || "No description";
  const said = s.review.status === "rejected" && !s.review.deleted ? `Rejected: ${text}` : text;
  return `${segmentName(view, s)} · ${said.length > HOVER_CUT ? `${said.slice(0, HOVER_CUT - 1)}…` : said}`;
}

const overlaps = (a: Segment, b: Segment) => a.start_frame < b.end_frame && b.start_frame < a.end_frame;
const contains = (p: Segment, s: Segment) => p.start_frame <= s.start_frame && s.end_frame <= p.end_frame;
const live = (s: Segment) => s.review.status !== "rejected";
const byTime = (a: Segment, b: Segment) => a.start_frame - b.start_frame || a.end_frame - b.end_frame;

/** Live same-level segments a rejected one overlaps, earliest first: what a restore would collide with. */
function liveOverlaps(doc: ReviewFile, seg: Segment): Segment[] {
  return doc.segments.filter((o) => o.id !== seg.id && o.level === seg.level && live(o) && overlaps(o, seg)).sort(byTime);
}

/** The editor's line for a rejected segment, ranked like the server's restore refusals (design DS-3): deleted,
 *  then a merged or split original, then a same-level overlap, then a subtask's missing episode, else A restores it
 *  (and ⌘⌫ deletes it, for a reviewer who meant "not a real step"). Cross-level clashes are left to the server. */
export function restoreHint(doc: ReviewFile, view: View, seg: Segment): string {
  if (seg.review.deleted) return "Deleted · A restores it";
  const pieces = doc.segments.filter((p) => live(p) && p.review.derived_from.includes(seg.id)).sort(byTime);
  const merged = pieces.find((p) => p.review.derived_from.length > 1);
  if (merged) return `Rejected · merged into ${view.labels[merged.id]}`;
  if (pieces.length) return `Rejected · split into ${pieces.map((p) => view.labels[p.id]).join(", ")}`;
  const [first] = liveOverlaps(doc, seg);
  if (first) return `Rejected · overlaps ${segmentName(view, first)} · crop this one, then A`;
  if (seg.level === "subtask" && !doc.segments.some((e) => e.level === "episode" && live(e) && contains(e, seg))) {
    const parent = doc.segments.find((e) => e.id === seg.parent_id);
    if (parent && contains(parent, seg) && !view.covered.includes(parent.id))
      return `Rejected · in rejected ${segmentName(view, parent)} · restore that first (Esc)`;
    return "Rejected · outside every episode · move it into one, then A";
  }
  return "Rejected · A restores it · ⌘⌫ deletes it";
}

/** The zoom strip's crop guide (design DS-4): for a selected rejected segment, each frame span it shares with a
 *  live segment of its level. A span disappears once a crop clears that segment. */
export function cropGuides(doc: ReviewFile, seg: Segment | null): { id: string; start: number; end: number }[] {
  if (!seg || live(seg)) return [];
  return liveOverlaps(doc, seg).map((o) => ({
    id: o.id, start: Math.max(o.start_frame, seg.start_frame), end: Math.min(o.end_frame, seg.end_frame),
  }));
}

/** Levels that trim, merge and push; episodes and cycles carry children (plan 2026-10-11 T4). */
export const PUSH_LEVELS: ReadonlySet<Segment["level"]> = new Set(["subtask", "other"]);

/** Deleted segments the outline leaves out while "Hide deleted" is on (investigation 2026-10-11): every deleted one,
 *  except a deleted parent that still holds a row that stays, whose live children would otherwise vanish with it. */
export function hiddenDeleted(doc: ReviewFile): Set<string> {
  const kids = new Map<string, Segment[]>();
  for (const s of doc.segments) if (s.parent_id) kids.set(s.parent_id, [...(kids.get(s.parent_id) ?? []), s]);
  // A deleted episode parents nothing, so live subtasks inside it have no parent_id; it stays listed while it holds
  // one, so it can still be moved and restored (plan 2026-10-12 B).
  const strays = doc.segments.filter((s) => s.level === "subtask" && s.parent_id === null && live(s));
  const holds = (s: Segment) => s.level === "episode" && strays.some((x) => contains(s, x));
  const hide = (s: Segment): boolean => s.review.deleted && !holds(s) && (kids.get(s.id) ?? []).every(hide);
  return new Set(doc.segments.filter(hide).map((s) => s.id));
}

/** A live episode with no live subtask inside, which "Add subtask" fills. A deleted episode whose subtasks lost
 *  their parent is not one (its subtasks are still there). */
export function emptyEpisode(doc: ReviewFile, s: Segment): boolean {
  return s.level === "episode" && live(s) && !doc.segments.some((x) => x.level === "subtask" && live(x) && contains(s, x));
}

/** Segments with a row menu (outline row, right-click on its block): subtasks, others, and an episode with
 *  something to offer: "Add subtask" when it is empty, "Move into Cycle N" when it can move (plan 2026-10-12 B). */
export function hasRowMenu(doc: ReviewFile, s: Segment): boolean {
  return PUSH_LEVELS.has(s.level) || emptyEpisode(doc, s) || moveTargets(doc, s).length > 0;
}

function siblings(doc: ReviewFile, seg: Segment): Segment[] {
  return doc.segments.filter((s) => s.id !== seg.id && live(s) && s.level === seg.level && s.parent_id === seg.parent_id);
}

/** The live segment of the same level and parent right after seg; the server picks the same one for M and `]`. */
export function nextSibling(doc: ReviewFile, seg: Segment): Segment | null {
  return siblings(doc, seg).filter((s) => s.start_frame >= seg.end_frame).sort(byTime)[0] ?? null;
}

/** The live segment of the same level and parent right before seg. */
export function prevSibling(doc: ReviewFile, seg: Segment): Segment | null {
  const earlier = siblings(doc, seg).filter((s) => s.end_frame <= seg.start_frame)
    .sort((a, b) => b.end_frame - a.end_frame || b.start_frame - a.start_frame);
  return earlier[0] ?? null;
}

/** Where an episode can move (plan 2026-10-12 B): the first episode of its cycle into the cycle just before, the
 *  last into the cycle just after, taking any gap between the two cycles. One boundary edit on the receiving cycle,
 *  which the server pushes into the cycle the episode leaves. Offered only where it works: a live cycle holding the
 *  episode, a live neighbouring cycle, and frames left in the cycle it leaves. */
export function moveTargets(doc: ReviewFile, s: Segment): { into: Segment; start: number; end: number }[] {
  const cycle = s.level === "episode" && s.parent_id ? doc.segments.find((c) => c.id === s.parent_id) : undefined;
  if (!cycle || cycle.level !== "cycle" || !live(cycle) || !contains(cycle, s)) return [];
  // First and last as the outline lists them: rejected and deleted episodes count, so the episode after a rejected
  // one is not offered a move that would carry the rejected one along.
  const others = doc.segments.filter((e) => e.id !== s.id && e.level === "episode" && e.parent_id === cycle.id);
  const before = prevSibling(doc, cycle), after = nextSibling(doc, cycle);
  const out: { into: Segment; start: number; end: number }[] = [];
  if (before && s.end_frame < cycle.end_frame && others.every((e) => e.start_frame > s.start_frame))
    out.push({ into: before, start: before.start_frame, end: s.end_frame });
  if (after && s.start_frame > cycle.start_frame && others.every((e) => e.end_frame < s.end_frame))
    out.push({ into: after, start: s.start_frame, end: after.end_frame });
  return out;
}

export interface PushPreview { start: number; end: number; neighbours: { id: string; start: number; end: number }[] }

/** What a drag to [start, end) will do with push: the dragged range, clamped one frame short of swallowing a
 *  sibling, and each pushed sibling's new range. Mirrors the server's push; the server stays authoritative. */
export function pushPreview(doc: ReviewFile, seg: Segment, start: number, end: number): PushPreview {
  const neighbours: PushPreview["neighbours"] = [];
  if (!live(seg) || !PUSH_LEVELS.has(seg.level)) return { start, end, neighbours };
  const next = nextSibling(doc, seg), prev = prevSibling(doc, seg);
  if (next && end > next.start_frame) {
    end = Math.min(end, next.end_frame - 1);
    neighbours.push({ id: next.id, start: end, end: next.end_frame });
  }
  if (prev && start < prev.end_frame) {
    start = Math.max(start, prev.start_frame + 1);
    neighbours.push({ id: prev.id, start: prev.start_frame, end: start });
  }
  return { start, end, neighbours };
}

const frame = (f: number) => `f${f.toLocaleString("en-US")}`;
const short = (text: string) => (text.length > 28 ? `${text.slice(0, 27)}…` : text);

/** The toast note for episodes an edit approved besides the one it acted on: the server approves an episode once
 *  every subtask it holds is decided (founder, QA 2026-12-20), so deciding the last one says so, and so does its
 *  undo step. */
export function closedEpisodes(before: Snapshot, after: Snapshot, actedOn: string | null): string | null {
  const was = new Map(before.doc.segments.map((s) => [s.id, s.review.status]));
  const names = after.doc.segments
    .filter((s) => s.level === "episode" && s.id !== actedOn && s.review.status === "approved" && was.get(s.id) === "pending")
    .map((s) => segmentName(after.view, s));
  return names.length ? `${names.join(", ")} approved: every subtask decided` : null;
}

/** Toast notes for what an edit did to segments other than the ones it acted on: a pushed or shortened
 *  neighbour ("1.2.5 now starts at f2,080", "and is pending again") and the first renumbered later sibling
 *  ("'Reach the tape…' is now 1.2.5"). Names use the labels after the edit (design H2). */
export function editNotes(before: Snapshot, after: Snapshot, actedOn: ReadonlySet<string>): string[] {
  const was = new Map(before.doc.segments.map((s) => [s.id, s]));
  const notes: string[] = [];
  for (const s of after.doc.segments) {
    const old = was.get(s.id);
    if (!old || actedOn.has(s.id)) continue;
    // A subtask by its number ("1.2.5"); a cycle, episode or other by its name ("Cycle 2"), since "2" alone is ambiguous.
    const label = s.level === "subtask" ? after.view.labels[s.id] || segmentName(after.view, s) : segmentName(after.view, s);
    const pending = old.review.status === "approved" && s.review.status === "pending" ? " and is pending again" : "";
    if (old.start_frame !== s.start_frame) notes.push(`${label} now starts at ${frame(s.start_frame)}${pending}`);
    else if (old.end_frame !== s.end_frame) notes.push(`${label} now ends at ${frame(s.end_frame)}${pending}`);
  }
  const renumbered = after.doc.segments
    .filter((s) => !actedOn.has(s.id) && after.view.labels[s.id] && before.view.labels[s.id]
      && after.view.labels[s.id] !== before.view.labels[s.id] && s.text)
    .sort(byTime)[0];
  if (renumbered) notes.push(`'${short(renumbered.text)}' is now ${after.view.labels[renumbered.id]}`);
  return notes;
}
