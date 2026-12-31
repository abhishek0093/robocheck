# Data formats

The files robocheck reads and writes. Frames are 0-based integers within the episode, in half-open ranges `[start_frame, end_frame)`.

## Files

`review`, `export`, `train`, `prelabel` and `report` read one data folder: the repo root, or any folder with the layout below, passed with `--root DIR`.

- **`downloads/<owner>/<name>/`.** A LeRobot v3 dataset as downloaded from the Hub. Its videos are read in place; LeRobot packs many episodes into one file.
- **`episodes/<video_id>.json`.** One [episode record](#episode-record) per episode, written by `make import`. It says which frames of which video file are the episode.
- **`imports/`.** Written by `make import-labels`: each drawn episode's labels as the dataset gives them (`<video_id>.dataset.json`, in the [label format](#label-format)), the labels that could not be shown (`<video_id>.dataset.skipped.json`: a list of `{text, start_s, end_s, reason, kept}`, where `reason` is `shorter than a frame` or `outside episode` and `kept` says whether a clipped part was kept), and the draw (`<owner>__<name>.sample.json`: dataset, revision, seed, size, layout, every episode walked with its result, and how many episodes have no labels).
- **`audits/<owner>__<name>.md`.** The audit page `make audit` writes (markdown). Text taken from the dataset (task names, refusal reasons) is escaped so it stays inside its table cell.
- **`audits/<owner>__<name>.labels.parquet`.** The [sidecar](#sidecar): the audited episodes' reviewed labels, written beside the audit page.
- **`predictions/<video_id>.<source>.json`.** Labels to review, never modified: `dataset` for the dataset's own, or a model's name. An imported episode with no review opens on the model in use, else on one of these; the draft line above the outline switches between them. Any other episode must have at most one.
- **`tasks/<key>.json`, `names/<key>.json`.** One imported task and the step names its models learn ([format](#task-and-names-files)).
- **`reviews/<video_id>.json`.** The canonical reviewed labels: the latest saved revision. A damaged file blocks the video, with the reason, instead of falling back to predictions.
- **`exports/<owner>__<name>-labelled/`.** Written by Write labelled dataset: a LeRobot v3 folder with the reviewed labels, its videos as links, and `robocheck-labels.json`: the reviewed episodes, and those left out with the reason.
- **`labelling/<key>/`.** Claude's drafts: a numbered folder per run with the guide it followed, and `handoff-<time>/` for Claude Code: the sheets of still frames, `episodes.json`, `guide.md`, `INSTRUCTIONS.md`, and `answers/ep<number>.json` as `{"steps": [{"name", "start"}]}` (seconds) or `{"cannot": "why"}`.
- **`exports/<video_id>.jsonl`.** Training rows from `make export`.
- **Taxonomy file (`<task>.json`).** The fixed list of cycle, episode and step names a model learns and predicts, with `aliases` for older free-text names; `train` and `report` take it with `--taxonomy FILE`.
- **`models/`.** Trained models ([layout](#model-files)); `make train` writes `models/vjepa21-tcn.pt`. Local, not in git.
- **`features/`.** Cached video features from `make train` and `make prelabel`; local, not in git.

## Episode record

`make import` writes one record per episode of one camera, after checking that the file holds the episode's frames at a
constant rate:

```json
{"file": "downloads/armnet/armnetbench_v01_lerobot_bimanual_so101/videos/observation.images.top/chunk-000/file-000.mp4",
 "start_frame": 1031, "num_frames": 209, "fps": 20.0, "task": "Insert the candle inside the lantern and close the door",
 "dataset": "armnet/armnetbench_v01_lerobot_bimanual_so101", "episode_index": 1, "camera": "observation.images.top"}
```

- `file`: the video, relative to the data folder; it must stay inside it.
- `start_frame`: the episode's first frame in the file. Episode frame `f` is file frame `start_frame + f`.
- `num_frames`, `fps`: whole numbers of frames, and the file's frame rate. Every label in the episode's prediction and
  review counts frames from 0 to `num_frames`.
- `task`, `dataset`, `episode_index`, `camera`: from the dataset, shown in the app's episode list. A record written by
  hand needs only the first four fields.
- The `video_id`, the file name without `.json`, is `<owner>__<name>__ep<index>__<camera>`, for example
  `armnet__armnetbench_v01_lerobot_bimanual_so101__ep000001__top`.

## Label format

A prediction file holds `video_id`, `model`, `version` and a flat list of segments. Each segment has:
- `level`: `cycle`, `episode`, `subtask` or `other`
- `start_frame` and `end_frame`: 0-based frames in the video; the end is exclusive
- `text`
- `confidence`: optional
- `outcome`: optional, on subtasks only: `success` or `failed`, how that attempt went. A retry of a step is a new subtask, so a failed attempt and the retry after it are two subtasks.

Any model can supply predictions by writing this file; `make prelabel` writes one per video as `predictions/<video_id>.vjepa21-tcn.json`.

## Reviews file

`reviews/<video_id>.json` holds the video's timing, the prediction file it came from, the revision with who saved it and when, and every segment, rejected ones included. Each segment has its `level`, `parent_id`, frames and `text`, plus:
- `review.status`: `pending`, `approved` or `rejected`. Rejected means the segment is wrong as predicted; it can be restored.
- `review.reviewer` and `review.reviewed_at`: the last decision made through the app, not a tamper-proof audit trail (the page sends the whole document). A status change sets them, and so does a boundary or text edit on an approved or rejected segment; a pending segment with a reviewer was returned to pending.
- `review.original`: the model's frames, text and outcome, kept while the reviewer edits; none for segments a reviewer added.
- `review.derived_from`: for split pieces, the segment they were split from; for a merge, both.
- `idle`: `true` on a subtask or other segment where nothing useful happens. A file with `idle` on a cycle or episode can't be read.
- `outcome`: `success` or `failed` on a subtask, how that attempt went; `null` when nobody rated it. Split pieces keep it; a merge keeps it only when both parts agree. A file with an outcome on a cycle, episode or other segment can't be read.
- `review.deleted`: `true` on a rejected segment the reviewer deleted (not a real step), as opposed to one rejected as wrong.
- `provenance`: the model, version and confidence the segment came from (`human` for reviewer-added ones).

An export row (`exports/<video_id>.jsonl`) has `video_id`, `subtask_id`, `start_frame`, `end_frame`, `start_s`, `end_s`, `subtask_text`, `episode_id`, `episode_task`, `cycle_id`, `model`, `edited` and `outcome`.

Rolling back to code from before the outcome field: that code ignores `outcome` and drops it from every review it saves.

Rolling back to code from before the idle label: that code ignores `idle`, so approved idle subtasks would export as task rows named "Idle". Reject or remove idle subtasks first, and check that `grep -l '"idle": true' reviews/*.json` prints nothing.

## Statuses and labels

- **Pending:** not decided yet. Every prediction and every added segment starts here (idle segments start approved).
- **Approved:** the span and the text are right. Approved subtasks under an approved episode are exported as training rows. An episode is approved by A on it or its close-out row, or when an edit decides its last pending subtask (covered ones don't count). A step without a description can't be approved.
- **Rejected:** wrong as given. It stays in the file for model scoring and is never exported; A restores it as approved and U as pending. Until something replaces it, it stays in the walk so you can fix it later.
- **Deleted:** rejected because it is not a real step. It leaves the walk, loses its number and is struck through; A restores it. Rejecting a segment you added yourself deletes it.
- **Idle:** a label, not a status, for a span where nothing useful happens. An approved idle subtask is a decided pause, not a training row.
- **Failed attempt:** a label, not a status, for a subtask whose attempt failed (the robot dropped the cube, missed the slot). It is still a real step, so an approved failed attempt is exported, with `outcome` saying it failed.
- **Edited (✎)** marks a segment whose span, text or outcome differs from the model's; **Error (⚠)** marks one that breaks a rule (for example a subtask outside every episode).
- Numbers count only segments that are not out of the way, so after a merge, split or delete the steps you see stay numbered 1, 2, 3.

## Taxonomy file

A taxonomy file is the fixed label list for one task. `make train` learns these steps and `make prelabel` writes their texts. It holds:

- `name` and `description`: what the task is.
- `videos`: a glob of the video ids it labels, for example `pick_cup_*`. `train`, `prelabel` and `report` skip other videos.
- `cycles` > `episodes` > `subtasks`: the names, in the order they happen. A cycle is one full round of work, an episode one unit of it, and the subtasks are its steps. The order matters: the model starts a new episode when the steps go back to the first one.
- `aliases`: older or free-text step names, mapped to a listed step. Case, spacing and a final full stop never matter.

A reviewer's approved subtask teaches the model only if its text is a listed step or an alias, and not if its episode is rejected (unusable). A rejected subtask that nothing replaced teaches nothing (its frames are skipped, as for a pending one); a deleted one teaches that no step is there. `make train` prints the ones it skipped, such as a segment that merges two steps; split or rename it in the app, or add an alias.

## Task and names files

`<key>` is the dataset, task and camera made file-safe, with a short hash. `tasks/<key>.json`, written by the import:

```json
{"dataset": "owner/name", "task": "Restocking Fridge", "camera": "observation.images.head", "labels_by": "machine",
 "revision": "<Hub commit>", "episodes": [{"video_id": "owner__name__ep001051__head", "episode_index": 1051, "test": false}]}
```

`labels_by` is `people` or `machine`: who wrote the dataset's labels. `test` marks every fourth episode in import order;
it never changes afterwards.

`names/<key>.json` maps each step name a model learns to the reviewed texts it stands for:
`{"pick up food": ["pick up food", "grab the food"]}`. Model updates only add to it; edit it by hand to join two names.

## Model files

`models/<key>/<n>/` is one kept model, numbered from 1:

- `model.pt`: the network, its step names and what it was trained for (dataset, task, camera). This is the file to share.
- `run.json`: `trained_on` (episodes), `trained_at`, `compared_with` (the model in use before it) and `learned_from`
  (each review's revision).
- `test/<video_id>.json`, `drafts/<video_id>.model<n>.json`: its labels for test episodes and its drafts, in the
  [label format](#label-format).

`models/<key>/current` holds the number of the model in use, `models/run.json` the state of the last run, and
`models/<key>/log.txt` its log.

## Sidecar

`make export` with `--task` writes a task's finished reviews as one parquet, `exports/<key>.labels.parquet`; `make audit`
writes the audited episodes' beside its page. One row per
reviewed subtask, in time order; idle spans and deleted dataset labels have no row (the audit page counts the deleted
ones).

| Column | Type | Meaning |
|---|---|---|
| `episode_index` | int64 | the dataset's episode |
| `start_frame`, `end_frame` | int64 | the episode's own 0-based `frame_index`, half-open: `[start_frame, end_frame)` |
| `text` | string | the reviewed label |
| `source` | string | `dataset`: the dataset's label, approved as it was; `human-reviewed`: changed or added by the reviewer |
| `error_type` | list of string | what was wrong with the dataset label(s) the row stands for: `wrong_name`, `boundary`, `missed`, `out_of_order`, `granularity` (a split or merged piece, not counted as an error); empty when nothing was |

The file's metadata names the dataset (`robocheck.dataset`), its Hub revision (`robocheck.revision`, `local` for a
local copy) and the robocheck commit (`robocheck.commit`). Load it with:

```python
import pandas as pd
labels = pd.read_parquet("owner__name.labels.parquet")
labels[labels.episode_index == 12]
```

`apply-labels DATASET_DIR SIDECAR --out NEW` writes these labels into a new folder in the dataset's own layout. In
each data file holding a listed episode, that episode's `language_persistent` subtask rows are replaced on every frame:
a label kept as the dataset gave it keeps its timestamp, a changed one starts at `start_frame / fps`, and other rows
(plan, memory) stay. An episode with no subtask rows gets them. A dataset with no `language_persistent` column gets one:
then every data file is rewritten (empty lists for the episodes not listed) and `meta/info.json` names the column. The
data file keeps its row groups; `meta/`, `videos/` and the other data files are symlinks to
the original, never copies. It refuses, writing nothing, when:

- the dataset keeps its labels anywhere but `language_persistent`, or keeps statistics of that column;
- a listed episode is not in the downloaded data files;
- an episode's labels leave a span the layout can't hold: each `language_persistent` subtask lasts until the next one
  starts, so a gap between two labels, or after the last one, has no way to be written (a first label after frame 0
  is fine).

The folder is built as `.NEW.unfinished` and renamed only after it is read back: every link resolves, every other column
and every other episode's labels equal the original, and each listed episode has its reviewed labels on every frame.
LeRobot's own loader then checks it too when installed (cameras you did not download are left out and named).

It does not check that the folder is the revision the labels were reviewed on.

## Report output

`make report` prints one block per reviewed video: the prediction it scores, the scores, recall per step, and what the reviewer changed. This example comes from roboreview's shirt-packing model:

```
factory002_worker007_00001_chunk3: review revision 7, made from this prediction
  prediction  predictions/factory002_worker007_00001_chunk3.vjepa21-tcn.json (vjepa21-tcn)
  version     vjepa21-vitl features, TCN head trained 2026-10-18 on 13408 reviewed steps of ...
  MoF  92.5  Edit  93.9  F1@10/25/50  96.9  96.9  93.8  (2250 steps)
  recall by step:
     89.4  background  (641 steps)
        -  other  (0 steps)
     76.3  Take the top folded shirt from the unpacked stack and place it on the table  (139 steps)
     ...
  changes to the 64 predicted subtasks of factory002_worker007_00001_chunk3.vjepa21-tcn.json: approved as predicted 47, edited 16 (edges moved 16, median 1.0 s; renamed 0; rerated 0), deleted 1, replaced 0, rejected 0, pending 0; added 3, pieces of splits and merges 0
```

- **Scores** compare the prediction with the review, one sample per 4 frames: frame accuracy (MoF, the share of samples with the right step or no step), Edit (how well the order of steps matches) and F1 at 10, 25 and 50% overlap (steps found, balancing missed and extra ones). Edit and F1 leave out "no step". Only the reviewed stretch counts: a review with pending steps says how much was scored. Rejected subtasks that nothing replaced, and rejected episodes, are not scored either; the report counts the rejected subtasks still to fix or delete ("not scored: 2 rejected subtasks not fixed or deleted yet") and the rejected episodes ("not scored: 1 rejected (unusable) episodes"), and leaves the undecided steps inside a rejected episode out of its pending count.
- **Changes** count each predicted subtask once: approved as predicted, edited (an edge moved, renamed to another step and/or rerated, its outcome changed; an alias is not a rename), deleted (not a real step), replaced (split or merged into others), rejected or pending. Added steps are ones the reviewer drew; pieces come from splits and merges.
- `--prediction FILE` scores another prediction against the same review, for example a held-out model on a review made from a later model's prediction.
