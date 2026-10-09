"""Where videos, proxies, predictions and reviews live, shared by the CLI and the review server."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VIDEOS = ROOT / "egocentric_sample"
PROXIES = ROOT / "proxies"
PREDICTIONS = ROOT / "predictions"
REVIEWS = ROOT / "reviews"


def prediction_for(video_id: str, predictions_dir: Path = PREDICTIONS) -> Path | None:
    """The one prediction file for a video, or None. Several files is an error the caller must surface."""
    files = sorted(predictions_dir.glob(f"{video_id}.*.json"))
    if len(files) > 1:
        raise ValueError(f"{video_id}: several prediction files {[f.name for f in files]}; keep one in predictions/")
    return files[0] if files else None
