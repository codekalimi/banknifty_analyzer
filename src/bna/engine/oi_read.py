"""Read one day's open interest: who is positioned where at the close.

Words used (kept simple on purpose):
- build-up: what the futures price and futures OI did together today
    price up + OI up = long build-up      price down + OI up = short build-up
    price up + OI down = short covering   price down + OI down = long unwinding
- call wall: the strike above the price with the most call OI (call writers defend it: resistance?)
- put wall: the strike below the price with the most put OI (put writers defend it: support?)
- added: the strike where the most new call (or put) OI was written today
- PCR: total put OI / total call OI of the expiry
- max pain: the expiry price at which option buyers, all together, would get the least

The options read are those of the nearest expiry after the day (on an expiry day the next one),
because those are the ones still alive for the next session. Whether any of this predicts the
next day is tested in research/oi_study; the reading itself makes no claim.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

WINDOW_PCT = 6.0  # strikes within +-6% of the price are read (far strikes carry stale OI)
BUILD_UP_FLOOR = {"oi_pct": 2.0, "price_pct": 0.5}  # smaller moves read as neutral
BUILD_UP_LABEL = {
    "long_build": "Long build-up",
    "short_build": "Short build-up",
    "short_cover": "Short covering",
    "long_unwind": "Long unwinding",
    "neutral": "Neutral",
}


def build_up(
    price_pct: float, oi_pct: float, price_floor: float | None = None, oi_floor: float | None = None
) -> str:
    pf = BUILD_UP_FLOOR["price_pct"] if price_floor is None else price_floor
    of = BUILD_UP_FLOOR["oi_pct"] if oi_floor is None else oi_floor
    if abs(price_pct) < pf or abs(oi_pct) < of:
        return "neutral"
    if price_pct > 0:
        return "long_build" if oi_pct > 0 else "short_cover"
    return "short_build" if oi_pct > 0 else "long_unwind"


@dataclass
class Level:
    strike: float
    value: float  # OI (walls) or OI change (added), in units


@dataclass
class OiRead:
    day: date
    spot: float
    price_pct: float | None  # index change from the previous close, %
    expiry: date
    days_to_expiry: int
    fut_oi: float  # all futures months together
    fut_oi_change: float
    fut_oi_pct: float
    build_up: str | None  # None when the price change is unknown
    call_wall: Level | None
    call_wall2: Level | None
    put_wall: Level | None
    put_wall2: Level | None
    call_added: Level | None
    put_added: Level | None
    pcr: float | None
    max_pain: float | None
    chain: pd.DataFrame = field(repr=False)  # strike, call_oi, put_oi, call_chg, put_chg (window only)

    def row(self) -> dict:
        def s(lv: Level | None) -> float:
            return lv.strike if lv else np.nan

        return {
            "day": self.day,
            "spot": self.spot,
            "price_pct": self.price_pct,
            "expiry": self.expiry,
            "days_to_expiry": self.days_to_expiry,
            "fut_oi": self.fut_oi,
            "fut_oi_change": self.fut_oi_change,
            "fut_oi_pct": self.fut_oi_pct,
            "build_up": self.build_up,
            "call_wall": s(self.call_wall),
            "call_wall2": s(self.call_wall2),
            "put_wall": s(self.put_wall),
            "put_wall2": s(self.put_wall2),
            "call_added": s(self.call_added),
            "put_added": s(self.put_added),
            "pcr": self.pcr,
            "max_pain": self.max_pain,
        }


def option_expiry(df: pd.DataFrame, day: date) -> date | None:
    """Nearest option expiry strictly after `day`."""
    ex = sorted(e for e in df.loc[df["kind"] != "FUT", "expiry"].unique() if e > day)
    return ex[0] if ex else None


def chain_of(df: pd.DataFrame, expiry: date) -> pd.DataFrame:
    """strike, call_oi, put_oi, call_chg, put_chg for one expiry (all strikes)."""
    o = df[(df["kind"] != "FUT") & (df["expiry"] == expiry)]
    p = o.pivot_table(index="strike", columns="kind", values=["oi", "oi_change"], aggfunc="sum").fillna(0.0)
    out = pd.DataFrame(index=p.index)
    for kind, name in (("CE", "call"), ("PE", "put")):
        out[f"{name}_oi"] = p[("oi", kind)] if ("oi", kind) in p.columns else 0.0
        out[f"{name}_chg"] = p[("oi_change", kind)] if ("oi_change", kind) in p.columns else 0.0
    return out.reset_index().sort_values("strike", ignore_index=True)


def max_pain(chain: pd.DataFrame) -> float | None:
    """The strike where the total intrinsic value of all open options is smallest."""
    c = chain[(chain["call_oi"] > 0) | (chain["put_oi"] > 0)]
    if c.empty:
        return None
    k = c["strike"].to_numpy()
    call, put = c["call_oi"].to_numpy(), c["put_oi"].to_numpy()
    settle = k[:, None]  # rows: candidate expiry prices
    pain = (np.maximum(settle - k[None, :], 0) * call[None, :]).sum(1) + (
        np.maximum(k[None, :] - settle, 0) * put[None, :]
    ).sum(1)
    return float(k[int(np.argmin(pain))])


def _top(c: pd.DataFrame, col: str, n: int = 2) -> list[Level]:
    c = c[c[col] > 0].nlargest(n, col)
    return [Level(float(k), float(v)) for k, v in zip(c["strike"].to_numpy(), c[col].to_numpy(), strict=True)]


def read_day(
    df: pd.DataFrame | None, day: date, spot: float | None = None, prev_close: float | None = None
) -> OiRead | None:
    """Read one day's stored bhavcopy rows. `spot` is the index close (else NSE's printed price)."""
    if df is None or df.empty:
        return None
    if spot is None or not np.isfinite(spot):
        u = df["underlying"].dropna()
        if u.empty:
            return None
        spot = float(u.iloc[0])
    expiry = option_expiry(df, day)
    if expiry is None:
        return None
    fut = df[df["kind"] == "FUT"]
    f_oi, f_chg = float(fut["oi"].sum()), float(fut["oi_change"].sum())
    prev_oi = f_oi - f_chg
    f_pct = 100 * f_chg / prev_oi if prev_oi > 0 else 0.0
    price_pct = 100 * (spot / prev_close - 1) if prev_close else None

    full = chain_of(df, expiry)
    win = full[(full["strike"] - spot).abs() <= spot * WINDOW_PCT / 100].reset_index(drop=True)
    above, below = win[win["strike"] > spot], win[win["strike"] < spot]
    calls, puts = _top(above, "call_oi"), _top(below, "put_oi")
    c_add, p_add = _top(win, "call_chg", 1), _top(win, "put_chg", 1)
    tot_call, tot_put = full["call_oi"].sum(), full["put_oi"].sum()
    return OiRead(
        day=day,
        spot=float(spot),
        price_pct=price_pct,
        expiry=expiry,
        days_to_expiry=(expiry - day).days,
        fut_oi=f_oi,
        fut_oi_change=f_chg,
        fut_oi_pct=f_pct,
        build_up=build_up(price_pct, f_pct) if price_pct is not None else None,
        call_wall=calls[0] if calls else None,
        call_wall2=calls[1] if len(calls) > 1 else None,
        put_wall=puts[0] if puts else None,
        put_wall2=puts[1] if len(puts) > 1 else None,
        call_added=c_add[0] if c_add else None,
        put_added=p_add[0] if p_add else None,
        pcr=float(tot_put / tot_call) if tot_call > 0 else None,
        max_pain=max_pain(full),
        chain=win,
    )


def history(store, closes: pd.Series, days: list[date] | None = None) -> pd.DataFrame:
    """One row per stored day (see OiRead.row). `closes` maps date -> index close (Kite daily)."""
    rows = []
    prev_by_day = closes.shift(1)
    for d in days if days is not None else store.days():
        df = store.load(d)
        spot = closes.get(d)
        prev = prev_by_day.get(d)
        r = read_day(
            df,
            d,
            None if spot is None else float(spot),
            None if prev is None or pd.isna(prev) else float(prev),
        )
        if r is not None:
            rows.append(r.row())
    out = pd.DataFrame(rows)
    if len(out):
        out["pcr_change"] = out["pcr"].diff()
    return out


def daily_closes(cache) -> pd.Series:
    """date -> BANKNIFTY daily close, from the candle cache."""
    d = cache.frame("BANKNIFTY", "day")
    return pd.Series(d["close"].to_numpy(), index=d["ts"].dt.date.to_numpy())
