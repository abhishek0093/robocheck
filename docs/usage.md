# Usage: install, demo and the full loop

How to install roboreview, reproduce the results, try the review app, and run the whole loop on your own machine:
download, label with the model, review, export training data, score and retrain.

## Install

```bash
git clone https://github.com/abhishek0093/roboreview.git && cd roboreview
conda create -n roboreview -c conda-forge python=3.13 nodejs   # once
cp .env.example .env    # set REVIEW_USERNAME and REVIEW_PASSWORD (letters and digits)
make install            # Python dependencies, then builds the web app (web/dist)
```

From a clean clone on an Apple M1 Pro, creating the conda env and `make install` took about 3.5 minutes.

## Reproduce the results

```bash
make report ARGS="--root examples factory002_worker007_00001_chunk3"
```

This scores the released model's prediction for the held-out clip against its review, from the files in
`examples/` alone (no video, GPU or ML dependencies). It prints frame accuracy 92.5%, Edit 93.9 and F1@50 93.8, the
recall per step, and what the reviewer changed. More in [Results](results.md).

## Try the review app

```bash
make demo               # open http://127.0.0.1:8000 and sign in with the .env account
```

The demo opens a hand-labelled example: the first 4 minutes of video 00000. The model's predictions on the held-out
clip are in the [README's screenshots](../README.md#screenshots).

- The videos are H.265, so use Chrome, Edge or Safari.
- The server listens on 127.0.0.1 only.
- Every start makes the `.env` reviewer account match `.env`. Add more reviewers with
  `conda run -n roboreview python -m roboreview.cli add-user NAME`.
- How to review, key by key: [reviewer guide](reviewer-guide.md).

## Run the full loop

You need ffmpeg (`brew install ffmpeg`) and access to
[Egocentric-10K](https://huggingface.co/datasets/builddotai/Egocentric-10K): accept its conditions on Hugging Face,
then log in once.

| Step | Command | Time and disk |
|---|---|---|
| ML dependencies | `make install-ml` | torch, timm, einops |
| Log in | `hf auth login` (or set `HF_TOKEN`) | once |
| Download | `make download` | the two shirt-packing videos, about 600 MB each |
| Check timing | `make frames` | about 0.2 s per video |
| Auto-label | `make prelabel ARGS="--model models/shirt-packing-v1.pt factory002_worker007_00001"` | the first run downloads the V-JEPA 2.1 checkpoint (5.2 GB); features take a few minutes per 5 minutes of video, once, cached in `features/` |
| Review | `make review` | open http://127.0.0.1:8000 |
| Export | `make export` | `exports/<video_id>.jsonl` |
| Score | `make report` | seconds |
| Retrain | `make train` | writes `models/vjepa21-tcn.pt`; then `make prelabel` uses it |

- Egocentric-10K has no other shirt-packing footage for this worker, and the first 10 minutes of video 00001 are
  training data, so this reproduces what the model does rather than testing it. Video 00000 is skipped by
  prelabel because it already has hand-written seed labels
  (`predictions/factory002_worker007_00000.seed-v0.json`); move that file aside to label it.
- The model only labels the videos its step list covers: `taxonomies/shirt-packing.json`, videos
  `factory002_worker007_0000[01]*`. It writes the list's texts and groups steps by their order.
- `make train` learns only from approved steps whose text is on the list (or an alias), and prints the ones it
  skipped. A review with nothing pending counts its unmarked footage as "no step". Each round of review, train and
  prelabel makes the next prediction better ([results](results.md#each-review-round-made-the-next-model-better)).
- `make prelabel` skips a video that has a review, or another model's prediction file, because the app opens one of
  each per video.
- For another worker: `make download ARGS="--worker worker_008 --count 5"`. To label your own task, review a few
  clips, write a step list and train: [train on your own task](model.md#train-on-your-own-task).
- File formats (predictions, reviews, export rows, step lists): [data formats](data-formats.md).

## Development

```bash
make test         # pytest and Vitest
make test-e2e     # Playwright browser tests on a synthetic clip (needs ffmpeg and make install)
```

Every `make` target runs in the `roboreview` conda env: `make test CONDA_ENV=other` picks another env, and
`make test ENV=` uses the Python you have active (for example a venv). `ARGS` passes arguments to the command:
`make export ARGS="--verbose"`. Code layout and conventions: [AGENTS.md](../AGENTS.md).

The Label Studio setup from the first version still works for comparison: set the `LABEL_STUDIO_*` values in
`.env`, then run `make ls-start` and, in a second terminal, `make ls-setup`. Its timeline lists one row per segment,
so the review app is the recommended interface.

## Upgrading from egoreview

roboreview was called egoreview until 2026-10-18. Rename your conda env (run `conda deactivate` first, then
`conda rename -n egoreview roboreview`) and use `python -m roboreview.cli`. Your `reviews/`, `predictions/`,
`features/`, `models/` and `app.db` carry over unchanged. You'll be signed out of the app once, and Hide deleted
resets.
