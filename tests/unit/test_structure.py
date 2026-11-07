from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from bna.engine import structure as st
from bna.engine.params import latest_rules_file, load_params


def bars_from(path: Sequence[float], day: date = date(2026, 1, 5), wick: float = 2.0) -> pd.DataFrame:
    """5-minute bars whose closes follow `path` (open = previous close)."""
    t0 = datetime.combine(day, datetime.min.time()).replace(hour=9, minute=15)
    rows, prev = [], path[0]
    for i, c in enumerate(path):
        o = prev
        rows.append({"ts": t0 + timedelta(minutes=5 * i), "open": o, "high": max(o, c) + wick,
                     "low": min(o, c) - wick, "close": c})  # fmt: skip
        prev = c
    return pd.DataFrame(rows)


def ramp(a: float, b: float, n: int) -> list[float]:
    return [a + (b - a) * i / (n - 1) for i in range(n)]


def test_params_load_and_scale() -> None:
    p = load_params()
    assert latest_rules_file().name == "rules_v001.yaml"
    assert p.version == 1 and p.scale(59_000) == pytest.approx(1.18)


def test_zigzag_and_legs() -> None:
    path = ramp(100, 400, 20) + ramp(400, 250, 10)[1:] + ramp(250, 600, 20)[1:]
    b = bars_from(path)
    piv = st.zigzag(b, 100)
    assert [p.kind for p in piv] == ["L", "H", "L", "H"]
    assert piv[1].price == pytest.approx(402) and piv[2].price == pytest.approx(248)
    assert not piv[-1].confirmed
    legs = st.legs_from(b, piv)
    assert [round(lg.size) for lg in legs] == [304, -154, 354]
    assert legs[0].max_retrace < 0.1  # only the 2-point wicks


def test_box_and_breakout() -> None:
    path = ramp(1000, 1100, 5) + [1100 + (10 if i % 2 else -10) for i in range(30)] + ramp(1100, 1250, 6)
    boxes = st.find_boxes(bars_from(path), max_height=60, min_bars=24, confirm=20)
    b = next(x for x in boxes if x.bars >= 24)
    assert b.breakout == "up" and b.high - b.low <= 60


def test_sl_hunt_quick_break_and_back() -> None:
    level = st.Level(1000.0, ["close 02 Jan"])
    path = [1050] * 10 + [1030, 1000, 960, 990, 1010, 1040] + [1050] * 10
    hs = st.find_hunts(bars_from(path), [level], prev_close=1050, min_depth=30, max_depth=100,
                       reclaim_bars=6, rearm_bars=4, armed_bars=6)  # fmt: skip
    assert len(hs) == 1 and hs[0].side == "below" and hs[0].extreme == pytest.approx(958)


def test_close_at_level_does_not_reset_hold() -> None:
    level = st.Level(1000.0, ["round"])
    path = [1050] * 8 + [1000, 1000, 955, 1010] + [1030] * 5  # tests the level, then the quick break
    hs = st.find_hunts(bars_from(path), [level], 1050, 30, 100, 6, 4, 6)
    assert len(hs) == 1


def test_deep_break_is_not_a_hunt() -> None:
    level = st.Level(1000.0, ["round"])
    path = [1050] * 10 + [1000, 950, 850, 820, 900, 1010] + [1020] * 5
    assert st.find_hunts(bars_from(path), [level], 1050, 30, 100, 6, 4, 6) == []


def test_hunt_needs_level_to_hold_first() -> None:
    level = st.Level(1000.0, ["round"])
    path = [990, 1010, 1005, 960, 1010] + [1020] * 5  # never held above 1000 for 6 bars
    assert st.find_hunts(bars_from(path), [level], prev_close=990, min_depth=30, max_depth=100,
                         reclaim_bars=6, rearm_bars=4, armed_bars=6) == []  # fmt: skip


def test_open_gaps_and_partial_fill() -> None:
    d = pd.DataFrame({
        "ts": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"]),
        "open": [100, 130, 128, 140], "high": [110, 140, 135, 150], "low": [95, 125, 118, 133],
        "close": [108, 135, 130, 148],
    })  # fmt: skip
    gaps = st.open_gaps(d)
    assert len(gaps) == 1
    g = gaps[0]
    assert g.direction == "up" and g.original_low == 110 and g.original_high == 125
    assert (g.low, g.high) == (110, 118)  # the 7 Jan low (118) filled the top part
    assert g.filled_frac == pytest.approx(7 / 15)


def test_merge_and_round_levels() -> None:
    lv = st.merge_levels([(1000, "a"), (1020, "b"), (1100, "c")], merge=30)
    assert [x.price for x in lv] == [1000, 1100] and lv[0].kinds == ["a", "b"]
    assert st.round_levels(54_200, 55_600, 500) == [54_500, 55_000, 55_500]
