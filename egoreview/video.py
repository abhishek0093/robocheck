"""Frame timing of the original videos, checked once and stored in each video's metadata JSON."""
import json
import subprocess
from fractions import Fraction
from pathlib import Path


def check_timing(path: Path) -> tuple[float, int]:
    """Return (fps, num_frames) if frame i sits at i/fps, else raise ValueError with the reason.

    The review screen maps frame i to [i/fps, (i+1)/fps), so it needs a constant frame rate starting
    at 0: r_frame_rate 30/1, first timestamp 0 and every packet within half a frame of i/30 (eng D12).
    Reads packet timestamps only, no decoding: about 0.2 s for a 20-minute video.
    """
    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=r_frame_rate:packet=pts_time", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout)
    rate = Fraction(probe["streams"][0]["r_frame_rate"])
    if rate != 30:
        raise ValueError(f"{path.name}: frame rate is {rate}, not 30/1")
    times = sorted(float(p["pts_time"]) for p in probe["packets"] if "pts_time" in p)
    if not times:
        raise ValueError(f"{path.name}: no video packets")
    if abs(times[0]) > 0.5 / 30:
        raise ValueError(f"{path.name}: starts at {times[0]:.3f} s, not 0")
    for i, t in enumerate(times):
        if abs(t - i / 30) > 0.5 / 30:
            raise ValueError(f"{path.name}: frame {i} is at {t:.4f} s, more than half a frame from {i / 30:.4f} s")
    return 30.0, len(times)


def meta_path(video: Path) -> Path:
    return video.with_suffix(".json")


def read_timing(video: Path) -> dict | None:
    """{"num_frames", "fps"} from the video's metadata JSON, or None until make frames has checked it."""
    path = meta_path(video)
    meta = json.loads(path.read_text()) if path.exists() else {}
    return {"num_frames": meta["num_frames"], "fps": meta["fps"]} if "num_frames" in meta else None


def write_timing(video: Path) -> int:
    """Check the video's timing and store fps and num_frames in its metadata JSON (eng D10).

    Keeps the other metadata fields, and creates the JSON for a video that came without one.
    """
    if video.stat().st_size == 0:
        raise ValueError(f"{video.name} is empty (0 bytes); re-download it")
    fps, num_frames = check_timing(video)
    path = meta_path(video)
    meta = json.loads(path.read_text()) if path.exists() else {}
    meta.update(fps=fps, num_frames=num_frames)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(meta, indent=2))
    tmp.replace(path)
    return num_frames
