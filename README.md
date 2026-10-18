# roboreview

**Review AI-labeled egocentric video and turn it into robot training data.** A model labels every step of a first-person video, a person checks it, and the checked steps become training data for robots.

[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)](LICENSE)
[![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)](requirements.txt)
[![Data: Egocentric-10K](https://img.shields.io/badge/data-Egocentric--10K-yellow.svg)](https://huggingface.co/datasets/builddotai/Egocentric-10K)

![A reviewer steps through a factory worker's video in roboreview: each step plays on its own, J moves to the next step, and A approves the episode](docs/images/review-demo.webp)

roboreview is an open-source review tool for egocentric video: video from a camera worn on a worker's head, showing the task the way they see it. It starts with [Egocentric-10K](https://huggingface.co/datasets/builddotai/Egocentric-10K) on Hugging Face, 10,000 hours of real factory work. Each video is split into cycles, episodes and subtasks (steps), and each step has a start frame, an end frame and a plain description. It is for robotics teams training robots from human video (imitation learning, vision-language-action models), researchers working on action segmentation, and anyone labeling video who wants people to check a model's work instead of doing it all by hand.

## Why this exists

Robots are the next big step after chatbots. Language models learned from the text of the internet. Robots have to learn from the physical world: how hands move, how things get picked up, packed and carried. That data is video.

Raw video is no longer the hard part. Egocentric-10K alone has 10,000 hours of it. The hard part is making that video ready to learn from: every step marked, where it starts and ends, and named correctly. If the labels are wrong, the robot learns the wrong thing.

People can't label it all by hand. One 20-minute clip has 36,000 frames and over a hundred steps. So the work has to be split: an AI model labels everything first, and a person checks it. The person approves what is right, rejects what is wrong, and fixes small details, like the exact frame where a step starts. That is much faster than labeling from scratch, and every label that comes out has been checked by a person. Robots get better data, sooner.

I built roboreview to be that checking step. Today it works on one video type from Egocentric-10K: factory_002, worker_007, a worker packing shirts into polybags. The same setup works for any video in the dataset, and later for video from anywhere: give it raw footage of a task, a model labels it, a person reviews a few episodes to find where the model is wrong, and robots train on the better data.

It is open source because good robot training data should not be locked inside a few companies.

## How it works

```mermaid
flowchart LR
    A[Raw egocentric video] --> B[AI model labels every step]
    B --> C[A person approves, rejects or fixes each step in roboreview]
    C --> D[Checked training data]
    D --> E[Robot training]
    C -. corrections show where the model is wrong .-> B
```

1. **Video.** The original video files, read in place and never copied.
2. **Predictions.** A model's labels, one JSON file per video in `predictions/`. A cycle is one full round of work, an episode is one unit of it (pack one shirt), and a subtask is one step (pick up a polybag, insert the shirt, seal it). Any model can plug in: it only has to write the [label format](#label-format).
3. **Review.** The reviewer plays each step, fixes its start, end or description, and approves or rejects it. Adding a missed step, merging two, deleting a wrong one and marking idle time each take one key.
4. **Training data.** `make export` writes the approved steps as JSONL rows: video, frames, seconds, step text and episode task.

Every fix is kept next to what the model predicted, so the same review also shows how good the model is.

## Screenshots

**A step under review.** The outline on the left lists every cycle, episode and step. The video plays the selected step, and the zoom strip under it shows each step's span and status. The editor on the right shows the model's original frames, struck through where the reviewer moved them.

![roboreview with subtask "Pick up a polybag" selected: the worker's hands reach for a polybag, the outline lists approved steps, and the editor shows start and end frames with the model's original frames struck through](docs/images/review-overview.webp)

**A rejected prediction.** A step the model invented is deleted, not erased: it stays in the file, struck through and hatched red, so the model can be scored later. A restores it.

![roboreview with a deleted prediction selected: the editor says it is not a real step and is kept for model scoring, and the zoom strip shows it hatched red over the approved steps](docs/images/review-rejected.webp)

**Adding a step the model missed.** The New subtask panel shows the steps before and after. Mark the new step's first and last frame, name it and press Add.

![The New subtask panel under the video, between subtasks 1.4.3 and 1.4.4, with a box for the new step's description](docs/images/review-new-subtask.webp)

## Try it in 5 minutes

The repo includes a reviewed example: the first 4 minutes of a factory worker packing shirts, with its predicted labels and a review in progress ([examples/](examples/)).

```bash
git clone https://github.com/abhishek0093/roboreview.git && cd roboreview
conda create -n roboreview -c conda-forge python=3.13 nodejs   # once
cp .env.example .env    # set REVIEW_USERNAME and REVIEW_PASSWORD (letters and digits)
make install            # Python dependencies, then builds the web app (web/dist)
make demo               # open http://127.0.0.1:8000 and sign in with the .env account
```

## Review your own videos

You need ffmpeg as well (`brew install ffmpeg`).

```bash
make download           # 3 videos of factory_002 worker_007 from Hugging Face, about 600 MB each
make frames             # checks each video's timing and adds num_frames to its JSON (about 0.2 s per video)
make review             # open http://127.0.0.1:8000 and sign in with the .env account
```

Before the first download, open [Egocentric-10K](https://huggingface.co/datasets/builddotai/Egocentric-10K) on Hugging Face, accept its access conditions, and log in once with `huggingface-cli login` (or set `HF_TOKEN`). For another worker: `conda run -n roboreview python -m roboreview.cli download --factory factory_002 --worker worker_008 --count 5`. The notebook `get_ego_data.ipynb` does the same. Videos go in `egocentric_sample/`, and the app plays these files directly. They are H.265, so use Chrome, Edge or Safari.

The labels in `predictions/factory002_worker007_00000.seed-v0.json` are **hand-written demo data**: their timings are assumed from the video. For the other videos, `make prelabel` writes a model's predictions ([below](#prelabel-with-a-model)).

The server listens on 127.0.0.1 only, so it is reachable from this machine and nowhere else. Every start makes the `.env` reviewer account match `.env`: it creates the account if it is missing, or sets its password to the `.env` value (ending that account's open sessions). To add more reviewers, run `conda run -n roboreview python -m roboreview.cli add-user NAME`, which asks for a password.

## Prelabel with a model

A model can label new videos for you, so reviewing becomes mostly approving. It learns from the steps you approved: frozen [V-JEPA 2.1](https://github.com/facebookresearch/vjepa2) video features (Meta, ViT-L), a small temporal network trained on your reviews, and decoding that keeps steps from flickering. It runs on this machine. On an M1 Pro, reading a 20-minute video takes about 15 minutes, once; the features are kept in `features/`.

```bash
make install-ml         # torch, timm and einops; the review app does not need them
make train              # learns from every reviews/*.json, prints held-out scores, writes models/vjepa21-tcn.pt
make prelabel           # writes predictions/<video_id>.vjepa21-tcn.json for each video with no review yet
make review             # the predictions open like any others, each segment with a confidence
```

- **The labels come from a fixed list,** `taxonomies/shirt-packing.json`: the videos it covers (`factory002_worker007_*`) and the 6 steps of packing one shirt, in order. `make train` learns only from those videos' reviews, and `make prelabel` labels only those videos unless you name others. The model writes these texts and groups steps by their order: going back to the first step starts a new episode.
- **Anything else the worker does is other:** fetching or carrying a stack, or an unrelated action. The model learns it from approved other segments and predicts it as an other segment ("Not part of the task") outside cycles, so other between shirts ends a cycle, as when the packer leaves to fetch a new stack. Other is never exported. A short other in the middle of one shirt's steps is left as a gap, so that shirt stays one episode.
- **`make train` uses an approved subtask only if its text is on the list** or in its `aliases` (case, spacing and a final full stop don't matter). Unmarked footage counts as no task up to the last approved step, or to the end of the video once no step is pending. It prints the ones it skipped, such as a segment that merges two steps; split or rename them in the app, then train again. A step with no approved example is never predicted until one exists.
- **`make prelabel` skips a reviewed video,** one with `reviews/<video_id>.json`, because the app would open that instead. It also skips a video with another prediction file, because the app opens one per video. Move that file aside to prelabel the video. It replaces its own earlier prediction for a video nobody has reviewed yet.
- **Each review round adds training data:** review a video, `make train`, then `make prelabel` the next ones.

## Roadmap

- **Now: a model labels factory_002 worker_007 on its own.** `make train` and `make prelabel` ([above](#prelabel-with-a-model)) replace the hand-written labels for worker_007's videos, and get better with each reviewed video. The reviewer's job becomes monitoring: spot-check episodes, fix what the model gets wrong, and approve the rest.
- **A report card per model.** `roboreview report` counts how often each model's steps were approved as they were, fixed or rejected, so you know when a model is good enough to trust.
- **More of Egocentric-10K.** The same flow for other factories and workers; `make download` already fetches any of them.
- **Any raw video.** Video of any task from anywhere: a model labels it, people review a few episodes, and the checked labels go into robot training.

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
- **Idle.** Reject means "the prediction is wrong"; once an `roboreview report` command exists it will count rejections per model, using only segments that came from a prediction and keeping split originals apart from outright rejections. For footage where nothing useful happens, press I (or "Mark idle at playhead" in an empty outline): inside an episode it adds an approved idle subtask, and outside every cycle an idle other segment; stretch it with `[` `]`. Between two episodes of a cycle there is nothing to mark: that time already counts as no task. To turn a wrongly predicted span into idle: select it, R, then Shift+I (or "Mark this span idle" in the editor); the idle segment takes its exact frames. An idle subtask marks a pause inside an episode, not a step: export skips it, and it counts as a decided child in the episode's close-out count. A new other segment (from the panel, the gap menu or I) stays outside every cycle and episode.
- **Saving.** Each save writes the next revision of `reviews/<video_id>.json`, with who saved it and when. If someone else saved since you opened the video, you choose Overwrite or Reload. Nothing is overwritten silently.
- **Exporting.** `make export` writes approved subtasks under approved episodes to `exports/<video_id>.jsonl`. It also prints how many approved subtasks it skipped and why, including idle ones. A reviews file that can't be read prints its reason (file, segment, field); the other files still export, and the command exits 1.

The design system is in `DESIGN.md`.

## Files

- **`predictions/<video_id>.<model>.json`.** Model output, never modified. A video opens as revision 0 built from its one prediction file.
- **`reviews/<video_id>.json`.** The canonical reviewed labels: the latest saved revision. A damaged file blocks the video, with the reason, instead of falling back to predictions.
- **`egocentric_sample/<video_id>.mp4` and `.json`.** The original video and its metadata. `make frames` adds the verified `num_frames` and `fps` to the JSON, and creates the JSON for a video that came without one.
- **`taxonomies/<task>.json`.** The fixed list of cycle, episode and step names a model learns and predicts, with `aliases` for older free-text names.
- **`features/` and `models/`.** Cached video features and trained models from `make train` and `make prelabel`; local, not in git.
- **`examples/`.** A reviewed example with the same three folders. `make demo` serves it; `review` and `export` take `--root DIR` for any folder laid out this way.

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

## License

roboreview is free and open-source software under the [GNU Affero General Public License v3.0](LICENSE). You can use, study, change and share it. If you share it, or let people use a changed version over a network, you must make the source of your version available to them under the same license. For a commercial license without these terms, contact the author.

The example video in `examples/` comes from Egocentric-10K by Build AI, under the Apache License 2.0; see [examples/README.md](examples/README.md).

## Citation

If you use roboreview in research, please cite it with GitHub's "Cite this repository" button ([CITATION.cff](CITATION.cff)), and cite [Egocentric-10K](https://huggingface.co/datasets/builddotai/Egocentric-10K) for the data.
