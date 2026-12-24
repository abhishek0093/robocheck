import { describe, expect, it } from "vitest";
import { episodeNames, hasNames, moveHighlight, nameChoices } from "./names";
import type { ReviewFile, Segment } from "./types";

const TASK: [string, number][] = [["open bin", 3], ["pick trash bag", 2], ["Pick trash from the floor", 1]];
const HERE = ["pick trash", "pick trash", "open bin"];
const names = (c: ReturnType<typeof nameChoices>) => c.groups.map((g) => [g.title, g.options.map((o) => `${o.name} ${o.uses}`)]);

describe("the step-name list", () => {
  it("shows every name, this episode first, while the text is the saved name", () => {
    const c = nameChoices(HERE, TASK, "pick trash", "pick trash");
    expect(names(c)).toEqual([
      ["This episode", ["open bin 4", "pick trash 2"]], // most used first; a name used here and elsewhere counts both
      ["Other episodes of this task", ["pick trash bag 2", "Pick trash from the floor 1"]],
    ]);
    expect(c.options.map((o) => o.name)).toEqual(["open bin", "pick trash", "pick trash bag", "Pick trash from the floor"]);
    expect(c.notice).toBe(null);
  });

  it("filters by substring, ignoring case, once the text changes, one row per name", () => {
    const c = nameChoices(HERE, TASK, "PICK TR", "pick trash");
    expect(names(c)).toEqual([
      ["This episode", ["pick trash 2"]],
      ["Other episodes of this task", ["pick trash bag 2", "Pick trash from the floor 1"]],
    ]);
  });

  it("hides a group with no match and gives the notice only when no name matches exactly", () => {
    expect(names(nameChoices(HERE, TASK, "bag", ""))).toEqual([["Other episodes of this task", ["pick trash bag 2"]]]);
    expect(nameChoices(HERE, TASK, "pick tr", "").notice).toBe("pick tr");
    expect(nameChoices(HERE, TASK, "open bin", "").notice).toBe(null);
    expect(nameChoices(HERE, TASK, "Open bin", "").notice).toBe("Open bin"); // another spelling is a new name
    const none = nameChoices(HERE, TASK, "zzz", "");
    expect(none.groups).toEqual([]);
    expect(none.notice).toBe("zzz");
  });

  it("ties are A-Z by code point, as the server orders them", () => {
    const c = nameChoices([], [["b", 1], ["a", 1], ["B", 1]], "", "");
    expect(c.options.map((o) => o.name)).toEqual(["B", "a", "b"]);
  });

  it("opens only when the task has names", () => {
    expect(hasNames([], [])).toBe(false);
    expect(hasNames(["a"], [])).toBe(true);
    expect(hasNames([], [["a", 1]])).toBe(true);
  });

  it("takes this episode's live, named steps only", () => {
    const seg = (text: string, extra: Partial<Segment> = {}, status = "approved") =>
      ({ level: "subtask", text, idle: false, review: { status }, ...extra }) as unknown as Segment;
    const doc = { segments: [seg("a"), seg(" b "), seg("c", {}, "rejected"), seg("Idle", { idle: true }), seg(""),
      seg("Pack", { level: "episode" })] } as unknown as ReviewFile;
    expect(episodeNames(doc)).toEqual(["a", "b"]);
  });

  it("moves the highlight: none until ↓, back to none above the first row, and stays on the last", () => {
    expect(moveHighlight(null, 3, "ArrowDown")).toBe(0);
    expect(moveHighlight(0, 3, "ArrowUp")).toBe(null);
    expect(moveHighlight(null, 3, "ArrowUp")).toBe(null);
    expect(moveHighlight(1, 3, "ArrowDown")).toBe(2);
    expect(moveHighlight(2, 3, "ArrowDown")).toBe(2);
    expect(moveHighlight(null, 0, "ArrowDown")).toBe(null);
  });
});
