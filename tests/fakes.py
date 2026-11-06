"""Fake Kite that serves synthetic candles, so tests never touch the network."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
STEP = {"5minute": 5, "15minute": 15}


def session_bars(day: date, tf: str, base: float = 50_000.0) -> list[dict[str, Any]]:
    if tf == "day":
        return [{"date": datetime.combine(day, time(), IST), "open": base, "high": base + 200,
                 "low": base - 200, "close": base + 50, "volume": 0}]  # fmt: skip
    n = STEP[tf]
    out = []
    t = datetime.combine(day, time(9, 15), IST)
    end = datetime.combine(day, time(15, 30), IST)
    i = 0
    while t < end:
        p = base + i
        out.append({"date": t, "open": p, "high": p + 10, "low": p - 10, "close": p + 5, "volume": 0})
        t += timedelta(minutes=n)
        i += 1
    return out


class FakeKite:
    def __init__(self, first_day: date = date(2024, 1, 1), holidays: set[date] | None = None) -> None:
        self.first_day = first_day
        self.holidays = holidays or set()
        self.calls: list[tuple[int, datetime, datetime, str]] = []

    def historical_data(self, instrument_token: int, from_date: datetime, to_date: datetime, interval: str,
                        continuous: bool = False, oi: bool = False) -> list[dict[str, Any]]:  # fmt: skip
        self.calls.append((instrument_token, from_date, to_date, interval))
        out: list[dict[str, Any]] = []
        d = max(from_date.date(), self.first_day)
        while d <= to_date.date():
            if d.weekday() < 5 and d not in self.holidays:
                out += session_bars(d, interval)
            d += timedelta(days=1)
        return out

    def instruments(self, exchange: str | None = None) -> list[dict[str, Any]]:
        return [
            {"instrument_token": 260105, "tradingsymbol": "NIFTY BANK", "segment": "INDICES"},
            {"instrument_token": 256265, "tradingsymbol": "NIFTY 50", "segment": "INDICES"},
            {"instrument_token": 264969, "tradingsymbol": "INDIA VIX", "segment": "INDICES"},
        ]

    def profile(self) -> dict[str, Any]:
        return {"user_id": "AB1234", "user_name": "Test User"}

    def generate_session(self, request_token: str, api_secret: str) -> dict[str, Any]:
        assert request_token == "REQTOKEN123" and api_secret == "SECRET"
        return {"access_token": "ACCESSTOKEN999", "user_id": "AB1234"}
