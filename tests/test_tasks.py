"""Task files, test episodes, draft versions and the one-task import (robocheck/tasks.py)."""
import json

import pytest

from robocheck import cli, lerobot, library, reviews, tasks
from robocheck.models import EpisodeRecord, PredictionFile

CAMERA = "observation.images.top"


def record(index, task="Fold the towel", **fields):
    return EpisodeRecord(**{"file": "v.mp4", "start_frame": 0, "num_frames": 100, "fps": 20, "task": task,
                            "dataset": "owner/set", "episode_index": index, "camera": CAMERA, **fields})


def vid(index):
    return f"owner__set__ep{index:06d}__top"


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj) if isinstance(obj, dict) else obj.model_dump_json())


def labels(video_id, names=("Grasp", "Fold"), source="dataset"):
    cut = 100 // len(names)
    return {"video_id": video_id, "model": source, "version": "1", "segments": [
        {"level": "episode", "start_frame": 0, "end_frame": 100, "text": "Fold the towel"},
        *({"level": "subtask", "start_frame": i * cut, "end_frame": (i + 1) * cut, "text": n} for i, n in enumerate(names))]}


def test_every_fourth_imported_episode_tests_and_later_imports_never_move_one(tmp_path):
    first = tasks.add(tmp_path, "owner/set", "Fold the towel", CAMERA, {i: vid(i) for i in (9, 3, 5, 7, 1)}, "people", "abc")
    assert [(e.episode_index, e.test) for e in first.episodes] == [(1, False), (3, False), (5, False), (7, True), (9, False)]
    again = tasks.add(tmp_path, "owner/set", "Fold the towel", CAMERA, {i: vid(i) for i in (0, 2, 4, 5)})
    assert [(e.episode_index, e.test) for e in again.episodes] == [
        (1, False), (3, False), (5, False), (7, True), (9, False), (0, False), (2, False), (4, True)]
    assert (again.labels_by, again.revision) == ("people", "abc")
    assert tasks.load(tmp_path, again.key) == again


def test_a_key_never_carries_a_path_and_tells_near_equal_tasks_and_cameras_apart():
    keys = {tasks.key("o/s", t, c) for t in ("../../etc/x", "a/b", "A/B", "a b", "", "布を折る") for c in ("top", "wrist")}
    assert len(keys) == 12 and not any("/" in k or "." in k or not k for k in keys)


def test_a_data_folder_without_task_files_gets_one_from_its_records(tmp_path):
    for i in range(5):
        write(tmp_path / "episodes" / f"{vid(i)}.json", record(i))
    write(tmp_path / "episodes" / "other.json", record(7, task="Stack"))
    made = tasks.ensure(tmp_path, record(0))
    assert [(e.video_id, e.test) for e in made.episodes] == [(vid(i), i == 3) for i in range(5)]
    assert tasks.ensure(tmp_path, record(0)) == made
    assert tasks.ensure(tmp_path, EpisodeRecord(file="v.mp4", start_frame=0, num_frames=9, fps=30)) is None


@pytest.mark.parametrize("labels_by, episode, expected", [
    ("machine", 0, ["Model 2", "Model 1", "Claude", "Dataset labels"]),  # the newest model's draft opens first
    ("people", 0, ["Dataset labels", "Model 2", "Model 1", "Claude"]),  # labels people wrote stay the draft
    ("machine", 3, ["Claude", "Dataset labels"]),  # a test episode never shows a model's draft
])
def test_which_draft_opens_first(tmp_path, labels_by, episode, expected):
    task = tasks.add(tmp_path, "owner/set", "Fold the towel", CAMERA, {i: vid(i) for i in range(4)}, labels_by)
    for source in ("dataset", "claude"):
        write(tmp_path / "predictions" / f"{vid(episode)}.{source}.json", labels(vid(episode)))
    for n in (1, 2):
        write(tasks.draft_path(tmp_path, task.key, n, vid(episode)), labels(vid(episode)))
    found = tasks.drafts(tmp_path, vid(episode), task)
    assert [d.label for d in found] == expected
    assert [d.by for d in found if d.label == "Dataset labels"] == [labels_by]


def test_ai_drafts_come_after_the_models_newest_first_and_test_episodes_have_them_too(tmp_path):
    task = tasks.add(tmp_path, "owner/set", "Fold the towel", CAMERA, {i: vid(i) for i in range(4)})
    for episode in (0, 3):
        write(tmp_path / "predictions" / f"{vid(episode)}.claude.json", labels(vid(episode)))
        write(tasks.draft_path(tmp_path, task.key, 1, vid(episode)), labels(vid(episode)))
        for n in (2, 10):
            write(tasks.ai_path(tmp_path, task.key, n, vid(episode)), labels(vid(episode)))
    assert [d.label for d in tasks.drafts(tmp_path, vid(0), task)] == ["Model 1", "AI draft 10", "AI draft 2", "Claude"]
    assert [d.label for d in tasks.drafts(tmp_path, vid(3), task)] == ["AI draft 10", "AI draft 2", "Claude"]


def test_a_draft_of_another_episode_is_refused_by_name(tmp_path):
    write(tmp_path / "predictions" / f"{vid(0)}.m.json", labels(vid(1)))
    draft = tasks.drafts(tmp_path, vid(0), None)[0]
    with pytest.raises(ValueError, match=f"{vid(0)}.m.json holds labels for {vid(1)}"):
        tasks.read_draft(draft, vid(0))


# ---------------------------------------------------------------- which reviews count

def review(names=("Grasp", "Fold"), saved=True):
    doc = reviews.from_prediction(PredictionFile.model_validate(labels(vid(0), names)), 100, 20.0, "x.json")
    doc.revision = int(saved)
    return doc


def decide(doc, *statuses):
    for seg_id, status in statuses:
        doc = reviews.apply_edit(doc, {"op": "set_status", "id": seg_id, "status": status}, "ann", locked=True)
    return doc


@pytest.mark.parametrize("saved, statuses, status, why", [
    (False, [], "not-started", "not finished"),
    (True, [], "in-progress", "not finished"),
    (True, [("s001", "approved")], "in-progress", "not finished"),
    (True, [("s001", "approved"), ("s002", "rejected")], "reviewed", None),
    (True, [("s001", "rejected"), ("s002", "rejected")], "reviewed", "no approved steps"),
    (True, [("s001", "approved"), ("s002", "approved"), ("e001", "rejected")], "reviewed", "episode rejected"),
    (True, [("e001", "rejected")], "reviewed", "episode rejected"),
])
def test_only_finished_usable_reviews_train_and_score(saved, statuses, status, why):
    doc = decide(review(saved=saved), *statuses)
    assert (reviews.status(doc), reviews.left_out(doc)) == (status, why)


def test_an_episode_with_no_steps_is_never_reviewed():
    doc = review(names=("Grasp",))
    doc.segments = [s for s in doc.segments if s.level == "episode"]
    assert reviews.status(doc) == "in-progress"


# ---------------------------------------------------------------- the episode lock

@pytest.mark.parametrize("edit", [
    {"op": "set_text", "id": "e001", "text": "Other"},
    {"op": "set_bounds", "id": "e001", "start_frame": 0, "end_frame": 50},
    {"op": "split", "id": "e001", "at_frame": 50},
    {"op": "delete", "id": "e001"},
])
def test_a_lerobot_episode_keeps_its_bounds_and_task(edit):
    with pytest.raises(reviews.BlockedEdit, match="Set by the dataset"):
        reviews.apply_edit(review(), edit, "ann", locked=True)


def test_an_episode_of_another_data_folder_is_free():
    new = reviews.apply_edit(review(), {"op": "set_text", "id": "e001", "text": "Other"}, "ann")
    assert next(s.text for s in new.segments if s.id == "e001") == "Other"


@pytest.mark.parametrize("level", ["cycle", "episode", "other"])
def test_only_subtasks_can_be_added_to_a_lerobot_episode(level):
    with pytest.raises(reviews.BlockedEdit, match="has only subtasks"):
        reviews.apply_edit(review(), {"op": "add", "level": level, "start_frame": 0, "end_frame": 9, "text": "x"}, "ann", locked=True)


def test_a_rejected_episode_freezes_its_steps_without_errors_until_it_is_restored():
    doc = decide(review(), ("s001", "approved"), ("e001", "rejected"))
    assert not [s for s in doc.segments if s.validation_error]
    with pytest.raises(reviews.BlockedEdit, match="restore it first"):
        decide(doc, ("s002", "approved"))
    back = decide(doc, ("e001", "pending"), ("s002", "approved"))
    assert [s.review.status for s in back.segments if s.level == "subtask"] == ["approved", "approved"]


def test_a_document_that_breaks_the_lock_is_named():
    rec, doc = record(0), review()
    assert reviews.lock_problem(doc, rec) is None
    next(s for s in doc.segments if s.level == "episode").end_frame = 60
    assert "set by the dataset" in reviews.lock_problem(doc, rec)
    assert reviews.lock_problem(doc, EpisodeRecord(file="v.mp4", start_frame=0, num_frames=100, fps=20)) is None


# ---------------------------------------------------------------- import-labels --task

@pytest.fixture
def dataset(tmp_path, monkeypatch):
    """Ten episodes of two tasks in one data file; episodes 8 and 9 have no labels; episode 2 can't be reviewed."""
    pa, pq = pytest.importorskip("pyarrow"), pytest.importorskip("pyarrow.parquet")
    d, col = tmp_path / "downloads" / "owner" / "set", f"videos/{CAMERA}/"
    (d / "meta" / "episodes" / "chunk-000").mkdir(parents=True)
    write(d / "meta" / "info.json", {
        "codebase_version": "v3.0", "fps": 20, "data_path": "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet",
        "video_path": "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4",
        "features": {CAMERA: {"dtype": "video"}, "language_persistent": {"dtype": "language"}}})
    rows = [{"episode_index": i, "tasks": ["Stack" if i == 7 else "Fold the towel"], "length": 100, "data/chunk_index": 0,
             "data/file_index": 0, col + "chunk_index": 0, col + "file_index": 0,
             col + "from_timestamp": 0.512 if i == 2 else i * 5.0} for i in range(10)]
    pq.write_table(pa.Table.from_pylist(rows), d / "meta" / "episodes" / "chunk-000" / "file-000.parquet")
    steps = [{"style": "subtask", "content": "Grasp", "timestamp": 0.0}, {"style": "subtask", "content": "Fold", "timestamp": 2.0}]
    data = [{"episode_index": i, "frame_index": f, "language_persistent": [] if i >= 8 else steps}
            for i in range(10) for f in range(2)]
    (d / "data" / "chunk-000").mkdir(parents=True)
    kind = pa.list_(pa.struct([("style", pa.string()), ("content", pa.string()), ("timestamp", pa.float64())]))
    pq.write_table(pa.Table.from_pylist(data, schema=pa.schema([("episode_index", pa.int64()), ("frame_index", pa.int64()),
                                                                ("language_persistent", kind)])),
                   d / "data" / "chunk-000" / "file-000.parquet")
    video = d / "videos" / CAMERA / "chunk-000" / "file-000.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"x")
    monkeypatch.setattr(lerobot, "check_episode", lambda *a: None)

    def run(*args):
        monkeypatch.setattr("sys.argv", ["robocheck", "import-labels", str(d), "--camera", CAMERA, "--root", str(tmp_path), *args])
        return cli.main()
    return tmp_path, run


def test_import_of_one_task_draws_its_labelled_episodes_and_grows_the_task_file(dataset, capsys):
    root, run = dataset
    assert run("--task", "Fold the towel", "--sample", "3") == 0
    task = tasks.load(root, tasks.key("owner/set", "Fold the towel", CAMERA))
    first = [e.episode_index for e in task.episodes]
    assert len(first) == 3 and not {2, 7, 8, 9} & set(first) and task.labels_by == "machine"
    assert run("--task", "Fold the towel", "--unlabelled", "2", "--labels-by", "people") == 0
    task = tasks.load(root, task.key)
    assert [e.episode_index for e in task.episodes] == first + [8, 9] and task.labels_by == "people"
    assert task.episodes[3].test and len(library.video_ids(root)) == 5
    assert not (root / "predictions" / f"{vid(8)}.dataset.json").exists()
    assert "2 of them with no labels; 5 imported in all" in capsys.readouterr().out
    assert not (root / "imports" / "owner__set.sample.json").exists()  # the audit's draw is separate


def test_import_of_chosen_episodes_takes_exactly_those_and_names_one_it_cannot(dataset):
    root, run = dataset
    assert run("--task", "Fold the towel", "--episodes", "5", "1") == 0
    assert library.video_ids(root) == [vid(1), vid(5)]
    with pytest.raises(SystemExit, match="episode 2: starts at 0.512 s"):
        run("--task", "Fold the towel", "--episodes", "2")
    with pytest.raises(SystemExit, match=r"episodes \[7\] are not episodes of the task"):
        run("--task", "Fold the towel", "--episodes", "7")


def test_a_wrong_task_lists_the_tasks_there_are_and_task_options_need_a_task(dataset):
    _, run = dataset
    with pytest.raises(SystemExit, match="(?s)has the task 'fold'; it has:.*Fold the towel.*Stack"):
        run("--task", "fold")
    with pytest.raises(SystemExit, match="need --task"):
        run("--labels-by", "people")
