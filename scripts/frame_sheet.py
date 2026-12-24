"""Still frames and short clips from the original videos: a sheet per episode for checking its labels by eye (the
spot check, Dec 18 T9), and stills or a 2-3 s clip of a picked span for an audit's error gallery (X3). Eng D14.

  python scripts/frame_sheet.py sheet VIDEO_ID --out DIR [--labels review|prediction]
      DIR/VIDEO_ID.jpg: one row per subtask, its first, middle and last frame left to right;
      DIR/VIDEO_ID.txt: each row's frames and label. Labels from the saved review (default) or the prediction file.
  python scripts/frame_sheet.py gallery VIDEO_ID START END --out DIR [--clip SECONDS]
      DIR/VIDEO_ID.fSTART-END.jpg: the first, middle and last frame of episode frames [START, END) side by side;
      with --clip, DIR/VIDEO_ID.fSTART-END.mp4: the span, or SECONDS of it around its middle if longer.

Frames are counted from the episode's first frame, as in the app, and read from the original file with the seek the
model's features use (video.seek_args), so a still of frame 40 is frame start_frame + 40 of a packed file. One ffmpeg
process per run. The output is report media: keep it out of git and never serve it from the app (AGENTS.md).
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from robocheck import library, reviews  # noqa: E402
from robocheck.models import EpisodeRecord, PredictionFile, live  # noqa: E402
from robocheck.video import seek_args  # noqa: E402

SHEET_HEIGHT, GALLERY_HEIGHT, GAP = 240, 480, 4


def frame_size(src: Path, height: int) -> tuple[int, int]:
    """(width, height) of src scaled to height, keeping its shape; both even, as video encoders need."""
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                       "stream=width,height", "-of", "json", str(src)],
                                      capture_output=True, text=True, check=True).stdout)["streams"][0]
    return 2 * round(probe["width"] * height / probe["height"] / 2), height


def stills(src: Path, start_frame: int, fps: float, frames: list[int], size: tuple[int, int]) -> dict[int, np.ndarray]:
    """Frames start_frame + f of src for each f in frames (counted from start_frame), as height x width x 3 uint8."""
    wanted = sorted(set(frames))
    w, h = size
    pick = "+".join(f"eq(n\\,{f})" for f in wanted)
    cmd = ["ffmpeg", "-v", "error", *seek_args(start_frame, fps), "-i", str(src),
           "-vf", f"select={pick},scale={w}:{h}", "-frames:v", str(len(wanted)),
           "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout
    if len(out) != len(wanted) * w * h * 3:
        raise ValueError(f"{src.name}: got {len(out) // (w * h * 3)} of {len(wanted)} frames; is the file shorter "
                         "than its episode record says?")
    return dict(zip(wanted, np.frombuffer(out, np.uint8).reshape(len(wanted), h, w, 3)))


def grid(rows: list[list[np.ndarray]]) -> np.ndarray:
    """Tiles of one size in rows, GAP black pixels between them."""
    h, w, _ = rows[0][0].shape
    cols = max(len(r) for r in rows)
    out = np.zeros((len(rows) * (h + GAP) - GAP, cols * (w + GAP) - GAP, 3), np.uint8)
    for i, row in enumerate(rows):
        for j, tile in enumerate(row):
            out[i * (h + GAP):i * (h + GAP) + h, j * (w + GAP):j * (w + GAP) + w] = tile
    return out


def write_jpeg(image: np.ndarray, path: Path) -> None:
    h, w, _ = image.shape
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-i", "-",
                    "-frames:v", "1", "-update", "1", "-q:v", "3", str(path)], input=image.tobytes(), check=True)


def thirds(start: int, end: int) -> list[int]:
    """The first, middle and last frame of [start, end)."""
    return [start, (start + end - 1) // 2, end - 1]


def clip_window(start: int, end: int, length: int) -> tuple[int, int]:
    """(first frame, frames) of a clip of at most length frames: all of [start, end), or length around its middle."""
    if end - start <= length:
        return start, end - start
    return (start + end) // 2 - length // 2, length


def episode(root: Path, video_id: str) -> tuple[EpisodeRecord, Path]:
    record = library.read_record(root, video_id)
    if record is None:
        raise ValueError(f"{library.EPISODES}/{video_id}.json not found; import the episode first")
    src = root / record.file
    if not src.exists():
        raise ValueError(f"{record.file} is missing; download it again")
    return record, src


def labels(root: Path, video_id: str, source: str) -> tuple[list[tuple[int, int, str]], str]:
    """The episode's subtasks as (start, end, text) in time order, and where they came from."""
    if source == "review":
        path = root / "reviews" / f"{video_id}.json"
        if not path.exists():
            raise ValueError(f"reviews/{path.name} not found; review the episode, or use --labels prediction")
        segs = [(s.start_frame, s.end_frame, s.text + (" (idle)" if s.idle else ""))
                for s in live(reviews.load(path).segments) if s.level == "subtask"]
    else:
        path = library.prediction_for(video_id, root / "predictions")
        if path is None:
            raise ValueError(f"no prediction file for {video_id} in predictions/")
        segs = [(s.start_frame, s.end_frame, s.text)
                for s in reviews.read_model(path, PredictionFile).segments if s.level == "subtask"]
    if not segs:
        raise ValueError(f"{path.parent.name}/{path.name} has no subtasks to show")
    return sorted(segs), f"{path.parent.name}/{path.name}"


def sheet(root: Path, video_id: str, source: str, out: Path) -> list[Path]:
    record, src = episode(root, video_id)
    segs, origin = labels(root, video_id, source)
    frames = stills(src, record.start_frame, record.fps, [f for s, e, _ in segs for f in thirds(s, e)],
                    frame_size(src, SHEET_HEIGHT))
    out.mkdir(parents=True, exist_ok=True)
    image, index = out / f"{video_id}.jpg", out / f"{video_id}.txt"
    write_jpeg(grid([[frames[f] for f in thirds(s, e)] for s, e, _ in segs]), image)
    lines = [f"{video_id}: {record.task or 'no task'} · labels from {origin} · frames counted from the episode's first",
             "Each row: the subtask's first, middle and last frame, left to right."]
    lines += [f"row {i}  f{s}-f{e} (stills f{', f'.join(map(str, thirds(s, e)))})  {text}"
              for i, (s, e, text) in enumerate(segs, 1)]
    index.write_text("\n".join(lines) + "\n")
    return [image, index]


def gallery(root: Path, video_id: str, start: int, end: int, out: Path, clip_s: float | None) -> list[Path]:
    record, src = episode(root, video_id)
    if not 0 <= start < end <= record.num_frames:
        raise ValueError(f"frames [{start}, {end}) are not inside the episode's [0, {record.num_frames})")
    size = frame_size(src, GALLERY_HEIGHT)
    frames = stills(src, record.start_frame, record.fps, thirds(start, end), size)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{video_id}.f{start}-{end}"
    written = [out / f"{stem}.jpg"]
    write_jpeg(grid([[frames[f] for f in thirds(start, end)]]), written[0])
    if clip_s is not None:
        first, n = clip_window(start, end, max(1, round(clip_s * record.fps)))
        written.append(out / f"{stem}.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", *seek_args(record.start_frame + first, record.fps),
                        "-i", str(src), "-frames:v", str(n), "-an", "-vf", f"scale={size[0]}:{size[1]}",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(written[1])],
                       check=True)
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="data folder holding episodes/, reviews/, predictions/")
    sub = parser.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("sheet", help="stills of every subtask of an episode, for a spot check")
    p.add_argument("video_id")
    p.add_argument("--labels", choices=["review", "prediction"], default="review")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("gallery", help="stills, or a short clip, of one span for an audit's gallery")
    p.add_argument("video_id")
    p.add_argument("start", type=int, help="first frame, counted from the episode's first")
    p.add_argument("end", type=int, help="frame after the last")
    p.add_argument("--clip", type=float, metavar="SECONDS", help="also write a clip of at most this many seconds (2-3)")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        written = (sheet(args.root, args.video_id, args.labels, args.out) if args.mode == "sheet"
                   else gallery(args.root, args.video_id, args.start, args.end, args.out, args.clip))
    except (ValueError, OSError, subprocess.CalledProcessError) as err:
        sys.exit(f"frame_sheet FAILED: {err}")
    for path in written:
        print(path)


if __name__ == "__main__":
    main()
