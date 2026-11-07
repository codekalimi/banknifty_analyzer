"""The plan: what to do tomorrow for a gap up, a flat open and a gap down (R49).

The same schema is produced by the rules-only planner and by the AI analyst, and the same
simulator scores both, so they can be compared fairly. Every price must be a number the
simulator can execute; the reasoning text is for the trader.
"""

from __future__ import annotations

from datetime import date, time
from typing import Literal

from pydantic import BaseModel, Field, model_validator

OpenType = Literal["gap_up", "flat", "gap_down"]
Bias = Literal["bullish", "bearish", "neutral"]


class KeyLevel(BaseModel):
    price: float
    role: Literal["support", "resistance", "operator", "gap", "target", "invalidation"]
    note: str = ""


class Scenario(BaseModel):
    """One executable idea. action 'none' = stand aside (R50)."""

    action: Literal["buy", "sell", "none"]
    entry_type: Literal["limit", "stop", "opening_range"] = "limit"
    # limit: buy at/below (sell at/above) entry. stop: buy above (sell below) entry.
    # opening_range: wait `or_bars` bars, then buy above the range high / sell below the range low;
    #                entry/stop are computed from the range at run time.
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    or_bars: int | None = None
    entry_until: time = time(13, 30)
    exit_at: time = time(15, 15)
    note: str = ""
    rules: list[str] = []

    @model_validator(mode="after")
    def _consistent(self) -> Scenario:
        if self.action == "none":
            return self
        if self.entry_type == "opening_range":
            if not self.or_bars or self.target is None:
                raise ValueError("opening_range needs or_bars and a target")
            return self
        if self.entry is None or self.stop is None or self.target is None:
            raise ValueError("entry, stop and target are required")
        if self.action == "buy" and not (self.stop < self.entry < self.target):
            raise ValueError(
                f"buy needs stop < entry < target, got {self.stop} / {self.entry} / {self.target}"
            )
        if self.action == "sell" and not (self.target < self.entry < self.stop):
            raise ValueError(
                f"sell needs target < entry < stop, got {self.target} / {self.entry} / {self.stop}"
            )
        return self


class Plan(BaseModel):
    source: Literal["rules_only", "ai", "manual", "baseline"]
    policy: str = "v1"
    made_on: date  # facts as of this close
    for_day: date | None  # the next trading day
    prev_close: float
    flat_band: float  # |open - prev_close| within this = flat
    bias: Bias
    confidence: float = Field(ge=0, le=1)
    key_levels: list[KeyLevel] = []
    scenarios: dict[OpenType, Scenario]
    invalidation: str = ""
    rules_used: list[str] = []
    reasoning: str = ""

    def open_type(self, day_open: float) -> OpenType:
        g = day_open - self.prev_close
        return "flat" if abs(g) <= self.flat_band else "gap_up" if g > 0 else "gap_down"
