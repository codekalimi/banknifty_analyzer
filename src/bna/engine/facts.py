"""Facts for one trading day: everything the AI analyst (and the backtester) gets to know.

`build_facts(view, calendar, params)` measures the market as of the view's date close.
Rule ids match "BankNifty Core Rules.pdf". Every detector reports even when it doesn't fire,
with its evidence, so a plan can always be traced back to numbers.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel

from bna.data.calendar import TradingCalendar
from bna.data.marketview import MarketView
from bna.engine import structure as st
from bna.engine.params import Params

Side = Literal["bullish", "bearish", "neutral"]
SYMBOL, SECOND = "BANKNIFTY", "NIFTY"
TF = "5minute"


class DaySummary(BaseModel):
    day: date
    open: float
    high: float
    low: float
    close: float
    range: float
    close_pos: float  # 0 = closed at the low, 1 = at the high
    change: float
    open_gap: float  # open - previous close
    true_gap: Literal["up", "down"] | None  # low above previous high / high below previous low
    high_time: str | None
    low_time: str | None
    bars: int


class RuleResult(BaseModel):
    rule: str
    name: str
    fired: bool
    side: Side = "neutral"
    level: float | None = None
    strength: float = 0.0
    note: str = ""
    evidence: dict[str, Any] = {}


class LevelOut(BaseModel):
    price: float
    kinds: list[str]
    distance: float  # level - close


class LegOut(BaseModel):
    start: datetime
    start_price: float
    end: datetime
    end_price: float
    size: float
    bars: int
    speed: float
    max_retrace: float
    confirmed: bool


class HuntOut(BaseModel):
    day: date
    level: float
    level_kinds: list[str]
    side: Literal["below", "above"]
    break_time: datetime
    extreme: float
    depth: float
    reclaim_time: datetime


class BoxOut(BaseModel):
    day: date
    start: datetime
    end: datetime
    low: float
    high: float
    breakout: Literal["up", "down"] | None
    breakout_time: datetime | None


class GapOut(BaseModel):
    direction: Literal["up", "down"]
    formed: date
    low: float
    high: float
    filled_pct: float
    position: Literal["above", "below"]


class CalendarFacts(BaseModel):
    weekday: str
    is_expiry: bool
    expiry_kind: str | None
    next_expiry: date | None
    trading_days_to_expiry: int | None
    next_trading_day: date | None
    break_after: bool  # weekend or holiday before the next session


class Facts(BaseModel):
    symbol: str
    as_of: date
    params_version: int
    scale: float
    complete: bool  # full session of bars
    today: DaySummary
    previous: DaySummary
    second_index: DaySummary | None
    calendar: CalendarFacts
    levels: list[LevelOut]
    legs: list[LegOut]
    boxes: list[BoxOut]
    hunts: list[HuntOut]
    gaps: list[GapOut]
    rules: list[RuleResult]

    def rule(self, rule_id: str) -> RuleResult:
        return next(r for r in self.rules if r.rule == rule_id)

    def fired(self) -> list[RuleResult]:
        return [r for r in self.rules if r.fired]


# ------------------------------------------------------------------ context


@dataclass
class Ctx:
    p: Params
    k: float  # point scale at today's price
    as_of: date
    daily: pd.DataFrame
    today: DaySummary
    prev: DaySummary
    bars: pd.DataFrame  # today's 5-minute bars
    multi: pd.DataFrame  # last N days of 5-minute bars
    legs: list[st.Leg]  # swing legs (swing_pct)
    op_legs: list[
        st.Leg
    ]  # operator legs: zigzag with the distance threshold, so small dips don't split a move
    levels: list[st.Level]  # key levels known before today
    boxes: list[st.Box]
    hunts: list[tuple[date, st.Hunt]]  # recent days, oldest first
    gaps: list[st.Gap]
    cal: CalendarFacts
    second: DaySummary | None
    rules_so_far: dict[str, bool] = field(default_factory=dict)

    def pts(self, ref_pts: float) -> float:
        return ref_pts * self.k

    def today_hunts(self) -> list[st.Hunt]:
        return [h for d, h in self.hunts if d == self.as_of]


def _summary(daily_row: pd.Series, prev_row: pd.Series | None, bars: pd.DataFrame) -> DaySummary:
    o, h, lo, c = (float(daily_row[x]) for x in ("open", "high", "low", "close"))
    rng = h - lo
    pc = float(prev_row["close"]) if prev_row is not None else o
    true_gap = None
    if prev_row is not None:
        if lo > float(prev_row["high"]):
            true_gap = "up"
        elif h < float(prev_row["low"]):
            true_gap = "down"
    ht = lt = None
    if not bars.empty:
        ts = list(bars["ts"])
        ht = f"{ts[int(bars['high'].to_numpy().argmax())]:%H:%M}"
        lt = f"{ts[int(bars['low'].to_numpy().argmin())]:%H:%M}"
    return DaySummary(
        day=daily_row["ts"].date(),
        open=o,
        high=h,
        low=lo,
        close=c,
        range=rng,
        close_pos=(c - lo) / rng if rng else 0.5,
        change=c - pc,
        open_gap=o - pc,
        true_gap=true_gap,
        high_time=ht,
        low_time=lt,
        bars=len(bars),
    )


def _day_bars(multi: pd.DataFrame, d: date) -> pd.DataFrame:
    return multi[multi["ts"].dt.date == d].reset_index(drop=True)


def _levels_before(
    ctx_daily: pd.DataFrame, multi: pd.DataFrame, upto: int, p: Params, k: float
) -> list[st.Level]:
    """Key levels known at the start of daily row `upto`: prior days' high/low/close, box edges,
    swing pivots and round numbers near price."""
    raw: list[tuple[float, str]] = []
    lb = p.levels.lookback_days
    prior = ctx_daily.iloc[max(0, upto - lb) : upto]
    for _, r in prior.iterrows():
        tag = f"{r['ts']:%d %b}"
        raw += [
            (float(r["high"]), f"high {tag}"),
            (float(r["low"]), f"low {tag}"),
            (float(r["close"]), f"close {tag}"),
        ]
        bars = _day_bars(multi, r["ts"].date())
        for b in st.find_boxes(
            bars, p.boxes.max_height_pts * k, p.boxes.min_bars, p.boxes.breakout_confirm_pts * k
        ):
            if b.breakout == "up":
                raw.append((b.high, f"breakout {tag}"))
            elif b.breakout == "down":
                raw.append((b.low, f"breakdown {tag}"))
    ref = float(ctx_daily.iloc[upto - 1]["close"]) if upto > 0 else float(ctx_daily.iloc[0]["open"])
    for x in st.round_levels(ref * 0.97, ref * 1.03, p.levels.round_step):
        raw.append((x, "round"))
    return st.merge_levels(raw, p.levels.merge_pts * k)


# ------------------------------------------------------------------ detectors

Detector = Callable[[Ctx], RuleResult]
DETECTORS: list[Detector] = []


def detector(fn: Detector) -> Detector:
    DETECTORS.append(fn)
    return fn


@detector
def r5_big_gap(c: Ctx) -> RuleResult:
    g = c.today.open_gap
    big = abs(g) >= c.pts(c.p.open.big_gap_pts)
    return RuleResult(
        rule="R5",
        name="Big gap open",
        fired=big,
        side=("bullish" if g > 0 else "bearish") if big else "neutral",
        strength=min(abs(g) / c.pts(c.p.open.big_gap_pts * 2), 1.0),
        note="The final move often comes as a big gap, so shaken-out traders can't re-enter.",
        evidence={"open_gap": round(g, 2), "big_gap_threshold": round(c.pts(c.p.open.big_gap_pts), 1)},
    )


@detector
def r8_fast_move(c: Ctx) -> RuleResult:
    today_legs = [
        lg
        for lg in c.legs
        if lg.start.ts.date() == c.as_of
        and lg.end.ts.date() == c.as_of
        and abs(lg.size) >= c.pts(c.p.distance.distance_pts)
    ]
    fast = [lg for lg in today_legs if lg.speed >= c.pts(c.p.distance.fast_pts_per_bar)]
    if not fast:
        return RuleResult(
            rule="R8",
            name="Very fast move",
            fired=False,
            note="No very fast move today.",
            evidence={"fast_threshold_per_bar": round(c.pts(c.p.distance.fast_pts_per_bar), 1)},
        )
    lg = max(fast, key=lambda x: x.speed)
    who = (
        "dip buyers (nobody could sell in time)" if lg.direction == "down" else "sellers who shorted the rise"
    )
    return RuleResult(
        rule="R8",
        name="Very fast move",
        fired=True,
        side="neutral",
        level=lg.start.price,
        strength=min(lg.speed / c.pts(c.p.distance.fast_pts_per_bar * 2), 1.0),
        note=f"Fast {lg.direction} move: retail couldn't enter; trapped side is the {who}.",
        evidence={
            "from": lg.start.price,
            "to": lg.end.price,
            "bars": lg.bars,
            "pts_per_bar": round(lg.speed, 1),
        },
    )


@detector
def r11_sl_hunt(c: Ctx) -> RuleResult:
    hs = c.today_hunts()
    if not hs:
        return RuleResult(
            rule="R11", name="SL hunt (quick break and back)", fired=False, note="No SL hunt today."
        )
    last = hs[-1]
    zone = 2 * c.pts(c.p.levels.merge_pts)  # hunts within ~60 pts of each other defend the same zone
    tests = sum(1 for _, h in c.hunts if abs(h.level - last.level) <= zone and h.side == last.side)
    side: Side = "bullish" if last.side == "below" else "bearish"
    who = (
        "buyers' SLs below support were taken"
        if last.side == "below"
        else "sellers' SLs above resistance were taken"
    )
    return RuleResult(
        rule="R11",
        name="SL hunt (quick break and back)",
        fired=True,
        side=side,
        level=last.level,
        strength=min(0.5 + 0.15 * tests, 1.0),
        note=f"{who}; no need to break further. "
        f"Level hunted {tests} time(s) in the last {len({d for d, _ in c.hunts})} days.",
        evidence={
            "hunts_today": [
                {
                    "level": h.level,
                    "side": h.side,
                    "extreme": h.extreme,
                    "depth": round(h.depth, 1),
                    "at": f"{h.break_ts:%H:%M}",
                    "back_at": f"{h.reclaim_ts:%H:%M}",
                }
                for h in hs
            ],
            "times_hunted_recently": tests,
        },
    )


@detector
def r13_streak(c: Ctx) -> RuleResult:
    closes = c.daily["close"].to_numpy()
    down = up = 0
    for i in range(len(closes) - 1, 0, -1):
        if closes[i] < closes[i - 1] and up == 0:
            down += 1
        elif closes[i] > closes[i - 1] and down == 0:
            up += 1
        else:
            break
    lb = c.p.streak.breakdown_lookback_days
    prior_low = float(c.daily["low"].iloc[-lb - 1 : -1].min())
    breakdown = c.today.close < prior_low
    fired = down >= c.p.streak.min_days
    note = (
        (
            f"{down} falling days in a row"
            + (
                " with a breakdown close: the next breakdown may be a trap."
                if breakdown
                else ": retail is selling, so a breakout tends to work."
            )
        )
        if fired
        else ""
    )
    return RuleResult(
        rule="R13",
        name="4-5 days of falling",
        fired=fired,
        side="bullish" if fired else "neutral",
        strength=min(down / 6, 1.0) if fired else 0.0,
        note=note,
        evidence={"down_days": down, "up_days": up, "breakdown_close": breakdown, "prior_low": prior_low},
    )


@detector
def r14_distance(c: Ctx) -> RuleResult:
    dist = c.pts(c.p.distance.distance_pts)
    big = [lg for lg in c.op_legs if abs(lg.size) >= dist]
    if not big:
        return RuleResult(
            rule="R14",
            name="Distance (operator footprint)",
            fired=False,
            note="No 250+ point move in the lookback: no operator visible.",
            evidence={"distance_threshold": round(dist, 1)},
        )
    lg = big[-1]
    side: Side = "bullish" if lg.direction == "up" else "bearish"
    who = "buyer" if lg.direction == "up" else "seller"
    # Fires only when the distance move touches today (it ended today or is still running).
    active = lg.end.ts.date() == c.as_of or (lg is c.op_legs[-1] and not lg.end.confirmed)
    if not active:
        return RuleResult(
            rule="R14",
            name="Distance (operator footprint)",
            fired=False,
            side="neutral",
            level=lg.start.price,
            note=f"No distance move today. Last one: {lg.size:+.0f} pts from {lg.start.price:.0f} "
            f"({lg.start.ts:%d %b}), ended {lg.end.ts:%d %b}.",
            evidence={
                "last_start": lg.start.price,
                "last_end": lg.end.price,
                "last_end_time": f"{lg.end.ts:%Y-%m-%d %H:%M}",
            },
        )
    return RuleResult(
        rule="R14",
        name="Distance (operator footprint)",
        fired=True,
        side=side,
        level=lg.start.price,
        strength=min(abs(lg.size) / (3 * dist), 1.0),
        note=f"Latest distance move: {lg.size:+.0f} pts from {lg.start.price:.0f} "
        f"({lg.start.ts:%d %b %H:%M}); "
        f"operator likely a {who} near {lg.start.price:.0f}. His level holds until broken.",
        evidence={
            "start": lg.start.price,
            "start_time": f"{lg.start.ts:%Y-%m-%d %H:%M}",
            "end": lg.end.price,
            "size": round(lg.size, 1),
            "still_running": not lg.end.confirmed,
            "distance_threshold": round(dist, 1),
        },
    )


def _median_range(c: Ctx) -> float:
    lb = c.p.sideways.lookback_days
    rng = (c.daily["high"] - c.daily["low"]).iloc[-lb - 1 : -1]
    return float(rng.median()) if len(rng) else c.today.range


@detector
def r15_sideways(c: Ctx) -> RuleResult:
    med = _median_range(c)
    dist = c.pts(c.p.distance.distance_pts)
    day_legs = [lg for lg in c.legs if lg.end.ts.date() == c.as_of and lg.start.ts.date() == c.as_of]
    has_distance = any(abs(lg.size) >= dist for lg in day_legs)
    sideways = c.today.range <= c.p.sideways.range_ratio * med and not has_distance
    pos = c.today.close_pos
    side: Side = "neutral"
    note = ""
    if sideways:
        if pos <= c.p.sideways.close_side_low:
            side, note = (
                "bullish",
                "Sideways day closed low in its range: sellers heavier → target sellers (buy plan).",
            )
        elif pos >= c.p.sideways.close_side_high:
            side, note = (
                "bearish",
                "Sideways day closed high in its range: buyers heavier → target buyers (sell plan).",
            )
        else:
            note = "Sideways day closed mid-range: no clear heavier side."
    return RuleResult(
        rule="R15",
        name="Sideways day, no operator",
        fired=sideways,
        side=side,
        strength=abs(pos - 0.5) * 2 if sideways else 0,
        note=note,
        evidence={
            "range": round(c.today.range, 1),
            "median_range": round(med, 1),
            "close_pos": round(pos, 2),
            "distance_leg_today": has_distance,
        },
    )


@detector
def r18_close_extreme(c: Ctx) -> RuleResult:
    pos, ne = c.today.close_pos, c.p.close.near_extreme
    up, down = pos >= ne, pos <= 1 - ne
    fired = up or down
    side: Side = "bullish" if up else "bearish" if down else "neutral"
    gap_left = c.today.high - c.today.close if up else c.today.close - c.today.low
    return RuleResult(
        rule="R18",
        name="Close near the high/low, no pullback",
        fired=fired,
        side=side,
        level=c.today.high if up else c.today.low if down else None,
        strength=(pos - ne) / (1 - ne) if up else ((1 - ne) - pos) / (1 - ne) if down else 0.0,
        note=(
            "Closed near the high: the operator hasn't booked; stay on the buy side."
            if up
            else "Closed near the low: the operator hasn't booked; stay on the sell side."
            if down
            else ""
        ),
        evidence={
            "close_pos": round(pos, 3),
            "pts_from_extreme": round(gap_left, 1),
            "high_time": c.today.high_time,
            "low_time": c.today.low_time,
        },
    )


@detector
def r20_held_broken_level(c: Ctx) -> RuleResult:
    """Broke yesterday's high/low with a close beyond it, then stalled near it into the close."""
    near, ext = c.pts(100), c.pts(c.p.distance.distance_pts)
    b = c.bars
    for direction, lvl in (("down", c.prev.low), ("up", c.prev.high)):
        beyond = b[b["close"] < lvl] if direction == "down" else b[b["close"] > lvl]
        if beyond.empty:
            continue
        after = b[b["ts"] >= beyond["ts"].iloc[0]]
        stretch = (lvl - after["low"].min()) if direction == "down" else (after["high"].max() - lvl)
        if abs(c.today.close - lvl) <= near and stretch < ext:
            side: Side = "bullish" if direction == "down" else "bearish"
            return RuleResult(
                rule="R20",
                name="Stops and holds near the broken level",
                fired=True,
                side=side,
                level=lvl,
                strength=0.6,
                note=f"Broke yesterday's {'low' if direction == 'down' else 'high'} ({lvl:.0f}) but couldn't "
                f"run ({stretch:.0f} pts) and closed near it: the operator probably exited. "
                "Lean the other way.",
                evidence={"broken_level": lvl, "max_stretch": round(stretch, 1), "close": c.today.close},
            )
    return RuleResult(rule="R20", name="Stops and holds near the broken level", fired=False)


@detector
def r21_no_retracement(c: Ctx) -> RuleResult:
    dist = c.pts(c.p.distance.distance_pts)
    last = next((lg for lg in reversed(c.op_legs) if lg.end.ts.date() == c.as_of), None)
    if last is None or abs(last.size) < dist or last.max_retrace > 0.3 or last.end.confirmed:
        return RuleResult(rule="R21", name="Keeps going, no retracement", fired=False)
    side: Side = "bearish" if last.direction == "down" else "bullish"
    return RuleResult(
        rule="R21",
        name="Keeps going, no retracement",
        fired=True,
        side=side,
        level=last.start.price,
        strength=1 - last.max_retrace,
        note=f"Still-running {last.direction} move of {abs(last.size):.0f} pts with at most "
        f"{last.max_retrace:.0%} pullback: the operator is still in.",
        evidence={"from": last.start.price, "to": last.end.price, "max_retrace": round(last.max_retrace, 2)},
    )


@detector
def r22_rejection(c: Ctx) -> RuleResult:
    near, away = c.pts(c.p.rejection.near_pts), c.pts(c.p.rejection.close_away_pts)
    above = [
        lv
        for lv in c.levels
        if lv.price > c.today.close + away
        and c.today.high >= lv.price - near
        and c.today.high <= lv.price + near
    ]
    below = [
        lv
        for lv in c.levels
        if lv.price < c.today.close - away
        and c.today.low <= lv.price + near
        and c.today.low >= lv.price - near
    ]
    if above:
        lv = min(above, key=lambda x: abs(x.price - c.today.high))
        return RuleResult(
            rule="R22",
            name="Bounce into resistance that doesn't cross",
            fired=True,
            side="bearish",
            level=lv.price,
            strength=0.5,
            note=f"Rallied into {lv.price:.0f} ({', '.join(lv.kinds)}) and turned back: "
            "the seller is still there.",
            evidence={"high": c.today.high, "close": c.today.close, "level_kinds": lv.kinds},
        )
    if below:
        lv = min(below, key=lambda x: abs(x.price - c.today.low))
        return RuleResult(
            rule="R22",
            name="Bounce into resistance that doesn't cross",
            fired=True,
            side="bullish",
            level=lv.price,
            strength=0.5,
            note=f"Mirror case: fell into support {lv.price:.0f} ({', '.join(lv.kinds)}) and turned up: "
            "the buyer is still there.",
            evidence={"low": c.today.low, "close": c.today.close, "level_kinds": lv.kinds},
        )
    return RuleResult(rule="R22", name="Bounce into resistance that doesn't cross", fired=False)


@detector
def r24_close_on_support(c: Ctx) -> RuleResult:
    near, brk, dist = (
        c.pts(c.p.support_close.near_pts),
        c.pts(c.p.support_close.max_break_pts),
        c.pts(c.p.distance.distance_pts),
    )
    for lv in sorted(c.levels, key=lambda x: -x.price):
        if (
            0 <= c.today.close - lv.price <= near
            and c.today.low >= lv.price - brk
            and c.today.high - lv.price >= dist
        ):
            return RuleResult(
                rule="R24",
                name="Rally closes right on support (warning)",
                fired=True,
                side="bearish",
                level=lv.price,
                strength=0.6,
                note=f"Rallied {c.today.high - lv.price:.0f} pts above {lv.price:.0f} but closed right on it "
                "with no SL hunt below: he may have sold into the buyers. Expect a fall or gap down.",
                evidence={"close": c.today.close, "low": c.today.low, "level_kinds": lv.kinds},
            )
    return RuleResult(rule="R24", name="Rally closes right on support (warning)", fired=False)


@detector
def r27_break_after(c: Ctx) -> RuleResult:
    fired = c.cal.break_after
    return RuleResult(
        rule="R27",
        name="Friday / before a holiday",
        fired=fired,
        note=f"Next session {c.cal.next_trading_day}: operators often build positions before a break."
        if fired
        else "",
        evidence={"weekday": c.cal.weekday, "next_trading_day": str(c.cal.next_trading_day)},
    )


@detector
def r28_expiry(c: Ctx) -> RuleResult:
    t = c.cal.trading_days_to_expiry
    near = t is not None and t <= 1
    note = (
        "Expiry day: read this chart separately (no normal profit booking)."
        if c.cal.is_expiry
        else "Tomorrow is expiry."
        if t == 1
        else ""
    )
    return RuleResult(
        rule="R28",
        name="Expiry day",
        fired=near,
        note=note,
        evidence={
            "is_expiry": c.cal.is_expiry,
            "trading_days_to_expiry": t,
            "next_expiry": str(c.cal.next_expiry),
        },
    )


@detector
def r33_gaps(c: Ctx) -> RuleResult:
    above = [g for g in c.gaps if g.low > c.today.close]
    below = [g for g in c.gaps if g.high < c.today.close]
    na = min(above, key=lambda g: g.low - c.today.close, default=None)
    nb = max(below, key=lambda g: g.high, default=None)
    parts = []
    if na:
        parts.append(f"gap above {na.low:.0f}-{na.high:.0f} (buyers' target)")
    if nb:
        parts.append(f"gap below {nb.low:.0f}-{nb.high:.0f} (sellers' target)")
    return RuleResult(
        rule="R33",
        name="Open gaps",
        fired=bool(na or nb),
        note=(
            "Open "
            + "; ".join(parts)
            + ". The crowd's target: it fills only after they are removed (R34-R35)."
        )
        if parts
        else "No open gaps nearby.",
        evidence={
            "nearest_above": [na.low, na.high] if na else None,
            "nearest_below": [nb.low, nb.high] if nb else None,
            "count": len(c.gaps),
        },
    )


@detector
def r37_flat_open(c: Ctx) -> RuleResult:
    flat = abs(c.today.open_gap) <= c.pts(c.p.open.flat_pts)
    return RuleResult(
        rule="R37",
        name="Flat opening",
        fired=flat,
        note="Opened flat: a sideways day was more likely." if flat else "",
        evidence={"open_gap": round(c.today.open_gap, 1)},
    )


@detector
def r38_double_top(c: Ctx) -> RuleResult:
    tol = c.pts(c.p.double_top.tolerance_pts)
    days = c.daily.tail(c.p.double_top.lookback_days)
    prior = days.iloc[:-1]
    today_hi = (c.as_of, c.today.high)
    today_lo = (c.as_of, c.today.low)
    highs = _daily_pivots(prior, "high")
    lows = _daily_pivots(prior, "low")
    candidates = []
    if highs:
        candidates.append(("top", highs[-1], today_hi))
    if lows:
        candidates.append(("bottom", lows[-1], today_lo))
    if len(highs) >= 2:
        candidates.append(("top", highs[-2], highs[-1]))
    if len(lows) >= 2:
        candidates.append(("bottom", lows[-2], lows[-1]))
    for kind, (d1, a), (d2, b) in candidates:
        if True:
            beyond = c.today.close > max(a, b) if kind == "top" else c.today.close < min(a, b)
            if abs(a - b) <= tol and not beyond:
                side: Side = "bullish" if kind == "top" else "bearish"
                return RuleResult(
                    rule="R38",
                    name="Obvious pattern (double top/bottom)",
                    fired=True,
                    side=side,
                    level=max(a, b) if kind == "top" else min(a, b),
                    strength=0.4,
                    note=f"Double {kind} at {a:.0f} ({d1:%d %b}) and {b:.0f} ({d2:%d %b}): "
                    "everyone can see it, "
                    "so the obvious trade rarely works.",
                    evidence={
                        "first": [str(d1), a],
                        "second": [str(d2), b],
                        "difference": round(abs(a - b), 1),
                    },
                )
    return RuleResult(rule="R38", name="Obvious pattern (double top/bottom)", fired=False)


def _daily_pivots(days: pd.DataFrame, col: str) -> list[tuple[date, float]]:
    """Daily swing highs (or lows): a day higher (lower) than its neighbours."""
    v = days[col].to_numpy()
    out = []
    for i in range(len(v)):
        left = v[i - 1] if i > 0 else -float("inf") if col == "high" else float("inf")
        right = v[i + 1] if i + 1 < len(v) else -float("inf") if col == "high" else float("inf")
        if (col == "high" and v[i] >= left and v[i] >= right) or (
            col == "low" and v[i] <= left and v[i] <= right
        ):
            out.append((days["ts"].iloc[i].date(), float(v[i])))
    return out


@detector
def r47_day_type(c: Ctx) -> RuleResult:
    med = _median_range(c)
    pos = c.today.close_pos
    trend = c.today.range >= med and (pos >= 0.8 or pos <= 0.2)
    note = "Trend day: indicators and Fibonacci work better." if trend else ""
    return RuleResult(
        rule="R47",
        name="Trend day",
        fired=trend,
        side=("bullish" if pos >= 0.8 else "bearish") if trend else "neutral",
        note=note,
        evidence={
            "range": round(c.today.range, 1),
            "median_range": round(med, 1),
            "close_pos": round(pos, 2),
        },
    )


@detector
def r45_fib(c: Ctx) -> RuleResult:
    if not c.rules_so_far.get("R47"):
        return RuleResult(rule="R45", name="Fibonacci 0.618 (trend days)", fired=False)
    up = c.today.close_pos >= 0.5
    boxes = [b for b in c.boxes if b.day == c.as_of and b.breakout == ("up" if up else "down")]
    start = (boxes[0].high if up else boxes[0].low) if boxes else (c.today.low if up else c.today.high)
    end = c.today.high if up else c.today.low
    lvl = end - c.p.fib.ratio * (end - start)
    return RuleResult(
        rule="R45",
        name="Fibonacci 0.618 (trend days)",
        fired=True,
        level=round(lvl, 2),
        note=f"0.618 retracement of today's move from {'breakout' if boxes else 'day extreme'} "
        f"{start:.0f} to {end:.0f}.",
        evidence={"from": start, "to": end},
    )


@detector
def r52_second_index(c: Ctx) -> RuleResult:
    if c.second is None:
        return RuleResult(rule="R52", name="Second index confirms", fired=False, note="Nifty data missing.")
    same_dir = (c.second.change > 0) == (c.today.change > 0)
    same_close = abs(c.second.close_pos - c.today.close_pos) <= 0.25
    agree = same_dir and same_close
    return RuleResult(
        rule="R52",
        name="Second index confirms",
        fired=agree,
        side="neutral",
        note="Nifty shows the same picture." if agree else "Nifty does NOT confirm: lower confidence.",
        evidence={
            "nifty_change": round(c.second.change, 1),
            "nifty_close_pos": round(c.second.close_pos, 2),
            "banknifty_close_pos": round(c.today.close_pos, 2),
        },
    )


# ------------------------------------------------------------------ build


def build_facts(view: MarketView, cal: TradingCalendar, p: Params, symbol: str = SYMBOL) -> Facts:
    d = view.as_of
    daily = view.daily(symbol, max(p.sideways.lookback_days, p.gaps.lookback_days) + 2)
    if daily.empty or daily["ts"].iloc[-1].date() != d:
        raise ValueError(f"no {symbol} daily candle for {d} (not a trading day, or data missing)")
    n_days = max(p.swings.lookback_days, p.levels.lookback_days + 1, 6)
    multi = view.intraday(symbol, TF, n_days)
    bars = _day_bars(multi, d)
    today = _summary(daily.iloc[-1], daily.iloc[-2] if len(daily) > 1 else None, bars)
    prev_bars = _day_bars(multi, daily["ts"].iloc[-2].date()) if len(daily) > 1 else bars.iloc[0:0]
    prev = (
        _summary(daily.iloc[-2], daily.iloc[-3] if len(daily) > 2 else None, prev_bars)
        if len(daily) > 1
        else today
    )
    k = p.scale(today.close)

    swing_bars = view.intraday(symbol, TF, p.swings.lookback_days)
    pivots = st.zigzag(swing_bars, p.swings.swing_pct / 100 * today.close)
    legs = st.legs_from(swing_bars, pivots)

    n = len(daily)
    levels = _levels_before(daily, multi, n - 1, p, k)
    boxes: list[st.Box] = []
    for dd in sorted(set(multi["ts"].dt.date))[-(p.levels.lookback_days + 1) :]:
        boxes += st.find_boxes(
            _day_bars(multi, dd),
            p.boxes.max_height_pts * k,
            p.boxes.min_bars,
            p.boxes.breakout_confirm_pts * k,
        )
    hunts: list[tuple[date, st.Hunt]] = []
    for back in range(min(p.hunts.report_days, n - 1), 0, -1):
        idx = n - back
        dd = daily["ts"].iloc[idx].date()
        lv = _levels_before(daily, multi, idx, p, k)
        for h in st.find_hunts(
            _day_bars(multi, dd),
            lv,
            float(daily["close"].iloc[idx - 1]),
            p.hunts.min_depth_pts * k,
            p.hunts.max_depth_pts * k,
            p.hunts.reclaim_bars,
            p.hunts.rearm_bars,
            p.hunts.armed_bars,
        ):
            hunts.append((dd, h))

    gaps = [
        g
        for g in st.open_gaps(daily.tail(p.gaps.lookback_days + 1))
        if abs((g.low + g.high) / 2 - today.close) / today.close * 100 <= p.gaps.max_distance_pct
    ]

    exp = cal.expiry(d)
    nxt_exp = cal.next_expiry(d)
    nxt_day = cal.next_trading_day(d)
    calf = CalendarFacts(
        weekday=d.strftime("%a"),
        is_expiry=exp is not None,
        expiry_kind=exp.kind if exp else None,
        next_expiry=nxt_exp.day if nxt_exp else None,
        trading_days_to_expiry=cal.trading_days_to_expiry(d),
        next_trading_day=nxt_day,
        break_after=bool(nxt_day and (nxt_day - d).days > 1),
    )

    second = None
    s_daily = view.daily(SECOND, 3)
    if not s_daily.empty and s_daily["ts"].iloc[-1].date() == d and len(s_daily) > 1:
        second = _summary(s_daily.iloc[-1], s_daily.iloc[-2], view.range(SECOND, TF, d))

    op_legs = st.legs_from(swing_bars, st.zigzag(swing_bars, p.distance.distance_pts * k))
    ctx = Ctx(
        p, k, d, daily, today, prev, bars, multi, legs, op_legs, levels, boxes, hunts, gaps, calf, second
    )
    results: list[RuleResult] = []
    for det in DETECTORS:
        r = det(ctx)
        results.append(r)
        ctx.rules_so_far[r.rule] = r.fired

    close = today.close
    return Facts(
        symbol=symbol,
        as_of=d,
        params_version=p.version,
        scale=round(k, 4),
        complete=len(bars) >= 75,
        today=today,
        previous=prev,
        second_index=second,
        calendar=calf,
        levels=[
            LevelOut(price=round(lv.price, 2), kinds=lv.kinds, distance=round(lv.price - close, 1))
            for lv in levels
            if abs(lv.price - close) <= 0.04 * close
        ],
        legs=[
            LegOut(
                start=lg.start.ts,
                start_price=lg.start.price,
                end=lg.end.ts,
                end_price=lg.end.price,
                size=round(lg.size, 1),
                bars=lg.bars,
                speed=round(lg.speed, 1),
                max_retrace=round(lg.max_retrace, 3),
                confirmed=lg.end.confirmed,
            )
            for lg in legs[-8:]
        ],
        boxes=[
            BoxOut(
                day=b.day,
                start=b.start,
                end=b.end,
                low=b.low,
                high=b.high,
                breakout=b.breakout,
                breakout_time=b.breakout_ts,
            )
            for b in boxes
        ],
        hunts=[
            HuntOut(
                day=dd,
                level=h.level,
                level_kinds=list(h.level_kinds),
                side=h.side,
                break_time=h.break_ts,
                extreme=h.extreme,
                depth=round(h.depth, 1),
                reclaim_time=h.reclaim_ts,
            )
            for dd, h in hunts
        ],
        gaps=[
            GapOut(
                direction=g.direction,
                formed=g.formed,
                low=round(g.low, 2),
                high=round(g.high, 2),
                filled_pct=round(g.filled_frac * 100, 1),
                position="above" if g.low > close else "below",
            )
            for g in gaps
        ],
        rules=results,
    )
