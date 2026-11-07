"""Resolve "EXCHANGE:TRADINGSYMBOL" (e.g. "NSE:NIFTY BANK") to Kite's numeric instrument token.

The instrument list is downloaded at most once per day and cached under data/instruments/.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import pandas as pd

from bna.data.kite_client import KiteClient

log = logging.getLogger(__name__)


class InstrumentNotFoundError(LookupError):
    pass


def _cache_file(data_dir: Path, exchange: str, day: date) -> Path:
    return data_dir / "instruments" / f"{exchange}_{day:%Y%m%d}.csv"


def instrument_table(
    client: KiteClient, data_dir: Path, exchange: str, today: date | None = None
) -> pd.DataFrame:
    path = _cache_file(data_dir, exchange, today or date.today())
    if path.exists():
        return pd.read_csv(path)
    rows = client.instruments(exchange)
    df = pd.DataFrame(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    log.info("downloaded %d %s instruments", len(df), exchange)
    return df


def resolve(client: KiteClient, data_dir: Path, symbols: dict[str, str]) -> dict[str, int]:
    """{"BANKNIFTY": "NSE:NIFTY BANK", ...} -> {"BANKNIFTY": 260105, ...}"""
    out: dict[str, int] = {}
    tables: dict[str, pd.DataFrame] = {}
    for name, full in symbols.items():
        exchange, _, tsym = full.partition(":")
        if not tsym:
            raise InstrumentNotFoundError(f"{name}: expected 'EXCHANGE:SYMBOL', got {full!r}")
        if exchange not in tables:
            tables[exchange] = instrument_table(client, data_dir, exchange)
        t = tables[exchange]
        hit = t[t["tradingsymbol"] == tsym]
        if hit.empty:
            raise InstrumentNotFoundError(f"{name}: {full!r} not in Kite's {exchange} instrument list")
        out[name] = int(hit.iloc[0]["instrument_token"])
    return out
