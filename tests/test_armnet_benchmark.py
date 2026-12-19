"""The Armnet benchmark's training subsets follow Macrodata's recipe, so our data-efficiency curve compares with theirs."""
import importlib.util
from pathlib import Path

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
