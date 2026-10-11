// The review key map (design D12, D15). Single-letter keys are off while typing in a text field.

export type Action =
  | "play" | "loop" | "next" | "prev" | "nextPending" | "approve" | "reject" | "editText" | "comment"
  | "setStart" | "setEnd" | "stepBack" | "stepForward" | "stepBack10" | "stepForward10"
  | "child" | "parent" | "chipCycle" | "chipEpisode" | "chipSubtask"
  | "undo" | "redo" | "save" | "help" | "add" | "split" | "markPending" | "markIdle" | "markSpanIdle";

/** Actions that change the document: off while edits are paused (server down). */
export const EDIT_ACTIONS: ReadonlySet<Action> = new Set<Action>(
  ["approve", "reject", "markPending", "setStart", "setEnd", "add", "split", "markIdle", "markSpanIdle"]);

export interface KeyInput {
  key: string;
  metaKey: boolean;
  ctrlKey: boolean;
  shiftKey: boolean;
  altKey: boolean;
  target: { tagName?: string; isContentEditable?: boolean } | null;
}

export function isTyping(target: KeyInput["target"]): boolean {
  if (!target) return false;
  const tag = (target.tagName ?? "").toUpperCase();
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(target.isContentEditable);
}

const PLAIN: Record<string, Action> = {
  " ": "play", l: "loop", j: "next", k: "prev", n: "nextPending", a: "approve", r: "reject",
  u: "markPending", i: "markIdle", e: "editText", c: "comment", "[": "setStart", "]": "setEnd", Enter: "child", Escape: "parent",
  "1": "chipCycle", "2": "chipEpisode", "3": "chipSubtask", "?": "help", "+": "add", "=": "add", s: "split",
};

export function actionFor(e: KeyInput): Action | null {
  const mod = e.metaKey || e.ctrlKey;
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (mod && !e.altKey) {
    if (key === "s") return "save";
    if (isTyping(e.target)) return null; // text fields keep their own undo
    if (key === "z") return e.shiftKey ? "redo" : "undo";
    return null;
  }
  if (e.altKey || isTyping(e.target)) return null;
  if (e.key === "ArrowLeft") return e.shiftKey ? "stepBack10" : "stepBack";
  if (e.key === "ArrowRight") return e.shiftKey ? "stepForward10" : "stepForward";
  if (key === "z") return null; // bare Z is deliberately unused (design D7)
  if (key === "i" && e.shiftKey) return "markSpanIdle";
  return PLAIN[key] ?? PLAIN[e.key] ?? null;
}

export const KEY_LIST: [string, string][] = [
  ["Space", "Play or pause; at the segment's end, replay it"],
  ["J / K", "Next / previous in the guided walk"],
  ["N", "Next undecided segment"],
  ["A / R / U", "Approve / reject / back to pending (A also restores a rejected segment)"],
  ["I", "Mark idle at the playhead: nothing useful happens there"],
  ["Shift + I", "Mark the selected rejected span idle"],
  ["E / C", "Edit description / add comment"],
  ["[ / ]", "Set start / end to the playhead"],
  ["← / →", "Step one frame"],
  ["Shift + ← / →", "Step ten frames"],
  ["Enter", "Go into the selection's first child"],
  ["Esc", "Go up to the parent"],
  ["L", "Loop on or off"],
  ["1 / 2 / 3", "Cycles / Episodes / Subtasks"],
  ["+", "Add a segment at the playhead"],
  ["S", "Split the selected segment at the playhead"],
  ["⌘Z / ⇧⌘Z", "Undo / redo (Ctrl on other systems)"],
  ["⌘S", "Save"],
  ["?", "Show this key list"],
];
