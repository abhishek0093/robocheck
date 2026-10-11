# Egocentric review

Review machine predictions on egocentric robot video: cycles, episodes, subtasks and their descriptions. A reviewer watches each segment, fixes its boundaries and description, and approves or rejects it. Approved subtasks export as training rows.

The demo labels in `predictions/factory002_worker007_00000.seed-v0.json` are **hand-written demo data**. Their timings are assumed from the video. ML model predictions will replace them.

## Run the review app (local)

You need:
- the `egoreview` conda environment
- ffmpeg (`brew install ffmpeg`)
- Node.js in that environment (`conda install -n egoreview -c conda-forge nodejs`)

The sample videos go in `egocentric_sample/`; `get_ego_data.ipynb` downloads them from Hugging Face. The app plays these files directly. They are H.265, so use Chrome, Edge or Safari.

```bash
cp .env.example .env    # set REVIEW_USERNAME and REVIEW_PASSWORD (letters and digits)
make install            # Python dependencies, then builds the web app (web/dist)
make frames             # checks each video's timing and adds num_frames to its JSON (about 0.2 s per video)
make review             # open http://127.0.0.1:8000 and sign in with the .env account
```

The server listens on 127.0.0.1 only, so it is reachable from this machine and nowhere else. Every start makes the `.env` reviewer account match `.env`: it creates the account if it is missing, or sets its password to the `.env` value (ending that account's open sessions). To add more reviewers, run `conda run -n egoreview python -m egoreview.cli add-user NAME`, which asks for a password.

## Reviewing

- **Opening a video.** Pick a video in the header. It opens on the first pending subtask.
- **Playback.** Selecting a segment plays from 1 s before it to 0.5 s after it, then pauses. Space, the Play button under the video, or a click on the video plays or pauses. At the segment's end, play replays the segment.
- **Moving the playhead.** ← and → step one frame (Shift: ten). Click the zoom strip's time ruler, or a lane between blocks, to jump there. After you move the playhead, play continues from there, past the segment's end if you are beyond it.
- **Common keys:**
  - J and K walk the episode's subtasks, then its close-out row.
  - A approves, R rejects and U returns a segment to pending. No decision is final.
  - I marks idle at the playhead: a span where nothing useful happens. Shift+I marks a selected rejected span idle.
  - N jumps to the next pending segment.
  - `[` and `]` set the start and end to the playhead.
  - ⌘Z undoes.
  - ⌘S saves.
  - ? lists every key.
- **Editing boundaries.** Drag a segment's edge on the zoom strip. An edit that breaks the hierarchy is blocked with the fix, for example "Extend Episode 1.1 first".
- **Rejected segments.** Rejecting keeps the segment, hatched red, and A restores it, as approved (U restores it as pending). Until a live segment replaces it, it stays full height in the zoom strip, J/K still visit it, and the editor says what a restore needs: "A restores it", "overlaps Subtask 1.1.4 · crop this one, then A", "split into 1.1.4, 1.1.5", "in rejected Episode 1.1 · restore that first", or "outside every episode · move it into one, then A". Reshape it with `[` `]` or its edges, which the hierarchy rules never block; while it is selected, the zoom strip outlines where it still overlaps live segments. A restore that would break a rule is blocked with the fix in frames you can follow with `[` and `]`, for example "Would overlap Subtask 1.1.4, which starts at frame 611; this one's last frame must be 610 or earlier (] on frame 610)". A rejected segment that a live one replaced, a split original, or one you added yourself is out of the way: a thin bar in the zoom strip, struck through in the outline, skipped by J/K. To keep part of a rejected span, crop it, then approve it; to keep two parts, approve one and add the other with `+`.
- **Idle.** Reject means "the prediction is wrong"; once an `egoreview report` command exists it will count rejections per model, using only segments that came from a prediction and keeping split originals apart from outright rejections. For footage where nothing useful happens, press I (or "Mark idle at playhead" in an empty outline): inside an episode it adds an approved idle subtask, and outside every cycle an idle other segment; stretch it with `[` `]`. Between two episodes of a cycle there is nothing to mark: that time already counts as no task. To turn a wrongly predicted span into idle: select it, R, then Shift+I (or "Mark this span idle" in the editor); the idle segment takes its exact frames. An idle subtask marks a pause inside an episode, not a step: export skips it, and it counts as a decided child in the episode's close-out count. A new other segment (from `+` or I) stops before the next cycle or episode.
- **Saving.** Each save writes the next revision of `reviews/<video_id>.json`, with who saved it and when. If someone else saved since you opened the video, you choose Overwrite or Reload. Nothing is overwritten silently.
- **Exporting.** `make export` writes approved subtasks under approved episodes to `exports/<video_id>.jsonl`. It also prints how many approved subtasks it skipped and why, including idle ones. A reviews file that can't be read prints its reason (file, segment, field); the other files still export, and the command exits 1.

The design system is in `DESIGN.md`.

## Files

- **`predictions/<video_id>.<model>.json`.** Model output, never modified. A video opens as revision 0 built from its one prediction file.
- **`reviews/<video_id>.json`.** The canonical reviewed labels: the latest saved revision. A damaged file blocks the video, with the reason, instead of falling back to predictions.
- **`egocentric_sample/<video_id>.mp4` and `.json`.** The original video and its metadata. `make frames` adds the verified `num_frames` and `fps` to the JSON, and creates the JSON for a video that came without one.

## Reviews file

`reviews/<video_id>.json` holds the video's timing, the prediction file it came from, the revision with who saved it and when, and every segment, rejected ones included. Each segment has its `level`, `parent_id`, frames and `text`, plus:
- `review.status`: `pending`, `approved` or `rejected`. Rejected means the segment is wrong as predicted; it can be restored.
- `review.reviewer` and `review.reviewed_at`: the last decision made through the app, not a tamper-proof audit trail (the page sends the whole document). A status change sets them, and so does a boundary or text edit on an approved or rejected segment; a pending segment with a reviewer was returned to pending.
- `review.original`: the model's frames and text, kept while the reviewer edits; none for segments a reviewer added.
- `review.derived_from`: for split pieces, the segment they were split from.
- `idle`: `true` on a subtask or other segment where nothing useful happens. A file with `idle` on a cycle or episode can't be read.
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
