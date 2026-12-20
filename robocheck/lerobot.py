"""LeRobot v3 datasets: episode records that point into the dataset's packed video files, read in place, and labels
given in seconds turned into prediction files.

A v3 dataset packs many episodes into each video file. meta/episodes/*/*.parquet gives each episode's task, length and,
per camera, its file and start time; meta/info.json gives the fps and the file name pattern.
"""
import json
import os
import re
from pathlib import Path

from .models import EpisodeRecord, Outcome, PredictedSegment, PredictionFile
from .video import check_episode


def video_id(dataset: str, episode_index: int, camera: str) -> str:
    """A file-safe id: "armnet__armnetbench_v01__ep000012__top" for owner/name, episode 12, observation.images.top."""
    raw = f"{dataset.replace('/', '__')}__ep{episode_index:06d}__{camera.rsplit('.', 1)[-1]}"
    return re.sub(r"[^A-Za-z0-9._-]", "-", raw)


def episode_rows(dataset_dir: Path) -> list[dict]:
    import pyarrow.parquet as pq

    files = sorted((dataset_dir / "meta" / "episodes").glob("chunk-*/file-*.parquet"))
    if not files:
        raise ValueError(f"no meta/episodes/chunk-*/file-*.parquet in {dataset_dir}; is it a LeRobot v3 dataset?")
    return [row for f in files for row in pq.read_table(f).to_pylist()]


def records(root: Path, dataset_dir: Path, camera: str, episodes: set[int] | None = None
            ) -> tuple[dict[str, EpisodeRecord], list[str], int]:
    """Checked records for the dataset's episodes whose video file is downloaded, as {video_id: record}; the problems,
    one line per episode that can't be reviewed; and how many episodes were left out because their file is missing.
    Each file's timing is checked once (video.check_timing), so an episode is never shown with the wrong frames."""
    info = json.loads((dataset_dir / "meta" / "info.json").read_text())
    if not str(info.get("codebase_version", "")).startswith("v3"):
        raise ValueError(f"{dataset_dir.name} is LeRobot {info.get('codebase_version')}; robocheck reads v3 datasets")
    if info.get("features", {}).get(camera, {}).get("dtype") != "video":
        cameras = [k for k, v in info.get("features", {}).items() if v.get("dtype") == "video"]
        raise ValueError(f"{camera} is not a video key of {dataset_dir.name}; it has {', '.join(cameras)}")
    dataset_dir = dataset_dir.resolve()
    if not dataset_dir.is_relative_to(root.resolve()):
        raise ValueError(f"{dataset_dir} is outside the data folder {root}; download it inside (a symlink works)")
    name = "/".join(dataset_dir.parts[-2:])
    fps, col = info["fps"], f"videos/{camera}/"
    out, problems, missing, checked = {}, [], 0, {}
    for row in episode_rows(dataset_dir):
        index = row["episode_index"]
        if episodes is not None and index not in episodes:
            continue
        file = dataset_dir / info["video_path"].format(
            video_key=camera, chunk_index=row[col + "chunk_index"], file_index=row[col + "file_index"])
        if not file.exists():
            missing += 1
            continue
        if len(row["tasks"]) != 1:
            problems.append(f"episode {index}: lists {len(row['tasks'])} tasks {row['tasks']}; robocheck reviews one "
                            "task per episode")
            continue
        start = row[col + "from_timestamp"] * fps
        if abs(start - round(start)) > 1e-3:
            problems.append(f"episode {index}: starts at {row[col + 'from_timestamp']} s, between two frames")
            continue
        record = EpisodeRecord(file=os.path.relpath(file, root.resolve()), start_frame=round(start),
                               num_frames=row["length"], fps=fps, task=row["tasks"][0], dataset=name,
                               episode_index=index, camera=camera)
        try:
            check_episode(root, record, checked)
        except ValueError as err:
            problems.append(f"episode {index}: {err}")
            continue
        out[video_id(name, index, camera)] = record
    return out, problems, missing


def segments_from_seconds(rows: list[tuple[str, float, float, Outcome | None]], fps: float, num_frames: int
                          ) -> tuple[list[PredictedSegment], int]:
    """Labels given as (text, start s, end s, outcome) -> subtask segments, and how many were dropped (R10): start =
    round(start x fps), end = round(end x fps), half-open, kept inside the episode; a span that rounds to no frames
    can't be shown, so it is counted instead."""
    out, dropped = [], 0
    for text, start_s, end_s, outcome in rows:
        start, end = max(0, round(start_s * fps)), min(num_frames, round(end_s * fps))
        if end <= start:
            dropped += 1
            continue
        out.append(PredictedSegment(level="subtask", start_frame=start, end_frame=end, text=text, outcome=outcome))
    return out, dropped


def episode_prediction(video_id: str, record: EpisodeRecord, subtasks: list[PredictedSegment], model: str,
                       version: str) -> PredictionFile:
    """One locked episode (the whole record, named by its task, design D11) with the subtasks inside."""
    episode = PredictedSegment(level="episode", start_frame=0, end_frame=record.num_frames,
                               text=record.task or "Episode")
    return PredictionFile(video_id=video_id, model=model, version=version, segments=[episode, *subtasks])
