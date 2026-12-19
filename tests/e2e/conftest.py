"""A live review server on a temporary data folder, for the browser tests (eng review D9).

The folder holds a 20 s synthetic ffmpeg clip (600 frames at 30 fps) as video vid_00000, a
hand-written prediction file, a second video vid_00001 with no video file, and the same clip as
vid_00002 whose prediction leaves gaps (inside an episode, inside a cycle, after every cycle) for
the idle tests, and the clip once more as vid_00003 with no prediction file (an empty outline). The built
web app (web/dist) is linked in, so the tests drive the same page reviewers use.
"""
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn

from robocheck.accounts import Accounts
from robocheck.server import create_app

REPO = Path(__file__).resolve().parents[2]
VIDEO = "vid_00000"
PREDICTION = {"video_id": VIDEO, "model": "seed-test", "version": "1", "segments": [
    {"level": "cycle", "start_frame": 0, "end_frame": 600, "text": "Pack shirts"},
    {"level": "episode", "start_frame": 0, "end_frame": 300, "text": "Pack one shirt"},
    {"level": "subtask", "start_frame": 0, "end_frame": 90, "text": "Pick up a polybag"},
    {"level": "subtask", "start_frame": 90, "end_frame": 180, "text": "Insert the shirt"},
    {"level": "subtask", "start_frame": 180, "end_frame": 300, "text": "Seal the bag"},
    {"level": "episode", "start_frame": 300, "end_frame": 600, "text": "Pack one shirt"},
    {"level": "subtask", "start_frame": 300, "end_frame": 450, "text": "Pick up a polybag"},
    {"level": "subtask", "start_frame": 450, "end_frame": 600, "text": "Insert the shirt"},
]}
GAPS = "vid_00002"
GAPS_PREDICTION = {"video_id": GAPS, "model": "seed-test", "version": "1", "segments": [
    {"level": "cycle", "start_frame": 0, "end_frame": 300, "text": "Pack shirts"},
    {"level": "episode", "start_frame": 0, "end_frame": 120, "text": "Pack one shirt"},
    {"level": "subtask", "start_frame": 0, "end_frame": 50, "text": "Pick up a polybag"},   # gap 50-80 in the episode
    {"level": "subtask", "start_frame": 80, "end_frame": 120, "text": "Seal the bag"},     # gap 120-180 in the cycle
    {"level": "episode", "start_frame": 180, "end_frame": 300, "text": "Pack one shirt"},
    {"level": "subtask", "start_frame": 180, "end_frame": 300, "text": "Pick up a polybag"},  # 300-600: no cycle
]}

EMPTY = "vid_00003"


class Clock:
    def __init__(self):
        self.t = time.time()

    def __call__(self):
        return self.t


class LiveServer:
    """uvicorn in a thread; stop() and start() again on the same port simulate a server restart."""

    def __init__(self, app, port):
        self.app, self.port = app, port
        self.url = f"http://127.0.0.1:{port}"

    def start(self):
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started:
            if time.time() > deadline:
                raise RuntimeError("review server did not start")
            time.sleep(0.05)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)


@pytest.fixture(scope="session")
def clip(tmp_path_factory):
    missing = ("needs ffmpeg" if shutil.which("ffmpeg") is None
               else "web app not built; run make install" if not (REPO / "web" / "dist" / "index.html").exists()
               else None)
    if missing and os.environ.get("CI"):  # on CI, skipping would pass the browser tests with none of them run
        pytest.fail(missing)
    if missing:
        pytest.skip(missing)
    path = tmp_path_factory.mktemp("clip") / "clip.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc2=size=320x240:rate=30", "-frames:v", "600", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-g", "30", "-movflags", "+faststart", str(path)], check=True)
    return path


@pytest.fixture
def server(tmp_path, clip):
    for d in ("egocentric_sample", "predictions", "web"):
        (tmp_path / d).mkdir()
    (tmp_path / "web" / "dist").symlink_to(REPO / "web" / "dist")
    (tmp_path / "egocentric_sample" / f"{VIDEO}.json").write_text(
        json.dumps({"factory_id": "factory_t", "worker_id": "worker_t", "fps": 30.0, "num_frames": 600}))
    (tmp_path / "egocentric_sample" / "vid_00001.json").write_text(
        json.dumps({"factory_id": "factory_t", "worker_id": "worker_t"}))
    shutil.copy(clip, tmp_path / "egocentric_sample" / f"{VIDEO}.mp4")
    (tmp_path / "egocentric_sample" / f"{GAPS}.json").write_text(
        json.dumps({"factory_id": "factory_t", "worker_id": "worker_t", "fps": 30.0, "num_frames": 600}))
    shutil.copy(clip, tmp_path / "egocentric_sample" / f"{GAPS}.mp4")
    (tmp_path / "predictions" / f"{GAPS}.seed-test.json").write_text(json.dumps(GAPS_PREDICTION))
    (tmp_path / "egocentric_sample" / f"{EMPTY}.json").write_text(
        json.dumps({"factory_id": "factory_t", "worker_id": "worker_t", "fps": 30.0, "num_frames": 600}))
    shutil.copy(clip, tmp_path / "egocentric_sample" / f"{EMPTY}.mp4")
    (tmp_path / "predictions" / f"{VIDEO}.seed-test.json").write_text(json.dumps(PREDICTION))

    clock = Clock()
    accounts = Accounts(tmp_path / "app.db", clock=clock)
    accounts.add_user("ann", "pw-ann")
    accounts.add_user("bo", "pw-bo")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    live = LiveServer(create_app(tmp_path, accounts), port)
    live.start()
    yield SimpleNamespace(url=live.url, root=tmp_path, clock=clock, live=live,
                          reviews=tmp_path / "reviews" / f"{VIDEO}.json")
    if live.thread.is_alive():
        live.stop()
