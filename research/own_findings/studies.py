"""Own research on BankNifty price behaviour, measured from our 5-minute data (not from the lessons).

Run:  uv run --group research python research/own_findings/studies.py
Writes out/results.json and out/charts/*.png, which build_book.py turns into the PDF.

Method:
- Only full regular sessions (>= 71 five-minute bars). Sizes are in % of price so 2015 and 2026
  compare fairly; "pts" columns convert % to points at REF (today's price level).
- Every finding is shown for 2015-2022 (in-sample, "IS") and 2023-2026 (out-of-sample, "OOS").
- Proportions carry a 95% Wilson interval. Level tests are compared with arbitrary levels.
"""

from __future__ import annotations

import json
import math
from datetime import time
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from bna.config import PROJECT_ROOT, load_settings
from bna.data.store import CandleStore

OUT = Path(__file__).parent / "out"
CH = OUT / "charts"
SPLIT = pd.Timestamp("2023-01-01")
REF = 59_000  # points conversion: 0.1% = 59 pts
THR = 0.25  # % move that decides a level test
BLUE, ORANGE, GREY, GREEN, RED = "#2a78d6", "#eb6834", "#8a8984", "#1baf7a", "#d03b3b"  # validated palette
INK, INK2, SURFACE = "#0b0b0b", "#52514e", "#fcfcfb"
plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 8,
        "text.color": INK,
        "axes.labelcolor": INK2,
        "xtick.color": INK2,
        "ytick.color": INK2,
        "axes.edgecolor": "#c9c8c3",
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
    }
)


# ---------- helpers ----------
def wilson(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return (math.nan, math.nan)
    z, p = 1.96, k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (c - h, c + h)


def prop(mask: pd.Series) -> dict[str, float]:
    m = mask.dropna().astype(bool)
    n, k = len(m), int(m.sum())
    lo, hi = wilson(k, n)
    return {"n": n, "p": (k / n if n else math.nan), "lo": lo, "hi": hi}


def periods(df: pd.DataFrame, col: str = "day") -> dict[str, pd.DataFrame]:
    d = df[col] if col in df else df.index.to_series()
    return {"all": df, "IS": df[d.values < SPLIT], "OOS": df[d.values >= SPLIT]}


def by_period(df: pd.DataFrame, fn: Any, col: str = "day") -> dict[str, Any]:
    return {k: fn(v) for k, v in periods(df, col).items()}


def clock(bar: float) -> str:
    if bar is None or (isinstance(bar, float) and math.isnan(bar)):
        return "-"
    m = 9 * 60 + 15 + round(bar) * 5
    return f"{m // 60:02d}:{m % 60:02d}"


def pts(pct: float) -> float:
    return pct / 100 * REF


def save(fig: Any, name: str) -> str:
    CH.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    path = CH / f"{name}.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return str(path.relative_to(Path(__file__).parent))


def style(ax: Any) -> None:
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e0e0e0", lw=0.6)
    ax.set_axisbelow(True)


# ---------- data ----------
def load_bars(store: CandleStore, sym: str) -> pd.DataFrame:
    b = store.read(sym, "5minute")
    b["day"] = b.ts.dt.normalize()
    t = b.ts.dt.time
    b = b[(t >= time(9, 15)) & (t <= time(15, 25))].copy()
    b = b[b.groupby("day").ts.transform("size") >= 71]
    b["bar"] = ((b.ts - b.day).dt.total_seconds() // 300 - 111).astype(int)  # 09:15 -> 0
    return b.reset_index(drop=True)


def build_days(b: pd.DataFrame) -> pd.DataFrame:
    g = b.groupby("day")
    d = pd.DataFrame(
        {"open": g.open.first(), "high": g.high.max(), "low": g.low.min(), "close": g.close.last()}
    )
    d["hi_bar"] = b.loc[g.high.idxmax(), ["day", "bar"]].set_index("day").bar
    d["lo_bar"] = b.loc[g.low.idxmin(), ["day", "bar"]].set_index("day").bar
    for n, nb in (("or15", 3), ("or30", 6), ("h1", 12)):
        w = b[b.bar < nb].groupby("day")
        d[f"{n}_h"], d[f"{n}_l"] = w.high.max(), w.low.min()
    for name, bar in (("c_0945", 5), ("c_1500", 68)):
        d[name] = b[b.bar == bar].set_index("day").close
    d = d.reset_index()
    for c in ("open", "high", "low", "close"):
        d[f"p_{c}"] = d[c].shift(1)
    d["rng"] = (d.high - d.low) / d.open * 100
    d["med20"] = d.rng.shift(1).rolling(20).median()
    d["rel_rng"] = d.rng / d.med20
    d["gap"] = (d.open / d.p_close - 1) * 100
    d["ret"] = (d.close / d.p_close - 1) * 100
    d["oc"] = (d.close / d.open - 1) * 100
    span = (d.high - d.low).replace(0, np.nan)
    d["cpos"] = (d.close - d.low) / span
    d["opos"] = (d.open - d.low) / span
    d["wd"] = d.day.dt.day_of_week
    d["cal_gap"] = d.day.diff().dt.days
    wk = d.day.dt.to_period("W")
    wstats = d.groupby(wk).agg(wh=("high", "max"), wl=("low", "min"))
    prev = wstats.shift(1)
    d["pw_h"], d["pw_l"] = wk.map(prev.wh).values, wk.map(prev.wl).values
    for c in ("ret", "gap", "oc", "rng", "rel_rng", "close", "open", "high", "low"):
        d[f"n_{c}"] = d[c].shift(-1)
    return d.iloc[1:].reset_index(drop=True)


def add_expiry(d: pd.DataFrame) -> pd.DataFrame:
    e = pd.read_csv(PROJECT_ROOT / "calendar" / "banknifty_expiries.csv", parse_dates=["date"])
    kinds = dict(zip(e.date, e.kind, strict=True))
    d["expiry"] = d.day.map(kinds).fillna("")
    d["is_exp"] = d.expiry != ""
    return d


# ---------- studies ----------
def study_gaps(d: pd.DataFrame, b: pd.DataFrame) -> dict[str, Any]:
    d = d.copy()
    fl3 = d.low[::-1].rolling(3, min_periods=1).min()[::-1]
    fh3 = d.high[::-1].rolling(3, min_periods=1).max()[::-1]
    up = d.gap > 0
    d["fill"] = np.where(up, d.low <= d.p_close, d.high >= d.p_close)
    d["fill3"] = np.where(up, fl3 <= d.p_close, fh3 >= d.p_close)
    d["go"] = np.where(up, d.close > d.open, d.close < d.open)
    d["hold"] = np.where(up, d.close > d.p_close, d.close < d.p_close)
    bb = b.merge(d[["day", "p_close", "gap"]], on="day")
    hit = ((bb.gap > 0) & (bb.low <= bb.p_close)) | ((bb.gap < 0) & (bb.high >= bb.p_close))
    d["fill_bar"] = d.day.map(bb[hit].groupby("day").bar.min())
    f15 = b[b.bar < 3].groupby("day").agg(o=("open", "first"), c=("close", "last"))
    d["f15_against"] = np.where(up, d.day.map(f15.c < f15.o), d.day.map(f15.c > f15.o))
    edges = [0.1, 0.25, 0.5, 1.0, 99]
    labels = ["0.10-0.25%", "0.25-0.50%", "0.50-1.00%", "> 1.00%"]
    d["bucket"] = pd.cut(d.gap.abs(), edges, labels=labels, right=False)
    rows = []
    for lab in labels:
        for side, m in (("up", d.gap > 0), ("down", d.gap < 0)):
            x = d[(d.bucket == lab) & m]
            rows.append(
                {
                    "bucket": lab,
                    "side": side,
                    "fill": by_period(x, lambda v: prop(v.fill)),
                    "fill3": prop(x.fill3),
                    "go": prop(x.go),
                    "hold": prop(x.hold),
                    "fill_time": clock(x.fill_bar.median()),
                    "fill_by_1015": prop(x.fill_bar.fillna(99) < 12),
                }
            )
    big = d[d.gap.abs() >= 0.25]
    against = {
        "first15_against": by_period(big[big.f15_against == True], lambda v: prop(v.fill)),  # noqa: E712
        "first15_with": by_period(big[big.f15_against == False], lambda v: prop(v.fill)),  # noqa: E712
    }
    gu = d[d.gap >= 0.25]
    after_strong = {
        "gapup_after_close_top20": prop(gu[gu.p_close >= gu.p_low + 0.8 * (gu.p_high - gu.p_low)].fill),
        "gapup_after_close_below_mid": prop(gu[gu.p_close < gu.p_low + 0.5 * (gu.p_high - gu.p_low)].fill),
    }
    flat = prop(d.gap.abs() < 0.1)
    # chart
    fig, ax = plt.subplots(figsize=(7, 3.2))
    x = np.arange(len(labels))
    for i, (side, col) in enumerate((("up", BLUE), ("down", ORANGE))):
        ps = [r["fill"]["all"]["p"] * 100 for r in rows if r["side"] == side]
        ax.bar(x + (i - 0.5) * 0.38, ps, 0.38, color=col, label=f"gap {side}")
        for xi, p in zip(x, ps, strict=True):
            ax.text(xi + (i - 0.5) * 0.38, p + 1, f"{p:.0f}%", ha="center", fontsize=7)
    ax.set_xticks(x, labels)
    ax.set_ylabel("filled the same day (%)")
    ax.set_xlabel("gap size")
    ax.set_ylim(0, 100)
    ax.legend(frameon=False, fontsize=8)
    style(ax)
    return {
        "rows": rows,
        "first15": against,
        "after_strong": after_strong,
        "flat_share": flat,
        "chart": save(fig, "gaps"),
        "n_days": len(d),
    }


def vol_profile(b: pd.DataFrame) -> np.ndarray:
    """Typical size of each 5-min bar's move (bar 0 = open to its close), as % of price."""
    lc = np.log(b.close)
    r = lc - lc.groupby(b.day).shift(1)
    r = r.where(b.bar > 0, np.log(b.close / b.open))
    return r.groupby(b.bar).std().reindex(range(75)).ffill().to_numpy()


def random_walk_extremes(sigma: np.ndarray, sims: int = 40_000, seed: int = 7) -> np.ndarray:
    """Bar of the high and low of random paths that move as much as BankNifty does at each time of day."""
    rng = np.random.default_rng(seed)
    steps = rng.standard_normal((sims, len(sigma))) * sigma
    paths = np.concatenate([np.zeros((sims, 1)), np.cumsum(steps, axis=1)], axis=1)  # point 0 = the open
    hi = np.maximum(paths.argmax(axis=1) - 1, 0)
    lo = np.maximum(paths.argmin(axis=1) - 1, 0)
    return np.concatenate([hi, lo])


def study_extremes(d: pd.DataFrame, b: pd.DataFrame) -> dict[str, Any]:
    sig = vol_profile(b)
    rw = random_walk_extremes(sig)
    both = pd.concat([d.hi_bar, d.lo_bar])
    buckets = list(range(0, 76, 6))  # 30-min buckets
    act = np.histogram(both, bins=buckets)[0] / len(both) * 100
    base = np.histogram(rw, bins=buckets)[0] / len(rw) * 100
    first30 = d[["day"]].assign(x=(d.hi_bar < 6) | (d.lo_bar < 6))
    first60 = d[["day"]].assign(x=(d.hi_bar < 12) | (d.lo_bar < 12))
    last60 = d[["day"]].assign(x=(d.hi_bar >= 63) | (d.lo_bar >= 63))
    rw_h, rw_l = rw[:40_000], rw[40_000:]
    res = {
        "either_first30": by_period(first30, lambda v: prop(v.x)),
        "either_first60": by_period(first60, lambda v: prop(v.x)),
        "either_last60": by_period(last60, lambda v: prop(v.x)),
        "rw_either_first30": float(((rw_h < 6) | (rw_l < 6)).mean()),
        "rw_either_first60": float(((rw_h < 12) | (rw_l < 12)).mean()),
        "rw_either_last60": float(((rw_h >= 63) | (rw_l >= 63)).mean()),
        "first_bar_extreme": prop((d.hi_bar == 0) | (d.lo_bar == 0)),
        "rw_first_bar": float(((rw_h == 0) | (rw_l == 0)).mean()),
        "bar_vol_ratio_open": float(sig[:3].mean() / np.median(sig)),
        "middle_1130_1330": prop(((d.hi_bar >= 27) & (d.hi_bar < 51)) | ((d.lo_bar >= 27) & (d.lo_bar < 51))),
    }
    fig, ax = plt.subplots(figsize=(7, 3.2))
    xs = np.arange(len(act))
    ax.bar(xs, act, 0.7, color=BLUE, label="BankNifty (day high and day low)")
    ax.plot(xs, base, "o-", color=GREY, ms=3, lw=1.2, label="random market with the same volatility")
    ax.set_xticks(xs, [clock(b) for b in buckets[:-1]], rotation=45, fontsize=7)
    ax.set_ylabel("share of day highs/lows (%)")
    ax.set_xlabel("30-minute window starting at")
    ax.legend(frameon=False, fontsize=8)
    style(ax)
    res["chart"] = save(fig, "extremes")
    res["hist"] = {"act": act.tolist(), "base": base.tolist()}
    return res


def first_bar(cond: pd.Series, b: pd.DataFrame) -> pd.Series:
    return b[cond].groupby("day").bar.min()


def study_opening_range(d: pd.DataFrame, b: pd.DataFrame) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, nb in (("or15", 3), ("or30", 6)):
        bb = b[b.bar >= nb].merge(d[["day", f"{name}_h", f"{name}_l"]], on="day")
        fu = d.day.map(first_bar(bb.high > bb[f"{name}_h"], bb))
        fd = d.day.map(first_bar(bb.low < bb[f"{name}_l"], bb))
        x = d[["day", "close", f"{name}_h", f"{name}_l"]].copy()
        x["up_first"] = fu.fillna(999) < fd.fillna(999)
        x["dn_first"] = fd.fillna(999) < fu.fillna(999)
        x["none"] = fu.isna() & fd.isna()
        x["both"] = fu.notna() & fd.notna()
        x["same_bar"] = fu.notna() & (fu == fd)
        upf, dnf = x[x.up_first & ~x.same_bar], x[x.dn_first & ~x.same_bar]
        out[name] = {
            "no_break": prop(x.none),
            "up_first_then_down_too": by_period(upf, lambda v: prop(v.both)),
            "down_first_then_up_too": by_period(dnf, lambda v: prop(v.both)),
            "up_first_close_above": by_period(upf, lambda v, n=name: prop(v.close > v[f"{n}_h"])),
            "down_first_close_below": by_period(dnf, lambda v, n=name: prop(v.close < v[f"{n}_l"])),
            "first_break_wins": by_period(
                pd.concat(
                    [
                        upf.assign(w=upf.close > upf[f"{name}_h"] - 0),
                        dnf.assign(w=dnf.close < dnf[f"{name}_l"]),
                    ]
                ),
                lambda v: prop(v.w),
            ),
            "median_first_break": clock(pd.concat([fu, fd], axis=1).min(axis=1).median()),
        }
    return out


def level_test(
    hi: np.ndarray, lo: np.ndarray, op: np.ndarray, L: float, start: int, thr: float
) -> tuple[str, float] | None:
    """First touch of L from the side price starts on; then which comes first:
    a move of thr% back (rejected) or thr% beyond (broken). Returns (result, max overshoot %)."""
    p0 = op[start]
    if abs(p0 / L - 1) * 100 < 0.1:
        return None
    up = p0 < L
    tch = np.nonzero(hi[start:] >= L)[0] if up else np.nonzero(lo[start:] <= L)[0]
    if not len(tch):
        return None
    k = start + int(tch[0])
    far, back = (
        (L * (1 + thr / 100), L * (1 - thr / 100)) if up else (L * (1 - thr / 100), L * (1 + thr / 100))
    )
    if (hi[k] >= far) if up else (lo[k] <= far):
        return ("broken", math.nan)
    ext = hi[k] if up else lo[k]
    for j in range(k + 1, len(hi)):
        brk = hi[j] >= far if up else lo[j] <= far
        rej = lo[j] <= back if up else hi[j] >= back
        if brk and rej:
            return None
        if brk:
            return ("broken", math.nan)
        if rej:
            return ("rejected", abs(ext / L - 1) * 100)
        ext = max(ext, hi[j]) if up else min(ext, lo[j])
    return ("undecided", math.nan)


ARBITRARY = (73, 161, 229, 337, 411)


def study_levels(d: pd.DataFrame, b: pd.DataFrame, thr: float = THR) -> dict[str, Any]:
    rec: list[dict[str, Any]] = []
    dd = d.set_index("day")
    for day, g in b.groupby("day"):
        if day not in dd.index:
            continue
        r = dd.loc[day]
        hi, lo, op = g.high.to_numpy(), g.low.to_numpy(), g.open.to_numpy()
        dlo, dhi = lo.min(), hi.max()

        def grid(step: int, off: int, lo_: float = dlo, hi_: float = dhi) -> list[float]:
            a = math.floor((lo_ - off) / step) + 1
            z = math.floor((hi_ - off) / step)
            return [k * step + off for k in range(a, z + 1)]

        cands: list[tuple[str, float, int]] = []
        for L in grid(500, 0):
            cands.append(("round 1000" if L % 1000 == 0 else "round 500 (not 1000)", L, 0))
        for L in grid(100, 0):
            if L % 500:
                cands.append(("round 100 (not 500)", L, 0))
        for off in ARBITRARY:
            cands += [("arbitrary level", L, 0) for L in grid(500, off)]
        for name, col in (
            ("prev day high", "p_high"),
            ("prev day low", "p_low"),
            ("prev close", "p_close"),
            ("prev week high", "pw_h"),
            ("prev week low", "pw_l"),
        ):
            if not pd.isna(r[col]):
                cands.append((name, float(r[col]), 0))
        cands += [("opening 15-min high", float(r.or15_h), 3), ("opening 15-min low", float(r.or15_l), 3)]
        for kind, L, s in cands:
            if s >= len(hi):
                continue
            t = level_test(hi, lo, op, L, s, thr)
            if t:
                rec.append({"day": day, "kind": kind, "res": t[0], "over": t[1]})
    ev = pd.DataFrame(rec)
    ev["rej"] = ev.res == "rejected"
    dec = ev[ev.res != "undecided"]
    kinds = [
        "arbitrary level",
        "round 100 (not 500)",
        "round 500 (not 1000)",
        "round 1000",
        "prev close",
        "prev day high",
        "prev day low",
        "prev week high",
        "prev week low",
        "opening 15-min high",
        "opening 15-min low",
    ]
    table = []
    for k in kinds:
        x = dec[dec.kind == k]
        allk = ev[ev.kind == k]
        rj = x[x.rej]
        table.append(
            {
                "kind": k,
                "events": len(allk),
                "undecided": float((allk.res == "undecided").mean()),
                "reject": by_period(x, lambda v: prop(v.rej)),
                "over_med": float(rj.over.median()) if len(rj) else math.nan,
                "over_p80": float(rj.over.quantile(0.8)) if len(rj) else math.nan,
            }
        )
    base = table[0]["reject"]["all"]["p"]
    # hunt depth histogram at prev day high/low
    hd = dec[dec.kind.isin(["prev day high", "prev day low"]) & dec.rej].over
    fig, axs = plt.subplots(1, 2, figsize=(7.4, 3.3), gridspec_kw={"width_ratios": [1.5, 1]})
    ax = axs[0]
    ys = [t["reject"]["all"]["p"] * 100 for t in table]
    cols = [GREY] + [BLUE] * 3 + [ORANGE] * 5 + [GREEN] * 2
    ax.barh(range(len(table)), ys, color=cols)
    ax.axvline(base * 100, color=INK2, lw=0.8, ls="--")
    ax.set_yticks(range(len(table)), [t["kind"] for t in table], fontsize=7)
    ax.invert_yaxis()
    ax.set_xlim(0, 62)
    for i, y in enumerate(ys):
        ax.text(y + 0.4, i, f"{y:.0f}%", va="center", fontsize=7)
    ax.set_xlabel(f"price turned back {thr}% before going {thr}% through (%)", fontsize=7)
    ax.spines[["top", "right"]].set_visible(False)
    from matplotlib.patches import Patch

    ax.legend(
        handles=[
            Patch(color=c, label=t)
            for c, t in (
                (GREY, "arbitrary (baseline)"),
                (BLUE, "round numbers"),
                (ORANGE, "yesterday / last week"),
                (GREEN, "opening 15 min"),
            )
        ],
        frameon=False,
        fontsize=6,
        loc="lower center",
        bbox_to_anchor=(0.4, 1.0),
        ncol=2,
    )
    ax2 = axs[1]
    ax2.hist(pts(hd.clip(upper=0.25)), bins=np.arange(0, 160, 10), color=ORANGE)
    ax2.set_xlabel("overshoot before turning (pts at 59k)", fontsize=7)
    ax2.set_ylabel("count", fontsize=7)
    ax2.set_title("prev day high/low: how far price\nwent past before turning", fontsize=7)
    style(ax2)
    return {
        "thr": thr,
        "table": table,
        "baseline": base,
        "hunt_over_med": float(hd.median()),
        "hunt_over_p80": float(hd.quantile(0.8)),
        "chart": save(fig, f"levels_{str(thr).replace('.', '')}"),
    }


def study_pdh(d: pd.DataFrame) -> dict[str, Any]:
    """Daily view: price trades above prev high - does it close back below?"""
    out: dict[str, Any] = {}
    for side in ("high", "low"):
        if side == "high":
            x = d[(d.high > d.p_high) & (d.open < d.p_high)].copy()
            x["over"] = (x.high / x.p_high - 1) * 100
            x["back"] = x.close < x.p_high
        else:
            x = d[(d.low < d.p_low) & (d.open > d.p_low)].copy()
            x["over"] = (1 - x.low / x.p_low) * 100
            x["back"] = x.close > x.p_low
        x["b"] = pd.cut(
            x.over,
            [0, 0.1, 0.25, 0.5, 1, 99],
            labels=["<0.10%", "0.10-0.25%", "0.25-0.50%", "0.50-1%", ">1%"],
        )
        rows = [
            {"over": str(k), **prop(v.back), "period": by_period(v, lambda w: prop(w.back))}
            for k, v in x.groupby("b", observed=True)
        ]
        # next day after a failed break
        fail = x[x.back]
        nxt = (fail.n_ret < 0) if side == "high" else (fail.n_ret > 0)
        out[side] = {
            "all": by_period(x, lambda v: prop(v.back)),
            "by_depth": rows,
            "next_day_reverses_after_fail": prop(nxt),
            "base_next_down" if side == "high" else "base_next_up": prop(
                d.n_ret < 0 if side == "high" else d.n_ret > 0
            ),
        }
    return out


def study_close_next(d: pd.DataFrame) -> dict[str, Any]:
    x = d.dropna(subset=["n_gap", "n_ret"]).copy()
    labels = ["0-20%", "20-40%", "40-60%", "60-80%", "80-100%"]
    x["b"] = pd.cut(x.cpos, [0, 0.2, 0.4, 0.6, 0.8, 1.0001], labels=labels, right=False, include_lowest=True)
    rows = []
    for lab in labels:
        v = x[x.b == lab]
        rows.append(
            {
                "cpos": lab,
                "n": len(v),
                "gap_up": by_period(v, lambda w: prop(w.n_gap > 0)),
                "mean_gap_pts": pts(v.n_gap.mean()),
                "next_up": by_period(v, lambda w: prop(w.n_ret > 0)),
                "mean_next_pts": pts(v.n_ret.mean()),
                "next_oc_pts": pts(v.n_oc.mean()),
                "next_oc": by_period(
                    v,
                    lambda w: {
                        "pts": pts(w.n_oc.mean()),
                        "t": float(w.n_oc.mean() / (w.n_oc.std() / math.sqrt(len(w)))),
                    },
                ),
                "next_oc_down": by_period(v, lambda w: prop(w.n_oc < 0)),
            }
        )
    base = {"gap_up": prop(x.n_gap > 0), "next_up": prop(x.n_ret > 0)}
    fig, ax = plt.subplots(figsize=(7, 3.0))
    xs = np.arange(len(labels))
    g = [r["gap_up"]["all"]["p"] * 100 for r in rows]
    n = [r["next_up"]["all"]["p"] * 100 for r in rows]
    ax.bar(xs - 0.19, g, 0.38, color=BLUE, label="next day opens higher")
    ax.bar(xs + 0.19, n, 0.38, color=ORANGE, label="next day closes higher")
    ax.axhline(50, color=INK2, lw=0.6, ls="--")
    for xi, a, c in zip(xs, g, n, strict=True):
        ax.text(xi - 0.19, a + 1, f"{a:.0f}", ha="center", fontsize=7)
        ax.text(xi + 0.19, c + 1, f"{c:.0f}", ha="center", fontsize=7)
    ax.set_xticks(xs, labels)
    ax.set_xlabel("where today closed in its range (0% = at the low, 100% = at the high)")
    ax.set_ylabel("%")
    ax.set_ylim(30, 80)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    style(ax)
    return {"rows": rows, "base": base, "chart": save(fig, "close_next")}


def study_momentum(d: pd.DataFrame) -> dict[str, Any]:
    x = d.dropna(subset=["c_0945", "c_1500"]).copy()
    x["r_first"] = (x.c_0945 / x.p_close - 1) * 100
    x["r_to1500"] = (x.c_1500 / x.p_close - 1) * 100
    x["r_last"] = (x.close / x.c_1500 - 1) * 100
    x["r_rest"] = (x.c_1500 / x.c_0945 - 1) * 100

    def m(v: pd.DataFrame) -> dict[str, Any]:
        follow = np.sign(v.r_to1500) * v.r_last
        follow1 = np.sign(v.r_first) * v.r_rest
        return {
            "last30_follows_day": prop(np.sign(v.r_last) == np.sign(v.r_to1500)),
            "last30_follow_pts": pts(follow.mean()),
            "last30_t": float(follow.mean() / (follow.std() / math.sqrt(len(follow)))),
            "first30_predicts_rest": prop(np.sign(v.r_rest) == np.sign(v.r_first)),
            "first30_follow_pts": pts(follow1.mean()),
            "first30_t": float(follow1.mean() / (follow1.std() / math.sqrt(len(follow1)))),
        }

    big_first = x[x.r_first.abs() > 0.5]
    big_day = x[x.r_to1500.abs() > 1.0]
    return {
        "all": by_period(x, m),
        "big_first30": by_period(big_first, m),
        "big_by_1500": by_period(big_day, m),
    }


def variance_ratio(b: pd.DataFrame, d: pd.DataFrame) -> dict[str, Any]:
    out = {}
    r = b.groupby("day").close.apply(lambda s: np.log(s).diff().dropna())
    r = r.reset_index(level=0)
    for k, v in periods(r).items():
        var1 = v.close.var()
        res = {}
        for q in (3, 6, 12):
            agg = v.groupby("day").close.apply(lambda s, q=q: s.rolling(q).sum().iloc[q - 1 :: q]).dropna()
            res[f"vr_{q * 5}min"] = float(agg.var() / (q * var1))
        out[k] = res
    dr = d.ret
    out["daily_autocorr"] = by_period(d, lambda v: float(v.ret.autocorr(1)))
    out["daily_autocorr_all"] = float(dr.autocorr(1))
    return out


def study_big_days(d: pd.DataFrame) -> dict[str, Any]:
    x = d.dropna(subset=["rel_rng", "n_ret"]).copy()
    x["n_rel"] = x.n_rng / x.med20
    big = x[x.rel_rng >= 1.8]
    up_t = x[(x.cpos >= 0.85) & (x.opos <= 0.15)]
    dn_t = x[(x.cpos <= 0.15) & (x.opos >= 0.85)]
    return {
        "base_next_rel": float(x.n_rel.median()),
        "big": {
            "n": len(big),
            "next_rel": float(big.n_rel.median()),
            "next_same_dir": by_period(big, lambda v: prop(np.sign(v.n_ret) == np.sign(v.oc))),
        },
        "up_trend_day": {
            "n": len(up_t),
            "next_up": by_period(up_t, lambda v: prop(v.n_ret > 0)),
            "next_gap_up": prop(up_t.n_gap > 0),
            "next_mean_pts": pts(up_t.n_ret.mean()),
            "next_breaks_high": prop(up_t.n_high > up_t.high),
        },
        "down_trend_day": {
            "n": len(dn_t),
            "next_down": by_period(dn_t, lambda v: prop(v.n_ret < 0)),
            "next_gap_down": prop(dn_t.n_gap < 0),
            "next_mean_pts": pts(dn_t.n_ret.mean()),
            "next_breaks_low": prop(dn_t.n_low < dn_t.low),
        },
        "base_next_up": prop(x.n_ret > 0),
        "base_breaks_high": prop(x.n_high > x.high),
        "close_top15_breaks_high": by_period(x[x.cpos >= 0.85], lambda v: prop(v.n_high > v.high)),
        "close_bot15_breaks_low": by_period(x[x.cpos <= 0.15], lambda v: prop(v.n_low < v.low)),
        "up_trend_breaks_high": by_period(up_t, lambda v: prop(v.n_high > v.high)),
        "down_trend_breaks_low": by_period(dn_t, lambda v: prop(v.n_low < v.low)),
        "base_breaks_low": prop(x.n_low < x.low),
    }


def study_compression(d: pd.DataFrame, b: pd.DataFrame) -> dict[str, Any]:
    x = d.dropna(subset=["med20", "n_rng"]).copy()
    x["n_rel"] = x.n_rng / x.med20
    x["inside"] = (x.high < x.p_high) & (x.low > x.p_low)
    x["nr7"] = x.rng <= x.rng.rolling(7).min()
    # next day: which side of the inside day breaks first
    nb = b.copy()
    nb["prev_day"] = nb.day.map(dict(zip(d.day.shift(-1), d.day, strict=True)))
    ins = x[x.inside].set_index("day")
    nb = nb[nb.prev_day.isin(ins.index)]
    nb["ih"], nb["il"] = nb.prev_day.map(ins.high), nb.prev_day.map(ins.low)
    fu = first_bar(nb.high > nb.ih, nb).rename("fu")
    fd = first_bar(nb.low < nb.il, nb).rename("fd")
    br = pd.concat([fu, fd], axis=1, sort=True)
    br["prev_day"] = br.index.map(dict(zip(nb.day, nb.prev_day, strict=False)))
    br["cpos"] = br.prev_day.map(ins.cpos)
    br["up_first"] = br.fu.fillna(999) < br.fd.fillna(999)
    br = br[br.fu.notna() | br.fd.notna()]
    br.index.name = "day"
    hi_close = br[br.cpos >= 0.5]
    lo_close = br[br.cpos < 0.5]
    return {
        "base_next_rel": float(x.n_rel.median()),
        "inside": {
            "n": int(x.inside.sum()),
            "next_rel": float(x[x.inside].n_rel.median()),
            "next_expand": prop(x[x.inside].n_rel > 1),
        },
        "nr7": {
            "n": int(x.nr7.sum()),
            "next_rel": float(x[x.nr7].n_rel.median()),
            "next_expand": prop(x[x.nr7].n_rel > 1),
        },
        "base_expand": prop(x.n_rel > 1),
        "nr7_next_rel_by_period": by_period(x, lambda v: float(v[v.nr7].n_rel.median())),
        "big_next_rel_by_period": by_period(x, lambda v: float(v[v.rel_rng >= 1.8].n_rel.median())),
        "inside_break_up_if_closed_high": by_period(hi_close.reset_index(), lambda v: prop(v.up_first)),
        "inside_break_up_if_closed_low": by_period(lo_close.reset_index(), lambda v: prop(v.up_first)),
        "inside_both_sides_next_day": prop(br.fu.notna() & br.fd.notna()),
    }


def study_expiry(d: pd.DataFrame, b: pd.DataFrame) -> dict[str, Any]:
    x = d.dropna(subset=["rel_rng"]).copy()
    x["pin"] = (x.close - (x.close / 100).round() * 100).abs()
    last = b[b.bar >= 63].groupby("day").agg(h=("high", "max"), l=("low", "min"))
    x["last_hr_share"] = x.day.map(last.h - last.l) / (x.high - x.low)
    x["late_extreme"] = (x.hi_bar >= 63) | (x.lo_bar >= 63)
    x["prior_exp"] = x.is_exp.shift(-1, fill_value=False)
    res = {}
    for name, sel in (
        ("expiry", x.is_exp),
        ("weekly expiry", x.expiry == "weekly"),
        ("monthly expiry", x.expiry == "monthly"),
        ("day before expiry", x.prior_exp & ~x.is_exp),
        ("other days", ~x.is_exp & ~x.prior_exp),
    ):
        v = x[sel]
        res[name] = {
            "n": len(v),
            "rel_rng": float(v.rel_rng.median()),
            "pin_mean": float(v.pin.mean()),
            "pin_within10": prop(v.pin <= 10),
            "last_hr_share": float(v.last_hr_share.median()),
            "late_extreme": prop(v.late_extreme),
            "reversal": prop(((v.cpos - 0.5).abs() < 0.2) & (v.rel_rng > 1)),
        }
    res["late_by_period"] = {
        k: {"expiry": prop(v[v.is_exp].late_extreme), "other": prop(v[~v.is_exp].late_extreme)}
        for k, v in periods(x).items()
    }
    # pinning in IS/OOS
    res["pin_by_period"] = {
        k: {"expiry": prop(v[v.is_exp].pin <= 10), "other": prop(v[~v.is_exp].pin <= 10)}
        for k, v in periods(x).items()
    }
    return res


def study_weekday(d: pd.DataFrame) -> dict[str, Any]:
    names = ["Mon", "Tue", "Wed", "Thu", "Fri"]
    x = d.dropna(subset=["rel_rng"]).copy()
    rows = []
    for i, n in enumerate(names):
        v = x[x.wd == i]
        rows.append(
            {
                "wd": n,
                "n": len(v),
                "rel_rng": float(v.rel_rng.median()),
                "abs_gap_pts": pts(v.gap.abs().median()),
                "up": prop(v.ret > 0),
            }
        )
    hol = x[(x.cal_gap > 3) | ((x.cal_gap > 1) & (x.wd != 0))]
    mon = x[(x.wd == 0) & (x.cal_gap == 3)]
    norm = x[x.cal_gap == 1]
    return {
        "rows": rows,
        "after_holiday": {
            "n": len(hol),
            "abs_gap_pts": pts(hol.gap.abs().median()),
            "rel_rng": float(hol.rel_rng.median()),
        },
        "after_weekend": {
            "n": len(mon),
            "abs_gap_pts": pts(mon.gap.abs().median()),
            "rel_rng": float(mon.rel_rng.median()),
        },
        "normal": {
            "n": len(norm),
            "abs_gap_pts": pts(norm.gap.abs().median()),
            "rel_rng": float(norm.rel_rng.median()),
        },
        "base_up": by_period(x, lambda v: prop(v.ret > 0)),
    }


def study_streaks(d: pd.DataFrame) -> dict[str, Any]:
    x = d.dropna(subset=["n_ret"]).copy()
    s = np.sign(x.ret)
    streak = s.groupby((s != s.shift()).cumsum()).cumcount() + 1
    x["streak"] = streak * s
    rows = []
    for k in (-5, -4, -3, -2, -1, 1, 2, 3, 4, 5):
        v = x[(x.streak >= 5) if k == 5 else (x.streak <= -5) if k == -5 else (x.streak == k)]
        rows.append(
            {
                "streak": k,
                "n": len(v),
                "next_up": by_period(v, lambda w: prop(w.n_ret > 0)),
                "mean_next_pts": pts(v.n_ret.mean()),
            }
        )
    return {"rows": rows, "base": prop(x.n_ret > 0)}


def study_lunch(d: pd.DataFrame, b: pd.DataFrame) -> dict[str, Any]:
    mr = b[b.bar < 33].groupby("day").agg(mh=("high", "max"), ml=("low", "min"))
    bb = b[b.bar >= 33].join(mr, on="day")
    fu = first_bar(bb.high > bb.mh, bb)
    fd = first_bar(bb.low < bb.ml, bb)
    x = d.set_index("day").join(mr).join(fu.rename("fu")).join(fd.rename("fd"))
    rows = []
    for name, lo, hi in (("12:00-13:30 (lunch)", 33, 51), ("13:30-15:00 (afternoon)", 51, 69)):
        up = x[(x.fu >= lo) & (x.fu < hi) & ~((x.fd >= 33) & (x.fd < x.fu))]
        dn = x[(x.fd >= lo) & (x.fd < hi) & ~((x.fu >= 33) & (x.fu < x.fd))]
        held = pd.concat([up.close > up.mh, dn.close < dn.ml])
        moved = pd.concat([(up.high - up.mh) / up.mh, (dn.ml - dn.low) / dn.ml]) * 100
        rows.append(
            {
                "window": name,
                "held": by_period(held.to_frame("h").reset_index(), lambda v: prop(v.h)),
                "extension_pts": pts(float(moved.median())),
            }
        )
    seg = {}
    for name, lo, hi in (
        ("09:15-10:15", 0, 12),
        ("10:15-12:00", 12, 33),
        ("12:00-13:30", 33, 51),
        ("13:30-14:30", 51, 63),
        ("14:30-15:30", 63, 75),
    ):
        w = (
            b[(b.bar >= lo) & (b.bar < hi)]
            .groupby("day")
            .agg(h=("high", "max"), l=("low", "min"), o=("open", "first"))
        )
        seg[name] = pts(float(((w.h - w.l) / w.o * 100).median())) / ((hi - lo) / 12)
    return {"rows": rows, "range_per_hour_pts": seg}


def study_vix(d: pd.DataFrame, store: CandleStore) -> dict[str, Any]:
    v = store.read("VIX", "day")[["ts", "close"]].rename(columns={"ts": "day", "close": "vix"})
    x = d.merge(v, on="day", how="left")
    x["implied"] = x.vix / math.sqrt(252)
    x["n_ratio"] = x.n_rng / x.implied
    x = x.dropna(subset=["n_ratio"])
    x = x[(x.vix > 5) & (x.vix < 90)]
    q = pd.qcut(x.vix, 5)
    rows = [
        {
            "vix": f"{iv.left:.0f}-{iv.right:.0f}",
            "n": len(g),
            "next_rng_pts": pts(float(g.n_rng.median())),
            "next_abs_ret_pts": pts(float(g.n_ret.abs().median())),
        }
        for iv, g in x.groupby(q, observed=True)
    ]
    ratio = by_period(
        x,
        lambda w: {
            "median": float(w.n_ratio.median()),
            "p20": float(w.n_ratio.quantile(0.2)),
            "p80": float(w.n_ratio.quantile(0.8)),
        },
    )
    h1 = d.dropna(subset=["h1_h"]).copy()
    h1["h1r"] = (h1.h1_h - h1.h1_l) / (h1.high - h1.low)
    h1["mult"] = (h1.high - h1.low) / (h1.h1_h - h1.h1_l)
    fig, ax = plt.subplots(figsize=(7, 3.0))
    xs = np.arange(len(rows))
    ax.bar(xs, [r["next_rng_pts"] for r in rows], 0.6, color=BLUE)
    for i, r in enumerate(rows):
        ax.text(i, r["next_rng_pts"] + 8, f"{r['next_rng_pts']:.0f}", ha="center", fontsize=7)
    ax.set_xticks(xs, [r["vix"] for r in rows])
    ax.set_xlabel("India VIX at today's close")
    ax.set_ylabel("next day's range (pts at 59k)")
    style(ax)
    return {
        "rows": rows,
        "ratio": ratio,
        "corr": float(x[["vix", "n_rng"]].corr().iloc[0, 1]),
        "first_hour_share": by_period(h1, lambda w: float(w.h1r.median())),
        "first_hour_mult_p80": float(h1.mult.quantile(0.8)),
        "chart": save(fig, "vix"),
    }


def study_nifty(d: pd.DataFrame, b: pd.DataFrame, store: CandleStore) -> dict[str, Any]:
    """When BankNifty first trades past yesterday's high (low), is NIFTY already past its own?
    Checked at that 5-min bar, so it is known at the time (no hindsight)."""
    nb = load_bars(store, "NIFTY")
    nd = build_days(nb).set_index("day")
    nb = nb.join(nd[["p_high", "p_low"]], on="day")
    nb["nf_run_hi"] = nb.groupby("day").high.cummax()
    nb["nf_run_lo"] = nb.groupby("day").low.cummin()
    nf = nb.set_index(["day", "bar"])[["nf_run_hi", "nf_run_lo", "p_high", "p_low"]]
    x = b.join(d.set_index("day")[["p_high", "p_low", "open", "close"]], on="day", rsuffix="_d")
    out: dict[str, Any] = {}
    for side in ("high", "low"):
        if side == "high":
            ev = x[(x.high > x.p_high) & (x.open_d < x.p_high)]
        else:
            ev = x[(x.low < x.p_low) & (x.open_d > x.p_low)]
        ev = ev.groupby("day").head(1).set_index(["day", "bar"])
        ev = ev.join(nf.rename(columns=lambda c: c + "_nf" if c.startswith("p_") else c), how="inner")
        if side == "high":
            ev["confirmed"] = ev.nf_run_hi > ev.p_high_nf
            ev["held"] = ev.close_d > ev.p_high
        else:
            ev["confirmed"] = ev.nf_run_lo < ev.p_low_nf
            ev["held"] = ev.close_d < ev.p_low
        ev = ev.reset_index()
        out[side] = {
            "nifty_confirmed": by_period(ev[ev.confirmed], lambda v: prop(v.held)),
            "nifty_not_yet": by_period(ev[~ev.confirmed], lambda v: prop(v.held)),
            "share_not_yet": prop(~ev.confirmed),
        }
    x2 = d.merge(nd[["ret"]].rename(columns={"ret": "nf_ret"}).reset_index(), on="day")
    out["corr"] = float(x2[["ret", "nf_ret"]].corr().iloc[0, 1])
    out["beta"] = float(np.polyfit(x2.nf_ret, x2.ret, 1)[0])
    return out


COST = 0.02  # % round trip (slippage + charges), about 12 pts at 59k
EXIT_BAR = 71  # close of the 15:10 bar = 15:15
LAST_ENTRY = 51  # no new entries from 13:30


def run_trade(g: pd.DataFrame, j0: int, side: int, entry: float, stop: float, target: float | None) -> float:
    """Walk bars from j0 (first bar after entry). Stop is checked before target in the same bar."""
    hi, lo, cl, br = g.high.to_numpy(), g.low.to_numpy(), g.close.to_numpy(), g.bar.to_numpy()
    for j in range(j0, len(hi)):
        if br[j] > EXIT_BAR:
            break
        if (side > 0 and lo[j] <= stop) or (side < 0 and hi[j] >= stop):
            return (stop - entry) * side
        if target is not None and ((side > 0 and hi[j] >= target) or (side < 0 and lo[j] <= target)):
            return (target - entry) * side
        if br[j] == EXIT_BAR:
            return (cl[j] - entry) * side
    return (cl[min(j, len(cl) - 1)] - entry) * side


def summarise(tr: pd.DataFrame) -> dict[str, Any]:
    def f(v: pd.DataFrame) -> dict[str, Any]:
        if v.empty:
            return {"n": 0}
        r = v.pct - COST
        win, loss = r[r > 0].sum(), -r[r < 0].sum()
        return {
            "n": len(v),
            "win": float((r > 0).mean()),
            "avg_pts": pts(float(r.mean())),
            "total_pts": pts(float(r.sum())),
            "pf": float(win / loss) if loss else math.inf,
            "t": float(r.mean() / (r.std() / math.sqrt(len(r)))) if len(r) > 2 else math.nan,
            "avg_risk_pts": pts(float(v.risk.mean())),
        }

    return by_period(tr, f)


def study_setups(d: pd.DataFrame, b: pd.DataFrame) -> dict[str, Any]:
    dd = d.set_index("day")
    groups = {k: g.reset_index(drop=True) for k, g in b.groupby("day")}
    days = list(dd.index)
    A, A2, B, C = [], [], [], []
    for i, day in enumerate(days):
        r, g = dd.loc[day], groups[day]
        if len(g) < 72:
            continue
        # A. gap fade: gap >= 0.25%, first 15 min goes against the gap -> trade to yesterday's close
        if abs(r.gap) >= 0.25:
            side = -1 if r.gap > 0 else 1
            f15 = g.iloc[:3]
            against = (
                f15.close.iloc[-1] < f15.open.iloc[0] if side < 0 else f15.close.iloc[-1] > f15.open.iloc[0]
            )
            entry = float(f15.close.iloc[-1])
            if against and (entry - r.p_close) * -side > 0:
                stop = (r.or15_h * 1.0005) if side < 0 else (r.or15_l * 0.9995)
                pnl = run_trade(g, 3, side, entry, stop, float(r.p_close))
                A.append({"day": day, "pct": pnl / entry * 100, "risk": abs(entry - stop) / entry * 100})
                # same trade, stop beyond the usual hunt depth (80th percentile overshoot, ~0.17%)
                stop2 = (r.or15_h * 1.0017) if side < 0 else (r.or15_l * 0.9983)
                pnl2 = run_trade(g, 3, side, entry, stop2, float(r.p_close))
                A2.append({"day": day, "pct": pnl2 / entry * 100, "risk": abs(entry - stop2) / entry * 100})
        # B. inside day: next day, break in the direction of the inside day's close; stop at its middle
        if i + 1 < len(days):
            if r.high < r.p_high and r.low > r.p_low:
                nday = days[i + 1]
                ng = groups[nday]
                side = 1 if r.cpos >= 0.5 else -1
                lvl = float(r.high if side > 0 else r.low)
                stop = float((r.high + r.low) / 2)
                hi, lo, op, br = ng.high.to_numpy(), ng.low.to_numpy(), ng.open.to_numpy(), ng.bar.to_numpy()
                for j in range(len(hi)):
                    if br[j] >= LAST_ENTRY:
                        break
                    if (side > 0 and hi[j] >= lvl) or (side < 0 and lo[j] <= lvl):
                        entry = max(lvl, op[j]) if side > 0 else min(lvl, op[j])
                        if (side > 0 and lo[j] <= stop) or (side < 0 and hi[j] >= stop):
                            pnl = (stop - entry) * side
                        else:
                            pnl = run_trade(ng, j + 1, side, entry, stop, None)
                        B.append(
                            {"day": nday, "pct": pnl / entry * 100, "risk": abs(entry - stop) / entry * 100}
                        )
                        break
        # C. strong close fade: yesterday closed in its top 20% -> sell at 09:30 if price is above
        #    yesterday's close, stop above the day's high so far, exit 15:15
        if r.p_close and not pd.isna(r.p_high):
            pc = (r.p_close - r.p_low) / (r.p_high - r.p_low) if r.p_high > r.p_low else math.nan
            if pc >= 0.8 and g.close.iloc[2] > r.p_close:
                entry = float(g.close.iloc[2])
                stop = float(r.or15_h * 1.0005)
                pnl = run_trade(g, 3, -1, entry, stop, None)
                C.append({"day": day, "pct": pnl / entry * 100, "risk": abs(entry - stop) / entry * 100})
    return {
        "cost_pct": COST,
        "gap_fade": summarise(pd.DataFrame(A)),
        "gap_fade_wide": summarise(pd.DataFrame(A2)),
        "inside_break": summarise(pd.DataFrame(B)),
        "strong_close_fade": summarise(pd.DataFrame(C)),
    }


def main() -> None:
    s = load_settings()
    store = CandleStore(s.data_dir)
    b = load_bars(store, "BANKNIFTY")
    d = add_expiry(build_days(b))
    R: dict[str, Any] = {
        "meta": {
            "days": len(d),
            "first": str(d.day.min().date()),
            "last": str(d.day.max().date()),
            "is_days": int((d.day < SPLIT).sum()),
            "oos_days": int((d.day >= SPLIT).sum()),
            "bars": len(b),
            "ref": REF,
            "thr": THR,
            "median_range_pts": pts(float(d.rng.median())),
            "median_range_oos_pts": pts(float(d[d.day >= SPLIT].rng.median())),
        }
    }
    steps = [
        ("gaps", lambda: study_gaps(d, b)),
        ("extremes", lambda: study_extremes(d, b)),
        ("opening_range", lambda: study_opening_range(d, b)),
        ("levels", lambda: study_levels(d, b)),
        ("levels_015", lambda: study_levels(d, b, 0.15)),
        ("levels_040", lambda: study_levels(d, b, 0.40)),
        ("pdh", lambda: study_pdh(d)),
        ("close_next", lambda: study_close_next(d)),
        ("momentum", lambda: study_momentum(d)),
        ("variance", lambda: variance_ratio(b, d)),
        ("big_days", lambda: study_big_days(d)),
        ("compression", lambda: study_compression(d, b)),
        ("expiry", lambda: study_expiry(d, b)),
        ("weekday", lambda: study_weekday(d)),
        ("streaks", lambda: study_streaks(d)),
        ("lunch", lambda: study_lunch(d, b)),
        ("vix", lambda: study_vix(d, store)),
        ("nifty", lambda: study_nifty(d, b, store)),
        ("setups", lambda: study_setups(d, b)),
    ]
    for name, fn in steps:
        R[name] = fn()
        print("done", name, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(R, indent=1, default=float))
    print("wrote", OUT / "results.json")


if __name__ == "__main__":
    main()
