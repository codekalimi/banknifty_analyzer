"""What the AI returns (structured output), the code checks on it, and conversion to a Plan.

The AI writes prices in payload space (possibly scaled for backtests); `to_plan` converts back.
Guards reject plans whose entries/targets are not at real candidate levels, whose stops are
on the wrong side or too tight/wide, or whose times break the limits.
"""

from __future__ import annotations

from datetime import time
from typing import Literal

from pydantic import BaseModel, ValidationError

from bna.agent.payload import Payload
from bna.agent.schemas import KeyLevel, Plan, Scenario
from bna.engine.facts import Facts


class AIAnswers(BaseModel):
    who_entered_last: str
    where_are_the_stops: str
    operator: str
    close_and_booking: str
    breakout_status: str
    special_day: str
    crowd_expectation: str


class AIScenario(BaseModel):
    action: Literal["buy", "sell", "none"]
    entry_type: Literal["limit", "stop", "opening_range"]
    entry: float | None
    stop: float | None
    target: float | None
    or_bars: int | None
    entry_until: str
    note: str
    rules: list[str]


class AIKeyLevel(BaseModel):
    price: float
    role: Literal["support", "resistance", "operator", "gap", "target", "invalidation"]
    note: str


class AIPlanOut(BaseModel):
    answers: AIAnswers
    bias: Literal["bullish", "bearish", "neutral"]
    confidence: float
    key_levels: list[AIKeyLevel]
    gap_up: AIScenario
    flat: AIScenario
    gap_down: AIScenario
    invalidation: str
    rules_used: list[str]
    reasoning: str


def check(out: AIPlanOut, pl: Payload) -> list[str]:
    """Problems with the AI plan, in plain words (empty = OK). Prices are in payload space."""
    lim = pl.limits
    levels = [c.price for c in pl.candidates]
    problems: list[str] = []
    if not 0 <= out.confidence <= 1:
        problems.append(f"confidence must be between 0 and 1, got {out.confidence}")

    def near(x: float) -> bool:
        return any(abs(x - lv) <= lim.level_tolerance for lv in levels)

    for name, sc in (("gap_up", out.gap_up), ("flat", out.flat), ("gap_down", out.gap_down)):
        if sc.action == "none":
            continue
        try:
            until = time.fromisoformat(sc.entry_until)
        except ValueError:
            problems.append(f"{name}: entry_until must be HH:MM, got {sc.entry_until!r}")
            until = time(13, 30)
        if until > time.fromisoformat(lim.entry_until):
            problems.append(f"{name}: entry_until {sc.entry_until} is after the limit {lim.entry_until}")
        if sc.target is None:
            problems.append(f"{name}: target is required")
            continue
        if not near(sc.target):
            problems.append(
                f"{name}: target {sc.target} is not within {lim.level_tolerance} of a candidate level"
            )
        if sc.entry_type == "opening_range":
            if sc.or_bars != lim.or_bars:
                problems.append(f"{name}: opening_range must use or_bars = {lim.or_bars}")
            continue
        if sc.entry is None or sc.stop is None:
            problems.append(f"{name}: entry and stop are required for {sc.entry_type}")
            continue
        up = sc.action == "buy"
        if up and not sc.stop < sc.entry < sc.target:
            problems.append(
                f"{name}: a buy needs stop < entry < target ({sc.stop} / {sc.entry} / {sc.target})"
            )
        if not up and not sc.target < sc.entry < sc.stop:
            problems.append(
                f"{name}: a sell needs target < entry < stop ({sc.target} / {sc.entry} / {sc.stop})"
            )
        if not near(sc.entry):
            problems.append(
                f"{name}: entry {sc.entry} is not within {lim.level_tolerance} of a candidate level"
            )
        risk = abs(sc.entry - sc.stop)
        if not lim.min_risk <= risk <= lim.max_risk:
            problems.append(f"{name}: risk {risk:.0f} must be between {lim.min_risk} and {lim.max_risk}")
        reward = abs(sc.target - sc.entry)
        if risk and reward / risk < 0.8:
            problems.append(f"{name}: reward {reward:.0f} is less than 0.8x the risk {risk:.0f}")
    return problems


def to_plan(out: AIPlanOut, f: Facts, pl: Payload, model: str) -> Plan:
    """Convert to a Plan in real prices (raises ValueError if a scenario is inconsistent)."""
    d = pl.factor

    def real(x: float | None) -> float | None:
        return None if x is None else round(x / d, 1)

    def scen(s: AIScenario) -> Scenario:
        if s.action == "none":
            return Scenario(action="none", note=s.note, rules=s.rules)
        return Scenario(
            action=s.action,
            entry_type=s.entry_type,
            entry=real(s.entry) if s.entry_type != "opening_range" else None,
            stop=real(s.stop) if s.entry_type != "opening_range" else None,
            target=real(s.target),
            or_bars=s.or_bars if s.entry_type == "opening_range" else None,
            entry_until=time.fromisoformat(s.entry_until),
            note=s.note,
            rules=s.rules,
        )

    try:
        return Plan(
            source="ai",
            policy=model,
            made_on=f.as_of,
            for_day=f.calendar.next_trading_day,
            prev_close=f.today.close,
            flat_band=round(pl.limits.flat_band / d, 1),
            bias=out.bias,
            confidence=min(max(out.confidence, 0.0), 1.0),
            key_levels=[
                KeyLevel(price=real(k.price) or 0.0, role=k.role, note=k.note) for k in out.key_levels
            ],
            scenarios={"gap_up": scen(out.gap_up), "flat": scen(out.flat), "gap_down": scen(out.gap_down)},
            invalidation=out.invalidation,
            rules_used=out.rules_used,
            reasoning=out.reasoning,
        )
    except ValidationError as e:
        raise ValueError(str(e)) from e
