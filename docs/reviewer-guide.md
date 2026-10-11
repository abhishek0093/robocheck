# Reviewer guide

This guide is for people reviewing videos in egoreview. It explains what each status means and how to do every
task, step by step. Press `?` in the app for the key list at any time.

## What you are doing

A model (or a hand-written seed) has cut each video into a hierarchy of segments:

- **Cycle:** one full repetition of the job, for example "Pack a stack of shirts into polybags".
- **Episode:** one complete task inside a cycle, for example "Pack one shirt into a polybag".
- **Subtask:** one meaningful step inside an episode, for example "Insert the shirt into the polybag".
- **Other:** something outside every cycle and episode (a break, a walk away).

Your job is to make every subtask right: its span (first and last frame) and its description. What you approve
becomes training data: **approved subtasks under an approved episode are exported**, one row each.

Every decision is reversible, and nothing is saved until you press ⌘S.

## The screen

- **Left: the outline.** Every segment in time order. Cycles, episodes and subtasks nest; numbers like `1.2.3`
  mean cycle 1, episode 2, subtask 3. The chips at the top (Cycles, Episodes, Subtasks) choose what J and K walk
  through. Each episode ends with a close-out row ("1.2 · 3/6 decided") where you approve the episode.
- **Middle: the video.** Under it, the frame bar (Play, timecode, frame number), three lanes (cycle and other,
  episode, subtask) for the whole video, and the zoom strip: the selected episode with 5 s either side, where you
  can drag a segment's edges.
- **Right: the editor.** The selected segment: its status, frames, description, the Approve and Reject buttons,
  six smaller buttons (Add above, Add below, Delete, Merge next, Pending, Span idle) and comments.

Selecting a segment plays it from 1 s before its start to 0.5 s after its end, then pauses. Space plays or
pauses; at the end it replays the segment.

## Statuses and what they mean

| Status | Meaning | Exported? | Shown as |
|---|---|---|---|
| **Pending** | Not decided yet. Every prediction and every added segment starts here. | No | ○, hollow outline |
| **Approved** | You checked the span and the text, and they are right. | Subtasks, once their episode is approved | ✓, green fill |
| **Rejected** | Wrong as given. Kept for model scoring. | No | ✕, red hatch |
| **Deleted** | Not a real step at all. Kept for model scoring. | No | ✕, struck through, no number |

**Idle** is a label, not a status: a span where nothing useful happens (waiting, a pause between steps). Idle
segments are created approved and are never exported as steps.

**Edited (✎)** means the span or text differs from what the model predicted. **Error (⚠)** means a segment
breaks a rule, for example a subtask that sits outside every episode; the editor says what is wrong.

### Which one do I choose?

| What you see in the video | What to do |
|---|---|
| The step is right | A |
| The step is real but its span is off | Fix the span with `[` `]` or by dragging, then A |
| The step is real but its description is off | E, fix the text, Enter, then A |
| The step is wrong and you want to come back to it | R (it stays in the walk) |
| The step does not exist | Delete, ⌘⌫ |
| One predicted step is really two | S at the boundary, or Add above / below |
| Two predicted steps are really one | M (merge with next) |
| A step is missing | Add above / below, or `+` at the playhead |
| Nothing useful happens | I at the playhead (or Shift+I on a rejected span) |

## The basic loop

1. Pick a video in the header. It opens on the first pending subtask.
2. Watch it. Press A if it is right. Otherwise fix it (below) and then press A.
3. Press J for the next subtask (K goes back). N jumps to the next pending one.
4. After an episode's last subtask, J lands on its close-out row. When the subtasks are decided, press A to
   approve the episode; its approved subtasks then export.
5. Press ⌘S to save.

## Fixing a span

- Move the playhead: ← and → step one frame, Shift+← and Shift+→ ten. Click the zoom strip's time ruler, or a
  lane between blocks, to jump.
- `[` sets the start to the frame on screen. `]` sets the end to just after the frame on screen, so the frame you
  see is the last frame of the segment.
- Or drag a segment's edge in the zoom strip.
- **Neighbours move with you.** Subtasks share boundaries: moving an edge into the next (or previous) subtask
  pushes that subtask's edge along, and the zoom strip shows it while you drag. A neighbour always keeps at least
  one frame; if you would cover it completely, you are asked to merge instead. Moving an edge away never pulls the
  neighbour along; it leaves a gap.
- If a pushed neighbour was approved, it goes back to pending (you have not seen its new span); the toast says so.
- A subtask cannot leave its episode. "Extend Episode 1.2 first" means: select the episode, move its edge, then
  try again.

## Fixing a description

Press E (or click the box), type, press Enter to keep it or Esc to cancel. Episode descriptions are the task name.
A step with no description cannot be approved ("Describe it first (E)").

## Adding a missing step

Example: in Episode 1.2, between Subtask 1.2.3 "Insert the shirt into the polybag" and 1.2.4 "Reach the tape
dispenser", the worker folds the sealing and packs the bag opening. The model missed it.

**With the mouse:**
1. Click Subtask 1.2.3 (the step the missing one follows).
2. In the editor, click **Add below** (or open the row's menu with "⋯" or a right-click and choose
   **Add subtask below**). A new subtask takes the last 2 s of 1.2.3 (half of it, if 1.2.3 is shorter than 4 s).
   It becomes 1.2.4, and the steps after it are renumbered (the toast names the first one).
3. The description box is ready: type "Fold the sealing and pack the bag opening" and press Enter.
4. Watch it, then fix its edges: `[` on its first frame (this pushes 1.2.3's end back) and `]` on its last frame
   (this pushes the next step's start).
5. Check 1.2.3 again (it is pending again if it was approved and got shorter), then approve both.

Use **Add above** when the missing step comes before the selected one.

**With the keyboard:** select 1.2.3, move the playhead to where the missing step starts (inside 1.2.3), press
`+`. The new step runs from the playhead to the end of 1.2.3, and 1.2.3 now ends at the playhead. Your keys stay
on the timeline, so you can step to the missing step's end and press `]` right away; press E to name it.

`+` only cuts the selected segment. If the playhead is inside a different subtask (playback stops 0.5 s past the
end, which is usually inside the next one), it tells you to select that one first. In a gap between segments, `+`
adds a 2 s segment there.

An episode with no subtasks: open its row menu and choose **Add subtask**.

## Two steps predicted as one: split

Move the playhead to the boundary inside the segment and press S. The segment is replaced by two halves that keep
its description; edit each. The original is kept, rejected, so the model's mistake is still on record.

Difference from Add: S says "the model glued two steps together"; Add says "the model missed a step".

## One step predicted as two: merge

Select the first of the two and press M (or **Merge next** in the editor, or **Merge with next** in the row menu).
They are replaced by one subtask from the first's start to the second's end, with both descriptions joined
("Insert the shirt; Fold the opening"); edit the text, then approve. A gap between them is absorbed. Only
neighbouring subtasks in the same episode merge; the last subtask of an episode has nothing to merge with.

## A step that is not real: delete

Select it and press ⌘⌫ (Ctrl+⌫ on other systems), or **Delete** in the editor or the row menu. A bare Backspace
never deletes, so fixing a typo is safe.

The segment stays in the file, marked deleted: it is struck through in the outline with no number, drawn as a thin
bar, skipped by J and K, and never exported. The selection moves on to the next item. ⌘Z undoes it; or select the
deleted row later and press A to restore it.

Deleting an episode leaves its subtasks without an episode (the toast says how many); they are flagged until you
move them into one or delete them too.

**Delete or reject?** Reject (R) means "wrong as given": the segment stays in the walk so you can fix it later,
and the editor reminds you that ⌘⌫ deletes it. Delete means "not a real step". If you rejected a segment you
added yourself, it counts as deleted.

## Nothing useful happens: idle

Press I with the playhead in the quiet span:
- inside an episode, it adds an approved idle subtask (about 2 s; stretch it with `[` `]`);
- outside every cycle, it adds an idle other segment;
- between two episodes of a cycle there is nothing to mark: that time already counts as no task.

To turn a wrongly predicted span into idle: select it, press R, then Shift+I (or **Span idle** in the editor). The
idle segment takes its exact frames.

## Changing your mind

- U puts a segment back to pending.
- A restores a rejected or deleted segment as approved; U restores it as pending.
- A restore that would break a rule is refused with the fix, in frames you can follow literally, for example
  "Would overlap Subtask 1.2.4, which starts at frame 611; this one's last frame must be 610 or earlier (] on
  frame 610)". The editor's status line says what a restore needs before you try: "A restores it",
  "overlaps Subtask 1.2.4 · crop this one, then A", "merged into 1.2.3", "split into 1.2.4, 1.2.5".
- ⌘Z undoes the last change and reselects the segment it changed; ⇧⌘Z redoes.

## Comments

Press C, type, Enter. Comments are kept with the segment and saved with the file.

## Saving and exporting

- ⌘S saves the next revision of `reviews/<video_id>.json`. If someone else saved since you opened the video, you
  choose Overwrite or Reload; nothing is overwritten silently.
- `make export` writes the approved subtasks under approved episodes to `exports/<video_id>.jsonl` and prints how
  many approved subtasks it skipped and why (episode not approved, a rule error, idle).

## Keys

| Key | Action |
|---|---|
| Space | Play or pause; at the segment's end, replay it |
| J / K | Next / previous in the walk |
| N | Next pending |
| A / R / U | Approve / reject / back to pending (A also restores) |
| E / C | Edit description / add a comment |
| `[` / `]` | Start / end to the playhead (pushes a touching neighbour) |
| ← / → | One frame (Shift: ten) |
| `+` | New step at the playhead inside the selection |
| S | Split the selection at the playhead |
| M | Merge with the next segment |
| ⌘⌫ | Delete |
| I / Shift+I | Idle at the playhead / over a rejected span |
| Shift+F10 | The selected row's menu |
| Enter / Esc | Into the first child / up to the parent |
| 1 / 2 / 3 | Walk cycles / episodes / subtasks |
| L | Loop on or off |
| ⌘Z / ⇧⌘Z | Undo / redo |
| ⌘S | Save |
| ? | All keys and statuses |

## When something goes wrong

- **"This video could not be played."** The sample videos are H.265: use Chrome, Edge or Safari, then Reload.
- **"Couldn't apply your last change: server not responding."** Start the app with `make review`, then Retry.
- **"reviews/<video>.json can't be read: …"** The message names the line or segment and field. Fix or move the
  file, then Reload; the app never falls back to the predictions silently.
- **A refused edit** always says why and what to do first, in the editor (for the selected segment) or in the
  toast (for actions at the playhead).
