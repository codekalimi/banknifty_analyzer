"""End-of-day review: what the plan said vs what the market did.

For a plan made at the close of day D, take the 5-minute bars of the next session and:
- measure the day (open type, high, low, close, range, change),
- check the bias against the close,
- play the plan with the same simulator as the backtests (conservative fills),
- note whether the planned target and stop prices were traded at all.

A session still in progress (fewer than a full day of bars) is reviewed as "in progress".
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, time

import pandas as pd

from bna.agent.schemas import Plan
from bna.backtest.simulate import TradeResult, simulate

SESSION_LAST_BAR = time(15, 20)  # a session is complete once bars reach about 15:20


@dataclass
class DayReview:
    made_on: date
    for_day: date
    source: str  # "ai" or "rules"
    bias: str
    confidence: float
    complete: bool
    open: float
    high: float
    low: float
    close: float
    prev_close: float
    open_type: str
    planned_action: str  # action of the scenario that applied
    bias_right: bool | None  # None for a neutral plan
    target_touched: bool | None  # the planned target price traded at any time in the day
    trade: TradeResult

    @property
    def change(self) -> float:
        return self.close - self.prev_close

    @property
    def range(self) -> float:
        return self.high - self.low

    @property
    def gap(self) -> float:
        return self.open - self.prev_close

    def row(self) -> dict:
        t = asdict(self.trade)
        return {
            "made_on": self.made_on,
            "for_day": self.for_day,
            "source": self.source,
            "bias": self.bias,
            "confidence": self.confidence,
            "complete": self.complete,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "prev_close": self.prev_close,
            "change": self.change,
            "range": self.range,
            "gap": self.gap,
            "open_type": self.open_type,
            "planned_action": self.planned_action,
            "bias_right": self.bias_right,
            "target_touched": self.target_touched,
            "outcome": t["outcome"],
            "entry": t["entry"],
            "stop": t["stop"],
            "target": t["target"],
            "exit": t["exit"],
            "entry_time": t["entry_time"],
            "exit_time": t["exit_time"],
            "points": t["points"],
            "r": t["r"],
        }


def review(plan: Plan, bars: pd.DataFrame, slippage: float, source: str = "ai") -> DayReview:
    """Score one plan on its session's 5-minute bars (bars of that one day, in time order)."""
    if bars.empty:
        raise ValueError("no bars for the plan day")
    bars = bars.reset_index(drop=True)
    o = float(bars["open"].iloc[0])
    hi, lo, c = float(bars["high"].max()), float(bars["low"].min()), float(bars["close"].iloc[-1])
    ot = plan.open_type(o)
    sc = plan.scenarios[ot]
    trade = simulate(plan, bars, slippage)
    if plan.bias == "neutral":
        right = None
    else:
        right = (c > plan.prev_close) if plan.bias == "bullish" else (c < plan.prev_close)
    tgt = trade.target if trade.target is not None else sc.target
    touched = None if tgt is None or sc.action == "none" else lo <= tgt <= hi
    return DayReview(
        made_on=plan.made_on,
        for_day=bars["ts"].iloc[0].date(),
        source=source,
        bias=plan.bias,
        confidence=plan.confidence,
        complete=bars["ts"].iloc[-1].time() >= SESSION_LAST_BAR,
        open=o,
        high=hi,
        low=lo,
        close=c,
        prev_close=plan.prev_close,
        open_type=ot,
        planned_action=sc.action,
        bias_right=right,
        target_touched=touched,
        trade=trade,
    )


def summary(df: pd.DataFrame) -> dict:
    """Track-record numbers for a frame of review rows (complete days only)."""
    d = df[df["complete"]] if len(df) else df
    traded = d[d["outcome"].isin(["target", "stop", "time"])] if len(d) else d
    wins = traded[traded["points"] > 0] if len(traded) else traded
    losses = traded[traded["points"] <= 0] if len(traded) else traded
    with_bias = d[d["bias_right"].notna()] if len(d) else d
    gross_loss = -float(losses["points"].sum()) if len(losses) else 0.0
    return {
        "days": len(d),
        "trades": len(traded),
        "win_rate": len(wins) / len(traded) if len(traded) else None,
        "total_points": float(traded["points"].sum()) if len(traded) else 0.0,
        "avg_r": float(traded["r"].mean()) if len(traded) else None,
        "profit_factor": float(wins["points"].sum()) / gross_loss if gross_loss > 0 else None,
        "bias_hit": float(with_bias["bias_right"].astype(bool).mean()) if len(with_bias) else None,
        "targets": int((traded["outcome"] == "target").sum()) if len(traded) else 0,
        "stops": int((traded["outcome"] == "stop").sum()) if len(traded) else 0,
    }
