"""The data folder (the repo root by default): episode records and the prediction-file lookup, shared by the CLI and
the review server.

Each reviewable episode is one record, episodes/<video_id>.json (models.EpisodeRecord). Only ids with a record resolve
to files, and a record's file must lie inside the data folder, so no request can read anything else.
"""
from pathlib import Path

from . import reviews
from .models import EpisodeRecord

ROOT = Path(__file__).resolve().parent.parent
EPISODES = "episodes"


def video_ids(root: Path) -> list[str]:
    return sorted(p.stem for p in (root / EPISODES).glob("*.json"))


def record_path(root: Path, video_id: str) -> Path:
    return root / EPISODES / f"{video_id}.json"


def read_record(root: Path, video_id: str) -> EpisodeRecord | None:
    """The episode's record, or None if it has none. Raises ValueError, ending with the fix, for a file that is not a
    valid record."""
    path = record_path(root, video_id)
    if not path.exists():
        return None
    try:
        return reviews.read_model(path, EpisodeRecord)
    except reviews.LoadError as err:
        raise ValueError(f"{EPISODES}/{path.name} is not a valid episode record: {err}; import the episode again") from err


def prediction_for(video_id: str, predictions_dir: Path) -> Path | None:
    """The one prediction file for a video, or None. Several files is an error the caller must surface."""
    files = sorted(predictions_dir.glob(f"{video_id}.*.json"))
    if len(files) > 1:
        raise ValueError(f"{video_id}: several prediction files {[f.name for f in files]}; keep one in predictions/")
    return files[0] if files else None
