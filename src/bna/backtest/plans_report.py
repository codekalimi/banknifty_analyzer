"""Plan-level backtest: build a plan at each close, play it on the next day's 5-minute bars.

Policies share the same plan mechanics and differ only in the bias, so the comparison shows
whether the lesson-based bias adds value over 'always buy' and 'follow yesterday'.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import ttest_1samp

from bna.agent.rules_only import make_plan
from bna.backtest.simulate import TradeResult, simulate
from bna.data.calendar import TradingCalendar
from bna.data.marketview import CandleCache, MarketView
from bna.engine.facts import build_facts
from bna.engine.params import Params

POLICY_NAMES = ["rules_v1", "trap_v1", "always_long", "follow_yesterday"]


def run_trades(
    cache: CandleCache,
    cal: TradingCalendar,
    p: Params,
    days: list[date],
    policies: list[str],
    progress: Callable[[int, int], None] | None = None,
) -> pd.DataFrame:
    five = cache.frame("BANKNIFTY", "5minute")
    by_day = {d: g.reset_index(drop=True) for d, g in five.groupby(five["ts"].dt.date)}
    rows: list[dict] = []
    for i, d in enumerate(days, 1):
        nxt = cal.next_trading_day(d)
        if nxt is None or nxt not in by_day:
            continue
        try:
            f = build_facts(MarketView(cache, d), cal, p)
        except ValueError:
            continue
        bars = by_day[nxt]
        if len(bars) < 60:  # skip short / special sessions
            continue
        for pol in policies:
            plan = make_plan(f, p, pol)
            r: TradeResult = simulate(plan, bars, p.plan.slippage_pts * f.scale)
            row = asdict(r)
            row.update(policy=pol, made_on=d, bias=plan.bias, scale=f.scale)
            rows.append(row)
        if progress and i % 50 == 0:
            progress(i, len(days))
    return pd.DataFrame(rows)


@dataclass
class PlanStats:
    policy: str
    period: str
    days: int
    trades: int
    fill_rate: float
    win_rate: float
    avg_r: float
    avg_points: float
    total_points: float
    total_r: float
    profit_factor: float
    max_dd_r: float
    p_value: float  # mean R > 0 ? (one-sample t-test, two-sided)
    outcomes: dict
    by_open: dict


def stats(df: pd.DataFrame, policy: str, period: str) -> PlanStats:
    d = df[df["policy"] == policy]
    t = d[d["outcome"].isin(["target", "stop", "time"])]
    wins, losses = t[t["points"] > 0]["points"].sum(), -t[t["points"] < 0]["points"].sum()
    eq = t["r"].cumsum().to_numpy()
    dd = (
        float((np.maximum.accumulate(np.concatenate([[0.0], eq])) - np.concatenate([[0.0], eq])).max())
        if len(t)
        else 0.0
    )
    planned = d[d["action"] != "none"]
    p_val = float(getattr(ttest_1samp(t["r"], 0.0), "pvalue")) if len(t) > 5 else 1.0  # noqa: B009
    by_open = {}
    for ot, g in t.groupby("open_type"):
        by_open[str(ot)] = {
            "trades": len(g),
            "win_rate": float((g["points"] > 0).mean()),
            "avg_r": float(g["r"].mean()),
        }
    return PlanStats(
        policy=policy,
        period=period,
        days=len(d),
        trades=len(t),
        fill_rate=len(t) / len(planned) if len(planned) else 0.0,
        win_rate=float((t["points"] > 0).mean()) if len(t) else math.nan,
        avg_r=float(t["r"].mean()) if len(t) else math.nan,
        avg_points=float(t["points"].mean()) if len(t) else math.nan,
        total_points=float(t["points"].sum()),
        total_r=float(t["r"].sum()),
        profit_factor=float(wins / losses) if losses else math.inf,
        max_dd_r=dd,
        p_value=p_val,
        outcomes=dict(Counter(d["outcome"])),
        by_open=by_open,
    )


def report(trades: pd.DataFrame, split: date) -> list[PlanStats]:
    out = []
    for label, part in (
        ("in_sample", trades[trades["made_on"] < split]),
        ("out_of_sample", trades[trades["made_on"] >= split]),
    ):
        for pol in sorted(trades["policy"].unique(), key=POLICY_NAMES.index):
            out.append(stats(part, pol, label))
    return out


def save(trades: pd.DataFrame, rows: list[PlanStats], out_dir: Path, version: int, split: date) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    trades.to_parquet(out_dir / f"plan_trades_v{version:03d}_{stamp}.parquet", index=False)
    path = out_dir / f"plans_v{version:03d}_{stamp}.json"
    path.write_text(
        json.dumps(
            {"rules_version": version, "split": str(split), "rows": [asdict(r) for r in rows]},
            indent=1,
            default=str,
        ),
        encoding="utf-8",
    )
    return path
