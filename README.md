# robocheck: review and fix subtask labels in LeRobot robot datasets

**robocheck is an open-source tool for checking the subtask labels in LeRobot robot-learning datasets.** Subtask labels say which step of the task each stretch of an episode shows, and robot policies now train on them. Many datasets get these labels from a vision-language model that nobody checks. robocheck shows each episode with its labels in a local web app, where a person approves, rejects or fixes every subtask, and a model learns from those fixes to draft the next episodes.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)](requirements.txt)

![A captioned recording of robocheck: a step labelled "place food to fridge" is played, renamed to "place cup to fridge" because the robot holds a cup, given the right start and end, approved and saved; then the Overview page is shown](docs/media/demo.gif)

*Fixing a real label in [HIW-500](https://huggingface.co/datasets/BitRobot/HIW-500-LeRobot) by BitRobot ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)); the footage is shown inside the app with captions added.*

## Features

- **Review from the keyboard.** Play, approve, rename, re-time, split, merge, undo: each key is shown on its button, and `?` lists them all. The mouse works too.
- **Fits your data.** Any LeRobot v3 dataset with subtask labels, labels from your own model, and your own step names.
- **Learns from your fixes.** Train a model from the app, see whether it beats the last one, and let it draft the next episodes.
- **Sums up the labels.** One page shows what was wrong in them, which names were corrected most, and how each model scores.
- **Nothing is lost.** The original label stays next to every fix, edits can be undone, steps can carry comments, and your dataset is never changed.
- **Runs on your computer.** Your videos and reviews are never uploaded.
- **Help.** A [reviewer guide](docs/reviewer-guide.md) with every key, and [issues](https://github.com/abhishek0093/robocheck/issues) for questions.

| Review | Overview |
|---|---|
| ![The review page: the list of steps, the robot's video, the timeline, and the selected step with its original label](docs/media/review.png) | ![The Overview page: counts of wrong names, wrong timing, missed and invented steps, and the most-corrected names](docs/media/overview.png) |

## Try the demo

Three short synthetic episodes with 4 label mistakes to find and fix. It needs [uv](https://docs.astral.sh/uv/) and nothing else: no account, no dataset, no GPU. It shows the review app; it does not train a model.

```bash
uvx --python 3.13 --from https://github.com/abhishek0093/robocheck/releases/download/v0.3.0/robocheck-0.3.0-py3-none-any.whl robocheck-demo
```

## What it does

| Step | What happens |
|---|---|
| Import | `make import-labels` downloads a sample of one task's episodes from the Hugging Face Hub with the subtask labels the dataset has. Video is read in place, never copied or transcoded |
| Review | A local web app: walk the steps by keyboard; approve, reject, re-time, rename, add, split, merge or delete them. The original label stays next to every fix |
| Learn | The **Update model** button trains a small model on your finished reviews (frozen V-JEPA 2.1 features, a temporal network, Viterbi decoding), scores it on episodes kept for testing, and drafts the episodes you have not reviewed. A model that is clearly worse than the last is not used |
| Overview | One page per task: what was wrong in the labels the dataset came with, how many fixes each draft needed, and the score of every model |
| Write back | `make export` and `make apply-labels` put the reviewed labels into a new folder in the dataset's own layout, checked against the original and with LeRobot's own loader when it is installed |

## Use it on your dataset

It works with LeRobot v3 datasets that keep subtask labels in the `language_persistent` column.

```bash
git clone https://github.com/abhishek0093/robocheck.git && cd robocheck
conda create -n robocheck -c conda-forge python=3.13 nodejs ffmpeg   # once
make install            # Python dependencies and the web app
cp .env.example .env    # then set REVIEW_USERNAME and REVIEW_PASSWORD (letters and digits)
make import-labels ARGS="OWNER/NAME --camera observation.images.top --task 'TASK NAME'"   # 16 episodes
make review             # the review app on http://127.0.0.1:8000
```

A wrong camera or task name is answered with the dataset's own list. How to review, key by key: [reviewer guide](docs/reviewer-guide.md).

### Train your first model

```bash
make install-ml         # torch, timm, einops
```

Review 4 episodes, open **Overview** and press **Update model**. The first press also downloads the V-JEPA 2.1 video model (5.2 GB, once), and reading video takes about three quarters of its length on an Apple M1 Pro; the page shows the cost before you press. Once 4 test episodes are reviewed (every fourth episode is one), it also says whether a new model is better than the last. The rules it follows: [the learning loop](docs/usage.md#the-learning-loop).

### Use a shared model

`make use-model ARGS="model.pt"` adds a model someone trained on the same dataset, task and camera, and drafts your unreviewed episodes with it.

## Results so far

robocheck is an early release.

**The model on a public benchmark.** On the [Armnet subtask benchmark](docs/benchmark.md), 16 labelled episodes per task and the top camera alone are enough for a segment F1 of **71.7**. The Terra vision-language model, used without training, gets 47.2, and Macrodata's own model 75.4; both also read the wrist cameras and robot signals.

**Mistakes found in published labels.** We reviewed one task from each of two datasets. This is what was wrong in the labels they came with:

| | [HIW-500](https://huggingface.co/datasets/BitRobot/HIW-500-LeRobot), "restocking fridge" | [FineART](https://huggingface.co/datasets/lerobot/FineART), "Pick & Place hat" |
|---|---|---|
| Labels written by | a machine | people |
| Episodes reviewed | 22 | 16 |
| Labels in them | 163 | 104 |
| An edge off by more than 1 s | 117 | 11 |
| Wrong name | 21 | 2 |
| A step that never happened | 19 | 4 |
| A missing step | 14 | 0 |

A label can have more than one mistake. One person did the reviews, starting from drafts (for HIW-500 mostly written by Claude, for FineART the dataset's labels) and not from a blank page. For FineART we also shortened names such as "right black cap" to "black cap"; those are not counted as mistakes. For HIW-500 we used only recordings whose converted length matches the original within 0.25 s.

**Two models to start from**, trained on these reviews: [HIW-500 "restocking fridge"](https://huggingface.co/abhishek072/robocheck-hiw-500-restocking-fridge) (17 episodes) and [FineART "Pick & Place hat"](https://huggingface.co/abhishek072/robocheck-fineart-pick-place-hat) (12 episodes). They are first versions and do not yet match the datasets' own labels; their scores are on their pages. Add one with [`make use-model`](#use-a-shared-model), review its drafts, and press **Update model** to train it on your fixes.

## Next steps

- Connect to Hugging Face from the app: pick a dataset and see its episodes and labels there, without the import command.
- Stream video straight from the Hub, so that reviewing needs no download first.
- A key that replays the selected subtask from its beginning at any moment (today Space does so once the subtask has played to its end).
- More reviewed episodes and tasks for the shared models.

Ideas and problems are welcome in the [issues](https://github.com/abhishek0093/robocheck/issues).

## Labels

A LeRobot dataset holds episodes: one recording each, named by its task (for example "put the cup in the sink"). The dataset fixes each episode's start, end and task, so in robocheck you edit only the **subtasks** inside it: each has a start frame, an end frame and a plain description. Frames are 0-based integers within the episode, in half-open ranges `[start_frame, end_frame)`.

## Prior work: roboreview

robocheck began as a copy of [roboreview](https://github.com/abhishek0093/roboreview) and keeps its full history. roboreview labels and reviews steps in egocentric factory video (Egocentric-10K) and stays the home of that demo, its released model and its held-out results.

## FAQ

**What is robocheck?**
An open-source tool that lets a person check, fix and export the subtask labels of robot-learning episodes in a local web app.

**What is a subtask label?**
A span of an episode with a description of the step it shows, such as "grasp the cup" from frame 120 to frame 210. Policies and reward models that learn task progress use these labels as training input.

**Does robocheck change my dataset?**
No. It reads the dataset's files in place, and reviews are separate JSON files. `make apply-labels` writes the reviewed labels into a new folder; videos there are links to your download.

**How good is the model?**
On the Armnet benchmark, with 16 labelled episodes per task and the top camera alone, it scores 71.7 segment F1, against 75.4 for Macrodata's model and 47.2 for the Terra vision-language model, which both read more cameras and signals ([benchmark](docs/benchmark.md)). On your data, the Overview tells you.

**Can I review my own model's labels?**
Yes. Write one JSON file per video with each segment's level, start and end frame, text and optional confidence ([label format](docs/data-formats.md#label-format)). The review app, export and `make report` work with it.

**Do I need a GPU?**
Not for reviewing. Model updates were developed on an Apple M1 Pro (Apple MPS); without MPS they use CUDA or the CPU.

## Documentation

- [Usage](docs/usage.md): install, import, review, the learning loop, export and write-back, development.
- [Reviewer guide](docs/reviewer-guide.md): every review task in the app, step by step, and every key.
- [Data formats](docs/data-formats.md): episode records, labels, reviews, tasks, step names, models and exports.
- [Armnet benchmark](docs/benchmark.md): the model against Macrodata's model and the Terra VLM, from the top camera alone.
- [AGENTS.md](AGENTS.md): code layout and conventions for coding agents. [DESIGN.md](DESIGN.md): the review app's design system.

## License

robocheck is open-source software under the [Apache License 2.0](LICENSE). Versions up to v0.2.0, the roboreview history in this repository, were released under the GNU Affero General Public License v3.0.

## Citation

If you use robocheck in research, please cite it with GitHub's "Cite this repository" button ([CITATION.cff](CITATION.cff)).
