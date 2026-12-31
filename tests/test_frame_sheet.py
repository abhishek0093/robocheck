"""scripts/frame_sheet.py on a packed 20 fps file holding two episodes: stills are the episode's own frames (eng D14,
D18), the sheet has a row per subtask, and the gallery writes a strip and a clip of the span."""
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from robocheck import reviews
from robocheck.models import PredictionFile
from robocheck.stills import GAP

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")

spec = importlib.util.spec_from_file_location("frame_sheet", Path(__file__).parents[1] / "scripts" / "frame_sheet.py")
fs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fs)

FPS, FILE = 20.0, "videos/file-000.mp4"
PRED = {"video_id": "ep1", "model": "dataset", "version": "1", "segments": [
    {"level": "episode", "start_frame": 0, "end_frame": 60, "text": "Fold the towel"},
    {"level": "subtask", "start_frame": 0, "end_frame": 25, "text": "Grasp the towel"},
    {"level": "subtask", "start_frame": 25, "end_frame": 26, "text": "Let go"},  # one frame: three equal stills
    {"level": "subtask", "start_frame": 26, "end_frame": 60, "text": "Fold the towel"}]}


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    root = tmp_path_factory.mktemp("data")
    for d in ("episodes", "predictions", "reviews", "videos"):
        (root / d).mkdir()
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=20",
                    "-frames:v", "100", "-c:v", "libx264", "-g", "10", "-pix_fmt", "yuv420p", str(root / FILE)], check=True)
    for name, start, n in (("ep0", 0, 25), ("ep1", 25, 60)):  # ep1 starts off a keyframe, on an odd frame
        (root / "episodes" / f"{name}.json").write_text(json.dumps(
            {"file": FILE, "start_frame": start, "num_frames": n, "fps": FPS, "task": "Fold the towel"}))
    (root / "predictions" / "ep1.dataset.json").write_text(json.dumps(PRED))
    return root


def probe(path: Path, entries: str) -> dict:
    return json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                                      f"stream={entries}", "-of", "json", str(path)],
                                     capture_output=True, text=True, check=True).stdout)["streams"][0]


@pytest.mark.parametrize("start", [0, 25, 39])
def test_stills_are_the_episodes_frames_counted_from_its_first(folder, start):
    src, size = folder / FILE, (160, 120)
    whole = fs.stills(src, 0, FPS, [start, start + 1, start + 7, start + 30], size)
    got = fs.stills(src, start, FPS, [0, 7, 30], size)
    assert all(np.array_equal(got[f], whole[start + f]) for f in (0, 7, 30))
    assert not np.array_equal(got[0], whole[start + 1])  # neighbours differ, so the equality above is the right frame


def test_frame_size_keeps_the_shape_and_is_even(folder):
    assert fs.frame_size(folder / FILE, 240) == (320, 240)
    assert fs.frame_size(folder / FILE, 99) == (132, 99)  # 160 * 99 / 120 = 132


def test_thirds_and_the_clip_window():
    assert fs.thirds(0, 25) == [0, 12, 24] and fs.thirds(25, 26) == [25, 25, 25]
    assert fs.clip_window(10, 40, 50) == (10, 30)  # shorter than the clip: all of it
    assert fs.clip_window(0, 200, 50) == (75, 50)  # longer: 50 frames around its middle


def test_sheet_has_a_row_per_subtask_and_lists_them(folder, tmp_path):
    image, index = fs.sheet(folder, "ep1", "prediction", tmp_path)
    assert probe(image, "width,height") == {"width": 3 * 320 + 2 * GAP, "height": 3 * 240 + 2 * GAP}
    lines = index.read_text().splitlines()
    assert lines[0] == "ep1: Fold the towel · labels from predictions/ep1.dataset.json · frames counted from the episode's first"
    assert lines[2:] == ["row 1  f0-f25 (stills f0, f12, f24)  Grasp the towel",
                         "row 2  f25-f26 (stills f25, f25, f25)  Let go",
                         "row 3  f26-f60 (stills f26, f42, f59)  Fold the towel"]


def test_sheet_from_the_review_shows_live_subtasks_and_marks_idle(folder, tmp_path):
    doc = reviews.from_prediction(PredictionFile.model_validate(PRED), 60, FPS, "ep1.dataset.json")
    grasp, let_go, fold = [s for s in doc.segments if s.level == "subtask"]
    let_go.review.status = "rejected"
    fold.idle = True
    reviews.save_atomic(doc, folder / "reviews" / "ep1.json")
    try:
        _, index = fs.sheet(folder, "ep1", "review", tmp_path)
    finally:
        (folder / "reviews" / "ep1.json").unlink()
    assert index.read_text().splitlines()[2:] == ["row 1  f0-f25 (stills f0, f12, f24)  Grasp the towel",
                                                  "row 2  f26-f60 (stills f26, f42, f59)  Fold the towel (idle)"]


@pytest.mark.parametrize("video_id, source, message", [
    ("ep9", "prediction", "episodes/ep9.json not found"),
    ("ep1", "review", "reviews/ep1.json not found; review the episode, or use --labels prediction"),
    ("ep0", "prediction", "no prediction file for ep0 in predictions/"),
])
def test_sheet_names_what_is_missing(folder, tmp_path, video_id, source, message):
    with pytest.raises(ValueError, match=message):
        fs.sheet(folder, video_id, source, tmp_path)


def test_gallery_writes_a_strip_and_a_clip_of_the_span(folder, tmp_path):
    strip, clip = fs.gallery(folder, "ep1", 10, 50, tmp_path, 1.5)
    assert strip.name == "ep1.f10-50.jpg" and clip.name == "ep1.f10-50.mp4"
    assert probe(strip, "width,height") == {"width": 3 * 640 + 2 * GAP, "height": 480}
    shown = probe(clip, "width,height,nb_read_frames")
    assert shown == {"width": 640, "height": 480, "nb_read_frames": "30"}  # 1.5 s at 20 fps, around frame 30
    assert fs.gallery(folder, "ep1", 10, 50, tmp_path, None) == [strip]


def test_gallery_refuses_frames_outside_the_episode(folder, tmp_path):
    with pytest.raises(ValueError, match=r"frames \[50, 61\) are not inside the episode's \[0, 60\)"):
        fs.gallery(folder, "ep1", 50, 61, tmp_path, None)


def test_the_command_prints_what_it_wrote_or_fails_with_the_reason(folder, tmp_path, capsys):
    fs.main(["--root", str(folder), "sheet", "ep1", "--labels", "prediction", "--out", str(tmp_path)])
    assert capsys.readouterr().out.splitlines() == [str(tmp_path / "ep1.jpg"), str(tmp_path / "ep1.txt")]
    with pytest.raises(SystemExit, match="frame_sheet FAILED: episodes/ep9.json not found"):
        fs.main(["--root", str(folder), "gallery", "ep9", "0", "5", "--out", str(tmp_path)])
