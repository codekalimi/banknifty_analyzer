"""Plain helpers for the web UI: saved plans, plan text and the data-study notes.

Kept free of Streamlit so they can be tested. The numbers in `data_notes` come from
research/own_findings (BANKNIFTY_OWN_FINDINGS.pdf), measured on 2015-2026 5-minute data.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from bna.agent.schemas import Plan, Scenario

OPEN_TYPES = ("gap_up", "flat", "gap_down")
OPEN_LABEL = {"gap_up": "Gap up", "flat": "Flat open", "gap_down": "Gap down"}
VIX_RANGE_FACTOR = 0.076  # next-day range in % ~ VIX x 0.076 (2023-2026 fit)


# ------------------------------------------------------------------ saved plans


@dataclass
class SavedPlan:
    path: Path
    plan: Plan
    answers: dict[str, str] | None
    note: str | None
    cost_usd: float | None


def load_saved(path: Path) -> SavedPlan:
    d = json.loads(path.read_text(encoding="utf-8"))
    calls = d.get("calls") or []
    cost = sum(float(c.get("cost_usd", 0) or 0) for c in calls if isinstance(c, dict)) if calls else None
    return SavedPlan(path, Plan.model_validate(d["plan"]), d.get("answers"), d.get("note"), cost)


def saved_plans(data_dir: Path, kind: str = "ai") -> list[Path]:
    """Saved plan files, newest first (the file name is the day the plan was made)."""
    folder = data_dir / "plans" / kind
    return sorted(folder.glob("*.json"), reverse=True) if folder.exists() else []


def saved_for(data_dir: Path, made_on: date) -> SavedPlan | None:
    p = data_dir / "plans" / "ai" / f"{made_on}.json"
    return load_saved(p) if p.exists() else None


# ------------------------------------------------------------------ plan text


def open_bands(plan: Plan) -> dict[str, str]:
    c, b = plan.prev_close, plan.flat_band
    return {
        "gap_up": f"opens above {c + b:,.0f}",
        "flat": f"opens {c - b:,.0f} to {c + b:,.0f}",
        "gap_down": f"opens below {c - b:,.0f}",
    }


def scenario_lines(sc: Scenario) -> list[str]:
    """The scenario as short lines a trader can read at a glance."""
    if sc.action == "none":
        return ["Stand aside (no trade)."]
    side = sc.action.upper()
    if sc.entry_type == "opening_range":
        mins = (sc.or_bars or 0) * 5
        edge = "high" if sc.action == "buy" else "low"
        other = "low" if sc.action == "buy" else "high"
        lines = [
            f"{side} after the first {mins} minutes, when price breaks that range's {edge}.",
            f"Stop: the range {other}.",
        ]
    else:
        how = {
            ("buy", "limit"): "at or below",
            ("sell", "limit"): "at or above",
            ("buy", "stop"): "when price trades above",
            ("sell", "stop"): "when price trades below",
        }[(sc.action, sc.entry_type)]
        lines = [f"{side} {how} {sc.entry:,.0f}.", f"Stop: {sc.stop:,.0f}."]
    if sc.target is not None:
        lines.append(f"Target: {sc.target:,.0f}.")
    if sc.entry is not None and sc.stop is not None and sc.target is not None:
        risk, reward = abs(sc.entry - sc.stop), abs(sc.target - sc.entry)
        lines.append(f"Risk {risk:,.0f} pts, reward {reward:,.0f} pts ({reward / risk:.1f}x).")
    lines.append(f"No new entry after {sc.entry_until:%H:%M}; exit by {sc.exit_at:%H:%M}.")
    return lines


# ------------------------------------------------------------------ data-study notes


def expected_range(vix_close: float, price: float) -> tuple[float, float]:
    """(percent, points) for the next session's high-low range."""
    pct = vix_close * VIX_RANGE_FACTOR
    return pct, price * pct / 100


def data_notes(daily: pd.DataFrame, vix_close: float | None, next_is_expiry: bool) -> list[str]:
    """What the 11-year data study says about tomorrow, given today's daily candles.

    `daily` holds BANKNIFTY day candles up to and including the plan day (columns high, low,
    open, close)."""
    notes: list[str] = []
    if len(daily) < 2:
        return notes
    t, p = daily.iloc[-1], daily.iloc[-2]
    rng = float(t.high - t.low)
    if vix_close:
        pct, pts = expected_range(vix_close, float(t.close))
        notes.append(
            f"Expected range tomorrow: VIX {vix_close:.2f} x 0.076 = {pct:.2f}%, about {pts:,.0f} pts "
            "(a typical day; half of days are bigger)."
        )
    prior = (daily.high - daily.low).iloc[-21:-1]
    if len(prior) >= 10 and rng >= 1.8 * float(prior.median()):
        notes.append(
            f"Today was a big day ({rng:,.0f} pts, {rng / prior.median():.1f}x normal). "
            "The next day's range is usually about 1.36x normal, and its direction is a coin flip."
        )
    elif len(daily) >= 7 and rng <= float((daily.high - daily.low).iloc[-7:].min()):
        notes.append(
            "Today was the narrowest of the last 7 days (NR7). Tomorrow is usually quieter: about 0.84x normal."
        )
    if t.high < p.high and t.low > p.low:
        side = "up" if (t.close - t.low) / max(rng, 1e-9) >= 0.5 else "down"
        notes.append(
            f"Inside day. It usually breaks first in the direction of its close: here {side} (65-75%)."
        )
    pos = (t.close - t.low) / rng if rng else 0.5
    if pos >= 0.85:
        notes.append(
            f"Closed at {pos:.0%} of the range: the next day trades above today's high {t.high:,.0f} "
            "about 85% of the time. But it often opens higher and then drifts down from the open: don't chase a gap up."
        )
    elif pos <= 0.15:
        notes.append(
            f"Closed at {pos:.0%} of the range: the next day trades below today's low {t.low:,.0f} "
            "about 80% of the time."
        )
    if next_is_expiry:
        notes.append(
            "Tomorrow is expiry: the day's high or low is made in the last hour 57% of the time "
            "(48% on other days). No pinning to round strikes was found."
        )
    notes.append(
        "One end of the day (high or low) is made by 09:45 on 67% of days. "
        "10:15-13:30 is the quietest part (about 175 pts per hour)."
    )
    return notes


# ------------------------------------------------------------------ running bna commands


def bna_exe() -> list[str]:
    """The `bna` command of this environment."""
    exe = Path(sys.executable).parent / "bna"
    return [str(exe)] if exe.exists() else [sys.executable, "-c", "from bna.cli import app; app()"]


def run_bna(args: list[str], timeout: int = 600) -> tuple[int, str]:
    """Run `bna <args>` and return (exit code, plain-text output)."""
    env = {**os.environ, "NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "120"}
    try:
        r = subprocess.run(
            [*bna_exe(), *args], capture_output=True, text=True, timeout=timeout, env=env, check=False
        )
    except subprocess.TimeoutExpired:
        return 124, f"Timed out after {timeout}s."
    return r.returncode, (r.stdout + r.stderr).strip()


def as_records(levels: list[Any]) -> list[dict[str, Any]]:
    return [{"Price": f"{lv.price:,.0f}", "Role": lv.role, "Note": lv.note} for lv in levels]


# ------------------------------------------------------------------ plan vs market


def session_bars(cache: Any) -> dict[date, pd.DataFrame]:
    five = cache.frame("BANKNIFTY", "5minute")
    return {d: g.reset_index(drop=True) for d, g in five.groupby(five["ts"].dt.date)}


def collect_reviews(data_dir: Path, cache: Any, cal: Any, p: Any, rules_days: int = 60) -> pd.DataFrame:
    """Review rows for every saved Claude plan and for the free rules plan.

    The rules plan is recomputed (it is deterministic) for the last `rules_days` sessions and for
    every day that has a Claude plan, so both can be compared on the same days."""
    from bna.agent.rules_only import make_plan
    from bna.backtest.review import review
    from bna.data.marketview import MarketView
    from bna.engine.facts import build_facts

    by_day = session_bars(cache)
    rows: list[dict] = []
    ai_days: set[date] = set()
    for path in saved_plans(data_dir):
        try:
            sp = load_saved(path)
        except Exception:
            continue
        pl = sp.plan
        bars = by_day.get(pl.for_day) if pl.for_day else None
        if bars is None or bars.empty:
            continue
        slip = p.plan.slippage_pts * p.scale(pl.prev_close)
        rows.append(review(pl, bars, slip, source="ai").row())
        ai_days.add(pl.made_on)
    traded = sorted(d for d in by_day if d <= max(by_day, default=date.min))
    recent = set(traded[-rules_days - 1 :])
    for d in sorted(recent | ai_days):
        nxt = cal.next_trading_day(d)
        bars = by_day.get(nxt) if nxt else None
        if bars is None or bars.empty:
            continue
        try:
            f = build_facts(MarketView(cache, d), cal, p)
        except ValueError:
            continue
        pl = make_plan(f, p)
        rows.append(review(pl, bars, p.plan.slippage_pts * f.scale, source="rules").row())
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ open interest

# What research/oi_study found (kept short; the full tables are in FINDINGS.md). Filled in from the study.
PCR_HIGH_Z = 0.9  # top fifth of PCR vs its 60-day normal (research/oi_study)
OI_VERDICT = (
    "What 11 years of NSE data say (research/oi_study): walls (most call/put OI) did NOT stop the next day's move "
    "better than ordinary strikes; if anything price broke through them a bit more often. Futures build-up adds "
    "nothing beyond the price move, and max pain does not pull the price. The one lead: PCR well above its normal "
    "on an up day leans the next day up (about 60% vs 52%). Read OI as who is positioned where, not as signals."
)
