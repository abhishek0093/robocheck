# robocheck: review and fix subtask labels in LeRobot robot datasets

**robocheck is an open-source tool for checking the subtask labels in LeRobot robot-learning datasets.** Subtask labels say which step of the task each stretch of an episode shows, and robot policies now train on them. Many datasets get these labels from a vision-language model that nobody checks. robocheck shows each episode with its labels in a local web app, where a person approves, rejects or fixes every subtask, and a model learns from those fixes to draft the next episodes.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)](requirements.txt)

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

One task of [HIW-500](https://huggingface.co/datasets/BitRobot/HIW-500-LeRobot), "restocking fridge": 17 episodes from a humanoid robot's head camera, reviewed by one person. The dataset's own labels are machine-written.

**What was wrong in the dataset's 132 labels:** 93 had an edge off by more than 1 s, 12 had the wrong name, 15 described a step that never happened, and 13 steps were missing. A label can have more than one mistake.

**How close each set of labels is to the review** (segment F1: right name, and at least half overlap):

| Labels | Segment F1 |
|---|---|
| Dataset's own | 73.6 |
| robocheck's model, trained on 12 reviewed episodes | 56.9 |
| robocheck's model, 8 episodes | 56.3 |
| robocheck's model, 4 episodes | 46.9 |
| The usual order of steps, without looking at the video | 39.4 |

Here the model does **not** beat the labels the dataset came with yet. It learns from the video, but this few episodes of a long household task are not enough; on the shorter tasks of the [Armnet benchmark](docs/benchmark.md) 16 per task were. The model's scores are the mean of 3 seeds over 4 folds, always on episodes it was not trained on.

Two limits. 16 of the 17 reviews started from drafts written by Claude, which needed 2.3 fixes per episode, so the reviews may lean towards those drafts. And only recordings whose converted length matches the original within 0.25 s were used: 49 of the 75 we checked for this task.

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
