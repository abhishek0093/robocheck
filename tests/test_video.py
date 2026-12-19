"""Timing checks and the frame counts stored in the metadata JSON, on synthetic clips made with ffmpeg at test time."""
import json
import shutil
import subprocess

import pytest

from robocheck import cli
from robocheck.video import check_timing, read_timing, write_timing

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


def test_frames_command_names_each_bad_file_keeps_going_and_unchecks_a_failed_video(tmp_path, monkeypatch, capsys):
    """Regression (review 2026-12-18): a non-object metadata file or an mp4 with no video stream stopped the run with a
    traceback, and a video that failed the check kept the frame count typed into its metadata, so the app opened it."""
    videos = tmp_path / "egocentric_sample"
    videos.mkdir()
    clip(videos / "late.mp4", "-output_ts_offset", "1")
    (videos / "late.json").write_text(json.dumps({"task": "pick cup", "fps": 30.0, "num_frames": 45}))
    clip(videos / "listed.mp4")
    (videos / "listed.json").write_text("[1, 2]")
    clip(videos / "broken.mp4")
    (videos / "broken.json").write_text("{")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1",
                    "-c:a", "aac", str(videos / "sound.mp4")], check=True)
    clip(videos / "zlast.mp4")
    monkeypatch.setattr("sys.argv", ["robocheck", "frames", "--root", str(tmp_path)])
    assert cli.main() == 1
    out = capsys.readouterr().out
    assert "late: FAILED: late.mp4: starts at 1.000 s, not 0" in out
    assert json.loads((videos / "late.json").read_text()) == {"task": "pick cup", "fps": 30.0}
    assert read_timing(videos / "late.mp4") is None  # the app shows it as not checked instead of opening it
    assert "listed: FAILED: listed.json is not a JSON object; fix the file" in out
    assert "broken: FAILED: broken.json is not valid JSON" in out
    assert "sound: FAILED: sound.mp4: no video stream" in out
    assert "zlast: 45 frames, ready" in out


@pytest.mark.parametrize("make_folder", [True, False])
def test_frames_command_with_no_videos_says_where_to_put_them(tmp_path, monkeypatch, make_folder):
    if make_folder:
        (tmp_path / "egocentric_sample").mkdir()
    monkeypatch.setattr("sys.argv", ["robocheck", "frames", "--root", str(tmp_path)])
    with pytest.raises(SystemExit, match=r"no videos in egocentric_sample/ yet; put each video there as "
                                         r"<video_id>\.mp4"):
        cli.main()


def test_frames_command_checks_every_video_corrects_a_typed_count_and_reports_failures(tmp_path, monkeypatch, capsys):
    videos = tmp_path / "egocentric_sample"
    videos.mkdir()
    clip(videos / "new.mp4")
    clip(videos / "typed.mp4")
    (videos / "typed.json").write_text(json.dumps({"task": "pick cup", "fps": 30.0, "num_frames": 50}))
    (videos / "empty.mp4").write_bytes(b"")
    monkeypatch.setattr("sys.argv", ["robocheck", "frames", "--root", str(tmp_path)])
    assert cli.main() == 1
    out = capsys.readouterr().out
    assert "new: 45 frames, ready" in out
    assert "typed: 45 frames, ready" in out
    assert "empty: FAILED: empty.mp4 is empty (0 bytes)" in out
    assert json.loads((videos / "typed.json").read_text()) == {"task": "pick cup", "fps": 30.0, "num_frames": 45}
    monkeypatch.setattr("sys.argv", ["robocheck", "frames", "--root", str(tmp_path), "new", "typed"])
    assert cli.main() == 0
