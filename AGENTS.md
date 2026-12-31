# AGENTS.md

Guide for coding agents working in this repository. People should start with [README.md](README.md).

## What this is

robocheck is an open-source tool that takes robot recordings from raw video to checked subtask labels, in the format of [LeRobot](https://github.com/huggingface/lerobot) robot-learning datasets. The loop: add a folder of videos or a dataset (New task), have Claude draft the steps from the user's guide, a person approves, rejects or fixes each subtask in a local web app, a model learns from the finished reviews (the Update model button) to draft more episodes, and the reviewed labels are written into a new dataset folder. A dataset that already has labels enters at the review. It began as a copy of [roboreview](https://github.com/abhishek0093/roboreview), the same pipeline for egocentric factory video, whose history it keeps. The egocentric download, clips, example and released model stay in roboreview.

Labels: a LeRobot dataset holds **episodes**, one recording each, named by its task. The dataset fixes an episode's bounds and task, so reviewers edit only the **subtasks** inside it (one step each, variable length); `reviews.apply_edit` refuses the rest. The backend's hierarchy also has **cycle** and **other** levels from roboreview; LeRobot episodes don't use them. Frames are 0-based integers within the episode (LeRobot's `frame_index`), in half-open ranges `[start_frame, end_frame)`. Each episode's fps comes from its dataset. LeRobot v3 packs many episodes into one file, so an episode record has a `start_frame`, added wherever frames map to time (`web/src/frames.ts`, `features.py`). Never call segments "chunks" (that collides with robot-policy action chunks), and never fix a subtask's length.

## Layout

- `robocheck/`: Python package (FastAPI server, CLI).
  - `models.py`: pydantic schemas for prediction files and reviews files.
  - `reviews.py`: hierarchy rules, edits, review view and export. The one implementation the server, save and export share.
  - `server.py`: the review API and the built web app, on 127.0.0.1 only.
  - `cli.py`: `review`, `import-lerobot`, `import-labels`, `audit`, `apply-labels`, `frames`, `export`, `update`, `use-model`, `from-videos`, `label`, `take-answers`, `save-key`, `add-user`, `train`, `prelabel`, `report`.
  - The learning loop: `tasks.py` (one imported task: its episodes, every fourth for testing, and the drafts an episode can start from), `names.py` (the step names its models learn), `overview.py` (comparing labels with reviews: mistakes, segment F1, the better/worse verdict, the Overview page's data; numpy only), `learn.py` (one run at a time in its own process, holding a file lock: read video, train, score, draft).
  - `add_data.py`: New task: what is at a folder or a Hub name (`look`), and adding its episodes in the background run (`start`).
  - `handoff.py`: drafts by the user's own Claude Code: the folder it gets, and the check on its answers (`take-answers`). Never start Claude Code or read its sign-in: Anthropic does not let other apps use claude.ai plans.
  - `write_data.py`: Write labelled dataset: all finished reviews of a dataset into `exports/<owner>__<name>-labelled/`.
  - `demo.py`: the demo's synthetic clips and labels; `make demo`, and `robocheck-demo` in the released wheel (`pyproject.toml` is only for that wheel).
  - `audit.py`: the audit page: error types per drawn episode from its review, figures with episode-level bootstrap intervals, the markdown page (numpy only).
  - `lerobot.py`: the LeRobot v3 import (one record per episode of one camera), labels given in seconds, and import-labels: a seeded draw of a dataset's labelled episodes with their `language_persistent` subtask rows; the write-back: the sidecar parquet and apply-labels.
  - Label from scratch (the Overview's "Draft labels with Claude", or `make label`; with an Anthropic API key pasted by the user, or through `handoff.py`): `label.py` (the labelling guide, the question, the checks on the answer, a run's drafts), `llm.py` (one question to Claude or an OpenAI-compatible server; keys in `~/.config/robocheck/`, never in the repo), `from_videos.py` (a folder of videos as an unlabelled LeRobot dataset of links).
  - `stills.py`: still frames from the original files, tiled into sheets, with times for the labelling model.
  - `library.py`: data folder paths and episode records. `video.py`: frame timing checks of files and episodes. `accounts.py`: reviewer accounts (SQLite).
  - The model (needs `make install-ml`; `train` and `prelabel` are the older commands for a hand-written step list): `features.py` (frozen V-JEPA 2.1 features per 4-frame step, cached), `head.py` (the temporal network, torch), `segmenter.py` (labels from reviews and predictions, Viterbi decoding, the predicted hierarchy, scores; numpy only, so `report` runs without torch).
- `web/src/`: the review app (React 19, TypeScript, Vite). Unit tests are `*.test.ts` (Vitest).
- `tests/`: pytest. `tests/claude_server.py` stands in for Anthropic's API, for the real SDK in the real background process. `tests/e2e/`: Playwright browser tests on a synthetic ffmpeg clip.
- `scripts/frame_sheet.py`: still frames and short clips from the original files (`video.seek_args`), for the spot check and the audit's gallery.
- `scripts/readme_media.py`: records the README's captioned GIF and screenshots (`docs/media/`) from the running app, over a copy of the local reviews.
- `benchmarks/armnet/run.py`: the Armnet subtask benchmark (drafts to review from our held-out predictions or Terra's, cross-validated training, Macrodata's grader).
- `.github/workflows/ci.yml`: `make test` and `make test-e2e` on every push and pull request.
- The data folder (the repo root, or `--root DIR`), local and not in git:
  - `downloads/<owner>/<name>/`: LeRobot datasets as downloaded from the Hub; videos are read in place, never copied.
  - `episodes/<video_id>.json`: one record per episode, written by `make import`: its video `file`, `start_frame`, `num_frames`, `fps`, `task`. Frames are 0-based within the episode.
  - `audits/`: audit pages and their reviewed labels (sidecar parquet) from `make audit`.
  - `imports/`: written by `make import-labels`: each drawn episode's labels as the dataset gives them, the labels that could not be shown, and the draw (`<owner>__<name>.sample.json`).
  - `predictions/`: model output, one file per video, never modified by the app.
  - `tasks/<key>.json`, `names/<key>.json`: written by `make import-labels` with `--task`, and by model updates.
  - `models/<key>/<n>/`: each kept model with its test labels and drafts; `models/<key>/current` names the one in use.
  - `guides/<key>.md`: how to label a task, written by the user. `labelling/<key>/<n>/`: each AI labelling run's drafts, the guide it followed and `run.json`; `handoff-<time>/` waits for Claude Code.
  - `reviews/` (saved reviews), `exports/`, `features/`.
- `docs/usage.md`: install, the data folder, review, export, the model commands, development. `docs/reviewer-guide.md`: task-by-task guide for reviewers. `docs/data-formats.md`: prediction, reviews, export, taxonomy and report formats. `docs/benchmark.md`: Armnet benchmark scores (scores only; predictions and results stay local). `DESIGN.md`: the design system.

## Commands

Everything runs in the `robocheck` conda env (Python 3.13, Node.js and ffmpeg); the Makefile wraps each command in `conda run` (`CONDA_ENV=` picks another env, `ENV=` the active Python). `ARGS="..."` passes arguments to the command.

```bash
make install     # pip install -r requirements.txt, then npm ci and build web/dist
make test        # pytest (not e2e) and Vitest
make test-e2e    # Playwright browser tests; needs ffmpeg and a built web app
make review      # review app on http://127.0.0.1:8000 for the repo's own data folder
make import      # one camera of a downloaded LeRobot v3 dataset -> episodes/<video_id>.json (ARGS="DATASET --camera KEY")
make import-labels # a seeded sample of a dataset's labelled episodes -> imports/, predictions/<video_id>.dataset.json (ARGS="OWNER/NAME --camera KEY")
make audit       # the audit page of a reviewed sample -> audits/<owner>__<name>.md, and its .labels.parquet (ARGS="OWNER/NAME --spot-checked N --disagreements M")
make apply-labels # reviewed labels into a new folder in the dataset's layout, checked (ARGS="DATASET_DIR SIDECAR --out NEW")
make update      # the Update model button from the terminal (ARGS="OWNER/NAME --task 'TASK'")
make from-videos # a folder of .mp4 files -> an unlabelled dataset in downloads/ (ARGS="DIR OWNER/NAME --task 'TASK'")
make install-label # only for make label with --server (an OpenAI-compatible server)
make label       # an AI model drafts labels from guides/<key>.md; says what it uploads and asks first (ARGS="OWNER/NAME --task 'TASK'")
make use-model   # add a shared model.pt for an imported task
make demo        # the review demo on synthetic episodes; make demo-wheel builds the released one
make frames      # check every episode record against its video file again
make export      # approved subtasks -> exports/<video_id>.jsonl; with ARGS="OWNER/NAME --task 'TASK'", the file for apply-labels
make install-ml  # torch, timm, einops for prelabeling (requirements-ml.txt)
make train       # learn the prelabeling model from approved reviews -> models/vjepa21-tcn.pt (needs ARGS="--taxonomy FILE")
make prelabel    # model predictions for videos with no review -> predictions/<video_id>.vjepa21-tcn.json
make report      # score each review's prediction and count the reviewer's changes (numpy only; needs ARGS="--taxonomy FILE")
```

## Testing
- `make test`: pytest (`tests/`, excluding `-m e2e`) and Vitest (`web/src/*.test.ts`).
- `make test-e2e`: Playwright browser tests in `tests/e2e/` against a live server on a temp data folder with a synthetic ffmpeg clip. Needs ffmpeg and a built web app (`make install`).
- Everything runs in the robocheck conda env. Add a regression test with every bug fix, and cover both branches of new conditions.

## Design System
Read DESIGN.md before visual or UI work: it defines the fonts, colors, spacing, and
aesthetic direction. Ask the user before departing from it. When reviewing or QA-ing
UI, flag code that doesn't match DESIGN.md.

## Conventions

- Never copy, cut or transcode dataset videos to serve them; read the original files in place. Small metadata (fps, num_frames) goes in the JSON next to each video.
- Enforce label rules once, in `reviews.apply_edit`, not only in the web app.
- Nothing leaves the computer before the user has seen what is sent where and said yes; API keys never go in the data folder, logs or messages.
- Videos never go in git; tests make synthetic clips with ffmpeg.
- Tracked files and commit messages never contain local file paths.
- The server is local-only (127.0.0.1); keep it that way unless a change adds TLS or an explicit warning.
