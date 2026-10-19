"""Saving Hugging Face examples to egocentric_sample/ (no network: the examples are built here)."""
import json

import httpx
import pytest
from datasets.exceptions import DatasetNotFoundError
from huggingface_hub.errors import GatedRepoError

from roboreview import cli
from roboreview.cli import save_videos


def example(key, data=b"video bytes"):
    return {"__key__": f"factory_002/workers/worker_007/{key}", "mp4": data,
            "json": {"factory_id": "factory_002", "worker_id": "worker_007", "duration_sec": 1200.0, "fps": 30.0}}


def test_saves_each_video_and_its_metadata_and_leaves_no_part_file(tmp_path):
    out = tmp_path / "egocentric_sample"
    assert save_videos([example("factory002_worker007_00000")], out) == ["factory002_worker007_00000"]
    assert (out / "factory002_worker007_00000.mp4").read_bytes() == b"video bytes"
    assert json.loads((out / "factory002_worker007_00000.json").read_text())["fps"] == 30.0
    assert not list(out.glob("*.part"))


def test_keeps_a_downloaded_video_but_replaces_an_empty_one(tmp_path):
    # Regression: a full disk once left a 0-byte .mp4 that looked like a finished download
    out = tmp_path
    (out / "a.mp4").write_bytes(b"already here")
    (out / "b.mp4").write_bytes(b"")
    assert save_videos([example("a", b"new"), example("b", b"new")], out) == ["b"]
    assert (out / "a.mp4").read_bytes() == b"already here"
    assert (out / "b.mp4").read_bytes() == b"new"


def test_an_interrupted_write_never_leaves_an_mp4(tmp_path, monkeypatch):
    def full_disk(self, data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(type(tmp_path), "write_bytes", full_disk)
    with pytest.raises(OSError):
        save_videos([example("c")], tmp_path)
    assert not (tmp_path / "c.mp4").exists() and not (tmp_path / "c.json").exists()


class Stream:
    """A dataset stream stand-in: records how many videos were asked for, and can fail on the first read."""

    def __init__(self, error=None):
        self.count, self.error = None, error

    def take(self, count):
        self.count = count
        if self.error:
            raise self.error
        return []


def download(monkeypatch, tmp_path, stream, *args):
    monkeypatch.setattr(cli, "stream", stream)
    monkeypatch.setattr(cli, "VIDEOS", tmp_path)
    monkeypatch.setattr("sys.argv", ["roboreview", "download", *args])
    return cli.main()


def test_download_fetches_the_two_shirt_packing_videos_by_default(tmp_path, monkeypatch):
    stream = Stream()
    assert download(monkeypatch, tmp_path, lambda factory, worker: stream) == 0
    assert stream.count == 2


def gated(_factory, _worker):
    raise DatasetNotFoundError("Dataset 'builddotai/Egocentric-10K' is a gated dataset on the Hub.")


@pytest.mark.parametrize("stream", [
    gated,  # refused when the stream is created
    lambda factory, worker: Stream(GatedRepoError(  # refused on the first shard read
        "401 Client Error", response=httpx.Response(401, request=httpx.Request("GET", "https://huggingface.co")))),
])
def test_a_gated_download_says_how_to_get_access(tmp_path, monkeypatch, stream):
    with pytest.raises(SystemExit, match="Egocentric-10K is gated: accept its conditions at .*then run hf auth login"):
        download(monkeypatch, tmp_path, stream)
