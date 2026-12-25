import { describe, expect, it } from "vitest";
import { derivedText, mistakeText } from "./mistakes";
import type { ErrorType, Segment } from "./types";

const step = (error_type: ErrorType | null = null) => ({ review: { error_type } }) as unknown as Segment;

describe("the label mistake line", () => {
  it("names derived kinds as from your edits", () => {
    expect(mistakeText(step(), ["wrong_name"])).toBe("Wrong name (from your edit)");
    expect(mistakeText(step(), ["wrong_name", "boundary"])).toBe("Wrong name, Boundary (from your edits)");
    expect(mistakeText(step(), ["granularity"])).toBe("Split or merged, not counted (from your edit)");
  });
  it("reads None when nothing was derived, and Not decided yet for an undecided step", () => {
    expect(mistakeText(step(), [])).toBe("None");
    expect(mistakeText(step(), ["unresolved"])).toBe("Not decided yet");
  });
  it("previews what a pending step's edits will count as", () => {
    expect(mistakeText(step(), ["unresolved", "wrong_name"])).toBe("Wrong name (from your edit), not decided yet");
    expect(derivedText(["unresolved", "wrong_name", "boundary"])).toBe("Wrong name, Boundary, not decided yet");
  });
  it("shows a reviewer's choice over the derived kinds", () => {
    expect(mistakeText(step("out_of_order"), ["wrong_name"])).toBe("Out of order (set by you)");
    expect(mistakeText(step("none"), ["boundary"])).toBe("None (set by you)");
  });
  it("gives the From your edits choice its derived text", () => {
    expect(derivedText(["missed"])).toBe("Missed");
    expect(derivedText([])).toBe("None");
  });
});
