"""A run of the learning loop, end to end on synthetic features (robocheck/learn.py)."""
import json
import time

import pytest

pytest.importorskip("torch")

from fastapi.testclient import TestClient  # noqa: E402

from robocheck import cli, features, learn, lerobot, library, names, overview, tasks  # noqa: E402
from robocheck.accounts import Accounts  # noqa: E402
from robocheck.server import create_app  # noqa: E402

from loop_data import DATASET, DIM, FRAMES, STEPS, TASK, folder, review, segments, vid  # noqa: E402


@pytest.fixture(autouse=True)
def ready(monkeypatch):
    monkeypatch.setattr(learn, "missing_packages", lambda: [])
    monkeypatch.setattr(features, "DIM", DIM)


def reviewed(root, count, **kw):
    key = folder(root, **kw).key
    for i in range(count):
        review(root, i)
    return key


def model_files(root, key):
    return tasks.model_numbers(root, key), tasks.current_model(root, key)


def test_a_run_learns_scores_and_drafts_what_has_no_review(tmp_path):
    key = reviewed(tmp_path, 4, episodes=12)  # 0, 1 and 2 train, 3 tests, 7 and 11 test later
    review(tmp_path, 4, pending=1)  # saved but unfinished: not learned from, and not drafted
    result = learn.run(tmp_path, key, updates=600)
    assert result == {"number": 1, "verdict": "few", "drafts": 5}
    assert model_files(tmp_path, key) == (1 * [1], 1)
    assert {p.name for p in (tmp_path / "models" / key / "1" / "drafts").iterdir()} == {f"{vid(i)}.model1.json" for i in (5, 6, 8, 9, 10)}
    page = overview.overview(tmp_path, key)
    assert page["scores"][-1]["scores"] == {"3": 100} and page["blocked"] == "No new reviews since Model 1"
    assert json.loads((tmp_path / "models" / key / "1" / "run.json").read_text())["trained_on"] == 3
    record = library.read_record(tmp_path, vid(5))
    draft = tasks.read_draft(tasks.drafts(tmp_path, vid(5), tasks.load(tmp_path, key))[0], vid(5))
    assert [s.text for s in draft.segments if s.level == "subtask"] == [t for _, _, t in STEPS]
    assert draft.segments[0].end_frame == record.num_frames
    assert learn.state(tmp_path)["status"] == "done"

    # A second run scores the first model on test episodes reviewed since, so both rest on the same ones.
    for i in (4, 5, 7):
        review(tmp_path, i)
    assert learn.run(tmp_path, key, updates=600)["number"] == 2
    assert [set(r["scores"]) for r in overview.overview(tmp_path, key)["scores"] if r["number"]] == [{"3", "7"}] * 2


def test_steps_of_one_name_in_a_row_stay_apart(tmp_path):
    steps = [(0, 120, "Put the red cap into the bin"), (120, 240, "Put the blue cap into the bin")]
    task = folder(tmp_path, 5, labels_by="people", steps=steps, given=steps)
    (tmp_path / "predictions" / f"{vid(4)}.dataset.json").unlink()  # the one episode nobody labelled
    for i in range(4):
        review(tmp_path, i, steps)
    listed = names.add({}, [t for _, _, t in steps], True)
    assert list(listed) == ["put cap into bin"]
    labels = learn.step_labels(overview.read_reviews(tmp_path, task)[0][vid(0)], listed)
    assert sorted(set(labels)) == [2, 3] and (labels[:30] == 2).all()
    assert learn.run(tmp_path, task.key, updates=900)["drafts"] == 1  # labels people wrote stay the draft
    found = overview.test_labels(tmp_path, task.key, 1, vid(3))
    assert [s.text for s in found.segments if s.level == "subtask"] == ["put cap into bin"] * 2


@pytest.mark.parametrize("draft, episodes, verdict, used", [
    (STEPS, 5, "few", False),  # too few test episodes to say
    (STEPS, 17, "close", False),
    ([(0, FRAMES, "place food")], 17, "better", True),
])
def test_a_first_model_takes_over_from_ai_drafts_only_when_it_is_better(tmp_path, draft, episodes, verdict, used):
    key = folder(tmp_path, episodes, given=None).key
    for i in range(episodes):
        record = library.read_record(tmp_path, vid(i))
        tasks.write_atomic(tasks.ai_path(tmp_path, key, 1, vid(i)), lerobot.episode_prediction(
            vid(i), record, segments(draft), "claude", "ai1").model_dump_json())
    for i in range(episodes - 1):
        review(tmp_path, i, draft="ai1")
    assert learn.run(tmp_path, key, updates=600)["verdict"] == verdict
    assert model_files(tmp_path, key) == ([1], 1 if used else None)
    page = overview.overview(tmp_path, key)
    assert (page["verdict"]["verdict"], page["verdict"]["old"], page["labelled"], page["to_review"]) == (verdict, "AI drafts", False, 1)
    first = lambda: tasks.drafts(tmp_path, vid(episodes - 1), tasks.load(tmp_path, key))[0].label  # noqa: E731
    assert first() == ("Model 1" if used else "AI draft 1")
    learn.use(tmp_path, key, 1)  # the user may switch at any time
    learn.run(tmp_path, key, drafts_only=True)
    assert first() == "Model 1"


def test_a_first_model_worse_than_the_datasets_labels_is_not_used(tmp_path, monkeypatch):
    key = reviewed(tmp_path, 16, episodes=17, given=STEPS)
    monkeypatch.setattr(learn, "predict", lambda *a: [])
    assert learn.run(tmp_path, key, updates=2) == {"number": 1, "verdict": "worse", "drafts": 0}
    assert model_files(tmp_path, key) == ([1], None)
    learn.use(tmp_path, key, 1)  # the reviewer may choose it anyway
    assert learn.run(tmp_path, key, drafts_only=True)["drafts"] == 1


def test_a_run_that_fails_keeps_the_last_model_and_says_why(tmp_path, monkeypatch):
    key = reviewed(tmp_path, 4)
    learn.run(tmp_path, key, updates=2)
    review(tmp_path, 4)
    from robocheck import head

    def broken(*a, **k):
        raise RuntimeError("out of memory")
    monkeypatch.setattr(head, "fit", broken)
    with pytest.raises(RuntimeError):
        learn.main(tmp_path, key)
    state = learn.state(tmp_path)
    assert (state["status"], state["error"], state["stage"]) == ("failed", "out of memory", "Training")
    assert state["log"] == learn.TERMINAL  # started from the command line: no log file to send anyone to
    assert model_files(tmp_path, key) == ([1], 1)


def test_a_stop_while_drafting_keeps_the_model_and_the_drafts_so_far(tmp_path, monkeypatch):
    key = reviewed(tmp_path, 4)
    real, calls = learn.predict, []

    def interrupted(*a):
        calls.append(1)
        if len(calls) == 3:  # one test episode, one draft, then Stop
            raise KeyboardInterrupt
        return real(*a)
    monkeypatch.setattr(learn, "predict", interrupted)
    monkeypatch.setattr(learn, "UPDATES", 2)
    monkeypatch.setattr(learn.run, "__defaults__", (False, 2, learn.TERMINAL))
    assert learn.main(tmp_path, key) == 130
    assert learn.state(tmp_path)["status"] == "stopped" and model_files(tmp_path, key) == ([1], 1)
    assert len(list((tmp_path / "models" / key / "1" / "drafts").iterdir())) == 1


def wait_for(root, stage):
    for _ in range(600):
        state = learn.state(root)
        if state and (state["stage"] == stage or state["status"] != "running"):
            return state
        time.sleep(0.05)
    raise AssertionError(f"never reached {stage}")


def client(root):
    accounts = Accounts(root / "app.db")
    if not accounts.has_users():
        accounts.add_user("me", "pw")
    c = TestClient(create_app(root, accounts), base_url="http://127.0.0.1")
    c.post("/api/login", json={"username": "me", "password": "pw"})
    return c


def test_the_button_starts_one_run_that_outlives_the_app_and_can_be_stopped(tmp_path, monkeypatch):
    key = reviewed(tmp_path, 4)
    app = client(tmp_path)
    assert app.get(f"/api/tasks/{key}").json()["blocked"] is None
    assert app.post("/api/run", json={"key": key}).status_code == 200
    try:
        assert wait_for(tmp_path, "Training")["status"] == "running", (tmp_path / learn.state(tmp_path)["log"]).read_text()
        again = app.post("/api/run", json={"key": key})
        assert (again.status_code, again.json()["detail"]["message"]) == (409, "A run is already on")
        assert "run is on" in app.post(f"/api/tasks/{key}/use", json={"number": 1}).json()["detail"]["message"]
        monkeypatch.setattr("sys.argv", ["cli", "update", DATASET, "--task", TASK, "--root", str(tmp_path)])
        with pytest.raises(SystemExit, match="already on"):
            cli.main()
        reopened = client(tmp_path)  # the app closed and opened again
        assert reopened.get("/api/run").json()["status"] == "running"
        assert (tmp_path / reopened.get("/api/run").json()["log"]).exists()
    finally:
        client(tmp_path).post("/api/run/stop", json={"key": key})
    assert learn.state(tmp_path)["status"] == "stopped"
    assert model_files(tmp_path, key) == ([], None)
    assert learn.take_lock(tmp_path) is not None


def test_run_endpoints_need_sign_in_json_and_a_known_task(tmp_path):
    key = folder(tmp_path).key
    app = client(tmp_path)
    assert app.post("/api/run", json={"key": "../x"}).status_code == 404
    assert app.get("/api/tasks/nope").status_code == 404
    assert app.post("/api/run", content=json.dumps({"key": key}), headers={"content-type": "text/plain"}).status_code == 422
    refused = app.post("/api/run", json={"key": key})
    assert (refused.status_code, refused.json()["detail"]["message"]) == (409, "Review 4 more episodes to train the first model")
    app.cookies.clear()
    for method, url in (("post", "/api/run"), ("post", "/api/run/stop"), ("post", f"/api/tasks/{key}/use"),
                        ("get", "/api/run"), ("get", f"/api/tasks/{key}")):
        assert getattr(app, method)(url).status_code == 401
    assert learn.state(tmp_path) is None


def test_missing_packages_name_the_install_command(tmp_path, monkeypatch):
    key = reviewed(tmp_path, 4)
    monkeypatch.setattr(learn, "missing_packages", lambda: ["torch", "timm"])
    assert client(tmp_path).post("/api/run", json={"key": key}).json()["detail"]["message"] == \
        "torch, timm are not installed; run make install-ml"


def test_a_shared_model_is_used_only_for_its_own_task(tmp_path):
    there, here = tmp_path / "there", tmp_path / "here"
    there.mkdir()
    here.mkdir()
    key = reviewed(there, 4)
    learn.run(there, key, updates=300)
    shared = there / "models" / key / "1" / "model.pt"
    with pytest.raises(learn.Refused, match="is not imported here"):
        learn.add_shared(here, shared)
    folder(here, 5)
    assert learn.add_shared(here, shared) == (key, 1)
    assert model_files(here, key) == ([1], 1) and list(names.load(here, key)) == list(names.load(there, key))
    assert learn.run(here, key, drafts_only=True)["drafts"] == 4
    bad = tmp_path / "bad.pt"
    bad.write_bytes(b"not a model")
    with pytest.raises(learn.Refused, match="not a robocheck model"):
        learn.add_shared(here, bad)
    assert model_files(here, key) == ([1], 1)


def test_the_weights_are_refused_when_the_disk_is_full(tmp_path, monkeypatch):
    monkeypatch.setenv("TORCH_HOME", str(tmp_path))
    monkeypatch.setattr(features.shutil, "disk_usage", lambda p: type("D", (), {"free": 10 ** 9}))
    with pytest.raises(OSError, match="needs 5.7 GB of free disk space and 1.0 GB is free"):
        features.fetch_weights()
