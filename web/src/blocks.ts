// How segment blocks look and are named in the lanes, the zoom strip and the editor, kept out of the components so
// it can be unit-tested.
import { LEVEL_NAMES, type ReviewFile, type Segment, type View } from "./types";

/** CSS classes for a block: its status (a flagged block shows "error"; a rejected one keeps "rejected" too, so
 *  its hatch still shows), "other", "idle" and "sel". */
export function blockClass(s: Segment, selectedId: string | null): string {
  const flagged = s.validation_error !== null;
  const status = flagged ? (s.review.status === "rejected" ? "rejected error" : "error") : s.review.status;
  return [status, s.level === "other" && "other", s.idle && "idle", s.id === selectedId && "sel"]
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

/** Tooltip and accessible name: the description, with "Idle" for idle segments. */
export function blockTitle(s: Segment): string {
  return s.idle && s.text !== "Idle" ? `Idle: ${s.text}` : s.text;
}

/** "Subtask 2.3.4", "Other 3": the same names the server's messages use (ENG-11). */
export function segmentName(view: View, s: Segment): string {
  return `${LEVEL_NAMES[s.level]} ${view.labels[s.id] ?? ""}`.trim();
}

const overlaps = (a: Segment, b: Segment) => a.start_frame < b.end_frame && b.start_frame < a.end_frame;
const contains = (p: Segment, s: Segment) => p.start_frame <= s.start_frame && s.end_frame <= p.end_frame;
const live = (s: Segment) => s.review.status !== "rejected";
const byTime = (a: Segment, b: Segment) => a.start_frame - b.start_frame || a.end_frame - b.end_frame;

/** Live same-level segments a rejected one overlaps, earliest first: what a restore would collide with. */
function liveOverlaps(doc: ReviewFile, seg: Segment): Segment[] {
  return doc.segments.filter((o) => o.id !== seg.id && o.level === seg.level && live(o) && overlaps(o, seg)).sort(byTime);
}

/** The editor's line for a rejected segment, ranked like the server's restore refusals (design DS-3): split
 *  original first, then a same-level overlap, then a subtask's missing episode, else A restores it. Cross-level
 *  clashes are left to the server's message. */
export function restoreHint(doc: ReviewFile, view: View, seg: Segment): string {
  const pieces = doc.segments.filter((p) => live(p) && p.review.derived_from.includes(seg.id)).sort(byTime);
  if (pieces.length) return `Rejected · split into ${pieces.map((p) => view.labels[p.id]).join(", ")}`;
  const [first] = liveOverlaps(doc, seg);
  if (first) return `Rejected · overlaps ${segmentName(view, first)} · crop this one, then A`;
  if (seg.level === "subtask" && !doc.segments.some((e) => e.level === "episode" && live(e) && contains(e, seg))) {
    const parent = doc.segments.find((e) => e.id === seg.parent_id);
    if (parent && contains(parent, seg) && !view.covered.includes(parent.id))
      return `Rejected · in rejected ${segmentName(view, parent)} · restore that first (Esc)`;
    return "Rejected · outside every episode · move it into one, then A";
  }
  return "Rejected · A restores it";
}

/** The zoom strip's crop guide (design DS-4): for a selected rejected segment, each frame span it shares with a
 *  live segment of its level. A span disappears once a crop clears that segment. */
export function cropGuides(doc: ReviewFile, seg: Segment | null): { id: string; start: number; end: number }[] {
  if (!seg || live(seg)) return [];
  return liveOverlaps(doc, seg).map((o) => ({
    id: o.id, start: Math.max(o.start_frame, seg.start_frame), end: Math.min(o.end_frame, seg.end_frame),
  }));
}
