"""The demo (robocheck/demo.py): its data folder, its deliberate mistakes, and the server without accounts."""
import socket

import pytest
from fastapi.testclient import TestClient

from robocheck import demo, lerobot, overview, reviews, tasks
from robocheck.models import EpisodeRecord, PredictedSegment
from robocheck.server import create_app


@pytest.fixture
def root(tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    for i in range(len(demo.EPISODES)):
        (clips / f"{i}.mp4").write_bytes(b"clip")
    demo.fill(tmp_path / "data", clips)
    return tmp_path / "data"


def finished(root, i):
    """Episode i's review with the steps that really happen."""
    record = EpisodeRecord.model_validate_json((root / "episodes" / f"{demo.video_id(i)}.json").read_text())
    steps = [PredictedSegment(level="subtask", start_frame=a, end_frame=b, text=t) for a, b, t in demo.STEPS[i]]
    return reviews.from_prediction(lerobot.episode_prediction(demo.video_id(i), record, steps, "x", "1"), record.num_frames,
                                   demo.FPS, "x.json")


def test_the_labels_hold_the_mistakes_the_demo_promises(root):
    found = [overview.label_errors(overview.given_labels(root, demo.video_id(i)), finished(root, i)) for i in range(3)]
    assert [[k for k, _, _ in f] for f in found] == [
        ["wrong_name"], ["boundary", "missed"], ["boundary", "boundary", "invented"]]  # one early edge, two labels
    assert demo.MISTAKES == 4  # places to fix: a name, a missed step, an edge, an invented step


@pytest.mark.parametrize("i", range(3))
def test_what_the_clip_shows_is_what_the_true_steps_say(i):
    episode = demo.EPISODES[i]
    assert demo.STEPS[i][-1][1] == episode["frames"]
    for n, (_, home, arrive, lift, _, drop) in enumerate(episode["blocks"]):
        pick, place = demo.STEPS[i][2 * n], demo.STEPS[i][2 * n + 1]
        assert pick[1] == place[0] == lift and (n == 1 or place[1] == drop)
        assert demo.positions(episode, lift - 1)[2][n] == home
        for f in range(lift, drop):  # a block moves only in the closed gripper
            at, closed, blocks = demo.positions(episode, f)
            assert closed and blocks[n] == at
        assert not demo.positions(episode, drop)[1]
    assert demo.draw(episode, 0).shape == (demo.H, demo.W, 3)


def test_the_demo_opens_without_an_account_and_trains_nothing(root):
    client = TestClient(create_app(root, demo=demo.MISTAKES), base_url="http://127.0.0.1")
    assert client.get("/api/me").json() == {"username": "you", "demo": 4}
    assert len(client.get("/api/videos").json()) == 3
    key = tasks.key(demo.DATASET, demo.TASK, demo.CAMERA)
    r = client.post("/api/run", json={"key": key})
    assert r.status_code == 409 and "does not train" in r.text
    assert client.get(f"/api/tasks/{key}").status_code == 200


def test_without_the_demo_the_api_still_needs_an_account(root):
    client = TestClient(create_app(root), base_url="http://127.0.0.1")
    assert client.get("/api/me").json() == {"username": None, "demo": None}
    assert client.get("/api/videos").status_code == 401


def test_a_taken_port_is_named_and_the_default_moves_on():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        taken = s.getsockname()[1]
        with pytest.raises(SystemExit, match=f"port {taken} is in use"):
            demo.free_port(taken)
    assert demo.free_port(None) > 0
