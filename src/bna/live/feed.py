"""One Kite websocket for everything live: the index (for the alerts) and the OI contracts.

A watchdog checks that ticks keep coming during market hours. If the stream goes quiet for
`stale_after` seconds while the socket still looks open (it happened on 13 Nov 2026: no ticks
from 13:06, no error), it drops the connection so KiteTicker reconnects and subscribes again.

Read-only: prices, volume and OI. This never places orders.
"""

from __future__ import annotations

import logging
import queue
import time as _time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from bna.live.watcher import SESSION_END, SESSION_START

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class MarketTick:
    token: int
    ts: datetime
    price: float
    volume: float | None  # the day's running total (None for an index)
    oi: float | None


@dataclass
class FeedHealth:
    """What the status bar shows about the stream."""

    state: str = "connecting"  # connecting / live / stale / reconnecting / closed
    connected_at: str | None = None
    last_tick: str | None = None
    quiet_s: float = 0.0
    reconnects: int = 0
    stale_events: int = 0
    instruments: int = 0
    log: list[str] = field(default_factory=list)

    def note(self, now: datetime, msg: str) -> None:
        self.log = [*self.log[-9:], f"{now:%H:%M:%S} {msg}"]

    def public(self) -> dict:
        return {
            "state": self.state,
            "connected_at": self.connected_at,
            "last_tick": self.last_tick,
            "quiet_s": round(self.quiet_s),
            "reconnects": self.reconnects,
            "stale_events": self.stale_events,
            "instruments": self.instruments,
            "log": self.log,
        }


def in_market(now: datetime) -> bool:
    return now.weekday() < 5 and SESSION_START <= now.time() < SESSION_END


def parse_tick(t: dict, now: datetime) -> MarketTick | None:
    if not t.get("last_price"):
        return None
    stamp = t.get("exchange_timestamp") or t.get("last_trade_time")
    # after hours Kite can send 1970 for an index: trust only a stamp from today
    ts = stamp.replace(tzinfo=None) if isinstance(stamp, datetime) and stamp.date() == now.date() else now
    vol, oi = t.get("volume_traded"), t.get("oi")
    return MarketTick(
        token=int(t["instrument_token"]),
        ts=ts,
        price=float(t["last_price"]),
        volume=float(vol) if vol is not None else None,
        oi=float(oi) if oi is not None else None,
    )


class Watchdog:
    """Decides when a quiet stream should be dropped. Kept apart from Kite so it can be tested."""

    def __init__(self, stale_after: float = 45.0, retry_after: float = 60.0) -> None:
        self.stale_after, self.retry_after = stale_after, retry_after
        self.last_tick_m: float | None = None
        self.last_drop_m: float = float("-inf")
        self.stale = False

    def tick(self, mono: float) -> bool:
        """A tick arrived. Returns True if this ends a stale spell (time to fill the gap)."""
        self.last_tick_m = mono
        was, self.stale = self.stale, False
        return was

    def check(self, mono: float, market_open: bool, started_m: float) -> tuple[float, bool]:
        """Returns (seconds quiet, drop the connection now?)."""
        since = mono - (self.last_tick_m if self.last_tick_m is not None else started_m)
        if not market_open or since < self.stale_after:
            return since, False
        self.stale = True
        if mono - self.last_drop_m >= self.retry_after:
            self.last_drop_m = mono
            return since, True
        return since, False


class KiteFeed:
    """Iterate to get batches of ticks (or None once a second when quiet)."""

    def __init__(
        self,
        api_key: str,
        access_token: str,
        tokens: list[int],
        tz,
        stop: Callable[[], bool],
        stale_after: float = 45.0,
    ) -> None:
        self.api_key, self.access_token = api_key, access_token
        self.tokens = sorted(set(tokens))
        self.tz, self.stop = tz, stop
        self.health = FeedHealth(instruments=len(self.tokens))
        self.dog = Watchdog(stale_after)
        self.recovered = False  # set when ticks come back after a stale spell; the caller clears it
        self._q: queue.Queue = queue.Queue()
        self._kws: Any = None

    def now(self) -> datetime:
        return datetime.now(self.tz).replace(tzinfo=None)

    def _connect(self) -> None:
        from kiteconnect import KiteTicker

        kws: Any = KiteTicker(self.api_key, self.access_token, reconnect=True, reconnect_max_tries=300)

        def on_ticks(ws, ticks):
            self._q.put(ticks)

        def on_connect(ws, response):
            log.info("kite websocket connected (%d instruments)", len(self.tokens))
            ws.subscribe(self.tokens)
            ws.set_mode(ws.MODE_FULL, self.tokens)
            n = self.now()
            if self.health.connected_at is not None:
                self.health.reconnects += 1
            if self.health.state != "stale":  # stay "stale" until ticks really come back
                self.health.state = "live"
            self.health.connected_at = n.isoformat(timespec="seconds")
            self.health.note(n, "connected")

        def on_close(ws, code, reason):
            log.warning("kite websocket closed: %s %s", code, reason)
            self.health.state = "reconnecting"
            self.health.note(self.now(), f"closed ({code})")

        def on_error(ws, code, reason):
            log.warning("kite websocket error: %s %s", code, reason)
            self.health.note(self.now(), f"error ({code})")

        def on_reconnect(ws, n):
            log.warning("kite websocket reconnecting (%s)", n)
            self.health.state = "reconnecting"

        kws.on_ticks, kws.on_connect, kws.on_close = on_ticks, on_connect, on_close
        kws.on_error, kws.on_reconnect = on_error, on_reconnect
        kws.connect(threaded=True)
        self._kws = kws

    def _drop(self) -> None:
        """Force a reconnect: drop the socket and let KiteTicker's own retry open a new one."""
        ws = getattr(self._kws, "ws", None)
        if ws is None:
            return
        try:
            from twisted.internet import reactor

            reactor.callFromThread(ws.dropConnection, abort=True)  # type: ignore[attr-defined]
        except Exception:
            log.warning("could not drop the quiet websocket", exc_info=True)

    def __iter__(self) -> Iterator[list[MarketTick] | None]:
        self._connect()
        started = _time.monotonic()
        try:
            while not self.stop():
                try:
                    raw = self._q.get(timeout=1.0)
                except queue.Empty:
                    raw = None
                mono, now = _time.monotonic(), self.now()
                if raw:
                    out = [m for m in (parse_tick(t, now) for t in raw) if m is not None]
                    if out:
                        if self.dog.tick(mono):
                            self.recovered = True
                            self.health.note(now, "ticks are back")
                        self.health.state = "live"
                        self.health.quiet_s = 0.0
                        self.health.last_tick = out[-1].ts.isoformat(timespec="seconds")
                        yield out
                        continue
                quiet, drop = self.dog.check(mono, in_market(now), started)
                self.health.quiet_s = quiet
                if self.dog.stale and self.health.state != "stale":
                    self.health.state = "stale"
                    self.health.stale_events += 1
                    self.health.note(now, f"no ticks for {quiet:.0f} s")
                    log.warning("kite stream quiet for %.0f s", quiet)
                if drop:
                    self.health.note(now, "reconnecting (stale)")
                    log.warning("dropping the quiet kite websocket to reconnect")
                    self._drop()
                yield None
        finally:
            self.health.state = "closed"
            try:
                if self._kws is not None:
                    self._kws.close()
            except Exception:
                log.debug("websocket close failed", exc_info=True)
