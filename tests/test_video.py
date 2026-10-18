"""Timing checks and the frame counts stored in the metadata JSON, on synthetic clips made with ffmpeg at test time."""
import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from roboreview import cli
from roboreview.video import check_timing, read_timing, write_timing

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def clip(path, *extra, frames=45):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc=size=320x240:rate=30", "-frames:v", str(frames), *extra,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_checked_video_gets_its_frame_count_added_to_its_metadata(tmp_path):
    video = clip(tmp_path / "v.mp4")
    (tmp_path / "v.json").write_text(json.dumps({"factory_id": "factory_002", "codec": "h264", "fps": 30.0}, indent=2))
    assert read_timing(video) is None
    assert write_timing(video) == 45
    assert json.loads((tmp_path / "v.json").read_text()) == {
        "factory_id": "factory_002", "codec": "h264", "fps": 30.0, "num_frames": 45}
    assert read_timing(video) == {"num_frames": 45, "fps": 30.0}


def test_video_without_metadata_gets_a_new_json(tmp_path):
    video = clip(tmp_path / "v.mp4")
    assert write_timing(video) == 45
    assert json.loads((tmp_path / "v.json").read_text()) == {"fps": 30.0, "num_frames": 45}


def test_clip_that_does_not_start_at_zero_is_refused(tmp_path):
    src = clip(tmp_path / "late.mp4", "-output_ts_offset", "1")
    with pytest.raises(ValueError, match="starts at"):
        check_timing(src)


def test_clip_with_uneven_frame_times_is_refused(tmp_path):
    # Every 10th frame is held for an extra frame: timestamps drift off i/30.
    src = clip(tmp_path / "vfr.mp4", "-vf", "setpts='N/30/TB+floor(N/10)/30/TB'", "-fps_mode", "passthrough")
    with pytest.raises(ValueError, match="more than half a frame|frame rate"):
        check_timing(src)


def test_empty_video_is_refused_and_gets_no_json(tmp_path):
    src = tmp_path / "empty.mp4"
    src.write_bytes(b"")
    with pytest.raises(ValueError, match="0 bytes"):
        write_timing(src)
    assert not (tmp_path / "empty.json").exists()


def test_frames_command_checks_new_videos_skips_checked_ones_and_reports_failures(tmp_path, monkeypatch, capsys):
    clip(tmp_path / "new.mp4")
    clip(tmp_path / "done.mp4")
    (tmp_path / "done.json").write_text(json.dumps({"fps": 30.0, "num_frames": 7}))
    (tmp_path / "empty.mp4").write_bytes(b"")
    monkeypatch.setattr(cli, "VIDEOS", tmp_path)
    assert cli.cmd_frames(SimpleNamespace(video_ids=[])) == 1
    out = capsys.readouterr().out
    assert "new: 45 frames, ready" in out
    assert "done: frames already checked, skipped" in out
    assert "empty: FAILED: empty.mp4 is empty (0 bytes)" in out
    assert json.loads((tmp_path / "done.json").read_text())["num_frames"] == 7
    assert cli.cmd_frames(SimpleNamespace(video_ids=["new", "done"])) == 0
