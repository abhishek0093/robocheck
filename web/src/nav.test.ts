import { describe, expect, it } from "vitest";
import { addRange, ancestors, besidePanel, draftEffects, firstChild, followPlayhead, followReset, gapAt, gapOffers,
  idlePlacement, insertAction, markDraft, nextEpisode, nextPending, playSpan, scrollWindow, step, zoomWindow, type Follow } from "./nav";
import type { ReviewFile, Segment, Status, VideoItem } from "./types";

function seg(id: string, level: Segment["level"], start: number, end: number, parent: string | null,
             status: Status = "pending"): Segment {
  return {
    id, level, parent_id: parent, start_frame: start, end_frame: end, text: id,
    provenance: { model: "m", version: "1", confidence: null },
    review: { status, reviewer: null, reviewed_at: null, original: null, derived_from: [], comments: [], deleted: false,
      error_type: null },
    validation_error: null, idle: false, outcome: null,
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

describe("+, add above / below and the New subtask panel (plan 2026-10-11 #1)", () => {
  // Episode e1 [0, 600) holds s1 [0, 300) and s2 [300, 450); x [300, 600) is rejected and covered by s2;
  // e2 [600, 1200) holds s3 [600, 900).
  const name = (s: Segment) => s.id;
  const get = (id: string) => doc.segments.find((s) => s.id === id)!;
  const covered = new Set(["x"]);

  it("+ inside the selection marks from the playhead to its end; in a gap, the whole gap; never in another step", () => {
    expect(insertAction(doc, covered, "subtask", get("s1"), 120, name)).toEqual({
      kind: "panel", draft: { start: 120, end: 300 },
      ctx: { level: "subtask", parentId: "e1", before: "s1", after: "s2", from: 0, to: 450, min: 1, max: 449 },
    });
    expect(insertAction(doc, covered, "subtask", get("s1"), 0, name))
      .toEqual({ kind: "refuse", message: "Move the playhead past the first frame of s1 to insert there" });
    expect(insertAction(doc, covered, "subtask", get("s1"), 310, name))
      .toEqual({ kind: "refuse", message: "The playhead is in s2; select it to insert there" });
    expect(insertAction(doc, covered, "subtask", get("s1"), 460, name)).toEqual({
      kind: "panel", draft: { start: 450, end: 600 },
      ctx: { level: "subtask", parentId: "e1", before: "s2", after: null, from: 300, to: 600, min: 301, max: 600 },
    });
    expect(insertAction(doc, covered, "subtask", get("e1"), 460, name)).toMatchObject({ kind: "panel" }); // close-out row
    expect(insertAction(doc, covered, "subtask", null, 1300, name))
      .toEqual({ kind: "refuse", message: "No episode at the playhead: press 2, then + adds one" });
  });

  it("add above / below frames the step before and after, marking only a gap between them", () => {
    expect(besidePanel(doc, get("s1"), "after")).toEqual({
      draft: { start: null, end: null }, // s1 and s2 touch: nothing is cut until the reviewer marks it (gate T-B)
      ctx: { level: "subtask", parentId: "e1", before: "s1", after: "s2", from: 0, to: 450, min: 1, max: 449 },
    });
    expect(besidePanel(doc, get("s1"), "before")).toEqual({
      draft: { start: null, end: null }, // first in its episode, starting on the episode's first frame
      ctx: { level: "subtask", parentId: "e1", before: null, after: "s1", from: 0, to: 300, min: 0, max: 299 },
    });
    expect(besidePanel(doc, get("s2"), "after")).toEqual({
      draft: { start: 450, end: 600 }, // the gap up to the episode's end
      ctx: { level: "subtask", parentId: "e1", before: "s2", after: null, from: 300, to: 600, min: 301, max: 600 },
    });
  });

  it("marks with [ and ] only where both neighbours keep a frame, and says why otherwise", () => {
    const { ctx } = besidePanel(doc, get("s1"), "after");
    const names = { before: "s1", after: "s2" };
    const empty = { start: null, end: null };
    expect(markDraft(ctx, empty, "start", 280, names)).toEqual({ draft: { start: 280, end: null } });
    expect(markDraft(ctx, { start: 280, end: null }, "end", 319, names)).toEqual({ draft: { start: 280, end: 320 } });
    expect(markDraft(ctx, empty, "start", 0, names)).toEqual({ refuse: "s1 must keep at least one frame; merge them instead (M)" });
    expect(markDraft(ctx, empty, "end", 449, names)).toEqual({ refuse: "s2 must keep at least one frame; merge them instead (M)" });
    expect(markDraft(ctx, empty, "start", 500, names)).toEqual({ refuse: "The playhead is outside s1 and s2" });
    expect(markDraft(ctx, { start: 280, end: null }, "end", 279, names)).toEqual({ refuse: "The end must come after the start" });
    expect(markDraft(ctx, { start: null, end: 320 }, "start", 320, names)).toEqual({ refuse: "The start must come before the end" });
  });

  it("previews exactly what the server will trim, and any span left without a step", () => {
    expect(draftEffects(doc, "subtask", 280, 320)).toEqual({
      shapes: { s1: [0, 280], s2: [320, 450] }, cuts: [{ id: "s1", frames: 20 }, { id: "s2", frames: 20 }], leftover: null,
    });
    expect(draftEffects(doc, "subtask", 100, 200)).toEqual({
      shapes: { s1: [0, 100] }, cuts: [{ id: "s1", frames: 200 }], leftover: [200, 300],
    });
    expect(draftEffects(doc, "subtask", 450, 600)).toEqual({ shapes: {}, cuts: [], leftover: null });
  });
});

describe("the gap menu (plan 2026-10-11 #3)", () => {
  const covered = new Set(["x"]);
  it("finds the gap between the blocks of a level that are drawn full height, inside the parent", () => {
    expect(gapAt(doc, covered, "subtask", 500)).toEqual({ level: "subtask", parentId: "e1", start: 450, end: 600 });
    expect(gapAt(doc, new Set(), "subtask", 500)).toBeNull(); // uncovered, x is a full block: no gap there
    expect(gapAt(doc, covered, "subtask", 100)).toBeNull(); // on s1
    expect(gapAt(doc, covered, "subtask", 1000)).toEqual({ level: "subtask", parentId: "e2", start: 900, end: 1200 });
    expect(gapAt(doc, covered, "subtask", 1300)).toEqual({ blocked: "No episode here; subtasks live inside episodes" });
    expect(gapAt(doc, covered, "other", 1300)).toEqual({ level: "other", parentId: null, start: 1200, end: 3000 });
    expect(gapAt(doc, covered, "other", 100)).toBeNull(); // inside the cycle
  });

  it("finds an episode gap inside a cycle", () => {
    const withGap: ReviewFile = { ...doc, segments: doc.segments.filter((s) => s.id !== "e2" && s.id !== "s3") };
    expect(gapAt(withGap, covered, "episode", 700)).toEqual({ level: "episode", parentId: "c1", start: 600, end: 1200 });
    expect(gapAt(withGap, covered, "episode", 1300)).toEqual({ blocked: "No cycle here; episodes live inside cycles" });
  });
});

describe("the gap menu offers the missing parent (plan 2026-10-11, gap parents)", () => {
  // doc: cycle c1 [0, 1200) with e1 [0, 600) and e2 [600, 1200); nothing after 1200 (the video has 3000 frames).
  const covered = new Set(["x"]);
  const name = (s: Segment) => s.id;
  const noE2: ReviewFile = { ...doc, segments: doc.segments.filter((s) => s.id !== "e2" && s.id !== "s3") };
  const cycleGap = { level: "cycle", parentId: null, start: 1200, end: 3000 };

  it("offers an episode where a cycle has none, and a cycle outside every cycle", () => {
    expect(gapOffers(doc, covered, "subtask", 500)).toEqual({ gaps: [{ level: "subtask", parentId: "e1", start: 450, end: 600 }] });
    expect(gapOffers(noE2, covered, "subtask", 700)).toEqual({ gaps: [{ level: "episode", parentId: "c1", start: 600, end: 1200 }] });
    expect(gapOffers(doc, covered, "subtask", 1300)).toEqual({ gaps: [cycleGap] });
    expect(gapOffers(doc, covered, "episode", 1300)).toEqual({ gaps: [cycleGap] });
    expect(gapOffers(doc, covered, "cycle", 1300)).toEqual({ gaps: [cycleGap, { level: "other", parentId: null, start: 1200, end: 3000 }] });
    expect(gapOffers(doc, covered, "subtask", 100)).toEqual({ gaps: [] }); // on s1
  });

  it("says why when the stretch above is a rejected block that is still drawn", () => {
    const rejected: ReviewFile = { ...noE2, segments: [...noE2.segments, seg("e9", "episode", 600, 1200, "c1", "rejected")] };
    expect(gapOffers(rejected, covered, "subtask", 700)).toEqual({ gaps: [], blocked: "No episode here; subtasks live inside episodes" });
  });

  it("stops a cycle gap at an other segment, which may not overlap a cycle", () => {
    const withOther: ReviewFile = { ...doc, segments: [...doc.segments, seg("o1", "other", 2000, 2200, null)] };
    expect(gapAt(withOther, covered, "cycle", 1300)).toEqual({ level: "cycle", parentId: null, start: 1200, end: 2000 });
    expect(gapAt(withOther, covered, "cycle", 2100)).toBeNull();
    expect(gapAt(withOther, covered, "cycle", 100)).toBeNull();
  });

  it("+ on Episodes or Cycles fills the gap, and names the key path where the parent is missing", () => {
    expect(insertAction(noE2, covered, "episode", null, 700, name))
      .toEqual({ kind: "add", level: "episode", parentId: "c1", range: { start_frame: 600, end_frame: 1200 } });
    expect(insertAction(doc, covered, "episode", null, 700, name))
      .toEqual({ kind: "refuse", message: "e2 is already here; move the playhead to an empty stretch" });
    expect(insertAction(doc, covered, "cycle", null, 1300, name))
      .toEqual({ kind: "add", level: "cycle", parentId: null, range: { start_frame: 1200, end_frame: 3000 } });
    expect(insertAction(doc, covered, "episode", null, 1300, name))
      .toEqual({ kind: "refuse", message: "No cycle at the playhead: press 1, then + adds one" });
  });
});

describe("the zoom strip follows the playhead and scrolls (plan 2026-10-12 #4, #5)", () => {
  const base = { from: 450, to: 1350 }; // 900 frames wide: the playhead lands 18 frames in from an edge
  const armed: Follow = { page: null, armed: true };

  it("arms only once the playhead is in view, so a stale playhead never moves the strip", () => {
    expect(followReset(base, 500)).toEqual({ page: null, armed: true });
    const stale = followReset(base, 2900); // the playhead from before a new selection's seek lands
    expect(stale).toEqual({ page: null, armed: false });
    expect(followPlayhead(stale, base, 2901, 3000)).toBe(stale);
    expect(followPlayhead(stale, base, 450, 3000)).toEqual(armed);
  });

  it("keeps the window while the playhead is in it and pages on when it leaves forwards", () => {
    expect(followPlayhead(armed, base, 1349, 3000)).toBe(armed);
    const next = followPlayhead(armed, base, 1350, 3000);
    expect(next).toEqual({ page: { from: 1332, to: 2232 }, armed: true });
    expect(followPlayhead(next, base, 2000, 3000)).toBe(next);
  });

  it("does not flip back and forth when stepping across the selection window's edge", () => {
    const next = followPlayhead(armed, base, 1350, 3000);
    expect(followPlayhead(next, base, 1349, 3000)).toBe(next); // still in the page: no slide back
    expect(followPlayhead(next, base, 1331, 3000)).toEqual(armed); // left the page into the selection's window
  });

  it("pages back with the playhead near the right edge, so stepping back does not page every few frames", () => {
    const late = { from: 1800, to: 2700 };
    expect(followPlayhead(armed, late, 1799, 3000)).toEqual({ page: { from: 918, to: 1818 }, armed: true });
  });

  it("keeps pages inside the video at both ends", () => {
    expect(followPlayhead(armed, base, 449, 3000)).toEqual({ page: { from: 0, to: 900 }, armed: true });
    expect(followPlayhead(armed, base, 2950, 3000)).toEqual({ page: { from: 2100, to: 3000 }, armed: true });
  });

  it("scrolls by the frames asked, stops at the ends, and stops following while the playhead is out of view", () => {
    expect(scrollWindow(armed, base, 300, 500, 3000)).toEqual({ page: { from: 750, to: 1650 }, armed: false });
    expect(scrollWindow(armed, base, 30, 500, 3000)).toEqual({ page: { from: 480, to: 1380 }, armed: true });
    const end = scrollWindow(armed, base, 5000, 500, 3000);
    expect(end.page).toEqual({ from: 2100, to: 3000 });
    expect(scrollWindow(end, base, 10, 500, 3000)).toBe(end);
    expect(scrollWindow(armed, base, -900, 500, 3000).page).toEqual({ from: 0, to: 900 });
    // Scrolled away, playback does not snap the strip back; it follows again once the playhead is in view.
    const away = scrollWindow(armed, base, 1200, 500, 3000);
    expect(followPlayhead(away, base, 501, 3000)).toBe(away);
    expect(followPlayhead(away, base, 1700, 3000)).toEqual({ ...away, armed: true });
  });
});

// Regression (QA 2026-12-19, ISSUE-001): playing on from past a subtask's end left the editor on that subtask while
// the next ones played. Playback from outside the selection plays what is under the playhead instead.
describe("what plays from a frame outside the selection", () => {
  const byName = (id: string) => doc.segments.find((s) => s.id === id)!;

  it("plays the block of the selection's level under the frame, as a click there would pick it", () => {
    // x, rejected and not replaced, is drawn on top of s2; replaced (covered), it is a thin bar under s2.
    expect(playSpan(doc, new Set(), "s1", "subtask", 310)).toEqual({ seg: byName("x"), start: 300, end: 600 });
    expect(playSpan(doc, new Set(["x"]), "s1", "subtask", 310)).toEqual({ seg: byName("s2"), start: 300, end: 450 });
    expect(playSpan(doc, new Set(["x"]), "s2", "subtask", 0)).toEqual({ seg: byName("s1"), start: 0, end: 300 });
    expect(playSpan(doc, new Set(["x"]), "e1", "episode", 700)).toEqual({ seg: byName("e2"), start: 600, end: 1200 });
  });

  it("in a gap of that level, plays the gap: from the block before it to the next block or the video's end", () => {
    expect(playSpan(doc, new Set(["x"]), "s1", "subtask", 500)).toEqual({ seg: null, start: 450, end: 600 });
    expect(playSpan(doc, new Set(["x"]), "s1", "subtask", 2000)).toEqual({ seg: null, start: 900, end: 3000 });
  });
});

describe("nextEpisode", () => {
  const v = (id: string, status: VideoItem["status"], task_key: string | null = "fridge", problem: string | null = null): VideoItem =>
    ({ video_id: id, dataset: "d", task: "t", episode: id, problem, revision: 0, status, task_key, counts: null, drafted: false });
  it("is the task's first episode not Reviewed, skipping the open one, other tasks and broken ones", () => {
    const videos = [v("1", "reviewed"), v("2", "not-started", "hats"), v("3", "not-started", "fridge", "missing"),
      v("4", "in-progress"), v("5", "not-started")];
    expect(nextEpisode(videos, videos[4])?.video_id).toBe("4");
    expect(nextEpisode(videos, videos[3])?.video_id).toBe("5");
  });
  it("is null when nothing is left", () => {
    const videos = [v("1", "reviewed"), v("2", "in-progress")];
    expect(nextEpisode(videos, videos[1])).toBeNull();
  });
  it("groups video files with no record by dataset and task", () => {
    const videos = [v("1", "not-started", null), v("2", "not-started", null)];
    expect(nextEpisode(videos, videos[0])?.video_id).toBe("2");
  });
});
