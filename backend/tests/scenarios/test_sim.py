from pathlib import Path

import pytest

from canary.sim.generator import golden_hash, load_params
from canary.sim.inspect import summarize

GOLDEN = Path(__file__).parents[1] / "golden" / "seed42.sha256"


def test_golden_hash():  # regenerate deliberately: python -m canary.sim.inspect --golden > tests/golden/seed42.sha256
    assert golden_hash(42) == GOLDEN.read_text().strip()


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_28_days_fast_and_rules_within_targets(seed):
    s = summarize(seed, 28)
    assert s["seconds"] < 15
    for rule, (lo, hi) in load_params()["rule_targets_per_day"].items():
        assert lo <= s["outcomes"][(rule, "fired")] / 28 <= hi, rule
