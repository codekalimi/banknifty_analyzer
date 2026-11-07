from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from bna.backtest.outcomes import next_day_outcomes
from bna.backtest.rules_report import add_combos
from bna.backtest.stats import evaluate, verdict, wilson


def test_wilson_interval() -> None:
    lo, hi = wilson(60, 100)
    assert lo == pytest.approx(0.502, abs=0.002) and hi == pytest.approx(0.691, abs=0.002)
    assert wilson(0, 0) == (0.0, 1.0)


def test_next_day_outcomes() -> None:
    d = pd.DataFrame(
        {
            "ts": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07"]),
            "open": [100.0, 103, 99],
            "high": [105.0, 106, 104],
            "low": [99.0, 101, 98],
            "close": [104.0, 102, 103],
        }
    )
    o = next_day_outcomes(d)
    assert len(o) == 2  # the last day has no outcome yet
    assert o.loc[0, "cc_pct"] == pytest.approx((102 / 104 - 1) * 100)
    assert o.loc[0, "oc_pct"] == pytest.approx((102 / 103 - 1) * 100)
    assert o.loc[0, "gap_pct"] == pytest.approx((103 / 104 - 1) * 100)
    assert bool(o.loc[0, "ext_up"]) and not bool(o.loc[0, "ext_down"])


def _frame(n: int, edge: float, seed: int = 1) -> pd.DataFrame:
    """Synthetic days: the rule fires bullish on every other day; on those days 'up' happens
    with probability 0.5 + edge, otherwise 0.5."""
    rng = np.random.default_rng(seed)
    fired = np.arange(n) % 2 == 0
    p_up = np.where(fired, 0.5 + edge, 0.5)
    up = rng.random(n) < p_up
    cc = np.where(up, 0.5, -0.5)
    return pd.DataFrame(
        {
            "R1_fired": fired,
            "R1_side": np.where(fired, 1, 0),
            "cc_pct": cc,
            "oc_pct": cc,
            "ext_up": up,
            "ext_down": ~up,
            "close_pos": 0.5,
        }
    )


def test_evaluate_detects_real_edge_and_ignores_noise() -> None:
    strong = evaluate(_frame(4000, 0.10), "R1", 1, "x")
    assert strong.edge > 0.05 and strong.p_value < 0.001 and strong.cc_p < 0.001
    noise = evaluate(_frame(4000, 0.0), "R1", 1, "x")
    assert abs(noise.edge) < 0.03 and noise.p_value > 0.01


def test_verdict_needs_out_of_sample() -> None:
    ins = evaluate(_frame(4000, 0.10, seed=2), "R1", 1, "in")
    good_oos = evaluate(_frame(2000, 0.10, seed=3), "R1", 1, "out")
    bad_oos = evaluate(_frame(2000, -0.10, seed=4), "R1", 1, "out")
    assert verdict(ins, good_oos).startswith("EDGE")
    assert verdict(ins, bad_oos) == "in-sample only (failed OOS)"


def test_combos_require_all_rules() -> None:
    df = pd.DataFrame(
        {
            "R18_fired": [True, True, False],
            "R18_side": [1, -1, 0],
            "R18_strength": [1.0, 0.5, 0],
            "R52_fired": [True, False, True],
            "R27_fired": [False, True, False],
            "R11_fired": [True, True, True],
            "R21_fired": [False, False, False],
            "expiry": [False, True, False],
        }
    )
    c = add_combos(df)
    assert list(c["C1_fired"]) == [True, False, False] and list(c["C1_side"]) == [1, 0, 0]
    assert list(c["C2_fired"]) == [False, True, False]
    assert list(c["C4_fired"]) == [True, False, False]  # excludes the expiry day
