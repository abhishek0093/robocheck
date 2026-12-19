import { describe, expect, it } from "vitest";
import { frameAt, playRange, timecode, timeOf } from "./frames";

describe("frame math", () => {
  it("maps the start and the end of each frame interval to that frame", () => {
    for (const i of [0, 1, 3, 299, 35998]) {
      expect(frameAt(i / 30, 30)).toBe(i);
      expect(frameAt((i + 1) / 30 - 1e-4, 30)).toBe(i);
    }
  });

  it("absorbs float error such as 0.1 * 30", () => {
    expect(frameAt(0.1, 30)).toBe(3);
    expect(frameAt(1.1, 30)).toBe(33);
  });

  it("reads each frame's start time as the player reports it, in whole microseconds", () => {
    // Regression (pre-publish review C5): requestVideoFrameCallback's mediaTime is rounded to microseconds, so
    // frame 49 arrives as 1.633333 s, just under 49/30; reading it as frame 48 let a [0, 50) segment play on to 50.
    const wrong: number[] = [];
    for (let i = 0; i <= 20000; i++) {
      if (frameAt(Math.round((i / 30) * 1e6) / 1e6, 30) !== i || frameAt(timeOf(i, 30), 30) !== i) wrong.push(i);
    }
    expect(wrong).toEqual([]);
  });

  it("seeks to the middle of a frame so the round trip is exact", () => {
    for (const i of [0, 7, 8881, 35998]) expect(frameAt(timeOf(i, 30), 30)).toBe(i);
  });

  it("plays exactly the segment, from its first frame to its last", () => {
    // Exactly the segment: it starts on its first frame and pauses on its last (the end is exclusive).
    for (const [start, end] of [[300, 600], [0, 15], [35900, 35999], [42, 43]]) {
      const r = playRange(start, end, 30);
      expect(frameAt(r.from, 30)).toBe(start);
      expect(frameAt(r.to, 30)).toBe(end - 1);
    }
  });

  it("counts an episode's frames from its first frame in a packed file", () => {
    // Episode frame f of an episode starting at file frame 1031 (20 fps) is file frame 1031 + f.
    for (const f of [0, 1, 208]) {
      expect(frameAt(timeOf(f, 20, 1031), 20, 1031)).toBe(f);
      expect(timeOf(f, 20, 1031)).toBeCloseTo((1031 + f + 0.5) / 20, 9);
    }
    expect(frameAt(1030 / 20, 20, 1031)).toBe(0); // the previous episode's frames never show as a negative frame
    const r = playRange(10, 20, 20, 1031);
    expect([frameAt(r.from, 20, 1031), frameAt(r.to, 20, 1031)]).toEqual([10, 19]);
  });

  it("dims leading zeros but always keeps the last seconds digit", () => {
    expect(timecode(8881, 30)).toEqual({ lead: "00:0", rest: "4:56.03" });
    expect(timecode(12, 30)).toEqual({ lead: "00:00:0", rest: "0.40" });
    expect(timecode(0, 30)).toEqual({ lead: "00:00:0", rest: "0.00" });
    expect(timecode(36000 * 3, 30)).toEqual({ lead: "0", rest: "1:00:00.00" });
  });
});
