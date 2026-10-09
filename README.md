# Egocentric review

Review machine predictions on egocentric robot video: cycles, episodes, subtasks and their descriptions. A reviewer watches each segment, fixes its boundaries and description, and approves or rejects it. Approved subtasks export as training rows.

The demo labels in `predictions/factory002_worker007_00000.seed-v0.json` are **hand-written demo data**. Their timings are assumed from the video. ML model predictions will replace them.

## Run the review app (local)

You need:
- the `egoreview` conda environment
- ffmpeg (`brew install ffmpeg`)
- Node.js in that environment (`conda install -n egoreview -c conda-forge nodejs`)

The sample videos go in `egocentric_sample/`; `get_ego_data.ipynb` downloads them from Hugging Face.

```bash
cp .env.example .env    # set REVIEW_USERNAME and REVIEW_PASSWORD (letters and digits)
make install            # Python dependencies, then builds the web app (web/dist)
make proxies            # browser-playable 720p copies of every sample video, plus frame-count files
make review             # open http://127.0.0.1:8000 and sign in with the .env account
```

The server listens on 127.0.0.1 only, so it is reachable from this machine and nowhere else. The first start creates the reviewer account from `.env`. To add more reviewers, run `conda run -n egoreview python -m egoreview.cli add-user NAME`, which asks for a password.

## Reviewing

- **Opening a video.** Pick a video in the header. It opens on the first pending subtask.
- **Playback.** Selecting a segment plays from 1 s before it to 0.5 s after it, then pauses.
- **Common keys:**
  - J and K walk the episode's subtasks, then its close-out row.
  - A approves and R rejects.
  - N jumps to the next pending segment.
  - `[` and `]` set the start and end to the playhead.
  - ⌘Z undoes.
  - ⌘S saves.
  - ? lists every key.
- **Editing boundaries.** Drag a segment's edge on the zoom strip. An edit that breaks the hierarchy is blocked with the fix, for example "Extend Episode 1.1 first".
- **Saving.** Each save writes the next revision of `reviews/<video_id>.json`, with who saved it and when. If someone else saved since you opened the video, you choose Overwrite or Reload. Nothing is overwritten silently.
- **Exporting.** `make export` writes approved subtasks under approved episodes to `exports/<video_id>.jsonl`. It also prints how many approved subtasks it skipped and why.

The design system is in `DESIGN.md`.

## Files

- **`predictions/<video_id>.<model>.json`.** Model output, never modified. A video opens as revision 0 built from its one prediction file.
- **`reviews/<video_id>.json`.** The canonical reviewed labels: the latest saved revision. A damaged file blocks the video, with the reason, instead of falling back to predictions.
- **`proxies/<video_id>.mp4` and `.json`.** A frame-exact 720p proxy, and its verified frame count and fps.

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
