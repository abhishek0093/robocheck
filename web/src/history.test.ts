import { describe, expect, it } from "vitest";
import { History } from "./history";

describe("History", () => {
  it("undoes and redoes every change since the video opened", () => {
    const h = new History("v0");
    h.push("v1", "Approved 2.3.1", "s1");
    h.push("v2", "Rejected 2.3.2", "s2");
    expect(h.undo()).toMatchObject({ label: "Rejected 2.3.2", focus: "s2" }); // reselects the segment it acted on
    expect(h.current).toBe("v1");
    expect(h.undo()?.label).toBe("Approved 2.3.1");
    expect(h.undo()).toBeNull();
    expect(h.current).toBe("v0");
    expect(h.redo()).toMatchObject({ label: "Approved 2.3.1", focus: "s1" });
    expect(h.current).toBe("v1");
  });

  it("a new change after undo discards the redo branch", () => {
    const h = new History("v0");
    h.push("v1", "a");
    h.push("v2", "b");
    h.undo();
    h.push("v3", "c");
    expect(h.canRedo).toBe(false);
    expect(h.current).toBe("v3");
  });

  it("counts unsaved changes from the saved point, in both directions", () => {
    const h = new History("v0");
    expect(h.unsaved).toBe(0);
    h.push("v1", "a");
    h.push("v2", "b");
    expect(h.unsaved).toBe(2);
    h.markSaved("v2-saved");
    expect(h.unsaved).toBe(0);
    expect(h.current).toBe("v2-saved");
    h.undo();
    expect(h.unsaved).toBe(1);
    h.redo();
    expect(h.unsaved).toBe(0);
  });

  it("a save that answers after a newer change marks only the entry it saved", () => {
    // Regression (pre-publish review C2): the save's answer replaced whatever entry was current when it arrived,
    // silently undoing a change made while the save was in flight.
    const h = new History("v0");
    h.push("v1", "a");
    const saving = h.currentEntry;
    h.push("v2", "b"); // made while the save is in flight
    h.markSaved("v1-saved", saving);
    expect(h.current).toBe("v2");
    expect(h.unsaved).toBe(1);
    h.undo();
    expect(h.current).toBe("v1-saved");
    expect(h.unsaved).toBe(0);
  });

  it("a save whose entry was cut off by undo and a new change never reads as saved", () => {
    const h = new History("v0");
    h.push("v1", "a");
    const saving = h.currentEntry;
    h.undo();
    h.push("v2", "b"); // takes the saved entry's place
    h.markSaved("v1-saved", saving);
    expect(h.current).toBe("v2");
    expect(h.unsaved).toBeGreaterThan(0);
  });

  it("stays dirty when the saved point is cut off by a new branch", () => {
    const h = new History("v0");
    h.push("v1", "a");
    h.markSaved("v1");
    h.undo();
    h.push("v2", "b");
    expect(h.unsaved).toBeGreaterThan(0);
  });
});
