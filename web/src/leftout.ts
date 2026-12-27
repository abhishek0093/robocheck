// Labels the import left out (design DR5): each an outline row at its time position, not a segment. Labels wholly
// outside the episode sit at the top (before it) or the bottom (after it). Pure.
import type { Skipped } from "./types";

export interface LeftOut {
  key: string;
  frame: number; // where a click moves the playhead
  text: string; // "f312 · Grasp the cup · too short (0.03 s)"
  where: "before" | "inside" | "after";
}

/** The left-out rows of an episode, in time order. A clipped label the import kept is shown as a step, not here. */
export function leftOutRows(skipped: Skipped[], fps: number, numFrames: number): LeftOut[] {
  return skipped.filter((s) => !s.kept).map((s, i) => {
    const raw = Math.round(s.start_s * fps);
    const where: LeftOut["where"] = s.end_s * fps <= 0 ? "before" : raw >= numFrames ? "after" : "inside";
    const frame = Math.min(numFrames - 1, Math.max(0, raw));
    const reason = s.reason === "shorter than a frame" ? `too short (${(s.end_s - s.start_s).toFixed(2)} s)` : s.reason;
    return { key: `left-out-${i}`, frame, text: `f${raw.toLocaleString("en-US")} · ${s.text} · ${reason}`, where };
  }).sort((a, b) => a.frame - b.frame);
}

interface Placeable { start: number; depth: number; hasKids: boolean; open: boolean; closeOut?: boolean }

/** Where each left-out row goes among the outline's rows: after the last row starting at or before its frame, one
 *  level in when that row is open, and nowhere while that row is collapsed; before ones first, after ones last. */
export function placeLeftOut<R extends Placeable>(rows: R[], leftOut: LeftOut[]): (R | (LeftOut & { depth: number }))[] {
  const out: (R | (LeftOut & { depth: number }))[] = leftOut.filter((l) => l.where === "before").map((l) => ({ ...l, depth: 0 }));
  const inside = leftOut.filter((l) => l.where === "inside");
  rows.forEach((r, i) => {
    out.push(r);
    if (r.closeOut) return;
    const next = rows.slice(i + 1).find((x) => !x.closeOut);
    for (const l of inside) {
      const here = r.start <= l.frame && (!next || next.start > l.frame);
      if (here && !(r.hasKids && !r.open)) out.push({ ...l, depth: r.hasKids ? r.depth + 1 : r.depth });
    }
  });
  return [...out, ...leftOut.filter((l) => l.where === "after").map((l) => ({ ...l, depth: 0 }))];
}
