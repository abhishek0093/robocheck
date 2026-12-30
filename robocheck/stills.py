"""Still frames read from the original videos (video.seek_args), tiled into sheets; for the labelling model, sheets with
each frame's time written on it."""
import json
import subprocess
from pathlib import Path

import numpy as np

from .video import seek_args

GAP = 4  # black pixels between tiles
COLUMNS, ROWS, TILE_WIDTH = 5, 4, 224
# 5 x 7 digits, a row per string: ffmpeg builds without drawtext (Homebrew's) can't write the time.
DIGITS = {c: np.array([[x == "#" for x in row] for row in rows.split()]) for c, rows in {
    "0": ".###. #...# #..## #.#.# ##..# #...# .###.", "1": "..#.. .##.. ..#.. ..#.. ..#.. ..#.. .###.",
    "2": ".###. #...# ....# ..##. .#... #.... #####", "3": ".###. #...# ....# ..##. ....# #...# .###.",
    "4": "...#. ..##. .#.#. #..#. ##### ...#. ...#.", "5": "##### #.... ####. ....# ....# #...# .###.",
    "6": ".###. #.... #.... ####. #...# #...# .###.", "7": "##### ....# ...#. ..#.. .#... .#... .#...",
    "8": ".###. #...# #...# .###. #...# #...# .###.", "9": ".###. #...# #...# .#### ....# ....# .###.",
    ".": "..... ..... ..... ..... ..... .##.. .##.."}.items()}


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


def stamp(tile: np.ndarray, seconds: float, scale: int = 3) -> np.ndarray:
    """A copy of the tile with the time, such as 12.5, white on black in its top left corner."""
    text = np.hstack([np.pad(DIGITS[c], 1) for c in f"{seconds:.1f}"]).repeat(scale, 0).repeat(scale, 1)
    out = tile.copy()
    h, w = min(text.shape[0], tile.shape[0]), min(text.shape[1], tile.shape[1])
    out[:h, :w] = np.where(text[:h, :w, None], 255, 0)
    return out


def sample_frames(num_frames: int, fps: float, per_second: float) -> list[int]:
    """The frames shown to the labelling model: per_second of them from the first on, and always the last one."""
    n = int((num_frames - 1) / fps * per_second) + 1
    return sorted({min(num_frames - 1, round(i / per_second * fps)) for i in range(n)} | {num_frames - 1})


def tile_size(src: Path) -> tuple[int, int]:
    w, h = frame_size(src, 1000)
    return TILE_WIDTH, 2 * round(TILE_WIDTH * h / w / 2)


def time_sheets(src: Path, start_frame: int, fps: float, num_frames: int, per_second: float
                ) -> list[tuple[float, float, np.ndarray]]:
    """(first time, last time, sheet) of an episode's sampled frames, in reading order, ROWS x COLUMNS to a sheet."""
    frames = sample_frames(num_frames, fps, per_second)
    size, out = tile_size(src), []
    for i in range(0, len(frames), ROWS * COLUMNS):
        part = frames[i:i + ROWS * COLUMNS]
        tiles = stills(src, start_frame + part[0], fps, [f - part[0] for f in part], size)
        stamped = [stamp(tiles[f - part[0]], f / fps) for f in part]
        out.append((part[0] / fps, part[-1] / fps,
                    grid([stamped[j:j + COLUMNS] for j in range(0, len(stamped), COLUMNS)])))
    return out


def jpeg(image: np.ndarray) -> bytes:
    h, w, _ = image.shape
    return subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-i", "-",
                           "-frames:v", "1", "-q:v", "3", "-f", "mjpeg", "-"], input=image.tobytes(), capture_output=True,
                          check=True).stdout
