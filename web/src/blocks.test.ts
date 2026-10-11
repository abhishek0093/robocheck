import { describe, expect, it } from "vitest";
import { blockClass, blockTitle, cropGuides, editNotes, nextSibling, paintOrder, prevSibling, pushPreview, restoreHint,
  segmentName, zoomBlockKind } from "./blocks";
import type { ReviewFile, Segment, Status, View } from "./types";

function seg(id: string, start: number, status: Status = "pending", extra: Partial<Segment> = {}): Segment {
  return {
    id, level: "subtask", parent_id: null, start_frame: start, end_frame: start + 100, text: id,
    provenance: { model: "m", version: "1", confidence: null },
    review: { status, reviewer: null, reviewed_at: null, original: null, derived_from: [], comments: [], deleted: false },
    validation_error: null, idle: false, ...extra,
  };
}

describe("block classes", () => {
  it("keeps the rejected hatch on a flagged rejected block and marks idle and selection", () => {
    expect(blockClass(seg("a", 0, "rejected", { validation_error: "Ends past the video end" }), null)).toBe("rejected error");
    expect(blockClass(seg("b", 0, "approved", { validation_error: "Overlaps" }), null)).toBe("error");
    expect(blockClass(seg("c", 0, "approved", { idle: true }), "c")).toBe("approved idle sel");
    expect(blockClass(seg("d", 0, "pending", { level: "other" }), null)).toBe("pending other");
  });

  it("names idle blocks", () => {
    expect(blockTitle(seg("x", 0, "approved", { idle: true, text: "Idle" }))).toBe("Idle");
    expect(blockTitle(seg("x", 0, "approved", { idle: true, text: "waiting for tape" }))).toBe("Idle: waiting for tape");
    expect(blockTitle(seg("x", 0))).toBe("x");
  });
});

describe("zoom strip rejected blocks", () => {
  const covered = new Set(["thin"]);
  it("raises the selected rejected block, keeps uncovered ones full height and covered ones thin", () => {
    expect(zoomBlockKind(seg("live", 0), "live", covered)).toBe("live");
    expect(zoomBlockKind(seg("thin", 0, "rejected"), "thin", covered)).toBe("raised");
    expect(zoomBlockKind(seg("thin", 0, "rejected"), null, covered)).toBe("thin");
    expect(zoomBlockKind(seg("full", 0, "rejected"), null, covered)).toBe("full");
  });

  it("paints covered rejected under live blocks, uncovered ones in time order above, the selected one last", () => {
    const segs = [seg("raised", 0, "rejected"), seg("late", 300, "rejected"), seg("live", 100),
                  seg("thin", 50, "rejected"), seg("early", 200, "rejected")];
    expect(paintOrder(segs, "raised", covered).map((s) => s.id)).toEqual(["thin", "live", "early", "late", "raised"]);
  });
});

describe("names, restore hints and the crop guide", () => {
  const docOf = (...segments: Segment[]): ReviewFile => ({
    video: { video_id: "v", fps: 30, num_frames: 3000 }, prediction_set: null, revision: 0, saved_at: null,
    saved_by: null, segments,
  });
  const viewOf = (labels: Record<string, string>) => ({ labels } as unknown as View);
  const view = viewOf({ old: "2.3.4", a: "2.3.5", b: "2.3.6", o: "3" });

  it("names segments with the server's labels, others included", () => {
    expect(segmentName(view, seg("a", 0))).toBe("Subtask 2.3.5");
    expect(segmentName(view, seg("o", 0, "pending", { level: "other" }))).toBe("Other 3");
  });

  it("ranks a split first, then a live overlap, else A restores it", () => {
    const old = seg("old", 0, "rejected");
    const pieces = [seg("b", 50, "pending", { review: { ...old.review, status: "pending", derived_from: ["old"] } }),
                    seg("a", 0, "approved", { review: { ...old.review, status: "approved", derived_from: ["old"] } })];
    expect(restoreHint(docOf(old, ...pieces), view, old)).toBe("Rejected · split into 2.3.5, 2.3.6");
    expect(restoreHint(docOf(old, seg("b", 120), seg("a", 60)), view, old))
      .toBe("Rejected · overlaps Subtask 2.3.5 · crop this one, then A");
    const episode = seg("e", 0, "pending", { level: "episode", end_frame: 1000 });
    expect(restoreHint(docOf(episode, old, seg("a", 100), seg("b", 50, "rejected")), view, old))
      .toBe("Rejected · A restores it · ⌘⌫ deletes it");
  });

  // Regression: ISSUE-001 — a rejected subtask outside every live episode said "A restores it", and A was refused
  // Found by /qa on 2026-10-11
  // Report: .gstack/qa-reports/run-20261011T053759Z/qa-report-127.0.0.1-2026-10-11.md
  it("names the episode a subtask needs before A can restore it", () => {
    const old = seg("old", 0, "rejected");
    const named = viewOf({ old: "–.1", e: "1.1" });
    expect(restoreHint(docOf(old), named, old)).toBe("Rejected · outside every episode · move it into one, then A");
    const episode = seg("e", 0, "rejected", { level: "episode", end_frame: 1000 });
    const child = { ...old, parent_id: "e" }; // the server keeps the parent while the rejected episode holds it
    const inRejected = { ...named, covered: [] } as View;
    expect(restoreHint(docOf(episode, child), inRejected, child)).toBe("Rejected · in rejected Episode 1.1 · restore that first (Esc)");
    const replaced = { ...named, covered: ["e"] } as View; // a live episode replaced it, elsewhere: no way back through it
    expect(restoreHint(docOf(episode, child), replaced, child)).toBe("Rejected · outside every episode · move it into one, then A");
  });

  it("outlines each span a rejected selection shares with a live same-level segment", () => {
    const old = seg("old", 100, "rejected"); // 100-200
    const doc = docOf(old, seg("a", 150), seg("b", 50), seg("c", 120, "rejected"), seg("o", 120, "pending", { level: "other" }));
    expect(cropGuides(doc, old)).toEqual([{ id: "b", start: 100, end: 150 }, { id: "a", start: 150, end: 200 }]);
    expect(cropGuides(doc, seg("a", 150))).toEqual([]); // only for a rejected selection
    expect(cropGuides(doc, null)).toEqual([]);
  });
});

describe("siblings, push preview and edit notes", () => {
  const docOf = (...segments: Segment[]): ReviewFile => ({
    video: { video_id: "v", fps: 30, num_frames: 3000 }, prediction_set: null, revision: 0, saved_at: null,
    saved_by: null, segments,
  });
  const a = seg("a", 0), b = seg("b", 106), c = seg("c", 300); // [0,100) [106,206) [300,400)
  const doc = docOf(a, b, c, seg("r", 210, "rejected"), seg("o", 150, "pending", { level: "other" }));

  it("finds the live sibling of the same level and parent on each side", () => {
    expect(nextSibling(doc, a)?.id).toBe("b");
    expect(nextSibling(doc, b)?.id).toBe("c"); // the rejected r and the other o do not count
    expect(prevSibling(doc, b)?.id).toBe("a");
    expect(nextSibling(doc, c)).toBeNull();
    expect(nextSibling(docOf(a, { ...b, parent_id: "e2" }), a)).toBeNull(); // another parent
  });

  it("previews a push and stops one frame short of swallowing the neighbour", () => {
    expect(pushPreview(doc, a, 0, 150)).toEqual({ start: 0, end: 150, neighbours: [{ id: "b", start: 150, end: 206 }] });
    expect(pushPreview(doc, a, 0, 400).end).toBe(205);
    expect(pushPreview(doc, b, 50, 206)).toEqual({ start: 50, end: 206, neighbours: [{ id: "a", start: 0, end: 50 }] });
    expect(pushPreview(doc, a, 0, 90).neighbours).toEqual([]); // moving away pulls nothing
    expect(pushPreview(doc, seg("e", 0, "pending", { level: "episode" }), 0, 900).neighbours).toEqual([]);
  });

  it("names pushed and renumbered neighbours with the labels after the edit", () => {
    const viewOf = (labels: Record<string, string>) => ({ labels, covered: [] } as unknown as View);
    const before = { doc: docOf(a, { ...b, review: { ...b.review, status: "approved" as const } }), view: viewOf({ a: "1.2.3", b: "1.2.4" }) };
    const after = { doc: docOf({ ...a, end_frame: 150 }, { ...b, start_frame: 150 }), view: viewOf({ a: "1.2.3", b: "1.2.4" }) };
    expect(editNotes(before, after, new Set(["a"]))).toEqual(["1.2.4 now starts at f150 and is pending again"]);
    const inserted = { doc: docOf({ ...a, end_frame: 70 }, seg("n", 70), b), view: viewOf({ a: "1.2.3", n: "1.2.4", b: "1.2.5" }) };
    expect(editNotes({ doc: docOf(a, b), view: viewOf({ a: "1.2.3", b: "1.2.4" }) }, inserted, new Set(["a", "n"])))
      .toEqual(["'b' is now 1.2.5"]);
  });

  it("calls a deleted segment deleted", () => {
    const gone = seg("g", 0, "rejected", { review: { ...seg("g", 0).review, status: "rejected", deleted: true } });
    expect(restoreHint(docOf(gone), { labels: {}, covered: ["g"] } as unknown as View, gone)).toBe("Deleted · A restores it");
    expect(blockTitle(gone)).toBe("Deleted: g");
  });

  it("says what a merged original was merged into", () => {
    const old = seg("old", 0, "rejected");
    const merged = seg("m", 0, "pending", { review: { ...old.review, status: "pending", derived_from: ["old", "x"] } });
    expect(restoreHint(docOf(old, merged), { labels: { m: "1.2.3" }, covered: [] } as unknown as View, old))
      .toBe("Rejected · merged into 1.2.3");
  });
});
