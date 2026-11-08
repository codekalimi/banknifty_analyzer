"""Intraday open interest from Kite: 5-minute candles with OI for one session.

For a session day it fetches, from the previous trading day's close onward:
- BANKNIFTY near-month futures,
- BANKNIFTY options of the nearest expiry, +-N strikes around the price (calls and puts),
- the near-month futures of the biggest banks in the index.

Everything is saved to data/oi_live/<day>.parquet (overwritten on every refresh), so each day
that is looked at is also recorded: Kite keeps intraday OI only for contracts still trading,
so this file is the only way to build our own intraday OI history.

Read-only: candles and the instrument list. Never places orders.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd

from bna.data.instruments import instrument_table
from bna.data.kite_client import KiteClient

log = logging.getLogger(__name__)

BANKS = ["HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK"]  # about 3/4 of the index
COLUMNS = ["name", "kind", "expiry", "strike", "ts", "open", "high", "low", "close", "volume", "oi"]


def live_path(data_dir: Path, day: date) -> Path:
    return data_dir / "oi_live" / f"{day:%Y%m%d}.parquet"


def load_live(data_dir: Path, day: date) -> pd.DataFrame | None:
    p = live_path(data_dir, day)
    return pd.read_parquet(p) if p.exists() else None


def recorded_days(data_dir: Path) -> list[date]:
    root = data_dir / "oi_live"
    if not root.exists():
        return []
    return sorted(date(int(p.stem[:4]), int(p.stem[4:6]), int(p.stem[6:])) for p in root.glob("*.parquet"))


def _nfo(table: pd.DataFrame) -> pd.DataFrame:
    t = table.copy()
    t["expiry"] = pd.to_datetime(t["expiry"], errors="coerce").dt.date
    return t


def near_future(nfo: pd.DataFrame, name: str, day: date) -> pd.Series | None:
    f = nfo[(nfo["name"] == name) & (nfo["instrument_type"] == "FUT") & (nfo["expiry"] >= day)]
    return f.sort_values("expiry").iloc[0] if len(f) else None


def option_strikes(
    nfo: pd.DataFrame, day: date, price: float, n: int, name: str = "BANKNIFTY"
) -> pd.DataFrame:
    """Calls and puts of the nearest expiry on or after `day`, the n strikes each side of `price`."""
    o = nfo[(nfo["name"] == name) & nfo["instrument_type"].isin(["CE", "PE"]) & (nfo["expiry"] >= day)]
    if o.empty:
        return o
    o = o[o["expiry"] == o["expiry"].min()]
    strikes = sorted(o["strike"].unique())
    below = [k for k in strikes if k <= price][-n:]
    above = [k for k in strikes if k > price][:n]
    return o[o["strike"].isin(below + above)].sort_values(["strike", "instrument_type"])


def _candles(client: KiteClient, token: int, start: datetime, end: datetime) -> pd.DataFrame:
    rows = client.historical(token, start, end, "5minute", oi=True)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["ts"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
    return df.drop(columns=["date"])


def fetch_session(
    client: KiteClient,
    data_dir: Path,
    day: date,
    prev_day: date,
    strikes: int = 12,
    progress: Callable[[str], None] | None = None,
) -> pd.DataFrame:
    """Fetch and save one session's 5-minute candles with OI. Returns the saved frame."""
    nfo = _nfo(instrument_table(client, data_dir, "NFO"))
    start = datetime.combine(prev_day, time(15, 0))
    end = datetime.combine(day, time(15, 30))
    parts: list[pd.DataFrame] = []

    def add(row: pd.Series, name: str, kind: str) -> pd.DataFrame:
        if progress:
            progress(f"{row['tradingsymbol']}")
        c = _candles(client, int(row["instrument_token"]), start, end)
        if c.empty:
            return c
        c = c.assign(name=name, kind=kind, expiry=row["expiry"], strike=float(row["strike"] or 0))
        parts.append(c)
        return c

    fut = near_future(nfo, "BANKNIFTY", day)
    if fut is None:
        raise LookupError("no BANKNIFTY futures in Kite's instrument list for this day")
    fc = add(fut, "BANKNIFTY", "FUT")
    if fc.empty:
        raise LookupError(f"Kite returned no BANKNIFTY futures candles for {day}")
    today = fc[fc["ts"].dt.date == day]
    price = float((today if len(today) else fc)["close"].iloc[-1])
    for name in BANKS:
        b = near_future(nfo, name, day)
        if b is not None:
            add(b, name, "FUT")
    for _, r in option_strikes(nfo, day, price, strikes).iterrows():
        add(r, "BANKNIFTY", str(r["instrument_type"]))
    df = pd.concat(parts, ignore_index=True)
    for c in ("open", "high", "low", "close", "volume", "oi", "strike"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    df = df[COLUMNS].sort_values(["name", "kind", "strike", "ts"], ignore_index=True)
    p = live_path(data_dir, day)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(p, index=False)
    log.info("saved %d candles of %d contracts for %s", len(df), len(parts), day)
    return df


def last_trading_day_before(day: date, closes_index: list[date]) -> date:
    prev = [d for d in closes_index if d < day]
    return prev[-1] if prev else day - timedelta(days=1 if day.weekday() else 3)
