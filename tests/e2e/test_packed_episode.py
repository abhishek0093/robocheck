"""A packed LeRobot file in the browser: two episodes in one 20 fps file, each reviewed from its own first frame and
never played into the other (eng T6, R17)."""
import json
import socket
import subprocess
from types import SimpleNamespace

import pytest
from playwright.sync_api import Page, expect

from robocheck.accounts import Accounts
from robocheck.server import create_app

from .conftest import REPO, LiveServer
from .test_review_app import select_row, sign_in, wait_paused

pytestmark = pytest.mark.e2e
FPS, FILE = 20, "videos/file-000.mp4"
EPISODES = {"ep0": (0, 120), "ep1": (120, 180)}  # (first frame in the file, frames): file frames [0, 120) and [120, 300)


@pytest.fixture
def packed(tmp_path, clip):  # clip only gates on ffmpeg and the built web app
    for d in ("episodes", "predictions", "videos", "web"):
        (tmp_path / d).mkdir()
    (tmp_path / "web" / "dist").symlink_to(REPO / "web" / "dist")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate={FPS}",
                    "-frames:v", "300", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "20", "-movflags", "+faststart",
                    str(tmp_path / FILE)], check=True)
    for i, (name, (start, n)) in enumerate(EPISODES.items()):
        (tmp_path / "episodes" / f"owner__packed__{name}.json").write_text(json.dumps(
            {"file": FILE, "start_frame": start, "num_frames": n, "fps": FPS, "task": "Fold the towel",
             "dataset": "owner/packed", "episode_index": i}))
        cut = n // 3
        (tmp_path / "predictions" / f"owner__packed__{name}.seed-test.json").write_text(json.dumps(
            {"video_id": f"owner__packed__{name}", "model": "seed-test", "version": "1", "segments": [
                {"level": "episode", "start_frame": 0, "end_frame": n, "text": "Fold the towel"},
                {"level": "subtask", "start_frame": 0, "end_frame": cut, "text": "Grasp the towel."},
                {"level": "subtask", "start_frame": cut, "end_frame": n, "text": "Fold the towel."}]}))
    accounts = Accounts(tmp_path / "app.db")
    accounts.add_user("ann", "pw-ann")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    live = LiveServer(create_app(tmp_path, accounts), port)
    live.start()
    yield SimpleNamespace(url=live.url, root=tmp_path)
    live.stop()


def open_episode(page: Page, server, label: str):
    sign_in(page, server)
    page.locator(".video-item", has_text=label).click()
    expect(page.locator(".ehead")).to_have_text("Subtask 1.1")


def video_time(page: Page) -> float:
    return page.evaluate("document.querySelector('video').currentTime")


def test_second_episode_opens_on_its_own_first_frame_and_plays_its_own_frames(page: Page, packed):
    open_episode(page, packed, "ep 1")
    expect(page.locator(".picker")).to_contain_text("packed · ep 1")
    expect(page.locator(".fbar .fr")).to_have_text("frame 0 / 180")
    page.wait_for_function("() => document.querySelector('video').readyState >= 2")
    assert abs(video_time(page) - 120.5 / FPS) <= 1 / FPS  # file frame 120, not the other episode's frame 0
    page.evaluate("""() => { const v = document.querySelector('video'); window.__starts = [];
      v.addEventListener('playing', () => window.__starts.push(v.currentTime)); }""")
    select_row(page, "Subtask 1.2")  # episode frames 60-180
    page.wait_for_function("() => window.__starts.length > 0")
    paused_at = wait_paused(page)
    assert abs(page.evaluate("window.__starts[0]") - (120 + 60.5) / FPS) <= 1 / FPS
    expect(page.locator(".fbar .fr b")).to_have_text("179")
    assert abs(paused_at - (120 + 179.5) / FPS) <= 1 / FPS


def test_playing_past_a_subtask_stops_on_the_episodes_last_frame_not_in_the_next_episode(page: Page, packed):
    open_episode(page, packed, "ep 0")
    select_row(page, "Subtask 1.1")  # frames 0-40: plays, then pauses on frame 39
    expect(page.locator(".fbar .fr b")).to_have_text("39", timeout=15000)
    page.wait_for_function("() => document.querySelector('video').paused")
    page.keyboard.press("ArrowRight")  # past the subtask's end, so Space plays Subtask 1.2 instead of replaying it
    expect(page.locator(".fbar .fr b")).to_have_text("40")
    page.keyboard.press("Space")
    expect(page.locator(".ehead")).to_have_text("Subtask 1.2")
    paused_at = wait_paused(page)
    expect(page.locator(".fbar .fr b")).to_have_text("119")
    assert paused_at < 120 / FPS  # file frame 120 is the next episode's first frame
