"""A folder of videos as an unlabelled LeRobot v3 dataset: one file is one episode, all of one task. The videos are
linked, never copied or re-encoded, so everything after this (import, review, apply-labels) sees an ordinary dataset."""
import json
import os
import shutil
import subprocess
from pathlib import Path

from .video import check_timing

CAMERA = "observation.images.video"
CODECS = ("h264", "av1", "vp9")  # what browsers play in an mp4
ROWS_PER_CHUNK = 1000  # files in one chunk folder


def stream(path: Path) -> tuple[int, int]:
    """(width, height) of an mp4 a browser can play; a ValueError says why it can't."""
    found = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_name,width,height,pix_fmt:stream_side_data=rotation", "-of", "json", str(path)],
        capture_output=True, text=True, check=True).stdout).get("streams")
    if not found:
        raise ValueError(f"{path.name}: no video stream")
    v = found[0]
    if v["codec_name"] not in CODECS or v.get("pix_fmt") != "yuv420p":
        raise ValueError(f"{path.name}: browsers can't be relied on to play {v['codec_name']} {v.get('pix_fmt')}; "
                         f"convert it to H.264 (yuv420p)")
    if any(d.get("rotation") for d in v.get("side_data_list", [])):
        raise ValueError(f"{path.name}: is stored turned on its side with a note to rotate it, which LeRobot ignores; "
                         "convert it so the picture itself is upright")
    return v["width"], v["height"]


def videos_in(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".mp4" and not p.name.startswith("."))


def make_dataset(folder: Path, task: str, out: Path) -> int:
    """Write out, a new LeRobot v3 dataset of the folder's .mp4 files in name order, and return how many there are.
    Every file must have steady frame timing and all must share one frame rate and size, as LeRobot needs; a ValueError
    lists every file that does not fit, and nothing is written."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    if not task.strip():
        raise ValueError("name the task the videos show")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out} is not empty; give a new folder")
    videos = videos_in(folder)
    if not videos:
        raise ValueError(f"no .mp4 files in {folder}")
    shapes, problems = {}, []
    for v in videos:
        try:
            fps, frames = check_timing(v)
            shapes[v] = (fps, *stream(v), frames)
        except ValueError as err:
            problems.append(str(err))
        except subprocess.CalledProcessError as err:
            problems.append(f"{v.name}: can't be read as a video: {(err.stderr or '').strip()[-200:]}")
    kinds = [s[:3] for s in shapes.values()]
    if len(set(kinds)) > 1:
        usual = max(sorted(set(kinds)), key=kinds.count)
        problems += [f"{v.name}: {s[1]}x{s[2]} at {s[0]:g} fps, but most are {usual[1]}x{usual[2]} at {usual[0]:g} fps; "
                     "one dataset needs one size and rate" for v, s in shapes.items() if s[:3] != usual]
    if problems:
        raise ValueError(f"{len(problems)} problem{'s' * (len(problems) != 1)}; nothing written:\n" + "\n".join(f"  {p}" for p in problems))
    fps, width, height = kinds[0]
    fps = int(fps) if fps == int(fps) else fps

    final, out = out, out.with_name(f".{out.name}.unfinished")
    shutil.rmtree(out, ignore_errors=True)
    for d in ("meta/episodes/chunk-000", "data/chunk-000"):
        (out / d).mkdir(parents=True)
    video_path = "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4"
    episodes, data, at, col = [], {k: [] for k in ("frame_index", "episode_index", "index", "task_index")}, 0, f"videos/{CAMERA}/"
    for i, (v, (_, _, _, n)) in enumerate(shapes.items()):
        chunk, file = divmod(i, ROWS_PER_CHUNK)
        link = out / video_path.format(video_key=CAMERA, chunk_index=chunk, file_index=file)
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(v.resolve())
        episodes.append({"episode_index": i, "tasks": [task], "length": n, "data/chunk_index": 0, "data/file_index": 0,
                         "dataset_from_index": at, "dataset_to_index": at + n, col + "chunk_index": chunk,
                         col + "file_index": file, col + "from_timestamp": 0.0, col + "to_timestamp": n / fps,
                         "meta/episodes/chunk_index": 0, "meta/episodes/file_index": 0})
        data["frame_index"] += range(n)
        data["episode_index"] += [i] * n
        data["index"] += range(at, at + n)
        data["task_index"] += [0] * n
        at += n
    pq.write_table(pa.table({"timestamp": pa.array([f / fps for f in data["frame_index"]], pa.float32()),
                             **{k: pa.array(x, pa.int64()) for k, x in data.items()}}),
                   out / "data" / "chunk-000" / "file-000.parquet")
    pq.write_table(pa.Table.from_pylist(episodes), out / "meta" / "episodes" / "chunk-000" / "file-000.parquet")
    # LeRobot reads the task names from the table's pandas index.
    index = {"index_columns": ["task"], "column_indexes": [], "pandas_version": "2.0.0", "columns": [
        {"name": n, "field_name": n, "pandas_type": p, "numpy_type": t, "metadata": None}
        for n, p, t in (("task_index", "int64", "int64"), ("task", "unicode", "object"))]}
    pq.write_table(pa.table({"task_index": pa.array([0], pa.int64()), "task": [task]})
                   .replace_schema_metadata({"pandas": json.dumps(index)}), out / "meta" / "tasks.parquet")
    one = lambda dtype: {"dtype": dtype, "shape": [1], "names": None}  # noqa: E731
    (out / "meta" / "info.json").write_text(json.dumps({
        "codebase_version": "v3.0", "robot_type": None, "total_episodes": len(videos), "total_frames": at,
        "total_tasks": 1, "chunks_size": ROWS_PER_CHUNK, "data_files_size_in_mb": 100, "video_files_size_in_mb": 200,
        "fps": fps, "splits": {"train": f"0:{len(videos)}"},
        "data_path": "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet", "video_path": video_path,
        "features": {CAMERA: {"dtype": "video", "shape": [height, width, 3], "names": ["height", "width", "channels"]},
                     "timestamp": one("float32"), **{k: one("int64") for k in data}}}, indent=4))
    if final.exists():
        final.rmdir()  # empty, checked above
    os.rename(out, final)
    return len(videos)
