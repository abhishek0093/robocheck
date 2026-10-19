# Results: shirt-packing-v1 on held-out egocentric video

How well the released model, [shirt-packing-v1](model.md), labels factory video it never saw, where it goes wrong,
what the reviewer still had to fix, and how much reviewer time that saves. Every score here can be reproduced from
the files in [`examples/`](../examples/README.md), with no video or GPU.

## At a glance

| Measure | Result |
|---|---|
| Frame accuracy on held-out video | **92.5%** |
| Edit score (step order) | **93.9** |
| F1@10 / F1@25 / F1@50 (steps found) | **96.9 / 96.9 / 93.8** |
| Shirts found (episodes) in clip 3 | **12 of 12** |
| Predicted steps the reviewer kept unchanged, clip 3 | **47 of 64 (73%)** |
| Predicted step edges the reviewer kept, clip 3 | **111 of 128 (87%)**; the 17 moved ones by a median 1.0 s |
| Reviewer time per 5-minute clip | **40-50 min by hand, 5-8 min with the model's labels** |
| Training data | 30 min of reviewed video, 40 shirts, 13.7 min of labelled steps |

## The test

- **Data.** [Egocentric-10K](https://huggingface.co/datasets/builddotai/Egocentric-10K) has two videos of this task,
  factory_002, worker_007, videos 00000 and 00001 (40 minutes). They were cut into 5-minute clips. The model trained
  on six clips (30.0 minutes, 40 shirts) and was tested on the last two clips of video 00001 (10 minutes, 15
  shirts), which it never saw. The clip list is in the [model card](model.md#training-data).
- **Ground truth.** The model labelled each test clip, and the author reviewed the labels in roboreview, fixing
  every step. The scores compare the model's prediction with that review. Because the reviewer started from the
  model's labels, this favours the model; see [caveats](#caveats).
- **Clip 4** was reviewed by the author with the same accuracy as clip 3. The numbers below are clip 3's, computed
  from its published prediction and review.
- **Metrics.** One sample per 4 frames (7.5 per second), taken at the sample's centre frame. Frame accuracy (MoF)
  is the share of samples given the right step or "no step". Edit measures how well the order of predicted steps
  matches the review (100 = the same sequence). F1@k counts a step as found when it overlaps the reviewer's step by
  at least k%, balancing missed and extra steps. Edit and F1 leave out "no step", as in MS-TCN's evaluation.

## How much useful data the model had

Egocentric-10K has only two videos of shirt packing, and most of their time is not shirt packing. From the six
training reviews, the time inside the six packing steps:

| Training clip | Video | Task steps | Share | Not a task step |
|---|---|---|---|---|
| 00000 clip 1 | 4.1 min | 2.5 min | 61% | 1.6 min |
| 00000 clip 2 | 5.3 min | 4.5 min | 85% | 0.8 min |
| 00000 clip 3 | 5.3 min | 0.6 min | 11% | 4.7 min (carton work) |
| 00000 clip 4 | 5.3 min | 0.5 min | 10% | 4.8 min (carton work) |
| 00001 clip 1 | 5.0 min | 2.1 min | 42% | 2.9 min |
| 00001 clip 2 | 5.0 min | 3.4 min | 67% | 1.7 min |
| **Total** | **30.0 min** | **13.7 min** | **46%** | **16.3 min** |

"Not a task step" is everything else: the moments between steps, carton work, fetching a new stack and pauses.
These totals match the released model's own record of what it trained on (13.66 minutes of steps; the file's
`meta["priors"]["steps"]`).

- **The model learned to separate the task from everything else.** On held-out clip 3, all 64.5 seconds outside
  every shirt were labelled "no step". Its remaining "no step" errors are the
  short gaps between steps inside a shirt, which it often joins to a neighbouring step.
- **More data should improve it.** Accuracy rose with every round of reviewed data (below), and the steps it misses
  most all have little training data:

| Step | Training data | Recall on clip 3 |
|---|---|---|
| Pick up the polybag | 1.17 min | 81.0% |
| Fold the opening of the polybag | 1.19 min | 82.7% |
| Place on the packed stack | 1.59 min | 100.0% |
| Take the shirt from the stack | 1.77 min | 76.3% |
| Tape and seal | 3.82 min | 98.5% |
| Insert the shirt into the polybag | 4.11 min | 100.0% |

The two steps with about 4 minutes of data each are at 98.5-100%; three of the four with 1.2-1.8 minutes are at
76-83% (placing the shirt, a distinct motion, is the exception). There is no more footage of this task in
Egocentric-10K, so the next gains need new video of it.

## Where the model is right and where it is wrong

Recall per step on clip 3, and where the misses go (2,250 samples, 5 minutes):

| Reviewer's step | Samples | Model right | Most common mistake |
|---|---|---|---|
| Take the shirt from the stack | 139 | 76.3% | 23.7% called no step |
| Pick up the polybag | 153 | 81.0% | 14.4% no step, 4.6% insert |
| Insert the shirt into the polybag | 398 | 100.0% | |
| Fold the opening of the polybag | 179 | 82.7% | 17.3% called insert |
| Tape and seal | 542 | 98.5% | 0.9% no step, 0.6% fold |
| Place on the packed stack | 198 | 100.0% | |
| No step (between steps, carton work) | 641 | 89.4% | 6.4% insert, 3.4% place |

- **The errors sit at step boundaries.** 169 of 2,250 samples are wrong (7.5%, 22.5 s of
  5 minutes). 60% of them are within 0.5 s of a step boundary in the review, 94% within 1.1 s, and all of them
  within 2 s.
- **Short steps next to long ones are the weak spot.** Picking up the polybag (2.1 s on average), folding its
  opening (2.4 s) and taking the shirt (2.7 s) sit between long steps, and the model sometimes runs them into the
  neighbour: three short steps (one fold of 2.4 s, two takes of 1.6-1.7 s) were missing and the reviewer added
  them.
- **One invented step.** At the clip's first frame the model predicted half a second of "Insert the shirt"
  (confidence 0.66); the reviewer deleted it.
- **Confidence does not yet flag what needs fixing.** The predicted steps have a median confidence of 0.93 (lowest
  0.57), and the 16 the reviewer edited have the same median as the 47 kept unchanged. A confidence that predicts
  edits would let the reviewer skip more; it is on the [future work](../README.md#future-work-insights-for-robot-learning) list.

Reproduce the table (rows: the reviewer's class; columns: the model's; 0 is no step, 1 other, 2-7 the six steps):

```python
from pathlib import Path
import numpy as np
from roboreview import reviews, segmenter
from roboreview.models import PredictionFile, Taxonomy

tax = reviews.read_model(Path("taxonomies/shirt-packing.json"), Taxonomy)
doc = reviews.load(Path("examples/reviews/factory002_worker007_00001_chunk3.json"))
pred = reviews.read_model(Path("examples/predictions/factory002_worker007_00001_chunk3.vjepa21-tcn.json"), PredictionFile)
truth, _ = segmenter.labels_from_review(doc, tax)
guess, _ = segmenter.prediction_labels(pred, tax, doc.video.num_frames)
confusion = np.zeros((8, 9), int)  # rows: the reviewer's class, columns: the model's
np.add.at(confusion, (truth, guess), 1)
print(confusion)
```

## What the reviewer changed

Of the model's 64 predicted steps on clip 3:

| Change | Steps |
|---|---|
| Approved as predicted (one key press) | 47 |
| An edge moved (17 edges; median 1.0 s, middle half 0.7-1.7 s, largest 2.9 s) | 16 |
| Renamed to another step | 0 |
| Deleted (not a real step) | 1 |
| Added (missed by the model) | 3 |

The model also grouped the steps into the right 12 episodes (one per shirt) and one cycle. Four episodes and the
cycle had an edge moved, following the added or extended steps at their ends. `make report` prints the change line
for every review.

## Each review round made the next model better

Each row scores the labels the reviewer started from against the review they finished, on clips the model had not
seen yet:

| Labels the reviewer started from | Clips | Frame accuracy | F1@50 |
|---|---|---|---|
| Hand-typed seed labels (timings guessed, no model) | 00000 clips 1, 2 | 17.8%, 13.4% | 15.2, 6.1 |
| Model trained on 00000's 4 clips (20 min) | 00001 clips 1, 2 | 83.5%, 77.0% | 69.8, 72.7 |
| shirt-packing-v1, trained on 6 clips (30 min) | 00001 clip 3 | 92.5% | 93.8 |

The clips differ, and each score compares a prediction with the review made from it, so this is a trend rather
than a controlled comparison. Only clip 3's review is published.

`make train` also prints a quick check that trains on the first 70% of each reviewed stretch and scores the last
30%. It shows whether a new review helped; it is not the held-out test above.

## Time savings

| | By hand | With the model's labels |
|---|---|---|
| Reviewer time per 5-minute clip | 40-50 min | 5-8 min |
| Reviewer time per minute of video | 8-10 min | 1-1.6 min |

These are the author's own times reviewing these clips, not a controlled study. By hand, every step of every
shirt had to be found, marked frame by frame and named. With the model's labels, the reviewer walks through the
steps (J), approves the right ones (A), moves an edge by about a second where needed (`[` or `]` sets it to the
frame on screen), and adds or deletes the rare missing or invented step: on clip 3, 47 approvals, 17 edge moves,
1 delete and 3 adds.

At these rates (arithmetic, not measured):

| Video to label | By hand | With the model |
|---|---|---|
| One 5-minute clip | 40-50 min | 5-8 min |
| All 40 minutes of shirt packing in Egocentric-10K | 5.3-6.7 hours | 40-64 min |
| 10 hours of similar footage | 80-100 hours | 10-16 hours |

The model's own time is small next to this: video features are computed once per video, in minutes on a laptop
(Apple M1 Pro), and then labelling, scoring and retraining take seconds to minutes.

## Reproduce

```bash
make report ARGS="--root examples factory002_worker007_00001_chunk3"
```

```
  MoF  92.5  Edit  93.9  F1@10/25/50  96.9  96.9  93.8  (2250 steps)
  recall by step:
     89.4  background  (641 steps)
     ...
  changes to the 64 predicted subtasks of factory002_worker007_00001_chunk3.vjepa21-tcn.json: approved as predicted 47, edited 16 (edges moved 16, median 1.0 s; renamed 0), deleted 1, replaced 0, rejected 0, pending 0; added 3, pieces of splits and merges 0
```

Output format: [report output](data-formats.md#report-output).

## Caveats

- One worker, one task, one camera, and 10 minutes of test video. The model has not been tried on anyone else.
- One reviewer, the author, made or confirmed every label, and the test labels are the author's correction of the
  model's own prediction, which favours the model. A few training steps were merged or renamed to the fixed step
  list by script, at the author's request.
- The time savings are the author's experience on these clips. Compute timings are from one Apple M1 Pro laptop.
- The 6 training reviews are not published yet; the held-out clip 3 prediction and review are, in `examples/`.
