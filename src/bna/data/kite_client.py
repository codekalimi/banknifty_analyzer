"""Thin, read-only wrapper around the official Kite SDK.

Adds request pacing (Kite allows ~3 historical requests/second), retries with backoff for
network errors and rate limits, and turns token errors into NeedLoginError.
Only data endpoints are exposed: this project never places orders.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol

from kiteconnect import KiteConnect
from kiteconnect import exceptions as kex

from bna.config import Settings
from bna.data.auth import NeedLoginError, valid_token
from bna.ops.logsetup import register_secret
from bna.secrets import SecretStore

log = logging.getLogger(__name__)


class SessionRefusedError(NeedLoginError):
    """Kite refuses even the profile call: the login is no longer usable (e.g. reset before 06:00)."""


class KiteData(Protocol):
    """The subset of KiteConnect we use (lets tests pass a fake)."""

    def historical_data(
        self,
        instrument_token: int,
        from_date: datetime,
        to_date: datetime,
        interval: str,
        continuous: bool = False,
        oi: bool = False,
    ) -> Any: ...
    def instruments(self, exchange: str | None = None) -> Any: ...
    def profile(self) -> Any: ...


class KiteClient:
    def __init__(
        self,
        kite: KiteData,
        min_interval_s: float = 0.35,
        max_retries: int = 5,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._kite = kite
        self._min_interval = min_interval_s
        self._max_retries = max_retries
        self._sleep = sleep
        self._clock = clock
        self._last = float("-inf")
        self.requests = 0

    def _call[T](self, what: str, fn: Callable[[], T]) -> T:
        delay = 1.0
        for attempt in range(self._max_retries + 1):
            wait = self._last + self._min_interval - self._clock()
            if wait > 0:
                self._sleep(wait)
            self._last = self._clock()
            self.requests += 1
            try:
                return fn()
            except kex.TokenException as e:
                raise NeedLoginError(f"Kite rejected the login token ({e}). Run: bna auth login") from e
            except (kex.NetworkException, kex.GeneralException, ConnectionError, TimeoutError) as e:
                if attempt == self._max_retries:
                    raise
                log.warning("kite %s failed (%s), retry %d in %.0fs", what, e, attempt + 1, delay)
                self._sleep(delay)
                delay = min(delay * 2, 30.0)
        raise AssertionError("unreachable")

    def historical(
        self, token: int, start: datetime, end: datetime, interval: str, oi: bool = False
    ) -> list[dict[str, Any]]:
        rows = self._call(
            f"historical {token} {interval} {start:%Y-%m-%d}..{end:%Y-%m-%d}",
            lambda: self._kite.historical_data(token, start, end, interval, continuous=False, oi=oi),
        )
        return _expect(list, rows, "historical")

    def instruments(self, exchange: str) -> list[dict[str, Any]]:
        return _expect(
            list,
            self._call(f"instruments {exchange}", lambda: self._kite.instruments(exchange)),
            "instruments",
        )

    def check_session(self) -> None:
        """Raise SessionRefusedError if Kite no longer accepts this login at all."""
        try:
            self.profile()
        except kex.PermissionException as e:
            raise SessionRefusedError(
                f"Kite is refusing this login ({e}). Log in again: bna auth login"
            ) from e

    def profile(self) -> dict[str, Any]:
        return _expect(dict, self._call("profile", self._kite.profile), "profile")


def _expect[T](kind: type[T], value: object, what: str) -> T:
    if not isinstance(value, kind):
        raise TypeError(f"Kite {what} returned {type(value).__name__}, expected {kind.__name__}")
    return value


def sdk(api_key: str, access_token: str | None = None) -> KiteConnect:
    register_secret(api_key)
    k = KiteConnect(api_key=api_key, timeout=20)
    if access_token:
        register_secret(access_token)
        k.set_access_token(access_token)
    return k


def api_credentials(store: SecretStore) -> tuple[str, str]:
    key, secret = store.get("kite_api_key"), store.get("kite_api_secret")
    if not key or not secret:
        raise NeedLoginError(
            "Kite API key/secret not set. Run: bna secrets set kite_api_key (and kite_api_secret)"
        )
    register_secret(key)
    register_secret(secret)
    return key, secret


def connect(settings: Settings, store: SecretStore) -> KiteClient:
    """A ready-to-use client with today's token. Raises NeedLoginError if not logged in."""
    key, _ = api_credentials(store)
    rec = valid_token(store)
    return KiteClient(
        sdk(key, rec.access_token),
        min_interval_s=settings.kite.request_interval_s,
        max_retries=settings.kite.max_retries,
    )
