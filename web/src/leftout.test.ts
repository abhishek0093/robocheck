import { describe, expect, it } from "vitest";
import { leftOutRows, placeLeftOut } from "./leftout";

const note = (text: string, start_s: number, end_s: number, reason = "shorter than a frame", kept = false) =>
  ({ text, start_s, end_s, reason, kept });

describe("labels the import left out", () => {
  it("says where and why, and leaves out clipped labels the import kept", () => {
    const rows = leftOutRows([note("Release", 30.5, 31, "outside episode"), note("Grasp", 15.6, 15.63),
      note("Lift", -2, -1, "outside episode"), note("Kept", 2, 40, "outside episode", true)], 20, 600);
    expect(rows.map((r) => [r.where, r.frame, r.text])).toEqual([
      ["before", 0, "f-40 · Lift · outside episode"],
      ["inside", 312, "f312 · Grasp · too short (0.03 s)"],
      ["after", 599, "f610 · Release · outside episode"],
    ]);
  });

  it("places inside rows at their time, one level in under an open row, hidden under a collapsed one", () => {
    const row = (start: number, depth: number, extra = {}) => ({ start, depth, hasKids: false, open: false, ...extra });
    const episode = row(0, 0, { hasKids: true, open: true });
    const rows = [episode, row(0, 1), row(300, 1), { ...row(0, 1), closeOut: true }];
    const left = leftOutRows([note("Lift", -2, -1, "outside episode"), note("Grasp", 15.6, 15.63),
      note("Release", 30.5, 31, "outside episode")], 20, 600);
    const placed = placeLeftOut(rows, left);
    expect(placed.map((r) => ("text" in r ? `${r.where}@${r.depth}` : `row ${r.start}`))).toEqual([
      "before@0", "row 0", "row 0", "row 300", "inside@1", "row 0", "after@0"]);
    const collapsed = placeLeftOut([{ ...episode, open: false }], left);
    expect(collapsed.map((r) => ("text" in r ? r.where : "row"))).toEqual(["before", "row", "after"]);
  });
});
