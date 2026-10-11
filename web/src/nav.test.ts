import { describe, expect, it } from "vitest";
import { addRange, ancestors, firstChild, idlePlacement, insertAction, insertPoint, nextPending, step, zoomWindow } from "./nav";
import type { ReviewFile, Segment, Status } from "./types";

function seg(id: string, level: Segment["level"], start: number, end: number, parent: string | null,
             status: Status = "pending"): Segment {
  return {
    id, level, parent_id: parent, start_frame: start, end_frame: end, text: id,
    provenance: { model: "m", version: "1", confidence: null },
    review: { status, reviewer: null, reviewed_at: null, original: null, derived_from: [], comments: [], deleted: false },
    validation_error: null, idle: false,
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

  it("goes into the first child the walk visits and lists ancestors", () => {
    expect(firstChild(doc, "e1", new Set())).toBe("s1");
    expect(firstChild(doc, "s1", new Set())).toBeNull();
    const rejectedFirst = { ...doc, segments: [...doc.segments, seg("r", "subtask", 600, 650, "e2", "rejected")] };
    expect(firstChild(rejectedFirst, "e2", new Set())).toBe("r"); // uncovered rejected: reachable with Enter
    expect(firstChild(rejectedFirst, "e2", new Set(["r"]))).toBe("s3"); // covered: skipped like the walk does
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

describe("idle and rejected placement", () => {
  // Cycle c1 holds e1 [0, 600) and e2 [700, 1200), with a gap [600, 700); outside the cycle from 1200.
  const gap: ReviewFile = {
    ...doc,
    segments: [
      seg("c1", "cycle", 0, 1200, null),
      seg("e1", "episode", 0, 600, "c1"),
      seg("e2", "episode", 700, 1200, "c1"),
      seg("old", "episode", 1300, 1500, null, "rejected"),
      seg("c2", "cycle", 1500, 2000, null),
      seg("lost", "subtask", 1250, 1280, "e1", "rejected"),
    ],
  };

  it("puts idle in the episode at the playhead, as other outside every cycle, and nowhere in a cycle gap", () => {
    expect(idlePlacement(gap, 100)).toEqual({ level: "subtask", parentId: "e1" });
    // The literal text, so a reworded constant can't slip in advice to stretch an episode (design DS-5, CEO F7).
    expect(idlePlacement(gap, 650)).toEqual({ blocked: "Nothing to mark: time between episodes already counts as no task" });
    expect(idlePlacement(gap, 1250)).toEqual({ level: "other", parentId: null }); // the rejected episode doesn't count
  });

  it("stops an other segment before the next cycle or episode", () => {
    expect(addRange(gap, "other", null, 1220)).toEqual({ start_frame: 1220, end_frame: 1280 });
    expect(addRange(gap, "other", null, 1480)).toEqual({ start_frame: 1480, end_frame: 1500 });
  });

  it("anchors a rejected subtask on itself when its parent no longer holds it", () => {
    const lost = gap.segments.find((s) => s.id === "lost")!;
    expect(zoomWindow(gap, lost)).toMatchObject({ from: 1100, to: 1430, level: "subtask" });
    expect(zoomWindow(gap, lost).anchor?.id).toBe("lost");
  });
});

describe("+ and add above / below", () => {
  // Episode e1 [0, 600) holds s1 [0, 300) and s2 [300, 450); x [300, 600) is rejected; e2 [600, 1200) holds s3.
  const name = (s: Segment) => s.id;
  const s1 = doc.segments.find((s) => s.id === "s1")!;
  const e1 = doc.segments.find((s) => s.id === "e1")!;

  it("inserts inside the selection, adds in a gap, and refuses inside another segment", () => {
    expect(insertAction(doc, "subtask", s1, 120, name)).toEqual({ kind: "insert", id: "s1", at: 120 });
    expect(insertAction(doc, "subtask", s1, 0, name))
      .toEqual({ kind: "refuse", message: "Move the playhead past the first frame of s1 to insert there" });
    // Padded playback leaves the playhead in the next subtask: never cut it from here.
    expect(insertAction(doc, "subtask", s1, 310, name))
      .toEqual({ kind: "refuse", message: "The playhead is in s2; select it to insert there" });
    expect(insertAction(doc, "subtask", s1, 460, name))
      .toEqual({ kind: "add", level: "subtask", parentId: "e1", range: { start_frame: 460, end_frame: 520 } });
    expect(insertAction(doc, "subtask", e1, 460, name)).toMatchObject({ kind: "add", level: "subtask" }); // close-out row
    expect(insertAction(doc, "subtask", null, 460, name)).toMatchObject({ kind: "add", level: "subtask" });
  });

  it("puts the new step in the first or last 2 s, or the middle of a short segment", () => {
    expect(insertPoint(s1, "after", 30)).toBe(240); // [240, 300) is new
    expect(insertPoint(s1, "before", 30)).toBe(60); // [0, 60) is new
    const short = { ...s1, end_frame: 100 };
    expect(insertPoint(short, "after", 30)).toBe(50);
    expect(insertPoint({ ...s1, end_frame: 1 }, "after", 30)).toBeNull();
  });
});
