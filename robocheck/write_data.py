"""Write a dataset's finished reviews into a new folder in the dataset's own layout: the Overview's "Write labelled dataset".

All reviewed tasks of the dataset go into one folder, exports/<owner>__<name>-labelled (numbered when there is one), made
and checked by lerobot.apply_labels. The dataset itself is never changed. Every data file must be there, since LeRobot
reads them all; those of a Hub dataset that are not downloaded yet are fetched first (the numbers, not the videos).
robocheck-labels.json in the folder says which episodes have reviewed labels and which were left out, and why.
"""
import json
import os
import shlex
import shutil
import signal
import sys
import tempfile
from pathlib import Path
from typing import Callable

from . import add_data, learn, lerobot, library, overview, tasks

NOTE = "robocheck-labels.json"
TASKS = "meta/tasks.parquet"


def folder_of(root: Path, task: tasks.TaskFile) -> Path:
    """The dataset's folder: what comes before the last videos/ in its episodes' files, as it may be called videos too."""
    record = library.read_record(root, task.episodes[0].video_id)
    return root / record.file.rsplit("/videos/", 1)[0]


def free_folder(root: Path, dataset: str) -> Path:
    base, n = f"{dataset.replace('/', '__')}-labelled", 1
    while (out := root / "exports" / (base if n == 1 else f"{base}-{n}")).exists():
        n += 1
    return out


def fetch_data(root: Path, name: str, folder: Path, say: Callable[[str, str], None]) -> None:
    """Every data file the dataset lists, and of a Hub dataset all its metadata, or a Problem."""
    info = add_data.read_info(folder)
    missing = sorted({rel for r in lerobot.episode_rows(folder) if not (folder / (rel := add_data.data_file(info, r))).exists()})
    source = add_data.source_of(root, name)
    hub = source != name or (add_data.from_hub(folder) and not folder.is_symlink())
    if not hub and missing:
        raise add_data.Problem(f"{len(missing)} data files of {name} are not in its folder, such as {missing[0]}. "
                               "Without them the new dataset would not load")
    if not hub or (not missing and (folder / TASKS).exists()):
        return
    with add_data.hub_errors(name):
        _, _, fetch, sizes = add_data.hub_metadata(root, source)
        meta = [rel for rel in sizes if rel.startswith("meta/") and not (folder / rel).exists()]
        missing += sorted(meta, key=lambda rel: rel == TASKS)  # last: once it is there, all of them are
        need, free = sum(sizes.get(rel, 0) for rel in missing), shutil.disk_usage(root).free
        if need >= free:
            raise add_data.Problem(f"Not enough space: LeRobot needs all of the dataset's numbers, {need / add_data.MB:.0f} MB, "
                                   f"and {free / add_data.MB:.0f} MB are free")
        with add_data.watched(fetch.base, need, lambda d: say("Downloading", d)):
            for rel in missing:
                fetch(rel)


def write(root: Path, key: str, say: Callable[[str, str], None] = lambda stage, detail: None) -> dict:
    """{out, episodes, left_out, loader}: the new folder, how many episodes have reviewed labels, why others have not."""
    first = tasks.load(root, key)
    mine = [t for t in tasks.load_all(root).values() if t.dataset == first.dataset]
    rows: dict[int, list[dict]] = {}
    left: list[str] = []
    for task in sorted(mine, key=lambda t: t.key != key):  # an episode reviewed on two cameras: the open task's review
        found, refused = overview.reviewed_labels(root, task)
        left += refused
        fresh = {r["episode_index"] for r in found} - set(rows)
        for r in found:
            if r["episode_index"] in fresh:
                rows.setdefault(r["episode_index"], []).append(r)
    if not rows:
        raise add_data.Problem("No finished review can be written yet" + (": " + "; ".join(left[:5]) if left else ""))
    folder = folder_of(root, first)
    fetch_data(root, first.dataset, folder, say)
    say("Writing", "")
    out = free_folder(root, first.dataset)
    with tempfile.TemporaryDirectory() as tmp:
        labels = Path(tmp) / "labels.parquet"
        lerobot.write_sidecar([r for e in sorted(rows) for r in rows[e]], labels, {"dataset": first.dataset})
        done = lerobot.apply_labels(folder, labels, out)
    (out / NOTE).write_text(json.dumps({"dataset": first.dataset, "revision": first.revision,
                                        "reviewed_episodes": sorted(rows), "left_out": left}, indent=1))
    return {"out": learn.relative(root, out), "episodes": len(rows), "left_out": left, "loader": done["loader"],
            "copy": f"cp -RL {shlex.quote(str(out.resolve()))} NEW_FOLDER"}


def start(root: Path, key: str) -> None:
    learn.spawn(root, key, "robocheck.write_data", root / tasks.MODELS / "write-data.log", [], kind="write")


def run(root: Path, key: str) -> None:
    now = {"status": "running", "kind": "write", "key": key, "pid": os.getpid(), "stage": "Writing", "detail": "",
           "log": learn.relative(root, root / tasks.MODELS / "write-data.log")}
    tell = lambda **new: learn.write_state(root, **{**now, **new})  # noqa: E731
    tell()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped"))
    try:
        done = write(root, key, lambda stage, detail: tell(stage=stage, detail=detail))
    except Exception as err:
        tell(status="failed", error=str(err) or type(err).__name__)
        raise
    tell(status="done", stage="", **done)


if __name__ == "__main__":  # started by start(), which passes the lock it holds
    with os.fdopen(int(sys.argv[3]), "a"):
        run(Path(sys.argv[1]), sys.argv[2])
