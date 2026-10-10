"""Label Studio adapter: labeling config, prediction conversion, project setup."""
import json
from pathlib import Path

from .models import PredictionFile

LABEL_CONFIG = Path(__file__).with_name("label_config.xml").read_text()
LEVEL_LABELS = {"cycle": "Cycle", "episode": "Episode", "subtask": "Subtask", "other": "Other"}


def to_ls_range(start_frame: int, end_frame: int) -> dict:
    """Map our 0-based half-open [start, end) frames to Label Studio timeline frames.

    Assumes Label Studio numbers video frames from 1 with inclusive ends. This
    is not documented; the Step 2 round-trip test pins it (eng review T9).
    """
    return {"start": start_frame + 1, "end": end_frame}


def to_ls_prediction(pred: PredictionFile, num_frames: int) -> tuple[dict, list[str]]:
    """Convert a prediction file into one Label Studio prediction.

    Each segment becomes a timeline region plus its per-region description,
    status (starts as pending) and comment, all sharing the region id.
    Segments past the end of the video are kept and flagged in their comment
    (eng review D8: import and flag, never drop).
    """
    results, problems = [], []
    for i, seg in enumerate(pred.segments):
        region_id = f"seg{i:04d}"
        comment = ""
        if seg.end_frame > num_frames:
            comment = f"validation_error: end_frame {seg.end_frame} is past the video end ({num_frames} frames)"
            problems.append(f"{region_id} ({seg.level}): {comment}")

        def result(from_name, kind, value):
            return {"id": region_id, "from_name": from_name, "to_name": "video", "type": kind, "value": value}

        results.append(result("level", "timelinelabels",
                              {"ranges": [to_ls_range(seg.start_frame, seg.end_frame)],
                               "timelinelabels": [LEVEL_LABELS[seg.level]]}))
        results.append(result("description", "textarea", {"text": [seg.text]}))
        results.append(result("status", "choices", {"choices": ["pending"]}))
        if comment:
            results.append(result("comment", "textarea", {"text": [comment]}))
    return {"model_version": f"{pred.model} ({pred.version})", "result": results}, problems


def build_task(video_id: str, video_rel_path: str, meta: dict, prediction: dict | None) -> dict:
    """One Label Studio task per video. Factory and worker become Data Manager columns for filtering."""
    clip = video_id.rsplit("_", 1)[-1]
    task = {"data": {
        "video": f"/data/local-files/?d={video_rel_path}",
        "video_id": video_id,
        # make frames creates a bare JSON for a video that came without metadata, so these can be missing.
        "factory_id": meta.get("factory_id"),
        "worker_id": meta.get("worker_id"),
        "num_frames": meta["num_frames"],
        "title": f"{meta.get('factory_id', '?')} / {meta.get('worker_id', '?')} / clip {clip}",
    }}
    if prediction is not None:
        task["predictions"] = [prediction]
    return task


def setup_project(client, title: str, videos_dir: Path, tasks: list[dict], replace: bool) -> dict:
    """Create the project and local-file storage if missing, then import tasks.

    A video that already has a task is skipped unless replace is True, because
    deleting a task also deletes any review work done on it.
    """
    project = next((p for p in client.projects.list() if p.title == title), None)
    if project is None:
        project = client.projects.create(title=title, label_config=LABEL_CONFIG)
        # Label Studio only serves /data/local-files/ paths that sit inside a project's local storage.
        client.import_storage.local.create(project=project.id, path=str(videos_dir.resolve()),
                                           title="videos", use_blob_urls=True)
    existing = {t.data.get("video_id"): t.id for t in client.tasks.list(project=project.id)}
    to_import, skipped = [], []
    for task in tasks:
        video_id = task["data"]["video_id"]
        if video_id in existing:
            if not replace:
                skipped.append(video_id)
                continue
            client.tasks.delete(id=existing[video_id])
        to_import.append(task)
    if to_import:
        client.projects.import_tasks(id=project.id, request=to_import)
    return {"project_id": project.id, "imported": [t["data"]["video_id"] for t in to_import], "skipped": skipped}


def load_prediction(path: Path) -> PredictionFile:
    return PredictionFile.model_validate(json.loads(path.read_text()))
