"""MarketView: the only way the engine sees candles, and it cannot see the future.

A view is built for one `as_of` date and returns data up to and including that day's close.
Asking for anything later raises LookAheadError. Backtests create one view per day, so a
plan for day D can only ever use what was known at D's close.

`CandleCache` loads each series once and keeps it in memory, so building thousands of views
(backtests) doesn't re-read the files.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd

from bna.data.store import CandleStore


class LookAheadError(RuntimeError):
    """Something tried to read data after the view's as_of date."""


class CandleCache:
    def __init__(self, store: CandleStore) -> None:
        self.store = store
        self._frames: dict[tuple[str, str], pd.DataFrame] = {}

    def frame(self, symbol: str, tf: str) -> pd.DataFrame:
        key = (symbol, tf)
        if key not in self._frames:
            df = self.store.read(symbol, tf)
            self._frames[key] = df.set_index("ts", drop=False).sort_index()
        return self._frames[key]


class MarketView:
    def __init__(self, cache: CandleCache, as_of: date) -> None:
        self.cache = cache
        self.as_of = as_of
        self._end = datetime.combine(as_of + timedelta(days=1), time())  # exclusive

    def _slice(self, symbol: str, tf: str, start: datetime | None, end: datetime | None) -> pd.DataFrame:
        if end is not None and end > self._end:
            raise LookAheadError(f"view as of {self.as_of} cannot read {symbol} {tf} up to {end}")
        df = self.cache.frame(symbol, tf)
        hi = end or self._end
        lo = start or datetime(1900, 1, 1)
        return df.loc[(df.index >= lo) & (df.index < hi)].reset_index(drop=True)

    def daily(self, symbol: str, n: int) -> pd.DataFrame:
        """The last n daily candles up to and including as_of."""
        return self._slice(symbol, "day", None, None).tail(n).reset_index(drop=True)

    def trading_days(self, symbol: str, n: int) -> list[date]:
        return [ts.date() for ts in self.daily(symbol, n)["ts"]]

    def intraday(self, symbol: str, tf: str, days: int) -> pd.DataFrame:
        """Intraday bars of the last `days` trading days (including as_of)."""
        td = self.trading_days(symbol, days)
        if not td:
            return self._slice(symbol, tf, datetime.combine(self.as_of, time()), None)
        return self._slice(symbol, tf, datetime.combine(td[0], time()), None)

    def range(self, symbol: str, tf: str, start: date, end: date | None = None) -> pd.DataFrame:
        """Bars from start (inclusive) to end (exclusive). end beyond as_of+1 raises LookAheadError."""
        e = datetime.combine(end, time()) if end else None
        return self._slice(symbol, tf, datetime.combine(start, time()), e)
