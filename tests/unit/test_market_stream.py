from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd

from bna.agent.schemas import Plan, Scenario
from bna.data.live_oi import COLUMNS, Contract, load_live
from bna.engine.params import load_params
from bna.live.feed import Watchdog, in_market, parse_tick
from bna.live.oi_recorder import OiRecorder
from bna.live.runner import Session, read_alerts

DAY = date(2026, 11, 13)
T0 = datetime.combine(DAY, time(9, 15))
FUT = Contract(1, "BANKNIFTY26NOVFUT", "BANKNIFTY", "FUT", date(2026, 11, 24), 0.0)
CE = Contract(2, "BANKNIFTY26NOV61000CE", "BANKNIFTY", "CE", date(2026, 11, 24), 61000.0)


# ------------------------------------------------------------------ watchdog


def test_watchdog_drops_a_quiet_stream_once_per_minute() -> None:
    d = Watchdog(stale_after=45, retry_after=60)
    d.tick(0)
    assert d.check(30, True, 0) == (30, False)
    _, drop = d.check(50, True, 0)
    assert drop and d.stale
    assert d.check(80, True, 0)[1] is False  # waits for the reconnect
    assert d.check(111, True, 0)[1] is True  # still quiet: try again
    assert d.tick(112) is True  # ticks back: the gap should be filled
    assert not d.stale and d.tick(113) is False


def test_watchdog_ignores_quiet_outside_market_hours() -> None:
    d = Watchdog(stale_after=45)
    assert d.check(500, False, 0) == (500, False) and not d.stale


def test_in_market() -> None:
    assert in_market(datetime(2026, 11, 13, 13, 6))
    assert not in_market(datetime(2026, 11, 13, 15, 30))
    assert not in_market(datetime(2026, 11, 14, 11, 0))  # Saturday


def test_parse_tick_trusts_only_todays_stamp() -> None:
    now = datetime(2026, 11, 13, 10, 0, 5)
    m = parse_tick({"instrument_token": 1, "last_price": 61000.5, "volume_traded": 900, "oi": 5,
                    "exchange_timestamp": datetime(2026, 11, 13, 10, 0, 1)}, now)  # fmt: skip
    assert m is not None and m.ts == datetime(2026, 11, 13, 10, 0, 1) and m.volume == 900 and m.oi == 5
    stamp_1970 = {"instrument_token": 9, "last_price": 1.0, "exchange_timestamp": datetime(1970, 1, 1)}
    old = parse_tick(stamp_1970, now)
    assert old is not None and old.ts == now and old.volume is None
    assert parse_tick({"instrument_token": 9, "last_price": 0}, now) is None


# ------------------------------------------------------------------ OI recorder


def ohlcvo(df: pd.DataFrame, ts: datetime) -> tuple[float, ...]:
    r = df.loc[ts].to_dict()
    return tuple(float(r[c]) for c in ("open", "high", "low", "close", "volume", "oi"))


def seed_frame() -> pd.DataFrame:
    rows = [
        # previous session's last candle, then today's first (still forming at start-up)
        (datetime(2026, 11, 12, 15, 25), 61500, 61520, 61490, 61510, 1000, 2_000_000),
        (T0, 61300, 61310, 61250, 61260, 400, 2_010_000),
    ]
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume", "oi"])
    return df.assign(name="BANKNIFTY", kind="FUT", expiry=FUT.expiry, strike=0.0)


def test_recorder_builds_candles_with_volume_and_oi(tmp_path: Path) -> None:
    rec = OiRecorder([FUT, CE], seed_frame())
    # still inside the seeded 09:15 candle
    assert rec.add(1, T0 + timedelta(minutes=2), 61240, volume=10_000, oi=2_011_000)
    assert rec.add(1, T0 + timedelta(minutes=3), 61330, volume=10_150, oi=2_012_000)
    # the 09:20 candle
    assert rec.add(1, T0 + timedelta(minutes=5, seconds=1), 61320, volume=10_200, oi=2_013_000)
    assert rec.add(1, T0 + timedelta(minutes=7), 61280, volume=10_500, oi=None)  # no OI in this tick
    assert not rec.add(1, T0 + timedelta(minutes=1), 61000, volume=10_600, oi=1)  # late tick
    assert not rec.add(1, T0 - timedelta(minutes=1), 61000, volume=1, oi=1)  # pre-open
    assert not rec.add(99, T0 + timedelta(minutes=6), 1, volume=1, oi=1)  # not a followed contract
    rec.add(2, T0 + timedelta(minutes=6), 410.5, volume=50, oi=70_000)

    rec.save(tmp_path, DAY)
    df = load_live(tmp_path, DAY)
    assert df is not None and list(df.columns) == COLUMNS
    fut = df[df["kind"] == "FUT"].set_index("ts")
    # the first tick only sets the volume base; a late tick's volume goes to the current candle
    assert ohlcvo(fut, T0) == (61300, 61330, 61240, 61330, 400 + 150, 2_012_000)
    assert ohlcvo(fut, T0 + timedelta(minutes=5)) == (61320, 61320, 61280, 61280, 50 + 300 + 100, 2_013_000)
    ce = df[df["kind"] == "CE"].set_index("ts")
    assert ohlcvo(ce, T0 + timedelta(minutes=5)) == (410.5, 410.5, 410.5, 410.5, 0, 70_000)
    assert set(ce["strike"]) == {61000}


def test_recorder_refill_keeps_the_forming_candle(tmp_path: Path) -> None:
    rec = OiRecorder([FUT], seed_frame())
    rec.add(1, T0 + timedelta(minutes=1), 61200, volume=100, oi=2_011_000)
    rec.add(1, T0 + timedelta(minutes=16), 61400, volume=900, oi=2_020_000)  # 09:30, after a gap
    gap = pd.DataFrame(
        [
            (T0 + timedelta(minutes=5), 61250, 61290, 61230, 61280, 300, 2_015_000),
            (T0 + timedelta(minutes=10), 61280, 61390, 61270, 61380, 350, 2_018_000),
            (T0 + timedelta(minutes=15), 61380, 61395, 61360, 61390, 120, 2_019_000),
        ],
        columns=["ts", "open", "high", "low", "close", "volume", "oi"],
    ).assign(name="BANKNIFTY", kind="FUT", expiry=FUT.expiry, strike=0.0)
    rec.seed(gap)
    f = rec.frame().set_index("ts")
    assert ohlcvo(f, T0 + timedelta(minutes=10))[3] == 61380  # the missed candle is filled
    o, h, lo, c, _, _ = ohlcvo(f, T0 + timedelta(minutes=15))
    assert (o, h, lo, c) == (61380, 61400, 61360, 61400)  # ticks and history merged


# ------------------------------------------------------------------ gap fill for the alerts


def test_backfill_fills_missed_candles_without_repeating_alerts(tmp_path: Path) -> None:
    buy = Scenario(action="buy", entry_type="limit", entry=980, stop=950, target=1040)
    plan = Plan(source="manual", made_on=date(2026, 11, 12), for_day=DAY, prev_close=1000, flat_band=20,
                bias="bullish", confidence=0.5, scenarios={"flat": buy, "gap_up": Scenario(action="none"),
                "gap_down": Scenario(action="none")})  # fmt: skip
    sess = Session(tmp_path, "t", {"rules": plan}, load_params(), "live")
    sess.on_tick(T0, 1000)
    sess.on_tick(T0 + timedelta(minutes=1), 1002)
    # the stream went quiet; Kite's candles show the dip to 975 (entry) that the ticks missed
    hist = pd.DataFrame(
        [
            (T0, 1000, 1004, 998, 1001),
            (T0 + timedelta(minutes=5), 1001, 1003, 975, 985),
            (T0 + timedelta(minutes=10), 985, 995, 982, 990),
        ],
        columns=["ts", "open", "high", "low", "close"],
    )
    sess.backfill(hist, T0 + timedelta(minutes=12))
    sess.backfill(hist, T0 + timedelta(minutes=13))  # again: nothing new
    kinds = [a["kind"] for a in read_alerts(tmp_path, "t")]
    assert kinds == ["open", "entry"]
    assert [r[0] for r in sess.bars.rows][-1] == T0 + timedelta(minutes=10)
