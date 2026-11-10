"""Test the user's stop-loss hunting views on Bank Nifty (5-minute data, 2015 onwards).

Run:  uv run python research/sl_hunt/evaluate.py
Writes out/results.json and prints the tables used in docs/results/2026-11-10_sl_hunt.md.

Everything is read from the last week of daily candles (LOOK = 5 days), as in the views:
  - buyers' stop losses sit below the week's low, sellers' above the week's high
  - "in profit": the week's average close is the crowd's average entry. Close above it ->
    buyers in profit (hard to hunt), sellers in loss (easy to hunt). Mirror below.
  - the operator sits at the open of the week's biggest daily candle, on that candle's side.

Rules (V = the user's view number):
  H1 (V2-V4) the side in loss gets hunted: its stop level is taken before the other side's.
  H2 (V1)    the market goes the operator's way while his level holds.
  H3 (V5)    bait and net: a day pokes above the week's high (buyers shown profit), then closes
             back inside; the market then takes the week's low. Mirror.
  H4 (V6)    obvious move -> big gap: after a one-way, close-at-the-extreme day, the next gap
             in that direction keeps going and doesn't fill.
  H5 (V7)    shake-out trade: price takes out yesterday's low (or high) in the morning,
             then closes back across it; trade the real move the other way.
"""

from __future__ import annotations

import json
from datetime import date, time
from pathlib import Path

import numpy as np
import pandas as pd

from bna.config import load_settings
from bna.data.store import CandleStore

HERE = Path(__file__).parent
OUT = HERE / "out"
LOOK = 5  # trading days = "last week of daily candles"
HORIZON = 3  # days allowed for a stop level to be taken
GAP_BIG = 0.5  # % gap for H4
SLIP = 3.0  # points per side at 50,000, scaled with price
RECENT = date(2026, 7, 10)  # "the last 4 months"
SPLIT = date(2023, 1, 1)


# ---------------------------------------------------------------- data
def load() -> tuple[pd.DataFrame, list[pd.DataFrame]]:
    b = CandleStore(load_settings().data_dir).read("BANKNIFTY", "5minute")
    b["day"] = b["ts"].dt.date
    bars, rows = [], []
    for d, g in b.groupby("day"):
        if len(g) < 60:  # skip short / special sessions
            continue
        g = g.reset_index(drop=True)
        bars.append(g)
        rows.append(
            {
                "day": d,
                "open": g["open"].iloc[0],
                "high": g["high"].max(),
                "low": g["low"].min(),
                "close": g["close"].iloc[-1],
            }
        )
    s = pd.DataFrame(rows)
    s["prev_close"] = s["close"].shift(1)
    s["chg"] = s["close"] - s["prev_close"]
    s["range"] = s["high"] - s["low"]
    s["close_pos"] = (s["close"] - s["low"]) / s["range"].replace(0, np.nan)
    w = s.rolling(LOOK, min_periods=LOOK)
    s["wk_high"], s["wk_low"], s["wk_avg"] = w["high"].max(), w["low"].min(), w["close"].mean()
    body = (s["close"] - s["open"]).abs()
    idx = body.rolling(LOOK, min_periods=LOOK).apply(lambda x: int(np.argmax(x)), raw=True)
    op_side, op_level = [np.nan] * len(s), [np.nan] * len(s)
    for i, k in enumerate(idx):
        if np.isnan(k):
            continue
        j = i - (LOOK - 1) + int(k)
        op_side[i] = np.sign(s["close"].iloc[j] - s["open"].iloc[j])
        op_level[i] = s["open"].iloc[j]
    s["op_side"], s["op_level"] = op_side, op_level
    s["period"] = np.where(s["day"] < SPLIT, "2015-22", "2023-26")
    s["recent"] = s["day"] >= RECENT
    return s, bars


def first_taken(bars: list[pd.DataFrame], i: int, up: float, dn: float) -> str:
    """Which level is traded through first in the next HORIZON days: 'up', 'down', 'both', 'none'."""
    for g in bars[i + 1 : i + 1 + HORIZON]:
        hu, hd = g["high"].to_numpy() >= up, g["low"].to_numpy() <= dn
        a = int(np.argmax(hu)) if hu.any() else 10**6
        b = int(np.argmax(hd)) if hd.any() else 10**6
        if a == b == 10**6:
            continue
        return "both" if a == b else "up" if a < b else "down"
    return "none"


def pct(x: pd.Series) -> dict:
    x = x.dropna()
    return {"pct": round(100 * float(x.mean()), 1) if len(x) else None, "n": len(x)}


def split(df: pd.DataFrame, col: str) -> dict:
    return {
        "2015-22": pct(df.loc[df["period"] == "2015-22", col]),
        "2023-26": pct(df.loc[df["period"] == "2023-26", col]),
        "last 4 months": pct(df.loc[df["recent"], col]),
    }


# ---------------------------------------------------------------- H1, H2, H3, H4
def hunts(s: pd.DataFrame, bars: list[pd.DataFrame]) -> pd.DataFrame:
    s = s.copy()
    s["taken"] = [
        first_taken(bars, i, r.wk_high, r.wk_low) if i + 1 < len(s) and not np.isnan(r.wk_high) else None
        for i, r in enumerate(s.itertuples())
    ]
    s["buyers_profit"] = s["close"] > s["wk_avg"]
    s["loss_side"] = np.where(s["buyers_profit"], "up", "down")  # sellers in loss -> SLs above
    s["dist_up"] = (s["wk_high"] - s["close"]) / s["close"]
    s["dist_dn"] = (s["close"] - s["wk_low"]) / s["close"]
    s["near_side"] = np.where(s["dist_up"] < s["dist_dn"], "up", "down")
    s["next_oc"] = np.sign(s["close"].shift(-1) - s["open"].shift(-1))
    s["next_gap"] = (s["open"].shift(-1) - s["close"]) / s["close"] * 100
    s["next_filled"] = np.where(
        s["next_gap"] > 0, s["low"].shift(-1) <= s["close"], s["high"].shift(-1) >= s["close"]
    )
    return s


def h1(s: pd.DataFrame) -> dict:
    d = s[s["taken"].isin(["up", "down"])].copy()
    d["loss_hit"] = d["taken"] == d["loss_side"]
    d["near_hit"] = d["taken"] == d["near_side"]
    # Fair test: is the loss side hit more often than its distance alone explains?
    d["rel"] = np.where(d["loss_side"] == "up", d["dist_up"], d["dist_dn"]) / (d["dist_up"] + d["dist_dn"])
    d["bin"] = pd.cut(d["rel"], [0, 0.2, 0.4, 0.6, 0.8, 1.0], include_lowest=True)
    up_rel = d["dist_up"] / (d["dist_up"] + d["dist_dn"])
    d["up_bin"] = pd.cut(up_rel, [0, 0.2, 0.4, 0.6, 0.8, 1.0], include_lowest=True)
    d["up_hit"] = d["taken"] == "up"
    by_dist = {}
    for b, g in d.groupby("up_bin", observed=True):
        by_dist[str(b)] = {
            "sellers_in_loss": pct(g.loc[g["loss_side"] == "up", "up_hit"]),
            "sellers_in_profit": pct(g.loc[g["loss_side"] == "down", "up_hit"]),
        }
    return {
        "loss_side_taken_first": split(d, "loss_hit"),
        "nearer_side_taken_first": split(d, "near_hit"),
        "up_level_taken_first_by_distance": by_dist,
        "neither_taken_in_3_days": pct(s["taken"] == "none"),
    }


def _matched_diff(d: pd.DataFrame, col: str) -> float:
    """Extra % of 'up level taken first' when `col` is true, at the same distance to both levels."""
    num = den = 0.0
    for _, g in d.groupby("bin10", observed=True):
        a, c = g[g[col]], g[~g[col]]
        if len(a) >= 5 and len(c) >= 5:
            w = 1 / (1 / len(a) + 1 / len(c))
            num += w * (a["up_hit"].mean() - c["up_hit"].mean())
            den += w
    return 100 * num / den if den else float("nan")


def h1_matched(s: pd.DataFrame, reps: int = 500) -> dict:
    """The fair version of H1: same distance to both levels, does 'sellers in loss' still matter?"""
    d = s[s["taken"].isin(["up", "down"])].copy()
    d["up_hit"] = d["taken"] == "up"
    d["sellers_loss"] = d["loss_side"] == "up"
    d["bin10"] = pd.cut(
        d["dist_up"] / (d["dist_up"] + d["dist_dn"]), np.linspace(0, 1, 11), include_lowest=True
    )
    real = _matched_diff(d, "sellers_loss")
    rng, x, null = np.random.default_rng(0), d.copy(), []
    for _ in range(reps):
        x["sellers_loss"] = x.groupby("bin10", observed=True)["sellers_loss"].transform(
            lambda v: rng.permutation(v.to_numpy())
        )
        null.append(_matched_diff(x, "sellers_loss"))
    return {
        "extra_pct_points_all_years": round(real, 1),
        "extra_2015_22": round(_matched_diff(d[d["period"] == "2015-22"], "sellers_loss"), 1),
        "extra_2023_26": round(_matched_diff(d[d["period"] == "2023-26"], "sellers_loss"), 1),
        "shuffle_p": round(float(np.mean(np.abs(null) >= abs(real))), 3),
    }


def h2(s: pd.DataFrame) -> dict:
    d = s.dropna(subset=["op_side", "next_oc"]).copy()
    d = d[d["next_oc"] != 0]
    holds = np.sign(d["close"] - d["op_level"]) == d["op_side"]
    d["op_right"] = d["next_oc"] == d["op_side"]
    d["op_taken"] = d["taken"] == np.where(d["op_side"] > 0, "up", "down")
    return {
        "next_day_goes_operator_way_level_holds": split(d[holds], "op_right"),
        "next_day_goes_operator_way_level_broken": split(d[~holds], "op_right"),
        "operator_side_stop_level_taken_first_level_holds": split(
            d[holds & d["taken"].isin(["up", "down"])], "op_taken"
        ),
    }


def h3(s: pd.DataFrame) -> dict:
    prev_hi, prev_lo = s["wk_high"].shift(1), s["wk_low"].shift(1)
    bait_up = (s["high"] > prev_hi) & (s["close"] < prev_hi)  # buyers shown a breakout, then trapped
    bait_dn = (s["low"] < prev_lo) & (s["close"] > prev_lo)
    d = s.copy()
    d["side"] = np.where(bait_up & ~bait_dn, -1, np.where(bait_dn & ~bait_up, 1, 0))
    t = d[d["side"] != 0].copy()
    t["next_right"] = (t["next_oc"] == t["side"]).where(t["next_oc"] != 0)
    t["net_taken"] = (t["taken"] == np.where(t["side"] > 0, "up", "down")).where(
        t["taken"].isin(["up", "down"])
    )
    clean = d[(d["high"] > prev_hi) & (d["close"] > prev_hi)].copy()  # real breakout, closed above
    clean["next_up"] = (clean["next_oc"] > 0).where(clean["next_oc"] != 0)
    return {
        "days": len(t),
        "next_day_goes_against_the_bait": split(t, "next_right"),
        "other_side_of_week_taken_first": split(t, "net_taken"),
        "compare_clean_breakout_next_day_up": split(clean, "next_up"),
    }


def h4(s: pd.DataFrame) -> dict:
    d = s.copy()
    one_way_up = (d["chg"] > 0) & (d["chg"].shift(1) > 0) & (d["close_pos"] >= 0.8)
    one_way_dn = (d["chg"] < 0) & (d["chg"].shift(1) < 0) & (d["close_pos"] <= 0.2)
    with_up = one_way_up & (d["next_gap"] >= GAP_BIG)
    with_dn = one_way_dn & (d["next_gap"] <= -GAP_BIG)
    other = (d["next_gap"].abs() >= GAP_BIG) & ~(with_up | with_dn)
    d["cont"] = (np.sign(d["next_oc"]) == np.sign(d["next_gap"])).where(d["next_oc"] != 0)
    d["filled"] = d["next_filled"].astype(float)
    g, o = d[with_up | with_dn], d[other]
    return {
        "obvious_gaps": len(g),
        "obvious_gap_filled_same_day": split(g, "filled"),
        "other_big_gaps_filled_same_day": split(o, "filled"),
        "obvious_gap_keeps_going_open_to_close": split(g, "cont"),
        "other_big_gaps_keep_going_open_to_close": split(o, "cont"),
    }


# ---------------------------------------------------------------- H5 trade
def shakeout_trades(s: pd.DataFrame, bars: list[pd.DataFrame]) -> pd.DataFrame:
    """Morning sweep of yesterday's low/high, then a 5-min close back across it.

    Buy (after a low sweep) at that close; stop 0.05% under the sweep low; target 2R or
    yesterday's high (whichever is nearer, at least 1R); exit 15:15. No entry after 12:00.
    The sweep must be 0.05-0.6% deep and the reclaim within 9 bars (45 min).
    """
    rows = []
    for i in range(LOOK, len(s)):
        g, pr = bars[i], s.iloc[i - 1]
        k = pr["close"] / 50000
        slip = SLIP * k
        h, lo, c, o = (g[x].to_numpy(float) for x in ("high", "low", "close", "open"))
        tm = [t.time() for t in g["ts"]]
        for side, level, far in ((1, pr["low"], pr["high"]), (-1, pr["high"], pr["low"])):
            if (side > 0 and o[0] < level) or (side < 0 and o[0] > level):
                continue  # gapped beyond: not a shake-out but a gap
            sweep_i = next(
                (
                    j
                    for j in range(len(g))
                    if tm[j] <= time(12, 0) and (lo[j] < level if side > 0 else h[j] > level)
                ),
                None,
            )
            if sweep_i is None:
                continue
            ext, entry_i = (lo[sweep_i] if side > 0 else h[sweep_i]), None
            for j in range(sweep_i, min(sweep_i + 9, len(g))):
                ext = min(ext, lo[j]) if side > 0 else max(ext, h[j])
                if tm[j] > time(12, 0):
                    break
                if (side > 0 and c[j] > level) or (side < 0 and c[j] < level):
                    entry_i = j
                    break
            depth = abs(level - ext) / level * 100
            if entry_i is None or not (0.05 <= depth <= 0.6):
                continue
            entry = c[entry_i]
            stop = ext * (1 - 0.0005) if side > 0 else ext * (1 + 0.0005)
            risk = abs(entry - stop)
            tgt_far = abs(far - entry) if (far - entry) * side > 0 else 0
            reward = min(2 * risk, tgt_far) if tgt_far >= risk else 2 * risk
            target = entry + side * reward
            fill = entry + side * slip
            exit_px, outcome = None, "time"
            for j in range(entry_i + 1, len(g)):
                if (side > 0 and lo[j] <= stop) or (side < 0 and h[j] >= stop):
                    exit_px, outcome = (min(stop, o[j]) if side > 0 else max(stop, o[j])), "stop"
                    break
                if (side > 0 and h[j] >= target) or (side < 0 and lo[j] <= target):
                    exit_px, outcome = (max(target, o[j]) if side > 0 else min(target, o[j])), "target"
                    break
                if tm[j] >= time(15, 15):
                    exit_px = c[j]
                    break
            if exit_px is None:
                exit_px = c[-1]
            pts = side * (exit_px - side * slip - fill)
            r = s.iloc[i - 1]
            rows.append(
                {
                    "day": s.iloc[i]["day"],
                    "side": side,
                    "outcome": outcome,
                    "pts": pts,
                    "pts_50k": pts / k,
                    "r": pts / risk,
                    "depth_pct": depth,
                    "entry_time": g["ts"].iloc[entry_i],
                    # context from the close before (the views)
                    # a buy hunts the sellers above: views say that's easy when sellers are in loss
                    "loss_side_agrees": (side > 0) == (r["close"] > r["wk_avg"]),
                    "operator_agrees": side == r["op_side"],
                    "operator_level_holds": np.sign(r["close"] - r["op_level"]) == r["op_side"],
                }
            )
    t = pd.DataFrame(rows)
    t["period"] = np.where(t["day"] < SPLIT, "2015-22", "2023-26")
    t["recent"] = t["day"] >= RECENT
    return t


def trade_stats(t: pd.DataFrame) -> dict:
    def one(x: pd.DataFrame) -> dict:
        if not len(x):
            return {"trades": 0}
        win, loss = x.loc[x["pts"] > 0, "pts"].sum(), -x.loc[x["pts"] < 0, "pts"].sum()
        return {
            "trades": len(x),
            "win": round(100 * float((x["pts"] > 0).mean()), 1),
            "avg_r": round(float(x["r"].mean()), 3),
            "avg_pts_50k": round(float(x["pts_50k"].mean()), 1),
            "pf": round(float(win / loss), 2) if loss else None,
        }

    return {
        "2015-22": one(t[t["period"] == "2015-22"]),
        "2023-26": one(t[t["period"] == "2023-26"]),
        "last 4 months": one(t[t["recent"]]),
    }


def main() -> None:
    s, bars = load()
    s = hunts(s, bars)
    t = shakeout_trades(s, bars)
    both = t["loss_side_agrees"] & t["operator_agrees"] & t["operator_level_holds"]
    res = {
        "settings": {"look_days": LOOK, "horizon_days": HORIZON, "recent_from": str(RECENT)},
        "H1_loss_side_hunted": h1(s),
        "H1_same_distance": h1_matched(s),
        "H2_operator": h2(s),
        "H3_bait_and_net": h3(s),
        "H4_obvious_gap": h4(s),
        "H5_shakeout": {
            "all": trade_stats(t),
            "buy_shakeouts": trade_stats(t[t["side"] > 0]),
            "sell_shakeouts": trade_stats(t[t["side"] < 0]),
            "loss_side_agrees": trade_stats(t[t["loss_side_agrees"]]),
            "loss_side_disagrees": trade_stats(t[~t["loss_side_agrees"]]),
            "operator_agrees_level_holds": trade_stats(t[t["operator_agrees"] & t["operator_level_holds"]]),
            "operator_against": trade_stats(t[~t["operator_agrees"]]),
            "all_views_agree": trade_stats(t[both]),
            "by_year_avg_r": {
                int(k): round(float(v), 3)
                for k, v in t.groupby(pd.to_datetime(t["day"]).dt.year)["r"].mean().items()
            },
            "by_year_avg_r_all_views": {
                int(k): round(float(v), 3)
                for k, v in t[both].groupby(pd.to_datetime(t[both]["day"]).dt.year)["r"].mean().items()
            },
        },
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    t.to_csv(OUT / "shakeout_trades.csv", index=False)
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
