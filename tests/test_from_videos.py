"""A folder of videos becomes an unlabelled LeRobot v3 dataset that imports, and takes labels, like any other."""
import json
import shutil
import subprocess

import pytest

from robocheck import from_videos, lerobot

pq = pytest.importorskip("pyarrow.parquet")
pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def clip(path, frames=20, rate="20", size="160x120", args=("-c:v", "libx264", "-pix_fmt", "yuv420p")):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size={size}:rate={rate}", "-frames:v",
                    str(frames), *args, str(path)], check=True)
    return path


@pytest.mark.parametrize("rate, fps", [("20", 20), ("30000/1001", 30000 / 1001)])
def test_videos_import_label_and_load_as_a_dataset(tmp_path, rate, fps):
    videos = [clip(tmp_path / "mine" / name, n, rate) for name, n in (("a.mp4", 20), ("b.MP4", 30))]
    (tmp_path / "mine" / "notes.txt").write_text("")
    d = tmp_path / "root" / "downloads" / "local" / "cups"
    assert from_videos.make_dataset(tmp_path / "mine", "Stack the cups", d) == 2
    links = sorted((d / "videos").rglob("*.mp4"))
    assert [x.resolve() for x in links] == [v.resolve() for v in videos] and all(x.is_symlink() for x in links)
    found, problems, missing = lerobot.records(tmp_path / "root", d, from_videos.CAMERA)
    assert problems == [] and missing == 0
    assert [(r.num_frames, r.fps, r.task, r.dataset) for r in found.values()] == [
        (20, fps, "Stack the cups", "local/cups"), (30, fps, "Stack the cups", "local/cups")]

    labels = tmp_path / "l.parquet"
    lerobot.write_sidecar([{"episode_index": 1, "start_frame": a, "end_frame": b, "text": t, "source": "human-reviewed",
                            "error_type": []} for a, b, t in ((0, 11, "grasp"), (11, 30, "stack"))], labels, {})
    out = tmp_path / "out"
    loader = lerobot.apply_labels(d, labels, out)["loader"]
    assert loader.startswith("skipped, LeRobot is not installed" if lerobot.importlib.util.find_spec("lerobot") is None
                             else "passed")
    data = out / "data" / "chunk-000" / "file-000.parquet"
    starts = lerobot.subtask_starts(data)
    assert starts[0] == [] and [t for t, _ in starts[1]] == ["grasp", "stack"]
    segs, _ = lerobot.spans_from_starts(starts[1], fps, 30)
    assert [(s.start_frame, s.end_frame) for s in segs] == [(0, 11), (11, 30)]
    assert json.loads((out / "meta" / "info.json").read_text())["features"][lerobot.LABELS]["dtype"] == "language"
    assert lerobot.LABELS not in json.loads((d / "meta" / "info.json").read_text())["features"]  # the original is as it was


def test_every_video_that_does_not_fit_is_named_and_nothing_is_written(tmp_path):
    mine = tmp_path / "mine"
    for name in ("a.mp4", "b.mp4"):
        clip(mine / name)
    clip(mine / "small.mp4", size="80x60")
    clip(mine / "fast.mp4", rate="25")
    clip(mine / "old.mp4", args=("-c:v", "mpeg4"))
    subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(mine / "a.mp4"), "-c", "copy",
                    str(mine / "turned.mp4")], check=True)
    (mine / "text.mp4").write_text("not a video")
    (mine / "empty.mp4").write_text("")
    with pytest.raises(ValueError, match="6 problems; nothing written") as err:
        from_videos.make_dataset(mine, "Stack", tmp_path / "out")
    for part in ("small.mp4: 80x60 at 20 fps, but most are 160x120 at 20 fps", "fast.mp4: 160x120 at 25 fps",
                 "old.mp4: browsers can't be relied on to play mpeg4", "turned.mp4: is stored turned on its side", "text.mp4: can't be read", "empty.mp4 is empty"):
        assert part in str(err.value)
    assert not (tmp_path / "out").exists()


def test_an_empty_folder_no_task_or_a_used_output_is_refused(tmp_path):
    (tmp_path / "mine").mkdir()
    with pytest.raises(ValueError, match="no .mp4 files in"):
        from_videos.make_dataset(tmp_path / "mine", "Stack", tmp_path / "out")
    with pytest.raises(ValueError, match="name the task"):
        from_videos.make_dataset(tmp_path / "mine", " ", tmp_path / "out")
    with pytest.raises(ValueError, match="is not empty"):
        from_videos.make_dataset(tmp_path / "mine", "Stack", tmp_path)
