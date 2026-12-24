# Usage: install, review, export and the model commands

How to install robocheck, import a LeRobot dataset's episodes, review them in the app, export training data, and
train, prelabel and score with the model.

## Install

```bash
git clone https://github.com/abhishek0093/robocheck.git && cd robocheck
conda create -n robocheck -c conda-forge python=3.13 nodejs ffmpeg   # once
cp .env.example .env    # set REVIEW_USERNAME and REVIEW_PASSWORD (letters and digits)
make install            # Python dependencies, then builds the web app (web/dist)
```

ffmpeg (installed in the env above) checks each episode's timing (`make import`, `make frames`) and runs the browser
tests and the model commands.

## The data folder

The commands read and write one data folder: the repo root, or any folder passed with `--root DIR`. Fill it from a
LeRobot v3 dataset on the Hugging Face Hub: download its metadata and one camera's videos into `downloads/`, then import
that camera's episodes.

```bash
hf download OWNER/NAME --repo-type dataset --local-dir downloads/OWNER/NAME \
  --include "meta/*" "videos/observation.images.top/*"
make import ARGS="downloads/OWNER/NAME --camera observation.images.top"   # add --episodes 3 7 12 for some only
```

The `hf` command comes with `huggingface_hub` (`pip install huggingface_hub`). The import checks that each episode
has one task and that its video file holds its frames at a constant rate, then writes one record per episode. Episodes
whose file was not downloaded are left out and counted.

| Path | What it holds |
|---|---|
| `downloads/OWNER/NAME/` | The dataset as downloaded; its videos are read in place, never copied |
| `episodes/<video_id>.json` | One record per episode: which frames of which file, its fps and task ([episode record](data-formats.md#episode-record)) |
| `predictions/<video_id>.<model>.json` | Optional: labels to review, one file per episode ([label format](data-formats.md#label-format)) |
| `reviews/<video_id>.json` | Saved reviews, written by the app |

### Check a dataset's own subtask labels

`make import-labels` draws a seeded sample of a dataset's labelled episodes and opens each with the dataset's own
subtask labels, ready to review. It downloads only what the sample needs: the metadata, the data files of the episodes
it draws, and their video files.

```bash
make import-labels ARGS="OWNER/NAME --camera observation.images.head"   # --sample 30 --seed 0 --revision main
```

- It reads LeRobot's `language_persistent` column (the rows whose style is `subtask`; each runs until the next one
  starts). A dataset that keeps its labels only in the older `subtask_index` column, or in no column, is refused with
  the column named.
- The draw shuffles the episode indices with the seed and walks them until it has `--sample` labelled episodes that
  can be reviewed. Episodes with no subtask rows are counted, not drawn; an episode with more than one task, or one
  whose video can't be checked, is refused with the reason and the walk takes the next one. The same seed and
  revision draw the same episodes.
- `--revision` takes a branch, tag or commit; the import records the commit it resolved to, so the audit names the
  exact labels it checked. A folder you downloaded yourself works too: pass its path instead of `OWNER/NAME`.
- It refuses to set up an episode that already has another prediction file (the app opens one per episode), and never
  replaces the prediction file of an episode with a saved review. A failed download stops it with the file named;
  run it again to resume.

| Path | What it holds |
|---|---|
| `imports/<video_id>.dataset.json` | The episode's labels as the dataset gives them, in frames (the copy the audit scores) |
| `imports/<video_id>.dataset.skipped.json` | Labels that could not be shown as given: too short for one frame, or outside the episode |
| `imports/<owner>__<name>.sample.json` | The draw: dataset, revision, seed, every episode walked and why, and the coverage |
| `predictions/<video_id>.dataset.json` | The same labels, opened by the app |

### The audit page

Once every drawn episode is reviewed, `make audit` writes the dataset's audit page to `audits/<owner>__<name>.md`:
how often its subtask labels were wrong, by error type, with name accuracy, boundary F1@50 and the median boundary
error, each with its n and a 95% interval, plus the per-episode table, the exclusions and the method.

```bash
make audit ARGS="OWNER/NAME --spot-checked 5 --disagreements 0"
```

- It refuses, naming each one, while a drawn episode is not reviewed, a subtask is pending, or a dataset subtask was
  rejected with nothing in its place (draw the right step over it, delete it, or approve it). An episode whose
  review was made from another prediction file is refused too.
- An episode the reviewer rejected as a whole is unusable: it is left out of every figure and listed.
- Error types come from the review (a delete is an invented step, a rename a wrong name, an added step a missed
  step, an edge moved by more than 1.0 s a boundary error) unless the reviewer set one by hand. Labels the import
  could not show are malformed spans.
- `--spot-checked` and `--disagreements` fill the page's line on the independent spot check of reviewed episodes.
- It also prints whether the lower ends of the intervals clear boundary F1@50 85 and name accuracy 90%.

### Write the reviewed labels back

`make audit` also writes the reviewed labels beside the page, `audits/<owner>__<name>.labels.parquet` (the
[sidecar](data-formats.md#sidecar)). To put them into the dataset itself:

```bash
make apply-labels ARGS="downloads/OWNER/NAME audits/OWNER__NAME.labels.parquet --out downloads/OWNER/NAME-reviewed"
```

It writes a new folder in the dataset's own layout (inside `downloads/`, so it stays out of git): rewritten data
files for the reviewed episodes, everything else linked to the download. Load the folder with LeRobot's dataset loader before offering it to the dataset's owner.

### Stills for the spot check and the gallery

`scripts/frame_sheet.py` reads still frames (and short clips) from the original files, with the same seek as the
model's features, so a still of episode frame 40 is that frame even inside a packed file.

```bash
python scripts/frame_sheet.py sheet VIDEO_ID --out DIR            # a row per subtask: first, middle, last frame
python scripts/frame_sheet.py gallery VIDEO_ID 120 180 --clip 2.5 --out DIR  # frames [120, 180): stills and a clip
```

- `sheet` writes `DIR/VIDEO_ID.jpg` and `DIR/VIDEO_ID.txt` (each row's frames and label), from the saved review, or
  from the prediction file with `--labels prediction`. Look at 3-5 reviewed episodes per dataset this way and count
  the disagreements for `make audit --disagreements`.
- `gallery` writes the span's first, middle and last frame side by side, and with `--clip`, the span (or that many
  seconds around its middle) as an mp4, for the audit's examples.
- Frames count from the episode's first, as in the app. The output is report media: keep it out of git and check the
  dataset's licence before publishing any of it.

Run `make frames` to check every record against its file again, after replacing a file or editing a record by hand. An
episode with no prediction file opens with no labels, ready to label from scratch. File formats:
[data formats](data-formats.md).

## Review

```bash
make review             # open http://127.0.0.1:8000 and sign in with the .env account
```

- The server listens on 127.0.0.1 only.
- Every start makes the `.env` reviewer account match `.env`. Add more reviewers with
  `conda run -n robocheck python -m robocheck.cli add-user NAME`.
- How to review, key by key: [reviewer guide](reviewer-guide.md).

## Export

```bash
make export             # approved subtasks under approved episodes -> exports/<video_id>.jsonl
```

A review saved for another frame count or fps than its episode record now gives is not exported and stops
`make train`: run `make frames`, then fix whichever file is wrong.

## Train, prelabel and score

The model learns a fixed list of steps for one task, written as a taxonomy file
([taxonomy format](data-formats.md#taxonomy-file)).

| Step | Command | Notes |
|---|---|---|
| ML dependencies | `make install-ml` | torch, timm, einops |
| Train | `make train ARGS="--taxonomy my-task.json"` | learns from approved subtasks whose text is on the list; writes `models/vjepa21-tcn.pt`. The first run downloads the V-JEPA 2.1 checkpoint (5.2 GB); features are computed once per video and cached in `features/` |
| Prelabel | `make prelabel` | predictions for the videos the taxonomy covers that have no review yet, as `predictions/<video_id>.vjepa21-tcn.json` |
| Score | `make report ARGS="--taxonomy my-task.json"` | scores each review's prediction and counts what the reviewer changed; numpy only |

- `make prelabel` skips a video that has a review, or another model's prediction file, because the app opens one of
  each per video.
- The first `make train` or `make prelabel` also has torch.hub fetch and run the
  [facebookresearch/vjepa2](https://github.com/facebookresearch/vjepa2) code at the commit pinned in
  `robocheck/features.py` (`trust_repo=True`). The checkpoint (`vjepa2_1_vitl_dist_vitG_384.pt`, SHA-256
  `7ea9b7cb4a75d10644a8a8d42cff9e177b10dca8f02173f0eaf2b0bed82838c6`) is loaded with `weights_only=True`; nothing
  checks its hash for you. Set `TORCH_HOME` to choose where both are cached.
- `make train` prints the approved steps it skipped because their text is not on the list; split or rename them in
  the app, or add an alias.

## Development

```bash
make test         # pytest and Vitest
make test-e2e     # Playwright browser tests on a synthetic clip (needs ffmpeg and make install)
```

Every `make` target runs in the `robocheck` conda env: `make test CONDA_ENV=other` picks another env, and
`make test ENV=` uses the Python you have active (for example a venv). `ARGS` passes arguments to the command:
`make export ARGS="--verbose"`. GitHub Actions runs `make test` and `make test-e2e` on every push and pull request.
Code layout and conventions: [AGENTS.md](../AGENTS.md).

## Upgrading from roboreview

The package is now `robocheck`: use `python -m robocheck.cli`. Your `reviews/`, `predictions/`, `features/`,
`models/` and `app.db` carry over unchanged. `train` and `report` now need `--taxonomy FILE`: copy the taxonomy
file your reviews used (roboreview's `taxonomies/shirt-packing.json`). You'll be signed out of the app once, and
Hide deleted resets. The
egocentric download and clip commands, the Label Studio setup, the example and the released model stay in
[roboreview](https://github.com/abhishek0093/roboreview).
