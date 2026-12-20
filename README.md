# robocheck: review and fix subtask labels in LeRobot robot datasets

**robocheck is an open-source tool for checking the subtask labels in LeRobot robot-learning datasets.** Subtask labels say which step of the task each stretch of an episode shows, and robot policies now train on them. Many datasets get these labels from a vision-language model that nobody checks. robocheck shows each episode with its labels in a local web app, where a person approves, rejects or fixes every subtask, and exports the approved ones as training rows.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)](requirements.txt)

> **Status: early.** The review app, export and the model commands are working code carried over from [roboreview](https://github.com/abhishek0093/roboreview). The LeRobot import, which loads a dataset's episodes and their subtask labels, is being built. Until it lands, the app reads a local data folder you prepare ([Usage](docs/usage.md)).

## What it does

| Step | What happens | Status |
|---|---|---|
| Import | Read a LeRobot dataset's episodes and subtask labels in place, without copying or transcoding video | In progress |
| Review | A web app on 127.0.0.1: walk the subtasks by keyboard; approve, reject, re-time, rename, add, split, merge or delete them. The original label stays next to every fix | Works |
| Export | `make export`: approved subtasks as JSONL training rows | Works |
| Report | `make report`: score a model's labels against the review and count what the reviewer changed | Works; error rates for imported labels are in progress |
| Model | `make train` learns from approved reviews (frozen V-JEPA 2.1 features, a small temporal network, Viterbi decoding); `make prelabel` labels more episodes for review | Works on the local data folder; moving to LeRobot episodes |

## Labels

A LeRobot dataset holds episodes: one recording each, named by its task (for example "put the cup in the sink"). The dataset fixes each episode's start, end and task, so robocheck checks the **subtasks** inside an episode (until the LeRobot import lands, the app still has roboreview's cycle and episode editing): each one has a start frame, an end frame and a plain description. Frames are 0-based integers within the episode, in half-open ranges `[start_frame, end_frame)`.

## Quick start

```bash
git clone https://github.com/abhishek0093/robocheck.git && cd robocheck
conda create -n robocheck -c conda-forge python=3.13 nodejs ffmpeg   # once
make install            # Python dependencies and the web app
make test               # pytest and Vitest
cp .env.example .env    # then set REVIEW_USERNAME and REVIEW_PASSWORD (letters and digits)
make review             # the review app on http://127.0.0.1:8000
```

The app lists the episodes in its data folder. Download a LeRobot v3 dataset into `downloads/` and import one camera's episodes with `make import`, which checks each episode's frames in its video file and writes one record per episode to `episodes/` ([Usage](docs/usage.md#the-data-folder)). How to review, key by key: [reviewer guide](docs/reviewer-guide.md).

## Prior work: roboreview

robocheck began as a copy of [roboreview](https://github.com/abhishek0093/roboreview) and keeps its full history. roboreview labels and reviews steps in egocentric factory video (Egocentric-10K) and stays the home of that demo, its released model and its held-out results.

## FAQ

**What is robocheck?**
An open-source tool that lets a person check, fix and export the subtask labels of robot-learning episodes in a local web app.

**What is a subtask label?**
A span of an episode with a description of the step it shows, such as "grasp the cup" from frame 120 to frame 210. Policies and reward models that learn task progress use these labels as training input.

**Does robocheck change my dataset?**
No. It reads the dataset's video files in place and never copies or transcodes them. Reviews are separate JSON files.

**Can I review my own model's labels?**
Yes. Write one JSON file per video with each segment's level, start and end frame, text and optional confidence ([label format](docs/data-formats.md#label-format)). The review app, export and `make report` work with it.

**Do I need a GPU?**
Not for reviewing. The model commands were developed on an Apple M1 Pro (Apple MPS); without MPS they use CUDA or the CPU.

## Documentation

- [Usage](docs/usage.md): install, the data folder, review, export, the model commands, development.
- [Reviewer guide](docs/reviewer-guide.md): every review task in the app, step by step, and every key.
- [Data formats](docs/data-formats.md): prediction files, reviews files, export rows, taxonomy files and report output.
- [Armnet benchmark](docs/benchmark.md): the model against Macrodata's model and the Terra VLM, from the top camera alone.
- [AGENTS.md](AGENTS.md): code layout and conventions for coding agents. [DESIGN.md](DESIGN.md): the review app's design system.

## License

robocheck is open-source software under the [Apache License 2.0](LICENSE). Versions up to v0.2.0, the roboreview history in this repository, were released under the GNU Affero General Public License v3.0.

## Citation

If you use robocheck in research, please cite it with GitHub's "Cite this repository" button ([CITATION.cff](CITATION.cff)).
