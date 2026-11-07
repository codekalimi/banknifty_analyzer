"""Rule evaluation: does a rule's side predict the next day better than the market's own base rate?

For a rule and a side (bullish or bearish), over the days it fired with that side:
- hit rate: next close-to-close moved the predicted way (flat days excluded)
- base rate: how often the market moved that way on ALL days of the same period
- edge = hit - base; p-value: binomial test of hits vs the base rate
- also: average signed return (cc and oc, %), and how often the next day extended past
  today's high (bullish) / low (bearish) vs its base rate
A rule "has an edge" only if the edge is positive with p < 0.05 in-sample AND positive
out-of-sample. With ~40 rule/side tests, a few p < 0.05 results are expected by chance;
the out-of-sample check is what guards against that.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy.stats import binomtest, ttest_ind

from bna.backtest.outcomes import FLAT_PCT

MIN_N = 30


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))


@dataclass
class SideStats:
    rule: str
    side: str  # "bullish" / "bearish"
    period: str
    n: int  # days the rule fired with this side
    n_flat: int
    hits: int
    hit_rate: float
    ci_low: float
    ci_high: float
    base_rate: float
    edge: float
    p_value: float
    avg_cc: float  # average next-day close-to-close return in the predicted direction, %
    avg_oc: float  # same, open-to-close
    base_cc: float
    base_oc: float
    ext_rate: float  # next day extended beyond today's extreme in the predicted direction
    base_ext: float  # ...on all days
    base_ext_matched: float  # ...on days that closed at the same place in their range (fair baseline)
    cc_p: float  # Welch t-test: signed cc return on signal days vs all other days
    oc_p: float  # same for open-to-close

    def to_dict(self) -> dict:
        return asdict(self)


def _matched_ext(df: pd.DataFrame, sel: pd.DataFrame, sgn: int, ext_col: str) -> float:
    """Extension base rate for days closing in the same tenth of their range as the signal days."""
    if sel.empty:
        return float("nan")
    pos = df["close_pos"] if sgn > 0 else 1 - df["close_pos"]
    bucket = np.minimum((pos * 10).astype(int), 9)
    rate = df.groupby(bucket)[ext_col].mean()
    sel_pos = sel["close_pos"] if sgn > 0 else 1 - sel["close_pos"]
    sel_bucket = np.minimum((sel_pos * 10).astype(int), 9)
    return float(sel_bucket.map(rate).mean())


def _welch_p(df: pd.DataFrame, mask: pd.Series, col: str, sgn: int) -> float:
    a, b = (df.loc[mask, col] * sgn).dropna(), (df.loc[~mask, col] * sgn).dropna()
    if len(a) < 5 or len(b) < 5:
        return 1.0
    return float(getattr(ttest_ind(a, b, equal_var=False), "pvalue"))  # noqa: B009


def evaluate(df: pd.DataFrame, rule: str, side: int, period: str) -> SideStats:
    """df: signals joined with outcomes, already limited to the period."""
    sgn = 1 if side > 0 else -1
    moving = df[df["cc_pct"].abs() >= FLAT_PCT]
    base_rate = float(((moving["cc_pct"] * sgn) > 0).mean()) if len(moving) else 0.5
    ext_col = "ext_up" if sgn > 0 else "ext_down"
    mask = df[f"{rule}_fired"] & (df[f"{rule}_side"] == sgn)
    sel = df[mask]
    sel_m = sel[sel["cc_pct"].abs() >= FLAT_PCT]
    n, hits = len(sel_m), int(((sel_m["cc_pct"] * sgn) > 0).sum())
    lo, hi = wilson(hits, n)
    p = binomtest(hits, n, base_rate).pvalue if n else 1.0
    return SideStats(
        rule=rule,
        side="bullish" if sgn > 0 else "bearish",
        period=period,
        n=len(sel),
        n_flat=len(sel) - n,
        hits=hits,
        hit_rate=hits / n if n else float("nan"),
        ci_low=lo,
        ci_high=hi,
        base_rate=base_rate,
        edge=(hits / n - base_rate) if n else float("nan"),
        p_value=float(p),
        avg_cc=float((sel["cc_pct"] * sgn).mean()) if len(sel) else float("nan"),
        avg_oc=float((sel["oc_pct"] * sgn).mean()) if len(sel) else float("nan"),
        base_cc=float((df["cc_pct"] * sgn).mean()),
        base_oc=float((df["oc_pct"] * sgn).mean()),
        ext_rate=float(sel[ext_col].mean()) if len(sel) else float("nan"),
        base_ext=float(df[ext_col].mean()),
        base_ext_matched=_matched_ext(df, sel, sgn, ext_col),
        cc_p=_welch_p(df, mask, "cc_pct", sgn),
        oc_p=_welch_p(df, mask, "oc_pct", sgn),
    )


def verdict(ins: SideStats, oos: SideStats) -> str:
    if ins.n < MIN_N or oos.n < MIN_N // 2:
        return "too few days"
    if ins.edge > 0 and ins.p_value < 0.05 and oos.edge > 0:
        return "EDGE (holds out-of-sample)"
    if ins.edge > 0 and ins.p_value < 0.05:
        return "in-sample only (failed OOS)"
    if ins.edge < 0 and ins.p_value < 0.05 and oos.edge < 0:
        return "REVERSE (works the other way)"
    if oos.edge > 0 and oos.p_value < 0.05:
        return "OOS only (unconfirmed)"
    return "no edge"


def follow_yesterday(df: pd.DataFrame, period: str) -> list[SideStats]:
    """Baseline: predict the next day goes the same way as today."""
    tmp = df.copy()
    up = tmp["close"].diff() > 0
    tmp["BASE_fired"] = True
    tmp["BASE_side"] = up.map({True: 1, False: -1})
    return [evaluate(tmp, "BASE", s, period) for s in (1, -1)]
