"""Signal table: one row per trading day with every rule's output (from facts as of that close).

Built once per (rules version, last data day) and cached as Parquet, because it's the
expensive step (~40 s for 11 years). Columns per rule: <R>_fired, <R>_side, <R>_strength.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pandas as pd

from bna.data.calendar import TradingCalendar
from bna.data.marketview import CandleCache, MarketView
from bna.data.store import CandleStore
from bna.engine.facts import build_facts
from bna.engine.params import Params

log = logging.getLogger(__name__)
SIDE_CODE = {"bullish": 1, "bearish": -1, "neutral": 0}


def signal_rows(
    cache: CandleCache,
    cal: TradingCalendar,
    p: Params,
    days: list[date],
    progress: Callable[[int, int], None] | None = None,
) -> pd.DataFrame:
    rows = []
    for i, d in enumerate(days, 1):
        try:
            f = build_facts(MarketView(cache, d), cal, p)
        except ValueError:
            continue
        row: dict[str, object] = {
            "day": d,
            "close": f.today.close,
            "close_pos": f.today.close_pos,
            "range": f.today.range,
            "complete": f.complete,
            "expiry": f.calendar.is_expiry,
            "weekday": f.calendar.weekday,
        }
        for r in f.rules:
            row[f"{r.rule}_fired"] = r.fired
            row[f"{r.rule}_side"] = SIDE_CODE[r.side] if r.fired else 0
            row[f"{r.rule}_strength"] = r.strength
        rows.append(row)
        if progress and i % 50 == 0:
            progress(i, len(days))
    return pd.DataFrame(rows)


def cache_path(data_dir: Path, p: Params, last_day: date) -> Path:
    return data_dir / "research" / f"signals_v{p.version:03d}_{last_day:%Y%m%d}.parquet"


def load_or_build(
    data_dir: Path,
    cal: TradingCalendar,
    p: Params,
    start: date,
    end: date,
    progress: Callable[[int, int], None] | None = None,
    rebuild: bool = False,
) -> pd.DataFrame:
    store = CandleStore(data_dir)
    last = store.last_ts("BANKNIFTY", "day")
    if last is None:
        raise ValueError("no data; run bna data update")
    path = cache_path(data_dir, p, last.date())
    if path.exists() and not rebuild:
        df = pd.read_parquet(path)
        df["day"] = pd.to_datetime(df["day"]).dt.date
    else:
        days = [d for d in cal.days if d <= last.date()]
        df = signal_rows(CandleCache(store), cal, p, days, progress)
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(path, index=False)
        log.info("signal table: %d days -> %s", len(df), path)
    return df[(df["day"] >= start) & (df["day"] <= end)].reset_index(drop=True)
