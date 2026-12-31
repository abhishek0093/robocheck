"""Labelling through the API end to end: the real SDK and the real background process against a stand-in for Anthropic's
API (claude_server.py)."""
import shutil
import time

import pytest

from claude_server import KEY, NO_CREDIT, ClaudeServer, use
from robocheck import add_data, from_videos, label, learn, llm, tasks
from test_from_videos import clip

pytest.importorskip("anthropic")
pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
GUIDE = "# Guide\n\n## What the videos show\nAn arm.\n\n## Steps\n\n### pick\nAt the start.\n\n### place\nAt the cup.\n"
GOOD = {"steps": [{"name": "pick", "start": 0}, {"name": "place", "start": 0.5}]}


@pytest.fixture
def claude(tmp_path, monkeypatch):
    server = ClaudeServer([GOOD])
    use(server, tmp_path / "home", monkeypatch)
    yield server
    server.close()


@pytest.fixture
def task(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    for i in range(3):
        clip(tmp_path / "mine" / f"{i}.mp4", 20 + 10 * i)
    add_data.add_videos(root, tmp_path / "mine", "me/cups", "Stack")
    key = tasks.key("me/cups", "Stack", from_videos.CAMERA)
    tasks.write_atomic(label.guide_path(root, key), GUIDE)
    return root, key


def draft(root, key, episodes=(0, 1, 2)):
    label.start(root, key, list(episodes))
    for _ in range(600):
        state = learn.state(root)
        if state["status"] != "running":
            return state, label.page(root, tasks.load(root, key))
        time.sleep(0.05)
    raise AssertionError(state)


def test_a_key_is_saved_only_when_it_works(claude):
    with pytest.raises(llm.CantAsk, match="refused the API key"):
        llm.save_claude_key("wrong-key")
    assert llm.saved_keys() == {}
    llm.save_claude_key(f" {KEY}\n")
    assert llm.saved_keys() == {claude.url: KEY} and llm.keys_file().stat().st_mode & 0o077 == 0
    assert claude.requests == []  # no video, no question


def test_drafts_come_from_the_answers_and_the_key_is_nowhere_in_the_data_folder(claude, task):
    root, key = task
    llm.save_claude_key(KEY)
    claude.answers = [GOOD, {"steps": [{"name": "wave", "start": 0}]}, GOOD, "refusal"]  # the second episode needs two tries
    state, page = draft(root, key)
    assert (state["status"], state["drafted"], state["failed"]) == ("done", 2, 1), state
    assert claude.problems == []
    assert [(e["episode"], e["state"], e.get("steps"), e.get("why")) for e in page["last"]["episodes"]] == [
        (0, "drafted", 2, None), (1, "drafted", 2, None), (2, "failed", None, "the model declined to label this episode")]
    assert page["last"]["cost"] == pytest.approx(3 * (1000 * 4 + 100 * 20) / 1e6)
    again = claude.requests[2]["messages"][0]["content"][-1]["text"]
    assert "'wave' is not one of the listed step names" in again and "wave" in again
    found = tasks.load(root, key)
    got = tasks.read_draft(tasks.drafts(root, found.episodes[0].video_id, found)[0], found.episodes[0].video_id)
    assert [(s.start_frame, s.end_frame, s.text) for s in got.segments if s.level == "subtask"] == [(0, 10, "pick"), (10, 20, "place")]
    assert not [p for p in root.rglob("*") if p.is_file() and KEY.encode() in p.read_bytes()]


@pytest.mark.parametrize("answer, says", [(NO_CREDIT, "no API credit"), ((401, "authentication_error", "no"), "refused the API key"),
                                          ((404, "not_found_error", "no"), "has no model called")])
def test_a_run_that_cannot_go_on_keeps_its_drafts_and_says_why(claude, task, answer, says):
    root, key = task
    llm.save_claude_key(KEY)
    claude.answers = [GOOD, answer]
    state, page = draft(root, key)
    assert state["status"] == "failed" and says in state["error"]
    assert [e["state"] for e in page["last"]["episodes"]] == ["drafted", "left", "left"] and says in page["last"]["stopped"]


def test_an_answer_that_breaks_off_is_asked_for_once_more(claude, task):
    root, key = task
    llm.save_claude_key(KEY)
    claude.answers = ["drop", GOOD, "drop"]
    state, page = draft(root, key, [0, 1])
    assert (state["status"], state["drafted"], len(claude.requests)) == ("done", 1, 4)
    assert "the connection broke off" in page["last"]["episodes"][1]["why"]


def test_stop_ends_the_run_and_keeps_what_is_done(claude, task):
    root, key = task
    llm.save_claude_key(KEY)
    label.start(root, key, [0, 1, 2])
    while len(claude.requests) < 2:
        time.sleep(0.01)
    claude.hold.clear()
    learn.stop(root)
    page = label.page(root, tasks.load(root, key))
    assert learn.state(root)["status"] in ("stopped", "done")
    assert page["last"]["episodes"][0]["state"] == "drafted"


def test_a_changed_guide_is_tried_on_a_few_unreviewed_episodes(claude, task):
    root, key = task
    llm.save_claude_key(KEY)
    draft(root, key, [0, 1])
    found = tasks.load(root, key)
    assert label.page(root, found)["again"] == []
    tasks.write_atomic(label.guide_path(root, key), GUIDE + "\n## Special cases\nNone.\n")
    assert label.page(root, found)["again"] == [0, 1, 2]
    (root / "reviews").mkdir()
    (root / "reviews" / f"{found.episodes[0].video_id}.json").write_text("{}")
    assert label.page(root, found)["again"] == [1, 2]
    tasks.write_atomic(label.guide_path(root, key), "unfinished")
    assert label.page(root, found)["again"] == []
