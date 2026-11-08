"""Does end-of-day open interest say anything about the next BankNifty session?

Run:  uv run python research/oi_study/study.py
Needs: data/oi/BANKNIFTY (bna oi update --from 2016-01-01) and the Kite 5-minute candles.
Writes research/oi_study/FINDINGS.md and results/*.csv.

Questions (each compared with a fair baseline, so OI has to beat "any level at that distance"):
  A. Walls. Next day, when price reaches a strike, does it bounce or break? Strikes with the
     most call OI above (or put OI below) the close vs every other strike at the same distance.
  B. Futures build-up. Does today's build-up (long build-up, short covering, ...) say anything
     about tomorrow's direction or size?
  C. PCR. Does the put-call ratio (vs its own recent normal) lean the next day?
  D. Max pain. Does the price move toward max pain on the day (expiry day and others)?
"""

from __future__ import annotations

import sys
from datetime import date
from itertools import pairwise
from pathlib import Path

import numpy as np
import pandas as pd

from bna.config import load_settings
from bna.data.marketview import CandleCache
from bna.data.oi import OiStore
from bna.data.store import CandleStore
from bna.engine.oi_read import WINDOW_PCT, chain_of, history, option_expiry

HERE = Path(__file__).parent
OUT = HERE / "results"
BREAK_PCT = 0.25  # a level "breaks" when price trades 0.25% beyond it, "bounces" when 0.25% back
MAX_DIST_PCT = 3.0  # strikes up to 3% from the close are tested
ERAS = [
    (date(2016, 1, 1), date(2019, 12, 31)),
    (date(2020, 1, 1), date(2023, 12, 31)),
    (date(2024, 1, 1), date(2099, 1, 1)),
]


def era(d: date) -> str:
    for a, b in ERAS:
        if a <= d <= b:
            return f"{a.year}-{min(b.year, 2026)}"
    return "?"


def pm(x: pd.Series) -> str:
    """mean +- 2 standard errors, for a 0/1 or numeric series."""
    x = x.dropna().astype(float)
    if len(x) < 2:
        return "-"
    return f"{x.mean():.3f} ± {2 * x.std(ddof=1) / np.sqrt(len(x)):.3f}"


def pct(x: pd.Series) -> str:
    x = x.dropna().astype(float)
    if len(x) < 2:
        return "-"
    m, se = x.mean(), x.std(ddof=1) / np.sqrt(len(x))
    return f"{100 * m:.1f}% ± {200 * se:.1f}"


# ------------------------------------------------------------------ data


def load():
    s = load_settings()
    cache = CandleCache(CandleStore(s.data_dir))
    five = cache.frame("BANKNIFTY", "5minute")
    five = five.assign(d=five["ts"].dt.date)
    bars = {d: g.reset_index(drop=True) for d, g in five.groupby("d")}
    days = sorted(bars)
    daily = pd.DataFrame(
        {
            "open": [bars[d]["open"].iloc[0] for d in days],
            "high": [bars[d]["high"].max() for d in days],
            "low": [bars[d]["low"].min() for d in days],
            "close": [bars[d]["close"].iloc[-1] for d in days],
        },
        index=days,
    )
    store = OiStore(s.data_dir)
    oi_days = [d for d in store.days() if d in bars]
    hist = history(store, daily["close"], oi_days).set_index("day")
    nxt = dict(pairwise(days))
    return store, bars, daily, hist, nxt


# ------------------------------------------------------------------ A. walls


def first_cross(bars: pd.DataFrame, level: float, side: str, b: float) -> tuple[str, int | None]:
    """For a level above (side='above') or below the previous close: did the session reach it,
    and after that, which came first: a break (b beyond) or a bounce (b back)?"""
    hi, lo, op = bars["high"].to_numpy(), bars["low"].to_numpy(), float(bars["open"].iloc[0])
    if side == "above":
        if op >= level:
            return "gap_through", None
        touch = np.flatnonzero(hi >= level)
        if not len(touch):
            return "untouched", None
        t = touch[0]
        brk = np.flatnonzero(hi[t:] >= level + b)
        bnc = np.flatnonzero(lo[t + 1 :] <= level - b) + 1
    else:
        if op <= level:
            return "gap_through", None
        touch = np.flatnonzero(lo <= level)
        if not len(touch):
            return "untouched", None
        t = touch[0]
        brk = np.flatnonzero(lo[t:] <= level - b)
        bnc = np.flatnonzero(hi[t + 1 :] >= level + b) + 1
    fb = brk[0] if len(brk) else 10**9
    fn = bnc[0] if len(bnc) else 10**9
    if fb == fn == 10**9:
        return "undecided", int(t)
    return ("break" if fb <= fn else "bounce"), int(t)


def study_walls(store, bars, daily, nxt) -> pd.DataFrame:
    rows = []
    for d in store.days():
        n = nxt.get(d)
        if n is None or d not in daily.index:
            continue
        df = store.load(d)
        ex = option_expiry(df, d)
        if ex is None:
            continue
        close = float(daily.at[d, "close"])
        ch = chain_of(df, ex)
        ch = ch[(ch["strike"] - close).abs() <= close * WINDOW_PCT / 100]
        b = close * BREAK_PCT / 100
        for side, col in (("above", "call_oi"), ("below", "put_oi")):
            part = ch[ch["strike"] > close] if side == "above" else ch[ch["strike"] < close]
            part = part[part[col] > 0]
            if part.empty:
                continue
            rank = part[col].rank(ascending=False, method="first").astype(int)
            share = part[col] / part[col].sum()
            for (_, r), rk, sh in zip(part.iterrows(), rank, share, strict=True):
                dist = 100 * abs(r.strike - close) / close
                if dist > MAX_DIST_PCT:
                    continue
                res, _ = first_cross(bars[n], float(r.strike), side, b)
                rows.append(
                    {
                        "day": d,
                        "era": era(d),
                        "side": side,
                        "strike": r.strike,
                        "dist_pct": dist,
                        "rank": rk,
                        "share": sh,
                        "round": "1000"
                        if r.strike % 1000 == 0
                        else "500"
                        if r.strike % 500 == 0
                        else "other",
                        "result": res,
                        "dte": (ex - d).days,
                    }
                )
    return pd.DataFrame(rows)


def walls_report(w: pd.DataFrame) -> list[str]:
    w = w.copy()
    w["group"] = np.where(w["rank"] == 1, "1 wall", np.where(w["rank"] <= 3, "2 rank 2-3", "3 others"))
    w["dist"] = pd.cut(w["dist_pct"], [0, 1, 2, 3], labels=["0-1%", "1-2%", "2-3%"])
    dec = w[w["result"].isin(["break", "bounce"])].assign(bounce=lambda x: x["result"] == "bounce")
    reached = w[w["result"] != "gap_through"].assign(reach=lambda x: x["result"] != "untouched")
    out = [
        "## A. Walls: does the strike with the most OI stop the next day's move?",
        "",
        f"Every strike within {MAX_DIST_PCT:.0f}% of the close, next session. **Bounce rate** = of the times price "
        f"reached the strike and then moved {BREAK_PCT}% either way, how often it came back (bounce) before going "
        "through (break). The wall is compared with other strikes **at the same distance**, so OI has to beat "
        "a plain level. Above = call OI (resistance), below = put OI (support).",
        "",
        "| Side | Distance | Wall: bounce rate (n) | Rank 2-3 | Others | Wall reached | Others reached |",
        "|---|---|---|---|---|---|---|",
    ]
    for side in ("above", "below"):
        for dist in ["0-1%", "1-2%", "2-3%"]:
            cell = []
            for g in ("1 wall", "2 rank 2-3", "3 others"):
                x = dec[(dec["side"] == side) & (dec["dist"] == dist) & (dec["group"] == g)]["bounce"]
                cell.append(f"{pct(x)} ({len(x)})")
            rr = [
                pct(
                    reached[(reached["side"] == side) & (reached["dist"] == dist) & (reached["group"] == g)][
                        "reach"
                    ]
                )
                for g in ("1 wall", "3 others")
            ]
            out.append(f"| {side} | {dist} | {cell[0]} | {cell[1]} | {cell[2]} | {rr[0]} | {rr[1]} |")
    out += [
        "",
        "Round numbers vs OI (bounce rate, all distances up to 2%, both sides):",
        "",
        "| Strike | Wall | Not wall |",
        "|---|---|---|",
    ]
    near = dec[dec["dist_pct"] <= 2]
    for rd in ("1000", "500", "other"):
        a = near[(near["round"] == rd) & (near["group"] == "1 wall")]["bounce"]
        b = near[(near["round"] == rd) & (near["group"] != "1 wall")]["bounce"]
        out.append(f"| multiple of {rd} | {pct(a)} ({len(a)}) | {pct(b)} ({len(b)}) |")
    out += [
        "",
        "By era (bounce rate within 2%, wall vs others):",
        "",
        "| Era | Wall | Others |",
        "|---|---|---|",
    ]
    for e in sorted(near["era"].unique()):
        a = near[(near["era"] == e) & (near["group"] == "1 wall")]["bounce"]
        b = near[(near["era"] == e) & (near["group"] == "3 others")]["bounce"]
        out.append(f"| {e} | {pct(a)} ({len(a)}) | {pct(b)} ({len(b)}) |")
    return out


# ------------------------------------------------------------------ B, C, D: next-day reads


def next_day_frame(hist: pd.DataFrame, daily: pd.DataFrame, nxt: dict) -> pd.DataFrame:
    rng = daily["high"] - daily["low"]
    norm = rng.rolling(20).median().shift(1)  # normal range before each day
    rows = []
    for d, r in hist.iterrows():
        n = nxt.get(d)
        if n is None or n not in daily.index:
            continue
        c, nx = daily.loc[d], daily.loc[n]
        rows.append(
            {
                **r.to_dict(),
                "day": d,
                "era": era(d),
                "next_ret": 100 * (nx["close"] / c["close"] - 1),
                "next_up": nx["close"] > c["close"],
                "next_gap": 100 * (nx["open"] / c["close"] - 1),
                "next_intraday": 100 * (nx["close"] / nx["open"] - 1),
                "next_range_x": (nx["high"] - nx["low"]) / norm.get(d, np.nan) if norm.get(d) else np.nan,
                "next_open": nx["open"],
                "next_close": nx["close"],
                "next_is_expiry": n == r["expiry"],
            }
        )
    return pd.DataFrame(rows)


def buildup_report(f: pd.DataFrame) -> list[str]:
    out = [
        "## B. Futures build-up: does it say anything about the next day?",
        "",
        "Build-up from the index change and the change in futures OI (all months). Neutral = price under "
        "0.5% or OI under 2%. Next-day return is close to close; range is vs the 20-day normal.",
        "",
        "| Build-up today | Days | Next day up | Next-day return % | Next-day range (x normal) |",
        "|---|---|---|---|---|",
    ]
    for k in ["long_build", "short_cover", "short_build", "long_unwind", "neutral"]:
        x = f[f["build_up"] == k]
        out.append(
            f"| {k} | {len(x)} | {pct(x['next_up'])} | {pm(x['next_ret'])} | {pm(x['next_range_x'])} |"
        )
    out.append(
        f"| all days | {len(f)} | {pct(f['next_up'])} | {pm(f['next_ret'])} | {pm(f['next_range_x'])} |"
    )
    out += [
        "",
        "Same, split by era (next day up):",
        "",
        "| Build-up | " + " | ".join(sorted(f["era"].unique())) + " |",
    ]
    out.append("|---|" + "---|" * f["era"].nunique())
    for k in ["long_build", "short_cover", "short_build", "long_unwind"]:
        cells = [
            f"{pct(f[(f['build_up'] == k) & (f['era'] == e)]['next_up'])}" for e in sorted(f["era"].unique())
        ]
        out.append(f"| {k} | " + " | ".join(cells) + " |")
    return out


def pcr_report(f: pd.DataFrame) -> list[str]:
    f = f.sort_values("day").copy()
    mu, sd = f["pcr"].rolling(60).mean().shift(1), f["pcr"].rolling(60).std().shift(1)
    f["pcr_z"] = (f["pcr"] - mu) / sd
    f = f.dropna(subset=["pcr_z"])
    f["q"] = pd.qcut(f["pcr_z"], 5, labels=["1 lowest", "2", "3", "4", "5 highest"])
    out = [
        "## C. PCR: does the put-call ratio lean the next day?",
        "",
        "PCR of the nearest expiry, compared with its own last 60 days (z-score), in five equal groups.",
        "",
        "| PCR vs normal | Days | Next day up | Next-day return % |",
        "|---|---|---|---|",
    ]
    for q in f["q"].cat.categories:
        x = f[f["q"] == q]
        out.append(f"| {q} | {len(x)} | {pct(x['next_up'])} | {pm(x['next_ret'])} |")
    # The top group follows up days (puts get written into rallies), so check it within today's direction.
    f["top"] = f["q"] == "5 highest"
    f["today"] = pd.cut(f["price_pct"], [-99, -0.5, 0.5, 99], labels=["down 0.5%+", "flat", "up 0.5%+"])
    out += [
        "",
        f"Check: is it just 'up days follow up days'? High PCR = top group (z ≥ {f['pcr_z'].quantile(0.8):.2f}). "
        "Split by today's move and by era:",
        "",
        "| Today | Era | High PCR: next day up | return % | Other PCR: next day up | return % |",
        "|---|---|---|---|---|---|",
    ]
    for today in ("up 0.5%+", "flat"):
        for e in ["all", *sorted(f["era"].unique())]:
            g = f[(f["today"] == today) & ((f["era"] == e) if e != "all" else True)]
            a, b = g[g["top"]], g[~g["top"]]
            out.append(
                f"| {today} | {e} | {pct(a['next_up'])} ({len(a)}) | {pm(a['next_ret'])} | "
                f"{pct(b['next_up'])} ({len(b)}) | {pm(b['next_ret'])} |"
            )
    return out


def maxpain_report(f: pd.DataFrame) -> list[str]:
    f = f.dropna(subset=["max_pain"]).copy()
    dist = f["max_pain"] - f["next_open"]
    move = f["next_close"] - f["next_open"]
    f["toward"] = np.where(dist.abs() < 1, np.nan, np.sign(move) == np.sign(dist))
    f["far"] = (dist.abs() / f["next_open"] * 100) >= 0.5
    out = [
        "## D. Max pain: does price move toward it during the next session?",
        "",
        "Toward = from the next day's open to its close, price moved in the direction of max pain (a coin "
        "flip would be 50%).",
        "",
        "| Next session | Days | Moved toward max pain | Of which max pain was 0.5%+ away |",
        "|---|---|---|---|",
    ]
    for name, x in (("expiry day", f[f["next_is_expiry"]]), ("other days", f[~f["next_is_expiry"]])):
        out.append(
            f"| {name} | {len(x)} | {pct(x['toward'])} | {pct(x[x['far']]['toward'])} ({int(x['far'].sum())}) |"
        )
    return out


VERDICT = [
    "## Verdict (run of 8 Nov 2026, data to 6 Nov 2026)",
    "",
    "1. **Walls are not better support or resistance.** When price reached the strike with the most call OI "
    "(or put OI), it bounced 42% of the time, against 48-49% for ordinary strikes at the same distance. "
    "If anything walls break a little more often, and round numbers do no better. "
    "Reading: a wall is a pool of positions, and once price gets there the writers' exits add fuel "
    "(the stop-pool idea), so do not treat a wall as a place where price must turn.",
    "2. **Futures build-up adds nothing beyond the price move.** Next-day direction is a coin flip for "
    "all four build-ups. Down days (short build-up, long unwinding) are followed by bigger days, but that is "
    "the down move itself, not the OI: short build-up and long unwinding give the same next day.",
    "3. **PCR is the one lead.** When PCR is well above its own 60-day normal *on an up day*, the next day "
    "was up about 60% of the time (other up days: 52%), average +0.25% (others: about 0). It held in each era, "
    "including 2024-26, but it is a lean, not a signal: 4 days in 10 still went the other way.",
    "4. **Max pain does not pull the price**, on expiry day or any other day (53-54%, a coin flip).",
    "",
    "So: show OI as context (who is positioned where), use high PCR on an up day as a small lean for the next "
    "day, and do not base entries on walls or max pain.",
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    store, bars, daily, hist, nxt = load()
    if hist.empty:
        sys.exit("No OI data. Run: bna oi update --from 2016-01-01")
    print(f"OI days: {len(hist)} ({hist.index.min()} to {hist.index.max()})")
    w = study_walls(store, bars, daily, nxt)
    w.to_csv(OUT / "walls.csv", index=False)
    f = next_day_frame(hist, daily, nxt)
    f.to_csv(OUT / "next_day.csv", index=False)
    lines = [
        "# Open interest study: BankNifty, end of day",
        "",
        f"Data: NSE F&O bhavcopy, {len(hist)} sessions from {hist.index.min()} to {hist.index.max()}; "
        "next-session moves from Kite 5-minute candles. Numbers are shown as value ± about two standard "
        "errors: when two ranges overlap a lot, the difference is probably noise.",
        "",
        *VERDICT,
        "",
        *walls_report(w),
        "",
        *buildup_report(f),
        "",
        *pcr_report(f),
        "",
        *maxpain_report(f),
        "",
    ]
    (HERE / "FINDINGS.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
