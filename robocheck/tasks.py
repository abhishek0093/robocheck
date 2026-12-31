"""One task of one dataset seen by one camera, tasks/<key>.json: which episodes were imported, which of them only test
models, who wrote the dataset's labels, and which draft versions an episode has.

Test episodes are chosen at import, every fourth in import order, and never change: no model trains on them, and they
never open on a model's draft, because a review that started from Model 2 would favour Model 2.
"""
import bisect
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Literal, NamedTuple

from pydantic import BaseModel

from . import library, reviews
from .models import EpisodeRecord, PredictionFile

TASKS, MODELS, LABELLING = "tasks", "models", "labelling"
TEST_EVERY = 4
DATASET, CLAUDE = "dataset", "claude"  # predictions/<video_id>.<source>.json
LabelsBy = Literal["people", "machine"]


class TaskEpisode(BaseModel):
    video_id: str
    episode_index: int
    test: bool


class TaskFile(BaseModel):
    dataset: str
    task: str
    camera: str
    labels_by: LabelsBy = "machine"  # who wrote the dataset's own labels
    revision: str | None = None  # the Hub commit the episodes came from
    episodes: list[TaskEpisode] = []  # in import order

    @property
    def key(self) -> str:
        return key(self.dataset, self.task, self.camera)

    def episode(self, video_id: str) -> TaskEpisode | None:
        return next((e for e in self.episodes if e.video_id == video_id), None)


class Draft(NamedTuple):
    """One version an episode's review can start from. file is its name, which a saved review keeps."""
    file: str
    path: Path
    label: str
    by: Literal["people", "machine"]


def key(dataset: str, task: str, camera: str) -> str:
    """A short file-safe name: readable text plus a hash of the exact three, so no task text reaches a path as it is
    and two tasks never share a file."""
    exact = hashlib.sha256(json.dumps([dataset, task, camera]).encode()).hexdigest()[:10]
    words = re.sub(r"[^a-z0-9]+", "-", f"{dataset.rsplit('/', 1)[-1]} {task}".lower()).strip("-")[:48].strip("-")
    return f"{words}-{exact}" if words else exact


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def load(root: Path, task_key: str) -> TaskFile | None:
    path = root / TASKS / f"{task_key}.json"
    try:
        return reviews.read_model(path, TaskFile) if path.exists() else None
    except reviews.LoadError as err:
        raise ValueError(f"{TASKS}/{path.name} can't be read: {err}") from err


def load_all(root: Path) -> dict[str, TaskFile]:
    return {p.stem: load(root, p.stem) for p in sorted((root / TASKS).glob("*.json"))}


def record_key(record: EpisodeRecord | None) -> str | None:
    """The key of the task an episode belongs to; None for one that is not from a LeRobot dataset."""
    if record is None or None in (record.dataset, record.task, record.camera, record.episode_index):
        return None
    return key(record.dataset, record.task, record.camera)


def add(root: Path, dataset: str, task: str, camera: str, episodes: dict[int, str], labels_by: LabelsBy | None = None,
        revision: str | None = None) -> TaskFile:
    """Add episodes {episode_index: video_id} to the task's file, making it if there is none. New ones go in by episode
    number after those already there, and every fourth of the whole list is a test episode; an episode already in the
    file keeps its group. labels_by and revision change only when given."""
    found = load(root, key(dataset, task, camera)) or TaskFile(dataset=dataset, task=task, camera=camera)
    have = {e.episode_index for e in found.episodes}
    for index in sorted(set(episodes) - have):
        found.episodes.append(TaskEpisode(video_id=episodes[index], episode_index=index,
                                          test=len(found.episodes) % TEST_EVERY == TEST_EVERY - 1))
    found.labels_by, found.revision = labels_by or found.labels_by, revision or found.revision
    write_atomic(root / TASKS / f"{found.key}.json", found.model_dump_json(indent=1))
    return found


def ensure(root: Path, record: EpisodeRecord) -> TaskFile | None:
    """The task file of an episode, made from the episode records when the data folder has none yet (episodes imported
    with make import, or before there were task files)."""
    task_key = record_key(record)
    if task_key is None:
        return None
    if found := load(root, task_key):
        return found
    episodes = {}
    for video_id in library.video_ids(root):
        try:
            other = library.read_record(root, video_id)
        except ValueError:
            continue  # opening that episode names the problem
        if record_key(other) == task_key:
            episodes[other.episode_index] = video_id
    return add(root, record.dataset, record.task, record.camera, episodes)


def model_numbers(root: Path, task_key: str) -> list[int]:
    """The task's kept models, oldest first: models/<key>/<n>/."""
    return sorted(int(p.name) for p in (root / MODELS / task_key).glob("*") if p.name.isdecimal() and p.is_dir())


def current_model(root: Path, task_key: str) -> int | None:
    """The number of the model in use, models/<key>/current; None before the first one."""
    path = root / MODELS / task_key / "current"
    text = path.read_text().strip() if path.exists() else ""
    return int(text) if text.isdecimal() and int(text) in model_numbers(root, task_key) else None


def draft_path(root: Path, task_key: str, number: int, video_id: str) -> Path:
    return root / MODELS / task_key / str(number) / "drafts" / f"{video_id}.model{number}.json"


def ai_runs(root: Path, task_key: str) -> list[int]:
    """The task's labelling runs by an AI model, oldest first: labelling/<key>/<n>/ (label.py)."""
    return sorted(int(p.name) for p in (root / LABELLING / task_key).glob("*") if p.name.isdecimal() and p.is_dir())


def ai_path(root: Path, task_key: str, number: int, video_id: str) -> Path:
    return root / LABELLING / task_key / str(number) / f"{video_id}.ai{number}.json"


def prediction_names(root: Path) -> list[str]:
    """The file names in predictions/, sorted: listed once for a whole task, as drafts() listing the folder for each
    episode took most of a second for 1,000 episodes."""
    return sorted(p.name for p in (root / "predictions").glob("*.json"))


def drafts(root: Path, video_id: str, task: TaskFile | None, listed: list[str] | None = None) -> list[Draft]:
    """The versions an episode's review can start from, the one that opens first at the front:
    - labels people wrote, if the dataset has them;
    - else the draft of the model in use, then the other models' (newest first), then the AI drafts
      made from the labelling guide (newest first), then Claude's, then the dataset's labels, then any other prediction file.
    A test episode has no model drafts. listed: prediction_names(root), when asking for many episodes. Without a task file (a hand-made data folder) there may be only one file."""
    if task is None:
        path = library.prediction_for(video_id, root / "predictions")
        return [Draft(path.name, path, path.name.removeprefix(f"{video_id}.").removesuffix(".json"), "machine")] if path else []
    listed, prefix, files = prediction_names(root) if listed is None else listed, f"{video_id}.", {}
    for name in listed[bisect.bisect_left(listed, prefix):]:
        if not name.startswith(prefix):
            break
        files[name.removeprefix(prefix).removesuffix(".json")] = root / "predictions" / name
    given = files.pop(DATASET, None)
    claude = files.pop(CLAUDE, None)
    episode = task.episode(video_id)
    out = []
    if episode is not None and not episode.test:
        current = current_model(root, task.key)
        for n in sorted(model_numbers(root, task.key), key=lambda n: (n == current, n), reverse=True):
            path = draft_path(root, task.key, n, video_id)
            if path.exists():
                out.append(Draft(path.name, path, f"Model {n}", "machine"))
    for n in reversed(ai_runs(root, task.key)):
        path = ai_path(root, task.key, n, video_id)
        if path.exists():
            out.append(Draft(path.name, path, f"AI draft {n}", "machine"))
    if claude:
        out.append(Draft(claude.name, claude, "Claude", "machine"))
    if given:
        labels = Draft(given.name, given, "Dataset labels", task.labels_by)
        out.insert(0 if task.labels_by == "people" else len(out), labels)
    return out + [Draft(p.name, p, source, "machine") for source, p in files.items()]


def read_draft(draft: Draft, video_id: str) -> PredictionFile:
    """The draft's labels; a ValueError names the file and the problem."""
    try:
        pred = reviews.read_model(draft.path, PredictionFile)
    except reviews.LoadError as err:
        raise ValueError(f"{draft.path.parent.name}/{draft.file} can't be read: {err}") from err
    if pred.video_id != video_id:
        raise ValueError(f"{draft.path.parent.name}/{draft.file} holds labels for {pred.video_id}, not this episode; "
                         "fix or move it")
    return pred
