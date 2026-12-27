// The review key map (design D12, D15). Single-letter keys are off while typing in a text field.

export type Action =
  | "play" | "loop" | "next" | "prev" | "nextPending" | "approve" | "reject" | "editText" | "comment"
  | "setStart" | "setEnd" | "stepBack" | "stepForward" | "stepBack10" | "stepForward10"
  | "child" | "parent" | "chipCycle" | "chipEpisode" | "chipSubtask"
  | "undo" | "redo" | "save" | "help" | "add" | "split" | "markPending" | "markIdle" | "markSpanIdle"
  | "merge" | "delete" | "rowMenu" | "toggleFailed" | "mistake" | "nextEpisode";

/** Actions that change the document: off while edits are paused (server down). */
export const EDIT_ACTIONS: ReadonlySet<Action> = new Set<Action>(
  ["approve", "reject", "markPending", "setStart", "setEnd", "add", "split", "markIdle", "markSpanIdle", "merge",
    "delete", "toggleFailed", "mistake"]);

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
  u: "markPending", i: "markIdle", m: "merge", e: "editText", c: "comment", "[": "setStart", "]": "setEnd", Enter: "child", Escape: "parent",
  "1": "chipCycle", "2": "chipEpisode", "3": "chipSubtask", "?": "help", "+": "add", "=": "add", s: "split",
  f: "toggleFailed", t: "mistake",
};

export function actionFor(e: KeyInput): Action | null {
  const mod = e.metaKey || e.ctrlKey;
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (mod && !e.altKey) {
    if (key === "s") return "save";
    if (isTyping(e.target)) return null; // text fields keep their own undo and ⌘⌫
    if (key === "z") return e.shiftKey ? "redo" : "undo";
    // ⌘⌫ deletes, like Finder's Move to Trash: a bare Backspace after Enter commits a name must never delete.
    if (e.key === "Backspace" || e.key === "Delete") return "delete";
    return null;
  }
  if (e.altKey || isTyping(e.target)) return null;
  if (e.key === "ArrowLeft") return e.shiftKey ? "stepBack10" : "stepBack";
  if (e.key === "ArrowRight") return e.shiftKey ? "stepForward10" : "stepForward";
  if (key === "z") return null; // bare Z is deliberately unused (design D7)
  if (key === "i" && e.shiftKey) return "markSpanIdle";
  if (key === "j" && e.shiftKey) return "nextEpisode";
  if (e.key === "ContextMenu" || (e.key === "F10" && e.shiftKey)) return "rowMenu";
  return PLAIN[key] ?? PLAIN[e.key] ?? null;
}

export const KEY_LIST: [string, string][] = [
  ["Space", "Play or pause; at the segment's end, replay it; outside it, select and play the step there"],
  ["J / K", "Next / previous in the guided walk"],
  ["N", "Next undecided segment"],
  ["Shift + J", "Next episode of this task to review (saves this one first)"],
  ["A / R / U", "Approve / reject / back to pending (A also restores a rejected or deleted segment)"],
  ["I", "Mark idle at the playhead: nothing useful happens there"],
  ["Shift + I", "Mark the selected rejected span idle"],
  ["F", "Mark the selected subtask a failed attempt, or a success again"],
  ["E / C", "Edit description / add comment"],
  ["T", "Change the label mistake of the selected subtask"],
  ["[ / ]", "Set start / end to the playhead; pushes a touching neighbour"],
  ["← / →", "Step one frame"],
  ["Shift + ← / →", "Step ten frames"],
  ["Enter", "Go into the selection's first child"],
  ["Esc", "Go up to the parent"],
  ["L", "Loop on or off"],
  ["1 / 2 / 3", "Cycles / Episodes / Subtasks"],
  ["+", "New step from the playhead: opens the panel to mark its span (in a gap, the whole gap)"],
  ["S", "Cut the selection in two at the playhead; both halves keep its text"],
  ["M", "Merge the selection with the next segment"],
  ["⌘⌫", "Delete the selection: not a real step; an episode goes with its subtasks (A restores it)"],
  ["Shift + F10", "Open the selected row's menu (add above / below, merge, delete)"],
  ["⌘Z / ⇧⌘Z", "Undo / redo (Ctrl on other systems)"],
  ["⌘S", "Save"],
  ["?", "Show this key list"],
];
