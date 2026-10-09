"""Browser-playable proxies whose frames map one-to-one to the original video."""
import json
import subprocess
from fractions import Fraction
from pathlib import Path


def count_frames(path: Path) -> int:
    """Frame count from the container's video packets (one packet per frame)."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
         "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return int(out)


def check_timing(path: Path) -> tuple[float, int]:
    """Return (fps, num_frames) if frame i sits at i/fps, else raise ValueError with the reason.

    The review screen maps frame i to [i/fps, (i+1)/fps), so it needs a constant frame rate starting
    at 0: r_frame_rate 30/1, first timestamp 0 and every packet within half a frame of i/30 (eng D12).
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


def sidecar_path(proxy: Path) -> Path:
    return proxy.with_suffix(".json")


def write_sidecar(proxy: Path, fps: float, num_frames: int) -> None:
    """proxies/<id>.json: the verified frame count and fps the review server reads (eng D10)."""
    sidecar_path(proxy).write_text(json.dumps({"num_frames": num_frames, "fps": fps}) + "\n")


def read_sidecar(proxy: Path) -> dict | None:
    path = sidecar_path(proxy)
    return json.loads(path.read_text()) if path.exists() else None


def make_proxy(src: Path, dst: Path) -> int:
    """Encode a 720p H.264 proxy keeping every frame, verify it, and write its sidecar.

    -fps_mode passthrough keeps each source frame with its timestamp, so label
    frame numbers on the original match the proxy. Writes to a .part file and
    renames only after the counts match.
    """
    if src.stat().st_size == 0:
        raise ValueError(f"{src.name} is empty (0 bytes); re-download it")
    fps, _ = check_timing(src)
    part = dst.with_name(dst.name + ".part")
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
         "-map", "0:v:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
         "-vf", "scale=-2:720", "-pix_fmt", "yuv420p", "-g", "30",
         "-fps_mode", "passthrough", "-an", "-movflags", "+faststart", "-f", "mp4", str(part)],
        check=True,
    )
    n_src, n_proxy = count_frames(src), count_frames(part)
    if n_src != n_proxy:
        part.unlink()
        raise RuntimeError(f"proxy has {n_proxy} frames but {src.name} has {n_src}; proxy discarded")
    part.rename(dst)
    write_sidecar(dst, fps, n_proxy)
    return n_proxy


def backfill_sidecar(proxy: Path) -> int:
    """Write the sidecar for a proxy made before sidecars existed, after the same timing check."""
    fps, num_frames = check_timing(proxy)
    write_sidecar(proxy, fps, num_frames)
    return num_frames
