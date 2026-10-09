import { describe, expect, it } from "vitest";
import { actionFor, type KeyInput } from "./keys";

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
  });

  it("undo and redo use Cmd or Ctrl; bare Z does nothing", () => {
    expect(actionFor(press("z", { metaKey: true }))).toBe("undo");
    expect(actionFor(press("Z", { ctrlKey: true, shiftKey: true }))).toBe("redo");
    expect(actionFor(press("z"))).toBeNull();
  });

  it("single-letter keys are off while typing; Cmd+S still saves", () => {
    for (const key of ["a", "r", "j", "k", "n", " ", "[", "s", "Enter", "Escape"]) {
      expect(actionFor(press(key, { target: textarea }))).toBeNull();
    }
    expect(actionFor(press("a", { target: { tagName: "INPUT" } }))).toBeNull();
    expect(actionFor(press("a", { target: { isContentEditable: true } }))).toBeNull();
    expect(actionFor(press("z", { metaKey: true, target: textarea }))).toBeNull();
    expect(actionFor(press("s", { metaKey: true, target: textarea }))).toBe("save");
  });
});
