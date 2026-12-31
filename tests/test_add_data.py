"""Looking at and adding new data from the app (robocheck/add_data.py): a folder of videos, a dataset folder, the Hub."""
import json
import os
import shutil
import signal
import time
from types import SimpleNamespace

import pytest

from robocheck import add_data, from_videos, learn, lerobot, library, tasks

from test_from_videos import clip

pq = pytest.importorskip("pyarrow.parquet")
pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
CAMERA = from_videos.CAMERA


@pytest.fixture
def root(tmp_path):
    (tmp_path / "root").mkdir()
    return tmp_path / "root"


@pytest.fixture
def videos(tmp_path):
    for i, n in enumerate((20, 30, 24)):
        clip(tmp_path / "My cups!" / f"{i}.mp4", n)
    return tmp_path / "My cups!"


@pytest.fixture
def dataset(tmp_path, videos):
    """An unlabelled dataset of three episodes outside the data folder."""
    out = tmp_path / "lab" / "cups"
    from_videos.make_dataset(videos, "Stack the cups", out)
    return out


def label(dataset, spans, out):
    side = out.with_suffix(".parquet")
    lerobot.write_sidecar([{"episode_index": e, "start_frame": a, "end_frame": b, "text": t, "source": "x", "error_type": []}
                           for e, steps in spans.items() for a, b, t in steps], side, {})
    lerobot.apply_labels(dataset, side, out)
    return out


def files(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


def finish(root):
    for _ in range(300):
        state = learn.state(root)
        if state["status"] != "running":
            return state
        time.sleep(0.05)
    raise AssertionError(state)


# ---------------------------------------------------------------- looking

def test_looking_at_videos_says_what_they_are_and_writes_nothing(root, videos):
    assert add_data.look(root, f"  {videos}  ") == {"kind": "videos", "source": str(videos), "videos": 3, "width": 160,
                                                   "height": 120, "name": "local/My-cups"}
    assert files(root) == []


def test_looking_at_a_dataset_folder_lists_cameras_tasks_and_whether_it_has_labels(root, dataset, tmp_path):
    seen = add_data.look(root, str(dataset))
    assert (seen["kind"], seen["hub"], seen["name"], seen["cameras"], seen["tasks"]) == (
        "dataset", False, "local/cups", [CAMERA], [("Stack the cups", 3)])
    assert (seen["labelled"], seen["count"], seen["left"], seen["imported"]) == (False, 3, 3, 0)
    assert files(root) == []
    labelled = label(dataset, {1: [(0, 30, "stack")]}, tmp_path / "with")
    assert add_data.look(root, str(labelled))["labelled"] is True
    assert add_data.look(root, str(label(labelled, {}, tmp_path / "x")))["labelled"] is True


def test_a_label_column_with_nothing_in_it_is_not_labelled(root, dataset, tmp_path):
    assert add_data.look(root, str(label(dataset, {}, tmp_path / "empty")))["labelled"] is False


@pytest.mark.parametrize("source, says", [
    ("", "Type a folder or a dataset name"), ("cups", "full path"), ("a/../b", "full path"), ("/no/such/folder", "There is no folder"),
])
def test_a_source_that_is_nothing_says_so(root, source, says):
    with pytest.raises(add_data.Problem, match=says):
        add_data.look(root, source)


def test_folders_that_cannot_be_used_say_why(root, tmp_path, dataset):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(add_data.Problem, match="has no .mp4 files and is not a LeRobot dataset"):
        add_data.look(root, str(empty))
    (empty / "a.MOV").write_text("")
    with pytest.raises(add_data.Problem, match="reads .mp4 only.*ffmpeg -i"):
        add_data.look(root, str(empty))
    (empty / "a.mp4").write_text("no video")
    with pytest.raises(add_data.Problem, match="a.mp4 can't be read as a video"):
        add_data.look(root, str(empty))
    info = json.loads((dataset / "meta" / "info.json").read_text())
    for change, says in (({"codebase_version": "v2.1"}, "LeRobot v2.1 dataset, and robocheck reads v3"),
                         ({"features": {**info["features"], "subtask_index": {"dtype": "int64"}}}, "older column, subtask_index"),
                         ({"features": {"timestamp": {"dtype": "float32"}}}, "has no videos")):
        (dataset / "meta" / "info.json").write_text(json.dumps({**info, **change}))
        with pytest.raises(add_data.Problem, match=says):
            add_data.look(root, str(dataset))


# ---------------------------------------------------------------- adding

def test_a_video_folder_becomes_a_dataset_of_links_with_its_task(root, videos):
    add_data.start(root, "scratch", str(videos), "me/cups", " Stack  the cups ", None, None)
    done = finish(root)
    key = tasks.key("me/cups", "Stack the cups", CAMERA)
    assert (done["status"], done["kind"], done["how"], done["key"], done["added"]) == ("done", "add", "scratch", key, 3), done
    task = tasks.load(root, key)
    assert [e.episode_index for e in task.episodes] == [0, 1, 2] and done["first"] == task.episodes[0].video_id
    assert (root / library.read_record(root, done["first"]).file).resolve() == (videos / "0.mp4").resolve()
    assert add_data.look(root, "me/cups")["left"] == 0  # its name now stands for what is here, never for the Hub's
    with pytest.raises(learn.Refused, match="already a dataset called me/cups"):
        add_data.start(root, "scratch", str(videos), "me/cups", "x", None, None)
    with pytest.raises(learn.Refused, match="Name the new dataset"):
        add_data.start(root, "scratch", str(videos), "../cups", "x", None, None)
    with pytest.raises(learn.Refused, match="Say what the robot does"):
        add_data.start(root, "scratch", str(videos), "me/other", "  ", None, None)


def test_a_folder_with_a_bad_video_is_refused_whole_and_leaves_nothing(root, videos):
    clip(videos / "small.mp4", size="80x60")
    add_data.start(root, "scratch", str(videos), "me/cups", "Stack", None, None)
    failed = finish(root)
    assert failed["status"] == "failed" and "small.mp4: 80x60" in failed["error"] and "ffmpeg -i" in failed["error"]
    assert not (root / "downloads" / "me" / "cups").exists() and not (root / "episodes").exists()


def test_a_dataset_folder_is_linked_and_only_new_episodes_are_added(root, dataset, videos, tmp_path):
    before = files(dataset)
    found, refused = add_data.add_dataset(root, dataset, CAMERA, "Stack the cups", 2)
    link = root / "downloads" / "local" / "cups"
    assert (link.is_symlink(), link.resolve(), refused, len(found)) == (True, dataset.resolve(), [], 2)
    seen = add_data.look(root, str(dataset))
    assert (seen["name"], seen["imported"], seen["left"]) == ("local/cups", 2, 1)
    add_data.add_dataset(root, dataset, CAMERA, "Stack the cups", 20)
    assert len(tasks.load(root, tasks.key("local/cups", "Stack the cups", CAMERA)).episodes) == 3
    with pytest.raises(add_data.Problem, match="already have"):
        add_data.add_dataset(root, dataset, CAMERA, "Stack the cups", 20)
    assert files(dataset) == before
    # another dataset with the same folder name gets a name of its own, so their episodes never mix
    other = tmp_path / "elsewhere" / "cups"
    from_videos.make_dataset(videos, "Stack the cups", other)
    assert add_data.look(root, str(other))["name"] == "local/cups-2"


def test_labels_come_in_as_drafts_with_who_wrote_them(root, dataset, tmp_path):
    labelled = label(dataset, {0: [(0, 8, "grasp"), (8, 20, "stack")]}, tmp_path / "with")
    found, _ = add_data.add_dataset(root, labelled, CAMERA, "Stack the cups", 20, labels_by="people")
    task = tasks.load(root, tasks.key("local/with", "Stack the cups", CAMERA))
    assert (len(found), task.labels_by) == (3, "people")
    drafts = {e.episode_index: tasks.drafts(root, e.video_id, task) for e in task.episodes}
    assert [d.label for d in drafts[0]] == ["Dataset labels"] and drafts[1] == []
    assert [(s.text, s.start_frame) for s in tasks.read_draft(drafts[0][0], task.episodes[0].video_id).segments
            if s.level == "subtask"] == [("grasp", 0), ("stack", 8)]
    assert add_data.look(root, str(labelled))["labels_by"] == "people"  # known when more episodes are added


def test_who_wrote_the_labels_is_unknown_before_a_task_is_added(root, dataset):
    assert add_data.look(root, str(dataset))["labels_by"] is None


def test_an_episode_already_here_is_never_pointed_at_other_video(root, dataset):
    found, _ = add_data.add_dataset(root, dataset, CAMERA, "Stack the cups", 1)
    vid, record = next(iter(found.items()))
    with pytest.raises(add_data.Problem, match="is already here as"):
        add_data.register(root, {vid: record.model_copy(update={"start_frame": 5})})
    assert library.read_record(root, vid) == record


def test_stop_during_adding_videos_leaves_nothing_half_made(root, videos, monkeypatch):
    monkeypatch.setattr(lerobot, "records", lambda *a: os.kill(os.getpid(), signal.SIGTERM) or time.sleep(5))
    before = signal.getsignal(signal.SIGTERM)
    try:
        with pytest.raises(SystemExit):
            add_data.run(root, "k", {"kind": "videos", "how": "scratch", "hub": False, "source": str(videos), "name": "me/cups",
                                     "task": "Stack"})
    finally:
        signal.signal(signal.SIGTERM, before)
    assert not (root / "downloads" / "me" / "cups").exists()
    assert learn.state(root)["status"] == "stopped"


# ---------------------------------------------------------------- the Hub

@pytest.fixture
def hub(dataset, monkeypatch):
    """A stand-in for the Hub that serves the dataset's files and leaves huggingface_hub's note of the commit."""
    import huggingface_hub

    got, asked, read = [], [], []
    rels = [str(p.relative_to(dataset)) for p in sorted(dataset.rglob("*")) if p.is_file()]

    class Api:
        def dataset_info(self, name, revision=None, files_metadata=False):
            asked.append(revision)
            return SimpleNamespace(sha="c0ffee", siblings=[SimpleNamespace(rfilename=r, size=(dataset / r).stat().st_size) for r in rels])

    class Files:
        def open(self, path, **how):
            read.append(path)
            return open(dataset / path.removeprefix("datasets/owner/cups@c0ffee/"), "rb")

    def download(name, rel, repo_type, revision, local_dir):
        got.append(rel)
        (local_dir / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(dataset / rel, local_dir / rel)
        note = local_dir / ".cache" / "huggingface" / "download" / f"{rel}.metadata"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(f"{revision}\netag\n0\n")
        return str(local_dir / rel)
    monkeypatch.setattr(huggingface_hub, "HfApi", Api)
    monkeypatch.setattr(huggingface_hub, "HfFileSystem", Files)
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", download)
    return SimpleNamespace(got=got, asked=asked, rels=rels, read=read)


def test_a_hub_dataset_is_looked_at_by_its_metadata_and_only_needed_files_come(root, hub):
    seen = add_data.look(root, "owner/cups", count=2)
    assert (seen["hub"], seen["count"], seen["left"], seen["labelled"]) == (True, 2, 3, False) and seen["free_mb"] > 0
    assert hub.got == ["meta/info.json"] and len(hub.read) == 1  # of the episodes' rows only the columns needed
    folder, _, fetch, sizes = add_data.hub_metadata(root, "owner/cups")
    said = []
    found, _ = add_data.add_dataset(root, folder, CAMERA, "Stack the cups", 2, fetch, sizes, lambda *a: said.append(a))
    assert len(found) == 2 and len([r for r in hub.got if r.startswith("videos/")]) == 2
    assert ("Checking episodes", "2 of 2") in said
    assert tasks.load(root, tasks.key("owner/cups", "Stack the cups", CAMERA)).revision == "c0ffee"
    assert hub.asked[0] == "main"
    add_data.look(root, "owner/cups")
    assert hub.asked[-1] == "c0ffee"  # what is here stays on its commit


def test_episode_statistics_are_never_read(root, hub, dataset):
    import pyarrow as pa

    rows = next((dataset / "meta/episodes").rglob("*.parquet"))
    table = pq.read_table(rows)
    pq.write_table(table.append_column("stats/action/max", pa.array([[1.0] * 7] * len(table))), rows)
    assert "stats/action/max" not in lerobot.episode_rows(dataset)[0]
    add_data.look(root, "owner/cups")
    kept = pq.read_schema(root / "downloads/owner/cups" / lerobot.KEPT_ROWS).names
    assert "tasks" in kept and "stats/action/max" not in kept
    assert lerobot.episode_rows(root / "downloads/owner/cups") == lerobot.episode_rows(dataset)


def test_rows_kept_from_an_older_commit_give_way_to_the_datasets_own_files(root, hub, dataset):
    add_data.look(root, "owner/cups")
    here = root / "downloads/owner/cups"
    assert (here / lerobot.KEPT_ROWS).exists()
    shutil.copytree(dataset / "meta/episodes", here / "meta/episodes")  # as hf download of a newer commit leaves them
    add_data.look(root, "owner/cups")
    assert not (here / lerobot.KEPT_ROWS).exists()


def test_a_long_task_list_is_cut_and_searched_and_nameless_tasks_are_left_out(root, dataset, monkeypatch):
    row = lerobot.episode_rows(dataset)[0]
    names = ["", "", "", "Fold", "Fold", "Stack cups", "Stack plates", "Wipe"]
    monkeypatch.setattr(lerobot, "episode_rows", lambda folder: [{**row, "tasks": [t], "episode_index": i} for i, t in enumerate(names)])
    monkeypatch.setattr(add_data, "SHOWN", 2)
    seen = add_data.look(root, str(dataset))
    assert (seen["tasks"], seen["task"], seen["task_count"], seen["episodes"]) == ([("Fold", 2), ("Stack cups", 1)], "Fold", 4, 5)
    seen = add_data.look(root, str(dataset), find=" STACK ")
    assert (seen["tasks"], seen["task"]) == ([("Stack cups", 1), ("Stack plates", 1)], "Stack cups")
    seen = add_data.look(root, str(dataset), task="Wipe")
    assert (seen["tasks"][0], seen["task"]) == (("Wipe", 1), "Wipe")  # the chosen one is always listed
    with pytest.raises(add_data.Problem, match='No task has "zebra"'):
        add_data.look(root, str(dataset), find="zebra")


@pytest.fixture
def many(dataset, hub, monkeypatch):
    """The same stand-in, as a collection: the dataset lies in ann/cups/ of owner/many, beside another one."""
    import huggingface_hub

    class Api:
        def dataset_info(self, name, revision=None, files_metadata=False):
            assert name == "owner/many"
            return SimpleNamespace(sha="c0ffee", siblings=[SimpleNamespace(rfilename=f"ann/cups/{r}", size=(dataset / r).stat().st_size)
                                                           for r in hub.rels] + [SimpleNamespace(rfilename=r, size=1) for r in ("README.md", "bob/hats/meta/info.json")])

    class Files:
        def open(self, path, **how):
            return open(dataset / path.removeprefix("datasets/owner/many@c0ffee/ann/cups/"), "rb")

    def download(name, rel, repo_type, revision, local_dir):
        hub.got.append(rel)
        note = local_dir / ".cache" / "huggingface" / "download" / f"{rel}.metadata"
        for p in (note, local_dir / rel):
            p.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(f"{revision}\netag\n0\n")
        shutil.copy(dataset / rel.removeprefix("ann/cups/"), local_dir / rel)
    monkeypatch.setattr(huggingface_hub, "HfApi", Api)
    monkeypatch.setattr(huggingface_hub, "HfFileSystem", Files)
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", download)
    return hub


def add_from(root, source, count):
    seen = add_data.look(root, source, count=count)
    folder, _, fetch, sizes = add_data.hub_metadata(root, seen["source"])
    return seen, add_data.add_dataset(root, folder, seen["camera"], seen["task"], count, fetch, sizes)[0]


def test_a_collection_lists_its_datasets_and_one_of_them_is_added(root, many):
    seen = add_data.look(root, "owner/many")
    assert seen == {"kind": "collection", "source": "owner/many", "datasets": ["owner/many/ann/cups", "owner/many/bob/hats"]}
    assert many.got == [] and not (root / "downloads").exists()
    with pytest.raises(learn.Refused, match="Choose one"):
        add_data.start(root, "scratch", "owner/many", "owner/many", "Stack the cups", CAMERA, 1)
    seen, found = add_from(root, "owner/many/ann/cups", 2)
    assert (seen["name"], seen["left"], len(found)) == ("many/ann__cups", 3, 2)
    for record in found.values():
        assert record.dataset == "many/ann__cups" and (root / record.file).exists()
    for again in ("owner/many/ann/cups", "many/ann__cups"):  # by either name, the rest can still come
        assert (add_data.look(root, again)["left"], add_data.look(root, again)["hub"]) == (1, True)
    assert add_data.look(root, "owner/many")["kind"] == "collection"
    with pytest.raises(add_data.Problem, match="owner/many/ann is not a LeRobot dataset"):
        add_data.look(root, "owner/many/ann")


def test_a_download_never_goes_into_the_users_own_folder(root, dataset, hub):
    (root / "downloads" / "owner").mkdir(parents=True)
    (root / "downloads" / "owner" / "cups").symlink_to(dataset)
    seen = add_data.look(root, "owner/cups")
    assert (seen["hub"], hub.got, hub.asked) == (False, [], [])
    (root / "downloads" / "owner" / "gone").symlink_to(dataset.parent / "nothing")
    with pytest.raises(add_data.Problem, match="There is no folder"):
        add_data.look(root, "owner/gone")
    assert hub.got == []


def test_no_room_for_the_download_is_said_before_any_file_comes(root, hub, monkeypatch):
    folder, _, fetch, sizes = add_data.hub_metadata(root, "owner/cups")
    hub.got.clear()
    monkeypatch.setattr(add_data.shutil, "disk_usage", lambda p: SimpleNamespace(free=10))
    with pytest.raises(add_data.Problem, match="Not enough space"):
        add_data.add_dataset(root, folder, CAMERA, "Stack the cups", 2, fetch, sizes)
    assert hub.got == []


def test_hub_errors_are_said_in_words(root, monkeypatch):
    import httpx
    import huggingface_hub
    from huggingface_hub import errors

    response = httpx.Response(404, request=httpx.Request("GET", "https://huggingface.co"))
    for err, says in ((errors.RepositoryNotFoundError("x", response=response), "no dataset o/x, or it is private"),
                      (errors.GatedRepoError("x", response=response), "accept its terms"),
                      (httpx.ConnectError("x"), "No answer from Hugging Face")):
        class Api:
            def dataset_info(self, *a, **k):
                raise err
        monkeypatch.setattr(huggingface_hub, "HfApi", Api)
        with pytest.raises(add_data.Problem, match=says):
            add_data.look(root, "o/x")
