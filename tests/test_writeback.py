"""Write-back (eng D13, C12, C13): apply-labels writes reviewed labels into a new folder in the dataset's own layout,
and importing that folder gives the reviewed labels back. On the synthetic packed dataset of test_lerobot.py."""
import json

import pytest

from robocheck import cli, lerobot
from test_lerobot import ROWS, make_labelled, subtask  # tests/ is on sys.path under pytest

pa, pq = pytest.importorskip("pyarrow"), pytest.importorskip("pyarrow.parquet")
FPS, DATA = 20, "data/chunk-000/file-000.parquet"
GIVEN = {0: [subtask("make tea", 0.0, style="plan"), subtask("grasp", 0.0), subtask("fold", 0.5123),
             subtask("tidy", 0.9)],  # episode 0: 25 frames
         1: [subtask("fold", 0.0)]}  # episode 2 has no labels
REVIEWED = [(0, 0, 10, "grasp"), (0, 10, 18, "fold"), (0, 18, 25, "smooth")]  # tidy renamed


def sidecar(path, rows):
    lerobot.write_sidecar([{"episode_index": e, "start_frame": a, "end_frame": b, "text": t, "source": "vlm",
                            "error_type": []} for e, a, b, t in rows], path, {"dataset": "owner/set"})
    return path


@pytest.fixture
def dataset(tmp_path):
    d = make_labelled(tmp_path, GIVEN, ROWS)
    table = pq.read_table(d / DATA)
    with pq.ParquetWriter(d / DATA, table.schema) as w:  # one row group per episode, as LeRobot writes them
        at = 0
        for r in ROWS:
            w.write_table(table.slice(at, r["length"]))
            at += r["length"]
    pq.write_table(pa.Table.from_pylist([{"episode_index": 9, "frame_index": 0, "language_persistent": []}]),
                   d / "data" / "chunk-000" / "file-001.parquet")  # holds no reviewed episode
    return d


def row_groups(path):
    meta = pq.ParquetFile(path).metadata
    return [meta.row_group(i).num_rows for i in range(meta.num_row_groups)]


def lists(path, episode):
    t = pq.read_table(path, columns=["episode_index", "language_persistent"]).to_pylist()
    return [r["language_persistent"] for r in t if r["episode_index"] == episode]


def test_the_written_copy_reimports_to_the_reviewed_labels_and_keeps_everything_else(dataset, tmp_path):
    out = tmp_path / "out"
    assert lerobot.apply_labels(dataset, sidecar(tmp_path / "labels.parquet", REVIEWED), out) == {"episodes": 1, "files": 1}
    new = lists(out / DATA, 0)
    assert len(new) == 25 and all(n == new[0] for n in new)  # the whole new list on every frame (C13)
    assert [(r["style"], r["content"], r["timestamp"]) for r in new[0]] == [
        ("plan", "make tea", 0.0), ("subtask", "grasp", 0.0),
        ("subtask", "fold", 0.5123),  # kept as given: its own timestamp, not 10 / 20
        ("subtask", "smooth", 0.9)]  # renamed: starts at 18 / 20
    assert lists(out / DATA, 1) == lists(dataset / DATA, 1)  # an episode not in the sidecar is untouched
    segs, notes = lerobot.spans_from_starts(lerobot.subtask_starts(out / DATA)[0], FPS, 25)
    assert [(0, s.start_frame, s.end_frame, s.text) for s in segs] == REVIEWED and notes == []
    before, after = pq.read_table(dataset / DATA), pq.read_table(out / DATA)
    assert after.schema == before.schema and after.drop(["language_persistent"]).equals(before.drop(["language_persistent"]))
    for linked in ("meta", "videos", "data/chunk-000/file-001.parquet"):
        assert (out / linked).is_symlink() and (out / linked).resolve() == (dataset / linked).resolve()
    assert not (out / DATA).is_symlink()
    assert row_groups(out / DATA) == row_groups(dataset / DATA) == [r["length"] for r in ROWS]


def test_a_first_label_after_frame_0_is_written_as_it_is(dataset, tmp_path):
    lerobot.apply_labels(dataset, sidecar(tmp_path / "l.parquet", [(0, 5, 25, "fold")]), tmp_path / "out")
    segs, _ = lerobot.spans_from_starts(lerobot.subtask_starts(tmp_path / "out" / DATA)[0], FPS, 25)
    assert [(s.start_frame, s.end_frame, s.text) for s in segs] == [(5, 25, "fold")]


@pytest.mark.parametrize("rows, problem", [
    ([(0, 0, 10, "grasp"), (0, 12, 25, "fold")], 'episode 0: f10-f12 between "grasp" and "fold" has no subtask'),
    ([(0, 0, 10, "grasp"), (0, 10, 20, "fold")], 'episode 0: f20-f25 after "fold" has no subtask'),
    ([(0, 0, 10, "grasp"), (0, 10, 30, "fold")], "episode 0: the labels run to f30, past the episode's 25 frames"),
    ([(7, 0, 10, "grasp")], "episode 7 is not in set/data; download it first"),
    ([(2, 0, 30, "grasp")], "episode 2 has no subtask rows in set to replace"),
])
def test_labels_the_layout_cant_hold_are_refused_and_nothing_is_written(dataset, tmp_path, rows, problem):
    with pytest.raises(ValueError, match="1 problems; nothing written") as err:
        lerobot.apply_labels(dataset, sidecar(tmp_path / "l.parquet", rows), tmp_path / "out")
    assert problem in str(err.value) and not (tmp_path / "out").exists()


def test_statistics_of_the_label_column_are_refused(dataset, tmp_path):
    labels = sidecar(tmp_path / "l.parquet", REVIEWED)
    (dataset / "meta" / "stats.json").write_text(json.dumps({"action": {"mean": [0]}}))  # other features: fine
    lerobot.apply_labels(dataset, labels, tmp_path / "ok")
    (dataset / "meta" / "stats.json").write_text(json.dumps({"language_persistent": {"count": [25]}}))
    with pytest.raises(ValueError, match=r"keeps statistics of language_persistent \(meta/stats.json\)"):
        lerobot.apply_labels(dataset, labels, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_another_label_layout_or_a_used_folder_is_refused(dataset, tmp_path):
    labels = sidecar(tmp_path / "l.parquet", REVIEWED)
    (tmp_path / "used").mkdir()
    (tmp_path / "used" / "x").write_text("")
    with pytest.raises(ValueError, match="used is not empty; give a new folder"):
        lerobot.apply_labels(dataset, labels, tmp_path / "used")
    info = json.loads((dataset / "meta" / "info.json").read_text())
    del info["features"]["language_persistent"]
    info["features"]["subtask_index"] = {"dtype": "int64"}
    (dataset / "meta" / "info.json").write_text(json.dumps(info))
    with pytest.raises(ValueError, match="keeps its labels in subtask_index, which robocheck does not read"):
        lerobot.apply_labels(dataset, labels, tmp_path / "out")


def test_the_sidecar_keeps_its_columns_types_and_provenance(tmp_path):
    path = tmp_path / "l.parquet"
    lerobot.write_sidecar([{"episode_index": 3, "start_frame": 0, "end_frame": 9, "text": "fold", "source": "human-reviewed",
                            "error_type": ["wrong_name", "boundary"]}], path,
                          {"dataset": "o/s", "revision": "abc", "commit": "1234567"})
    table = pq.read_table(path)
    assert table.to_pylist() == [{"episode_index": 3, "start_frame": 0, "end_frame": 9, "text": "fold",
                                  "source": "human-reviewed", "error_type": ["wrong_name", "boundary"]}]
    kind = table.schema.field("error_type").type
    assert pa.types.is_list(kind) and kind.value_type == pa.string()
    assert {k.decode(): v.decode() for k, v in table.schema.metadata.items()} == {
        "robocheck.dataset": "o/s", "robocheck.revision": "abc", "robocheck.commit": "1234567"}


def test_the_command_says_what_it_wrote_or_why_not(dataset, tmp_path, monkeypatch, capsys):
    labels = sidecar(tmp_path / "l.parquet", REVIEWED)
    monkeypatch.setattr("sys.argv", ["robocheck", "apply-labels", str(dataset), str(labels), "--out", str(tmp_path / "o")])
    assert cli.main() == 0
    assert capsys.readouterr().out.startswith("1 episodes' labels written into 1 data files in ")
    with pytest.raises(SystemExit, match="apply-labels FAILED: .* is not empty"):
        cli.main()
