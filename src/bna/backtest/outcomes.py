"""Next-day outcomes for each trading day, from daily candles.

For day D (signals known at D's close), the outcome is what happened on the next trading day:
- cc_pct: close(D) -> close(D+1), %  (includes the overnight gap)
- oc_pct: open(D+1) -> close(D+1), % (the part you can trade after the open)
- gap_pct: close(D) -> open(D+1), %
- ext_up / ext_down: D+1 traded above D's high / below D's low
Moves smaller than FLAT_PCT are "flat" and excluded from hit rates (counted separately).
"""

from __future__ import annotations

import pandas as pd

FLAT_PCT = 0.15


def next_day_outcomes(daily: pd.DataFrame) -> pd.DataFrame:
    d = daily.sort_values("ts").reset_index(drop=True)
    nxt = d.shift(-1)
    out = pd.DataFrame(
        {
            "day": d["ts"].dt.date,
            "next_day": nxt["ts"].dt.date,
            "cc_pct": (nxt["close"] / d["close"] - 1) * 100,
            "oc_pct": (nxt["close"] / nxt["open"] - 1) * 100,
            "gap_pct": (nxt["open"] / d["close"] - 1) * 100,
            "ext_up": nxt["high"] > d["high"],
            "ext_down": nxt["low"] < d["low"],
        }
    )
    return out.iloc[:-1].reset_index(drop=True)  # last day has no next day yet
