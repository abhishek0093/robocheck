# Model card: shirt-packing-v1

The model that labels factory_002 worker_007's shirt-packing videos: every frame gets one of six steps, or no step,
and the steps are grouped into episodes (one shirt each) and cycles. It is in the repository as
[`models/shirt-packing-v1.pt`](../models/shirt-packing-v1.pt) (0.9 MB). Its predictions are named `vjepa21-tcn`
(`predictions/<video_id>.vjepa21-tcn.json`).

| | |
|---|---|
| Task | Temporal action segmentation of egocentric video into a fixed list of steps ([`taxonomies/shirt-packing.json`](../taxonomies/shirt-packing.json)) |
| Input | Frozen [V-JEPA 2.1](https://github.com/facebookresearch/vjepa2) ViT-L features, one per 4 frames (7.5 per second) |
| Network | One-stage MS-TCN temporal network, 231,240 parameters, plus Viterbi decoding |
| Output | 8 classes per step: no step (background), other, and the 6 steps of packing one shirt |
| Trained on | 6 clips, 30 minutes of reviewed video, 40 shirts (13.7 minutes of labelled steps) |
| Tested on | 2 held-out clips, 10 minutes: frame accuracy 92.5%, F1@50 93.8 |
| Runs on | A laptop: Apple M1 Pro (MPS) here; CUDA and CPU also work |

## The task

One worker at a packing table, filmed from a head-mounted camera. Packing one shirt is one episode of six steps:

1. Take the top folded shirt from the unpacked stack and place it on the table
2. Pick up the polybag
3. Insert the shirt into the polybag
4. Fold the opening of the polybag
5. Reach the tape dispenser, cut out strips of tape and seal the polybag
6. Place the packed shirt on the packed stack

Everything else (carton work, fetching a new stack, pauses) is background or "other", and is never training data.

## Training data

Egocentric-10K has two shirt-packing videos for this worker, 00000 and 00001, 20 minutes each. They were cut into
5-minute clips (file names say `chunk`), and the author reviewed each clip in roboreview. The model trained on six
clips and never saw the other two.

| Clip | Starts at frame (of the source video) | Length | Shirts | Used for |
|---|---|---|---|---|
| 00000 chunk 1 | 0 | 4.1 min | 7 | training |
| 00000 chunk 2 | 7,400 | 5.3 min | 12 | training |
| 00000 chunk 3 | 16,932 | 5.3 min | 2 | training (mostly carton work) |
| 00000 chunk 4 | 26,464 | 5.3 min | 1 | training (mostly carton work) |
| 00001 chunk 1 | 0 | 5.0 min | 6 | training |
| 00001 chunk 2 | 9,000 | 5.0 min | 12 | training |
| 00001 chunk 3 | 18,000 | 5.0 min | 12 | **test** |
| 00001 chunk 4 | 27,000 | 5.0 min | 3 | **test** (then carton work) |

Training time in total: 30.0 minutes of video, of which 29.8 minutes carry a label (13,408 steps of 4 frames).
17.8 minutes fall inside episodes and 13.7 minutes are labelled steps; the other 16.1 minutes are background:
between steps, carton work and pauses, which teach the model when nothing it knows is happening.

Labelled time per step (from the model file's metadata, `meta["priors"]["steps"]`):

| Step | Minutes | Mean length |
|---|---|---|
| Take the shirt | 1.77 | 2.7 s |
| Pick up the polybag | 1.17 | 2.1 s |
| Insert the shirt | 4.11 | 5.9 s |
| Fold the opening | 1.19 | 2.4 s |
| Tape and seal | 3.82 | 5.9 s |
| Place on the stack | 1.59 | 2.6 s |
| Background | 16.14 | 8.1 s |

The "other" class has no approved examples in these reviews, so the model never predicts it.

## How it works

```mermaid
flowchart LR
    V[Video, 30 fps] --> E[V-JEPA 2.1 ViT-L<br>frozen]
    E --> F[1024-d feature<br>per 4 frames]
    F --> T[MS-TCN head<br>10 dilated layers]
    T --> P[8 class<br>probabilities]
    P --> D[Viterbi<br>decoding]
    D --> H[Steps, episodes<br>and cycles]
```

- **Features.** Every 2nd frame is decoded at 256x256 (the whole frame, squeezed, so nothing at the edges is
  cropped). Each 16-frame clip goes through the frozen V-JEPA 2.1 ViT-L encoder; each 2-frame tubelet's tokens are
  averaged over space, giving one 1024-d feature per 4 original frames. Features are computed once per video and
  cached in `features/`. This is the slow part: a few minutes per 5-minute clip on an M1 Pro.
- **Temporal network.** A 1x1 convolution to 64 channels, 10 dilated residual layers (dilations 1 to 512) and a
  1x1 output layer: one stage of MS-TCN (Farha and Gall, CVPR 2019). Its receptive field is about 2,047 steps, 4.5
  minutes, so each step is judged with minutes of context on both sides. Dropout 0.5 on the input features and in
  every layer, because there are few labelled videos. 231,240 parameters.
- **Training.** Whole clips go in one at a time; unreviewed stretches add context but no loss. Loss: cross-entropy
  plus 0.15 times MS-TCN's truncated smoothing loss, which penalises flicker between neighbouring steps. Adam,
  learning rate 5e-4, 500 passes over the clips.
- **Decoding.** The network's per-step probabilities go through Viterbi decoding over a hidden Markov model whose
  stay-or-leave probabilities come from each step's mean length and whose step-to-step transitions are counted from
  the training labels. This removes one-step flickers and keeps steps in a plausible order.
- **Hierarchy.** The decoded steps become subtasks. Going back to an earlier step starts a new episode, and other
  between episodes ends a cycle, so the prediction file has cycles, episodes and subtasks like a reviewer's.
  Each segment's confidence is the network's mean probability for its class over the span.

## Why it works with so little data

- **The hard part is already learned.** V-JEPA 2.1 was trained by Meta on a very large amount of video to predict
  missing parts of a clip in feature space. Its features already separate hands reaching, grasping, folding and
  placing; the model here only has to map them to six names. That is a small problem: 231,240 parameters, not the
  encoder's 300 million.
- **Order and timing are strong cues.** Shirt packing is the same six steps in the same order, dozens of times an
  hour. A temporal network that sees minutes of context, plus decoding that knows typical step lengths and
  transitions, gets most of the boundaries right even when a single frame is ambiguous.
- **Every review is training data.** The reviewer's corrections are the labels: there is no separate annotation
  pass. Each reviewed clip went straight back into `make train`, and each model labelled the next clips better
  ([results](results.md#each-review-round-made-the-next-model-better)).

## Evaluation

The test clips, 00001 chunks 3 and 4, were never used in training. The model predicted them, and the author
reviewed the predictions in roboreview, fixing every step. The review is the ground truth; the scores compare the
model's prediction with it.

| Held-out test (10 min, 15 shirts) | Frame accuracy | Edit | F1@10 | F1@25 | F1@50 |
|---|---|---|---|---|---|
| shirt-packing-v1 | 92.5% | 93.9 | 96.9 | 96.9 | 93.8 |

Clip 3 is scored by `make report` from the review and prediction in `examples/`; clip 4 was reviewed by the author
with the same result. Reproduce clip 3's numbers without any video or GPU:

```bash
make report ARGS="--root examples factory002_worker007_00001_chunk3"
```

The short steps (picking up the polybag, folding its opening, taking the shirt) are where it misses most, and every
miss on clip 3 is within 2 seconds of a step boundary. Recall per step, where the misses go, what the reviewer
changed, how each review round improved the next model, and the time savings: [Results](results.md).

## Limitations

- Only two videos in Egocentric-10K show this task (40 minutes). One worker, one table, one camera: the model has
  not been tried on anyone else, and should not be expected to work on other people or tasks without new reviews.
- The test set is two 5-minute clips. One reviewer, the author, made or confirmed every label; a few steps were
  merged or renamed to the fixed step list by script, at the author's request. The test score compares the model
  with the author's correction of its own prediction, which favours the model.
- No examples of "other", so it is never predicted; carton work and stack fetching are learned as background.
- Picking up the polybag and folding its opening are short and the least reliable steps (above).
- Labelling a whole 20-minute video can give different results from 5-minute clips: the network sees different
  context near the clip edges.

## Use it

```bash
make install-ml                     # torch, timm and einops
make download                       # the two shirt-packing videos (Hugging Face login needed: hf auth login)
make frames
make prelabel ARGS="--model models/shirt-packing-v1.pt factory002_worker007_00001"
make review                         # the prediction opens with a confidence on every step
```

There is no other shirt-packing footage for this worker in Egocentric-10K, and the first 10 minutes of video 00001
are training data, so this reproduces what the model does rather than testing it. To label something new, train on
your own task (below).

### The encoder

The first `make prelabel` or `make train` downloads Meta's V-JEPA 2.1 ViT-L checkpoint
(`vjepa2_1_vitl_dist_vitG_384.pt`, 5,151,198,524 bytes, SHA-256
`7ea9b7cb4a75d10644a8a8d42cff9e177b10dca8f02173f0eaf2b0bed82838c6`) and torch.hub fetches the
[facebookresearch/vjepa2](https://github.com/facebookresearch/vjepa2) code at the commit pinned in
`roboreview/features.py` (`trust_repo=True`). The checkpoint is loaded with `weights_only=True`; loading it took a
peak of about 2.1 GB of memory on an M1 Pro. Set `TORCH_HOME` to choose where it is cached, or to fetch it ahead of
time for offline use. The encoder runs on Apple's MPS if available, then CUDA, then CPU; CPU works but is untested
here and slow.

## Train on your own task

1. Put your video and its metadata in `egocentric_sample/` (`<video_id>.mp4` and `<video_id>.json`, at least
   `fps`), then `make frames` to check its timing.
2. Review a few clips from scratch: with no prediction file, the app opens an empty review, and you add episodes and
   steps yourself ([reviewer guide](reviewer-guide.md)).
3. Write `taxonomies/<task>.json`: the step names in order and the video ids it covers
   ([taxonomy file](data-formats.md#taxonomy-file)). Use the same names, word for word, in your reviews.
4. `make train ARGS="--taxonomy taxonomies/<task>.json"` writes `models/vjepa21-tcn.pt` and prints its held-out
   check.
5. `make prelabel` labels the rest; review those, train again, and repeat.

## License

The model file is part of this repository and shares its license, AGPL-3.0. It was trained on labels of
Egocentric-10K video (Build AI, Apache-2.0). The V-JEPA 2 code is MIT-licensed; its README states no separate terms
for the checkpoint, so check upstream before redistributing it.
