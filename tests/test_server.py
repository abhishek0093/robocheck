"""Review server API on a temporary data folder (no real videos)."""
import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from robocheck import cli, reviews, tasks
from robocheck.accounts import SESSION_SECONDS, Accounts
from robocheck.server import create_app

NUM_FRAMES = 900
PRED = {"video_id": "v1", "model": "m", "version": "1", "segments": [
    {"level": "episode", "start_frame": 0, "end_frame": 300, "text": "Pack one shirt"},
    {"level": "subtask", "start_frame": 0, "end_frame": 100, "text": "Pick up a polybag"},
    {"level": "subtask", "start_frame": 100, "end_frame": 200, "text": "Insert the shirt"},
]}


class Clock:
    t = 1_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    for d in ("episodes", "predictions", "videos"):
        (tmp_path / d).mkdir()

    def add_video(video_id, video=True, empty=False, **fields):
        record = {"file": f"videos/{video_id}.mp4", "start_frame": 0, "num_frames": NUM_FRAMES, "fps": 30.0, **fields}
        (tmp_path / "episodes" / f"{video_id}.json").write_text(json.dumps(record))
        if video:
            (tmp_path / "videos" / f"{video_id}.mp4").write_bytes(b"" if empty else bytes(range(256)) * 40)

    add_video("v1")
    (tmp_path / "predictions" / "v1.m.json").write_text(json.dumps(PRED))
    clock = Clock()
    accounts = Accounts(tmp_path / "app.db", clock=clock)
    accounts.add_user("ann", "pw-ann")
    accounts.add_user("bo", "pw-bo")
    app = create_app(tmp_path, accounts)
    return SimpleNamespace(root=tmp_path, add_video=add_video, clock=clock, app=app)


def signed_in(env, user="ann"):
    client = TestClient(env.app, base_url="http://127.0.0.1")
    r = client.post("/api/login", json={"username": user, "password": f"pw-{user}"})
    assert r.status_code == 200
    return client


def opened(client, video_id="v1"):
    r = client.get(f"/api/videos/{video_id}")
    assert r.status_code == 200, r.text
    return r.json()


def sub_id(body, start):
    return next(s["id"] for s in body["doc"]["segments"] if s["level"] == "subtask" and s["start_frame"] == start)


# ---------------------------------------------------------------- sign-in

def test_wrong_password_is_refused_with_the_screen_message(env):
    r = TestClient(env.app, base_url="http://127.0.0.1").post("/api/login", json={"username": "ann", "password": "nope"})
    assert r.status_code == 401 and r.json()["detail"] == "Username or password is wrong"


def test_api_needs_a_session_and_sessions_end_after_12_hours(env):
    assert TestClient(env.app, base_url="http://127.0.0.1").get("/api/videos").status_code == 401
    client = signed_in(env)
    assert client.get("/api/me").json() == {"username": "ann", "demo": None}
    env.clock.t += SESSION_SECONDS + 1
    assert client.get("/api/me").json() == {"username": None, "demo": None}
    assert client.get("/api/videos").status_code == 401


def test_logout_ends_the_session(env):
    client = signed_in(env)
    client.post("/api/logout")
    assert client.get("/api/me").json() == {"username": None, "demo": None}
    assert client.get("/api/videos").status_code == 401


# ---------------------------------------------------------------- opening videos

def test_unsaved_video_opens_as_revision_zero_from_predictions(env):
    body = opened(signed_in(env))
    assert body["doc"]["revision"] == 0 and len(body["doc"]["segments"]) == 3
    assert body["view"]["first_pending"] == sub_id(body, 0)


@pytest.mark.parametrize("video_id", ["nope", "..%2F.env", "..%2Fapp"])
def test_unknown_or_path_like_ids_are_not_found(env, video_id):
    client = signed_in(env)
    assert client.get(f"/api/videos/{video_id}").status_code == 404
    assert client.get(f"/api/videos/{video_id}/video").status_code == 404


def test_problem_videos_are_listed_with_their_reason(env):
    env.add_video("v2", empty=True)
    env.add_video("v5", video=False)
    listed = {v["video_id"]: v for v in signed_in(env).get("/api/videos").json()}
    assert listed["v1"]["problem"] is None
    assert "videos/v2.mp4 is missing or empty (0 bytes); download it again, then Reload" == listed["v2"]["problem"]
    assert "videos/v5.mp4 is missing" in listed["v5"]["problem"]
    r = signed_in(env).get("/api/videos/v5")
    assert r.status_code == 409 and "download it again" in r.json()["detail"]["message"]
    r = signed_in(env).get("/api/videos/v5/video")
    assert r.status_code == 404 and "videos/v5.mp4 is missing" in r.json()["detail"]


GOOD = {"file": "videos/bad.mp4", "start_frame": 0, "num_frames": NUM_FRAMES, "fps": 30}


@pytest.mark.parametrize("record", [
    "not json", "[1, 2]", {"num_frames": NUM_FRAMES, "fps": 30}, {**GOOD, "fps": 0}, {**GOOD, "fps": -5},
    {**GOOD, "fps": "30000/1001"}, {**GOOD, "num_frames": None}, {**GOOD, "num_frames": "900"}, {**GOOD, "num_frames": 0},
    {**GOOD, "num_frames": True}, {**GOOD, "start_frame": -1}, {**GOOD, "file": "../app.db"}, {**GOOD, "file": "/etc/hosts"},
])
def test_one_bad_record_is_that_episodes_problem_not_a_failed_list(env, record):
    env.add_video("bad")
    (env.root / "episodes" / "bad.json").write_text(record if isinstance(record, str) else json.dumps(record))
    client = signed_in(env)
    r = client.get("/api/videos")
    assert r.status_code == 200
    listed = {v["video_id"]: v for v in r.json()}
    assert listed["v1"]["problem"] is None
    assert "episodes/bad.json is not a valid episode record" in listed["bad"]["problem"]
    assert listed["bad"]["problem"].endswith("; import the episode again, then Reload")
    r = client.get("/api/videos/bad")
    assert r.status_code == 409 and "bad.json" in r.json()["detail"]["message"]
    assert client.get("/api/videos/bad/video").status_code == 404  # a record pointing outside serves nothing


def test_record_changed_after_a_save_names_both_frame_counts_instead_of_a_reload_loop(env):
    client = signed_in(env)
    doc = opened(client)["doc"]
    assert client.put("/api/videos/v1", json={"doc": doc, "base_revision": 0}).status_code == 200
    record_path = env.root / "episodes" / "v1.json"
    record_path.write_text(json.dumps({**json.loads(record_path.read_text()), "num_frames": NUM_FRAMES - 50}))
    r = client.get("/api/videos/v1")
    assert r.status_code == 409
    message = r.json()["detail"]["message"]
    assert all(s in message for s in ("reviews/v1.json", str(NUM_FRAMES), str(NUM_FRAMES - 50), "make frames"))
    listed = {v["video_id"]: v for v in client.get("/api/videos").json()}
    assert listed["v1"]["problem"] == message


@pytest.mark.parametrize("fps", [0, 25.0])
def test_save_refuses_an_fps_that_is_not_the_videos(env, fps):
    client = signed_in(env)
    doc = opened(client)["doc"]
    doc["video"]["fps"] = fps
    assert client.put("/api/videos/v1", json={"doc": doc, "base_revision": 0}).status_code == 422
    assert not (env.root / "reviews" / "v1.json").exists()


def test_video_without_predictions_opens_empty(env):
    env.add_video("v4")
    body = opened(signed_in(env), "v4")
    assert body["doc"]["segments"] == [] and body["view"]["first_pending"] is None


def test_several_prediction_files_show_an_error_instead_of_crashing(env):
    (env.root / "predictions" / "v1.other.json").write_text(json.dumps(PRED))
    r = signed_in(env).get("/api/videos/v1")
    assert r.status_code == 409 and "several prediction files" in r.json()["detail"]["message"]


@pytest.mark.parametrize("content", ["<<<<<<< HEAD\n{", json.dumps({"video": {"video_id": "v1"}})])
def test_damaged_reviews_file_blocks_the_video_and_its_save(env, content):
    client = signed_in(env)
    body = opened(client)
    (env.root / "reviews").mkdir()
    (env.root / "reviews" / "v1.json").write_text(content)
    r = client.get("/api/videos/v1")
    assert r.status_code == 409 and "reviews/v1.json can't be read" in r.json()["detail"]["message"]
    r = client.put("/api/videos/v1", json={"doc": body["doc"], "base_revision": 0, "overwrite": True})
    assert r.status_code == 409
    assert (env.root / "reviews" / "v1.json").read_text() == content


def test_cant_be_read_messages_say_where_and_why(env):
    client = signed_in(env)
    doc = opened(client)["doc"]
    (env.root / "reviews").mkdir()
    episode = next(s for s in doc["segments"] if s["level"] == "episode")
    episode["idle"] = True
    (env.root / "reviews" / "v1.json").write_text(json.dumps(doc))
    message = client.get("/api/videos/v1").json()["detail"]["message"]
    assert message == (f"reviews/v1.json can't be read: segment {episode['id']}: idle can only mark a subtask or an "
                       "other segment, not an episode. Fix or move the file, then Reload")
    (env.root / "reviews" / "v1.json").unlink()
    pred = json.loads(json.dumps(PRED))
    del pred["segments"][1]["end_frame"]
    (env.root / "predictions" / "v1.m.json").write_text(json.dumps(pred))
    message = client.get("/api/videos/v1").json()["detail"]["message"]
    assert message == "predictions/v1.m.json can't be read: segment 2, end_frame: Field required"


def test_a_reviews_file_that_is_not_text_blocks_only_its_video(env):
    """Regression: a non-UTF-8 reviews file made /api/videos a 500, so no video could be opened."""
    (env.root / "reviews").mkdir()
    (env.root / "reviews" / "v1.json").write_bytes(b"\xff\xfe\x00 not text")
    client = signed_in(env)
    listed = client.get("/api/videos")
    assert listed.status_code == 200
    assert listed.json()[0]["problem"].startswith("reviews/v1.json can't be read: not UTF-8 text")
    assert client.get("/api/videos/v1").status_code == 409


def test_original_video_supports_byte_ranges_for_seeking(env):
    r = signed_in(env).get("/api/videos/v1/video", headers={"Range": "bytes=100-199"})
    assert r.status_code == 206 and r.headers["content-range"] == f"bytes 100-199/{256 * 40}"
    assert TestClient(env.app, base_url="http://127.0.0.1").get("/api/videos/v1/video").status_code == 401


def test_packed_episode_serves_its_file_in_place_and_the_open_carries_its_start(env):
    env.add_video("ep2", video=False, file="videos/v1.mp4", start_frame=300, num_frames=200)
    client = signed_in(env)
    body = opened(client, "ep2")
    assert body["start_frame"] == 300 and body["doc"]["video"]["num_frames"] == 200
    assert client.get("/api/videos/ep2/video").content == (env.root / "videos" / "v1.mp4").read_bytes()
    assert opened(client)["start_frame"] == 0


def test_the_open_carries_the_task_names_of_the_other_episodes_with_their_uses(env):
    def episode(video_id, task, texts, saved=None):
        env.add_video(video_id, dataset="o/s", task=task)
        pred = {"video_id": video_id, "model": "m", "version": "1", "segments": [
            {"level": "episode", "start_frame": 0, "end_frame": 300, "text": task},
            *[{"level": "subtask", "start_frame": 10 * i, "end_frame": 10 * i + 10, "text": t}
              for i, t in enumerate(texts)]]}
        (env.root / "predictions" / f"{video_id}.m.json").write_text(json.dumps(pred))
        if saved:
            doc = reviews.from_prediction(reviews.read_model(env.root / "predictions" / f"{video_id}.m.json",
                                                             reviews.PredictionFile), NUM_FRAMES, 30.0, f"{video_id}.m.json")
            saved(doc)
            reviews.save_atomic(doc, env.root / "reviews" / f"{video_id}.json")

    def rename_and_reject(doc):
        subs = [s for s in doc.segments if s.level == "subtask"]
        subs[0].text = "pick trash bag"  # the reviewer's name replaces the model's
        subs[1].review.status = "rejected"  # a rejected step's name is not offered

    episode("a", "Tidy", ["pick trash", "pick trash", " open bin "])
    episode("b", "Tidy", ["grab trash", "drop it", "open bin"], saved=rename_and_reject)
    episode("c", "Cook", ["stir"])  # another task
    (env.root / "episodes" / "d.json").write_text("{")  # unreadable: skipped here, named when opened
    episode("e", "Tidy", ["pick trash"])
    client = signed_in(env)
    assert opened(client, "e")["names"] == [["open bin", 2], ["pick trash", 2], ["pick trash bag", 1]]  # ties A-Z
    assert opened(client, "a")["names"] == [["open bin", 1], ["pick trash", 1], ["pick trash bag", 1]]
    assert opened(client, "c")["names"] == []


def test_the_open_carries_the_labels_the_import_left_out(env):
    client = signed_in(env)
    assert opened(client)["skipped"] == []
    notes = [{"text": "z", "start_s": 9.99, "end_s": 9.99, "reason": "shorter than a frame", "kept": False}]
    (env.root / "imports").mkdir()
    (env.root / "imports" / "v1.m.skipped.json").write_text(json.dumps(notes))
    assert opened(client)["skipped"] == notes
    (env.root / "imports" / "v1.m.skipped.json").write_text("{")
    r = client.get("/api/videos/v1")
    assert r.status_code == 409 and "imports/v1.m.skipped.json can't be read" in r.json()["detail"]["message"]


def test_the_view_carries_each_subtasks_derived_vlm_mistake(env):
    client = signed_in(env)
    body = opened(client)
    a, b = sub_id(body, 0), sub_id(body, 100)
    assert body["view"]["mistakes"] == {a: ["unresolved"], b: ["unresolved"]}
    r = client.post("/api/videos/v1/apply", json={"doc": body["doc"], "edit": {"op": "set_text", "id": a, "text": "x"}})
    doc = r.json()["doc"]
    assert r.json()["view"]["mistakes"][a] == ["unresolved", "wrong_name"]  # a preview while still pending
    r = client.post("/api/videos/v1/apply", json={"doc": doc, "edit": {"op": "set_status", "id": a, "status": "approved"}})
    assert r.json()["view"]["mistakes"][a] == ["wrong_name"]
    edit = {"op": "set_error_type", "id": a, "error_type": "out_of_order"}
    r = client.post("/api/videos/v1/apply", json={"doc": r.json()["doc"], "edit": edit})
    s = next(s for s in r.json()["doc"]["segments"] if s["id"] == a)
    assert s["review"]["error_type"] == "out_of_order" and r.json()["view"]["mistakes"][a] == ["wrong_name"]


# ---------------------------------------------------------------- edits

def test_apply_returns_the_new_document_and_view(env):
    client = signed_in(env)
    body = opened(client)
    edit = {"op": "set_status", "id": sub_id(body, 0), "status": "approved"}
    r = client.post("/api/videos/v1/apply", json={"doc": body["doc"], "edit": edit})
    assert r.status_code == 200
    s = next(s for s in r.json()["doc"]["segments"] if s["id"] == edit["id"])
    assert s["review"]["status"] == "approved" and s["review"]["reviewer"] == "ann"
    assert r.json()["view"]["counts"]["subtask"] == [1, 2]


def test_blocked_and_malformed_edits_return_their_message(env):
    client = signed_in(env)
    body = opened(client)
    blocked = {"op": "set_bounds", "id": sub_id(body, 0), "start_frame": 0, "end_frame": 350}
    r = client.post("/api/videos/v1/apply", json={"doc": body["doc"], "edit": blocked})
    assert r.status_code == 422 and r.json()["detail"] == "Extend Episode 1 first"
    r = client.post("/api/videos/v1/apply", json={"doc": body["doc"], "edit": {"op": "set_bounds", "id": sub_id(body, 0)}})
    assert r.status_code == 422 and r.json()["detail"].startswith("Malformed edit")


def test_a_no_op_edit_reports_changed_false(env):
    client = signed_in(env)
    body = opened(client)
    edit = {"op": "set_status", "id": sub_id(body, 0), "status": "approved"}
    first = client.post("/api/videos/v1/apply", json={"doc": body["doc"], "edit": edit}).json()
    assert first["changed"] is True
    again = client.post("/api/videos/v1/apply", json={"doc": first["doc"], "edit": edit}).json()
    assert again["changed"] is False and again["doc"] == first["doc"]


def test_an_internal_error_is_a_500_not_a_malformed_edit(env, monkeypatch):
    client = TestClient(env.app, base_url="http://127.0.0.1", raise_server_exceptions=False)
    client.post("/api/login", json={"username": "ann", "password": "pw-ann"})
    body = opened(client)

    def broken(doc, edit, user):
        raise KeyError("a bug")
    monkeypatch.setattr("robocheck.reviews.apply_edit", broken)
    r = client.post("/api/videos/v1/apply", json={"doc": body["doc"], "edit": {"op": "comment"}})
    assert r.status_code == 500 and "Malformed" not in r.text


def test_documents_for_another_video_or_frame_count_are_refused(env):
    client = signed_in(env)
    doc = opened(client)["doc"]
    other = json.loads(json.dumps(doc))
    other["video"]["video_id"] = "v9"
    edit = {"op": "comment", "id": doc["segments"][0]["id"], "text": "x"}
    assert client.post("/api/videos/v1/apply", json={"doc": other, "edit": edit}).status_code == 422
    other = json.loads(json.dumps(doc))
    other["video"]["num_frames"] = 5
    assert client.put("/api/videos/v1", json={"doc": other, "base_revision": 0}).status_code == 422


# ---------------------------------------------------------------- saving

def test_episodes_are_listed_by_dataset_task_and_episode(env):
    env.add_video("armnet__bench__ep000012__top", dataset="armnet/bench", task="Fold the towel", episode_index=12)
    listed = {v["video_id"]: v for v in signed_in(env).get("/api/videos").json()}
    label = lambda v: (listed[v]["dataset"], listed[v]["task"], listed[v]["episode"])  # noqa: E731
    assert label("armnet__bench__ep000012__top") == ("bench", "Fold the towel", "ep 12")
    assert label("v1") == ("local", None, "v1")  # a record written by hand, with no dataset


def test_the_list_marks_episodes_a_model_drafted_also_after_saving(env):
    """The picker shows an AI sign on episodes a model drafted, until every step is decided."""
    env.add_video("v2")  # no prediction file
    client = signed_in(env)
    assert {v["video_id"]: v["drafted"] for v in client.get("/api/videos").json()} == {"v1": True, "v2": False}
    for video_id in ("v1", "v2"):
        r = client.put(f"/api/videos/{video_id}", json={"doc": opened(client, video_id)["doc"], "base_revision": 0})
        assert r.status_code == 200
    (env.root / "predictions" / "v1.m.json").unlink()  # a saved review still says a model drafted it
    assert {v["video_id"]: v["drafted"] for v in client.get("/api/videos").json()} == {"v1": True, "v2": False}


def test_two_prediction_files_for_one_episode_are_its_problem_in_the_list(env):
    (env.root / "predictions" / "v1.other.json").write_text(json.dumps(PRED))
    listed = signed_in(env).get("/api/videos").json()[0]
    assert "several prediction files" in listed["problem"] and listed["drafted"] is False


def test_save_writes_the_next_revision_atomically(env):
    client = signed_in(env)
    body = opened(client)
    r = client.put("/api/videos/v1", json={"doc": body["doc"], "base_revision": 0})
    assert r.status_code == 200 and r.json()["doc"]["revision"] == 1
    saved = json.loads((env.root / "reviews" / "v1.json").read_text())
    assert saved["revision"] == 1 and saved["saved_by"] == "ann" and saved["saved_at"]
    assert [p.name for p in (env.root / "reviews").iterdir()] == ["v1.json"]  # no temp file left
    assert opened(client)["doc"]["revision"] == 1  # reopening loads the latest revision
    listed = signed_in(env).get("/api/videos").json()[0]
    assert listed["revision"] == 1 and listed["counts"] == opened(client)["view"]["counts"]  # counts only, same numbers
    assert listed["counts"] == {"cycle": [0, 0], "episode": [0, 1], "subtask": [0, 2]}


def test_second_save_on_a_stale_revision_conflicts_until_overwrite(env):
    ann, bo = signed_in(env, "ann"), signed_in(env, "bo")
    doc_ann, doc_bo = opened(ann)["doc"], opened(bo)["doc"]
    assert ann.put("/api/videos/v1", json={"doc": doc_ann, "base_revision": 0}).status_code == 200
    r = bo.put("/api/videos/v1", json={"doc": doc_bo, "base_revision": 0})
    assert r.status_code == 409
    assert r.json()["detail"]["conflict"]["revision"] == 1 and r.json()["detail"]["conflict"]["saved_by"] == "ann"
    r = bo.put("/api/videos/v1", json={"doc": doc_bo, "base_revision": 0, "overwrite": True})
    assert r.status_code == 200 and r.json()["doc"]["revision"] == 2 and r.json()["doc"]["saved_by"] == "bo"


def test_saves_that_overlap_give_one_save_and_one_conflict_never_a_broken_file(env, monkeypatch):
    """Regression (pre-publish review C1): two saves from the same revision at the same moment both passed the
    revision check and wrote one shared temp file, so one got a 500 and reviews/v1.json could end up unparseable,
    which blocks the video. Now the second waits for the first and gets the conflict naming it."""
    real_save = reviews.save_atomic

    def slow_save(doc, path):  # widen the window between the revision check and the write
        time.sleep(0.2)
        real_save(doc, path)

    monkeypatch.setattr(reviews, "save_atomic", slow_save)
    clients = {user: signed_in(env, user) for user in ("ann", "bo")}
    docs = {user: opened(client)["doc"] for user, client in clients.items()}
    for user, doc in docs.items():
        doc["segments"][0]["text"] = f"{user}'s text"
    results, start = {}, threading.Barrier(2)

    def save(user):
        start.wait()
        try:
            results[user] = clients[user].put("/api/videos/v1", json={"doc": docs[user], "base_revision": 0})
        except Exception as err:  # a 500 surfaces here as the server's exception
            results[user] = err

    threads = [threading.Thread(target=save, args=(user,)) for user in clients]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    codes = sorted(getattr(r, "status_code", -1) for r in results.values())  # -1: the request raised
    assert codes == [200, 409], results
    winner = next(user for user, r in results.items() if r.status_code == 200)
    loser = next(user for user in results if user != winner)
    conflict = results[loser].json()["detail"]["conflict"]
    assert conflict["revision"] == 1 and conflict["saved_by"] == winner
    saved = json.loads((env.root / "reviews" / "v1.json").read_text())
    assert saved["revision"] == 1 and saved["saved_by"] == winner
    assert saved["segments"][0]["text"] == f"{winner}'s text"


# ---------------------------------------------------------------- startup

def test_review_command_binds_localhost_and_bootstraps_the_first_account(env, monkeypatch, tmp_path):
    root = tmp_path / "fresh"
    root.mkdir()
    calls = []
    monkeypatch.setattr(cli, "ROOT", root)
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append(kw))
    monkeypatch.delenv("REVIEW_USERNAME", raising=False)
    monkeypatch.delenv("REVIEW_PASSWORD", raising=False)
    with pytest.raises(SystemExit, match="REVIEW_USERNAME and REVIEW_PASSWORD"):
        cli.cmd_review(SimpleNamespace(port=8000, root=root))
    monkeypatch.setenv("REVIEW_USERNAME", "lead")
    monkeypatch.setenv("REVIEW_PASSWORD", "secret")
    cli.cmd_review(SimpleNamespace(port=8123, root=root))
    assert calls == [{"host": "127.0.0.1", "port": 8123, "log_level": "warning"}]
    assert Accounts(root / "app.db").verify("lead", "secret")


def test_review_command_root_serves_another_data_folder_with_the_repo_web_app(env, monkeypatch, tmp_path):
    # --root reads videos and reviews in another data folder; accounts and the built page stay in the repo
    repo = tmp_path / "repo"
    (repo / "web" / "dist" / "assets").mkdir(parents=True)
    (repo / "web" / "dist" / "index.html").write_text("<!doctype html><title>robocheck</title>")
    apps = []
    monkeypatch.setattr(cli, "ROOT", repo)
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: apps.append(app))
    monkeypatch.setenv("REVIEW_USERNAME", "lead")
    monkeypatch.setenv("REVIEW_PASSWORD", "secret")
    cli.cmd_review(SimpleNamespace(port=8000, root=env.root))
    assert Accounts(repo / "app.db").verify("lead", "secret")
    client = TestClient(apps[0], base_url="http://127.0.0.1")
    assert client.post("/api/login", json={"username": "lead", "password": "secret"}).status_code == 200
    assert [v["video_id"] for v in client.get("/api/videos").json()] == ["v1"]
    assert "robocheck" in client.get("/videos/v1").text


def test_review_command_syncs_the_env_account_when_other_accounts_exist(env, monkeypatch, tmp_path, capsys):
    # Regression: app.db already held "reviewer", so a new REVIEW_USERNAME in .env was silently ignored
    root = tmp_path / "used"
    root.mkdir()
    Accounts(root / "app.db").add_user("reviewer", "old")
    monkeypatch.setattr(cli, "ROOT", root)
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: None)
    monkeypatch.delenv("REVIEW_USERNAME", raising=False)
    monkeypatch.delenv("REVIEW_PASSWORD", raising=False)
    cli.cmd_review(SimpleNamespace(port=8000, root=root))  # accounts exist, so no .env account is needed
    monkeypatch.setenv("REVIEW_USERNAME", "lead")
    monkeypatch.setenv("REVIEW_PASSWORD", "secret")
    cli.cmd_review(SimpleNamespace(port=8000, root=root))
    assert "reviewer account 'lead' from .env: created" in capsys.readouterr().out
    monkeypatch.setenv("REVIEW_PASSWORD", "changed")
    cli.cmd_review(SimpleNamespace(port=8000, root=root))
    assert "reviewer account 'lead' from .env: password updated" in capsys.readouterr().out
    cli.cmd_review(SimpleNamespace(port=8000, root=root))
    assert "from .env" not in capsys.readouterr().out
    accounts = Accounts(root / "app.db")
    assert accounts.verify("lead", "changed") and not accounts.verify("lead", "secret")
    assert accounts.verify("reviewer", "old")


def test_password_update_ends_that_users_sessions_only(env):
    accounts = env.app.state.accounts
    ann, bo = accounts.start_session("ann"), accounts.start_session("bo")
    assert accounts.sync_user("ann", "pw-ann") == "unchanged"
    assert accounts.user_for(ann) == "ann"
    assert accounts.sync_user("ann", "new") == "password updated"
    assert accounts.user_for(ann) is None and accounts.user_for(bo) == "bo"


def test_unknown_api_paths_are_404_even_with_the_web_app_built(env):
    (env.root / "web" / "dist" / "assets").mkdir(parents=True)
    (env.root / "web" / "dist" / "index.html").write_text("<!doctype html><title>robocheck</title>")
    client = TestClient(create_app(env.root, env.app.state.accounts), base_url="http://127.0.0.1")
    assert client.get("/api/nope").status_code == 404
    assert "robocheck" in client.get("/videos/v1").text


# ---------------------------------------------------------------- drafts, the episode lock, the host check

LEROBOT = {"dataset": "owner/set", "task": "Pack one shirt", "camera": "cam.top"}


def lerobot_env(env, *sources):
    """Episode 0 of a LeRobot task, with a draft from each source, whose one step is named after it."""
    env.add_video("ep0", episode_index=0, **LEROBOT)
    for source in sources:
        (env.root / "predictions" / f"ep0.{source}.json").write_text(json.dumps(
            {"video_id": "ep0", "model": source, "version": "1", "segments": [
                {"level": "episode", "start_frame": 0, "end_frame": NUM_FRAMES, "text": "Pack one shirt"},
                {"level": "subtask", "start_frame": 0, "end_frame": NUM_FRAMES, "text": f"by {source}"}]}))
    tasks.add(env.root, "owner/set", "Pack one shirt", "cam.top", {0: "ep0"})
    return signed_in(env)


def step(body):
    return next(s["text"] for s in body["doc"]["segments"] if s["level"] == "subtask")


def test_an_episode_with_several_drafts_opens_the_first_and_can_start_from_another(env):
    client = lerobot_env(env, "dataset", "claude")
    body = opened(client, "ep0")
    assert step(body) == "by claude" and [d["label"] for d in body["drafts"]] == ["Claude", "Dataset labels"]
    other = client.get("/api/videos/ep0", params={"draft": "ep0.dataset.json"}).json()
    assert step(other) == "by dataset"
    saved = client.put("/api/videos/ep0", json={"doc": other["doc"], "base_revision": 0}).json()
    assert saved["doc"]["prediction_set"]["file"] == "ep0.dataset.json"
    assert step(opened(client, "ep0")) == "by dataset"  # the saved review opens, whichever draft would be first
    r = client.get("/api/videos/ep0", params={"draft": "../app.db"})
    assert r.status_code == 409 and "is not a draft of this episode" in r.json()["detail"]["message"]


def test_a_lerobot_episode_without_labels_opens_with_its_episode_ready_for_steps(env):
    client = lerobot_env(env)
    body = opened(client, "ep0")
    assert [(s["level"], s["end_frame"], s["text"]) for s in body["doc"]["segments"]] == [("episode", NUM_FRAMES, "Pack one shirt")]
    assert body["doc"]["prediction_set"] is None and body["locked"]


def test_the_lock_holds_on_edit_and_on_save(env):
    client = lerobot_env(env, "claude")
    doc = opened(client, "ep0")["doc"]
    r = client.post("/api/videos/ep0/apply", json={"doc": doc, "edit": {"op": "set_text", "id": "e001", "text": "x"}})
    assert r.status_code == 422 and "Set by the dataset" in r.json()["detail"]
    doc["segments"][0]["text"] = "x"
    r = client.put("/api/videos/ep0", json={"doc": doc, "base_revision": 0})
    assert r.status_code == 422 and "set by the dataset" in r.json()["detail"]
    assert not (env.root / "reviews" / "ep0.json").exists()


def test_a_draft_that_belongs_to_another_episode_is_refused_when_opened(env):
    (env.root / "predictions" / "v1.m.json").write_text(json.dumps({**PRED, "video_id": "v2"}))
    r = signed_in(env).get("/api/videos/v1")
    assert r.status_code == 409 and "holds labels for v2" in r.json()["detail"]["message"]


@pytest.mark.parametrize("change", [
    lambda d: d["prediction_set"].update(file="../../app.db"),
    lambda d: d["segments"].append(d["segments"][0]),
])
def test_a_document_with_a_path_for_a_draft_or_a_repeated_id_is_refused(env, change):
    client = signed_in(env)
    doc = opened(client)["doc"]
    change(doc)
    assert client.put("/api/videos/v1", json={"doc": doc, "base_revision": 0}).status_code == 422


def test_only_this_machines_names_are_answered(env):
    assert TestClient(env.app, base_url="http://evil.example").get("/api/me").status_code == 400
    assert TestClient(env.app, base_url="http://localhost:8000").get("/api/me").status_code == 200


def test_the_list_carries_each_reviews_status(env):
    client = lerobot_env(env, "claude")
    status = lambda: next(v["status"] for v in client.get("/api/videos").json() if v["video_id"] == "ep0")
    assert status() == "not-started"
    doc = opened(client, "ep0")["doc"]
    doc = client.put("/api/videos/ep0", json={"doc": doc, "base_revision": 0}).json()["doc"]
    assert status() == "in-progress"
    doc = client.post("/api/videos/ep0/apply", json={"doc": doc, "edit": {"op": "set_status", "id": "s001", "status": "approved"}}).json()["doc"]
    client.put("/api/videos/ep0", json={"doc": doc, "base_revision": 1})
    assert status() == "reviewed"


# ---------------------------------------------------------------- new data, Claude Code, writing

NEW_ROUTES = [("/api/new/look", {"source": "/x"}), ("/api/new/add", {"source": "/x", "how": "check"}), ("/api/write", {"key": "k"}),
              ("/api/tasks/k/handoff", {"episodes": [0]})]


@pytest.mark.parametrize("path, body", NEW_ROUTES)
def test_the_new_routes_need_a_sign_in_a_json_body_and_a_real_data_folder(env, path, body):
    assert TestClient(env.app, base_url="http://127.0.0.1").post(path, json=body).status_code == 401
    client = signed_in(env)
    assert client.post(path).status_code == 422
    assert client.post(path, content=json.dumps(body), headers={"content-type": "text/plain"}).status_code == 422  # another site's form
    demo = TestClient(create_app(env.root, demo=3), base_url="http://127.0.0.1").post(path, json=body)
    assert demo.status_code == 409 and "The demo does not" in demo.json()["detail"]["message"]


def test_looking_says_what_is_wrong_in_words_and_unknown_tasks_are_not_found(env):
    client = signed_in(env)
    r = client.post("/api/new/look", json={"source": "/no/such/folder"})
    assert (r.status_code, r.json()["detail"]["message"]) == (409, "There is no folder at /no/such/folder")
    assert client.post("/api/new/add", json={"source": "/no/such/folder", "how": "scratch", "task": "x"}).status_code == 409
    assert client.post("/api/new/add", json={"source": "/x", "how": "other"}).status_code == 422
    assert client.post("/api/write", json={"key": "../x"}).status_code == 404
    assert client.post("/api/tasks/none/handoff", json={"episodes": [0]}).status_code == 404
