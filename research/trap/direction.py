"""Direction check of the trap idea on all 5-minute history (2015 onwards).

Run:  uv run python research/trap/direction.py
For each test: % of days the open->close (and 09:45->close) move went the trap side.
"""

from datetime import time

import numpy as np
import pandas as pd

from bna.config import load_settings
from bna.data.store import CandleStore

b = CandleStore(load_settings().data_dir).read("BANKNIFTY", "5minute")
b["day"] = b["ts"].dt.date
rows = []
for d, g in b.groupby("day"):
    if len(g) < 60:
        continue
    a = g[g["ts"].dt.time <= time(9, 40)]
    rows.append(dict(day=d, open=g.open.iloc[0], close=g.close.iloc[-1], c945=a.close.iloc[-1]))
s = pd.DataFrame(rows)
s["pc"] = s.close.shift(1)
s["pchg"] = (s.close.shift(1) - s.close.shift(2)) / s.close.shift(2) * 100
s["gap"] = (s.open - s.pc) / s.pc * 100
s["oc"] = np.sign(s.close - s.open)
s["mc"] = np.sign(s.close - s.c945)
s = s.dropna()
s["yr"] = pd.to_datetime(s.day).dt.year
s["per"] = np.where(s.yr <= 2022, "2015-22", "2023-26")
FLAT = 0.15
yd, gp = np.sign(s.pchg), np.sign(s.gap)
flat = s.gap.abs() <= FLAT
tests = {
    "fade yesterday (all days)": (-yd, s.index == s.index),
    "fade gap (non-flat)": (-gp, ~flat),
    "fade yday, gap WITH yday": (-yd, ~flat & (gp == yd)),
    "fade yday, gap AGAINST yday": (-yd, ~flat & (gp != yd)),
    "fade yday, flat open": (-yd, flat),
    "fade yday, yday move>1%": (-yd, s.pchg.abs() > 1),
    "fade gap, big gap>=0.75": (-gp, s.gap.abs() >= 0.75),
    "fade gap, gap 0.15-0.75": (-gp, ~flat & (s.gap.abs() < 0.75)),
    "lakshya 2025-26 days (fade yday)": (-yd, pd.to_datetime(s.day) >= "2025-10-20"),
}
for col, lab in (("oc", "open->close"), ("mc", "09:45->close")):
    print(f"\n=== {lab}: % right (n) ===")
    print(f"{'test':36s} {'2015-22':>14s} {'2023-26':>14s}  worst/best year")
    for name, (side, m) in tests.items():
        m = pd.Series(m, index=s.index) & (s[col] != 0)
        hit = (side == s[col])[m]
        out = []
        for per in ("2015-22", "2023-26"):
            h = hit[s.per[m] == per]
            out.append(f"{100 * h.mean():5.1f}% ({len(h):4d})")
        by = hit.groupby(s.yr[m]).mean() * 100
        print(f"{name:36s} {out[0]:>14s} {out[1]:>14s}  {by.min():.0f}/{by.max():.0f}")
