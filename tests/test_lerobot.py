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


def test_labels_in_seconds_round_to_frames_and_the_unshowable_are_counted():
    rows = [("a", 0.0, 1.24, "failed"), ("b", 1.24, 1.26, None), ("c", 1.26, 3.0, None), ("d", 2.9, 9.0, None)]
    segments, dropped = lerobot.segments_from_seconds(rows, 20, 50)
    assert [(s.text, s.start_frame, s.end_frame, s.outcome) for s in segments] == [("a", 0, 25, "failed"),
                                                                                  ("c", 25, 50, None)]
    assert dropped == 2  # b rounds to no frames; d starts past the episode's end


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
