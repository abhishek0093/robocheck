"""New data from the app: say what is at a folder or a Hugging Face name (look), then add its episodes (add).

Three sources: a folder of .mp4 files, which becomes a LeRobot dataset of links (from_videos.py); a LeRobot v3 dataset on
this computer, linked into downloads/local/ when it lies outside the data folder; and a dataset on the Hub, of which only
the files the asked-for episodes need are downloaded. Nothing is copied. An episode already imported is left as it is.
Adding is the one background run (learn.spawn), so the page shows how far it is and can stop it. Stopped or failed, it
adds no episode; files that were downloaded stay, and the next try goes on from them.
"""
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable

from . import from_videos, learn, lerobot, library, tasks
from .models import EpisodeRecord

FIRST = 20  # episodes offered of a dataset that must be downloaded
MB = 1e6
NAME = r"[\w.-]+/[\w.-]+"
CONVERT = ("Copies that work can be made in a new folder with ffmpeg, one video at a time: "
           "ffmpeg -i IN.mov -r 30 -vf scale=1280:720 -c:v libx264 -pix_fmt yuv420p -an NEW/OUT.mp4")


class Problem(ValueError):
    """What is wrong with the given source, for the user."""


def is_name(text: str) -> bool:
    return re.fullmatch(NAME, text, re.ASCII) is not None and not {".", ".."} & set(text.split("/"))


# ---------------------------------------------------------------- what is there

def look(root: Path, source: str, camera: str | None = None, task: str | None = None, count: int | None = None) -> dict:
    """What a folder or a Hub name holds, and what adding it would do; a Problem says why it can't be used. Of the data
    folder, it writes only a Hub dataset's metadata, in downloads/. camera, task and count: the choices made so far."""
    source = source.strip()
    if not source:
        raise Problem("Type a folder or a dataset name")
    path = Path(source).expanduser()
    if not path.is_absolute() and is_name(source):
        kept = root / "downloads" / source
        if not os.path.lexists(kept) or (from_hub(kept) and not kept.is_symlink()):
            return look_hub(root, source, camera, task, count)
        path = kept  # made or linked here under this name: never a place to download into
    elif not path.is_absolute():
        raise Problem("Give the folder's full path, starting with / or ~, or a Hugging Face name like owner/dataset")
    if not path.is_dir():
        raise Problem(f"There is no folder at {path}")
    try:
        if (path / "meta" / "info.json").exists():
            return look_dataset(root, path, camera, task, count)
        return look_videos(root, path)
    except PermissionError as err:
        raise Problem(f"robocheck may not read {err.filename}") from err


def from_hub(folder: Path) -> bool:
    """Its files were downloaded with huggingface_hub, which leaves this mark."""
    return (folder / ".cache" / "huggingface").is_dir()


def look_videos(root: Path, folder: Path) -> dict:
    videos = from_videos.videos_in(folder)
    if not videos and any(p.suffix.lower() in (".mov", ".mkv", ".avi", ".webm") for p in folder.iterdir()):
        raise Problem(f"{folder} has videos, but robocheck reads .mp4 only. {CONVERT}")
    if not videos:
        raise Problem(f"{folder} has no .mp4 files and is not a LeRobot dataset (it has no meta/info.json)")
    try:
        width, height = from_videos.stream(videos[0])
    except subprocess.CalledProcessError as err:
        raise Problem(f"{videos[0].name} can't be read as a video") from err
    return {"kind": "videos", "source": str(folder), "videos": len(videos), "width": width, "height": height,
            "name": free_name(root, folder)}


def look_dataset(root: Path, folder: Path, camera: str | None, task: str | None, count: int | None) -> dict:
    folder = Path(os.path.abspath(folder))
    info = read_info(folder)
    there = lambda rel: (folder / rel).exists()  # noqa: E731
    found = choices(root, folder, dataset_name(root, folder), info, camera, task, there)
    labelled = lerobot.LABELS in info["features"] and any(
        starts for rel in found.pop("data") for starts in lerobot.subtask_starts(folder / rel).values())
    n = found["left"] if count is None else max(1, min(count, found["left"]))
    return {**found, "kind": "dataset", "hub": False, "source": str(folder), "labelled": labelled,
            "count": n, "need_mb": 0, "free_mb": None}


def look_hub(root: Path, name: str, camera: str | None, task: str | None, count: int | None) -> dict:
    with hub_errors(name):
        folder, info, _, sizes = hub_metadata(root, name)
    found = choices(root, folder, name, info, camera, task, lambda rel: rel in sizes)
    n = min(FIRST if count is None else max(1, count), found["left"])
    rows = to_add(root, folder, name, found["camera"], found["task"], n, lambda rel: rel in sizes, info)
    need = sum(sizes[rel] for rel in files_of(folder, info, rows, found["camera"]) if not (folder / rel).exists())
    found.pop("data")
    return {**found, "kind": "dataset", "hub": True, "source": name, "labelled": lerobot.LABELS in info["features"],
            "count": n, "need_mb": round(need / MB), "free_mb": int(shutil.disk_usage(root).free / MB)}


def read_info(folder: Path) -> dict:
    info = json.loads((folder / "meta" / "info.json").read_text())
    if not str(info.get("codebase_version", "")).startswith("v3"):
        raise Problem(f"This is a LeRobot {info.get('codebase_version')} dataset, and robocheck reads v3. "
                      "LeRobot can convert it: https://huggingface.co/docs/lerobot/lerobot-dataset-v3")
    old = [k for k in lerobot.LEGACY if k in info["features"]]
    if old and lerobot.LABELS not in info["features"]:
        raise Problem(f"This dataset keeps its step labels in an older column, {old[0]}, which robocheck can't read or replace")
    return info


def choices(root: Path, folder: Path, name: str, info: dict, camera: str | None, task: str | None,
            there: Callable[[str], bool]) -> dict:
    """The dataset's cameras and tasks, those chosen (the first camera, the task with most episodes, unless given), how
    many episodes are left to add, and the data files of what can be added."""
    cameras = [k for k, f in info["features"].items() if f.get("dtype") == "video"]
    if not cameras:
        raise Problem("This dataset has no videos")
    camera = camera if camera in cameras else cameras[0]
    rows = [r for r in lerobot.episode_rows(folder) if len(r["tasks"]) == 1 and usable(folder, info, r, camera, there)]
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["tasks"][0]] = counts.get(r["tasks"][0], 0) + 1
    if not counts:
        raise Problem(f"No episode of this dataset has its files here for the camera {camera} and exactly one task")
    listed = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    task = task if task in counts else listed[0][0]
    have = imported(root, name, task, camera)
    mine = [r for r in rows if r["tasks"][0] == task]
    return {"name": name, "cameras": cameras, "camera": camera, "tasks": listed, "task": task,
            "left": sum(r["episode_index"] not in have for r in mine), "imported": len(have),
            "data": sorted({data_file(info, r) for r in mine})[:1]}


def data_file(info: dict, row: dict) -> str:
    return info["data_path"].format(chunk_index=row["data/chunk_index"], file_index=row["data/file_index"])


def usable(folder: Path, info: dict, row: dict, camera: str, there: Callable[[str], bool]) -> bool:
    return (row.get(f"videos/{camera}/chunk_index") is not None and there(data_file(info, row))
            and there(lerobot.video_file(folder, info, row, camera).relative_to(folder).as_posix()))


def imported(root: Path, name: str, task: str, camera: str) -> set[int]:
    found = tasks.load(root, tasks.key(name, task, camera))
    return {e.episode_index for e in found.episodes} if found else set()


def to_add(root: Path, folder: Path, name: str, camera: str, task: str, count: int, there: Callable[[str], bool],
           info: dict) -> list[dict]:
    """The first count episodes of the task that are not imported yet."""
    have = imported(root, name, task, camera)
    rows = [r for r in lerobot.episode_rows(folder) if list(r["tasks"]) == [task] and r["episode_index"] not in have
            and usable(folder, info, r, camera, there)]
    return sorted(rows, key=lambda r: r["episode_index"])[:count]


def files_of(folder: Path, info: dict, rows: list[dict], camera: str) -> list[str]:
    return sorted({data_file(info, r) for r in rows}
                  | {lerobot.video_file(folder, info, r, camera).relative_to(folder).as_posix() for r in rows})


# ---------------------------------------------------------------- names in downloads/

def slug(folder: Path) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", folder.name).strip("-.") or "data"


def free_name(root: Path, folder: Path) -> str:
    """local/<the folder's name>, numbered when that is taken."""
    n, name = 1, f"local/{slug(folder)}"
    while os.path.lexists(root / "downloads" / name):
        n += 1
        name = f"local/{slug(folder)}-{n}"
    return name


def dataset_name(root: Path, folder: Path) -> str:
    """The owner/name a dataset folder has here: that of its place in downloads/, else of the link in downloads/local/
    that leads to it, or will. So two datasets never share a name."""
    if folder.parent.parent == Path(os.path.abspath(root / "downloads")):
        return "/".join(folder.parts[-2:])
    for link in sorted((root / "downloads" / "local").glob("*")):
        if link.is_symlink() and link.resolve() == folder.resolve():
            return f"local/{link.name}"
    return free_name(root, folder)


def linked(root: Path, folder: Path) -> Path:
    """The dataset's place in the data folder: itself, or a link made for it."""
    place = Path(os.path.abspath(root / "downloads")) / dataset_name(root, folder)
    if not os.path.lexists(place):
        place.parent.mkdir(parents=True, exist_ok=True)
        place.symlink_to(folder.resolve())
    return place


# ---------------------------------------------------------------- the Hub

@contextlib.contextmanager
def hub_errors(name: str):
    import httpx
    from huggingface_hub import errors

    try:
        yield
    except errors.GatedRepoError as err:
        raise Problem(f"{name} asks you to accept its terms on Hugging Face first, then sign in with: hf auth login") from err
    except errors.RepositoryNotFoundError as err:
        raise Problem(f"Hugging Face has no dataset {name}, or it is private. For a private one, sign in with: hf auth login") from err
    except (errors.HfHubHTTPError, errors.LocalEntryNotFoundError, httpx.HTTPError, ConnectionError) as err:
        raise Problem(f"No answer from Hugging Face ({type(err).__name__}). Check the network, then try again") from err


def hub_metadata(root: Path, name: str) -> tuple[Path, dict, Callable[[str], Path], dict[str, int]]:
    """The Hub dataset's folder here with its metadata fetched, its info, how to fetch a file, and every file's size. A
    folder that already holds files of the dataset stays on their commit, which huggingface_hub notes beside them."""
    from huggingface_hub import HfApi

    folder = root / "downloads" / name
    noted = folder / ".cache" / "huggingface" / "download" / "meta" / "info.json.metadata"
    revision = noted.read_text().split()[0] if noted.exists() else "main"
    about = HfApi().dataset_info(name, revision=revision, files_metadata=True)
    sizes = {f.rfilename: f.size or 0 for f in about.siblings}
    if "meta/info.json" not in sizes:
        raise Problem(f"{name} is not a LeRobot dataset (it has no meta/info.json)")
    fetch, _ = lerobot.hub_source(name, about.sha, folder)
    return folder, read_info(folder), Fetch(fetch, about.sha), sizes


class Fetch:
    """Fetch a file of one commit of a Hub dataset."""
    def __init__(self, get: Callable[[str], Path], sha: str):
        self.get, self.sha = get, sha

    def __call__(self, rel: str) -> Path:
        return self.get(rel)


@contextlib.contextmanager
def watched(folder: Path, need: int, tell: Callable[[str], None]):
    """Say every second how much of a download is here: finished files count when they appear, the one on its way by the
    part file huggingface_hub writes."""
    done, before = threading.Event(), size_of(folder)

    def watch():
        while not done.wait(1):
            got = min(need, max(0, size_of(folder) - before))
            tell(f"{got / MB:.0f} of {need / MB:.0f} MB")
    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()


def size_of(folder: Path) -> int:
    total = 0
    for p in folder.rglob("*"):
        with contextlib.suppress(FileNotFoundError):  # renamed when it is finished
            total += p.stat().st_size if p.is_file() else 0
    return total


# ---------------------------------------------------------------- adding

def import_episode(root: Path, vid: str, record, starts: list, revision: str) -> tuple[int, bool]:
    """Set one labelled episode up for review. Returns how many labels could not be shown, and whether a saved review
    kept its predictions/ file as it was."""
    subtasks, notes = lerobot.spans_from_starts(starts, record.fps, record.num_frames)
    pred = lerobot.episode_prediction(vid, record, subtasks, lerobot.SOURCE, revision).model_dump_json(indent=1)
    tasks.write_atomic(root / library.EPISODES / f"{vid}.json", record.model_dump_json(indent=1, exclude_none=True))
    tasks.write_atomic(root / "imports" / f"{vid}.{lerobot.SOURCE}.json", pred)
    skipped = root / "imports" / f"{vid}.{lerobot.SOURCE}.skipped.json"
    if notes:
        tasks.write_atomic(skipped, json.dumps(notes, indent=1))
    elif skipped.exists():
        skipped.unlink()
    reviewed = (root / "reviews" / f"{vid}.json").exists()
    if not reviewed:  # never replace the file a saved review was made from
        tasks.write_atomic(root / "predictions" / f"{vid}.{lerobot.SOURCE}.json", pred)
    return sum(not n["kept"] for n in notes), reviewed


def register(root: Path, found: dict[str, EpisodeRecord], revision: str | None = None,
             starts: dict[str, list[tuple[str, float]]] | None = None, labels_by: tasks.LabelsBy | None = None) -> None:
    """Checked episodes of one task, ready to review: their records, the dataset's own labels where it has some, and their
    place in the task's file, written last. An episode already here is never pointed at other video."""
    for vid, record in found.items():
        path = root / library.EPISODES / f"{vid}.json"
        old = library.read_record(root, vid) if path.exists() else record
        if (old.file, old.start_frame, old.num_frames) != (record.file, record.start_frame, record.num_frames):
            raise Problem(f"episode {record.episode_index} is already here as {old.file}, frame {old.start_frame} on, "
                          f"not {record.file}, frame {record.start_frame} on; nothing was added")
    for vid, record in found.items():
        if starts and starts.get(vid):
            import_episode(root, vid, record, starts[vid], revision or "local")
        else:
            tasks.write_atomic(root / library.EPISODES / f"{vid}.json", record.model_dump_json(indent=1, exclude_none=True))
    first = next(iter(found.values()))
    tasks.add(root, first.dataset, first.task, first.camera, {r.episode_index: vid for vid, r in found.items()},
              labels_by, revision)


def add_videos(root: Path, folder: Path, name: str, task: str) -> dict[str, EpisodeRecord]:
    """The folder's videos as the new dataset downloads/<name>, all of them or none; a ValueError names every file that
    does not fit."""
    if not is_name(name):
        raise Problem(f"name the new dataset like me/cups, not {name!r}")
    out = root / "downloads" / name
    try:
        from_videos.make_dataset(folder, " ".join(task.split()), out)
    except ValueError as err:
        raise Problem(f"{err}\n{CONVERT}" if "problems; nothing written" in str(err) else str(err)) from err
    try:
        found, problems, _ = lerobot.records(root, out, from_videos.CAMERA)
        if problems:
            raise Problem("; ".join(problems))
        register(root, found)
    except BaseException:  # Stop too
        shutil.rmtree(out)  # only links and metadata, made just now
        raise
    return found


def add_dataset(root: Path, folder: Path, camera: str, task: str, count: int, fetch: Callable[[str], Path] | None = None,
                sizes: dict[str, int] | None = None, tell: Callable[[str, str], None] = lambda stage, detail: None,
                labels_by: tasks.LabelsBy | None = None) -> tuple[dict[str, EpisodeRecord], list[str]]:
    """The task's first count episodes that are not here yet, and a line for each that can't be reviewed."""
    info = read_info(folder)
    if fetch is None:
        folder = linked(root, folder)
        there, name = (lambda rel: (folder / rel).exists()), dataset_name(root, folder)
    else:
        there, name = (lambda rel: rel in sizes), "/".join(folder.parts[-2:])
    rows = to_add(root, folder, name, camera, task, count, there, info)
    if fetch is not None:
        missing = [rel for rel in files_of(folder, info, rows, camera) if not (folder / rel).exists()]
        need, free = sum(sizes[rel] for rel in missing), shutil.disk_usage(root).free
        if need >= free:
            raise Problem(f"Not enough space: {need / MB:.0f} MB to download, {free / MB:.0f} MB free")
        with hub_errors(name), watched(folder, need, lambda detail: tell("Downloading", detail)):
            for rel in missing:
                fetch(rel)
    folder, name = lerobot.checked_dataset(root, folder, info, camera)
    found, refused, checked, starts, labels = {}, [], {}, {}, {}
    for i, row in enumerate(rows, 1):
        tell("Checking episodes", f"{i} of {len(rows)}")
        data = data_file(info, row)
        if data not in labels:
            labels[data] = lerobot.subtask_starts(folder / data) if lerobot.LABELS in info["features"] else {}
        try:
            record = lerobot.episode_record(root, folder, name, info, row, camera, checked)
        except ValueError as err:
            refused.append(f"episode {row['episode_index']}: {err}")
            continue
        vid = lerobot.video_id(name, row["episode_index"], camera)
        found[vid], starts[vid] = record, labels[data].get(row["episode_index"], [])
    if not found:
        raise Problem("Nothing was added. " + ("; ".join(refused[:5]) or "You already have these episodes"))
    register(root, found, fetch.sha if isinstance(fetch, Fetch) else "local", starts, labels_by)
    return found, refused


# ---------------------------------------------------------------- the background run

def start(root: Path, how: str, source: str, name: str, task: str, camera: str | None, count: int | None,
          labels_by: tasks.LabelsBy | None = None) -> None:
    """Add in a process of its own. how: "check" the dataset's labels, or label from "scratch"; it only says where the
    page goes afterwards. labels_by: who wrote the dataset's labels."""
    if not task.strip():
        raise learn.Refused("Say what the robot does")
    try:
        seen = look(root, source, camera, task, count)
    except (ValueError, OSError) as err:
        raise learn.Refused(str(err)) from err
    if seen["kind"] == "dataset" and (seen["task"], seen["camera"]) != (task, camera):
        raise learn.Refused("That task or camera is not in this dataset; press Check again")
    if seen["kind"] == "videos":
        if not is_name(name):
            raise learn.Refused("Name the new dataset like me/cups: letters, digits, - and _ around one slash")
        if os.path.lexists(root / "downloads" / name):
            raise learn.Refused(f"There is already a dataset called {name} here; choose another name")
        seen |= {"name": name, "task": " ".join(task.split()), "camera": from_videos.CAMERA}
    elif not seen["left"]:
        raise learn.Refused("You already have all of these episodes")
    key = tasks.key(seen["name"], seen["task"], seen["camera"])
    learn.spawn(root, key, "robocheck.add_data", root / tasks.MODELS / "add-data.log",
                [json.dumps({k: seen.get(k) for k in ("kind", "hub", "source", "name", "task", "camera", "count")} 
                            | {"how": how, "labels_by": labels_by})],
                kind="add")


def run(root: Path, key: str, what: dict) -> None:
    log = learn.relative(root, root / tasks.MODELS / "add-data.log")
    now = {"status": "running", "kind": "add", "key": key, "how": what["how"], "name": what["name"], "pid": os.getpid(),
           "log": log, "stage": "Reading the videos", "detail": ""}
    tell = lambda **new: learn.write_state(root, **{**now, **new})  # noqa: E731
    say = lambda stage, detail: tell(stage=stage, detail=detail)  # noqa: E731
    tell()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped"))  # Stop: what is half made is cleaned up on the way out
    refused: list[str] = []
    try:
        if what["kind"] == "videos":
            found = add_videos(root, Path(what["source"]), what["name"], what["task"])
        elif what["hub"]:
            say("Downloading", "")
            with hub_errors(what["name"]):
                folder, _, fetch, sizes = hub_metadata(root, what["name"])
            found, refused = add_dataset(root, folder, what["camera"], what["task"], what["count"], fetch, sizes, say,
                                         what["labels_by"])
        else:
            found, refused = add_dataset(root, Path(what["source"]), what["camera"], what["task"], what["count"], tell=say,
                                         labels_by=what["labels_by"])
    except Exception as err:
        tell(status="failed", error=str(err) or type(err).__name__)
        raise
    tell(status="done", stage="", added=len(found), refused=refused, first=min(found, key=lambda v: found[v].episode_index))


if __name__ == "__main__":  # started by start(), which passes the lock it holds
    with os.fdopen(int(sys.argv[3]), "a"):
        run(Path(sys.argv[1]), sys.argv[2], json.loads(sys.argv[4]))
