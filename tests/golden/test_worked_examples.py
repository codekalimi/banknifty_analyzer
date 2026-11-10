"""Golden tests: the fact engine must see what we saw by hand on 29 Oct - 6 Nov 2026.

These are the worked examples from the study sessions (B1 SL hunts, double top, the two gaps,
close near the high before each gap up). Prices are exact Kite data from tests/fixtures/market.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from bna.data import calendar as cal
from bna.data.marketview import CandleCache, LookAheadError, MarketView
from bna.data.store import CandleStore
from bna.engine.facts import Facts, build_facts
from bna.engine.params import load_params

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "market"
REPO_CAL = Path(__file__).resolve().parents[2] / "calendar"


@pytest.fixture(scope="module")
def tc() -> cal.TradingCalendar:
    store = CandleStore(FIX)
    days = cal.past_trading_days(store)
    hol = cal.load_holidays(REPO_CAL / "nse_holidays.csv")
    df = pd.read_csv(REPO_CAL / "banknifty_expiries.csv")
    exp = [
        cal.ExpiryInfo(date.fromisoformat(d), k, s)
        for d, k, s in zip(df["date"], df["kind"], df["status"], strict=True)
    ]
    future = cal.future_trading_days(days[-1], date(2027, 3, 31), hol)
    return cal.TradingCalendar(days + future, exp, hol)


@pytest.fixture(scope="module")
def cache() -> CandleCache:
    return CandleCache(CandleStore(FIX))


@pytest.fixture(scope="module")
def facts(cache: CandleCache, tc: cal.TradingCalendar) -> dict[date, Facts]:
    p = load_params()
    days = [
        date(2026, 10, 29),
        date(2026, 10, 30),
        date(2026, 11, 2),
        date(2026, 11, 3),
        date(2026, 11, 4),
        date(2026, 11, 5),
        date(2026, 11, 6),
    ]
    return {d: build_facts(MarketView(cache, d), tc, p) for d in days}


def test_29_oct_close_near_high_breakout_b1(facts: dict[date, Facts]) -> None:
    f = facts[date(2026, 10, 29)]
    r18 = f.rule("R18")
    assert r18.fired and r18.side == "bullish" and f.today.close_pos > 0.9
    r14 = f.rule("R14")
    assert r14.fired and r14.side == "bullish" and r14.level == pytest.approx(54047.9, abs=1)
    box = next(b for b in f.boxes if b.day == date(2026, 10, 29) and b.breakout == "up")
    assert box.high == pytest.approx(54654, abs=10)  # the "B1" breakout line (hand-drawn at 54,631)
    assert f.rule("R45").level == pytest.approx(54778, abs=5)


def test_30_oct_b1_hunted_not_broken(facts: dict[date, Facts]) -> None:
    f = facts[date(2026, 10, 30)]
    r11 = f.rule("R11")
    assert r11.fired and r11.side == "bullish" and r11.level == pytest.approx(54654, abs=10)
    lows = [h["extreme"] for h in r11.evidence["hunts_today"]]
    assert min(lows) == pytest.approx(54580.75, abs=1)
    assert not f.rule("R24").fired  # closed on the level only AFTER a hunt below it: healthy, not a warning
    assert f.rule("R14").side == "bearish" and f.rule("R14").level == pytest.approx(55068.5, abs=1)


def test_2_nov_zone_defended_and_double_top(facts: dict[date, Facts]) -> None:
    f = facts[date(2026, 11, 2)]
    r11 = f.rule("R11")
    assert r11.fired and r11.evidence["times_hunted_recently"] >= 3
    r38 = f.rule("R38")
    assert r38.fired and r38.level == pytest.approx(55068.5, abs=1)
    assert r38.evidence["difference"] < 30
    assert f.rule("R18").fired and f.rule("R18").side == "bullish"
    assert f.rule("R14").level == pytest.approx(54582, abs=1)


def test_3_nov_big_gap_up(facts: dict[date, Facts]) -> None:
    f = facts[date(2026, 11, 3)]
    assert f.rule("R5").fired and f.today.true_gap == "up"
    g = next(g for g in f.gaps if g.formed == date(2026, 11, 3))
    assert (g.low, g.high) == (pytest.approx(55046.35, abs=0.01), pytest.approx(55174.10, abs=0.01))


def test_4_nov_close_at_high_before_gap(facts: dict[date, Facts]) -> None:
    f = facts[date(2026, 11, 4)]
    assert f.rule("R18").fired and f.today.close_pos > 0.9


def test_5_nov_gap_zone_exact(facts: dict[date, Facts]) -> None:
    f = facts[date(2026, 11, 5)]
    assert f.rule("R5").fired
    g = next(g for g in f.gaps if g.formed == date(2026, 11, 5))
    assert (g.low, g.high) == (pytest.approx(55946.85, abs=0.01), pytest.approx(56718.20, abs=0.01))
    assert g.position == "below"


def test_6_nov_friday_close_at_high(facts: dict[date, Facts]) -> None:
    f = facts[date(2026, 11, 6)]
    assert f.today.close == 59086.0 and f.today.close_pos == 1.0
    assert f.rule("R18").fired and f.rule("R27").fired
    assert f.calendar.next_trading_day == date(2026, 11, 9)
    assert f.calendar.next_expiry == date(2026, 11, 23) and f.calendar.trading_days_to_expiry == 10
    assert f.rule("R14").level == pytest.approx(57589, abs=2)  # operator's base for the run to 59,086
    formed = {g.formed for g in f.gaps if g.position == "below"}
    assert {date(2026, 11, 3), date(2026, 11, 5)} <= formed


def test_no_look_ahead(tc: cal.TradingCalendar, tmp_path: Path) -> None:
    """Facts for 29 Oct must be identical whether or not later candles exist."""
    full = CandleStore(FIX)
    cut = CandleStore(tmp_path)
    for sym in ("BANKNIFTY", "NIFTY"):
        for tf in ("day", "5minute"):
            cut.write(sym, tf, full.read(sym, tf, None, date(2026, 10, 30)))
    p = load_params()
    a = build_facts(MarketView(CandleCache(full), date(2026, 10, 29)), tc, p)
    b = build_facts(MarketView(CandleCache(cut), date(2026, 10, 29)), tc, p)
    assert a.model_dump() == b.model_dump()


def test_view_refuses_future(cache: CandleCache) -> None:
    v = MarketView(cache, date(2026, 10, 29))
    with pytest.raises(LookAheadError):
        v.range("BANKNIFTY", "5minute", date(2026, 10, 29), date(2026, 11, 2))
    assert v.daily("BANKNIFTY", 5)["ts"].iloc[-1].date() == date(2026, 10, 29)


def test_rules_plan_for_30_oct_buys_b1(facts: dict[date, Facts]) -> None:
    """Plan made at the 29 Oct close: flat open -> buy the B1 dip (the hunt we discussed)."""
    from bna.agent.rules_only import make_plan
    from bna.backtest.simulate import simulate

    p = load_params()
    pl = make_plan(facts[date(2026, 10, 29)], p)
    assert pl.bias == "bullish" and pl.for_day == date(2026, 10, 30)
    flat = pl.scenarios["flat"]
    assert flat.action == "buy" and flat.entry == pytest.approx(54654, abs=10)
    bars = CandleStore(FIX).read("BANKNIFTY", "5minute", date(2026, 10, 30), date(2026, 10, 31))
    r = simulate(pl, bars, p.plan.slippage_pts * facts[date(2026, 10, 29)].scale)
    assert r.open_type == "flat" and r.outcome == "target"  # 30 Oct dipped to 54,580.75 and ran to 55,068


def test_rules_plan_for_9_nov(facts: dict[date, Facts]) -> None:
    from bna.agent.rules_only import make_plan

    pl = make_plan(facts[date(2026, 11, 6)], load_params())
    assert pl.for_day == date(2026, 11, 9) and pl.bias == "bullish"
    assert pl.scenarios["flat"].entry == pytest.approx(59000, abs=1)  # the round-number dip


def test_trap_plan_fades_both_gaps(facts: dict[date, Facts]) -> None:
    """trap_v1: same flat plan as rules_v1, but every gap is traded against (R1/R4)."""
    from bna.agent.rules_only import make_plan

    f, p = facts[date(2026, 11, 6)], load_params()
    base, trap = make_plan(f, p), make_plan(f, p, "trap_v1")
    assert trap.bias == base.bias and trap.scenarios["flat"] == base.scenarios["flat"]
    up, down = trap.scenarios["gap_up"], trap.scenarios["gap_down"]
    assert up.action == "sell" and down.action == "buy"
    for sc in (up, down):
        assert sc.entry_type == "opening_range" and sc.or_bars == p.plan.trap_or_bars
        assert sc.target == pytest.approx(f.today.close, abs=0.1)  # the gap fill
