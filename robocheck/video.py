"""Frame timing of the original video files, checked once per file before its episodes are reviewed."""
import json
import subprocess
from fractions import Fraction
from pathlib import Path

from .models import EpisodeRecord


def seek_args(start_frame: int, fps: float) -> list[str]:
    """ffmpeg input arguments that start decoding at start_frame of a file: the seek lands half a frame early and
    ffmpeg's exact input seek drops every frame before it, so the first decoded frame is start_frame itself; none at
    frame 0. Every range robocheck reads from a packed file (model features, the frame sheet) uses this one rule."""
    return ["-ss", f"{(start_frame - 0.5) / fps:.6f}"] if start_frame else []


def check_timing(path: Path) -> tuple[float, int]:
    """Return (fps, num_frames) if frame i sits at i/fps, else raise ValueError with the reason.

    The review screen maps frame i to [i/fps, (i+1)/fps), so it needs a constant frame rate starting at 0: the
    stream's r_frame_rate, first timestamp 0 and every packet within half a frame of i/fps (eng D12, at any rate: C1).
    Reads packet timestamps only, no decoding: about 0.2 s for a 20-minute video.
    """
    if path.stat().st_size == 0:
        raise ValueError(f"{path.name} is empty (0 bytes); put the original video back")
    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=r_frame_rate:packet=pts_time", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout)
    if not probe.get("streams"):
        raise ValueError(f"{path.name}: no video stream")
    rate = Fraction(probe["streams"][0]["r_frame_rate"])
    if rate <= 0:
        raise ValueError(f"{path.name}: no constant frame rate (r_frame_rate {rate})")
    times = sorted(float(p["pts_time"]) for p in probe["packets"] if "pts_time" in p)
    if not times:
        raise ValueError(f"{path.name}: no video packets")
    half = 0.5 / float(rate)
    if abs(times[0]) > half:
        raise ValueError(f"{path.name}: starts at {times[0]:.3f} s, not 0")
    for i, t in enumerate(times):
        if abs(t - i / rate) > half:
            raise ValueError(f"{path.name}: frame {i} is at {t:.4f} s, more than half a frame from "
                             f"{float(i / rate):.4f} s at {rate} fps")
    return float(rate), len(times)


def check_episode(root: Path, record: EpisodeRecord, checked: dict) -> None:
    """Raise ValueError, with the reason, unless the record's frames are in its file at the record's fps. checked
    caches check_timing per file, as many episodes share one file."""
    path = root / record.file
    if not path.exists():
        raise ValueError(f"{record.file} is missing; download it again")
    if path not in checked:
        checked[path] = check_timing(path)
    fps, num_frames = checked[path]
    if fps != record.fps:
        raise ValueError(f"{path.name} runs at {fps:g} fps, but the episode says {record.fps:g} fps")
    end = record.start_frame + record.num_frames
    if end > num_frames:
        raise ValueError(f"the episode's frames [{record.start_frame}, {end}) run past the end of {path.name} "
                         f"({num_frames} frames)")
