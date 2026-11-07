"""Data jobs used by the CLI now and by the scheduler later."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from bna.config import Settings
from bna.data import ingest, quality
from bna.data.instruments import resolve
from bna.data.kite_client import KiteClient
from bna.data.store import CandleStore

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Target:
    symbol: str
    token: int
    timeframe: str


def targets(
    client: KiteClient, settings: Settings, symbols: list[str] | None = None, tfs: list[str] | None = None
) -> list[Target]:
    wanted = settings.market.instruments()
    if symbols:
        unknown = set(symbols) - set(wanted)
        if unknown:
            raise ValueError(f"unknown symbol(s) {sorted(unknown)}; known: {sorted(wanted)}")
        wanted = {k: v for k, v in wanted.items() if k in symbols}
    tokens = resolve(client, settings.data_dir, wanted)
    frames = tfs or list(settings.market.timeframes)
    # daily first: it's one request per symbol and tells us which days exist
    frames = sorted(frames, key=lambda t: (t != "day", t))
    return [Target(s, tokens[s], tf) for tf in frames for s in tokens]


def run_update(
    client: KiteClient,
    settings: Settings,
    targets_: list[Target],
    today: date,
    progress: ingest.Progress | None = None,
) -> list[ingest.IngestResult]:
    store = CandleStore(settings.data_dir)
    return [
        ingest.update(
            client, store, t.symbol, t.token, t.timeframe, settings.market.backfill_start, today, progress
        )
        for t in targets_
    ]


def run_backfill(
    client: KiteClient,
    settings: Settings,
    targets_: list[Target],
    start: date,
    progress: ingest.Progress | None = None,
) -> list[ingest.IngestResult]:
    store = CandleStore(settings.data_dir)
    out = []
    for t in targets_:
        r = ingest.backfill(client, store, t.symbol, t.token, t.timeframe, start, progress)
        if r:
            out.append(r)
    return out


def run_quality(settings: Settings, now: datetime) -> list[quality.QualityReport]:
    """Check every stored series and save a JSON report under data/reports/quality/."""
    store = CandleStore(settings.data_dir)
    in_session = now.time() < quality.SESSION_END and now.weekday() < 5
    partial = now.date() if in_session else None
    reports: list[quality.QualityReport] = []
    for symbol, tf in store.series():
        df = store.read(symbol, tf)
        rep = quality.check_candles(df, symbol, tf, partial_day=partial)
        if tf != "day":
            daily = store.read(symbol, "day")
            rep.issues += quality.cross_check_days(daily, df, symbol, tf)
        rep.issues.sort(key=lambda i: (i.day, i.kind))
        reports.append(rep)
    out = settings.data_dir / "reports" / "quality"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"quality_{now:%Y%m%d_%H%M}.json"
    path.write_text(json.dumps([r.to_dict() for r in reports], default=str, indent=1), encoding="utf-8")
    log.info("quality report written to %s", path)
    return reports


def recent_problems(reports: list[quality.QualityReport], today: date, days: int = 30) -> list[quality.Issue]:
    """Errors and warnings in the last `days` days: these block the daily report."""
    cutoff = today - timedelta(days=days)
    return [i for r in reports for i in r.issues if i.day >= cutoff and i.severity in ("error", "warn")]
