"""Turn Facts into the analyst's input: compact JSON plus a numbered list of candidate levels.

- Dates are relative trading days (D0 = the day that just closed, D-1 = the one before ...),
  so the model reasons from the chart, not from remembering a calendar date.
- With `factor` != 1 every price is multiplied by it (backtests on days the model may have
  seen in training); the plan's prices are divided back afterwards.
"""

from __future__ import annotations

import bisect
import json
import re
from dataclasses import dataclass
from datetime import date

from bna.data.calendar import TradingCalendar
from bna.engine.facts import Facts
from bna.engine.params import Params


@dataclass(frozen=True)
class Candidate:
    id: int
    price: float  # in payload (possibly scaled) prices
    label: str


@dataclass(frozen=True)
class Limits:
    flat_band: float
    level_tolerance: float
    min_stop_beyond_level: float
    min_risk: float
    max_risk: float
    or_bars: int
    entry_until: str


@dataclass(frozen=True)
class Payload:
    text: str
    candidates: list[Candidate]
    limits: Limits
    factor: float


def _rel(cal: TradingCalendar, as_of: date):
    days = cal.days
    i0 = bisect.bisect_left(days, as_of)

    def rel(d: date) -> str:
        i = bisect.bisect_left(days, d)
        k = i - i0
        return "D0" if k == 0 else f"D{k:+d}"

    return rel


def build_payload(f: Facts, p: Params, cal: TradingCalendar, factor: float = 1.0) -> Payload:
    rel = _rel(cal, f.as_of)
    k, pp = f.scale, p.plan

    def px(x: float | None) -> float | None:
        return None if x is None else round(x * factor, 1)

    # "high 05 Nov" -> "high D-1" for the recent days that level kinds refer to
    recent = {d.strftime("%d %b"): rel(d) for d in cal.days if d <= f.as_of}
    pat = re.compile(r"\b(\d{2} [A-Z][a-z]{2})\b")

    def relabel(s: str) -> str:
        return pat.sub(lambda m: recent.get(m.group(1), "earlier"), s)

    raw: list[tuple[float, str]] = [
        (f.today.high, "D0 high"),
        (f.today.low, "D0 low"),
        (f.today.close, "D0 close"),
        (f.previous.high, "D-1 high"),
        (f.previous.low, "D-1 low"),
        (f.previous.close, "D-1 close"),
    ]
    raw += [(lv.price, relabel(", ".join(lv.kinds))) for lv in f.levels]
    for b in f.boxes:
        if b.breakout == "up":
            raw.append((b.high, f"breakout box top {rel(b.day)}"))
        elif b.breakout == "down":
            raw.append((b.low, f"breakdown box bottom {rel(b.day)}"))
    r14 = f.rule("R14")
    if r14.level:
        raw.append((r14.level, "operator level (R14 distance start)"))
    for g in f.gaps:
        raw += [
            (g.low, f"open gap {g.direction} formed {rel(g.formed)}, lower edge"),
            (g.high, f"open gap {g.direction} formed {rel(g.formed)}, upper edge"),
        ]
    step = 100
    c = f.today.close
    for x in range(int((c * 0.994) // step + 1) * step, int(c * 1.006) + 1, step):
        raw.append((float(x), "round 100"))
    window = c * pp.level_search_pct / 100 * 1.5
    seen: list[tuple[float, str]] = []
    for price, label in sorted(raw):
        if abs(price - c) > window:
            continue
        if seen and abs(price - seen[-1][0]) < 5:
            seen[-1] = (seen[-1][0], f"{seen[-1][1]}; {label}")
        else:
            seen.append((price, label))
    cands = [Candidate(i + 1, round(price * factor, 1), label) for i, (price, label) in enumerate(seen)]

    limits = Limits(
        flat_band=round(p.open.flat_pts * k * factor),
        level_tolerance=round(40 * k * factor),
        min_stop_beyond_level=round(p.hunts.min_depth_pts * 2 * k * factor),
        min_risk=round(pp.min_risk_pts * k * factor),
        max_risk=round(pp.max_risk_pts * k * factor),
        or_bars=pp.opening_range_bars,
        entry_until=pp.entry_until.strftime("%H:%M"),
    )

    def day(s) -> dict:
        return {
            "open": px(s.open),
            "high": px(s.high),
            "low": px(s.low),
            "close": px(s.close),
            "range": px(s.range),
            "close_position_in_range": round(s.close_pos, 2),
            "change": px(s.change),
            "open_gap": px(s.open_gap),
            "true_gap": s.true_gap,
            "high_time": s.high_time,
            "low_time": s.low_time,
        }

    cal_f = f.calendar
    nxt = cal_f.next_trading_day
    data = {
        "session": {
            "today": "D0",
            "today_weekday": cal_f.weekday,
            "today_is_expiry": cal_f.is_expiry,
            "next_session_weekday": nxt.strftime("%a") if nxt else None,
            "weekend_or_holiday_before_next_session": cal_f.break_after,
            "next_session_is_expiry": (cal_f.trading_days_to_expiry == 1) if not cal_f.is_expiry else False,
            "trading_days_to_next_expiry": cal_f.trading_days_to_expiry,
            "full_session_data": f.complete,
        },
        "today_D0": day(f.today),
        "previous_D-1": day(f.previous),
        "nifty_today": {
            "change_pct": round(
                f.second_index.change / (f.second_index.close - f.second_index.change) * 100, 2
            ),
            "close_position_in_range": round(f.second_index.close_pos, 2),
        }
        if f.second_index
        else None,
        "rules_fired": [
            {
                "rule": r.rule,
                "name": r.name,
                "side": r.side,
                "level": px(r.level),
                "strength": round(r.strength, 2),
            }
            for r in f.rules
            if r.fired
        ],
        "rules_not_fired": [f"{r.rule} {r.name}" for r in f.rules if not r.fired],
        "sl_hunts_recent": [
            {
                "day": rel(h.day),
                "time": f"{h.break_time:%H:%M}",
                "level": px(h.level),
                "level_kinds": relabel(", ".join(h.level_kinds)),
                "side": "below support (buyers' SLs taken)"
                if h.side == "below"
                else "above resistance (sellers' SLs taken)",
                "extreme": px(h.extreme),
                "back_at": f"{h.reclaim_time:%H:%M}",
            }
            for h in f.hunts
        ],
        "swing_legs_recent": [
            {
                "from_day": rel(lg.start.date()),
                "from_time": f"{lg.start:%H:%M}",
                "from": px(lg.start_price),
                "to_day": rel(lg.end.date()),
                "to_time": f"{lg.end:%H:%M}",
                "to": px(lg.end_price),
                "size": px(lg.size),
                "max_pullback_pct": round(lg.max_retrace * 100),
                "still_running": not lg.confirmed,
            }
            for lg in f.legs[-6:]
        ],
        "consolidation_boxes": [
            {
                "day": rel(b.day),
                "from": f"{b.start:%H:%M}",
                "to": f"{b.end:%H:%M}",
                "low": px(b.low),
                "high": px(b.high),
                "breakout": b.breakout,
            }
            for b in f.boxes
        ],
        "open_gaps": [
            {
                "direction": g.direction,
                "formed": rel(g.formed),
                "low": px(g.low),
                "high": px(g.high),
                "filled_pct": g.filled_pct,
                "position": g.position,
            }
            for g in f.gaps
        ],
        "candidate_levels": [{"id": cd.id, "price": cd.price, "what": cd.label} for cd in cands],
        "plan_limits": limits.__dict__,
    }
    body = json.dumps(data, indent=1, default=str)
    text = "Facts for the session that just closed (D0). Write the plan for the next session.\n\n" + body
    return Payload(text, cands, limits, factor)
