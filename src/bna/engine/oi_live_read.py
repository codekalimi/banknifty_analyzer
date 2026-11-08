"""Read one session's intraday OI (from bna.data.live_oi): who is entering and who is leaving, now.

- blocks: the futures build-up in each 15/30/60-minute block of the session
- so_far: the build-up from the previous close to the latest candle
- option_flow: per strike, call and put OI now, added in the last window, and added since the open
- banks: each big bank's futures build-up today and in the last window, vs the index

Intraday moves are small, so the "too small to read" floors are smaller than the daily ones.
Not tested yet as a predictor (there is no past intraday OI to test on): this is a live read.
"""

from __future__ import annotations

from datetime import date, datetime, time

import numpy as np
import pandas as pd

from bna.engine.oi_read import build_up

SESSION_OPEN = time(9, 15)
# (price %, OI %) below which a block reads as neutral
FLOORS = {15: (0.05, 0.15), 30: (0.08, 0.25), 60: (0.12, 0.4), 0: (0.15, 0.5)}  # 0 = day so far


def _contract(df: pd.DataFrame, name: str, kind: str = "FUT", strike: float = 0.0) -> pd.DataFrame:
    c = df[(df["name"] == name) & (df["kind"] == kind) & (df["strike"] == strike)]
    return c.sort_values("ts").reset_index(drop=True)


def _split(c: pd.DataFrame, day: date) -> tuple[pd.Series | None, pd.DataFrame]:
    """(last candle before the session, the session's candles)."""
    before = c[c["ts"].dt.date < day]
    return (before.iloc[-1] if len(before) else None), c[c["ts"].dt.date == day].reset_index(drop=True)


def _pct(a: float, b: float) -> float:
    return 100 * (a / b - 1) if b else 0.0


def blocks(df: pd.DataFrame, day: date, minutes: int = 15, name: str = "BANKNIFTY") -> pd.DataFrame:
    """One row per block: start, end, close, price_pct, oi, oi_pct, build_up."""
    base, s = _split(_contract(df, name), day)
    if s.empty:
        return pd.DataFrame()
    open_ts = datetime.combine(day, SESSION_OPEN)
    s = s.assign(block=((s["ts"] - open_ts).dt.total_seconds() // (minutes * 60)).astype(int))
    pf, of = FLOORS.get(minutes, FLOORS[15])
    prev_close = float(base["close"]) if base is not None else float(s["open"].iloc[0])
    prev_oi = float(base["oi"]) if base is not None else float(s["oi"].iloc[0])
    rows = []
    for b, g in s.groupby("block"):
        close, oi = float(g["close"].iloc[-1]), float(g["oi"].iloc[-1])
        p, o = _pct(close, prev_close), _pct(oi, prev_oi)
        start = open_ts + pd.Timedelta(minutes=int(b) * minutes)  # type: ignore[arg-type]
        rows.append(
            {
                "start": start,
                "end": g["ts"].iloc[-1] + pd.Timedelta(minutes=5),
                "close": close,
                "price_pct": p,
                "oi": oi,
                "oi_change": oi - prev_oi,
                "oi_pct": o,
                "build_up": build_up(p, o, pf, of),
                "complete": len(g) * 5 >= minutes,
            }
        )
        prev_close, prev_oi = close, oi
    return pd.DataFrame(rows)


def so_far(df: pd.DataFrame, day: date, name: str = "BANKNIFTY") -> dict | None:
    base, s = _split(_contract(df, name), day)
    if s.empty or base is None:
        return None
    close, oi = float(s["close"].iloc[-1]), float(s["oi"].iloc[-1])
    p, o = _pct(close, float(base["close"])), _pct(oi, float(base["oi"]))
    pf, of = FLOORS[0]
    return {
        "as_of": s["ts"].iloc[-1] + pd.Timedelta(minutes=5),
        "close": close,
        "price_pct": p,
        "oi_pct": o,
        "oi_change": oi - float(base["oi"]),
        "build_up": build_up(p, o, pf, of),
    }


def window_change(c: pd.DataFrame, day: date, minutes: int) -> tuple[float, float, float, float] | None:
    """(price %, OI %, OI change, OI now) over the last `minutes` of the session's candles."""
    base, s = _split(c, day)
    if s.empty:
        return None
    last = s.iloc[-1]
    cut = last["ts"] - pd.Timedelta(minutes=minutes)
    earlier = c[c["ts"] <= cut]
    ref = earlier.iloc[-1] if len(earlier) else (base if base is not None else s.iloc[0])
    return (
        _pct(float(last["close"]), float(ref["close"])),
        _pct(float(last["oi"]), float(ref["oi"])),
        float(last["oi"]) - float(ref["oi"]),
        float(last["oi"]),
    )


def option_flow(df: pd.DataFrame, day: date, minutes: int = 30) -> pd.DataFrame:
    """Per strike: call/put OI now, change in the last `minutes`, change since the previous close."""
    o = df[(df["name"] == "BANKNIFTY") & df["kind"].isin(["CE", "PE"])]
    rows: dict[float, dict] = {}
    for (kind, strike), c in o.groupby(["kind", "strike"]):
        c = c.sort_values("ts")
        base, s = _split(c, day)
        if s.empty:
            continue
        w = window_change(c, day, minutes)
        side = "call" if kind == "CE" else "put"
        now = float(s["oi"].iloc[-1])
        r = rows.setdefault(float(strike), {"strike": float(strike)})  # type: ignore[arg-type]
        r[f"{side}_oi"] = now
        r[f"{side}_win"] = w[2] if w else np.nan
        r[f"{side}_day"] = now - float(base["oi"]) if base is not None else np.nan
    out = pd.DataFrame(list(rows.values()))
    if out.empty:
        return out
    for c in ("call_oi", "put_oi", "call_win", "put_win", "call_day", "put_day"):
        if c not in out.columns:
            out[c] = np.nan
    return out.sort_values("strike", ignore_index=True)


def banks(df: pd.DataFrame, day: date, minutes: int = 30) -> pd.DataFrame:
    """Each name's futures: today's build-up and the last window's, next to the index's."""
    pf_w, of_w = FLOORS.get(minutes, FLOORS[30])
    pf_d, of_d = FLOORS[0]
    rows = []
    for name in df.loc[df["kind"] == "FUT", "name"].unique():
        c = _contract(df, str(name))
        base, s = _split(c, day)
        if s.empty or base is None:
            continue
        p = _pct(float(s["close"].iloc[-1]), float(base["close"]))
        o = _pct(float(s["oi"].iloc[-1]), float(base["oi"]))
        w = window_change(c, day, minutes)
        rows.append(
            {
                "name": str(name),
                "price_pct": p,
                "oi_pct": o,
                "build_up": build_up(p, o, pf_d, of_d),
                "win_price_pct": w[0] if w else np.nan,
                "win_oi_pct": w[1] if w else np.nan,
                "win_build_up": build_up(w[0], w[1], pf_w, of_w) if w else "neutral",
            }
        )
    out = pd.DataFrame(rows)
    if len(out):
        out["is_index"] = out["name"] == "BANKNIFTY"
        out = out.sort_values(["is_index", "name"], ascending=[False, True], ignore_index=True)
    return out


def agreement(b: pd.DataFrame) -> tuple[int, int] | None:
    """How many banks moved the same way as the index today: (agree, total)."""
    if b.empty or not b["is_index"].any():
        return None
    idx = float(b.loc[b["is_index"], "price_pct"].iloc[0])
    others = b[~b["is_index"]]
    return int((np.sign(others["price_pct"]) == np.sign(idx)).sum()), len(others)
