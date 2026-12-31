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
    lerobot.write_sidecar([{"episode_index": e, "start_frame": a, "end_frame": b, "text": t, "source": "dataset",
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
    assert lerobot.apply_labels(dataset, sidecar(tmp_path / "labels.parquet", REVIEWED), out) == {
        "episodes": 1, "files": 1, "loader": "skipped, LeRobot is not installed here"}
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


@pytest.fixture(autouse=True)
def no_loader(monkeypatch):
    """Whatever this environment has, the tests of the copy itself run without LeRobot."""
    real = lerobot.importlib.util.find_spec
    monkeypatch.setattr(lerobot.importlib.util, "find_spec", lambda name: None if name == "lerobot" else real(name))


def damaged(monkeypatch, change):
    """apply_labels with one written data file changed just before the checks."""
    real = lerobot.check_copy

    def check(dataset_dir, out, *rest):
        change(out)
        real(dataset_dir, out, *rest)
    monkeypatch.setattr(lerobot, "check_copy", check)


def drop_a_row(out):
    pq.write_table(pq.read_table(out / DATA).slice(1), out / DATA)


def swap_labels(out):
    table = pq.read_table(out / DATA)
    rows = table["language_persistent"].to_pylist()
    rows[-1] = rows[0]  # the last episode gets the first one's
    i = table.schema.get_field_index("language_persistent")
    pq.write_table(table.set_column(i, "language_persistent", pa.array(rows, table.schema.field(i).type)), out / DATA)


def break_a_link(out):
    (out / "videos").unlink()
    (out / "videos").symlink_to(out / "nowhere")


@pytest.mark.parametrize("change, problem", [(drop_a_row, "columns other than the labels changed"),
                                             (swap_labels, r"episode \d does not hold the labels it should"),
                                             (break_a_link, "links that lead nowhere: videos")])
def test_a_copy_that_differs_never_gets_the_name_asked_for(dataset, tmp_path, monkeypatch, change, problem):
    labels = sidecar(tmp_path / "l.parquet", REVIEWED)
    with monkeypatch.context() as m:
        damaged(m, change)
        with pytest.raises(ValueError, match=problem):
            lerobot.apply_labels(dataset, labels, tmp_path / "out")
    assert not (tmp_path / "out").exists() and (tmp_path / ".out.unfinished").exists()
    lerobot.apply_labels(dataset, labels, tmp_path / "out")  # the next run replaces what was left
    assert (tmp_path / "out" / DATA).exists() and not (tmp_path / ".out.unfinished").exists()


@pytest.mark.parametrize("code, stderr, expected", [
    (0, "", "passed (LeRobot 9.9"), (3, "x\nFileNotFoundError gone", "skipped, LeRobot 9.9 can't load the original folder")])
def test_lerobots_own_loader_is_asked_when_it_is_installed(dataset, tmp_path, monkeypatch, code, stderr, expected):
    calls = []
    monkeypatch.setattr(lerobot.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(lerobot.importlib.metadata, "version", lambda name: "9.9")
    monkeypatch.setattr(lerobot.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)) or
                        lerobot.subprocess.CompletedProcess(cmd, code, "", stderr))
    labels = sidecar(tmp_path / "l.parquet", REVIEWED)
    assert lerobot.apply_labels(dataset, labels, tmp_path / "out")["loader"].startswith(expected)
    assert calls[0][0][-1] == "0" and calls[0][1]["env"]["HF_HUB_OFFLINE"] == "1"


def test_a_loader_error_on_the_copy_is_a_failure(dataset, tmp_path, monkeypatch):
    monkeypatch.setattr(lerobot.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(lerobot.importlib.metadata, "version", lambda name: "9.9")
    monkeypatch.setattr(lerobot.subprocess, "run", lambda cmd, **kw: lerobot.subprocess.CompletedProcess(cmd, 1, "", "24 frames, not 25"))
    with pytest.raises(ValueError, match="LeRobot 9.9 does not load the result .*24 frames, not 25"):
        lerobot.apply_labels(dataset, sidecar(tmp_path / "l.parquet", REVIEWED), tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_a_first_label_after_frame_0_is_written_as_it_is(dataset, tmp_path):
    lerobot.apply_labels(dataset, sidecar(tmp_path / "l.parquet", [(0, 5, 25, "fold")]), tmp_path / "out")
    segs, _ = lerobot.spans_from_starts(lerobot.subtask_starts(tmp_path / "out" / DATA)[0], FPS, 25)
    assert [(s.start_frame, s.end_frame, s.text) for s in segs] == [(5, 25, "fold")]


@pytest.mark.parametrize("rows, problem", [
    ([(0, 0, 10, "grasp"), (0, 12, 25, "fold")], 'episode 0: f10-f12 between "grasp" and "fold" has no subtask'),
    ([(0, 0, 10, "grasp"), (0, 10, 20, "fold")], 'episode 0: f20-f25 after "fold" has no subtask'),
    ([(0, 0, 10, "grasp"), (0, 10, 30, "fold")], "episode 0: the labels run to f30, past the episode's 25 frames"),
    ([(7, 0, 10, "grasp")], "episode 7 is not in set/data; download it first"),
])
def test_labels_the_layout_cant_hold_are_refused_and_nothing_is_written(dataset, tmp_path, rows, problem):
    with pytest.raises(ValueError, match="1 problems; nothing written") as err:
        lerobot.apply_labels(dataset, sidecar(tmp_path / "l.parquet", rows), tmp_path / "out")
    assert problem in str(err.value) and not (tmp_path / "out").exists()


def test_an_episode_with_no_labels_yet_gets_them_after_its_other_rows(dataset, tmp_path):
    lerobot.apply_labels(dataset, sidecar(tmp_path / "l.parquet", [(2, 0, 10, "grasp"), (2, 10, 30, "fold")]), tmp_path / "out")
    rows = lists(tmp_path / "out" / DATA, 2)
    assert len(rows) == 30 and all(r == rows[0] for r in rows)
    assert rows[0] == [subtask("grasp", 0.0), subtask("fold", 0.5)]
    plan = subtask("make tea", 0.0, style="plan")
    assert lerobot.relabelled([plan], [(0, 9, "grasp")], FPS) == [plan, subtask("grasp", 0.0)]


@pytest.fixture
def unlabelled(dataset):
    """The dataset with no label column at all, in two data files."""
    info = json.loads((dataset / "meta" / "info.json").read_text())
    del info["features"]["language_persistent"]
    (dataset / "meta" / "info.json").write_text(json.dumps(info))
    for f in (dataset / "data").rglob("*.parquet"):
        pq.write_table(pq.read_table(f).drop(["language_persistent"]).replace_schema_metadata({"pandas": "{}"}), f)
    return dataset


def test_a_dataset_with_no_label_column_gets_one_in_every_file(unlabelled, tmp_path):
    out, other = tmp_path / "out", "data/chunk-000/file-001.parquet"
    done = lerobot.apply_labels(unlabelled, sidecar(tmp_path / "l.parquet", REVIEWED), out)
    assert (done["episodes"], done["files"]) == (1, 2)
    assert lists(out / DATA, 0)[24] == [subtask("grasp", 0.0), subtask("fold", 0.5), subtask("smooth", pytest.approx(0.9))]
    assert lists(out / DATA, 1) == [[]] * 35 and lists(out / other, 9) == [[]]
    assert pq.read_schema(out / DATA).field("language_persistent").type == pq.read_schema(out / other).field("language_persistent").type
    assert pq.read_table(out / DATA).drop(["language_persistent"]).equals(pq.read_table(unlabelled / DATA))
    before, after = (json.loads((d / "meta" / "info.json").read_text()) for d in (unlabelled, out))
    assert after["features"].pop("language_persistent") == {"dtype": "language", "shape": [1], "names": None}
    assert after == before
    assert (out / "meta" / "episodes").is_symlink() and not (out / "meta").is_symlink()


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
    said = capsys.readouterr().out
    assert said.startswith("1 episodes' labels written into 1 data files in ") and "skipped, LeRobot is not installed" in said
    with pytest.raises(SystemExit, match="apply-labels FAILED: .* is not empty"):
        cli.main()


def test_the_loader_sees_only_the_cameras_that_were_downloaded(dataset, tmp_path):
    cameras = lambda d: [k for k, f in json.loads((d / "meta" / "info.json").read_text())["features"].items()  # noqa: E731
                         if f["dtype"] == "video"]
    assert cameras(dataset) == ["observation.images.top", "observation.images.wrist"]  # the wrist has no files
    assert lerobot.loader_view(dataset, tmp_path / "view") == ["observation.images.wrist"]
    assert cameras(tmp_path / "view") == ["observation.images.top"]
    assert (tmp_path / "view" / DATA).exists() and not (tmp_path / "view" / "meta" / "info.json").is_symlink()
