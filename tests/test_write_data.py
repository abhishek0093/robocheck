"""A dataset's finished reviews in a new folder in its own layout (robocheck/write_data.py), from a folder of videos on."""
import json
import shutil
import time

import pytest

from robocheck import add_data, from_videos, learn, lerobot, library, reviews, tasks, write_data
from robocheck.models import PredictedSegment
from test_add_data import CAMERA, add_from, dataset, hub, many, root, videos  # noqa: F401

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def review(root, vid, starts, gap=False):  # noqa: F811
    """A finished review with a step from each start to the next; gap: the last frame has none."""
    record = library.read_record(root, vid)
    ends = [*starts[1:], record.num_frames - gap]
    steps = [PredictedSegment(level="subtask", start_frame=a, end_frame=b, text=f"step {i}") for i, (a, b) in enumerate(zip(starts, ends))]
    doc = reviews.from_prediction(lerobot.episode_prediction(vid, record, steps, "ai1", "1"), record.num_frames, record.fps, f"{vid}.ai1.json")
    for s in doc.segments:
        if s.level == "subtask":
            s.review.status = "approved"
    doc.revision = 1
    (root / "reviews").mkdir(exist_ok=True)
    reviews.save_atomic(doc, root / "reviews" / f"{vid}.json")


def test_from_videos_to_a_labelled_dataset(root, videos):  # noqa: F811
    found = add_data.add_videos(root, videos, "me/cups", "Stack")
    key = tasks.key("me/cups", "Stack", CAMERA)
    ids = list(found)
    with pytest.raises(add_data.Problem, match="No finished review"):
        write_data.write(root, key)
    review(root, ids[0], [0, 8])
    review(root, ids[1], [0, 8], gap=True)
    write_data.start(root, key)
    for _ in range(400):
        done = learn.state(root)
        if done["status"] != "running":
            break
        time.sleep(0.05)
    assert (done["status"], done["kind"], done["out"], done["episodes"]) == ("done", "write", "exports/me__cups-labelled", 1), done
    assert len(done["left_out"]) == 1 and done["left_out"][0].startswith("episode 1: ")
    out = root / done["out"]
    assert [t for t, _ in lerobot.subtask_starts(out / "data" / "chunk-000" / "file-000.parquet")[0]] == ["step 0", "step 1"]
    assert json.loads((out / write_data.NOTE).read_text())["reviewed_episodes"] == [0]
    assert lerobot.LABELS not in json.loads((root / "downloads/me/cups/meta/info.json").read_text())["features"]
    assert add_data.look(root, str(out))["labelled"] is True  # what comes out can come in again
    assert write_data.write(root, key)["out"] == "exports/me__cups-labelled-2"  # never over an earlier one


def test_a_folder_called_videos_can_be_written_too(root, videos):  # noqa: F811
    found = add_data.add_videos(root, videos, "local/videos", "Stack")
    review(root, next(iter(found)), [0, 8])
    assert write_data.write(root, tasks.key("local/videos", "Stack", CAMERA))["out"] == "exports/local__videos-labelled"


def test_the_other_data_files_of_a_hub_dataset_are_fetched_first(root, hub, dataset):  # noqa: F811
    folder, _, fetch, sizes = add_data.hub_metadata(root, "owner/cups")
    found, _ = add_data.add_dataset(root, folder, CAMERA, "Stack the cups", 1, fetch, sizes)
    review(root, next(iter(found)), [0, 8])
    data = root / "downloads/owner/cups/data/chunk-000/file-000.parquet"
    data.unlink()
    hub.got.clear()
    write_data.write(root, tasks.key("owner/cups", "Stack the cups", CAMERA))
    assert "data/chunk-000/file-000.parquet" in hub.got and not any(r.startswith("videos/") for r in hub.got)
    out = root / "exports/owner__cups-labelled"  # LeRobot reads these too
    assert (out / "meta/tasks.parquet").exists() and list((out / "meta/episodes").rglob("*.parquet"))
    hub.got.clear()
    write_data.write(root, tasks.key("owner/cups", "Stack the cups", CAMERA))
    assert hub.got == []


def test_a_dataset_of_a_collection_is_written_whole(root, many):  # noqa: F811
    _, found = add_from(root, "owner/many/ann/cups", 1)
    review(root, next(iter(found)), [0, 8])
    done = write_data.write(root, tasks.key("many/ann__cups", "Stack the cups", CAMERA))
    assert done["out"] == "exports/many__ann__cups-labelled" and (root / done["out"] / "meta/tasks.parquet").exists()


def test_a_dataset_folder_without_all_its_data_is_refused(root, dataset):  # noqa: F811
    found, _ = add_data.add_dataset(root, dataset, CAMERA, "Stack the cups", 1)
    review(root, next(iter(found)), [0, 8])
    (dataset / "data/chunk-000/file-000.parquet").unlink()
    with pytest.raises(add_data.Problem, match="1 data files of local/cups are not in its folder"):
        write_data.write(root, tasks.key("local/cups", "Stack the cups", CAMERA))
    assert not (root / "exports").exists()
