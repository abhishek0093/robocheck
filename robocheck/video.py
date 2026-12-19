"""Frame timing of the original videos, checked once and stored in each video's metadata JSON."""
import json
import math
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
    if not probe.get("streams"):
        raise ValueError(f"{path.name}: no video stream")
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


def read_meta(path: Path) -> dict:
    """A metadata JSON's fields, {} when there is no file. Raises ValueError, ending with the fix, for anything but an
    object."""
    if not path.exists():
        return {}
    try:
        meta = json.loads(path.read_text())
    except ValueError as err:
        raise ValueError(f"{path.name} is not valid JSON ({err}); fix the file") from err
    if not isinstance(meta, dict):
        raise ValueError(f"{path.name} is not a JSON object; fix the file")
    return meta


def write_meta(path: Path, meta: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(meta, indent=2))
    tmp.replace(path)


def read_timing(video: Path) -> dict | None:
    """{"num_frames", "fps"} from the video's metadata JSON, or None until make frames records them.

    Raises ValueError, ending with the fix, for a file that isn't a JSON object or timing that isn't positive numbers.
    """
    path = meta_path(video)
    meta = read_meta(path)
    if "num_frames" not in meta:
        return None
    n, fps = meta["num_frames"], meta.get("fps")
    if type(n) is not int or n <= 0 or type(fps) not in (int, float) or not 0 < fps < math.inf:
        raise ValueError(f"{path.name} needs a positive whole num_frames and a positive fps; run make frames")
    return {"num_frames": n, "fps": float(fps)}


def write_timing(video: Path) -> int:
    """Check the video's timing and store fps and num_frames in its metadata JSON (eng D10).

    Keeps the other metadata fields, and creates the JSON for a video that came without one. A video that fails the
    check loses the num_frames its JSON held, so the app shows it as not checked instead of opening it.
    """
    path = meta_path(video)
    meta = read_meta(path)
    try:
        if video.stat().st_size == 0:
            raise ValueError(f"{video.name} is empty (0 bytes); put the original video back")
        fps, num_frames = check_timing(video)
    except (ValueError, subprocess.CalledProcessError):
        if "num_frames" in meta:
            write_meta(path, {k: v for k, v in meta.items() if k != "num_frames"})
        raise
    write_meta(path, {**meta, "fps": fps, "num_frames": num_frames})
    return num_frames
