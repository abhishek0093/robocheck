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
