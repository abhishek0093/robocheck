import { describe, expect, it } from "vitest";
import { actionFor, EDIT_ACTIONS, type KeyInput } from "./keys";

const press = (key: string, extra: Partial<KeyInput> = {}): KeyInput => ({
  key, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false, target: { tagName: "BODY" }, ...extra,
});
const textarea = { tagName: "TEXTAREA" };

describe("key map", () => {
  it("maps the design review keys", () => {
    expect(actionFor(press("a"))).toBe("approve");
    expect(actionFor(press("A", { shiftKey: true }))).toBe("approve");
    expect(actionFor(press("j"))).toBe("next");
    expect(actionFor(press(" "))).toBe("play");
    expect(actionFor(press("ArrowLeft"))).toBe("stepBack");
    expect(actionFor(press("ArrowRight", { shiftKey: true }))).toBe("stepForward10");
    expect(actionFor(press("Escape"))).toBe("parent");
    expect(actionFor(press("+", { shiftKey: true }))).toBe("add");
    expect(actionFor(press("?", { shiftKey: true }))).toBe("help");
    expect(actionFor(press("u"))).toBe("markPending");
    expect(actionFor(press("i"))).toBe("markIdle");
    expect(actionFor(press("I", { shiftKey: true }))).toBe("markSpanIdle");
    expect(actionFor(press("f"))).toBe("toggleFailed");
    expect(actionFor(press("f", { target: { tagName: "TEXTAREA" } }))).toBe(null); // typing an f in a description
    expect(actionFor(press("J", { shiftKey: true }))).toBe("nextEpisode");
    expect(actionFor(press("t"))).toBe("mistake"); // the label mistake list (DR10)
    expect(actionFor(press("t", { target: { tagName: "TEXTAREA" } }))).toBe(null);
  });

  it("mark pending and the idle actions are edit actions, paused with the others while the server is down", () => {
    for (const action of ["approve", "reject", "markPending", "markIdle", "markSpanIdle", "add", "split", "toggleFailed", "mistake"] as const) {
      expect(EDIT_ACTIONS.has(action)).toBe(true);
    }
    expect(EDIT_ACTIONS.has("next")).toBe(false);
  });

  it("M merges; ⌘⌫ or Ctrl+⌫ deletes, never a bare Backspace; Shift+F10 or the menu key opens the row menu", () => {
    expect(actionFor(press("m"))).toBe("merge");
    expect(actionFor(press("Backspace", { metaKey: true }))).toBe("delete");
    expect(actionFor(press("Backspace", { ctrlKey: true }))).toBe("delete");
    expect(actionFor(press("Delete", { metaKey: true }))).toBe("delete");
    expect(actionFor(press("Backspace"))).toBeNull(); // after Enter commits a name, a typo fix must not delete
    expect(actionFor(press("Delete"))).toBeNull();
    expect(actionFor(press("Backspace", { metaKey: true, target: textarea }))).toBeNull(); // the text field's own ⌘⌫
    expect(actionFor(press("F10", { shiftKey: true }))).toBe("rowMenu");
    expect(actionFor(press("ContextMenu"))).toBe("rowMenu");
    expect(actionFor(press("F10"))).toBeNull();
    expect(EDIT_ACTIONS.has("merge") && EDIT_ACTIONS.has("delete") && !EDIT_ACTIONS.has("rowMenu")).toBe(true);
  });

  it("undo and redo use Cmd or Ctrl; bare Z does nothing", () => {
    expect(actionFor(press("z", { metaKey: true }))).toBe("undo");
    expect(actionFor(press("Z", { ctrlKey: true, shiftKey: true }))).toBe("redo");
    expect(actionFor(press("z"))).toBeNull();
  });

  it("single-letter keys are off while typing; Cmd+S still saves", () => {
    for (const key of ["a", "r", "u", "i", "j", "k", "n", " ", "[", "s", "Enter", "Escape"]) {
      expect(actionFor(press(key, { target: textarea }))).toBeNull();
    }
    expect(actionFor(press("a", { target: { tagName: "INPUT" } }))).toBeNull();
    expect(actionFor(press("a", { target: { isContentEditable: true } }))).toBeNull();
    expect(actionFor(press("z", { metaKey: true, target: textarea }))).toBeNull();
    expect(actionFor(press("s", { metaKey: true, target: textarea }))).toBe("save");
  });
});
