# Example: a reviewed clip

The first 4 minutes 6 seconds of `factory002_worker007_00000` from Egocentric-10K: a factory worker packing shirts into polybags, seen from a head-mounted camera. It comes with its predicted labels and a review in progress, so you can see what the review app does before you download anything.

Open it with:

```bash
cp .env.example .env    # set REVIEW_USERNAME and REVIEW_PASSWORD
make install
make demo               # open http://127.0.0.1:8000 and sign in with the .env account
```

## What's here

- `egocentric_sample/factory002_worker007_00000.mp4`: the clip, frames 0 to 7399 of the original (7,400 frames at 30 fps). Frame numbers match the full video, so these labels line up with it too.
- `egocentric_sample/factory002_worker007_00000.json`: its metadata.
- `predictions/factory002_worker007_00000.seed-v0.json`: the predicted labels (cycles, episodes and subtasks). These are hand-written seed labels standing in for a model's output.
- `reviews/factory002_worker007_00000.json`: the review, saved at revision 37. 45 segments are approved, 13 rejected and 3 still pending (cycles 1 and 2 and the last episode). The reviewer fixed the boundaries or text of 28 of the 29 approved predictions and added 19 segments of their own (3 later deleted).

The held-out test clip behind the README's results, as labels only (its 300 MB video is not in the repository):

- `predictions/factory002_worker007_00001_chunk3.vjepa21-tcn.json`: what the released model (`models/shirt-packing-v1.pt`, trained on 6 other clips) predicted for the clip.
- `reviews/factory002_worker007_00001_chunk3.json`: the author's review of that prediction, revision 7, every step decided.

Their frames count from the clip's start: frame 0 is frame 18000 of `factory002_worker007_00001` (10:00 into the video). The demo does not list this clip, because its video is not here. `make report ARGS="--root examples factory002_worker007_00001_chunk3"` scores the prediction against the review and prints the README's numbers.

`make export ARGS="--root examples"` turns the reviews into training rows in `examples/exports/`: 33 from the first example and 66 from the held-out clip.

Saving in the demo writes to `examples/reviews/`. `git checkout examples` puts the example back.

## Source and license

The video is from [Egocentric-10K](https://huggingface.co/datasets/builddotai/Egocentric-10K) by Build AI, released under the Apache License 2.0. Changes: cut to the first 246.7 seconds and re-encoded from 1080p H.265 to 720p H.264 so it fits in this repository and plays in every browser. The labels in this folder are released under the same Apache License 2.0.

```bibtex
@dataset{buildaiegocentric10k2025,
  author = {Build AI},
  title = {Egocentric-10k},
  year = {2025},
  publisher = {Hugging Face Datasets},
  url = {https://huggingface.co/datasets/builddotai/Egocentric-10K}
}
```
