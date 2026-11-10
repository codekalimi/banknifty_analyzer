"""Rules-only planner (policy v1): a mechanical plan from the facts, following the lessons.

Bias:
  R15 sideways day → its side (closed low → buy plan, closed high → sell plan)
  else R20 (held near a broken level → operator exited) → its side
  else R14 operator side (the only rule confirmed out-of-sample, docs/results/)
Scenarios (bullish; bearish is the mirror):
  flat     → buy at the nearest support below the close (R11: stop beyond the hunt depth)
  gap up   → don't chase (R3/R36): buy only if price comes back to today's close
  gap down → the buyers' SLs were just taken (R12): wait 30 minutes, buy the reclaim of the
             opening range high, target the gap fill to today's close (R33)
Targets: the nearest level beyond the entry, a little before it (R10), if it gives >= 1R;
otherwise 1.5R. Risk outside [min, max] → no trade.

Policy trap_v1 (the "trap" idea, R1/R4): same bias and flat-open plan as rules_v1, but on any
gap the side that just piled in is treated as trapped. Gap up → sell the break of the first
15 minutes' low, gap down → buy the break of its high, target the gap fill to today's close
(R33). It trades the gap whatever the bias. See docs/results/2026-11-10_trap_v1.md.
"""

from __future__ import annotations

from collections.abc import Callable

from bna.agent.schemas import Bias, KeyLevel, OpenType, Plan, Scenario
from bna.engine.facts import Facts
from bna.engine.params import Params

BiasFn = Callable[[Facts], tuple[Bias, float, list[str], str]]


def lesson_bias(f: Facts) -> tuple[Bias, float, list[str], str]:
    r15, r20, r14 = f.rule("R15"), f.rule("R20"), f.rule("R14")
    if r15.fired and r15.side != "neutral":
        return r15.side, 0.6, ["R15"], r15.note
    if r20.fired:
        return r20.side, 0.5, ["R20"], r20.note
    if r14.fired and r14.side != "neutral":
        agree = [
            x for x in ("R18", "R21", "R52") if f.rule(x).fired and f.rule(x).side in (r14.side, "neutral")
        ]
        conf = min(0.4 + 0.1 * len(agree), 0.8)
        return r14.side, conf, ["R14", *agree], r14.note
    return "neutral", 0.0, [], "No operator side visible: stand aside (R50)."


def always_long(f: Facts) -> tuple[Bias, float, list[str], str]:
    return "bullish", 0.5, [], "Baseline: always buy."


def follow_yesterday(f: Facts) -> tuple[Bias, float, list[str], str]:
    return ("bullish" if f.today.change > 0 else "bearish"), 0.5, [], "Baseline: same direction as today."


POLICIES: dict[str, BiasFn] = {
    "rules_v1": lesson_bias,
    "trap_v1": lesson_bias,  # same bias; the gap scenarios differ (make_plan)
    "always_long": always_long,
    "follow_yesterday": follow_yesterday,
}


def _levels(f: Facts) -> list[tuple[float, str]]:
    t = f.today
    out = [(t.high, "today's high"), (t.low, "today's low"), (t.close, "today's close")]
    out += [(lv.price, ", ".join(lv.kinds)) for lv in f.levels]
    out += [(b.high, "breakout box top") for b in f.boxes if b.day == f.as_of and b.breakout == "up"]
    out += [(b.low, "breakdown box bottom") for b in f.boxes if b.day == f.as_of and b.breakout == "down"]
    r14 = f.rule("R14")
    if r14.level:
        out.append((r14.level, "operator level (R14)"))
    for g in f.gaps:
        out += [(g.low, f"gap {g.formed:%d %b} edge"), (g.high, f"gap {g.formed:%d %b} edge")]
    return out


def make_plan(f: Facts, p: Params, policy: str = "rules_v1") -> Plan:
    k = f.scale
    pp = p.plan
    bias, conf, used, why = POLICIES[policy](f)
    close = f.today.close
    window = close * pp.level_search_pct / 100
    lv = [(x, n) for x, n in _levels(f) if abs(x - close) <= window]
    buf, gap_min = pp.stop_buffer_pts * k, pp.min_entry_gap_pts * k
    min_r, max_r = pp.min_risk_pts * k, pp.max_risk_pts * k
    before = pp.target_before_pts * k
    none = Scenario(action="none", note="Stand aside.")

    def target_for(entry: float, risk: float, up: bool) -> float:
        beyond = sorted(x for x, _ in lv if (x > entry if up else x < entry))
        if not up:
            beyond = beyond[::-1]
        for x in beyond:
            t = x - before if up else x + before
            if abs(t - entry) >= pp.min_target_r * risk:
                return round(t, 1)
        return round(entry + pp.target_r * risk if up else entry - pp.target_r * risk, 1)

    def at_level(up: bool, rules: list[str], note: str) -> tuple[Scenario, float | None]:
        cands = [x for x, _ in lv if (x <= close - gap_min if up else x >= close + gap_min)]
        if not cands:
            return none, None
        entry = max(cands) if up else min(cands)
        stop = entry - buf if up else entry + buf
        risk = abs(entry - stop)
        if not (min_r <= risk <= max_r):
            return none, None
        sc = Scenario(
            action="buy" if up else "sell",
            entry_type="limit",
            entry=round(entry, 1),
            stop=round(stop, 1),
            target=target_for(entry, risk, up),
            note=note,
            rules=rules,
            entry_until=pp.entry_until,
            exit_at=pp.exit_at,
        )
        return sc, entry

    def at_close(up: bool, support: float | None) -> Scenario:
        if support is None:
            return none
        entry, stop = close, (support - buf if up else support + buf)
        risk = abs(entry - stop)
        if not (min_r <= risk <= max_r):
            return none
        return Scenario(
            action="buy" if up else "sell",
            entry_type="limit",
            entry=round(entry, 1),
            stop=round(stop, 1),
            target=target_for(entry, risk, up),
            rules=["R3", "R36"],
            note="Gap in our favour: don't chase; act only if price comes back to yesterday's close.",
            entry_until=pp.entry_until,
            exit_at=pp.exit_at,
        )

    def fade_gap(up: bool) -> Scenario:
        return Scenario(
            action="buy" if up else "sell",
            entry_type="opening_range",
            or_bars=pp.trap_or_bars,
            target=round(close, 1),
            rules=["R1", "R4", "R33"],
            note="The gap side is trapped: trade the break of the first 15 minutes against the gap, "
            "target the gap fill.",
            entry_until=pp.entry_until,
            exit_at=pp.exit_at,
        )

    def reclaim(up: bool) -> Scenario:
        return Scenario(
            action="buy" if up else "sell",
            entry_type="opening_range",
            or_bars=pp.opening_range_bars,
            target=round(close, 1),
            rules=["R12", "R20", "R33"],
            note="Gap against us took the stops: wait 30 min, trade the reclaim, target the gap fill.",
            entry_until=pp.entry_until,
            exit_at=pp.exit_at,
        )

    if bias == "neutral":
        scen: dict[OpenType, Scenario] = {"gap_up": none, "flat": none, "gap_down": none}
        levels: list[KeyLevel] = []
    else:
        up = bias == "bullish"
        flat, lvl = at_level(
            up,
            ["R11", "R10"],
            "Buy the dip into support; stop beyond the SL-hunt depth."
            if up
            else "Sell the rise into resistance; stop beyond the SL-hunt depth.",
        )
        fav, against = ("gap_up", "gap_down") if up else ("gap_down", "gap_up")
        scen = {"flat": flat, fav: at_close(up, lvl), against: reclaim(up)}  # type: ignore[dict-item]
        levels = [KeyLevel(price=round(lvl, 1), role="support" if up else "resistance")] if lvl else []
        r14 = f.rule("R14")
        if r14.level:
            levels.append(KeyLevel(price=round(r14.level, 1), role="operator", note=r14.note))
    if policy == "trap_v1":
        scen = {**scen, "gap_up": fade_gap(False), "gap_down": fade_gap(True)}
        used = [*used, "R1", "R4"]
    nxt = f.calendar.next_trading_day
    return Plan(
        source="rules_only" if policy in ("rules_v1", "trap_v1") else "baseline",
        policy=policy,
        made_on=f.as_of,
        for_day=nxt,
        prev_close=close,
        flat_band=round(p.open.flat_pts * k, 1),
        bias=bias,
        confidence=conf,
        key_levels=levels,
        scenarios=scen,
        rules_used=used,
        reasoning=why,  # type: ignore[arg-type]
        invalidation=f"A close beyond the operator level {f.rule('R14').level:.0f}."
        if f.rule("R14").level
        else "",
    )
