"""Fact-engine parameters (rules/rules_vNNN.yaml), typed and validated."""

from __future__ import annotations

import re
from datetime import time
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from bna.config import PROJECT_ROOT

RULES_DIR = PROJECT_ROOT / "rules"


class _S(BaseModel):
    model_config = {"extra": "forbid", "frozen": True}


class Swings(_S):
    swing_pct: float = Field(gt=0)
    lookback_days: int = Field(ge=2)


class Distance(_S):
    distance_pts: float = Field(gt=0)
    fast_pts_per_bar: float = Field(gt=0)


class Close(_S):
    near_extreme: float = Field(gt=0.5, lt=1)


class Sideways(_S):
    range_ratio: float = Field(gt=0)
    lookback_days: int = Field(ge=5)
    close_side_low: float = Field(gt=0, lt=0.5)
    close_side_high: float = Field(gt=0.5, lt=1)


class Boxes(_S):
    min_bars: int = Field(ge=3)
    max_height_pts: float = Field(gt=0)
    breakout_confirm_pts: float = Field(ge=0)


class Levels(_S):
    lookback_days: int = Field(ge=1)
    merge_pts: float = Field(ge=0)
    round_step: float = Field(gt=0)


class Hunts(_S):
    min_depth_pts: float = Field(gt=0)
    max_depth_pts: float = Field(gt=0)
    reclaim_bars: int = Field(ge=1)
    rearm_bars: int = Field(ge=1)
    armed_bars: int = Field(ge=1)
    report_days: int = Field(ge=1)


class Open(_S):
    flat_pts: float = Field(ge=0)
    big_gap_pts: float = Field(gt=0)


class SupportClose(_S):
    near_pts: float = Field(gt=0)
    max_break_pts: float = Field(ge=0)


class Rejection(_S):
    near_pts: float = Field(gt=0)
    close_away_pts: float = Field(gt=0)


class DoubleTop(_S):
    tolerance_pts: float = Field(gt=0)
    lookback_days: int = Field(ge=2)


class Streak(_S):
    min_days: int = Field(ge=2)
    breakdown_lookback_days: int = Field(ge=2)


class Gaps(_S):
    lookback_days: int = Field(ge=1)
    max_distance_pct: float = Field(gt=0)


class Fib(_S):
    ratio: float = Field(gt=0, lt=1)


class Plan(_S):
    stop_buffer_pts: float = Field(gt=0)
    min_entry_gap_pts: float = Field(ge=0)
    min_risk_pts: float = Field(gt=0)
    max_risk_pts: float = Field(gt=0)
    target_r: float = Field(gt=0)
    min_target_r: float = Field(gt=0)
    target_before_pts: float = Field(ge=0)
    opening_range_bars: int = Field(ge=1)
    or_stop_buffer_pts: float = Field(ge=0)
    trap_or_bars: int = Field(default=3, ge=1)  # trap_v1: bars before trading against the gap
    entry_until: time
    exit_at: time
    slippage_pts: float = Field(ge=0)
    level_search_pct: float = Field(gt=0)


class Params(_S):
    version: int
    reference_price: float = Field(gt=0)
    swings: Swings
    distance: Distance
    close: Close
    sideways: Sideways
    boxes: Boxes
    levels: Levels
    hunts: Hunts
    open: Open
    support_close: SupportClose
    rejection: Rejection
    double_top: DoubleTop
    streak: Streak
    gaps: Gaps
    fib: Fib
    plan: Plan

    def scale(self, price: float) -> float:
        """Multiplier for point values at this price level."""
        return price / self.reference_price


def latest_rules_file(directory: Path = RULES_DIR) -> Path:
    files = sorted(directory.glob("rules_v*.yaml"), key=lambda p: int(re.findall(r"\d+", p.stem)[0]))
    if not files:
        raise FileNotFoundError(f"no rules_vNNN.yaml in {directory}")
    return files[-1]


def load_params(path: Path | None = None) -> Params:
    path = path or latest_rules_file()
    return Params.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
