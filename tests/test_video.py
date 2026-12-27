"""Timing checks of video files and of episode records against them, on synthetic clips made with ffmpeg at test time."""
import json
import shutil
import subprocess

import pytest

from robocheck import cli, video
from robocheck.models import EpisodeRecord
from robocheck.video import check_episode, check_timing

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def clip(path, *extra, frames=45, rate=30):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", f"testsrc=size=320x240:rate={rate}", "-frames:v", str(frames), *extra,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


@pytest.mark.parametrize("rate", [30, 20])
def test_constant_rate_clip_gives_its_fps_and_frame_count(tmp_path, rate):
    assert check_timing(clip(tmp_path / "v.mp4", rate=rate)) == (float(rate), 45)


def test_clip_that_does_not_start_at_zero_is_refused(tmp_path):
    src = clip(tmp_path / "late.mp4", "-output_ts_offset", "1")
    with pytest.raises(ValueError, match="starts at"):
        check_timing(src)


@pytest.mark.parametrize("rate", [30, 20])
def test_clip_with_uneven_frame_times_is_refused(tmp_path, rate):
    # Every 10th frame is held for an extra frame: timestamps drift off i/rate.
    src = clip(tmp_path / "vfr.mp4", "-vf", f"setpts='N/{rate}/TB+floor(N/10)/{rate}/TB'", "-fps_mode", "passthrough",
               rate=rate)
    with pytest.raises(ValueError, match="more than half a frame|frame rate"):
        check_timing(src)


def test_empty_file_and_file_with_no_video_are_refused(tmp_path):
    (tmp_path / "empty.mp4").write_bytes(b"")
    with pytest.raises(ValueError, match=r"empty\.mp4 is empty \(0 bytes\)"):
        check_timing(tmp_path / "empty.mp4")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1",
                    "-c:a", "aac", str(tmp_path / "sound.mp4")], check=True)
    with pytest.raises(ValueError, match=r"sound\.mp4: no video stream"):
        check_timing(tmp_path / "sound.mp4")


def record(**kw):
    return EpisodeRecord(**{"file": "videos/packed.mp4", "start_frame": 20, "num_frames": 25, "fps": 20.0, **kw})


def test_episode_inside_its_file_passes_and_each_file_is_checked_once(tmp_path, monkeypatch):
    clip(tmp_path / "videos" / "packed.mp4", rate=20)
    calls = []
    monkeypatch.setattr(video, "check_timing", lambda p, real=check_timing: calls.append(p) or real(p))
    checked = {}
    check_episode(tmp_path, record(), checked)
    check_episode(tmp_path, record(start_frame=0, num_frames=20), checked)
    assert calls == [tmp_path / "videos" / "packed.mp4"]


@pytest.mark.parametrize("fields, reason", [
    ({"start_frame": 21}, r"the episode's frames \[21, 46\) run past the end of packed\.mp4 \(45 frames\)"),
    ({"fps": 30.0}, "packed.mp4 runs at 20 fps, but the episode says 30 fps"),
    ({"file": "videos/gone.mp4"}, "videos/gone.mp4 is missing; download it again"),
])
def test_episode_that_its_file_does_not_hold_is_refused(tmp_path, fields, reason):
    clip(tmp_path / "videos" / "packed.mp4", rate=20)
    with pytest.raises(ValueError, match=reason):
        check_episode(tmp_path, record(**fields), {})


def test_frames_command_checks_every_record_names_each_problem_and_keeps_going(tmp_path, monkeypatch, capsys):
    clip(tmp_path / "videos" / "packed.mp4", rate=20)
    episodes = tmp_path / "episodes"
    episodes.mkdir()
    (episodes / "a.json").write_text(record().model_dump_json())
    (episodes / "b.json").write_text(record(start_frame=30).model_dump_json())
    (episodes / "c.json").write_text("{")
    monkeypatch.setattr("sys.argv", ["robocheck", "frames", "--root", str(tmp_path)])
    assert cli.main() == 1
    out = capsys.readouterr().out
    assert "a: frames [20, 45) of videos/packed.mp4 at 20 fps, ready" in out
    assert "b: FAILED: the episode's frames [30, 55) run past the end of packed.mp4 (45 frames)" in out
    assert "c: FAILED: episodes/c.json is not a valid episode record: not valid JSON at line 1" in out
    monkeypatch.setattr("sys.argv", ["robocheck", "frames", "--root", str(tmp_path), "a"])
    assert cli.main() == 0
    monkeypatch.setattr("sys.argv", ["robocheck", "frames", "--root", str(tmp_path), "gone"])
    assert cli.main() == 1
    assert "gone: FAILED: no episode record episodes/gone.json" in capsys.readouterr().out


@pytest.mark.parametrize("make_folder", [True, False])
def test_frames_command_with_no_episodes_says_how_to_import_them(tmp_path, monkeypatch, make_folder):
    if make_folder:
        (tmp_path / "episodes").mkdir()
    monkeypatch.setattr("sys.argv", ["robocheck", "frames", "--root", str(tmp_path)])
    with pytest.raises(SystemExit, match=r"no episodes in episodes/ yet; import a LeRobot dataset first \(make import\)"):
        cli.main()


@pytest.mark.parametrize("file", ["/etc/passwd", "../outside.mp4", "videos/../../outside.mp4", "", "videos\\a.mp4"])
def test_record_file_must_stay_inside_the_data_folder(file):
    with pytest.raises(ValueError, match="must be a path inside the data folder"):
        record(file=file)
    assert json.loads(record().model_dump_json())["file"] == "videos/packed.mp4"


@pytest.mark.parametrize("start, fps, args", [(0, 20.0, []), (25, 20.0, ["-ss", "1.225000"]), (1, 30.0, ["-ss", "0.016667"])])
def test_seek_args_land_half_a_frame_early_and_none_at_frame_0(start, fps, args):
    assert video.seek_args(start, fps) == args
