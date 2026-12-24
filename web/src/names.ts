// The step-name list (eng D24/D25, design review 2026-12-22 D28-D33): the names of this episode's steps first, then
// those of the task's other episodes (sent by the server with their uses), each most used first, ties A-Z. Pure.
import type { ReviewFile } from "./types";

export interface NameOption { name: string; uses: number }
export interface NameGroup { title: string; options: NameOption[] }
export interface NameChoices {
  groups: NameGroup[]; // only groups with a match
  options: NameOption[]; // every option in display order: what ↑/↓ walk
  notice: string | null; // the typed name when it is not an existing one (design D32)
}

/** The names of this episode's live steps, as many times as each is used (idle marks and rejected steps left out). */
export function episodeNames(doc: ReviewFile): string[] {
  return doc.segments.filter((s) => s.level === "subtask" && s.review.status !== "rejected" && !s.idle && s.text.trim())
    .map((s) => s.text.trim());
}

/** Whether the list ever opens: the task has at least one name (design D32). */
export function hasNames(here: string[], task: [string, number][]): boolean {
  return here.length > 0 || task.length > 0;
}

const byCode = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0); // the server's order for ties

/** The list for the text in the box. saved is the step's name as saved: until the text differs from it the list is
 *  unfiltered (design D28); after that it keeps names containing the typed text, ignoring case. */
export function nameChoices(here: string[], task: [string, number][], typed: string, saved: string): NameChoices {
  const uses = new Map<string, number>(task);
  const mine = new Set<string>();
  for (const name of here) {
    mine.add(name);
    uses.set(name, (uses.get(name) ?? 0) + 1);
  }
  const query = typed.trim().toLowerCase();
  const filtering = typed !== saved;
  const keep = (name: string) => !filtering || name.toLowerCase().includes(query);
  const order = (a: string, b: string) => uses.get(b)! - uses.get(a)! || byCode(a, b);
  const pick = (names: Iterable<string>) => [...names].filter(keep).sort(order).map((name) => ({ name, uses: uses.get(name)! }));
  const groups = [
    { title: "This episode", options: pick(mine) },
    { title: "Other episodes of this task", options: pick([...uses.keys()].filter((n) => !mine.has(n))) },
  ].filter((g) => g.options.length > 0);
  const typedName = typed.trim();
  return { groups, options: groups.flatMap((g) => g.options),
    notice: filtering && typedName && !uses.has(typedName) ? typedName : null };
}

/** The highlight after ↓ or ↑ (design D29): none until ↓; ↓ from none goes to the first row, ↑ on the first row back
 *  to none, and ↓ on the last row stays. */
export function moveHighlight(active: number | null, count: number, key: "ArrowDown" | "ArrowUp"): number | null {
  if (count === 0) return null;
  if (key === "ArrowDown") return active === null ? 0 : Math.min(active + 1, count - 1);
  return active === null || active === 0 ? null : active - 1;
}
