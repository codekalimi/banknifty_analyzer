"""Play a plan on the next day's 5-minute bars.

Conservative fills:
- limit buy fills when a bar's low reaches the entry (at the entry, or at the open if the
  bar opens beyond it); stop buy fills when the high reaches the trigger (at the trigger or
  the open, whichever is worse)
- if the stop and the target are both inside one bar, the stop is assumed hit first
- the entry bar itself can stop out the trade (but not reach the target), since the order
  of prices inside a bar is unknown
- no entry after entry_until; open trades close at exit_at (time exit)
- slippage is charged on entry and exit
- if the bar opens beyond the stop, there is no trade (the idea is already wrong)
- R = points / planned risk (|entry - stop| as written in the plan)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import pandas as pd

from bna.agent.schemas import OpenType, Plan, Scenario

Outcome = Literal["target", "stop", "time", "no_fill", "no_trade"]


@dataclass
class TradeResult:
    day: object
    open_type: OpenType
    action: str
    outcome: Outcome
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    exit: float | None = None
    entry_time: datetime | None = None
    exit_time: datetime | None = None
    points: float = 0.0
    r: float = 0.0


def simulate(plan: Plan, bars: pd.DataFrame, slippage: float) -> TradeResult:
    if bars.empty:
        raise ValueError("no bars for the plan day")
    day = bars["ts"].iloc[0].date()
    ot = plan.open_type(float(bars["open"].iloc[0]))
    sc: Scenario = plan.scenarios[ot]
    res = TradeResult(day=day, open_type=ot, action=sc.action, outcome="no_trade")
    if sc.action == "none":
        return res
    up = sc.action == "buy"
    o, h, lo, c = (bars[x].to_numpy(dtype=float) for x in ("open", "high", "low", "close"))
    ts = list(bars["ts"])
    times = [t.time() for t in ts]
    entry, stop, target = sc.entry, sc.stop, sc.target
    start = 0
    if sc.entry_type == "opening_range":
        n = sc.or_bars or 1
        if len(bars) <= n:
            res.outcome = "no_fill"
            return res
        or_hi, or_lo = float(h[:n].max()), float(lo[:n].min())
        k = slippage  # small buffer beyond the range is folded into slippage
        entry = or_hi if up else or_lo
        stop = (or_lo - k) if up else (or_hi + k)
        start = n
        if (up and target is not None and target <= entry) or (
            not up and target is not None and target >= entry
        ):
            res.outcome = "no_trade"  # the gap already filled inside the opening range
            return res
    assert entry is not None and stop is not None and target is not None
    res.entry, res.stop, res.target = entry, stop, target
    stop_entry = sc.entry_type in ("stop", "opening_range")
    fill_i: int | None = None
    fill = 0.0
    for i in range(start, len(bars)):
        if times[i] > sc.entry_until:
            break
        if stop_entry:
            if up and h[i] >= entry:
                fill_i, fill = i, max(entry, o[i])
            elif not up and lo[i] <= entry:
                fill_i, fill = i, min(entry, o[i])
        else:
            if up and lo[i] <= entry:
                fill_i, fill = i, min(entry, o[i])
            elif not up and h[i] >= entry:
                fill_i, fill = i, max(entry, o[i])
        if fill_i is not None:
            break
    if fill_i is None:
        res.outcome = "no_fill"
        return res
    if (up and fill <= stop) or (not up and fill >= stop):
        # The market opened beyond the stop: the plan's idea is already wrong, so no trade.
        res.outcome = "no_trade"
        return res
    fill = fill + slippage if up else fill - slippage
    res.entry, res.entry_time = round(fill, 2), ts[fill_i]
    # R is measured on the PLANNED risk (entry to stop), so a better or worse fill doesn't distort it
    risk = abs(entry - stop) or 1.0
    exit_px: float | None = None
    for i in range(fill_i, len(bars)):
        hit_stop = lo[i] <= stop if up else h[i] >= stop
        hit_tgt = (h[i] >= target if up else lo[i] <= target) and i > fill_i
        if hit_stop:
            exit_px = (
                min(stop, o[i])
                if (up and i > fill_i)
                else max(stop, o[i])
                if (not up and i > fill_i)
                else stop
            )
            res.outcome, res.exit_time = "stop", ts[i]
            break
        if hit_tgt:
            exit_px = max(target, o[i]) if up else min(target, o[i])
            res.outcome, res.exit_time = "target", ts[i]
            break
        if times[i] >= sc.exit_at:
            exit_px = c[i]
            res.outcome, res.exit_time = "time", ts[i]
            break
    if exit_px is None:  # ran out of bars (short day)
        exit_px, res.outcome, res.exit_time = c[-1], "time", ts[-1]
    assert exit_px is not None
    exit_px = exit_px - slippage if up else exit_px + slippage
    res.exit = round(float(exit_px), 2)
    res.points = round((exit_px - fill) if up else (fill - exit_px), 2)
    res.r = round(res.points / risk, 3)
    return res
