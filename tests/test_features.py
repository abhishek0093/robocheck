"""Decoding one episode's frames from a packed file: exactly the frames a full decode gives, starting at start_frame."""
import shutil
import subprocess

import numpy as np
import pytest

from robocheck import features

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


@pytest.fixture(scope="module")
def packed(tmp_path_factory):
    path = tmp_path_factory.mktemp("packed") / "file-000.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=20",
                    "-frames:v", "80", "-c:v", "libx264", "-g", "10", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


@pytest.mark.parametrize("start", [0, 24, 25, 39])  # on and off a keyframe, even and odd
def test_range_decode_gives_the_episodes_frames_from_its_first(packed, monkeypatch, start):
    monkeypatch.setattr(features, "SAMPLE_EVERY", 1)
    every = list(features.decoded_frames(packed, 0, 80, 20.0))
    got = list(features.decoded_frames(packed, start, 20, 20.0))
    assert len(got) == 20 and all(np.array_equal(g, every[start + i]) for i, g in enumerate(got))


def test_range_decode_samples_every_second_frame_counted_from_the_start(packed, monkeypatch):
    monkeypatch.setattr(features, "SAMPLE_EVERY", 1)
    every = list(features.decoded_frames(packed, 0, 80, 20.0))
    monkeypatch.setattr(features, "SAMPLE_EVERY", 2)
    got = list(features.decoded_frames(packed, 25, 15, 20.0))
    assert len(got) == 8 and all(np.array_equal(g, every[25 + 2 * i]) for i, g in enumerate(got))
