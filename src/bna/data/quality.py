"""Data-quality checks for stored candles.

Normal NSE session: 09:15-15:30 IST, so a full day has 75 five-minute bars (09:15 ... 15:25).

Severity:
  error  data is wrong (duplicates, impossible OHLC, bars off the time grid inside the session)
  warn   data may be incomplete (missing bars inside the session, a day missing in one timeframe)
  info   expected oddities (special sessions such as Muhurat trading or extended hours)
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time
from typing import Literal

import pandas as pd

SESSION_START = time(9, 15)
SESSION_END = time(15, 30)
SESSION_MINUTES = 375
BAR_MINUTES = {"minute": 1, "3minute": 3, "5minute": 5, "15minute": 15, "30minute": 30, "60minute": 60}

Severity = Literal["error", "warn", "info"]


def expected_bars(tf: str) -> int:
    return 1 if tf == "day" else math.ceil(SESSION_MINUTES / BAR_MINUTES[tf])


@dataclass(frozen=True)
class Issue:
    day: date
    kind: str
    severity: Severity
    detail: str


@dataclass
class QualityReport:
    symbol: str
    timeframe: str
    rows: int = 0
    days: int = 0
    full_days: int = 0
    first: datetime | None = None
    last: datetime | None = None
    issues: list[Issue] = field(default_factory=list)

    def count(self, severity: Severity) -> int:
        return sum(i.severity == severity for i in self.issues)

    def by_kind(self) -> dict[str, int]:
        return dict(Counter(i.kind for i in self.issues))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["issues"] = [asdict(i) for i in self.issues]
        return d


def _in_session(t: time) -> bool:
    return SESSION_START <= t < SESSION_END


def check_candles(df: pd.DataFrame, symbol: str, tf: str, partial_day: date | None = None) -> QualityReport:
    """`partial_day`: a day still in progress (today during market hours); not counted as missing bars."""
    rep = QualityReport(symbol, tf, rows=len(df))
    if df.empty:
        return rep
    rep.first, rep.last = df["ts"].min().to_pydatetime(), df["ts"].max().to_pydatetime()
    add = rep.issues.append

    dups = df[df["ts"].duplicated(keep=False)]
    for ts in sorted(set(dups["ts"])):
        add(Issue(ts.date(), "duplicate", "error", f"duplicate candle at {ts}"))

    o, h, lo, c = df["open"], df["high"], df["low"], df["close"]
    bad = df[
        (h < pd.concat([o, c], axis=1).max(axis=1)) | (lo > pd.concat([o, c], axis=1).min(axis=1)) | (h < lo)
    ]
    for _, r in bad.iterrows():
        add(
            Issue(
                r["ts"].date(),
                "bad_ohlc",
                "error",
                f"{r['ts']}: O={r['open']} H={r['high']} L={r['low']} C={r['close']}",
            )
        )
    nonpos = df[(df[["open", "high", "low", "close"]] <= 0).any(axis=1)]
    for _, r in nonpos.iterrows():
        add(Issue(r["ts"].date(), "non_positive", "error", f"{r['ts']}: price <= 0"))

    days = df["ts"].dt.date
    rep.days = days.nunique()
    for d in sorted(set(days[df["ts"].dt.day_of_week >= 5])):
        add(
            Issue(
                d,
                "weekend_session",
                "info",
                "trading on a Saturday/Sunday (special session, e.g. budget day)",
            )
        )

    if tf == "day":
        rep.full_days = rep.days
        return rep

    n = BAR_MINUTES[tf]
    want = expected_bars(tf)
    for d, g in df.groupby(days):
        times = g["ts"].dt.time
        inside = g[times.map(_in_session)]
        outside = g[~times.map(_in_session)]
        if len(outside):
            add(
                Issue(
                    d,
                    "outside_session",
                    "info",
                    f"{len(outside)} bar(s) outside 09:15-15:30 (special session?)",
                )
            )
        minutes = inside["ts"].dt.hour * 60 + inside["ts"].dt.minute - (9 * 60 + 15)
        off = inside[minutes % n != 0]
        if len(off):
            add(
                Issue(
                    d,
                    "off_grid",
                    "error",
                    f"{len(off)} bar(s) not on the {n}-minute grid, e.g. {off['ts'].iloc[0]}",
                )
            )
        have = inside["ts"].nunique()
        if have == 0 and len(outside):
            continue  # only a special session that day (e.g. Diwali Muhurat trading): not missing data
        if have >= want:
            rep.full_days += 1
        elif d != partial_day:
            sev: Severity = "warn"
            add(Issue(d, "missing_bars", sev, f"{have}/{want} bars in the normal session"))
    return rep


def cross_check_days(
    daily: pd.DataFrame, intraday: pd.DataFrame, symbol: str, tf: str, since: date | None = None
) -> list[Issue]:
    """Days that exist in the daily series but have no intraday bars, and vice versa."""
    if daily.empty or intraday.empty:
        return []
    d_days = set(daily["ts"].dt.date)
    i_days = set(intraday["ts"].dt.date)
    lo = max(min(i_days), since) if since else min(i_days)
    hi = min(max(d_days), max(i_days))
    out = [
        Issue(d, "missing_day", "warn", f"{symbol}: daily candle exists but no {tf} bars")
        for d in sorted(d_days - i_days)
        if lo <= d <= hi
    ]
    out += [
        Issue(d, "missing_day", "warn", f"{symbol}: {tf} bars exist but no daily candle")
        for d in sorted(i_days - d_days)
        if lo <= d <= hi
    ]
    return out
