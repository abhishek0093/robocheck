// The label mistake line and its Change list (design review DR10/DR11). Python derives the kinds (reviews.view
// "mistakes"); a reviewer's choice in Review.error_type overrides them.
import type { ErrorType, Segment } from "./types";

/** The Change list's choices after "From your edits", in order. */
export const MISTAKE_CHOICES: ErrorType[] = ["wrong_name", "invented", "missed", "boundary", "out_of_order", "none"];

export const MISTAKE_NAMES: Record<string, string> = {
  wrong_name: "Wrong name", invented: "Invented", missed: "Missed", boundary: "Boundary", out_of_order: "Out of order",
  none: "None", granularity: "Split or merged, not counted",
};

const named = (kinds: string[]) => kinds.map((k) => MISTAKE_NAMES[k] ?? k).join(", ");

/** What the reviewer's edits say, for the "From your edits" choice: "Wrong name, Boundary", "None", "Not decided yet"
 *  for a step still pending (or rejected with nothing in its place), or "Wrong name, not decided yet" for a pending
 *  step already renamed. */
export function derivedText(derived: string[]): string {
  const kinds = derived.filter((k) => k !== "unresolved");
  if (derived.includes("unresolved")) return kinds.length ? `${named(kinds)}, not decided yet` : "Not decided yet";
  return kinds.length ? named(kinds) : "None";
}

/** The line's value: "Wrong name (from your edit)", "Out of order (set by you)", "None", "Not decided yet", or
 *  "Wrong name (from your edit), not decided yet" for a pending step already renamed. */
export function mistakeText(s: Segment, derived: string[]): string {
  const chosen = s.review.error_type;
  if (chosen) return `${MISTAKE_NAMES[chosen]} (set by you)`;
  const kinds = derived.filter((k) => k !== "unresolved");
  if (!kinds.length) return derivedText(derived);
  const from = `${named(kinds)} (from your edit${kinds.length > 1 ? "s" : ""})`;
  return derived.includes("unresolved") ? `${from}, not decided yet` : from;
}
