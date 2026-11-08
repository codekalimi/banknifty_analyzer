"""Open interest from NSE's daily F&O bhavcopy.

Each trading day NSE publishes one file with every F&O contract: open, high, low, close,
open interest (OI) and the day's change in OI. We keep only one underlying's rows (BANKNIFTY by
default), one small Parquet file per day, under data/oi/<SYMBOL>/<year>/<yyyymmdd>.parquet.
A day with no file (a holiday) leaves a `.none` marker so it is not asked for again.

OI is in units (contracts x lot size) in both the old and the UDiFF format.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from bna.data.nse import NseFetcher

log = logging.getLogger(__name__)

COLUMNS = [
    "kind",
    "expiry",
    "strike",
    "open",
    "high",
    "low",
    "close",
    "oi",
    "oi_change",
    "volume",
    "underlying",
]


def normalize(raw: pd.DataFrame, symbol: str = "BANKNIFTY") -> pd.DataFrame:
    """One symbol's index futures and options from a bhavcopy, in our columns.

    kind is FUT, CE or PE; strike is 0 for futures; volume is in contracts; underlying is the
    index price NSE printed (UDiFF files only, else NaN)."""
    if "EXPIRY_DT" in raw.columns:  # old format (to July 2024)
        d = raw[(raw["SYMBOL"].astype(str).str.strip() == symbol)].copy()
        inst = d["INSTRUMENT"].astype(str).str.strip()
        d = d[inst.isin(["FUTIDX", "OPTIDX"])]
        opt = d["OPTION_TYP"].astype(str).str.strip()
        out = pd.DataFrame(
            {
                "kind": opt.where(opt.isin(["CE", "PE"]), "FUT"),
                "expiry": pd.to_datetime(d["EXPIRY_DT"].astype(str).str.strip(), format="%d-%b-%Y"),
                "strike": d["STRIKE_PR"],
                "open": d["OPEN"],
                "high": d["HIGH"],
                "low": d["LOW"],
                "close": d["CLOSE"],
                "oi": d["OPEN_INT"],
                "oi_change": d["CHG_IN_OI"],
                "volume": d["CONTRACTS"],
                "underlying": float("nan"),
            }
        )
    else:  # UDiFF
        d = raw[(raw["TckrSymb"].astype(str).str.strip() == symbol) & raw["FinInstrmTp"].isin(["IDF", "IDO"])]
        xp = "FininstrmActlXpryDt" if "FininstrmActlXpryDt" in d.columns else "XpryDt"
        opt = d["OptnTp"].astype(str).str.strip()
        out = pd.DataFrame(
            {
                "kind": opt.where(opt.isin(["CE", "PE"]), "FUT"),
                "expiry": pd.to_datetime(d[xp]),
                "strike": d["StrkPric"].fillna(0),
                "open": d["OpnPric"],
                "high": d["HghPric"],
                "low": d["LwPric"],
                "close": d["ClsPric"],
                "oi": d["OpnIntrst"],
                "oi_change": d["ChngInOpnIntrst"],
                "volume": d["TtlTradgVol"],
                "underlying": d["UndrlygPric"],
            }
        )
    out["expiry"] = out["expiry"].dt.date
    out.loc[out["kind"] == "FUT", "strike"] = 0.0
    for c in ("strike", "open", "high", "low", "close", "oi", "oi_change", "volume", "underlying"):
        out[c] = pd.to_numeric(out[c], errors="coerce").astype(float)
    return out.sort_values(["expiry", "kind", "strike"], ignore_index=True)[COLUMNS]


class OiStore:
    def __init__(self, data_dir: Path, symbol: str = "BANKNIFTY") -> None:
        self.symbol = symbol
        self.root = data_dir / "oi" / symbol

    def path(self, day: date) -> Path:
        return self.root / f"{day:%Y}" / f"{day:%Y%m%d}.parquet"

    def _none(self, day: date) -> Path:
        return self.path(day).with_suffix(".none")

    def known(self, day: date) -> bool:
        return self.path(day).exists() or self._none(day).exists()

    def load(self, day: date) -> pd.DataFrame | None:
        p = self.path(day)
        return pd.read_parquet(p) if p.exists() else None

    def days(self) -> list[date]:
        if not self.root.exists():
            return []
        return sorted(
            date(int(p.stem[:4]), int(p.stem[4:6]), int(p.stem[6:])) for p in self.root.glob("*/*.parquet")
        )

    def save(self, day: date, df: pd.DataFrame | None) -> None:
        p = self.path(day)
        p.parent.mkdir(parents=True, exist_ok=True)
        if df is None or df.empty:
            self._none(day).touch()
        else:
            df.to_parquet(p, index=False)

    def update(
        self,
        fetcher: NseFetcher,
        days: Iterable[date],
        progress: Callable[[date, str], None] | None = None,
    ) -> dict[str, int]:
        """Download and keep every day of `days` not stored yet. Returns counts by result."""
        counts = {"added": 0, "holiday": 0, "known": 0, "failed": 0, "not_yet": 0}
        recent = date.today() - timedelta(days=4)
        for day in days:
            if self.known(day):
                counts["known"] += 1
                continue
            try:
                raw = fetcher.fo_bhavcopy(day)
            except OSError as e:
                log.warning("bhavcopy %s: %s", day, e)
                counts["failed"] += 1
                if progress:
                    progress(day, "failed")
                continue
            if raw is None and day >= recent:
                counts["not_yet"] += 1  # maybe not published yet: ask again next time
                continue
            df = normalize(raw, self.symbol) if raw is not None else None
            self.save(day, df)
            result = "added" if df is not None and not df.empty else "holiday"
            counts[result] += 1
            if progress:
                progress(day, result)
        return counts


def weekdays(start: date, end: date) -> list[date]:
    """Mon-Fri from start to end (NSE has no regular weekend sessions; holidays are found by trying)."""
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out
