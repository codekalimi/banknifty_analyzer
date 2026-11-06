from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from bna.data import quality
from bna.data.store import normalise
from tests.fakes import IST, session_bars


def frame(rows: list[dict]) -> pd.DataFrame:
    return normalise(rows)


def test_expected_bars() -> None:
    assert quality.expected_bars("5minute") == 75
    assert quality.expected_bars("15minute") == 25
    assert quality.expected_bars("60minute") == 7
    assert quality.expected_bars("day") == 1


def test_clean_day() -> None:
    r = quality.check_candles(frame(session_bars(date(2026, 11, 6), "5minute")), "B", "5minute")
    assert r.issues == [] and r.full_days == 1 and r.days == 1


def test_detects_problems() -> None:
    d = date(2026, 11, 6)
    bars = session_bars(d, "5minute")
    del bars[10]  # missing bar
    bars.append(dict(bars[0]))  # duplicate
    bars[5] = dict(bars[5], high=bars[5]["low"] - 1)  # impossible OHLC
    r = quality.check_candles(frame(bars), "B", "5minute")
    kinds = r.by_kind()
    assert kinds["missing_bars"] == 1
    assert kinds["bad_ohlc"] == 1
    assert r.count("error") >= 1


def test_partial_today_and_special_session() -> None:
    d = date(2026, 11, 9)
    today = session_bars(d, "5minute")[:20]  # market still open
    r = quality.check_candles(frame(today), "B", "5minute", partial_day=d)
    assert r.issues == []
    muhurat = [
        {"date": datetime(2026, 11, 8, 18, 0), "open": 1, "high": 2, "low": 1, "close": 2, "volume": 0}
    ]
    r2 = quality.check_candles(frame(muhurat), "B", "5minute")
    assert {i.kind for i in r2.issues} >= {"outside_session", "weekend_session"}
    assert r2.count("error") == 0
    assert "missing_bars" not in r2.by_kind()  # an evening-only session is not "missing" its day bars


def test_off_grid_bar() -> None:
    bars = session_bars(date(2026, 11, 6), "5minute")
    bars.append(dict(bars[3], date=datetime(2026, 11, 6, 10, 2, tzinfo=IST)))
    r = quality.check_candles(frame(bars), "B", "5minute")
    assert "off_grid" in r.by_kind()


def test_cross_check_days() -> None:
    daily = frame(session_bars(date(2026, 11, 5), "day") + session_bars(date(2026, 11, 6), "day"))
    intra = frame(session_bars(date(2026, 11, 5), "5minute"))
    daily_late = frame(session_bars(date(2026, 11, 4), "day"))
    issues = quality.cross_check_days(pd.concat([daily_late, daily]), intra, "B", "5minute")
    assert [i.day for i in issues] == []  # 6 Nov is after the last intraday day: not judged yet
    intra2 = frame(session_bars(date(2026, 11, 4), "5minute") + session_bars(date(2026, 11, 6), "5minute"))
    issues2 = quality.cross_check_days(pd.concat([daily_late, daily]), intra2, "B", "5minute")
    assert [i.day for i in issues2] == [date(2026, 11, 5)]
