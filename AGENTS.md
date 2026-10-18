# AGENTS.md

Guide for coding agents working in this repository. People should start with [README.md](README.md).

## What this is

roboreview is a review tool for egocentric (head-mounted camera) video used as robot training data. A model's predicted labels come in, a person approves, rejects or fixes each one in a web app, and approved steps export as JSONL training rows. The sample data is [Egocentric-10K](https://huggingface.co/datasets/builddotai/Egocentric-10K) (factory_002, worker_007: packing shirts into polybags).

Labels form a hierarchy: **cycle** (one full round of work, optional) > **episode** (one unit of work with a task name) > **subtask** (one step, variable length), plus **other** for anything outside cycles. Frames are 0-based integers in the original video, in half-open ranges `[start_frame, end_frame)`, at 30 fps. Never call segments "chunks" (that collides with robot-policy action chunks), and never fix a subtask's length.

## Layout

- `roboreview/`: Python package (FastAPI server, CLI).
  - `models.py`: pydantic schemas for prediction files and reviews files.
  - `reviews.py`: hierarchy rules, edits, review view and export. The one implementation the server, save and export share.
  - `server.py`: the review API and the built web app, on 127.0.0.1 only.
  - `cli.py`: `download`, `frames`, `review`, `export`, `add-user`, `ls-setup`.
  - `library.py`: data folder paths. `video.py`: frame timing checks. `accounts.py`: reviewer accounts (SQLite). `labelstudio.py`: the earlier Label Studio path.
  - Prelabeling (`train`, `prelabel`; needs `make install-ml`): `features.py` (frozen V-JEPA 2.1 features per 4-frame step, cached), `head.py` (the temporal network, torch), `segmenter.py` (labels from reviews, Viterbi decoding, the predicted hierarchy, scores; numpy only).
- `taxonomies/`: the fixed label list per task (cycles > episodes > subtasks in order, plus aliases) that prelabeling learns and predicts.
- `web/src/`: the review app (React 19, TypeScript, Vite). Unit tests are `*.test.ts` (Vitest).
- `tests/`: pytest. `tests/e2e/`: Playwright browser tests on a synthetic ffmpeg clip.
- `examples/`: a reviewed 4-minute example with its own `egocentric_sample/`, `predictions/` and `reviews/`; `make demo` serves it.
- `predictions/`: model output, one file per video, never modified by the app.
- `egocentric_sample/` (downloaded videos), `reviews/` (saved reviews), `exports/`, `features/`, `models/`: local data, not in git.
- `docs/reviewer-guide.md`: task-by-task guide for reviewers. `DESIGN.md`: the design system.

File formats are documented in README.md under "Label format" (prediction files), "Reviews file" and "Files".

## Commands

Everything runs in the `roboreview` conda env (Python 3.13 and Node.js); the Makefile wraps each command in `conda run`.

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
