"""Download candles from Kite into the store.

- Requests are split into chunks no longer than Kite allows per timeframe.
- Each chunk is written as soon as it arrives, so an interrupted download keeps what it got.
- `update` re-downloads from the start of the last stored day (to complete a partial day)
  up to now. `backfill` fills history before the first stored candle. Neither re-downloads
  the middle; use `fetch_range` to repair a specific period.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from kiteconnect import exceptions as kex

from bna.data.kite_client import KiteClient
from bna.data.store import CandleStore

log = logging.getLogger(__name__)

# Max calendar days per historical request (Kite limits, kept slightly conservative).
MAX_DAYS: dict[str, int] = {
    "minute": 60,
    "3minute": 100,
    "5minute": 100,
    "15minute": 200,
    "30minute": 200,
    "60minute": 400,
    "day": 2000,
}


@dataclass
class IngestResult:
    symbol: str
    timeframe: str
    start: date
    end: date
    chunks: int = 0
    empty_chunks: int = 0
    rows_received: int = 0
    rows_added: int = 0
    errors: list[str] = field(default_factory=list)


def plan_chunks(start: date, end: date, tf: str) -> list[tuple[datetime, datetime]]:
    """Inclusive [start, end] dates -> list of (from 00:00, to 23:59:59) request windows."""
    if tf not in MAX_DAYS:
        raise ValueError(f"unknown timeframe {tf!r}")
    if end < start:
        return []
    step = MAX_DAYS[tf]
    out: list[tuple[datetime, datetime]] = []
    cur = start
    while cur <= end:
        last = min(cur + timedelta(days=step - 1), end)
        out.append((datetime.combine(cur, time()), datetime.combine(last, time(23, 59, 59))))
        cur = last + timedelta(days=1)
    return out


Progress = Callable[[IngestResult, int, int], None]


def fetch_range(
    client: KiteClient,
    store: CandleStore,
    symbol: str,
    token: int,
    tf: str,
    start: date,
    end: date,
    progress: Progress | None = None,
) -> IngestResult:
    res = IngestResult(symbol, tf, start, end)
    chunks = plan_chunks(start, end, tf)
    for i, (a, b) in enumerate(chunks, 1):
        res.chunks += 1
        try:
            rows = client.historical(token, a, b, tf)
        except (kex.PermissionException, kex.InputException) as e:
            # Is the whole login dead (stop now) or is just this data refused (record it, keep going)?
            client.check_session()
            res.errors.append(f"{a:%Y-%m-%d}..{b:%Y-%m-%d}: {type(e).__name__}: {e}")
            log.warning("kite refused %s %s %s..%s: %s", symbol, tf, a.date(), b.date(), e)
            if progress:
                progress(res, i, len(chunks))
            continue
        if not rows:
            res.empty_chunks += 1
        else:
            res.rows_received += len(rows)
            res.rows_added += store.write(symbol, tf, rows)
        if progress:
            progress(res, i, len(chunks))
    log.info(
        "ingest %s %s %s..%s: %d chunks (%d empty, %d refused), %d rows received, %d new",
        symbol, tf, start, end, res.chunks, res.empty_chunks, len(res.errors),
        res.rows_received, res.rows_added,
    )  # fmt: skip
    return res


def update(
    client: KiteClient,
    store: CandleStore,
    symbol: str,
    token: int,
    tf: str,
    default_start: date,
    today: date,
    progress: Progress | None = None,
) -> IngestResult:
    """Bring a series up to date. Empty store -> download everything from default_start."""
    last = store.last_ts(symbol, tf)
    start = last.date() if last else default_start
    return fetch_range(client, store, symbol, token, tf, start, today, progress)


def backfill(
    client: KiteClient,
    store: CandleStore,
    symbol: str,
    token: int,
    tf: str,
    start: date,
    progress: Progress | None = None,
) -> IngestResult | None:
    """Fill history before the first stored candle. None if nothing to do."""
    first = store.first_ts(symbol, tf)
    if first is None or first.date() <= start:
        return None
    return fetch_range(client, store, symbol, token, tf, start, first.date() - timedelta(days=1), progress)
