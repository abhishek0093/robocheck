import { describe, expect, it } from "vitest";
import { addRange, ancestors, firstChild, nextPending, step, zoomWindow } from "./nav";
import type { ReviewFile, Segment, Status } from "./types";

function seg(id: string, level: Segment["level"], start: number, end: number, parent: string | null,
             status: Status = "pending"): Segment {
  return {
    id, level, parent_id: parent, start_frame: start, end_frame: end, text: id,
    provenance: { model: "m", version: "1", confidence: null },
    review: { status, reviewer: null, reviewed_at: null, original: null, derived_from: [], comments: [] },
    validation_error: null,
  };
}

const doc: ReviewFile = {
  video: { video_id: "v", fps: 30, num_frames: 3000 },
  prediction_set: null, revision: 0, saved_at: null, saved_by: null,
  segments: [
    seg("c1", "cycle", 0, 1200, null),
    seg("e1", "episode", 0, 600, "c1", "approved"),
    seg("s1", "subtask", 0, 300, "e1", "approved"),
    seg("s2", "subtask", 300, 450, "e1"),
    seg("x", "subtask", 300, 600, "e1", "rejected"),
    seg("e2", "episode", 600, 1200, "c1"),
    seg("s3", "subtask", 600, 900, "e2"),
  ],
};
const walk = ["s1", "s2", "e1", "s3", "e2"];

describe("guided walk", () => {
  it("steps forward and back and stops at the ends", () => {
    expect(step(walk, doc, "s2", 1)).toBe("e1");
    expect(step(walk, doc, "s2", -1)).toBe("s1");
    expect(step(walk, doc, "e2", 1)).toBe("e2");
    expect(step(walk, doc, null, 1)).toBe("s1");
  });

  it("continues from a selection outside the walk by its time", () => {
    // x is a rejected subtask starting at 300, like s2; the close-out e1 sits at its end (600).
    expect(step(walk, doc, "x", 1)).toBe("s2");
    expect(step(walk, doc, "x", -1)).toBe("s1");
    const late = { ...doc, segments: [...doc.segments, seg("y", "subtask", 500, 550, "e1", "rejected")] };
    expect(step(walk, late, "y", 1)).toBe("e1");
    expect(step(walk, late, "y", -1)).toBe("s2");
  });

  it("jumps to the next pending item and wraps around", () => {
    expect(nextPending(walk, doc, "s1")).toBe("s2");
    expect(nextPending(walk, doc, "s2")).toBe("s3");
    expect(nextPending(walk, doc, "e2")).toBe("s2");
  });

  it("goes into the first live child and lists ancestors", () => {
    expect(firstChild(doc, "e1")).toBe("s1");
    expect(firstChild(doc, "s1")).toBeNull();
    expect(ancestors(doc, "s3").map((s) => s.id)).toEqual(["c1", "e2"]);
  });
});

describe("zoom strip and add", () => {
  it("shows the selected subtask's episode ±5 s, or a cycle's episodes", () => {
    const sel = doc.segments.find((s) => s.id === "s3")!;
    expect(zoomWindow(doc, sel)).toMatchObject({ from: 450, to: 1350, level: "subtask" });
    const cycle = doc.segments.find((s) => s.id === "c1")!;
    expect(zoomWindow(doc, cycle)).toMatchObject({ from: 0, to: 1350, level: "episode" });
  });

  it("adds about 2 s at the playhead, stopping at the next segment or the parent end", () => {
    expect(addRange(doc, "subtask", "e1", 460)).toEqual({ start_frame: 460, end_frame: 520 });
    expect(addRange(doc, "subtask", "e1", 580)).toEqual({ start_frame: 580, end_frame: 600 });
    expect(addRange(doc, "subtask", "e2", 1199)).toEqual({ start_frame: 1199, end_frame: 1200 });
    expect(addRange(doc, "subtask", "e2", 1200)).toBeNull();
  });
});
