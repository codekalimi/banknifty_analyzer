from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from bna.data import ingest
from bna.data.instruments import resolve
from bna.data.kite_client import KiteClient
from bna.data.store import CandleStore
from tests.fakes import FakeKite, session_bars


def client(k: FakeKite) -> KiteClient:
    return KiteClient(k, min_interval_s=0, sleep=lambda s: None)


def test_plan_chunks_respects_limits() -> None:
    ch = ingest.plan_chunks(date(2024, 1, 1), date(2024, 12, 31), "5minute")
    assert len(ch) == 4
    assert ch[0] == (datetime(2024, 1, 1), datetime(2024, 4, 9, 23, 59, 59))
    assert all((b.date() - a.date()).days < 100 for a, b in ch)
    assert ch[-1][1].date() == date(2024, 12, 31)
    days = sum((b.date() - a.date()).days + 1 for a, b in ch)
    assert days == 366  # no gaps, no overlaps
    assert ingest.plan_chunks(date(2024, 1, 2), date(2024, 1, 1), "day") == []


def test_store_ist_naive_and_idempotent(tmp_path: Path) -> None:
    s = CandleStore(tmp_path)
    rows = session_bars(date(2024, 12, 31), "5minute") + session_bars(date(2025, 1, 1), "5minute")
    assert s.write("BANKNIFTY", "5minute", rows) == 150
    assert s.write("BANKNIFTY", "5minute", rows) == 0  # re-running adds nothing
    assert [f.name for f in s.files("BANKNIFTY", "5minute")] == ["2024.parquet", "2025.parquet"]
    df = s.read("BANKNIFTY", "5minute")
    assert len(df) == 150 and df["ts"].is_monotonic_increasing
    assert df["ts"].iloc[0] == pd.Timestamp("2024-12-31 09:15")  # IST wall-clock, no timezone
    assert df["ts"].dt.tz is None
    assert s.last_ts("BANKNIFTY", "5minute") == datetime(2025, 1, 1, 15, 25)
    day = s.read("BANKNIFTY", "5minute", date(2025, 1, 1), date(2025, 1, 2))
    assert len(day) == 75


def test_newest_value_wins(tmp_path: Path) -> None:
    s = CandleStore(tmp_path)
    bars = session_bars(date(2025, 1, 1), "5minute")
    s.write("X", "5minute", bars)
    fixed = dict(bars[-1], close=99_999.0, high=100_000.0)
    s.write("X", "5minute", [fixed])
    assert s.read("X", "5minute")["close"].iloc[-1] == 99_999.0


def test_update_then_incremental(tmp_path: Path) -> None:
    k = FakeKite(first_day=date(2024, 6, 1))
    c, s = client(k), CandleStore(tmp_path)
    r = ingest.update(c, s, "BANKNIFTY", 260105, "5minute", date(2024, 1, 1), date(2024, 7, 31))
    assert r.empty_chunks == 1  # Jan-Apr: before the fake's history starts
    n1 = s.info("BANKNIFTY", "5minute").rows
    assert n1 == 75 * 43  # 20 weekdays in Jun 2024 + 23 in Jul
    k.calls.clear()
    r2 = ingest.update(c, s, "BANKNIFTY", 260105, "5minute", date(2024, 1, 1), date(2024, 8, 2))
    assert k.calls[0][1].date() == date(2024, 7, 31)  # restarts from the last stored day
    assert r2.rows_added == 75 * 2


def test_backfill_only_fills_before_first(tmp_path: Path) -> None:
    k = FakeKite(first_day=date(2024, 1, 1))
    c, s = client(k), CandleStore(tmp_path)
    ingest.fetch_range(c, s, "NIFTY", 256265, "day", date(2024, 3, 1), date(2024, 3, 31))
    k.calls.clear()
    r = ingest.backfill(c, s, "NIFTY", 256265, "day", date(2024, 1, 1))
    assert r is not None and k.calls[0][2].date() == date(2024, 2, 29)
    assert s.first_ts("NIFTY", "day") == datetime(2024, 1, 1)
    assert ingest.backfill(c, s, "NIFTY", 256265, "day", date(2024, 1, 1)) is None  # nothing left


def test_resolve_instruments_cached(tmp_path: Path) -> None:
    k = FakeKite()
    toks = resolve(client(k), tmp_path, {"BANKNIFTY": "NSE:NIFTY BANK", "VIX": "NSE:INDIA VIX"})
    assert toks == {"BANKNIFTY": 260105, "VIX": 264969}
    assert len(list((tmp_path / "instruments").glob("NSE_*.csv"))) == 1


def test_holiday_gap_is_not_a_problem(tmp_path: Path) -> None:
    hol = date(2024, 8, 15)
    k = FakeKite(first_day=date(2024, 8, 1), holidays={hol})
    s = CandleStore(tmp_path)
    ingest.fetch_range(client(k), s, "BANKNIFTY", 1, "5minute", date(2024, 8, 1), date(2024, 8, 31))
    days = set(s.read("BANKNIFTY", "5minute")["ts"].dt.date)
    assert hol not in days and hol - timedelta(days=1) in days


def test_refused_chunk_is_recorded_and_skipped(tmp_path: Path) -> None:
    from kiteconnect import exceptions as kex

    class Refuses(FakeKite):
        def historical_data(self, instrument_token, from_date, to_date, interval, continuous=False, oi=False):  # type: ignore[override]
            if from_date >= datetime(2024, 4, 1):
                raise kex.PermissionException("Insufficient permission", code=403)
            return super().historical_data(instrument_token, from_date, to_date, interval)

    s = CandleStore(tmp_path)
    r = ingest.fetch_range(client(Refuses()), s, "VIX", 1, "5minute", date(2024, 1, 1), date(2024, 12, 31))
    assert r.chunks == 4 and len(r.errors) == 3
    assert s.info("VIX", "5minute").rows > 0


def test_daily_candles_stored_at_midnight(tmp_path: Path) -> None:
    from tests.fakes import IST

    s = CandleStore(tmp_path)
    ohlc = {"open": 1.0, "low": 1.0, "volume": 0}
    s.write("B", "day", [
        {"date": datetime(2015, 1, 1, 9, 15, tzinfo=IST), "high": 2.0, "close": 2.0, **ohlc},
        {"date": datetime(2015, 1, 1, 0, 0, tzinfo=IST), "high": 3.0, "close": 3.0, **ohlc},
    ])  # fmt: skip
    df = s.read("B", "day")
    assert len(df) == 1 and df["ts"].iloc[0] == pd.Timestamp("2015-01-01") and df["close"].iloc[0] == 3


def test_dead_session_stops_download(tmp_path: Path) -> None:
    import pytest
    from kiteconnect import exceptions as kex

    from bna.data.kite_client import SessionRefusedError

    class Dead(FakeKite):
        def historical_data(self, *a, **k):  # type: ignore[override]
            raise kex.PermissionException("Insufficient permission", code=403)

        def profile(self):  # type: ignore[override]
            raise kex.PermissionException("Insufficient permission", code=403)

    k = Dead()
    with pytest.raises(SessionRefusedError):
        ingest.fetch_range(
            client(k), CandleStore(tmp_path), "B", 1, "5minute", date(2024, 1, 1), date(2024, 12, 31)
        )
