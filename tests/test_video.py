"""Proxy timing checks and sidecars, on synthetic clips made with ffmpeg at test time."""
import shutil
import subprocess

import pytest

from egoreview.video import backfill_sidecar, check_timing, make_proxy, read_sidecar

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def clip(path, *extra, frames=45):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc=size=320x240:rate=30", "-frames:v", str(frames), *extra,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_constant_30fps_clip_gets_a_proxy_and_a_matching_sidecar(tmp_path):
    src = clip(tmp_path / "src.mp4")
    dst = tmp_path / "proxies" / "v.mp4"
    dst.parent.mkdir()
    assert make_proxy(src, dst) == 45
    assert read_sidecar(dst) == {"num_frames": 45, "fps": 30.0}


def test_existing_proxy_without_a_sidecar_is_backfilled(tmp_path):
    proxy = clip(tmp_path / "v.mp4")
    assert read_sidecar(proxy) is None
    assert backfill_sidecar(proxy) == 45
    assert read_sidecar(proxy) == {"num_frames": 45, "fps": 30.0}


def test_clip_that_does_not_start_at_zero_is_refused(tmp_path):
    src = clip(tmp_path / "late.mp4", "-output_ts_offset", "1")
    with pytest.raises(ValueError, match="starts at"):
        check_timing(src)


def test_clip_with_uneven_frame_times_is_refused(tmp_path):
    # Every 10th frame is held for an extra frame: timestamps drift off i/30.
    src = clip(tmp_path / "vfr.mp4", "-vf", "setpts='N/30/TB+floor(N/10)/30/TB'", "-fps_mode", "passthrough")
    with pytest.raises(ValueError, match="more than half a frame|frame rate"):
        check_timing(src)


def test_empty_source_is_refused_before_encoding(tmp_path):
    src = tmp_path / "empty.mp4"
    src.write_bytes(b"")
    with pytest.raises(ValueError, match="0 bytes"):
        make_proxy(src, tmp_path / "out.mp4")
