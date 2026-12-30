"""Labelling from scratch with a stand-in for the AI model: the guide, the checks on an answer, the runs and the command."""
import json
import shutil
import subprocess

import numpy as np
import pytest

from robocheck import cli, label, llm, stills, tasks
from robocheck.models import PredictionFile

FPS, TASK = 20, "Stack the cups"
GUIDE = """# Labelling guide

## What the videos show
A robot arm stacks two cups.

## Steps

### pick up cup
Starts when the gripper moves to the cup.

### stack cup
Starts when the cup leaves the table.
"""
GOOD = {"steps": [{"name": "pick up cup", "start": 0.5}, {"name": "stack cup", "start": 1.0}]}


# ---------------------------------------------------------------- the guide

def test_a_guide_gives_its_step_names_and_its_whole_text():
    guide = label.parse_guide(GUIDE, "g.md")
    assert guide.steps == ["pick up cup", "stack cup"] and guide.text == GUIDE


@pytest.mark.parametrize("change, problem", [
    (("A robot arm stacks two cups.", ""), "g.md: write what the videos show"),
    (("## Steps", "## Other"), "g.md: list the steps"),
    (("### stack cup", "### pick  up cup"), "g.md: listed twice: pick up cup"),
    (("### stack cup", "### second step name"), "g.md: give every step its name"),
])
def test_an_unfinished_guide_says_what_is_missing(change, problem):
    with pytest.raises(ValueError, match=problem):
        label.parse_guide(GUIDE.replace(*change), "g.md")


def test_the_empty_guide_can_not_be_used_as_it_is():
    with pytest.raises(ValueError):
        label.parse_guide(label.template(TASK), "g.md")


# ---------------------------------------------------------------- the answer

def test_a_step_lasts_until_the_next_one_and_the_last_to_the_end():
    got = label.segments(GOOD, ["pick up cup", "stack cup"], FPS, 40)
    assert [(s.start_frame, s.end_frame, s.text) for s in got] == [(10, 20, "pick up cup"), (20, 40, "stack cup")]


@pytest.mark.parametrize("steps, problem", [
    ([], "it lists no steps"),
    (None, "it lists no steps"),
    ([("wave", 0)], "step 1: 'wave' is not one of the listed step names"),
    ([("pick up cup", 2.0)], r"step 1: starts at 2.0 s, outside the episode \(0 to 2.0 s\)"),
    ([("pick up cup", -1)], "outside the episode"),
    ([("pick up cup", 1.0), ("stack cup", 1.01)], "step 2: starts at 1.01 s, not after the step before it"),
    ([("pick up cup", "1")], "step 1: the start '1' is not a time"),
    ([("pick up cup", float("nan"))], "is not a time"),
    ([("wave", 0), ("stack cup", 9)], "step 1: .*; step 2: "),
])
def test_an_answer_that_breaks_a_rule_is_refused_with_every_reason(steps, problem):
    data = {"steps": steps and [{"name": n, "start": s} for n, s in steps]}
    with pytest.raises(llm.BadAnswer, match=problem):
        label.segments(data, ["pick up cup", "stack cup"], FPS, 40)


# ---------------------------------------------------------------- the pictures

def test_sampled_frames_start_at_the_first_and_end_at_the_last():
    assert stills.sample_frames(41, 20, 2) == [0, 10, 20, 30, 40]
    assert stills.sample_frames(45, 20, 2) == [0, 10, 20, 30, 40, 44]
    assert stills.sample_frames(1, 20, 2) == [0]
    assert max(stills.sample_frames(1000, 30000 / 1001, 2)) == 999


def test_the_time_is_written_on_the_picture():
    tile = np.full((60, 200, 3), 90, np.uint8)
    seen = stills.stamp(tile, 1.7, scale=1)[1:8, :, 0]
    for i, c in enumerate("1.7"):
        assert np.array_equal(seen[:, 1 + 7 * i:6 + 7 * i] == 255, stills.DIGITS[c])
    assert (tile == 90).all()
    assert stills.stamp(tile[:5, :5], 100.0).shape == (5, 5, 3)  # a tile smaller than the time


# ---------------------------------------------------------------- runs

@pytest.fixture
def root(tmp_path):
    """Six 2 s episodes packed in one file, the first imported task of the data folder; episode 3 is a test episode."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("needs ffmpeg")
    (tmp_path / "episodes").mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=160x120:rate={FPS}", "-frames:v", "240",
                    "-pix_fmt", "yuv420p", str(tmp_path / "v.mp4")], check=True)
    for i in range(6):
        (tmp_path / "episodes" / f"e{i}.json").write_text(json.dumps(
            {"file": "v.mp4", "start_frame": 40 * i, "num_frames": 40, "fps": FPS, "task": TASK, "dataset": "me/cups",
             "episode_index": i, "camera": "cam"}))
    return tmp_path


@pytest.fixture
def key(root):
    task = tasks.add(root, "me/cups", TASK, "cam", {i: f"e{i}" for i in range(6)})
    tasks.write_atomic(label.guide_path(root, task.key), GUIDE)
    return task.key


@pytest.fixture
def ai(monkeypatch):
    """A stand-in for llm.ask: gives .replies in turn (an exception is raised), then GOOD for ever."""
    def ask(model, system, parts, schema):
        ask.asked.append(parts)
        reply = ask.replies.pop(0) if ask.replies else GOOD
        if isinstance(reply, BaseException):
            raise reply
        return llm.Answer(reply, "claude-opus-5-6", 1000, 100)
    ask.asked, ask.replies = [], []
    monkeypatch.setattr(llm, "ask", ask)
    return ask


def command(monkeypatch, root, *args, answer=None):
    said = []
    monkeypatch.setattr("builtins.input", lambda text: said.append(text) or answer)
    monkeypatch.setattr("sys.argv", ["robocheck", "label", "me/cups", "--task", TASK, "--root", str(root), *args])
    code = cli.main()
    assert bool(said) == (answer is not None)
    return code


# ---------------------------------------------------------------- the app

@pytest.fixture
def client(root, key, tmp_path_factory, monkeypatch):
    """The app, signed in, with an empty HOME and a stand-in for Anthropic's check of a key."""
    from fastapi.testclient import TestClient

    from robocheck.accounts import Accounts
    from robocheck.server import create_app

    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))
    monkeypatch.setattr(llm, "save_claude_key", lambda k: llm.save_key(llm.ANTHROPIC, k))
    accounts = Accounts(root / "app.db")
    accounts.add_user("ann", "pw-ann")
    client = TestClient(create_app(root, accounts), base_url="http://127.0.0.1")
    client.app_of = lambda **kw: TestClient(create_app(root, accounts, **kw), base_url="http://127.0.0.1")
    client.post("/api/login", json={"username": "ann", "password": "pw-ann"})
    return client


def test_a_pasted_key_turns_labelling_on_and_never_comes_back(root, key, client):
    url = f"/api/tasks/{key}/label"
    before = client.get(url).json()
    assert not before["key_saved"] and before["episodes"] == [0, 1, 2, 4] and before["cost"] > 0 and before["last"] is None
    assert client.post(url, json={"episodes": [0]}).json()["detail"]["message"] == "Paste an Anthropic API key first"
    answers = [client.put("/api/claude-key", json={"api_key": "not-a-real-key"}), client.get(url), client.get(f"/api/tasks/{key}"),
               client.get("/api/run")]
    assert answers[0].status_code == 204 and answers[1].json()["key_saved"]
    assert not any("not-a-real-key" in a.text for a in answers)
    assert not any(b"not-a-real-key" in p.read_bytes() for p in root.rglob("*") if p.is_file())
    assert client.delete("/api/claude-key").status_code == 204 and not client.get(url).json()["key_saved"]


def test_a_refused_key_says_why(client, monkeypatch):
    def refuse(key):
        raise llm.CantAsk("refused the API key")
    monkeypatch.setattr(llm, "save_claude_key", refuse)
    r = client.put("/api/claude-key", json={"api_key": "x"})
    assert r.status_code == 409 and r.json()["detail"]["message"] == "refused the API key" and llm.saved_keys() == {}


def test_the_demo_and_people_not_signed_in_reach_neither_the_key_nor_claude(root, key, client):
    llm.save_key(llm.ANTHROPIC, "kept")
    calls = [("PUT", "/api/claude-key", {"api_key": "x"}), ("DELETE", "/api/claude-key", None), ("GET", f"/api/tasks/{key}/label", None),
             ("PUT", f"/api/tasks/{key}/guide", {"text": "x"}), ("POST", f"/api/tasks/{key}/label", {"episodes": [0]})]
    for app, status in ((client.app_of(), 401), (client.app_of(demo=4), 409)):
        assert [app.request(m, url, json=body).status_code for m, url, body in calls] == [status] * 5
    assert llm.saved_keys() == {llm.ANTHROPIC: "kept"} and label.guide_path(root, key).read_text() == GUIDE


def test_the_page_starts_only_the_episodes_it_named_with_a_finished_guide(root, key, client, monkeypatch):
    from robocheck import learn

    started = []
    monkeypatch.setattr(learn, "spawn", lambda root, key, module, log, extra, **about: started.append((module, extra, about)))
    llm.save_key(llm.ANTHROPIC, "k")
    url = f"/api/tasks/{key}/label"
    page = client.put(f"/api/tasks/{key}/guide", json={"text": label.template(TASK)}).json()
    assert page["guide"] == label.template(TASK) and "write what the videos show" in page["guide_problem"]
    assert "write what the videos show" in client.post(url, json={"episodes": [0]}).json()["detail"]["message"]
    assert client.put(f"/api/tasks/{key}/guide", json={"text": GUIDE}).json()["guide_problem"] is None
    assert [client.post(url, json={"episodes": e}).status_code for e in ([], [0, 9])] == [422, 422] and started == []
    assert client.post(url, json={"episodes": [0, 4]}).status_code == 200
    assert started == [("robocheck.label", ["0", "4"], {"kind": "label"})]
    assert client.get("/api/tasks/nope/label").status_code == 404


def test_the_page_tells_how_the_last_run_went(root, key, client, ai):
    ai.replies = [llm.NoAnswer("Claude declined")]
    task = tasks.load(root, key)
    label.run(root, task, label.choose(root, task, None, False), label.read_guide(root, key), llm.Model())
    state = client.get("/api/run").json()
    assert (state["status"], state["kind"], state["drafted"], state["failed"]) == ("done", "label", 3, 1)
    page = client.get(f"/api/tasks/{key}/label").json()
    last = page["last"]
    assert (last["number"], last["drafted"], last["cost"], last["stopped"]) == (1, 3, pytest.approx(3 * 0.006), None) and last["started"] > 0
    assert last["episodes"] == [{"episode": 0, "state": "failed", "why": "Claude declined"}] + [
        {"episode": i, "state": "drafted", "steps": 2} for i in (1, 2, 4)]
    assert page["episodes"] == [0, 3, 5] and not page["pilot"]  # now all that is left, test episodes too


def test_a_run_that_drafted_nothing_is_not_a_first_try(root, key, client, ai):
    ai.replies = [llm.CantAsk("no credit")]
    task = tasks.load(root, key)
    with pytest.raises(llm.CantAsk):
        label.run(root, task, label.choose(root, task, None, False), label.read_guide(root, key), llm.Model())
    page = client.get(f"/api/tasks/{key}/label").json()
    assert page["pilot"] and page["episodes"] == [0, 1, 2, 4] and page["last"]["stopped"] == "no credit"
    assert [e["state"] for e in page["last"]["episodes"]] == ["left"] * 4


def test_a_run_from_the_app_is_a_process_that_says_how_it_ended(root, key, client):
    """No key is saved, so the process stops before it could send anything."""
    import time

    from robocheck import learn

    learn.spawn(root, key, "robocheck.label", root / "labelling" / key / "log.txt", ["0"], kind="label")
    for _ in range(200):
        if (state := learn.state(root))["status"] != "running":
            break
        time.sleep(0.1)
    assert (state["status"], state["kind"], state["log"]) == ("failed", "label", f"labelling/{key}/log.txt"), \
        (root / "labelling" / key / "log.txt").read_text()
    assert "no Anthropic API key" in state["error"] and drafted(root, key) == []


def drafted(root, key, n=1):
    return sorted(p.name for p in (root / "labelling" / key / str(n)).glob("*.ai*.json"))


def test_a_pilot_drafts_four_episodes_that_are_not_test_ones(root, key, ai, monkeypatch, capsys):
    assert command(monkeypatch, root, answer="y") == 0
    assert drafted(root, key) == [f"e{i}.ai1.json" for i in (0, 1, 2, 4)]
    pred = PredictionFile.model_validate_json((root / "labelling" / key / "1" / "e1.ai1.json").read_text())
    assert [(s.level, s.start_frame, s.end_frame, s.text) for s in pred.segments] == [
        ("episode", 0, 40, TASK), ("subtask", 10, 20, "pick up cup"), ("subtask", 20, 40, "stack cup")]
    assert (pred.video_id, pred.model, pred.version) == ("e1", "claude-opus-5-6", "ai1")
    assert (root / "labelling" / key / "1" / "guide.md").read_text() == GUIDE
    guide, caption, picture, end = ai.asked[0]
    assert GUIDE.strip() in guide and caption == "Sheet 1 of 1: 0.0 s to 1.9 s" and picture[:2] == b"\xff\xd8"
    assert "2.0 s long" in end
    assert ai.asked[0][2] != ai.asked[1][2]  # each episode's own frames
    said = capsys.readouterr().out
    assert "4 episodes, 0.1 minutes of video, with claude-opus-5-6 at https://" in said and "This uploads still frames" in said
    assert "4 drafted, 0 failed (AI draft 1); 4,000 tokens in, 400 out, $0.02 at list price" in said
    assert [d.label for d in tasks.drafts(root, "e0", tasks.load(root, key))] == ["AI draft 1"]

    (root / "reviews").mkdir()
    (root / "reviews" / "e5.json").write_text("{}")
    assert command(monkeypatch, root, "--rest", "--yes") == 0  # only the test episode is left
    assert drafted(root, key, 2) == ["e3.ai2.json"]
    assert command(monkeypatch, root, "--rest", "--yes") == 0
    assert "Nothing to draft" in capsys.readouterr().out and tasks.ai_runs(root, key) == [1, 2]


@pytest.mark.parametrize("answer", ["", "n"])
def test_nothing_is_sent_or_written_without_a_yes(root, key, ai, monkeypatch, capsys, answer):
    assert command(monkeypatch, root, answer=answer) == 0
    assert "Nothing was sent." in capsys.readouterr().out and ai.asked == [] and not (root / "labelling").exists()


def test_a_server_on_this_computer_uploads_nothing_and_says_so(root, key, ai, monkeypatch, capsys):
    command(monkeypatch, root, "--server", "http://localhost:1/v1", "--model", "qwen", answer="n")
    said = capsys.readouterr().out
    assert "nothing is uploaded" in said and "uploads" not in said and "$" not in said


def test_a_bad_answer_is_asked_for_once_more_with_the_reason(root, key, ai, monkeypatch):
    ai.replies = [{"steps": [{"name": "wave", "start": 0}]}]
    assert command(monkeypatch, root, "--episodes", "2", "--yes") == 0
    assert "'wave' is not one of the listed step names" in ai.asked[1][-1] and ai.asked[1][:-1] == ai.asked[0]
    run = json.loads((root / "labelling" / key / "1" / "run.json").read_text())
    assert run["drafted"]["e2"] == {"model": "claude-opus-5-6", "steps": 2, "tries": 2, "tokens_in": 2000, "tokens_out": 200}


def test_an_episode_without_a_usable_answer_is_reported_never_filled_in(root, key, ai, monkeypatch, capsys):
    ai.replies = [llm.BadAnswer("the answer is not JSON"), {"steps": []}, llm.NoAnswer("the model declined")]
    assert command(monkeypatch, root, "--yes") == 1
    said = capsys.readouterr().out
    assert "episode 0: FAILED, no usable answer in two tries: it lists no steps" in said
    assert "episode 1: FAILED, the model declined" in said and "2 drafted, 2 failed" in said
    assert drafted(root, key) == ["e2.ai1.json", "e4.ai1.json"]
    assert set(json.loads((root / "labelling" / key / "1" / "run.json").read_text())["failed"]) == {"e0", "e1"}


@pytest.mark.parametrize("end, says", [(llm.CantAsk("no connection"), "label STOPPED: no connection"),
                                       (KeyboardInterrupt(), "label stopped")])
def test_drafts_written_before_a_stop_are_kept(root, key, ai, monkeypatch, end, says):
    ai.replies = [GOOD, end]
    with pytest.raises(SystemExit, match=says):
        command(monkeypatch, root, "--yes")
    assert drafted(root, key) == ["e0.ai1.json"] and len(ai.asked) == 2
    assert command(monkeypatch, root, "--yes") == 0  # goes on with those left
    assert drafted(root, key, 2) == [f"e{i}.ai2.json" for i in (1, 2, 4, 5)]


def test_the_first_time_an_empty_guide_is_written_and_an_unfinished_one_refused(root, key, ai, monkeypatch, capsys):
    path = label.guide_path(root, key)
    path.unlink()
    assert command(monkeypatch, root) == 0
    assert "Fill it in" in capsys.readouterr().out and path.read_text() == label.template(TASK)
    with pytest.raises(SystemExit, match="label FAILED: guides/.*write what the videos show"):
        command(monkeypatch, root)
    assert path.read_text() == label.template(TASK) and ai.asked == []


def test_one_run_at_a_time_and_only_imported_episodes(root, key, ai, monkeypatch):
    from robocheck import learn

    with pytest.raises(SystemExit, match="not imported for this task: episodes 9"):
        command(monkeypatch, root, "--episodes", "9", "--yes")
    with learn.take_lock(root), pytest.raises(SystemExit, match="a run is already on"):
        command(monkeypatch, root, "--yes")
    assert ai.asked == []


def test_the_picture_estimate_counts_what_is_sent(root, key):
    from robocheck import library

    record = library.read_record(root, "e0")
    parts = [p for p in label.question(root, record, label.read_guide(root, key)) if isinstance(p, bytes)]
    done = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "json", "-f", "mjpeg", "-"],
                          input=parts[0], capture_output=True, check=True)
    size = json.loads(done.stdout)["streams"][0]
    assert len(parts) == 1
    assert label.picture_tokens(root, [record]) == -(-size["width"] // 28) * -(-size["height"] // 28)


def test_a_folder_of_videos_is_set_up_for_labelling(root, tmp_path_factory, monkeypatch, capsys):
    mine = tmp_path_factory.mktemp("mine")
    shutil.copy(root / "v.mp4", mine / "one.mp4")
    run = lambda name: monkeypatch.setattr("sys.argv", [  # noqa: E731
        "robocheck", "from-videos", str(mine), name, "--task", "Wave", "--root", str(root)]) or cli.main()
    assert run("me/waves") == 0 and "1 videos linked as me/waves" in capsys.readouterr().out
    task = next(t for t in tasks.load_all(root).values() if t.dataset == "me/waves")
    assert [e.video_id for e in task.episodes] == ["me__waves__ep000000__video"]
    for bad in ("waves", "../waves", "me/..", "a/b/c"):
        with pytest.raises(SystemExit, match="name the new dataset like me/cups"):
            run(bad)
