"""The LeRobot v3 import on a synthetic packed dataset (two episodes in one 20 fps file), and labels in seconds."""
import json
import shutil
import subprocess

import pytest

from robocheck import cli, lerobot, reviews
from robocheck.models import EpisodeRecord

CAMERA = "observation.images.top"
COL = f"videos/{CAMERA}/"


def episode(index, start, length, tasks=("Fold the towel",), file_index=0):
    return {"episode_index": index, "tasks": list(tasks), "length": length, COL + "chunk_index": 0,
            COL + "file_index": file_index, COL + "from_timestamp": start / 20, COL + "to_timestamp": (start + length) / 20}


def make_dataset(root, rows, version="v3.0"):
    pa, pq = pytest.importorskip("pyarrow"), pytest.importorskip("pyarrow.parquet")
    if shutil.which("ffmpeg") is None:
        pytest.skip("needs ffmpeg")
    d = root / "downloads" / "owner" / "set"
    (d / "meta" / "episodes" / "chunk-000").mkdir(parents=True)
    (d / "meta" / "info.json").write_text(json.dumps({
        "codebase_version": version, "fps": 20,
        "video_path": "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4",
        "features": {CAMERA: {"dtype": "video"}, "observation.images.wrist": {"dtype": "video"},
                     "action": {"dtype": "float32"}}}))
    pq.write_table(pa.Table.from_pylist(rows), d / "meta" / "episodes" / "chunk-000" / "file-000.parquet")
    video = d / "videos" / CAMERA / "chunk-000" / "file-000.mp4"
    video.parent.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=20",
                    "-frames:v", "60", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)], check=True)
    return d


ROWS = [episode(0, 0, 25), episode(1, 25, 35), episode(2, 0, 30, file_index=1),  # file-001 is not downloaded
        episode(3, 0, 10, tasks=("Fold", "Stack")), {**episode(4, 0, 10), COL + "from_timestamp": 0.512},
        episode(5, 50, 20)]


def test_records_point_into_the_packed_file_after_checking_it(tmp_path):
    d = make_dataset(tmp_path, ROWS)
    found, problems, missing = lerobot.records(tmp_path, d, CAMERA)
    file = f"downloads/owner/set/videos/{CAMERA}/chunk-000/file-000.mp4"
    assert found == {
        "owner__set__ep000000__top": EpisodeRecord(file=file, start_frame=0, num_frames=25, fps=20, task="Fold the towel",
                                                   dataset="owner/set", episode_index=0, camera=CAMERA),
        "owner__set__ep000001__top": EpisodeRecord(file=file, start_frame=25, num_frames=35, fps=20, task="Fold the towel",
                                                   dataset="owner/set", episode_index=1, camera=CAMERA)}
    assert missing == 1
    assert problems == [
        "episode 3: lists 2 tasks ['Fold', 'Stack']; robocheck reviews one task per episode",
        "episode 4: starts at 0.512 s, between two frames",
        "episode 5: the episode's frames [50, 70) run past the end of file-000.mp4 (60 frames)"]


def test_import_command_writes_records_for_the_episodes_asked_for_and_reports_problems(tmp_path, monkeypatch, capsys):
    d = make_dataset(tmp_path, ROWS)
    monkeypatch.setattr("sys.argv", ["robocheck", "import-lerobot", str(d), "--camera", CAMERA, "--root", str(tmp_path),
                                     "--episodes", "1", "2"])
    assert cli.main() == 0
    assert "1 episodes -> episodes/; 1 not downloaded, left out" in capsys.readouterr().out
    assert [p.name for p in (tmp_path / "episodes").iterdir()] == ["owner__set__ep000001__top.json"]
    task = json.loads(next((tmp_path / "tasks").glob("*.json")).read_text())  # so the app has an Overview for it
    assert [e["episode_index"] for e in task["episodes"]] == [1]
    monkeypatch.setattr("sys.argv", ["robocheck", "import-lerobot", str(d), "--camera", CAMERA, "--root", str(tmp_path)])
    assert cli.main() == 1
    out = capsys.readouterr().out
    assert "2 episodes -> episodes/" in out and "  FAILED, episode 3: lists 2 tasks" in out


@pytest.mark.parametrize("change, reason", [
    ({"version": "v2.1"}, "set is LeRobot v2.1; robocheck reads v3 datasets"),
    ({"camera": "action"}, "action is not a video key of set; it has observation.images.top, observation.images.wrist"),
    ({"outside": True}, "is outside the data folder"),
])
def test_import_refuses_what_it_cannot_read(tmp_path, change, reason):
    d = make_dataset(tmp_path, ROWS[:1], version=change.get("version", "v3.0"))
    root = tmp_path / "elsewhere" if change.get("outside") else tmp_path
    root.mkdir(exist_ok=True)
    with pytest.raises(ValueError, match=reason):
        lerobot.records(root, d, change.get("camera", CAMERA))


def test_a_dataset_linked_into_the_data_folder_is_inside_it_under_the_links_name(tmp_path, monkeypatch, capsys):
    d = make_dataset(tmp_path / "disk", ROWS[:1])
    root = tmp_path / "root"
    (root / "downloads" / "me").mkdir(parents=True)
    link = root / "downloads" / "me" / "towels"
    link.symlink_to(d)
    found, problems, _ = lerobot.records(root, link, CAMERA)
    assert problems == [] and list(found) == ["me__towels__ep000000__top"]
    assert found["me__towels__ep000000__top"].file.startswith("downloads/me/towels/videos/")
    monkeypatch.setattr("sys.argv", ["robocheck", "import-lerobot", str(link), "--camera", CAMERA, "--root", str(root)])
    assert cli.main() == 0 and "1 episodes" in capsys.readouterr().out


def test_labels_in_seconds_round_to_frames_and_the_unshowable_are_counted():
    rows = [("a", 0.0, 1.24, "failed"), ("b", 1.24, 1.26, None), ("c", 1.26, 3.0, None), ("d", 2.9, 9.0, None)]
    segments, notes = lerobot.segments_from_seconds(rows, 20, 50)
    assert [(s.text, s.start_frame, s.end_frame, s.outcome) for s in segments] == [("a", 0, 25, "failed"),
                                                                                  ("c", 25, 50, None)]
    assert [(n["text"], n["reason"], n["kept"]) for n in notes] == [
        ("b", "shorter than a frame", False),  # rounds to no frames
        ("c", "outside episode", True),  # ends past the episode: clipped, kept and noted
        ("d", "outside episode", False)]  # starts past the episode's end


def test_episode_prediction_is_one_locked_episode_with_its_subtasks_inside():
    record = EpisodeRecord(file="v.mp4", start_frame=100, num_frames=50, fps=20, task="Fold the towel")
    subtasks, _ = lerobot.segments_from_seconds([("Grasp", 0, 1, None), ("End", 1, 2.5, None)], 20, 50)
    pred = lerobot.episode_prediction("v", record, subtasks, "terra", "1")
    assert [(s.level, s.start_frame, s.end_frame, s.text) for s in pred.segments] == [
        ("episode", 0, 50, "Fold the towel"), ("subtask", 0, 20, "Grasp"), ("subtask", 20, 50, "End")]
    doc = reviews.from_prediction(pred, 50, 20.0, "v.terra.json")
    assert not [s for s in doc.segments if s.validation_error] and not [s for s in doc.segments if s.level == "cycle"]


def test_video_ids_are_file_safe():
    assert lerobot.video_id("armnet/armnetbench_v01", 12, CAMERA) == "armnet__armnetbench_v01__ep000012__top"
    assert lerobot.video_id("o/n a?b", 1, "cam") == "o__n-a-b__ep000001__cam"


# ---------------------------------------------------------------- import-labels


def subtask(text, t, style="subtask"):
    return {"role": "assistant", "content": text, "style": style, "timestamp": t, "camera": None, "tool_calls": None}


def make_labelled(root, labels, rows=ROWS, features=None):
    """make_dataset plus data/chunk-000/file-000.parquet holding each episode's language_persistent list on every
    frame, as LeRobot writes it (labels: episode index -> list of rows; missing: no rows)."""
    pa, pq = pytest.importorskip("pyarrow"), pytest.importorskip("pyarrow.parquet")
    d = make_dataset(root, [{**r, "data/chunk_index": 0, "data/file_index": 0} for r in rows])
    info = json.loads((d / "meta" / "info.json").read_text())
    info["data_path"] = "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet"
    info["features"].update(features or {"language_persistent": {"dtype": "language"}})
    (d / "meta" / "info.json").write_text(json.dumps(info))
    frames = [{"episode_index": r["episode_index"], "frame_index": f, "language_persistent": labels.get(r["episode_index"], [])}
              for r in rows for f in range(r["length"])]
    (d / "data" / "chunk-000").mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(frames), d / "data" / "chunk-000" / "file-000.parquet")
    return d


def test_label_layout_is_read_by_column_never_by_version():
    lp, legacy = {"language_persistent": {}}, {"subtask_index": {}}
    assert lerobot.label_layout({"codebase_version": "v3.0", "features": lp}, "o/n") is None
    assert "reading language_persistent" in lerobot.label_layout({"features": {**lp, **legacy}}, "o/n")
    with pytest.raises(ValueError, match="o/n keeps its labels in subtask_index, which robocheck does not read"):
        lerobot.label_layout({"features": legacy}, "o/n")
    with pytest.raises(ValueError, match="keeps its labels in subtask_annotation"):
        lerobot.label_layout({"features": {"subtask_annotation": {}}}, "o/n")
    with pytest.raises(ValueError, match="o/n has no language_persistent column"):
        lerobot.label_layout({"features": {}}, "o/n")


def test_subtask_starts_reads_one_list_per_episode_sorted_and_only_subtask_rows(tmp_path):
    pa, pq = pytest.importorskip("pyarrow"), pytest.importorskip("pyarrow.parquet")
    rows = [subtask("b", 1.5), subtask("plan: a then b", 0.0, style="plan"), subtask("a", 0.0)]
    table = [{"episode_index": 7, "frame_index": f, "language_persistent": rows} for f in (2, 0, 1)]
    table += [{"episode_index": 8, "frame_index": 0, "language_persistent": []}]
    pq.write_table(pa.Table.from_pylist(table), tmp_path / "f.parquet")
    assert lerobot.subtask_starts(tmp_path / "f.parquet") == {7: [("a", 0.0), ("b", 1.5)], 8: []}


def test_spans_end_at_the_next_start_and_the_unshowable_are_noted():
    segments, notes = lerobot.spans_from_starts([("task", 0.0), ("a", 0.0), ("b", 1.0), ("c", 9.0)], 20, 50)
    assert [(s.text, s.start_frame, s.end_frame) for s in segments] == [("a", 0, 20), ("b", 20, 50)]
    assert [(n["text"], n["reason"], n["kept"]) for n in notes] == [
        ("task", "shorter than a frame", False),  # the same start as the next row
        ("b", "outside episode", True),  # ends at c's start, past the episode
        ("c", "outside episode", False)]


LABELLED = {0: [subtask("grasp", 0.0), subtask("fold", 0.5)], 1: [subtask("fold", 0.0)],
            3: [subtask("grasp", 0.0)], 5: [subtask("grasp", 0.0)]}
WALK_ROWS = [ROWS[0], ROWS[1], episode(2, 0, 25), ROWS[3], episode(5, 50, 10)]  # 2 has no labels; 3 lists two tasks


def test_the_draw_takes_only_labelled_reviewable_episodes_and_repeats_with_the_same_seed(tmp_path):
    d = make_labelled(tmp_path, LABELLED, WALK_ROWS)
    info = json.loads((d / "meta" / "info.json").read_text())
    fetch = lerobot.local_source(d)
    sample, draw = lerobot.sample_labelled(tmp_path, d, info, fetch, CAMERA, 30, seed=0)
    assert sorted(vid for vid, _, _ in sample) == ["owner__set__ep000000__top", "owner__set__ep000001__top",
                                                   "owner__set__ep000005__top"]
    by_result = {step["episode"]: step["result"] for step in draw["walk"]}
    assert by_result == {0: "sampled", 1: "sampled", 2: "no labels", 3: "refused", 5: "sampled"}
    assert draw["coverage"] == {"episodes": 5, "unlabelled": 1, "data_files": ["data/chunk-000/file-000.parquet"]}
    again, draw_again = lerobot.sample_labelled(tmp_path, d, info, fetch, CAMERA, 30, seed=0)
    assert draw_again["walk"] == draw["walk"]
    two, short = lerobot.sample_labelled(tmp_path, d, info, fetch, CAMERA, 2, seed=0)
    assert len(two) == 2 and [s["result"] for s in short["walk"]].count("sampled") == 2  # stops at the size
    walks = {tuple(s["episode"] for s in lerobot.sample_labelled(tmp_path, d, info, fetch, CAMERA, 30, seed)[1]["walk"])
             for seed in range(6)}
    assert len(walks) > 1  # the seed changes the order


def test_import_labels_writes_the_sample_and_never_replaces_a_reviewed_prediction(tmp_path, monkeypatch, capsys):
    d = make_labelled(tmp_path, LABELLED, WALK_ROWS)
    argv = ["robocheck", "import-labels", str(d), "--camera", CAMERA, "--root", str(tmp_path), "--sample", "5"]
    monkeypatch.setattr("sys.argv", argv)
    assert cli.main() == 0
    out = capsys.readouterr().out
    assert "3 of 5 episodes drawn from owner/set at local (seed 0): walked 5, 1 with no labels, 1 refused" in out
    assert "only 3 labelled episodes could be drawn" in out and "1 of 5 episodes in 1 data files have no" in out
    assert "refused episode 3: lists 2 tasks" in out
    vid = "owner__set__ep000000__top"
    pred = json.loads((tmp_path / "predictions" / f"{vid}.dataset.json").read_text())
    assert (tmp_path / "imports" / f"{vid}.dataset.json").read_text() == json.dumps(pred, indent=1)
    assert [(s["level"], s["start_frame"], s["end_frame"], s["text"]) for s in pred["segments"]] == [
        ("episode", 0, 25, "Fold the towel"), ("subtask", 0, 10, "grasp"), ("subtask", 10, 25, "fold")]
    assert (pred["model"], pred["version"]) == ("dataset", "local")
    assert (tmp_path / "episodes" / f"{vid}.json").exists()
    sample = json.loads((tmp_path / "imports" / "owner__set.sample.json").read_text())
    assert (sample["seed"], sample["revision"], sample["layout"]) == (0, "local", "language_persistent")
    assert sorted(sample["sampled"]) == ["owner__set__ep000000__top", "owner__set__ep000001__top",
                                         "owner__set__ep000005__top"]
    # A saved review keeps the prediction it was made from; a re-run draws the same episodes.
    (tmp_path / "reviews").mkdir()
    (tmp_path / "reviews" / f"{vid}.json").write_text("{}")
    (tmp_path / "predictions" / f"{vid}.dataset.json").write_text("as reviewed")
    assert cli.main() == 0
    assert (tmp_path / "predictions" / f"{vid}.dataset.json").read_text() == "as reviewed"
    assert "1 episodes already have a saved review" in capsys.readouterr().out


def test_import_labels_refuses_a_second_prediction_file_and_names_a_missing_download(tmp_path, monkeypatch):
    d = make_labelled(tmp_path, LABELLED, WALK_ROWS)
    (tmp_path / "predictions").mkdir()
    (tmp_path / "predictions" / "owner__set__ep000001__top.vjepa21-tcn.json").write_text("{}")
    monkeypatch.setattr("sys.argv", ["robocheck", "import-labels", str(d), "--camera", CAMERA, "--root", str(tmp_path)])
    with pytest.raises(SystemExit, match="predictions/owner__set__ep000001__top.vjepa21-tcn.json exists"):
        cli.main()
    (tmp_path / "predictions" / "owner__set__ep000001__top.vjepa21-tcn.json").unlink()
    (d / "data" / "chunk-000" / "file-000.parquet").unlink()
    with pytest.raises(SystemExit, match="data/chunk-000/file-000.parquet is not downloaded"):
        cli.main()


def test_import_labels_refuses_a_dataset_without_language_persistent(tmp_path, monkeypatch):
    d = make_labelled(tmp_path, LABELLED, WALK_ROWS, features={"subtask_index": {"dtype": "int64"}})
    monkeypatch.setattr("sys.argv", ["robocheck", "import-labels", str(d), "--camera", CAMERA, "--root", str(tmp_path)])
    with pytest.raises(SystemExit, match="keeps its labels in subtask_index, which robocheck does not read"):
        cli.main()


def test_a_span_wholly_before_the_episode_is_outside_and_a_zero_length_one_at_its_start_is_shorter():
    _, notes = lerobot.segments_from_seconds([("before", -2.0, -1.0, None), ("empty", 0.0, 0.0, None)], 20, 50)
    assert [(n["text"], n["reason"]) for n in notes] == [("before", "outside episode"), ("empty", "shorter than a frame")]


def test_import_labels_from_the_hub_records_the_commit_and_stops_on_a_failed_download(tmp_path, monkeypatch, capsys):
    httpx = pytest.importorskip("httpx")
    from huggingface_hub.errors import HfHubHTTPError

    d = make_labelled(tmp_path, LABELLED, WALK_ROWS)  # downloads/owner/set, where a Hub id is fetched to
    calls = []

    def hub_source(repo_id, revision, local_dir):
        calls.append((repo_id, revision, local_dir))
        return lerobot.local_source(d), "abc123def456"

    monkeypatch.setattr(lerobot, "hub_source", hub_source)
    monkeypatch.setattr("sys.argv", ["robocheck", "import-labels", "owner/set", "--camera", CAMERA, "--root",
                                     str(tmp_path), "--revision", "v1.0"])
    assert cli.main() == 0
    assert calls == [("owner/set", "v1.0", tmp_path / "downloads" / "owner" / "set")]
    assert json.loads((tmp_path / "imports" / "owner__set.sample.json").read_text())["revision"] == "abc123def456"
    assert "drawn from owner/set at abc123def456" in capsys.readouterr().out

    def failing(repo_id, revision, local_dir):
        def fetch(rel):
            if rel.startswith("data/"):
                response = httpx.Response(503, request=httpx.Request("GET", "https://huggingface.co/" + rel))
                raise HfHubHTTPError("503 Server Error for data/chunk-000/file-000.parquet", response=response)
            return lerobot.local_source(d)(rel)
        return fetch, "abc123def456"

    monkeypatch.setattr(lerobot, "hub_source", failing)
    with pytest.raises(SystemExit, match="import-labels FAILED: 503 Server Error for data/chunk-000/file-000.parquet"):
        cli.main()


def test_import_labels_refuses_a_name_that_is_neither_a_folder_nor_a_hub_id(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["robocheck", "import-labels", "just-a-name", "--camera", CAMERA, "--root",
                                     str(tmp_path)])
    with pytest.raises(SystemExit, match="just-a-name is neither a folder nor a Hub dataset id like owner/name"):
        cli.main()
