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

  it("seeks to the middle of a frame so the round trip is exact", () => {
    for (const i of [0, 7, 8881, 35998]) expect(frameAt(timeOf(i, 30), 30)).toBe(i);
  });

  it("pads playback 1 s before and 0.5 s after, clamped to the video", () => {
    expect(playRange(300, 600, 30, 35999)).toEqual({ from: 9, to: 20.5 });
    expect(playRange(0, 15, 30, 35999)).toEqual({ from: 0, to: 1 });
    expect(playRange(35900, 35999, 30, 35999).to).toBeCloseTo(35999 / 30);
  });

  it("dims leading zeros but always keeps the last seconds digit", () => {
    expect(timecode(8881, 30)).toEqual({ lead: "00:0", rest: "4:56.03" });
    expect(timecode(12, 30)).toEqual({ lead: "00:00:0", rest: "0.40" });
    expect(timecode(0, 30)).toEqual({ lead: "00:00:0", rest: "0.00" });
    expect(timecode(36000 * 3, 30)).toEqual({ lead: "0", rest: "1:00:00.00" });
  });
});
