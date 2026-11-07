"""Candle store: Parquet files, one per symbol / timeframe / year, queried with DuckDB.

Layout:  <data_dir>/parquet/candles/<SYMBOL>/<timeframe>/<year>.parquet
Time:    `ts` is the candle's start time in exchange time (IST), stored without a timezone.
         Every timestamp in this project is IST exchange time.
Writes:  merge with what's there, de-duplicate on ts (newest wins), sort, write atomically.
         Safe to re-run: downloading the same range twice changes nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

import duckdb
import pandas as pd

COLUMNS = ["ts", "open", "high", "low", "close", "volume", "oi"]
IST = "Asia/Kolkata"


def normalise(rows: list[dict] | pd.DataFrame, tf: str | None = None) -> pd.DataFrame:
    """Kite rows ({date, open, high, low, close, volume[, oi]}) -> our schema.

    Daily candles are stored at 00:00 of their date (Kite returns a mix of 00:00 and 09:15).
    """
    df = pd.DataFrame(rows).copy()
    if df.empty:
        return pd.DataFrame({c: pd.Series(dtype=t) for c, t in _DTYPES.items()})
    if "ts" not in df.columns:
        df = df.rename(columns={"date": "ts"})
    ts = pd.to_datetime(df["ts"])
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert(IST).dt.tz_localize(None)
    if tf == "day":
        ts = ts.dt.normalize()
    df["ts"] = ts.astype("datetime64[us]")
    if "oi" not in df.columns:
        df["oi"] = pd.NA
    df = df[COLUMNS]
    return df.astype(_DTYPES)


_DTYPES = {
    "ts": "datetime64[us]",
    "open": "float64",
    "high": "float64",
    "low": "float64",
    "close": "float64",
    "volume": "int64",
    "oi": "Int64",
}


@dataclass(frozen=True)
class SeriesInfo:
    symbol: str
    timeframe: str
    rows: int
    first: datetime | None
    last: datetime | None


class CandleStore:
    def __init__(self, data_dir: Path) -> None:
        self.root = data_dir / "parquet" / "candles"

    def _dir(self, symbol: str, tf: str) -> Path:
        return self.root / symbol / tf

    def files(self, symbol: str, tf: str) -> list[Path]:
        d = self._dir(symbol, tf)
        return sorted(d.glob("*.parquet")) if d.is_dir() else []

    def write(self, symbol: str, tf: str, rows: list[dict] | pd.DataFrame) -> int:
        """Merge rows into the store. Returns the number of new timestamps added."""
        df = normalise(rows, tf)
        if df.empty:
            return 0
        d = self._dir(symbol, tf)
        d.mkdir(parents=True, exist_ok=True)
        added = 0
        for year, part in df.groupby(df["ts"].dt.year):
            path = d / f"{year}.parquet"
            if path.exists():
                old = pd.read_parquet(path).astype(_DTYPES)
                before = set(old["ts"])
                merged = pd.concat([old, part], ignore_index=True)
            else:
                before = set()
                merged = part
            merged = merged.drop_duplicates("ts", keep="last").sort_values("ts", ignore_index=True)
            added += len(set(merged["ts"]) - before)
            tmp = path.with_suffix(".parquet.tmp")
            merged.to_parquet(tmp, index=False)
            tmp.replace(path)
        return added

    def read(
        self, symbol: str, tf: str, start: date | datetime | None = None, end: date | datetime | None = None
    ) -> pd.DataFrame:
        """Candles with start <= ts < end (dates mean midnight IST). Empty frame if nothing stored."""
        files = self.files(symbol, tf)
        if not files:
            return normalise([])
        lo = _as_dt(start) if start is not None else datetime(1900, 1, 1)
        hi = _as_dt(end) if end is not None else datetime(2999, 1, 1)
        q = "SELECT * FROM read_parquet(?) WHERE ts >= ? AND ts < ? ORDER BY ts"
        with duckdb.connect() as con:
            df = con.execute(q, [[str(f) for f in files], lo, hi]).df()
        return df.astype(_DTYPES)

    def last_ts(self, symbol: str, tf: str) -> datetime | None:
        files = self.files(symbol, tf)
        if not files:
            return None
        return pd.read_parquet(files[-1], columns=["ts"])["ts"].max().to_pydatetime()

    def first_ts(self, symbol: str, tf: str) -> datetime | None:
        files = self.files(symbol, tf)
        if not files:
            return None
        return pd.read_parquet(files[0], columns=["ts"])["ts"].min().to_pydatetime()

    def info(self, symbol: str, tf: str) -> SeriesInfo:
        files = self.files(symbol, tf)
        if not files:
            return SeriesInfo(symbol, tf, 0, None, None)
        with duckdb.connect() as con:
            n, first, last = con.execute(
                "SELECT count(*), min(ts), max(ts) FROM read_parquet(?)", [[str(f) for f in files]]
            ).fetchone() or (0, None, None)
        return SeriesInfo(symbol, tf, int(n), first, last)

    def series(self) -> list[tuple[str, str]]:
        if not self.root.is_dir():
            return []
        return sorted((p.parent.name, p.name) for p in self.root.glob("*/*") if p.is_dir())


def _as_dt(x: date | datetime) -> datetime:
    return x if isinstance(x, datetime) else datetime.combine(x, time())
