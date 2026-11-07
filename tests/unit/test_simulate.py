from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd
import pytest

from bna.agent.schemas import Plan, Scenario
from bna.backtest.simulate import simulate

NONE = Scenario(action="none")


def bars(rows: list[tuple[float, float, float, float]], start: str = "09:15") -> pd.DataFrame:
    t0 = datetime.combine(date(2026, 11, 9), time.fromisoformat(start))
    return pd.DataFrame(
        [
            {"ts": t0 + timedelta(minutes=5 * i), "open": o, "high": h, "low": lo, "close": c}
            for i, (o, h, lo, c) in enumerate(rows)
        ]
    )


def plan(flat: Scenario, gap_up: Scenario = NONE, gap_down: Scenario = NONE) -> Plan:
    return Plan(
        source="manual",
        made_on=date(2026, 11, 6),
        for_day=date(2026, 11, 9),
        prev_close=1000,
        flat_band=20,
        bias="bullish",
        confidence=0.5,
        scenarios={"flat": flat, "gap_up": gap_up, "gap_down": gap_down},
    )


BUY = Scenario(action="buy", entry_type="limit", entry=980, stop=950, target=1040)


def test_limit_buy_hits_target() -> None:
    b = bars([(1000, 1005, 985, 990), (990, 992, 978, 985), (985, 1010, 984, 1008), (1008, 1045, 1005, 1040)])
    r = simulate(plan(BUY), b, slippage=0)
    assert (r.outcome, r.entry, r.exit) == ("target", 980, 1040)
    assert r.r == pytest.approx(2.0)


def test_stop_and_target_in_same_bar_counts_as_stop() -> None:
    b = bars([(1000, 1001, 979, 985), (985, 1050, 940, 1000)])
    assert simulate(plan(BUY), b, slippage=0).outcome == "stop"


def test_entry_bar_can_stop_but_not_target() -> None:
    b = bars([(1000, 1001, 945, 960)])  # fills at 980 and falls through the stop in the same bar
    r = simulate(plan(BUY), b, slippage=0)
    assert r.outcome == "stop" and r.points == pytest.approx(-30)
    b2 = bars([(1000, 1050, 979, 1045), (1045, 1046, 1044, 1045)])  # entry bar also traded 1050: not counted
    assert simulate(plan(BUY), b2, slippage=0).outcome == "target"  # target reached only on the next bar


def test_open_beyond_stop_is_no_trade() -> None:
    b = bars([(1000, 1001, 990, 995), (945, 950, 930, 940)])  # opens below the 950 stop
    assert simulate(plan(BUY), b, slippage=0).outcome == "no_trade"


def test_r_uses_planned_risk() -> None:
    b = bars([(1000, 1001, 990, 995), (970, 975, 960, 972), (972, 1045, 970, 1040)])
    r = simulate(plan(BUY), b, slippage=0)
    assert r.entry == 970 and r.r == pytest.approx((1040 - 970) / 30, abs=0.001)  # planned risk 980 - 950


def test_gap_through_fills_at_open() -> None:
    b = bars([(1000, 1001, 990, 995), (970, 975, 960, 972), (972, 1045, 970, 1040)])
    r = simulate(plan(BUY), b, slippage=0)
    assert r.entry == 970  # opened below the limit: filled at the open (better price)


def test_no_entry_after_cutoff() -> None:
    b = bars([(1000, 1001, 979, 985)], start="13:35")
    assert simulate(plan(BUY), b, slippage=0).outcome == "no_fill"


def test_gap_open_selects_scenario_and_no_fill() -> None:
    gap_buy = Scenario(action="buy", entry_type="limit", entry=1000, stop=960, target=1080)
    b = bars([(1050, 1060, 1040, 1055), (1055, 1070, 1045, 1060)])
    r = simulate(plan(BUY, gap_up=gap_buy), b, slippage=0)
    assert r.open_type == "gap_up" and r.outcome == "no_fill"


def test_time_exit_and_slippage() -> None:
    late = Scenario(
        action="buy", entry=980, stop=950, target=1040, entry_until=time(15, 20), exit_at=time(15, 15)
    )
    b = bars([(1000, 1001, 979, 985), (985, 990, 984, 988)], start="15:10")
    r = simulate(plan(late), b, slippage=2)
    assert r.outcome == "time" and r.entry == 982 and r.exit == 986  # 980+2 in, 988-2 out


def test_opening_range_reclaim() -> None:
    sc = Scenario(action="buy", entry_type="opening_range", or_bars=2, target=1000)
    b = bars([(950, 955, 940, 944), (944, 952, 938, 950), (950, 958, 949, 957), (957, 1002, 956, 1000)])
    r = simulate(plan(BUY, gap_down=sc), b, slippage=0)
    assert r.open_type == "gap_down" and r.entry == 955 and r.stop == 938 and r.outcome == "target"


def test_invalid_scenario_rejected() -> None:
    with pytest.raises(ValueError, match="stop < entry < target"):
        Scenario(action="buy", entry=1000, stop=1010, target=1100)
