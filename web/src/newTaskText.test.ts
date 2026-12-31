import { describe, expect, it } from "vitest";
import { addText, foundText } from "./newTaskText";
import type { Found } from "./types";

const set = (o: object) => ({ kind: "dataset", hub: true, name: "o/n", labelled: false, tasks: [["Stack", 85]], task: "Stack", left: 85, count: 20, need_mb: 522, ...o }) as Found;

describe("New task", () => {
  it("says what was found and what the button does", () => {
    const videos = { kind: "videos", source: "/x", videos: 1, width: 640, height: 480, name: "local/x" } as Found;
    expect([foundText(videos), addText(videos)]).toEqual(["1 video, 640x480.", "Add 1 episode"]);
    expect(foundText(set({}))).toBe("LeRobot v3 dataset o/n: 85 episodes, no step labels. Task: Stack.");
    expect(addText(set({}))).toBe("Download 522 MB and add 20 episodes");
    expect(addText(set({ need_mb: 0, count: 1 }))).toBe("Add 1 episode");
    expect(addText(set({ left: 0 }))).toBe("Nothing new to add");
    expect(addText(set({ need_mb: 14200 }))).toContain("14 GB");
  });
});
