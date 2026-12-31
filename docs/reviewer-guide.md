# Reviewer guide

This guide is for people reviewing videos in robocheck. It explains what each status means and how to do every
task, step by step. Press `?` in the app for the key list at any time.

Reviewing a LeRobot dataset? Start with [A LeRobot episode](#a-lerobot-episode). Many examples below come from a
shirt-packing video that also has cycles and several episodes, which LeRobot episodes don't.

## A LeRobot episode

- **The dataset fixes the episode**: its start, end and task name are locked. You edit the subtasks inside it.
- **The draft line** above the outline says whose labels you started from: the dataset's, a model's or Claude's. Until
  you make the first change you can switch to another draft there; afterwards your review keeps the one it started from.
- **Next episode (⇧J)** saves and opens the next episode of the same task that is not finished.
- **The episode list** (the picker at the top) opens on the dataset you are reviewing; choose All under Dataset for the others.
- **+ New task**, the first row of the episode list, adds a folder of videos or a dataset ([usage](usage.md#add-data-new-task)).
- **Overview** in the header opens the task's page: drafting with Claude, training a model, writing the labelled dataset, the
  scores, what was wrong in the dataset's labels and how many fixes each draft needed. Your review stays open underneath, unsaved changes included; Esc goes back.
- **Use the same words for the same step.** The model learns the names you approve, and "pick up food" and "grab the
  food" are two steps to it. The name list (E) shows the ones already used.
- **Leave no gaps** if the labels should go back into the dataset: LeRobot's format runs each step until the next one
  starts, so an episode with an uncovered or idle stretch can't be written back.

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
  through. Each episode ends with a close-out row ("1.2 · 3/6 decided"); the episode approves itself when its
  last subtask is decided, and A on that row approves it by hand.
- **Middle: the video.** Under it, the frame bar (Play, timecode, frame number), three lanes (cycle and other,
  episode, subtask) for the whole video, and the zoom strip: the selected episode with 5 s either side, where you
  can drag a segment's edges. Hover a block in either to see its number and description ("Subtask 1.2.3 · Insert
  the shirt into the polybag", cut at 80 characters).
- **The zoom strip follows the playhead.** When playback (or a step) takes the playhead past the strip's edge, the
  strip turns to the next stretch with the playhead near its left edge. Scroll it sideways (a two-finger swipe, or
  the mouse wheel) to look anywhere in the video; while the playhead is out of view, playback leaves it where you
  scrolled. Selecting a segment brings back that segment's stretch.
- **Right: the editor.** The selected segment: its status, frames, description, the Approve and Reject buttons,
  six smaller buttons (Add above, Add below, Delete, Merge next, Pending, Span idle) and comments.

Selecting a segment plays exactly that segment: it starts on the segment's first frame and pauses on its last
frame. Space plays or pauses; at the end it replays the segment. Whatever plays is selected: press → past the end
(or move the playhead anywhere outside the segment) and Space selects the segment there and plays it to its end, so
the editor always describes what you are watching. While the video is paused, moving the playhead keeps the
selection, so [ and ] can still move a boundary into the next segment. After you change the segment's start or end,
the next Space replays it with the new start and end.

## Statuses and what they mean

| Status | Meaning | Exported? | Shown as |
|---|---|---|---|
| **Pending** | Not decided yet. Every prediction and every added segment starts here. | No | ○, hollow outline |
| **Approved** | You checked the span and the text, and they are right. | Subtasks, once their episode is approved | ✓, green fill |
| **Rejected** | Wrong as given. Kept for model scoring. | No | ✕, red hatch |
| **Deleted** | Not a real step at all. Kept for model scoring. | No | ✕, struck through, no number |

**Idle** is a label, not a status: a span where nothing useful happens (waiting, a pause between steps). Idle
segments are created approved and are never exported as steps.

**Failed attempt** is a label too: a subtask whose attempt did not work (the robot dropped the cube, missed the
slot) and that is usually retried right after. It shows as a red strip along the bottom of the block and a
**Failed** tag in the outline. It is still a real step, so approve it as usual; export marks it failed.

**Edited (✎)** means the span, text or outcome differs from what the model predicted. **Error (⚠)** means a segment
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
| A step is missing | Add above / below (the New subtask panel), `+` at the playhead, or right-click a gap |
| Nothing useful happens | I at the playhead (or Shift+I on a rejected span) |

### Approve, reject or leave pending

An approved step is training data, so approve only what you checked:

- **Approve (A)** when you watched the whole step, its name is the right one from the task's list, its first and
  last frames are where the action starts and ends (fix them first), and its outcome is right (F changes it).
- **Reject (R)** when a real step is there but its name or edges are wrong and you won't fix it now. It is not
  exported, and training and the model's score skip its frames, as for a pending step. It stays in the walk, so
  you can come back, fix it and approve it. It counts as decided, so its episode can approve itself.
- **Delete (⌘⌫)** when there is no step there at all. Training then learns that nothing happens there.
- **Leave it pending** when you can't tell yet: the action is hidden, the boundary is unclear, or the right name
  is not on the task's list. Press C and say why. A pending step is never exported or learned from, and its
  episode does not approve itself while the step waits, so come back to it.
- Never approve a step just to get through the episode.

### The outcome: success or failed

- **Failed** means the attempt did not reach the step's goal by its last frame: the robot dropped or missed the
  item, pushed it out of place, or stopped short. **Success** means it did.
- A retry is its own subtask: split (S) where the robot starts the step again, then press F on the first part.
- A failed attempt is still a real step: approve it, with the outcome set to Failed.
- The outcome only changes between Success and Failed (F). If the model rated a step and you can't tell which is
  right, leave the step pending and add a comment.
- A struck-through step (merged, split or deleted) keeps the model's outcome tag, as a record of what the model
  said. It is not exported.

### What each decision does

| You leave a subtask | Exported | `make train` learns | `make report` counts it as | Episode close-out |
|---|---|---|---|---|
| Approved | Yes, once its episode is approved, with its outcome | The step, if its name is on the task's list | Approved as predicted, or edited if you changed its span, name or outcome | Decided |
| Pending | No | Nothing: those frames are skipped, not counted as wrong | Not scored yet ("partial") | Not decided: the episode waits |
| Rejected | No | Nothing: its frames are skipped until you fix, replace or delete it | Rejected; its frames are not scored, and the report says how many such steps are left | Decided |
| Deleted | No | "No step here" for its frames | Deleted | Left out of the count |
| Merged or split | No | Only the steps that replaced it | Replaced | Left out of the count |

An approved subtask's outcome goes into its export row (`"outcome": "success"`, `"failed"`, or `null` when
nobody rated it) and into `make report` (a changed outcome counts as rerated). `make train` does not learn
outcomes yet.

| The episode is | Its approved subtasks |
|---|---|
| Approved (by itself when its last open subtask is decided, or A on its close-out row) | Exported and learned from |
| Pending | Learned from, but not exported; `make export` says how many it skipped |
| Rejected, because the episode is unusable (for example the video is broken, or the robot does a different task) | Neither exported nor learned from |

## The basic loop

1. Pick a video in the header. It opens on the first pending subtask.
2. Watch it. Press A if it is right. Otherwise fix it (below) and then press A.
3. Press J for the next subtask (K goes back). N jumps to the next pending one.
4. When you decide an episode's last open subtask (approve, reject or delete it), the episode is approved too and
   the message says so; its approved subtasks then export. ⌘Z undoes both. To keep the episode out of the export,
   reject it (R on the episode); an episode you set back to pending (U), from approved or rejected, stays pending
   until you decide a subtask again, and an episode you split, merge or add starts pending. J still lands on the
   close-out row after the last subtask.
5. Press ⌘S to save.

## Reviewing model predictions

When a model labelled the episode, every step starts as the model's guess, and most of your work is
checking it. In the episode list (the picker at the top), ✦ marks an episode a model drafted, until you have decided
every step; then it shows ✓ Reviewed.

- The editor shows each predicted segment's model and **confidence** (0 to 1, the model's average certainty over
  the span). A low number is a hint to watch that step more closely, not a verdict.
- Step names come from the names in earlier reviews (or a taxonomy file), so the text is usually right. What
  usually needs fixing is an edge, by about a second, and short steps the model folds into a neighbour (picking up
  the polybag or folding its opening absorbed into Insert). Split or add those (see below).
- A model that rates attempts marks the ones it thinks failed: red strip, **Failed** tag, and "Failed attempt"
  next to **Outcome** in the editor ("Success" or "Not rated" otherwise). If the robot actually managed the
  step, press F; if it failed and the model missed it, press F on that step too. The editor keeps the model's
  verdict as "Original outcome".
- Approve what is right as it is: an untouched approval counts as "approved as predicted" when the model is scored.
- `make report` scores the model's prediction against your review and counts what you changed (approved as
  predicted, edges moved, renamed, rerated, deleted, added). See [data formats](data-formats.md#report-output).
- When you finish an episode, the next **Update model** on the Overview learns from it.

## Checking a dataset's own labels

**New task**, "Check labels I already have" (or `make import-labels`) brings in the subtask labels a LeRobot dataset already has
(often written by a vision-language model, a VLM) as the episode's prediction, "From dataset". You review them like any prediction; `make audit` then
counts the VLM's mistakes from your review.

- Fix each step the way the sections below describe: rename it, move its edges, split, merge, delete what never
  happened, add what is missing. Approve what is right.
- Every subtask has a **label mistake** line in the editor, worked out from your edits: a rename is a Wrong name, a
  delete an Invented step, a step you add where none was a Missed step, an edge moved by more than 1 s a Boundary. "None" when you
  approved it as it was; "Not decided yet" while it is pending. A split or a merge is counted apart, not as a
  mistake.
- When the edits don't say it, press T (or Change) and pick the mistake. **Out of order** is the one only you can
  set: mark the one step that is out of place, not every step around it. "From your edits" goes back to what your
  edits say. Each choice is one change, undone with ⌘Z.
- Labels the import could not show (shorter than a frame, or outside the episode) are listed in the outline at their
  time, in grey with a "left out" tag. They are not steps: click one to move the playhead there, and if that step
  really happens, add it with `+`. "Hide left out (n)" above the outline hides them.
- Finish every step of every drawn episode: the audit counts finished reviews only and lists any step still pending
  or rejected with nothing in its place. Reject the episode itself only when it can't be reviewed at all; the audit
  then leaves it out and says so.

## Fixing a span

- Move the playhead: ← and → step one frame, Shift+← and Shift+→ ten. To jump, click the zoom strip's time ruler,
  a lane between blocks, or inside the selected block (lanes or zoom strip); drag on any of them, or drag the
  playhead's cap (the small triangle above the lanes and in the zoom ruler), to scrub while the video shows the
  frame under the pointer. A jump keeps the video playing if it was playing and paused if it was paused. A click on
  another block selects it and plays it from its start. With an episode or a cycle selected, the zoom strip shows its
  children, so use its ruler for precise jumps.
- `[` sets the start to the frame on screen. `]` sets the end to just after the frame on screen, so the frame you
  see is the last frame of the segment.
- Or drag a segment's edge in the zoom strip. While you drag, the video shows the frame at that edge: the first
  frame of the segment for its start, the last frame for its end.
- **Neighbours move with you.** Segments share boundaries: moving an edge into the next (or previous) subtask,
  episode or cycle pushes that one's edge along. For subtasks the zoom strip shows it while you drag; for episodes
  and cycles the toast names the edge that moved ("Cycle 2 now starts at f7,206").
  Episodes and subtasks inside follow the boundary; one that would end up split across it stops the edit and is
  named ("Episode 2.1 would fall outside; move it first"). A neighbour always keeps at least
  one frame; if you would cover it completely, you are asked to merge instead. Moving an edge away never pulls the
  neighbour along; it leaves a gap.
- If a pushed neighbour was approved, it goes back to pending (you have not seen its new span); the toast says so.
  For an episode that means its approved subtasks leave the export until you approve the episode again.
- A subtask cannot leave its episode. "Extend Episode 1.2 first" means: select the episode, move its edge, then
  try again.

## An episode in the wrong cycle

The first episode of a cycle can move into the cycle just before it, and the last one into the cycle just after:
right-click the episode's row (or its block, or select it and press Shift+F10) and choose **Move into Cycle 1**.
The receiving cycle's edge moves to the episode's edge, taking any gap between the two cycles, and the other cycle
starts (or ends) there instead. The item only appears on an episode that can move.

Example: Cycle 2's first episode (f5,708–f7,206) belongs to Cycle 1, and you had deleted it. Right-click its struck
row, choose Move into Cycle 1 ("Moved the deleted episode into Cycle 1 · Cycle 2 now starts at f7,206 · A restores
it"), then press A: it is restored as Episode 1.6 and its subtasks become 1.6.1, 1.6.2 and so on. Press Enter to go
into its subtasks and approve them with J and A. ⌘Z undoes each step.

If something sits between the two cycles, the move stops and says so ("Other 2 (frames 5,600 to 5,649) sits
between the cycles; delete it first (⌘⌫)"). You can also do it by hand: select Cycle 1 and move its end into
Cycle 2 with `]` or its edge; Cycle 2's start moves along.

## Fixing a description

Press E (or click the box), type, press Enter to keep it or Esc to cancel. Episode descriptions are the task name.
A step with no description cannot be approved ("Describe it first (E)").

On a subtask, E also opens the **name list**: this episode's step names, then those of the task's other episodes,
most used first, with how often each is used. Type to filter it. ↓ and ↑ move through it, and Enter picks the
highlighted name and saves it; with nothing highlighted, Enter keeps what you typed, which the list marks as a "New
name". A click on a name picks it too. The first Esc closes the list and keeps your text; the second cancels. Pick a
listed name when one fits, so the same step is spelled the same way everywhere. In the New subtask panel, a pick
only fills the field; Enter then adds the step.

A model's descriptions come from a fixed list of step names (the task's taxonomy file). When a step has the
wrong name, change it to the right name from that list, word for word, and keep one step per segment. The model
learns only from approved steps whose name is on the list, so "Insert the shirt and fold the opening" (two steps in
one) is not used: split it into "Insert the shirt into the polybag" and "Fold the opening of the polybag".
An action that is none of the steps (fetching or carrying a stack, anything unrelated) is not a subtask: make it an
other segment, outside the cycle. Other is never exported, and the model learns to recognise it from yours.

## Adding a missing step

Example: in Episode 1.2, between Subtask 1.2.3 "Insert the shirt into the polybag" and 1.2.4 "Reach the tape
dispenser", the worker folds the sealing and packs the bag opening. The model missed it.

**With the mouse:**
1. Click Subtask 1.2.3 (the step the missing one follows).
2. In the editor, click **Add below** (or open the row's menu with "⋯", a right-click on the row or on its block in
   the timeline, and choose **Add subtask below**). The **New subtask panel** opens under the video, in place of
   the lanes and the zoom strip. Its strip shows 1.2.3 and 1.2.4. Nothing has changed yet: if the two touch,
   nothing is marked; if there is a gap between them, the gap is marked.
3. Mark the new step. Move the playhead (← → step, Space plays) to where the missing step starts and press `[`;
   move to its last frame and press `]`. Or drag across the panel's strip, and drag the new block's edges to
   adjust it; the video shows the frame under the pointer. The panel says what will change: "Start f1,992 · End
   f2,083 · 3.03 s · Cuts 1.03 s from 1.2.3 · 1.80 s from 1.2.4", with those parts dimmed. Space plays the marked
   step.
4. Press E (or click the box), type "Fold the sealing and pack the bag opening", and press Enter (or click
   **Add subtask**).
5. The new step becomes 1.2.4 and plays; 1.2.3 now ends where it starts and the old 1.2.4 (now 1.2.5) starts
   where it ends. Both keep their status: you set those boundaries while looking at them. The toast names every
   change, and one ⌘Z takes it all back.

Use **Add above** when the missing step comes before the selected one. Esc closes the panel without changing
anything. A mark that would leave a neighbour without a frame is refused in the panel ("Subtask 1.2.3 must keep
at least one frame; merge them instead (M)"). If the new step sits inside one neighbour, the rest of that
neighbour after it is left without a step, and the panel says so before you add it.

**With the keyboard:** select 1.2.3, move the playhead to where the missing step starts (inside 1.2.3), press
`+`. The panel opens with the step marked from the playhead to the end of 1.2.3. Step to the missing step's last
frame and press `]`, E to name it, then Enter.

`+` only starts inside the selected segment. If the playhead is inside a different subtask (say you stepped past
the end), it tells you to select that one first. In a gap between segments, `+` opens the panel with the whole gap
marked.

**An empty stretch of the timeline:** right-click (two-finger click on a trackpad) or double-click the gap in the
zoom strip or the subtask lane. The menu offers **Add subtask · f1,690–f1,733 (1.43 s)**, which covers the gap
exactly, from the end of the block before it (approved or not) to the start of the next one, inside that episode;
and **Mark it idle**.

**A stretch with no episode (or no cycle):** the same click offers what is missing. Inside a cycle where no
episode covers that time, it offers **Add episode · f3,971–f5,558 (52.90 s)**, from the episode before to the
next one (or the cycle's edge). Add it, type the task name (the description box is ready), press Enter, then
right-click inside it: **Add subtask** now covers the whole new episode, and `+` or Add below split it further.
Outside every cycle it offers **Add cycle**; the "Cycle + other" lane also offers **Add other segment** and
**Mark it idle** there. With the keyboard: press 2 (Episodes) or 1 (Cycles), put the playhead in the empty stretch
and press `+`.

An episode with no subtasks: open its row menu and choose **Add subtask**; it covers the whole episode.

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

To free up the outline, click **Hide deleted (n)** under the Cycles / Episodes / Subtasks chips: deleted rows leave
the list (they stay in the file, for model scoring, and ⌘Z still works). **Show deleted (n)** brings them back, for
example to restore one. The choice is remembered in this browser. A deleted episode that still holds subtasks stays
listed, so its subtasks don't disappear with it.

Deleting an episode deletes its subtasks with it, in one step: "Deleted Episode 1.2 and its 3 subtasks". ⌘Z
brings them all back. Pressing A on the deleted episode later restores the episode alone: its subtasks stay deleted,
and U on each one restores it as pending. To redraw an episode's boundaries rather than remove it, reject it (R)
instead: its subtasks stay, ready to move into the neighbouring episode. Deleting a cycle keeps its episodes.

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

## The robot failed a step: failed attempt

Select the subtask and press F, or press **Failed** next to **Outcome** in the editor. F again marks it a success.
When the robot tries a step again, the retry is its own subtask: split the span where the retry starts (S), then
press F on the first part. Split pieces keep the outcome; a merge keeps it only when both parts agree, and
otherwise leaves it for you to rate. Only subtasks have an outcome, and a rejected one must be restored first.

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
- `make export ARGS="OWNER/NAME --task 'TASK NAME'"` writes a task's finished reviews as one file to put back into the
  dataset ([usage](usage.md#write-the-reviewed-labels-back)).
- `make export` alone writes the approved subtasks under approved episodes to `exports/<video_id>.jsonl` and prints how
  many approved subtasks it skipped and why (episode not approved, a rule error, idle).

## Keys

| Key | Action |
|---|---|
| Space | Play or pause; at the segment's end, replay it; outside it, select and play the step there |
| J / K | Next / previous in the walk |
| N | Next pending |
| ⇧J | Save, and open the task's next unfinished episode |
| A / R / U | Approve / reject / back to pending (A also restores) |
| E / C | Edit description (opens the name list on a subtask) / add a comment |
| T | The selected subtask's label mistake |
| `[` / `]` | Start / end to the playhead (pushes a touching neighbour) |
| ← / → | One frame (Shift: ten) |
| `+` | New step from the playhead: opens the New subtask panel |
| `[` `]` Enter Esc | In the panel: mark the start / end, add, cancel |
| S | Split the selection at the playhead |
| M | Merge with the next segment |
| ⌘⌫ | Delete (an episode goes with its subtasks) |
| I / Shift+I | Idle at the playhead / over a rejected span |
| F | Failed attempt, or a success again (subtasks) |
| Shift+F10 | The selected row's menu |
| Enter / Esc | Into the first child / up to the parent |
| 1 / 2 / 3 | Walk cycles / episodes / subtasks |
| L | Loop on or off |
| ⌘Z / ⇧⌘Z | Undo / redo |
| ⌘S | Save |
| ? | All keys and statuses |

## When something goes wrong

- **"This video could not be played."** Its file is missing from the data folder, or the browser can't decode the video's codec (for example AV1 or H.265): check the file or try another browser (Chrome, Edge or Safari), then Reload.
- **"Couldn't apply your last change: server not responding."** Start the app with `make review`, then Retry.
- **"reviews/<video>.json can't be read: …"** The message names the line or segment and field. Fix or move the
  file, then Reload; the app never falls back to the predictions silently.
- **A refused edit** always says why and what to do first, in the editor (for the selected segment) or in the
  toast (for actions at the playhead).

## Reference

Everything the app does, in one place.

- **Opening a video.** Pick a video in the header. It opens on the first pending subtask.
- **Playback.** Selecting a segment plays exactly that segment, from its first frame, and pauses on its last frame. Space, the Play button under the video, or a click on the video plays or pauses. At the segment's end, play replays the segment.
- **Moving the playhead.** ← and → step one frame (Shift: ten). Click the zoom strip's time ruler, or a lane between blocks, to jump there. After you move the playhead, play continues from there, past the segment's end if you are beyond it. Changing the selected segment's start or end (`[`, `]` or a drag) takes effect at once: while you drag an edge the video shows the frame at that edge, and the next Space replays the segment with its new start and end.
- **Common keys:**
  - J and K walk the episode's subtasks, then its close-out row.
  - A approves, R rejects and U returns a segment to pending. No decision is final.
  - `+` opens the New subtask panel from the playhead (in a gap: the whole gap); M merges the selection with the next one; ⌘⌫ deletes it (an episode goes with its subtasks).
  - I marks idle at the playhead: a span where nothing useful happens. Shift+I marks a selected rejected span idle.
  - N jumps to the next pending segment.
  - `[` and `]` set the start and end to the playhead; moving an edge into the next or previous subtask pushes that one's edge along.
  - ⌘Z undoes.
  - ⌘S saves.
  - ? lists every key.
- **Moving around the video.** Click or drag on the zoom strip's ruler, a lane between blocks, inside the selected block, or the playhead's cap (above the lanes and in the zoom ruler) to jump or scrub; the video keeps playing or stays paused as it was. A click on another block selects it and plays it. The zoom strip turns to the next stretch when the playhead leaves it, and scrolls sideways with a two-finger swipe or the mouse wheel. Hovering a block shows its number and description ("Subtask 1.2.3 · Insert the shirt", cut at 80 characters).
- **Editing boundaries.** Drag a segment's edge on the zoom strip. Neighbouring segments share boundaries: an edge moved into the neighbour pushes the neighbour's edge (shown live while you drag for subtasks), as long as the neighbour keeps a frame; for cycles and episodes, what is inside follows the boundary. An episode in the wrong cycle: right-click it and choose "Move into Cycle 1" (first episode of a cycle) or "Move into Cycle 3" (last). An edit that breaks the hierarchy is blocked with the fix, for example "Extend Episode 1.1 first".
- **Adding, merging and deleting steps.** Click a subtask: the editor shows Add above, Add below, Delete, Merge next, Pending and Span idle. The same actions are in the row menu ("⋯", a right-click on the row or on its block in the timeline, or Shift+F10). Add above / below opens the **New subtask panel** under the video: it shows the step before and the step after, and nothing changes until you mark the new step (`[` on its first frame, `]` after its last, or a drag across the panel's strip), name it and press Add. The parts it takes from its neighbours are dimmed and named first ("Cuts 1.03 s from 1.2.3"); they keep their status. Esc cancels. `+` opens the same panel from the playhead. A right-click or double-click on an empty part of the timeline offers "Add subtask" over exactly that gap (from the block before to the block after, inside the episode) or "Mark it idle"; where no episode covers that time it offers "Add episode" over the cycle's empty stretch, and outside every cycle "Add cycle". `+` with the Episodes or Cycles chip fills the empty stretch at the playhead the same way. Merge with next (M) replaces two neighbouring subtasks with one. Delete (⌘⌫) marks a segment as not a real step: it stays in the file, struck through and out of the walk, and A restores it. Deleting an episode deletes its subtasks too, in one undoable step; restoring the episode later leaves them deleted (U restores each as pending). "Hide deleted (n)" under the outline's chips takes deleted rows out of the list (remembered in this browser); "Show deleted (n)" brings them back. An approved subtask that a pushed edge shortens goes back to pending, and the toast says so.
- **Rejected segments.** Rejecting keeps the segment, hatched red, and A restores it, as approved (U restores it as pending). Until a live segment replaces it, it stays full height in the zoom strip, J/K still visit it, and the editor says what a restore needs: "A restores it", "overlaps Subtask 1.1.4 · crop this one, then A", "split into 1.1.4, 1.1.5", "in rejected Episode 1.1 · restore that first", or "outside every episode · move it into one, then A". Reshape it with `[` `]` or its edges, which the hierarchy rules never block; while it is selected, the zoom strip outlines where it still overlaps live segments. A restore that would break a rule is blocked with the fix in frames you can follow with `[` and `]`, for example "Would overlap Subtask 1.1.4, which starts at frame 611; this one's last frame must be 610 or earlier (] on frame 610)". A rejected segment that a live one replaced, a split original, or one you added yourself is out of the way: a thin bar in the zoom strip, struck through in the outline, skipped by J/K. To keep part of a rejected span, crop it, then approve it; to keep two parts, approve one and add the other with `+`.
- **Idle.** Reject means "the prediction is wrong"; `make report` counts rejections per model, using only segments that came from a prediction and keeping split originals and deletions apart from outright rejections. For footage where nothing useful happens, press I (or "Mark idle at playhead" in an empty outline): inside an episode it adds an approved idle subtask, and outside every cycle an idle other segment; stretch it with `[` `]`. Between two episodes of a cycle there is nothing to mark: that time already counts as no task. To turn a wrongly predicted span into idle: select it, R, then Shift+I (or "Mark this span idle" in the editor); the idle segment takes its exact frames. An idle subtask marks a pause inside an episode, not a step: export skips it, and it counts as a decided child in the episode's close-out count. A new other segment (from the panel, the gap menu or I) stays outside every cycle and episode.
- **Saving.** Each save writes the next revision of `reviews/<video_id>.json`, with who saved it and when. If someone else saved since you opened the video, you choose Overwrite or Reload. Nothing is overwritten silently.
- **Exporting.** `make export` writes approved subtasks under approved episodes to `exports/<video_id>.jsonl`. It also prints how many approved subtasks it skipped and why, including idle ones. A reviews file that can't be read prints its reason (file, segment, field); the other files still export, and the command exits 1.
