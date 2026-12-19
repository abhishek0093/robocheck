"""The Armnet benchmark's training subsets follow Macrodata's recipe, so our data-efficiency curve compares with theirs."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import numpy as np

spec = importlib.util.spec_from_file_location("armnet_run", Path(__file__).parents[1] / "benchmarks" / "armnet" / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)
ROLLOUTS, DEMOS = [f"r{i:02d}" for i in range(26)], [f"d{i}" for i in range(4)]  # a training fold of one task


def test_every_8_episodes_are_7_rollouts_and_1_demo_and_bigger_subsets_contain_smaller_ones():
    picked = {size: run.subset(ROLLOUTS, DEMOS, size, np.random.default_rng(7)) for size in (8, 16, 24)}
    for size, episodes in picked.items():
        assert len(episodes) == size and sum(e.startswith("d") for e in episodes) == size // 8
    assert set(picked[8]) < set(picked[16]) < set(picked[24])
    assert run.subset(ROLLOUTS, DEMOS, 8, np.random.default_rng(8)) != picked[8]  # another seed, another subset


def test_a_size_of_the_whole_pool_takes_every_episode():
    assert run.subset(ROLLOUTS, DEMOS, 30, np.random.default_rng(0)) == sorted(ROLLOUTS + DEMOS)
    assert run.subset(ROLLOUTS, DEMOS, 40, np.random.default_rng(0)) == sorted(ROLLOUTS + DEMOS)


def test_training_set_takes_each_task_from_the_other_folds_only():
    by_episode = {f"{t}{c}{i}": {"task": t, "cohort": c} for t in "ab" for c, n in (("rollout", 35), ("teleop-demo", 5))
                  for i in range(n)}
    folds = run.fold_of([{"episode": e, **x} for e, x in by_episode.items()])
    train = run.training_set(by_episode, folds, 1, 16, 0)
    assert len(train) == 32 and all(folds[e] != 1 for e in train)
    assert sorted(sum(by_episode[e]["cohort"] == "teleop-demo" for e in train if by_episode[e]["task"] == t)
                  for t in "ab") == [2, 2]


def test_attempt_rows_rate_each_attempt_and_leave_the_idle_tail_out():
    record = SimpleNamespace(fps=20.0, num_frames=200)  # 50 steps of 4 frames
    feats = np.zeros((50, 3), dtype=np.float32)
    feats[25:, 0] = 1  # the second attempt looks different
    line = {"task": "t", "subtasks": [{"start_sec": 0, "end_sec": 5, "label": "grasp", "rating": "excellent"},
                                      {"start_sec": 5, "end_sec": 9, "label": "grasp", "rating": "failed"},
                                      {"start_sec": 9, "end_sec": 10, "label": "End"}]}
    rows = run.attempt_rows(line, record, feats, {("t", "grasp"): 0, ("t", "End"): 1})
    assert [failed for _, failed in rows] == [False, True]
    first, second = (v for v, _ in rows)
    assert len(first) == 3 * 3 + 2 * 2 + 3 and first[0] == 0 and second[0] == 1
    assert first[3 * 3 + 2 * 2] == 0 and second[3 * 3 + 2 * 2] == 1  # only the second is the last attempt
    assert first[3] == 0 and first[6] == 1  # its last second is unchanged; the second after it shows the change


def test_failure_model_learns_a_signal_and_picks_its_threshold_inside_the_training_set():
    rng = np.random.default_rng(0)
    rows = {}
    for e in range(40):
        failed = [bool(f) for f in rng.integers(0, 2, 3)]
        rows[f"e{e}"] = [(np.concatenate([rng.normal(2.0 * f, 1, 8), [0.0, 1.0]]), f) for f in failed]
    predict, threshold = run.failure_model(rows, video_dims=8)
    test = [(np.concatenate([rng.normal(2.0 * f, 1, 8), [0.0, 1.0]]), f) for f in [True, False] * 50]
    accuracy = np.mean((predict(np.array([v for v, _ in test])) >= threshold) == np.array([f for _, f in test]))
    assert 0.05 <= threshold <= 0.95 and accuracy > 0.8


def test_back_to_back_retries_get_alternating_classes_so_the_decoder_can_split_them():
    line = {"task": "t", "subtasks": [{"start_sec": 0, "end_sec": 1, "label": "grasp"},
                                      {"start_sec": 1, "end_sec": 2, "label": "insert"},
                                      {"start_sec": 2, "end_sec": 3, "label": "insert"},
                                      {"start_sec": 3, "end_sec": 4, "label": "insert"},
                                      {"start_sec": 4, "end_sec": 5, "label": "End"}]}
    assert run.keys_of(line, True) == [("t", "grasp", 0), ("t", "insert", 0), ("t", "insert", 1), ("t", "insert", 0),
                                       ("t", "End", 0)]
    assert run.keys_of(line, False) == [("t", x["label"]) for x in line["subtasks"]]
    keys = sorted(set(run.keys_of(line, True)))
    steps = run.step_labels(line, SimpleNamespace(fps=20.0, num_frames=100), {k: i for i, k in enumerate(keys)}, True)
    assert len(run.segmenter.runs(steps)) == 5  # three inserts stay three attempts
