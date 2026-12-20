# Armnet benchmark: subtask labels from the top camera

**With only the top camera and 16 labelled episodes per task, robocheck's model finds subtasks within 4 points of Macrodata's model (segment F1 71.7 vs 75.4), which reads three cameras plus joint and gripper signals. It is 24 points ahead of the Terra vision-language model (47.2), which also gets all of those inputs.** Failure detection is early work and still trails both models.

The [Armnet subtask benchmark](https://huggingface.co/datasets/macrodata/armnet-subtask-benchmark) holds human subtask labels for 160 episodes of a two-arm SO-101 robot, 40 for each of 4 tasks. Its grader scores the 140 policy rollouts among them. It publishes two models to compare against: Macrodata's own model (architecture unpublished) and Terra, a vision-language model used zero-shot.

## Headline

16 labelled episodes per task, the same 140 rollouts, the same grader.

| Model | Inputs | Segment F1 (1 s) | Failure F1 |
|---|---|---|---|
| robocheck | top camera | 71.7 | 36.5 |
| Macrodata's model | top and both wrist cameras, joint positions, gripper state | 75.4 | 59.4 |
| Terra (zero-shot, no training) | top and both wrist cameras, gripper and arm signals | 47.2 | 59.4 |

robocheck's mean boundary error is 0.35 s. Macrodata publishes 0.34 s at 8 episodes per task and 0.30 s at 24; Terra's is 0.48 s.

## What the scores mean

- **Segment F1 (1 s).** First, neighbouring subtasks with the same label are merged on both sides. A predicted subtask then counts as found when it has the right label and both its start and its end are within 1 s of a human-labelled one; each is matched once. F1 combines the share of human subtasks found with the share of predicted ones that are right: F1 = 2 × found / (human + predicted). The score is the mean over the 4 tasks. At 71.7, about 7 in 10 subtasks are found to within a second at both ends.
- **Mean boundary error.** How far predicted subtask boundaries are from the human ones, among those within 2 s.
- **Failure F1.** Each attempt is rated success or failed, and a retry of a step counts as its own attempt. A predicted failed attempt counts when it overlaps a human-labelled failed attempt of the same step by at least half (intersection over union 0.5).

## Training size

Segment F1 (1 s) by labelled episodes per task. robocheck: mean of 3 seeds. Macrodata: mean of 8 seeds, except one seed at 30.

| | 8 | 16 | 24 | 30 |
|---|---|---|---|---|
| robocheck | 63.1 | 71.7 | 69.3 | 69.9 |
| Macrodata's model | 71.5 | 75.4 | 77.1 | 78.3 |
| Terra | 47.2 | 47.2 | 47.2 | 47.2 |

robocheck passes Terra with 8 episodes per task. Its curve stops rising after 16, so the gap to Macrodata is 3.7 points at 16 and 8.4 at 30.

## Per task, 16 episodes per task

Segment F1 (1 s).

| Task | robocheck | Macrodata's model | Terra |
|---|---|---|---|
| Fold tea towel | 65.8 | 71.5 | 66.0 |
| Insert candle | 72.6 | 70.5 | 50.7 |
| Open lamp door | 76.8 | 83.6 | 34.9 |
| Transfer cube | 71.5 | 76.1 | 37.3 |
| **All tasks (mean)** | **71.7** | **75.4** | **47.2** |

robocheck is ahead of Macrodata on insert candle and 5 to 7 points behind on the other three. It is ahead of Terra on all four except fold tea towel, where the two are level.

## Failure detection (early work)

16 episodes per task, mean of 3 seeds. The last column is a control: the same seed-0 segments with every attempt marked failed.

| robocheck variant | Segment F1 | Failure F1 | Precision | Recall | Every attempt failed |
|---|---|---|---|---|---|
| One class per step | 66.4 | 21.2 | 36.0 | 15.7 | 21.9 |
| Retry-aware classes | 71.7 | 32.7 | 44.5 | 27.4 | 31.1 |
| Retry-aware classes and attempt cuts | 71.7 | 36.5 | 31.6 | 45.7 | 31.3 |

Macrodata's model scores 59.4 and Terra 59.4.

Most of the gap is in finding the attempts, not in rating them. For seed 0, marking every attempt failed scores within 2.4 points of the rated attempts, and for one class per step it scores higher. Even with attempt cuts, only about half of the human-labelled failed attempts get a matching predicted attempt. The cuts also add attempts that are not there, which lowers precision. The cut threshold, chosen inside each training fold, ranges from 0.20 to 0.65 across folds, so it is not yet stable. Cuts never change segment F1, because the grader merges neighbouring subtasks with the same label before scoring.

## How robocheck's model runs here

- **Features and model.** The same model as `make train`: frozen V-JEPA 2.1 features for every 4 frames of the top camera (5 steps a second on Armnet), a small temporal convolutional network and Viterbi decoding, limited to the subtasks of the episode's task.
- **Retry-aware classes.** Back-to-back attempts at one step take alternating classes, so the decoder can end an attempt and start its retry.
- **Attempt cuts.** A second head predicts where an attempt starts. Each step's span is cut at its likeliest starts above a threshold, and no piece is shorter than 0.5 s. The threshold is chosen on out-of-fold predictions inside the training set.
- **Ratings.** An attempt followed by a retry of the same step is rated failed. A classifier trained on the same training episodes rates the rest.
- **Folds.** 4-fold cross-validation. Macrodata did not publish their folds, so ours are fixed in `benchmarks/armnet/run.py` (seeded, stratified by task and cohort). Training sizes are nested, and every 8 episodes are 7 rollouts and 1 teleoperated demo, as in Macrodata's runs.
- **Grader.** Macrodata's `grader/grade.py` with `--cohort rollout --seg-tol 1`. Before scoring, `run.py grade` reproduces their published numbers: 78.3 segment F1 and 66.2 failure F1 for their model, 47.2 and 59.4 for Terra.

## Limits of the comparison

- The folds differ from Macrodata's, and seed counts differ (3 against 8), so this is not a paired test. A single run's 95% interval on segment F1 is about ±5.5 points (seed 0 at 16: 71.0, interval 65.4 to 76.5).
- robocheck learns from the benchmark's own human labels, so it follows Macrodata's labelling convention: one subtask per attempt, and going back to an earlier step starts a new attempt.
- Only scores are published here. Our predictions and per-episode results stay local, and the benchmark's labels are read in place and never copied into the repository, because of the benchmark's licence.

## Reproduce

Download the benchmark and the dataset's top-camera files at the revisions pinned in `benchmarks/armnet/run.py`, import the episodes (`make import`) and install the model dependencies (`make install-ml`). Then:

```bash
python benchmarks/armnet/run.py cv --retries --split --sizes 16   # 4 folds x 3 seeds -> benchmarks/armnet/predictions/
python benchmarks/armnet/run.py failures                         # rate every predicted attempt
python benchmarks/armnet/run.py grade                            # Macrodata's grader -> benchmarks/armnet/results/
```

One fit takes about 90 s on an Apple M1 Pro.

To review these predictions in the app, `python benchmarks/armnet/run.py drafts --ours` writes each episode's held-out prediction (seed 0, the seed nearest the 3-seed mean) as the draft the app opens; then run `make review`. Without `--ours` it writes Terra's labels instead. An episode keeps one draft, so remove the other model's files first.
