# Egocentric review

Review machine predictions on egocentric robot video: cycles, episodes, subtasks and their descriptions. A reviewer watches each segment, fixes its boundaries and description, and approves or rejects it. Approved subtasks export as training rows.

The demo labels in `predictions/factory002_worker007_00000.seed-v0.json` are **hand-written demo data**. Their timings are assumed from the video. ML model predictions will replace them.

## Run the review app (local)

You need:
- the `egoreview` conda environment
- ffmpeg (`brew install ffmpeg`)
- Node.js in that environment (`conda install -n egoreview -c conda-forge nodejs`)

The sample videos go in `egocentric_sample/`; `get_ego_data.ipynb` downloads them from Hugging Face (it needs `pip install datasets`). The app plays these files directly. They are H.265, so use Chrome, Edge or Safari.

```bash
cp .env.example .env    # set REVIEW_USERNAME and REVIEW_PASSWORD (letters and digits)
make install            # Python dependencies, then builds the web app (web/dist)
make frames             # checks each video's timing and adds num_frames to its JSON (about 0.2 s per video)
make review             # open http://127.0.0.1:8000 and sign in with the .env account
```

The server listens on 127.0.0.1 only, so it is reachable from this machine and nowhere else. Every start makes the `.env` reviewer account match `.env`: it creates the account if it is missing, or sets its password to the `.env` value (ending that account's open sessions). To add more reviewers, run `conda run -n egoreview python -m egoreview.cli add-user NAME`, which asks for a password.

## Reviewing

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
- **Adding, merging and deleting steps.** Click a subtask: the editor shows Add above, Add below, Delete, Merge next, Pending and Span idle. The same actions are in the row menu ("⋯", a right-click on the row or on its block in the timeline, or Shift+F10). Add above / below opens the **New subtask panel** under the video: it shows the step before and the step after, and nothing changes until you mark the new step (`[` on its first frame, `]` after its last, or a drag across the panel's strip), name it and press Add. The parts it takes from its neighbours are dimmed and named first ("Cuts 1.03 s from 1.2.3"); they keep their status. Esc cancels. `+` opens the same panel from the playhead. A right-click or double-click on an empty part of the timeline offers "Add subtask" over exactly that gap (from the block before to the block after, inside the episode) or "Mark it idle"; where no episode covers that time it offers "Add episode" over the cycle's empty stretch, and outside every cycle "Add cycle". `+` with the Episodes or Cycles chip fills the empty stretch at the playhead the same way. Merge with next (M) replaces two neighbouring subtasks with one. Delete (⌘⌫) marks a segment as not a real step: it stays in the file, struck through and out of the walk, and A restores it. Deleting an episode deletes its subtasks too, in one undoable step; restoring the episode later leaves them deleted (U restores each as pending). "Hide deleted (n)" under the outline's chips takes deleted rows out of the list (remembered in this browser); "Show deleted (n)" brings them back. An approved subtask that a pushed edge shortens goes back to pending, and the toast says so. The [reviewer guide](docs/reviewer-guide.md) walks through each task.
- **Rejected segments.** Rejecting keeps the segment, hatched red, and A restores it, as approved (U restores it as pending). Until a live segment replaces it, it stays full height in the zoom strip, J/K still visit it, and the editor says what a restore needs: "A restores it", "overlaps Subtask 1.1.4 · crop this one, then A", "split into 1.1.4, 1.1.5", "in rejected Episode 1.1 · restore that first", or "outside every episode · move it into one, then A". Reshape it with `[` `]` or its edges, which the hierarchy rules never block; while it is selected, the zoom strip outlines where it still overlaps live segments. A restore that would break a rule is blocked with the fix in frames you can follow with `[` and `]`, for example "Would overlap Subtask 1.1.4, which starts at frame 611; this one's last frame must be 610 or earlier (] on frame 610)". A rejected segment that a live one replaced, a split original, or one you added yourself is out of the way: a thin bar in the zoom strip, struck through in the outline, skipped by J/K. To keep part of a rejected span, crop it, then approve it; to keep two parts, approve one and add the other with `+`.
- **Idle.** Reject means "the prediction is wrong"; once an `egoreview report` command exists it will count rejections per model, using only segments that came from a prediction and keeping split originals apart from outright rejections. For footage where nothing useful happens, press I (or "Mark idle at playhead" in an empty outline): inside an episode it adds an approved idle subtask, and outside every cycle an idle other segment; stretch it with `[` `]`. Between two episodes of a cycle there is nothing to mark: that time already counts as no task. To turn a wrongly predicted span into idle: select it, R, then Shift+I (or "Mark this span idle" in the editor); the idle segment takes its exact frames. An idle subtask marks a pause inside an episode, not a step: export skips it, and it counts as a decided child in the episode's close-out count. A new other segment (from the panel, the gap menu or I) stays outside every cycle and episode.
- **Saving.** Each save writes the next revision of `reviews/<video_id>.json`, with who saved it and when. If someone else saved since you opened the video, you choose Overwrite or Reload. Nothing is overwritten silently.
- **Exporting.** `make export` writes approved subtasks under approved episodes to `exports/<video_id>.jsonl`. It also prints how many approved subtasks it skipped and why, including idle ones. A reviews file that can't be read prints its reason (file, segment, field); the other files still export, and the command exits 1.

The design system is in `DESIGN.md`.

## Files

- **`predictions/<video_id>.<model>.json`.** Model output, never modified. A video opens as revision 0 built from its one prediction file.
- **`reviews/<video_id>.json`.** The canonical reviewed labels: the latest saved revision. A damaged file blocks the video, with the reason, instead of falling back to predictions.
- **`egocentric_sample/<video_id>.mp4` and `.json`.** The original video and its metadata. `make frames` adds the verified `num_frames` and `fps` to the JSON, and creates the JSON for a video that came without one.

## Statuses and labels

- **Pending:** not decided yet. Every prediction and every added segment starts here (idle segments start approved).
- **Approved:** the span and the text are right. Approved subtasks under an approved episode are exported as training rows. A step without a description can't be approved.
- **Rejected:** wrong as given. It stays in the file for model scoring and is never exported; A restores it as approved and U as pending. Until something replaces it, it stays in the walk so you can fix it later.
- **Deleted:** rejected because it is not a real step. It leaves the walk, loses its number and is struck through; A restores it. Rejecting a segment you added yourself deletes it.
- **Idle:** a label, not a status, for a span where nothing useful happens. An approved idle subtask is a decided pause, not a training row.
- **Edited (✎)** marks a segment whose span or text differs from the model's; **Error (⚠)** marks one that breaks a rule (for example a subtask outside every episode).
- Numbers count only segments that are not out of the way, so after a merge, split or delete the steps you see stay numbered 1, 2, 3.

## Reviews file

`reviews/<video_id>.json` holds the video's timing, the prediction file it came from, the revision with who saved it and when, and every segment, rejected ones included. Each segment has its `level`, `parent_id`, frames and `text`, plus:
- `review.status`: `pending`, `approved` or `rejected`. Rejected means the segment is wrong as predicted; it can be restored.
- `review.reviewer` and `review.reviewed_at`: the last decision made through the app, not a tamper-proof audit trail (the page sends the whole document). A status change sets them, and so does a boundary or text edit on an approved or rejected segment; a pending segment with a reviewer was returned to pending.
- `review.original`: the model's frames and text, kept while the reviewer edits; none for segments a reviewer added.
- `review.derived_from`: for split pieces, the segment they were split from.
- `idle`: `true` on a subtask or other segment where nothing useful happens. A file with `idle` on a cycle or episode can't be read.
- `review.deleted`: `true` on a rejected segment the reviewer deleted (not a real step), as opposed to one rejected as wrong.
- `provenance`: the model, version and confidence the segment came from (`human` for reviewer-added ones).

An export row (`exports/<video_id>.jsonl`) has `video_id`, `subtask_id`, `start_frame`, `end_frame`, `start_s`, `end_s`, `subtask_text`, `episode_id`, `episode_task`, `cycle_id`, `model` and `edited`.

Rolling back to code from before the idle label: that code ignores `idle`, so approved idle subtasks would export as task rows named "Idle". Reject or remove idle subtasks first, and check that `grep -l '"idle": true' reviews/*.json` prints nothing.

## Label format

A prediction file holds `video_id`, `model`, `version` and a flat list of segments. Each segment has:
- `level`: `cycle`, `episode`, `subtask` or `other`
- `start_frame` and `end_frame`: 0-based frames in the original video; the end is exclusive
- `text`
- `confidence`: optional

## Tests

```bash
make test         # pytest and Vitest
make test-e2e     # Playwright browser tests on a synthetic clip (needs ffmpeg and make install)
```

## Label Studio (earlier path)

The Label Studio setup from the first version still works for comparison. Set the `LABEL_STUDIO_*` values in `.env`, then run `make ls-start` and, in a second terminal, `make ls-setup`. Its timeline lists one row per segment, so the review app above is the recommended interface.
