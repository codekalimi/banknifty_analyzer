"""Check Trader Lakshya's pre-market Bank Nifty analyses against what the market did.

Run:  uv run python research/lakshya/evaluate.py
Reads labels.csv (one row per analysis post, labelled by hand from the Telegram export)
and our 5-minute candles. Writes out/days.csv and out/results.json.

Only the analysis posts are used: no trade calls, no P&L posts.

How a post is scored:
- Each post gives a plan per opening type: B (look for buy setups), S (sell setups),
  - (no plan / stay away), . (not mentioned). big_gap_* overrides the plan for a big gap.
- The actual opening decides which plan applies: gap = open vs previous close.
  Flat = within FLAT %, big gap = at least BIG %.
- A B/S call is "right" if the day moved that way from the open to the close
  (and "clear" if the move was at least MOVE %). Also checked from 09:45 (after the
  first 30 minutes, when his setups are usually taken) and "which side hit X % first".
- Baselines on the same days: always buy, follow yesterday, follow the gap, and the
  app's rules engine (rules_v1, built from his lessons).
- Levels: support/resistance within LEVEL_WINDOW % of the previous close. Touch, hold and
  reversal rates are compared with the same distances placed on other days (shuffled).
"""

from __future__ import annotations

import json
import math
from datetime import date, time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from bna.config import load_settings
from bna.data.store import CandleStore

HERE = Path(__file__).parent
OUT = HERE / "out"
FLAT = 0.15  # % gap that still counts as a flat open
BIG = 0.75  # % gap that counts as a big gap
MOVE = 0.15  # % open->close move that counts as a clear direction
FIRST = 0.4  # % for the "which side first" test
TOL = 0.10  # % distance that counts as touching a level
REVERSE = 0.25  # % move away after a touch that counts as a reaction
LEVEL_WINDOW = 5.0  # % from previous close; further numbers are typos or far targets
SIGN = {"B": 1, "S": -1}


def wilson(k: int, n: int) -> list[float]:
    if n == 0:
        return [float("nan"), float("nan")]
    z, p = 1.96, k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(100 * (c - h), 1), round(100 * (c + h), 1)]


def rate(mask: pd.Series) -> dict[str, Any]:
    k, n = int(mask.sum()), int(mask.count())
    return {"pct": round(100 * k / n, 1) if n else None, "k": k, "n": n, "ci": wilson(k, n)}


def sessions(store: CandleStore) -> tuple[pd.DataFrame, dict[date, pd.DataFrame]]:
    b = store.read("BANKNIFTY", "5minute")
    b = b[b["ts"] >= pd.Timestamp("2025-09-01")].copy()
    b["day"] = b["ts"].dt.date
    bars = {d: g.reset_index(drop=True) for d, g in b.groupby("day")}
    rows = []
    for d, g in bars.items():
        at945 = g[g["ts"].dt.time <= time(9, 40)]
        rows.append(
            {
                "day": d,
                "open": g["open"].iloc[0],
                "high": g["high"].max(),
                "low": g["low"].min(),
                "close": g["close"].iloc[-1],
                "c945": at945["close"].iloc[-1] if len(at945) else np.nan,
                "bars": len(g),
            }
        )
    s = pd.DataFrame(rows).sort_values("day").reset_index(drop=True)
    s["prev_close"] = s["close"].shift(1)
    s["prev_change"] = s["close"].shift(1) - s["close"].shift(2)
    s["prev_day"] = s["day"].shift(1)
    return s, bars


def first_hit(g: pd.DataFrame, open_: float, side: int, pct: float) -> str:
    """Which way did price go `pct` % from the open first: 'right', 'wrong' or 'none'."""
    up, dn = open_ * (1 + pct / 100), open_ * (1 - pct / 100)
    for _, r in g.iterrows():
        hu, hd = r["high"] >= up, r["low"] <= dn
        if hu and hd:
            return "both"
        if hu:
            return "right" if side > 0 else "wrong"
        if hd:
            return "right" if side < 0 else "wrong"
    return "none"


def rules_engine_bias(days: list[date]) -> dict[date, str]:
    """The app's own rules plan (rules_v1) made at each previous close."""
    from bna.agent.rules_only import make_plan
    from bna.data.calendar import TradingCalendar
    from bna.data.marketview import CandleCache, MarketView
    from bna.engine.facts import build_facts
    from bna.engine.params import load_params

    s = load_settings()
    cache, cal, p = CandleCache(CandleStore(s.data_dir)), TradingCalendar.load(s.data_dir), load_params()
    out = {}
    for d in days:
        try:
            out[d] = make_plan(build_facts(MarketView(cache, d), cal, p), p).bias
        except ValueError:
            continue
    return out


def level_stats(df: pd.DataFrame, bars: dict[date, pd.DataFrame], shuffle: int = 0) -> dict[str, Any]:
    """Touch / hold / reaction rates for his levels (or the same distances on shuffled days)."""
    rng = np.random.default_rng(7)
    recs = []
    days = df.reset_index(drop=True)
    order = np.arange(len(days))
    for rep in range(max(shuffle, 1)):
        tgt = rng.permutation(order) if shuffle else order
        for i, row in days.iterrows():
            t = days.iloc[tgt[i]]  # day the levels are tested on
            g = bars[t["day"]]
            for kind in ("resistance", "support"):
                for lv in row[kind]:
                    rel = (lv - row["prev_close"]) / row["prev_close"]
                    x = t["prev_close"] * (1 + rel)
                    above = x > t["open"]
                    tol = x * TOL / 100
                    touched = (t["high"] >= x - tol) if above else (t["low"] <= x + tol)
                    held = touched and ((t["close"] < x) if above else (t["close"] > x))
                    react = False
                    if touched:
                        hit = g[(g["high"] >= x - tol)] if above else g[(g["low"] <= x + tol)]
                        after = g.loc[hit.index[0] :]
                        move = x * REVERSE / 100
                        react = bool(
                            (after["low"] <= x - move).any() if above else (after["high"] >= x + move).any()
                        )
                    recs.append(
                        {
                            "rep": rep,
                            "kind": kind,
                            "above": above,
                            "touched": touched,
                            "held": held,
                            "react": react,
                        }
                    )
    r = pd.DataFrame(recs)
    out: dict[str, Any] = {"levels": int(len(r) / max(shuffle, 1))}
    out["touch"] = round(100 * r["touched"].mean(), 1)
    t = r[r["touched"]]
    out["held_after_touch"] = round(100 * t["held"].mean(), 1)
    out["reacted_after_touch"] = round(100 * t["react"].mean(), 1)
    out["n_touched"] = int(len(t) / max(shuffle, 1))
    return out


STYLE = {
    "R1/R4 stop-loss hunting or traps": r"stop[- ]?loss|\bSLs?\b|trap",
    "R2 reasons about buyers and sellers": r"\bbuyers?\b|\bsellers?\b",
    "R1/R4 names a side to target": r"target(ing)? (the )?(existing |trapped |weak |late |these |those |current |retail )*(buyers|sellers)|(buyers|sellers)[^.]{0,30}(become|can be|could become) (the )?(immediate |primary |potential )?targets?",
    "R6 who is sitting in profit": r"(in|into|on) (decent |good |strong |big |clear )?profits?\b",
    "R9 round numbers / psychological levels": r"round number|psychological",
    "R14-R27 operator": r"operator",
    "R27/R31 holiday, weekend or news": r"holiday|weekend|news|budget|\bRBI\b|global|event",
    "R28 expiry": r"expiry",
    "R33-R35 gap fill": r"gap[- ]fill|fill (the|this) gap",
    "R52 second index (Nifty / Sensex)": r"(?<!bank )\bnifty\b(?! bank)|sensex",
    "Retail emotion (fear, confidence, panic)": r"fear|confiden|panic|greed",
    "Indicators (RSI, MACD, moving average)": r"\bRSI\b|MACD|moving average|\bEMA\b|VWAP",
}


def style_stats(lab: pd.DataFrame) -> dict[str, Any]:
    """How often the posts use each idea from the lessons (needs the local Telegram export)."""
    import html
    import re

    src = load_settings().data_dir / "trader_lakshya_telegram_msg" / "messages.html"
    out: dict[str, Any] = {
        "all_three_openings_planned_R49": rate((lab[["gap_up", "flat", "gap_down"]] != ".").all(axis=1)),
        "flat_open_no_plan_R37": rate(lab["flat"] == "-"),
    }
    if not src.exists():
        return out
    raw = src.read_text(encoding="utf-8")
    texts = [
        html.unescape(re.sub(r"<[^>]+>", " ", t))
        for t in re.findall(r'<div class="text">(.*?)</div>', raw, re.S)
    ]
    posts = [t for t in texts if "Analysis" in t.strip().split("\n")[0][:60]]
    out["posts_read"] = len(posts)
    for name, pat in STYLE.items():
        hit = pd.Series([bool(re.search(pat, t, re.I)) for t in posts])
        out[name] = rate(hit)
    return out


def shuffle_p(called: pd.DataFrame, reps: int = 5000) -> float:
    """Share of random re-orderings of his calls that do at least as well as the real ones."""
    rng = np.random.default_rng(11)
    sg = called["call"].map(SIGN).to_numpy()
    mv = np.sign(called["oc_pct"].to_numpy())
    real = (sg * mv > 0).sum()
    hits = [(rng.permutation(sg) * mv > 0).sum() >= real for _ in range(reps)]
    return round(float(np.mean(hits)), 3)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    s, bars = sessions(CandleStore(load_settings().data_dir))
    lab = pd.read_csv(HERE / "labels.csv", dtype=str, keep_default_na=False)
    lab["posted"] = pd.to_datetime(lab["posted"]).dt.date
    # session = first trading day on/after the post (all posts are before the close)
    days = s["day"].tolist()
    lab["day"] = [next((d for d in days if d >= p), None) for p in lab["posted"]]
    lab = lab[lab["day"].notna()]
    df = lab.merge(s, on="day", how="left")
    df = df[df["bars"] >= 70].copy()  # full sessions only (drops Muhurat / half days)
    df["after_open"] = df["time"] > "09:15"

    df["gap_pct"] = 100 * (df["open"] - df["prev_close"]) / df["prev_close"]
    df["opening"] = np.select([df["gap_pct"] > FLAT, df["gap_pct"] < -FLAT], ["gap_up", "gap_down"], "flat")
    big = df["gap_pct"].abs() >= BIG

    def plan(r: pd.Series) -> str:
        o = r["opening"]
        if o == "flat":
            return r["flat"]
        bigk = "big_gap_up" if o == "gap_up" else "big_gap_down"
        if big[r.name] and r[bigk] != ".":
            return r[bigk]
        return r[o]

    df["call"] = df.apply(plan, axis=1)
    for k in ("resistance", "support"):
        df[k] = [
            [float(x) for x in v.split() if abs(float(x) - pc) / pc * 100 <= LEVEL_WINDOW]
            for v, pc in zip(df[k], df["prev_close"], strict=True)
        ]

    oc = 100 * (df["close"] - df["open"]) / df["open"]
    from945 = 100 * (df["close"] - df["c945"]) / df["c945"]
    df["oc_pct"], df["from945_pct"] = oc.round(3), from945.round(3)
    eng = rules_engine_bias(list(df["prev_day"]))
    df["engine"] = [{"bullish": "B", "bearish": "S"}.get(eng.get(d, ""), "-") for d in df["prev_day"]]

    called = df[df["call"].isin(["B", "S"])].copy()
    sg = called["call"].map(SIGN)
    called["right_oc"] = (called["oc_pct"] * sg) > 0
    called["right_945"] = (called["from945_pct"] * sg) > 0
    clear = called["oc_pct"].abs() >= MOVE
    called["first"] = [
        first_hit(bars[d], o, SIGN[c], FIRST)
        for d, o, c in zip(called["day"], called["open"], called["call"], strict=True)
    ]
    called["signed_pts"] = (called["close"] - called["open"]) * sg

    res: dict[str, Any] = {
        "settings": {"flat_pct": FLAT, "big_pct": BIG, "move_pct": MOVE, "first_pct": FIRST, "tol_pct": TOL},
        "posts": len(lab),
        "scored_days": len(df),
        "posted_after_open": int(df["after_open"].sum()),
        "first_day": str(df["day"].min()),
        "last_day": str(df["day"].max()),
        "openings": df["opening"].value_counts().to_dict(),
        "call_mix": df["call"].value_counts().to_dict(),
    }
    res["direction"] = {
        "open_to_close": rate(called["right_oc"]),
        "open_to_close_clear_days": rate(called.loc[clear, "right_oc"]),
        "from_0945": rate(called["right_945"]),
        "first_to_x": {k: int(v) for k, v in called["first"].value_counts().items()},
        "first_to_x_right_share": rate(
            called.loc[called["first"].isin(["right", "wrong"]), "first"] == "right"
        ),
        "avg_signed_pts": round(float(called["signed_pts"].mean()), 1),
        "median_signed_pts": round(float(called["signed_pts"].median()), 1),
    }
    up = called["oc_pct"] > 0
    prev = np.sign(called["prev_change"])
    gapdir = np.sign(called["gap_pct"])
    eng_c = called[called["engine"].isin(["B", "S"])]
    res["baselines_same_days"] = {
        "always_buy": rate(up),
        "follow_yesterday": rate((called["oc_pct"] * prev) > 0),
        "follow_gap": rate((called.loc[gapdir != 0, "oc_pct"] * gapdir[gapdir != 0]) > 0),
        "fade_gap": rate((called.loc[gapdir != 0, "oc_pct"] * -gapdir[gapdir != 0]) > 0),
        "rules_engine": rate((eng_c["oc_pct"] * eng_c["engine"].map(SIGN)) > 0),
    }
    res["direction"]["shuffle_p_value"] = shuffle_p(called)
    mix_b = (called["call"] == "B").mean()
    res["direction"]["random_with_his_mix_pct"] = round(
        100 * (mix_b * up.mean() + (1 - mix_b) * (1 - up.mean())), 1
    )
    res["by_call"] = {c: rate(called.loc[called["call"] == c, "right_oc"]) for c in ("B", "S")}
    res["by_opening"] = {
        o: rate(called.loc[called["opening"] == o, "right_oc"]) for o in ("gap_up", "flat", "gap_down")
    }
    with_gap = ((called["opening"] == "gap_up") & (called["call"] == "B")) | (
        (called["opening"] == "gap_down") & (called["call"] == "S")
    )
    against_gap = ((called["opening"] == "gap_up") & (called["call"] == "S")) | (
        (called["opening"] == "gap_down") & (called["call"] == "B")
    )
    res["by_style"] = {
        "with_the_gap": rate(called.loc[with_gap, "right_oc"]),
        "against_the_gap": rate(called.loc[against_gap, "right_oc"]),
        "with_yesterday": rate(called.loc[(called["call"].map(SIGN) == prev), "right_oc"]),
        "against_yesterday": rate(called.loc[(called["call"].map(SIGN) == -prev), "right_oc"]),
    }
    per = pd.cut(
        pd.to_datetime(called["day"]),
        [
            pd.Timestamp("2025-01-01"),
            pd.Timestamp("2026-01-01"),
            pd.Timestamp("2026-04-01"),
            pd.Timestamp("2027-01-01"),
        ],
        labels=["Oct-Dec 2025", "Jan-Mar 2026", "May-Nov 2026"],
    )
    res["by_period"] = {str(p): rate(called.loc[per == p, "right_oc"]) for p in per.cat.categories}
    res["by_month"] = {
        str(m): rate(g["right_oc"])
        for m, g in called.groupby(pd.to_datetime(called["day"]).dt.to_period("M"))
    }
    agree = eng_c["engine"] == eng_c["call"]
    res["engine_agreement"] = rate(agree)
    res["when_engine_agrees"] = rate(eng_c.loc[agree, "right_oc"])
    res["when_engine_disagrees"] = rate(eng_c.loc[~agree, "right_oc"])
    aside = df[df["call"] == "-"]
    res["stand_aside"] = {
        "days": len(aside),
        "avg_abs_move_pct": round(float(aside["oc_pct"].abs().mean()), 3) if len(aside) else None,
        "avg_abs_move_pct_called_days": round(float(called["oc_pct"].abs().mean()), 3),
    }
    res["not_covered_days"] = int((df["call"] == ".").sum())
    res["levels"] = {
        "his": level_stats(df, bars),
        "same_distance_other_days": level_stats(df, bars, shuffle=200),
    }

    res["style"] = style_stats(lab)

    keep = [
        "idx",
        "posted",
        "time",
        "day",
        "prev_close",
        "open",
        "high",
        "low",
        "close",
        "gap_pct",
        "opening",
        "call",
        "engine",
        "oc_pct",
        "from945_pct",
        "resistance",
        "support",
    ]
    df[keep].to_csv(OUT / "days.csv", index=False)
    called[["day", "opening", "call", "oc_pct", "right_oc", "right_945", "first", "signed_pts"]].to_csv(
        OUT / "called.csv", index=False
    )
    (OUT / "results.json").write_text(json.dumps(res, indent=2, default=str))
    print(json.dumps(res, indent=2, default=str))


if __name__ == "__main__":
    main()
