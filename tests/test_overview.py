"""Label errors, scores and the verdict (robocheck/overview.py)."""
from collections import Counter

import pytest

from robocheck import cli, names, overview, reviews, tasks

from loop_data import DATASET, FRAMES, STEPS, TASK, WRONG, folder, model_files_for, review, vid


def kinds(root, i, doc):
    return Counter(k for k, _, _ in overview.label_errors(overview.given_labels(root, vid(i)), doc))


def test_label_errors_whichever_draft_the_review_started_from(tmp_path):
    folder(tmp_path, 1)
    for draft in ("dataset", "claude", "model3"):
        doc = review(tmp_path, 0, draft=draft)
        assert kinds(tmp_path, 0, doc) == {"wrong_name": 1, "boundary": 2}  # "open door", and the edge at 200 for 160


@pytest.mark.parametrize("truth, expected", [
    (WRONG, {}),
    ([(0, 80, "pick food"), (80, 225, "open door"), (225, 240, "place food")], {}),  # 25 frames: under a second
    ([(0, 80, "pick food"), (80, 240, "open door")], {"invented": 1, "boundary": 1}),
    ([(0, 40, "move"), (40, 80, "pick food"), (80, 200, "open door"), (200, 240, "place food")],
     {"missed": 1, "boundary": 1}),
    ([(0, 80, "pick food"), (80, 200, "open fridge"), (200, 240, "place food")], {"wrong_name": 1}),
])
def test_label_errors_by_time(tmp_path, truth, expected):
    folder(tmp_path, 1)
    assert kinds(tmp_path, 0, review(tmp_path, 0, truth, draft="claude")) == expected


def edited(root, edits):
    """A review that started from the dataset's labels (WRONG), with the reviewer's own edits applied."""
    folder(root, 1)
    doc = review(root, 0, WRONG)
    for edit in edits:
        ids = [s.id for s in sorted((s for s in doc.segments if s.level == "subtask"), key=lambda s: s.start_frame)
               if s.review.status != "rejected"]
        edit = {**edit, "id": ids[edit["id"]]} if "id" in edit else edit
        doc = reviews.apply_edit(doc, edit, "me", locked=True)
    return doc


@pytest.mark.parametrize("edits", [
    [],
    [{"op": "set_text", "id": 1, "text": "open fridge"}],
    [{"op": "set_bounds", "id": 1, "start_frame": 80, "end_frame": 160}],
    [{"op": "delete", "id": 1}],
    [{"op": "set_text", "id": 0, "text": "grab"}, {"op": "set_bounds", "id": 2, "start_frame": 235, "end_frame": 240}],
])
def test_the_matching_agrees_with_the_review_record(tmp_path, edits):
    """On a review that started from the dataset's labels the record itself says what changed (reviews.errors)."""
    doc = edited(tmp_path, edits)
    recorded = Counter(k for found in reviews.errors(doc).values() for k in found)
    assert kinds(tmp_path, 0, doc) == recorded


def test_a_chosen_mistake_counts_only_on_the_datasets_labels(tmp_path):
    folder(tmp_path, 1)
    for draft, expected in (("dataset", {"out_of_order": 1}), ("claude", {})):
        doc = review(tmp_path, 0, WRONG, draft=draft)
        next(s for s in doc.segments if s.text == "open door").review.error_type = "out_of_order"
        assert kinds(tmp_path, 0, doc) == expected


def test_fixes_count_each_changed_step_once(tmp_path):
    assert overview.fixes(edited(tmp_path, [])) == 0
    doc = edited(tmp_path, [{"op": "set_text", "id": 1, "text": "open fridge"}, {"op": "set_bounds", "id": 1, "start_frame": 80, "end_frame": 160}])
    assert overview.fixes(doc) == 1
    assert overview.fixes(edited(tmp_path, [{"op": "delete", "id": 0}])) == 1


def test_f1_needs_the_name_and_half_the_time():
    same = names.resolver({}, False)
    assert overview.f1(STEPS, STEPS, same) == 100
    assert overview.f1([(0, 80, "pick food"), (80, 160, "x"), (201, 240, "place food")], STEPS, same) == pytest.approx(100 / 3)
    twice = [(0, 50, "put cap"), (50, 100, "put cap")]  # two steps of one name in a row are two steps
    assert overview.f1([(0, 100, "put cap")], twice, same) == pytest.approx(200 / 3)
    assert overview.f1([], STEPS, same) == 0


@pytest.mark.parametrize("new, old, expected", [
    ([80, 80, 80, 80], [70, 70, 70, 85], ("better", 3, 4)),
    ([70, 70, 70, 85], [80, 80, 80, 80], ("worse", 3, 4)),
    ([90, 90, 70, 70], [70, 70, 80, 80], ("close", 0, 4)),  # a higher mean, but only half the episodes
    ([70.5, 70.5, 70.5, 70.5], [70, 70, 70, 70], ("close", 0, 4)),  # under a point
    ([90, 90, 90], [10, 10, 10], ("few", 0, 3)),
])
def test_verdict(new, old, expected):
    assert overview.verdict(dict(enumerate(new)), dict(enumerate(old))) == expected


def test_only_finished_usable_reviews_count(tmp_path):
    key = folder(tmp_path).key
    review(tmp_path, 0)
    review(tmp_path, 1, pending=1)
    review(tmp_path, 2, reject=True)
    review(tmp_path, 4)
    (tmp_path / "reviews" / f"{vid(3)}.json").write_text("{")
    page = overview.overview(tmp_path, key)
    assert (page["reviewed"], page["left_out"], page["errors"]["episodes"]) == (3, 1, 2)
    assert page["blocked"] == "Review 2 more episodes to train the first model"
    assert [(u["episode"], u["test"]) for u in page["unreadable"]] == [(3, True)]
    assert page["renamed"] == [["open door", "open fridge", 2]]


def test_an_older_model_is_marked_wrong_for_a_step_it_does_not_know(tmp_path):
    key = folder(tmp_path).key
    for i in range(8):
        review(tmp_path, i)
    model_files_for(tmp_path, key, 1, [(0, 80, "pick food"), (80, 160, "pick food"), (160, 240, "place food")])
    model_files_for(tmp_path, key, 2, STEPS, compared_with=1)
    (tmp_path / "models" / key / "current").write_text("2\n")
    rows = {r["name"]: r for r in overview.overview(tmp_path, key)["scores"]}
    assert rows["Model 1"]["mean"] == pytest.approx(200 / 3) and rows["Model 2"]["mean"] == 100
    assert rows["Model 2"]["scores"] == {"3": 100, "7": 100} and rows["Model 2"]["in_use"]
    page = overview.overview(tmp_path, key)
    assert page["verdict"] == {"verdict": "few", "won": 0, "of": 2, "new": "Model 2", "old": "Model 1", "in_use": True}
    assert page["blocked"] is None
    review(tmp_path, 3, [(0, FRAMES, "pick food")])  # an edited test review changes the scores
    assert overview.overview(tmp_path, key)["scores"][-1]["scores"]["3"] < 100


def test_nothing_new_until_a_review_or_the_names_change(tmp_path):
    key = folder(tmp_path).key
    docs = {vid(i): review(tmp_path, i) for i in range(4)}
    listed = names.add({}, [t for _, _, t in STEPS], False)
    names.save(tmp_path, key, listed)
    model_files_for(tmp_path, key, 1, STEPS, learned_from=overview.learned_from(docs, listed))
    assert overview.overview(tmp_path, key)["blocked"] == "No new reviews since Model 1"
    names.save(tmp_path, key, {**listed, "pick food": ["take food"]})
    assert overview.overview(tmp_path, key)["blocked"] is None
    names.save(tmp_path, key, listed)
    review(tmp_path, 0)
    page = overview.overview(tmp_path, key)
    assert page["blocked"] is None and page["new"] == 1
    names.path_of(tmp_path, key).write_text("{")
    assert "names/" in overview.overview(tmp_path, key)["blocked"]


def test_the_model_in_use_drafts_first(tmp_path):
    task = folder(tmp_path)
    for n in (1, 2, 3):
        path = tasks.draft_path(tmp_path, task.key, n, vid(0))
        path.parent.mkdir(parents=True)
        path.write_text("{}")
    (tmp_path / "models" / task.key / "current").write_text("2\n")
    assert [d.label for d in tasks.drafts(tmp_path, vid(0), task)] == ["Model 2", "Model 3", "Model 1", "Dataset labels"]


def test_a_task_exports_any_finished_review_and_names_one_with_a_gap(tmp_path, monkeypatch, capsys):
    pq = pytest.importorskip("pyarrow.parquet")
    task = folder(tmp_path, 5)
    review(tmp_path, 0, draft="claude")
    review(tmp_path, 1, STEPS[:2])  # nothing after frame 160
    review(tmp_path, 2, pending=1)
    review(tmp_path, 3, WRONG)
    monkeypatch.setattr("sys.argv", ["cli", "export", DATASET, "--task", TASK, "--root", str(tmp_path)])
    assert cli.main() == 0
    said = capsys.readouterr().out
    assert 'episode 1: f160-f240 after "open fridge" has no subtask' in said and "episode 2: not finished" in said
    table = pq.read_table(tmp_path / "exports" / f"{task.key}.labels.parquet")
    assert [(r["episode_index"], r["start_frame"], r["end_frame"], r["text"], r["source"], r["error_type"])
            for r in table.to_pylist()] == [
        (0, 0, 80, "pick food", "dataset", []), (0, 80, 160, "open fridge", "human-reviewed", ["wrong_name", "boundary"]),
        (0, 160, 240, "place food", "human-reviewed", ["boundary"]),
        *((3, a, b, t, "dataset", []) for a, b, t in WRONG)]
    monkeypatch.setattr("sys.argv", ["cli", "export", DATASET, "--task", "Nope", "--root", str(tmp_path)])
    with pytest.raises(SystemExit, match="'Nope' of owner/set is not imported here\nimported:\n  owner/set --task 'Restock'"):
        cli.main()
