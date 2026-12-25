"""The review demo: three short synthetic episodes whose labels hold a few deliberate mistakes, in a temporary folder.
Nothing is downloaded, no account is needed, and no model is trained.

    robocheck-demo              from the released wheel, which carries the web app and the clips
    make demo                   from a clone, which draws the clips with ffmpeg

A gripper carries coloured blocks into a bin. STEPS says what really happens; GIVEN is what the labels claim.
"""
import argparse
import shutil
import socket
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path

import numpy as np

from . import lerobot, library, tasks
from .models import EpisodeRecord, PredictedSegment

PACKAGE = Path(__file__).resolve().parent
FPS, W, H = 30, 640, 360
DATASET, TASK, CAMERA = "demo/blocks", "put the blocks in the bin", "observation.images.top"
RED, BLUE, GREEN = (196, 62, 48), (52, 96, 190), (66, 140, 84)
BIN = (500, 210)
# One block per entry: its colour, where it lies, and the frames at which the gripper arrives, lifts, reaches the bin
# and lets go.
EPISODES = [
    {"frames": 330, "blocks": [(RED, (120, 230), 45, 60, 135, 150), (GREEN, (270, 250), 200, 215, 280, 295)]},
    {"frames": 300, "blocks": [(BLUE, (160, 240), 50, 65, 140, 155), (RED, (320, 230), 195, 210, 262, 275)]},
    {"frames": 330, "blocks": [(GREEN, (220, 250), 45, 60, 130, 145), (BLUE, (100, 220), 200, 215, 285, 300)]},
]
STEPS = [
    [(0, 60, "pick red block"), (60, 150, "place red block in bin"), (150, 215, "pick green block"), (215, 330, "place green block in bin")],
    [(0, 65, "pick blue block"), (65, 155, "place blue block in bin"), (155, 210, "pick red block"), (210, 300, "place red block in bin")],
    [(0, 60, "pick green block"), (60, 145, "place green block in bin"), (145, 215, "pick blue block"), (215, 330, "place blue block in bin")],
]
GIVEN = [
    [(0, 60, "pick blue block"), *STEPS[0][1:]],  # the wrong name, first thing on screen
    [(0, 65, "pick blue block"), (65, 210, "place blue block in bin"), STEPS[1][3]],  # a missed step
    [STEPS[2][0], (60, 100, "place green block in bin"), (100, 215, "pick blue block"), (215, 300, "place blue block in bin"),
     (300, 330, "wipe the table")],  # an edge 1.5 s early, and an invented step
]
MISTAKES = 4


def video_id(i: int) -> str:
    return lerobot.video_id(DATASET, i, CAMERA)


def positions(episode: dict, frame: int) -> tuple[tuple[float, float], bool, list[tuple[float, float]]]:
    """Where the gripper is, whether it is closed, and where each block is."""
    def between(a, b, t):
        t = min(1.0, max(0.0, t))
        return tuple(p + (q - p) * (3 * t * t - 2 * t ** 3) for p, q in zip(a, b))

    rest = (320.0, 90.0)
    at, closed, free, blocks = rest, False, 0, []  # free: the frame the gripper last let go
    for n, (_, home, arrive, lift, reach, drop) in enumerate(episode["blocks"]):
        slot = (BIN[0] - 26 + 50 * n, BIN[1] + 4)
        if frame >= drop:
            blocks.append(slot)
            at, free = slot, drop
        elif frame >= lift:
            t = (frame - lift) / (reach - lift)
            x, y = between(home, slot, t)
            at, closed = (x, y - 70 * np.sin(np.pi * min(1.0, t))), True
            blocks.append(at)
        else:
            blocks.append(home)
            if free is not None:
                at, closed = between(at, home, (frame - free) / (arrive - free)), frame >= arrive + 5
        if frame < drop:
            free = None  # the gripper is on this block; the later ones wait
    if free is not None:
        at = between(at, rest, (frame - free) / 25)
    return at, closed, blocks


def draw(episode: dict, frame: int) -> np.ndarray:
    """One frame: the table, the bin, the blocks and the gripper."""
    at, closed, blocks = positions(episode, frame)
    img = np.empty((H, W, 3), np.uint8)
    img[:] = (205, 190, 168)
    img[:60] = (120, 126, 130)

    def box(x, y, w, h, colour):
        img[max(0, int(y)):max(0, int(y + h)), max(0, int(x)):max(0, int(x + w))] = colour

    box(BIN[0] - 60, BIN[1] - 40, 120, 90, (70, 74, 78))
    box(BIN[0] - 52, BIN[1] - 32, 104, 74, (100, 105, 110))
    for (colour, *_), (x, y) in zip(episode["blocks"], blocks):
        box(x - 18, y - 18, 36, 36, colour)
    grip = 20 if closed else 30
    box(at[0] - 5, 0, 10, at[1] - 34, (45, 48, 52))
    box(at[0] - grip - 6, at[1] - 40, 2 * grip + 12, 10, (45, 48, 52))
    for side in (-1, 1):
        box(at[0] + side * (grip + 1) - 4, at[1] - 32, 8, 38, (45, 48, 52))
    return img


def make_clips(folder: Path) -> None:
    """Draw every episode's clip into folder with ffmpeg."""
    folder.mkdir(parents=True, exist_ok=True)
    for i, episode in enumerate(EPISODES):
        with subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                               "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "15", "-movflags", "+faststart",
                               str(folder / f"{i}.mp4")], stdin=subprocess.PIPE) as proc:
            for f in range(episode["frames"]):
                proc.stdin.write(draw(episode, f).tobytes())
            proc.stdin.close()
            if proc.wait():
                raise subprocess.CalledProcessError(proc.returncode, "ffmpeg")


def fill(root: Path, clips: Path) -> None:
    """A data folder holding the demo's task, as an import would leave it."""
    segments = lambda steps: [PredictedSegment(level="subtask", start_frame=a, end_frame=b, text=t) for a, b, t in steps]  # noqa: E731
    for i, episode in enumerate(EPISODES):
        file = f"downloads/{DATASET}/{i}.mp4"
        (root / file).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(clips / f"{i}.mp4", root / file)
        record = EpisodeRecord(file=file, start_frame=0, num_frames=episode["frames"], fps=FPS, task=TASK, dataset=DATASET,
                               episode_index=i, camera=CAMERA)
        tasks.write_atomic(root / library.EPISODES / f"{video_id(i)}.json", record.model_dump_json(exclude_none=True))
        given = lerobot.episode_prediction(video_id(i), record, segments(GIVEN[i]), tasks.DATASET, "demo").model_dump_json()
        for folder in ("imports", "predictions"):
            tasks.write_atomic(root / folder / f"{video_id(i)}.{tasks.DATASET}.json", given)
    tasks.add(root, DATASET, TASK, CAMERA, {i: video_id(i) for i in range(len(EPISODES))}, "machine")


def free_port(asked: int | None) -> int:
    """The port asked for, or 8000, or any free one when 8000 is taken."""
    for port in [asked] if asked else [8000, 0]:
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                pass
    sys.exit(f"port {asked} is in use; leave --port out to use a free one")


def main() -> int:
    ap = argparse.ArgumentParser(prog="robocheck-demo", description="Try the robocheck review app on synthetic episodes.")
    ap.add_argument("--port", type=int, help="default: 8000, or a free port if it is taken")
    ap.add_argument("--no-browser", action="store_true", help="only print the address")
    args = ap.parse_args()
    packed = (PACKAGE / "_web" / "index.html").exists()  # the released wheel, not a clone
    web = PACKAGE / "_web" if packed else library.ROOT / "web" / "dist"
    if not (web / "index.html").exists():
        sys.exit("the web app is not built; run make install")
    if not packed and shutil.which("ffmpeg") is None:
        sys.exit("ffmpeg is not installed; get it from ffmpeg.org or your package manager, or use the released demo, "
                 "which needs none")
    port = free_port(args.port)

    import uvicorn

    from .server import create_app

    with tempfile.TemporaryDirectory(prefix="robocheck-demo-") as tmp:
        root = Path(tmp)
        if not packed:
            make_clips(root / "clips")
        fill(root, PACKAGE / "_demo" if packed else root / "clips")
        url = f"http://127.0.0.1:{port}"
        print(f"robocheck demo: {url}\n{len(EPISODES)} short episodes, {MISTAKES} label mistakes to find and fix. "
              "Ctrl-C ends the demo and deletes its files.", flush=True)
        server = uvicorn.Server(uvicorn.Config(create_app(root, web_dir=web, demo=MISTAKES), host="127.0.0.1", port=port,
                                               log_level="warning"))
        if not args.no_browser:
            import threading

            threading.Timer(1, webbrowser.open, [url]).start()
        server.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
