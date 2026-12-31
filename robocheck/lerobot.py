"""LeRobot v3 datasets: episode records that point into the dataset's packed video files, read in place, labels given
in seconds turned into prediction files, and a seeded sample of a dataset's labelled episodes (import-labels).

A v3 dataset packs many episodes into each video file. meta/episodes/*/*.parquet gives each episode's task, length and,
per camera, its file and start time; meta/info.json gives the fps and the file name patterns. Subtask labels live in
the data files' language_persistent column: a list of rows broadcast to every frame of the episode, where a row of style
"subtask" is active from its timestamp (seconds) until the next subtask row (LeRobot docs, language_and_recipes). The
older subtask_index column is legacy (LeRobot's annotation writer drops it) and is not read.
"""
import importlib.metadata
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

from .models import EpisodeRecord, Outcome, PredictedSegment, PredictionFile
from .video import check_episode


def video_id(dataset: str, episode_index: int, camera: str) -> str:
    """A file-safe id: "armnet__armnetbench_v01__ep000012__top" for owner/name, episode 12, observation.images.top."""
    raw = f"{dataset.replace('/', '__')}__ep{episode_index:06d}__{camera.rsplit('.', 1)[-1]}"
    return re.sub(r"[^A-Za-z0-9._-]", "-", raw)


KEPT_ROWS = Path(".cache/robocheck/episodes.parquet")  # in a Hub dataset's folder: its rows, read without the statistics


def row_columns(names: list[str]) -> list[str]:
    """The columns of meta/episodes robocheck uses: all but each episode's statistics, which are most of a big dataset's
    700 MB."""
    return [c for c in names if not c.startswith("stats/")]


def episode_rows(dataset_dir: Path) -> list[dict]:
    import pyarrow.parquet as pq

    if (dataset_dir / KEPT_ROWS).exists():
        return pq.read_table(dataset_dir / KEPT_ROWS).to_pylist()
    files = sorted((dataset_dir / "meta" / "episodes").glob("chunk-*/file-*.parquet"))
    if not files:
        raise ValueError(f"no meta/episodes/chunk-*/file-*.parquet in {dataset_dir}; is it a LeRobot v3 dataset?")
    return [row for f in files for row in pq.read_table(f, columns=row_columns(pq.read_schema(f).names)).to_pylist()]


def checked_dataset(root: Path, dataset_dir: Path, info: dict, camera: str) -> tuple[Path, str]:
    """The dataset folder's full path and its owner/name, after checking it is a v3 dataset inside the data folder with
    this camera. A link inside the data folder counts as inside and keeps its own name, wherever it leads."""
    if not str(info.get("codebase_version", "")).startswith("v3"):
        raise ValueError(f"{dataset_dir.name} is LeRobot {info.get('codebase_version')}; robocheck reads v3 datasets")
    if info.get("features", {}).get(camera, {}).get("dtype") != "video":
        cameras = [k for k, v in info.get("features", {}).items() if v.get("dtype") == "video"]
        raise ValueError(f"{camera} is not a video key of {dataset_dir.name}; it has {', '.join(cameras)}")
    given, base = Path(os.path.abspath(dataset_dir)), Path(os.path.abspath(root))
    dataset_dir = root.resolve() / given.relative_to(base) if given.is_relative_to(base) else dataset_dir.resolve()
    if not dataset_dir.is_relative_to(root.resolve()):
        raise ValueError(f"{dataset_dir} is outside the data folder {root}; download it inside (a symlink works)")
    return dataset_dir, "/".join(dataset_dir.parts[-2:])


def video_file(dataset_dir: Path, info: dict, row: dict, camera: str) -> Path:
    col = f"videos/{camera}/"
    return dataset_dir / info["video_path"].format(
        video_key=camera, chunk_index=row[col + "chunk_index"], file_index=row[col + "file_index"])


def episode_record(root: Path, dataset_dir: Path, name: str, info: dict, row: dict, camera: str,
                   checked: dict) -> EpisodeRecord:
    """One episode's record after checking it can be reviewed (one task, a start on a frame, its frames in the file);
    a ValueError says why not. The video file must be there."""
    index, fps, col = row["episode_index"], info["fps"], f"videos/{camera}/"
    if len(row["tasks"]) != 1:
        raise ValueError(f"lists {len(row['tasks'])} tasks {row['tasks']}; robocheck reviews one task per episode")
    start = row[col + "from_timestamp"] * fps
    if abs(start - round(start)) > 1e-3:
        raise ValueError(f"starts at {row[col + 'from_timestamp']} s, between two frames")
    record = EpisodeRecord(file=os.path.relpath(video_file(dataset_dir, info, row, camera), root.resolve()),
                           start_frame=round(start), num_frames=row["length"], fps=fps, task=row["tasks"][0],
                           dataset=name, episode_index=index, camera=camera)
    check_episode(root, record, checked)
    return record


def records(root: Path, dataset_dir: Path, camera: str, episodes: set[int] | None = None
            ) -> tuple[dict[str, EpisodeRecord], list[str], int]:
    """Checked records for the dataset's episodes whose video file is downloaded, as {video_id: record}; the problems,
    one line per episode that can't be reviewed; and how many episodes were left out because their file is missing.
    Each file's timing is checked once (video.check_timing), so an episode is never shown with the wrong frames."""
    info = json.loads((dataset_dir / "meta" / "info.json").read_text())
    dataset_dir, name = checked_dataset(root, dataset_dir, info, camera)
    out, problems, missing, checked = {}, [], 0, {}
    for row in episode_rows(dataset_dir):
        index = row["episode_index"]
        if episodes is not None and index not in episodes:
            continue
        if not video_file(dataset_dir, info, row, camera).exists():
            missing += 1
            continue
        try:
            out[video_id(name, index, camera)] = episode_record(root, dataset_dir, name, info, row, camera, checked)
        except ValueError as err:
            problems.append(f"episode {index}: {err}")
    return out, problems, missing


def segments_from_seconds(rows: list[tuple[str, float, float, Outcome | None]], fps: float, num_frames: int
                          ) -> tuple[list[PredictedSegment], list[dict]]:
    """Labels given as (text, start s, end s, outcome) -> subtask segments, and a note for each label that could not
    be shown as given (R10): start = round(start x fps), end = round(end x fps), half-open. A span running outside the
    episode is clipped to it and kept ("outside episode", kept true); one with no frames left inside it ("outside
    episode") or that rounds to no frames ("shorter than a frame") can't be shown, so it is noted with kept false."""
    out, notes = [], []
    for text, start_s, end_s, outcome in rows:
        raw_start, raw_end = round(start_s * fps), round(end_s * fps)
        start, end = max(0, raw_start), min(num_frames, raw_end)
        note = {"text": text, "start_s": start_s, "end_s": end_s}
        if end <= start:
            outside = raw_start >= num_frames or (raw_start < 0 and raw_end <= 0)
            notes.append({**note, "reason": "outside episode" if outside else "shorter than a frame", "kept": False})
            continue
        if (start, end) != (raw_start, raw_end):
            notes.append({**note, "reason": "outside episode", "kept": True})
        out.append(PredictedSegment(level="subtask", start_frame=start, end_frame=end, text=text, outcome=outcome))
    return out, notes


def episode_prediction(video_id: str, record: EpisodeRecord, subtasks: list[PredictedSegment], model: str,
                       version: str) -> PredictionFile:
    """One locked episode (the whole record, named by its task, design D11) with the subtasks inside."""
    episode = PredictedSegment(level="episode", start_frame=0, end_frame=record.num_frames,
                               text=record.task or "Episode")
    return PredictionFile(video_id=video_id, model=model, version=version, segments=[episode, *subtasks])


# ---------------------------------------------------------------- import-labels: a seeded sample of labelled episodes

LABELS = "language_persistent"  # the data column with the subtask rows
LEGACY = ("subtask_index", "subtask_annotation")  # older label columns, not read
SOURCE = "dataset"  # predictions/<video_id>.dataset.json: the labels as the dataset gives them


def label_layout(info: dict, name: str) -> str | None:
    """Check the dataset keeps subtask labels where robocheck reads them, by column (never by version: HIW-500 says v3.0
    and uses language_persistent). Returns a note when it also has the legacy subtask_index, which is not read."""
    features = info.get("features", {})
    if LABELS in features:
        return "it also has a subtask_index column (legacy); reading language_persistent" if (
            "subtask_index" in features) else None
    legacy = [k for k in LEGACY if k in features]
    if legacy:
        raise ValueError(f"{name} keeps its labels in {legacy[0]}, which robocheck does not read; it reads the "
                         f"{LABELS} column (LeRobot's current layout)")
    raise ValueError(f"{name} has no {LABELS} column, so it has no subtask labels to import")


def subtask_starts(data_file: Path) -> dict[int, list[tuple[str, float]]]:
    """Each episode in a data file -> its subtask rows as (text, start s), sorted by start (the list's order carries no
    meaning); [] for an episode with none. Reads only three columns, and the label list from one frame per episode,
    since LeRobot repeats it on every frame."""
    import pyarrow.parquet as pq

    keys = pq.read_table(data_file, columns=["episode_index", "frame_index"])
    first: dict[int, tuple[int, int]] = {}
    for i, (episode, frame) in enumerate(zip(keys["episode_index"].to_pylist(), keys["frame_index"].to_pylist())):
        if episode not in first or frame < first[episode][1]:
            first[episode] = (i, frame)
    lists = pq.read_table(data_file, columns=[LABELS])[LABELS].take([i for i, _ in first.values()]).to_pylist()
    return {episode: sorted(((r.get("content") or "", float(r["timestamp"])) for r in (rows or [])
                             if r.get("style") == "subtask"), key=lambda r: r[1])
            for episode, rows in zip(first, lists)}


def spans_from_starts(starts: list[tuple[str, float]], fps: float, num_frames: int
                      ) -> tuple[list[PredictedSegment], list[dict]]:
    """Subtask rows given by start time -> segments: each ends where the next one starts, the last at the episode's end
    (two rows with the same start leave the first with no frames, so it is noted, not shown)."""
    ends = [t for _, t in starts[1:]] + [num_frames / fps]
    return segments_from_seconds([(text, t, end, None) for (text, t), end in zip(starts, ends)], fps, num_frames)


def sample_labelled(root: Path, dataset_dir: Path, info: dict, fetch: Callable[[str], Path], camera: str, size: int,
                    seed: int) -> tuple[list[tuple[str, EpisodeRecord, list[tuple[str, float]]]], dict]:
    """Draw up to `size` reviewable episodes with subtask labels, uniformly: walk a seeded permutation of every episode,
    fetching each candidate's data file, skip episodes with no labels (counted as coverage) and refused ones (with the
    reason), and stop at `size`. The same seed and dataset revision give the same sample. Returns the sample as
    (video_id, record, subtask starts) and the walk record for imports/<dataset>.sample.json, with coverage counted over
    every episode in the data files fetched."""
    dataset_dir, name = checked_dataset(root, dataset_dir, info, camera)
    rows = {row["episode_index"]: row for row in episode_rows(dataset_dir)}
    order = sorted(rows)
    random.Random(seed).shuffle(order)
    labels: dict[str, dict[int, list]] = {}  # data file -> episode -> starts
    walk, sample, checked = [], [], {}
    for index in order:
        if len(sample) == size:
            break
        row = rows[index]
        data = info["data_path"].format(chunk_index=row["data/chunk_index"], file_index=row["data/file_index"])
        if data not in labels:
            labels[data] = subtask_starts(fetch(data))
        starts = labels[data].get(index, [])
        if not starts:
            walk.append({"episode": index, "result": "no labels"})
            continue
        fetch(video_file(dataset_dir, info, row, camera).relative_to(dataset_dir).as_posix())
        try:
            record = episode_record(root, dataset_dir, name, info, row, camera, checked)
        except ValueError as err:
            walk.append({"episode": index, "result": "refused", "reason": str(err)})
            continue
        walk.append({"episode": index, "result": "sampled"})
        sample.append((video_id(name, index, camera), record, starts))
    in_files = [starts for by_episode in labels.values() for starts in by_episode.values()]
    coverage = {"episodes": len(in_files), "unlabelled": sum(not s for s in in_files), "data_files": sorted(labels)}
    return sample, {"dataset": name, "camera": camera, "layout": LABELS, "seed": seed, "size": size,
                    "codebase_version": info.get("codebase_version"), "walk": walk, "coverage": coverage}


def task_sample(root: Path, dataset_dir: Path, info: dict, fetch: Callable[[str], Path], camera: str, task: str,
                episodes: list[int] | None, size: int, unlabelled: int, seed: int, skip: set[int] = frozenset()
                ) -> tuple[list[tuple[str, EpisodeRecord, list[tuple[str, float]]]], list[str]]:
    """Episodes of one task to review: exactly `episodes` if given, else a seeded draw of `size` with subtask labels and
    `unlabelled` without, leaving out `skip` (those imported before). Returns them as (video_id, record, subtask starts)
    and a line per drawn episode that can't be reviewed; a chosen one that can't be is a ValueError."""
    dataset_dir, name = checked_dataset(root, dataset_dir, info, camera)
    rows = {row["episode_index"]: row for row in episode_rows(dataset_dir) if list(row["tasks"]) == [task]}
    if not rows:
        found = sorted({t for row in episode_rows(dataset_dir) for t in row["tasks"]})
        raise ValueError(f"no episode of {name} has the task {task!r}; it has:\n" + "\n".join(f"  {t}" for t in found))
    if episodes is not None and (wrong := sorted(set(episodes) - set(rows))):
        raise ValueError(f"episodes {wrong} are not episodes of the task {task!r} in {name}")
    order = sorted(set(episodes)) if episodes is not None else sorted(set(rows) - skip)
    if episodes is None:
        random.Random(seed).shuffle(order)
    labels: dict[str, dict[int, list]] = {}  # data file -> episode -> starts
    out, refused, checked, left = [], [], {}, {True: size, False: unlabelled}
    for index in order:
        if episodes is None and not any(left.values()):
            break
        row = rows[index]
        data = info["data_path"].format(chunk_index=row["data/chunk_index"], file_index=row["data/file_index"])
        if data not in labels:
            labels[data] = subtask_starts(fetch(data))
        starts = labels[data].get(index, [])
        if episodes is None and not left[bool(starts)]:
            continue
        fetch(video_file(dataset_dir, info, row, camera).relative_to(dataset_dir).as_posix())
        try:
            record = episode_record(root, dataset_dir, name, info, row, camera, checked)
        except ValueError as err:
            if episodes is not None:
                raise ValueError(f"episode {index}: {err}") from err
            refused.append(f"episode {index}: {err}")
            continue
        left[bool(starts)] -= 1
        out.append((video_id(name, index, camera), record, starts))
    return out, refused


def hub_source(repo_id: str, revision: str, local_dir: Path) -> tuple[Callable[[str], Path], str]:
    """Fetch files of a Hub dataset at one commit into local_dir (each file once; a re-run reuses what is there), and
    that commit's sha, so the sample can be drawn again exactly."""
    from huggingface_hub import HfApi, hf_hub_download

    sha = HfApi().dataset_info(repo_id, revision=revision).sha
    for rel in HfApi().list_repo_files(repo_id, repo_type="dataset", revision=sha):
        if rel == "meta/info.json" or rel.startswith("meta/episodes/"):
            hf_hub_download(repo_id, rel, repo_type="dataset", revision=sha, local_dir=local_dir)
    return (lambda rel: Path(hf_hub_download(repo_id, rel, repo_type="dataset", revision=sha, local_dir=local_dir)),
            sha)


def local_source(dataset_dir: Path) -> Callable[[str], Path]:
    """Files of a dataset already downloaded; a missing one stops the import, naming it, so the draw never skips it."""
    def fetch(rel: str) -> Path:
        path = dataset_dir / rel
        if not path.exists():
            raise FileNotFoundError(f"{rel} is not downloaded in {dataset_dir}; download it, or import from the Hub id")
        return path
    return fetch


# Write-back (eng D13): the reviewed labels as a sidecar parquet (D9), and into a new folder in the dataset's own
# layout. Frames are each episode's own 0-based frame_index, half-open (C12).

def write_sidecar(rows: list[dict], path: Path, about: dict[str, str]) -> None:
    """rows (audit.sidecar_rows) -> a parquet with episode_index, start_frame, end_frame, text, source and error_type
    (a list), and about (dataset, revision, robocheck commit) in its metadata as robocheck.<key>."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    schema = pa.schema([("episode_index", pa.int64()), ("start_frame", pa.int64()), ("end_frame", pa.int64()),
                        ("text", pa.string()), ("source", pa.string()), ("error_type", pa.list_(pa.string()))],
                       metadata={f"robocheck.{k}": v for k, v in about.items()})
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), tmp)
    tmp.replace(path)


def label_stats(dataset_dir: Path) -> list[str]:
    """Where the dataset keeps statistics of its label column (meta/stats.json, meta/episodes), which a rewrite would
    leave stale (C13)."""
    import pyarrow.parquet as pq

    stats = dataset_dir / "meta" / "stats.json"
    found = ["meta/stats.json"] if stats.exists() and LABELS in json.loads(stats.read_text()) else []
    for f in sorted((dataset_dir / "meta" / "episodes").rglob("*.parquet")):
        if any(c.startswith(f"stats/{LABELS}/") for c in pq.read_schema(f).names):
            found.append(str(f.relative_to(dataset_dir)))
            break
    return found


def episode_frames(data_file: Path) -> dict[int, int]:
    """Each episode in a data file -> its number of frames (rows)."""
    import pyarrow.parquet as pq

    episodes = pq.read_table(data_file, columns=["episode_index"])["episode_index"].to_pylist()
    counts: dict[int, int] = {}
    for e in episodes:
        counts[e] = counts.get(e, 0) + 1
    return counts


def gaps(spans: list[tuple[int, int, str]], num_frames: int) -> list[str]:
    """Why spans (start, end, text, in time order) can't be written as language_persistent subtask rows, each of which
    lasts until the next one starts: a span not ending where the next starts, or the last not ending at the episode's
    end. A start after frame 0 is fine (no subtask before it)."""
    out = [f"f{a[1]}-f{b[0]} between \"{a[2]}\" and \"{b[2]}\" has no subtask" for a, b in zip(spans, spans[1:])
           if a[1] != b[0]]
    last = spans[-1][1]
    if last > num_frames:
        out.append(f"the labels run to f{last}, past the episode's {num_frames} frames")
    elif last < num_frames:
        out.append(f"f{last}-f{num_frames} after \"{spans[-1][2]}\" has no subtask")
    return out


NEW_ROW = {"role": "assistant", "content": "", "style": "subtask", "timestamp": 0.0, "camera": None, "tool_calls": None}


def relabelled(old: list[dict], spans: list[tuple[int, int, str]], fps: float) -> list[dict]:
    """An episode's language_persistent list with its subtask rows replaced by spans, in time order, where the first
    subtask row was; plan, memory and other rows stay as they were. A label the review kept as the dataset gave it
    keeps its original timestamp; a changed one starts at start_frame / fps. role, camera and tool_calls are copied
    from the dataset's own first subtask row; an episode with none gets LeRobot's (NEW_ROW), after its other rows."""
    given = [r for r in old if r.get("style") == "subtask"]
    if not given:
        return old + [{**NEW_ROW, "content": text, "timestamp": start / fps} for start, _, text in spans]
    kept = {(r["content"], round(r["timestamp"] * fps)): r["timestamp"] for r in given}
    new = [{**given[0], "content": text, "timestamp": kept.get((text, start), start / fps)} for start, _, text in spans]
    at = old.index(given[0])
    rest = [r for r in old if r.get("style") != "subtask"]
    before = sum(1 for r in old[:at] if r.get("style") != "subtask")
    return rest[:before] + new + rest[before:]


def with_label_column(table):
    """The data file's table, with a language_persistent column of empty lists (LeRobot's types) if it has none."""
    import pyarrow as pa

    if LABELS in table.column_names:
        return table
    row = pa.struct([pa.field("role", pa.string(), nullable=False), ("content", pa.string()), ("style", pa.string()),
                     pa.field("timestamp", pa.float32(), nullable=False), ("camera", pa.string()),
                     ("tool_calls", pa.list_(pa.string()))])
    # Metadata a library left about the columns (pandas, datasets) no longer describes them.
    return table.append_column(LABELS, pa.array([[]] * len(table), pa.list_(row))).replace_schema_metadata(None)


def apply_labels(dataset_dir: Path, sidecar: Path, out: Path) -> dict:
    """Write the sidecar's labels into out, a new folder in the dataset's own layout: each data file holding a listed
    episode is rewritten with that episode's new list on every frame (C13), keeping its row groups; everything else
    (meta/, videos/, the other data files) is a symlink to dataset_dir, never a copy. A dataset with no label column
    gets one: then every data file is rewritten, with empty lists for episodes not listed, as LeRobot needs the same
    columns in all of them, and meta/info.json names the new column. Raises ValueError, writing nothing, if the dataset
    keeps its labels elsewhere or keeps statistics of them, a listed episode is not in its data files, or an episode's
    labels leave a span the layout can't hold.
    The folder is built beside out under an unfinished name and gets its own only when every check passes (check_copy,
    then LeRobot's loader if it is installed), so a failed or interrupted run never looks finished; the next one
    replaces what it left."""
    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq

    info = json.loads((dataset_dir / "meta" / "info.json").read_text())
    adding = not {LABELS, *LEGACY} & set(info.get("features", {}))
    if not adding:
        label_layout(info, dataset_dir.name)
    if stats := label_stats(dataset_dir):
        raise ValueError(f"{dataset_dir.name} keeps statistics of {LABELS} ({', '.join(stats)}), which robocheck can't "
                         "recompute; nothing written")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out} is not empty; give a new folder")
    spans: dict[int, list[tuple[int, int, str]]] = {}
    for r in pq.read_table(sidecar).to_pylist():
        spans.setdefault(r["episode_index"], []).append((r["start_frame"], r["end_frame"], r["text"]))
    files, frames = {}, {}
    for f in sorted((dataset_dir / "data").rglob("*.parquet")):
        listed = {e: n for e, n in episode_frames(f).items() if e in spans}
        if listed or adding:
            files[f] = sorted(listed)
            frames.update(listed)
    problems = [f"episode {e} is not in {dataset_dir.name}/data; download it first"
                for e in sorted(set(spans) - set(frames))]
    problems += [f"episode {e}: {why}" for e in sorted(frames) for why in gaps(sorted(spans[e]), frames[e])]
    if problems:
        raise ValueError(f"{len(problems)} problems; nothing written:\n" + "\n".join(f"  {p}" for p in problems))

    final, out = out, out.with_name(f".{out.name}.unfinished")
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    for entry in dataset_dir.iterdir():
        if entry.name != "data" and not entry.name.startswith("."):
            (out / entry.name).symlink_to(entry.resolve())
    if adding:  # its own meta/, for an info.json with the new column
        (out / "meta").unlink()
        (out / "meta").mkdir()
        for entry in (dataset_dir / "meta").iterdir():
            if entry.name != "info.json" and not entry.name.startswith("."):
                (out / "meta" / entry.name).symlink_to(entry.resolve())
        info["features"][LABELS] = {"dtype": "language", "shape": [1], "names": None}
        (out / "meta" / "info.json").write_text(json.dumps(info, indent=4))
    for f in sorted((dataset_dir / "data").rglob("*.parquet")):
        target = out / f.relative_to(dataset_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        if f not in files:
            target.symlink_to(f.resolve())
            continue
        table = with_label_column(pq.read_table(f))
        column = table[LABELS].combine_chunks()
        episode = table["episode_index"].to_numpy()
        starts = np.flatnonzero(np.r_[True, episode[1:] != episode[:-1]])
        new = {}
        for e in files[f]:
            first = column[int(np.flatnonzero(episode == e)[0])].as_py()
            new[e] = pa.array([relabelled(first, sorted(spans[e]), float(info["fps"]))], column.type)
        pieces = []  # runs of one episode's rows: the new list repeated, or the rows as they were
        for a, b in zip(starts, np.r_[starts[1:], len(episode)]):
            e = int(episode[a])
            pieces.append(new[e].take(pa.array(np.zeros(b - a, np.int64))) if e in new else column.slice(a, b - a))
        table = table.set_column(table.schema.get_field_index(LABELS), LABELS, pa.concat_arrays(pieces))
        groups = pq.ParquetFile(f).metadata
        tmp, at = target.with_name(f".{target.name}.tmp"), 0
        with pq.ParquetWriter(tmp, table.schema) as writer:  # the file's own row groups (often one per episode)
            for i in range(groups.num_row_groups):
                n = groups.row_group(i).num_rows
                writer.write_table(table.slice(at, n))
                at += n
        tmp.replace(target)
    check_copy(dataset_dir, out, files, spans, float(info["fps"]))
    loader = check_with_lerobot(dataset_dir, out, sorted(frames))
    if final.exists():
        final.rmdir()  # empty, checked above
    out.rename(final)
    return {"episodes": len(frames), "files": len(files), "loader": loader}


def check_copy(dataset_dir: Path, out: Path, files: dict[Path, list[int]], spans: dict, fps: float) -> None:
    """Read the written folder back and compare it with the original: every link resolves, and in a rewritten file every
    column but the labels is equal, every other episode's labels too, and each listed episode has its reviewed labels on
    every frame. A ValueError names the episode or file that differs."""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    if broken := [str(p.relative_to(out)) for p in out.rglob("*") if p.is_symlink() and not p.exists()]:
        raise ValueError(f"links that lead nowhere: {', '.join(broken)}; the unfinished folder is {out}")
    for f, listed in files.items():
        name = f.relative_to(dataset_dir)
        old, new = with_label_column(pq.read_table(f)), pq.read_table(out / name)
        if not new.drop([LABELS]).equals(old.drop([LABELS])):
            raise ValueError(f"{name}: columns other than the labels changed; the unfinished folder is {out}")
        for e in pc.unique(old["episode_index"]).to_pylist():
            before, after = (t.filter(pc.equal(t["episode_index"], e))[LABELS] for t in (old, new))
            if e in listed:
                want = [(a, text) for a, _, text in sorted(spans[e])]
                distinct = {json.dumps(x, default=str) for x in after.to_pylist()}
                got = [(round(x["timestamp"] * fps), x["content"]) for x in after[0].as_py() if x["style"] == "subtask"]
                same = len(distinct) == 1 and got == want
            else:
                same = after.equals(before)
            if not same:
                raise ValueError(f"{name}: episode {e} does not hold the labels it should; the unfinished folder is {out}")


LOADER_CHECK = """
import sys
from pathlib import Path

def load(folder):
    from lerobot.datasets.lerobot_dataset import LeRobotDataset
    return LeRobotDataset("local/check", root=Path(folder), episodes=[int(e) for e in sys.argv[3].split(",")])

try:
    old = load(sys.argv[1])
    old[0]
except Exception as err:
    print(type(err).__name__, str(err).strip().split("\\n")[0][:200], file=sys.stderr)
    sys.exit(3)
import torch
new = load(sys.argv[2])
if len(old) != len(new):
    sys.exit(f"{len(new)} frames, not {len(old)}")
for i in (0, len(old) // 2, len(old) - 1):
    a, b = old[i], new[i]
    for k in a:
        if k != "language_persistent" and not (torch.equal(a[k], b[k]) if isinstance(a[k], torch.Tensor) else a[k] == b[k]):
            sys.exit(f"episode {int(a['episode_index'])}, frame {int(a['frame_index'])}: {k} differs")
"""


def loader_view(folder: Path, view: Path) -> list[str]:
    """view: folder as links, but for a meta/info.json without the cameras that were not downloaded (LeRobot loads all
    of a dataset's cameras or none). Returns the cameras left out."""
    (view / "meta").mkdir(parents=True)
    for entry in [*folder.iterdir(), *(folder / "meta").iterdir()]:
        if entry.name not in ("meta", "info.json") and not entry.name.startswith("."):
            (view / entry.relative_to(folder)).symlink_to(entry.resolve())
    info = json.loads((folder / "meta" / "info.json").read_text())
    absent = [k for k, f in info["features"].items() if f["dtype"] == "video" and not (folder / "videos" / k).exists()]
    info["features"] = {k: f for k, f in info["features"].items() if k not in absent}
    (view / "meta" / "info.json").write_text(json.dumps(info))
    return absent


def check_with_lerobot(dataset_dir: Path, out: Path, episodes: list[int]) -> str:
    """Load the original and the copy with LeRobot's own loader, video frames included, and compare the first, middle
    and last frame of the written episodes. Says what happened; an error on the copy is a failure, one on the original
    (a folder with only some of the dataset's files, say) means there is nothing to compare with. In a process of its own,
    kept off the network: the loader would download what the folder lacks."""
    if importlib.util.find_spec("lerobot") is None:
        return "skipped, LeRobot is not installed here"
    version = importlib.metadata.version("lerobot")
    with tempfile.TemporaryDirectory() as tmp:
        absent = loader_view(dataset_dir, Path(tmp) / "old")
        loader_view(out, Path(tmp) / "new")
        done = subprocess.run([sys.executable, "-c", LOADER_CHECK, f"{tmp}/old", f"{tmp}/new", ",".join(map(str, episodes))],
                              capture_output=True, text=True, env={**os.environ, "HF_HUB_OFFLINE": "1"})
    if done.returncode == 3:
        return f"skipped, LeRobot {version} can't load the original folder: {done.stderr.strip().splitlines()[-1]}"
    if done.returncode:
        raise ValueError(f"LeRobot {version} does not load the result as it loads the original: "
                         f"{(done.stderr.strip() or 'no message').splitlines()[-1]}; the unfinished folder is {out}")
    return f"passed (LeRobot {version}" + (f"; not downloaded, so not checked: {', '.join(absent)}" if absent else "") + ")"
