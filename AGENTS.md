# AGENTS.md

Guide for coding agents working in this repository. People should start with [README.md](README.md).

## What this is

roboreview is an open-source ecosystem for egocentric (head-mounted camera) robot data: one pipeline from raw video to model predictions, human review, training data and scores. Videos are downloaded and checked, a model trained on earlier reviews labels every step, a person approves, rejects or fixes each label in a web app, approved steps export as JSONL training rows, `report` scores each model against its review, and `train` learns from the reviews again. The sample data is [Egocentric-10K](https://huggingface.co/datasets/builddotai/Egocentric-10K) (factory_002, worker_007: packing shirts into polybags).

Labels form a hierarchy: **cycle** (one full round of work, optional) > **episode** (one unit of work with a task name) > **subtask** (one step, variable length), plus **other** for anything outside cycles. Frames are 0-based integers in the original video, in half-open ranges `[start_frame, end_frame)`, at 30 fps. Never call segments "chunks" (that collides with robot-policy action chunks), and never fix a subtask's length. The 5-minute clips cut from the sample videos are named `<video_id>_chunkN`; in prose call them clips.

## Layout

- `roboreview/`: Python package (FastAPI server, CLI).
  - `models.py`: pydantic schemas for prediction files and reviews files.
  - `reviews.py`: hierarchy rules, edits, review view and export. The one implementation the server, save and export share.
  - `server.py`: the review API and the built web app, on 127.0.0.1 only.
  - `cli.py`: `download`, `frames`, `review`, `export`, `add-user`, `ls-setup`, `train`, `prelabel`, `report`.
  - `library.py`: data folder paths. `video.py`: frame timing checks. `accounts.py`: reviewer accounts (SQLite). `labelstudio.py`: the earlier Label Studio path.
  - Prelabeling (`train`, `prelabel`; needs `make install-ml`): `features.py` (frozen V-JEPA 2.1 features per 4-frame step, cached), `head.py` (the temporal network, torch), `segmenter.py` (labels from reviews and predictions, Viterbi decoding, the predicted hierarchy, scores; numpy only, so `report` runs without torch).
- `taxonomies/`: the fixed label list per task (cycles > episodes > subtasks in order, plus aliases) that prelabeling learns and predicts.
- `web/src/`: the review app (React 19, TypeScript, Vite). Unit tests are `*.test.ts` (Vitest).
- `tests/`: pytest. `tests/e2e/`: Playwright browser tests on a synthetic ffmpeg clip.
- `examples/`: a reviewed 4-minute example with its own `egocentric_sample/`, `predictions/` and `reviews/`; `make demo` serves it. It also holds the held-out test clip's prediction and review (no video), which `report --root examples` scores.
- `models/shirt-packing-v1.pt`: the released model (tracked); other files in `models/` are local.
- `predictions/`: model output, one file per video, never modified by the app.
- `egocentric_sample/` (downloaded videos), `reviews/` (saved reviews), `exports/`, `features/`, `models/` (except the released model): local data, not in git.
- `docs/results.md`: held-out scores, error analysis, reviewer changes and time savings. `docs/model.md`: the model card. `docs/usage.md`: install, demo, the full loop, development. `docs/reviewer-guide.md`: task-by-task guide for reviewers. `docs/data-formats.md`: prediction, reviews, export, taxonomy and report formats. `docs/images/`: the README's screenshots and demo GIF, and the GitHub social preview. `DESIGN.md`: the design system.

## Commands

Everything runs in the `roboreview` conda env (Python 3.13 and Node.js); the Makefile wraps each command in `conda run` (`CONDA_ENV=` picks another env, `ENV=` the active Python). `ARGS="..."` passes arguments to the command.

```bash
make install     # pip install -r requirements.txt, then npm ci and build web/dist
make test        # pytest (not e2e) and Vitest
make test-e2e    # Playwright browser tests; needs ffmpeg and a built web app
make demo        # review app on http://127.0.0.1:8000 serving examples/
make download    # sample videos from Hugging Face into egocentric_sample/
make frames      # verify each video's timing, store num_frames in its JSON
make review      # review app on the repo's own data folders
make export      # approved subtasks -> exports/<video_id>.jsonl
make install-ml  # torch, timm, einops for prelabeling (requirements-ml.txt)
make train       # learn the prelabeling model from approved reviews -> models/vjepa21-tcn.pt
make prelabel    # model predictions for videos with no review -> predictions/<video_id>.vjepa21-tcn.json
make report      # score each review's prediction and count the reviewer's changes (numpy only)
```

## Testing
- `make test`: pytest (`tests/`, excluding `-m e2e`) and Vitest (`web/src/*.test.ts`).
- `make test-e2e`: Playwright browser tests in `tests/e2e/` against a live server on a temp data folder with a synthetic ffmpeg clip. Needs ffmpeg and a built web app (`make install`).
- Everything runs in the roboreview conda env. Add a regression test with every bug fix, and cover both branches of new conditions.

## Design System
Read DESIGN.md before visual or UI work: it defines the fonts, colors, spacing, and
aesthetic direction. Ask the user before departing from it. When reviewing or QA-ing
UI, flag code that doesn't match DESIGN.md.

## Conventions

- Never copy or transcode the downloaded videos to serve them; read the originals. Small metadata (fps, num_frames) goes in `egocentric_sample/<video_id>.json`.
- Videos never go in git, except the small example clip in `examples/`.
- Tracked files and commit messages never contain local file paths.
- The server is local-only (127.0.0.1); keep it that way unless a change adds TLS or an explicit warning.
