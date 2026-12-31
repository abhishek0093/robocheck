# Usage: install, review, export and the model commands

How to install robocheck, add your data, have Claude draft its labels, review them, let a model learn from the reviews,
and write the labelled dataset. To look at the review app first, without any of this: `make demo` (synthetic episodes,
no account), or the released demo in the [README](../README.md#try-the-demo).

## Install

```bash
git clone https://github.com/abhishek0093/robocheck.git && cd robocheck
conda create -n robocheck -c conda-forge python=3.13 nodejs ffmpeg   # once
cp .env.example .env    # set REVIEW_USERNAME and REVIEW_PASSWORD (letters and digits)
make install            # Python dependencies, then builds the web app (web/dist)
```

ffmpeg (installed in the env above) checks each episode's timing (`make import`, `make frames`) and runs the browser
tests and the model commands.

## The whole loop, in the app

Start it with `make review`. The Overview of a task has one section per step, and its blue button is the next one.

### Add data: New task

**+ New task** is the first row of the episode list. Choose what you want to do, paste a source and press **Check**: it says
what is there and adds nothing yet.

| Source | What happens |
|---|---|
| A folder of .mp4 files, one per episode | Becomes a LeRobot v3 dataset of links in `downloads/`. You say what the robot does, in a few words. All files need one size and frame rate; a file that does not fit is named, and then nothing is added |
| A LeRobot v3 folder | Linked into `downloads/local/` if it lies elsewhere. Pick the camera and the task |
| A Hugging Face name, such as `lerobot/aloha_mobile_shrimp` | Downloads only the files of the episodes you ask for (20 to start with, one camera); the size and your free space are shown before |
| A collection on Hugging Face, such as `lerobot/community_dataset_v3` | A repo that holds many datasets in its folders. New task lists them and you choose one, or type it whole: `lerobot/community_dataset_v3/kaiserbuffle/hanoi`. Here it is called `community_dataset_v3/kaiserbuffle__hanoi` |

A dataset needs its `meta/info.json`: it says at which frames each episode starts and ends. Loose .mp4 files need none; give their folder.
Big datasets spread a task's episodes over many large files: one episode of `lerobot/droid_1.0.1` can mean 500 MB, so lower the number of episodes there. When a
dataset has more than 200 tasks, the list shows the most common ones and **Find a task** searches them all. Episodes with no task name are left out.

Browsers play H.264, VP9 and AV1 in .mp4. Phone videos are often something else; ffmpeg makes copies that work, in a new folder:

```bash
mkdir fixed
for f in *.mov; do ffmpeg -i "$f" -r 30 -vf scale=1280:720 -c:v libx264 -pix_fmt yuv420p -an "fixed/${f%.*}.mp4"; done
```

A download goes on when you close the page. Stopped or failed, it adds no episode, and finished files are kept for the next try. A
dataset you asked to accept terms for, or a private one, needs `hf auth login` first. More episodes of a dataset: add the same source again; those you have stay as they are. A folder of videos is taken once, whole: put
new videos in a folder of their own, which becomes a dataset of its own.

### Write the labelled dataset

**Write labelled dataset** on the Overview makes `exports/<owner>__<name>-labelled/`, a new folder in the dataset's own layout,
from the finished reviews of all its tasks. It fetches the metadata and data files (the numbers, not the videos) of a Hub dataset you do not have yet, since
LeRobot needs them all; for a very big dataset that is a lot (about 14 GB for DROID). `robocheck-labels.json` in it lists the reviewed episodes and those left out, with the reason: LeRobot's
format has no gaps, so an episode with a stretch without a step can't be written. Episodes you have not reviewed keep the labels they came with, or none.

The folder links to the original videos. Before you move or upload it, make a full copy: `cp -RL exports/NAME-labelled NEW_FOLDER`.

## One task from the terminal

```bash
make import-labels ARGS="OWNER/NAME --camera observation.images.top --task 'TASK NAME'"
make review                                         # fix the labels, then Overview > Update model
make export ARGS="OWNER/NAME --task 'TASK NAME'"    # finished reviews -> exports/<key>.labels.parquet
make apply-labels ARGS="downloads/OWNER/NAME exports/KEY.labels.parquet --out downloads/OWNER/NAME-reviewed"
```

`import-labels --task` draws 16 labelled episodes of that task (`--sample N` for another number, `--episodes 3 7 12` for
exact ones) and downloads only their files. Run it again to add more; episodes already there stay as they are.

- `--unlabelled N` also draws N episodes of the task that have no labels, for the model to draft.
- `--labels-by people` says that people wrote the dataset's labels (the default is `machine`). The model then never
  replaces those labels as the draft, and step names that differ only in colour, size or position are learned as one.
- A wrong camera or task name is answered with the dataset's own list.

## The learning loop

**Update model** on a task's Overview page (or `make update ARGS="OWNER/NAME --task 'TASK NAME'"`) runs these steps in
its own process, so you can go on reviewing, and closing the app does not end it. One run at a time.

1. **Read video.** V-JEPA 2.1 features of every finished episode, kept in `features/`, so each episode is read once.
   The first run downloads the video model: 5.2 GB, checked against its SHA-256 before use.
2. **Train** on the finished reviews, except the test episodes. It needs `make install-ml`, and at least 4 finished
   episodes, 2 of them not for testing.
3. **Score** the new model and every kept one on the finished test episodes.
4. **Draft** up to 20 episodes that have no saved review. The next update, or **Use this model**, drafts 20 more.

The rules:

- **Finished** means every step is decided, at least one is approved, and the episode itself is not rejected.
- **Every fourth imported episode is a test episode.** It scores models, never trains them and never opens on a model's
  draft.
- **The score is segment F1:** a step counts when its name is right and it overlaps the reviewed step by at least half.
- **Better** means at least 1 point higher on average and on three quarters of the test episodes; **worse** is the
  opposite; anything else is too close to call. Under 4 test episodes the page says it can't judge yet. The first model
  is compared with the dataset's labels. A model that is worse is kept but not used; you can switch with **Use this
  model**.
- Reviews that start from a draft can lean towards that draft, and so can a score measured on them.
- **Step names** are collected in `names/<key>.json` from your reviews. A run only adds names. To teach the model that two texts
  are one step, edit the file: `{"pick up food": ["pick up food", "grab the food"]}`.
- A run that is stopped or fails changes nothing; its log is `models/<key>/log.txt`.

`make use-model ARGS="model.pt"` adds a model file someone shared (their `models/<key>/<n>/model.pt`). It is read as
plain data, never as code, and refused unless it fits a task you imported.

## Draft labels with Claude

For episodes with no labels, or none you trust, Claude can write the first draft from a guide in your words. How good the drafts are on your data, only your review can tell.

1. Add the episodes ([New task](#add-data-new-task)). From scratch, you land on the Overview at this section.
2. Write the guide: what the videos show, each step as a `### name` line with when it starts and ends, special cases, how exact to be.
3. Choose how to send it, and try it on 4 episodes. The line under the button says which ones. Nothing is sent before the press.
4. Review the drafts ("AI draft 1"), improve the guide, try the changed guide on a few more, then draft the rest.

What goes to Anthropic is the same both ways: still frames of the chosen episodes, 2 a second, the task's name and the guide. An answer with a step name
that is not in the guide, or a time outside the episode, is refused.

**With an API key.** You need an Anthropic API key with credit; make one in the [Claude Console](https://platform.claude.com/settings/keys). robocheck checks it with Anthropic and keeps it in `~/.config/robocheck/keys.json`, readable by you only and outside the data folder. Everyone with an account on your copy of robocheck can use it; Remove deletes it. The page shows about what the pictures cost.

**With Claude Code**, on a Pro or Max plan. robocheck can't sign in with a claude.ai plan: Anthropic allows that only in its own apps. So your own Claude Code does the work:

1. Press **Prepare**. robocheck writes a folder with the pictures, the guide and instructions, at most 8 episodes at a time.
2. Paste the line it shows into a terminal where [Claude Code](https://code.claude.com/docs) is installed and signed in.
3. Claude Code looks at the pictures, writes one answer per episode, and runs the command from its instructions, which checks the answers and hands them over. Keep its permission questions on. The drafts then appear on the Overview.

It counts towards your plan's limits. robocheck does not start Claude Code and never reads its sign-in.

Claude only writes drafts: it never changes a saved review. `make label` does the same as the API key from the terminal. When you train a first model on a task like this, Claude's drafts still
open first unless the model scores better on the test episodes; **Use this model** switches by hand.

## The data folder

The commands read and write one data folder: the repo root, or any folder passed with `--root DIR`. Fill it from a
LeRobot v3 dataset on the Hugging Face Hub: download its metadata and one camera's videos into `downloads/`, then import
that camera's episodes.

```bash
hf download OWNER/NAME --repo-type dataset --local-dir downloads/OWNER/NAME \
  --include "meta/*" "videos/observation.images.top/*"
make import ARGS="downloads/OWNER/NAME --camera observation.images.top"   # add --episodes 3 7 12 for some only
```

The `hf` command comes with `huggingface_hub` (`pip install huggingface_hub`). The import checks that each episode
has one task and that its video file holds its frames at a constant rate, then writes one record per episode. Episodes
whose file was not downloaded are left out and counted.

| Path | What it holds |
|---|---|
| `downloads/OWNER/NAME/` | The dataset as downloaded; its videos are read in place, never copied |
| `episodes/<video_id>.json` | One record per episode: which frames of which file, its fps and task ([episode record](data-formats.md#episode-record)) |
| `predictions/<video_id>.<model>.json` | Optional: labels to review, one file per episode ([label format](data-formats.md#label-format)) |
| `reviews/<video_id>.json` | Saved reviews, written by the app |
| `tasks/<key>.json`, `names/<key>.json` | One imported task: its episodes, and the step names its models learn ([format](data-formats.md#task-and-names-files)) |
| `models/<key>/<n>/` | Each kept model, its test labels and its drafts |

### Check a dataset's own subtask labels

`make import-labels` draws a seeded sample of a dataset's labelled episodes and opens each with the dataset's own
subtask labels, ready to review. It downloads only what the sample needs: the metadata, the data files of the episodes
it draws, and their video files.

```bash
make import-labels ARGS="OWNER/NAME --camera observation.images.head"   # --sample 30 --seed 0 --revision main
```

- It reads LeRobot's `language_persistent` column (the rows whose style is `subtask`; each runs until the next one
  starts). A dataset that keeps its labels only in the older `subtask_index` column, or in no column, is refused with
  the column named.
- The draw shuffles the episode indices with the seed and walks them until it has `--sample` labelled episodes that
  can be reviewed. Episodes with no subtask rows are counted, not drawn; an episode with more than one task, or one
  whose video can't be checked, is refused with the reason and the walk takes the next one. The same seed and
  revision draw the same episodes.
- `--revision` takes a branch, tag or commit; the import records the commit it resolved to, so the audit names the
  exact labels it checked. A folder you downloaded yourself works too: pass its path instead of `OWNER/NAME`.
- This draw, across a dataset's tasks, is for an audit. With `--task` the import serves the learning loop
  ([above](#one-task-from-the-terminal)).
- It refuses to set up an episode that already has another prediction file (the app opens one per episode), and never
  replaces the prediction file of an episode with a saved review. A failed download stops it with the file named;
  run it again to resume.

| Path | What it holds |
|---|---|
| `imports/<video_id>.dataset.json` | The episode's labels as the dataset gives them, in frames (the copy the audit scores) |
| `imports/<video_id>.dataset.skipped.json` | Labels that could not be shown as given: too short for one frame, or outside the episode |
| `imports/<owner>__<name>.sample.json` | The draw: dataset, revision, seed, every episode walked and why, and the coverage |
| `predictions/<video_id>.dataset.json` | The same labels, opened by the app |

### The audit page

Once every drawn episode is reviewed, `make audit` writes the dataset's audit page to `audits/<owner>__<name>.md`:
how often its subtask labels were wrong, by error type, with name accuracy, boundary F1@50 and the median boundary
error, each with its n and a 95% interval, plus the per-episode table, the exclusions and the method.

```bash
make audit ARGS="OWNER/NAME --spot-checked 5 --disagreements 0"
```

- It refuses, naming each one, while a drawn episode is not reviewed, a subtask is pending, or a dataset subtask was
  rejected with nothing in its place (draw the right step over it, delete it, or approve it). An episode whose
  review was made from another prediction file is refused too.
- An episode the reviewer rejected as a whole is unusable: it is left out of every figure and listed.
- Error types come from the review (a delete is an invented step, a rename a wrong name, an added step a missed
  step, an edge moved by more than 1.0 s a boundary error) unless the reviewer set one by hand. Labels the import
  could not show are malformed spans.
- `--spot-checked` and `--disagreements` fill the page's line on the independent spot check of reviewed episodes.
- It also prints whether the lower ends of the intervals clear boundary F1@50 85 and name accuracy 90%.

### Write the reviewed labels back

`make export ARGS="OWNER/NAME --task 'TASK NAME'"` writes a task's finished reviews as one label file, the
[sidecar](data-formats.md#sidecar); `make audit` writes the same kind of file beside its page. An episode with a
stretch that has no step, or an idle one, is left out by name: LeRobot's format can't hold it. To put the labels into
the dataset itself:

```bash
make apply-labels ARGS="downloads/OWNER/NAME audits/OWNER__NAME.labels.parquet --out downloads/OWNER/NAME-reviewed"
```

It writes a new folder in the dataset's own layout (inside `downloads/`, so it stays out of git): rewritten data
files for the reviewed episodes, everything else linked to the download. Before the folder gets its name, every other
column and row is compared with the original, and if LeRobot is installed in the same Python environment, its own loader
reads both and the first, middle and last frames are compared, video included. Without LeRobot, or when the download
lacks files it needs, the command says that this check was skipped. A copy that fails a check never gets its name.

### Stills for the spot check and the gallery

`scripts/frame_sheet.py` reads still frames (and short clips) from the original files, with the same seek as the
model's features, so a still of episode frame 40 is that frame even inside a packed file.

```bash
python scripts/frame_sheet.py sheet VIDEO_ID --out DIR            # a row per subtask: first, middle, last frame
python scripts/frame_sheet.py gallery VIDEO_ID 120 180 --clip 2.5 --out DIR  # frames [120, 180): stills and a clip
```

- `sheet` writes `DIR/VIDEO_ID.jpg` and `DIR/VIDEO_ID.txt` (each row's frames and label), from the saved review, or
  from the prediction file with `--labels prediction`. Look at 3-5 reviewed episodes per dataset this way and count
  the disagreements for `make audit --disagreements`.
- `gallery` writes the span's first, middle and last frame side by side, and with `--clip`, the span (or that many
  seconds around its middle) as an mp4, for the audit's examples.
- Frames count from the episode's first, as in the app. The output is report media: keep it out of git and check the
  dataset's licence before publishing any of it.

Run `make frames` to check every record against its file again, after replacing a file or editing a record by hand. An
episode with no prediction file opens with no labels, ready to label from scratch. File formats:
[data formats](data-formats.md).

## Review

```bash
make review             # open http://127.0.0.1:8000 and sign in with the .env account
```

- The server listens on 127.0.0.1 only.
- Every start makes the `.env` reviewer account match `.env`. Add more reviewers with
  `conda run -n robocheck python -m robocheck.cli add-user NAME`.
- How to review, key by key: [reviewer guide](reviewer-guide.md).

## Export

```bash
make export             # approved subtasks under approved episodes -> exports/<video_id>.jsonl
```

A review saved for another frame count or fps than its episode record now gives is not exported and stops
`make train`: run `make frames`, then fix whichever file is wrong.

## Train, prelabel and score with your own step list

For labels that did not come from `make import-labels`. For an imported task use the [learning loop](#the-learning-loop);
these commands neither read nor change its models.

The model learns a fixed list of steps for one task, written as a taxonomy file
([taxonomy format](data-formats.md#taxonomy-file)).

| Step | Command | Notes |
|---|---|---|
| ML dependencies | `make install-ml` | torch, timm, einops |
| Train | `make train ARGS="--taxonomy my-task.json"` | learns from approved subtasks whose text is on the list; writes `models/vjepa21-tcn.pt`. The first run downloads the V-JEPA 2.1 checkpoint (5.2 GB); features are computed once per video and cached in `features/` |
| Prelabel | `make prelabel` | predictions for the videos the taxonomy covers that have no review yet, as `predictions/<video_id>.vjepa21-tcn.json` |
| Score | `make report ARGS="--taxonomy my-task.json"` | scores each review's prediction and counts what the reviewer changed; numpy only |

- `make prelabel` skips a video that has a review, or another model's prediction file, because the app opens one of
  each per video.
- The first `make train` or `make prelabel` also has torch.hub fetch and run the
  [facebookresearch/vjepa2](https://github.com/facebookresearch/vjepa2) code at the commit pinned in
  `robocheck/features.py` (`trust_repo=True`). The checkpoint (`vjepa2_1_vitl_dist_vitG_384.pt`, SHA-256
  `7ea9b7cb4a75d10644a8a8d42cff9e177b10dca8f02173f0eaf2b0bed82838c6`) is checked against that hash when it
  is downloaded and loaded with `weights_only=True`. Set `TORCH_HOME` to choose where both are cached.
- `make train` prints the approved steps it skipped because their text is not on the list; split or rename them in
  the app, or add an alias.

## Development

```bash
make test         # pytest and Vitest
make test-e2e     # Playwright browser tests on a synthetic clip (needs ffmpeg and make install)
make demo         # the demo, from the clone
make demo-wheel   # dist/robocheck-<version>-py3-none-any.whl: the demo with the web app and clips inside (needs uv)
```

Every `make` target runs in the `robocheck` conda env: `make test CONDA_ENV=other` picks another env, and
`make test ENV=` uses the Python you have active (for example a venv). `ARGS` passes arguments to the command:
`make export ARGS="--verbose"`. GitHub Actions runs `make test` and `make test-e2e` on every push and pull request.
Code layout and conventions: [AGENTS.md](../AGENTS.md).

## Upgrading from roboreview

The package is now `robocheck`: use `python -m robocheck.cli`. Your `reviews/`, `predictions/`, `features/`,
`models/` and `app.db` carry over unchanged. `train` and `report` now need `--taxonomy FILE`: copy the taxonomy
file your reviews used (roboreview's `taxonomies/shirt-packing.json`). You'll be signed out of the app once, and
Hide deleted resets. The
egocentric download and clip commands, the Label Studio setup, the example and the released model stay in
[roboreview](https://github.com/abhishek0093/roboreview).
