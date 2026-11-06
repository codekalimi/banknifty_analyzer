from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from kiteconnect import exceptions as kex

from bna.data.auth import NeedLoginError
from bna.data.kite_client import KiteClient


class Flaky:
    def __init__(self, failures: int, exc: Exception) -> None:
        self.failures, self.exc, self.calls = failures, exc, 0

    def historical_data(self, *a: Any, **k: Any) -> list[dict[str, Any]]:
        self.calls += 1
        if self.calls <= self.failures:
            raise self.exc
        return [{"date": datetime(2026, 1, 1), "open": 1, "high": 1, "low": 1, "close": 1, "volume": 0}]

    def instruments(self, exchange: str | None = None) -> list[dict[str, Any]]:
        return []

    def profile(self) -> dict[str, Any]:
        return {}


class Clock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s

    def now(self) -> float:
        return self.t


def test_retries_then_succeeds() -> None:
    clk = Clock()
    k = Flaky(2, kex.NetworkException("Too many requests", code=429))
    c = KiteClient(k, max_retries=3, sleep=clk.sleep, clock=clk.now)
    assert len(c.historical(1, datetime(2026, 1, 1), datetime(2026, 1, 2), "day")) == 1
    assert k.calls == 3
    assert 1.0 in clk.sleeps and 2.0 in clk.sleeps  # exponential backoff


def test_gives_up_after_max_retries() -> None:
    clk = Clock()
    c = KiteClient(Flaky(9, kex.NetworkException("down")), max_retries=2, sleep=clk.sleep, clock=clk.now)
    with pytest.raises(kex.NetworkException):
        c.historical(1, datetime(2026, 1, 1), datetime(2026, 1, 2), "day")


def test_token_error_means_login() -> None:
    c = KiteClient(Flaky(1, kex.TokenException("expired")), sleep=lambda s: None)
    with pytest.raises(NeedLoginError, match="bna auth login"):
        c.historical(1, datetime(2026, 1, 1), datetime(2026, 1, 2), "day")


def test_pacing_between_requests() -> None:
    clk = Clock()
    c = KiteClient(Flaky(0, Exception()), min_interval_s=0.35, sleep=clk.sleep, clock=clk.now)
    for _ in range(3):
        c.historical(1, datetime(2026, 1, 1), datetime(2026, 1, 2), "day")
    assert clk.sleeps == [pytest.approx(0.35), pytest.approx(0.35)]
