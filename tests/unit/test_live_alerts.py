from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd
import pytest

from bna.agent.schemas import Plan, Scenario
from bna.backtest.simulate import simulate
from bna.engine.params import load_params
from bna.live.runner import Session, read_alerts, read_status, replay_ticks
from bna.live.watcher import BarBuilder

NONE = Scenario(action="none")
DAY = date(2026, 11, 9)


def bars(rows: Sequence[tuple[float, float, float, float]]) -> pd.DataFrame:
    t0 = datetime.combine(DAY, time(9, 15))
    return pd.DataFrame(
        [
            {"ts": t0 + timedelta(minutes=5 * i), "open": o, "high": h, "low": lo, "close": c}
            for i, (o, h, lo, c) in enumerate(rows)
        ]
    )


def plan(flat: Scenario = NONE, gap_up: Scenario = NONE, gap_down: Scenario = NONE) -> Plan:
    return Plan(
        source="manual",
        made_on=date(2026, 11, 6),
        for_day=DAY,
        prev_close=1000,
        flat_band=20,
        bias="bullish",
        confidence=0.5,
        scenarios={"flat": flat, "gap_up": gap_up, "gap_down": gap_down},
    )


def play(tmp_path: Path, pl: Plan, b: pd.DataFrame) -> list[dict]:
    sess = Session(tmp_path, "t", {"rules": pl}, load_params(), "replay")
    sess.run(iter(replay_ticks(b, speed=0)), lambda: False)
    return read_alerts(tmp_path, "t")


def test_bar_builder_makes_five_minute_bars() -> None:
    bb = BarBuilder()
    t = datetime.combine(DAY, time(9, 15))
    assert not bb.add(t - timedelta(minutes=1), 990)  # pre-open tick ignored
    for sec, px in ((0, 1000), (60, 1010), (120, 995), (299, 1003), (300, 1004), (400, 999)):
        bb.add(t + timedelta(seconds=sec), px)
    f = bb.frame()
    assert list(f["ts"].dt.strftime("%H:%M")) == ["09:15", "09:20"]
    assert f.iloc[0][["open", "high", "low", "close"]].tolist() == [1000, 1010, 995, 1003]
    assert f.iloc[1][["open", "high", "low", "close"]].tolist() == [1004, 1004, 999, 999]


BUY = Scenario(action="buy", entry_type="limit", entry=980, stop=950, target=1040)
DAYS = {
    "target": [
        (1000, 1005, 985, 990),
        (990, 992, 978, 985),
        (985, 1010, 984, 1008),
        (1008, 1045, 1005, 1040),
    ],
    "stop": [(1000, 1001, 979, 985), (985, 990, 940, 945), (945, 960, 940, 950)],
    "no_fill": [(1000, 1010, 990, 1005)] * 60,
}


@pytest.mark.parametrize("name", list(DAYS))
def test_live_alerts_match_the_backtest(tmp_path: Path, name: str) -> None:
    b = bars(DAYS[name])
    p = load_params()
    pl = plan(flat=BUY)
    r = simulate(pl, b, p.plan.slippage_pts * p.scale(pl.prev_close))
    kinds = [a["kind"] for a in play(tmp_path, pl, b)]
    assert kinds[0] == "open"
    if r.outcome in ("target", "stop"):
        assert kinds[1:] == ["entry", r.outcome]
    else:
        assert "entry" not in kinds and kinds[-1] == "no_entry"


def test_opening_range_alerts_arm_then_enter(tmp_path: Path) -> None:
    sc = Scenario(action="buy", entry_type="opening_range", or_bars=2, target=1000)
    rows = [(960, 970, 955, 965), (965, 972, 958, 968), (968, 975, 966, 974), (974, 1002, 973, 1001)]
    alerts = play(tmp_path, plan(gap_down=sc), bars(rows))
    assert [a["kind"] for a in alerts] == ["open", "armed", "entry", "target"]
    assert alerts[1]["price"] == 972  # the 2-bar range high
    assert "Gap down" in alerts[0]["title"]


def test_stand_aside_and_status_file(tmp_path: Path) -> None:
    alerts = play(tmp_path, plan(), bars([(1000, 1001, 999, 1000)]))
    assert [a["kind"] for a in alerts] == ["open"] and "stand aside" in alerts[0]["body"]
    st = read_status(tmp_path, "t")
    assert st is not None and st["running"] is False and st["ticks"] == 4
    assert (tmp_path / "alerts" / "t.bars.parquet").exists()
