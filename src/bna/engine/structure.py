"""Market-structure measurements shared by the detectors.

All functions are pure: candles in, plain dataclasses out. Prices are index points; times are
IST exchange time. Point thresholds are passed already scaled to the current price level.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

import numpy as np
import pandas as pd

# ------------------------------------------------------------------ swings and legs


@dataclass(frozen=True)
class Pivot:
    ts: datetime
    price: float
    kind: Literal["H", "L"]
    idx: int
    confirmed: bool = True


@dataclass(frozen=True)
class Leg:
    start: Pivot
    end: Pivot
    size: float  # signed: + up, - down
    bars: int
    speed: float  # |size| per bar
    max_retrace: float  # largest pullback inside the leg, as a fraction of |size|

    @property
    def direction(self) -> Literal["up", "down"]:
        return "up" if self.size > 0 else "down"


def zigzag(bars: pd.DataFrame, threshold: float) -> list[Pivot]:
    """Swing pivots: a high/low is confirmed once price reverses by `threshold` points.

    The last pivot is the current extreme and is marked unconfirmed.
    """
    n = len(bars)
    if n == 0:
        return []
    hi, lo = bars["high"].to_numpy(), bars["low"].to_numpy()
    ts = list(bars["ts"])
    pivots: list[Pivot] = []
    mode: str | None = None
    max_i = min_i = 0
    for i in range(1, n):
        if mode is None:
            if hi[i] > hi[max_i]:
                max_i = i
            if lo[i] < lo[min_i]:
                min_i = i
            if hi[max_i] - lo[min_i] >= threshold:
                if min_i < max_i:
                    pivots.append(Pivot(ts[min_i], float(lo[min_i]), "L", min_i))
                    mode, max_i = "up", max_i
                else:
                    pivots.append(Pivot(ts[max_i], float(hi[max_i]), "H", max_i))
                    mode, min_i = "down", min_i
            continue
        if mode == "up":
            if hi[i] >= hi[max_i]:
                max_i = i
            elif lo[i] <= hi[max_i] - threshold:
                pivots.append(Pivot(ts[max_i], float(hi[max_i]), "H", max_i))
                mode, min_i = "down", i
        else:
            if lo[i] <= lo[min_i]:
                min_i = i
            elif hi[i] >= lo[min_i] + threshold:
                pivots.append(Pivot(ts[min_i], float(lo[min_i]), "L", min_i))
                mode, max_i = "up", i
    if mode == "up":
        pivots.append(Pivot(ts[max_i], float(hi[max_i]), "H", max_i, confirmed=False))
    elif mode == "down":
        pivots.append(Pivot(ts[min_i], float(lo[min_i]), "L", min_i, confirmed=False))
    return pivots


def legs_from(bars: pd.DataFrame, pivots: list[Pivot]) -> list[Leg]:
    hi, lo = bars["high"].to_numpy(), bars["low"].to_numpy()
    out = []
    for a, b in itertools.pairwise(pivots):
        size = b.price - a.price
        nb = max(b.idx - a.idx, 1)
        seg_hi, seg_lo = hi[a.idx : b.idx + 1], lo[a.idx : b.idx + 1]
        if size > 0:
            retr = float(np.max(np.maximum.accumulate(seg_hi) - seg_lo))
        else:
            retr = float(np.max(seg_hi - np.minimum.accumulate(seg_lo)))
        out.append(Leg(a, b, float(size), nb, abs(size) / nb, retr / abs(size) if size else 0.0))
    return out


# ------------------------------------------------------------------ consolidation boxes


@dataclass(frozen=True)
class Box:
    day: date
    start: datetime
    end: datetime
    low: float
    high: float
    bars: int
    breakout: Literal["up", "down"] | None
    breakout_ts: datetime | None

    @property
    def breakout_level(self) -> float | None:
        if self.breakout == "up":
            return self.high
        if self.breakout == "down":
            return self.low
        return None


def find_boxes(day_bars: pd.DataFrame, max_height: float, min_bars: int, confirm: float) -> list[Box]:
    """Greedy scan for the longest windows whose high-low stays within `max_height`."""
    n = len(day_bars)
    hi, lo, cl = day_bars["high"].to_numpy(), day_bars["low"].to_numpy(), day_bars["close"].to_numpy()
    ts = list(day_bars["ts"])
    boxes: list[Box] = []
    i = 0
    while i < n:
        top, bot, j = hi[i], lo[i], i + 1
        while j < n and max(top, hi[j]) - min(bot, lo[j]) <= max_height:
            top, bot, j = max(top, hi[j]), min(bot, lo[j]), j + 1
        if j - i >= min_bars:
            brk: Literal["up", "down"] | None = None
            brk_ts = None
            for k in range(j, n):
                if cl[k] > top + confirm:
                    brk, brk_ts = "up", ts[k]
                    break
                if cl[k] < bot - confirm:
                    brk, brk_ts = "down", ts[k]
                    break
            boxes.append(Box(ts[i].date(), ts[i], ts[j - 1], float(bot), float(top), j - i, brk, brk_ts))
            i = j
        else:
            i += 1
    return boxes


# ------------------------------------------------------------------ key levels


@dataclass
class Level:
    price: float
    kinds: list[str] = field(default_factory=list)  # e.g. "prev_high", "box_top 29 Oct", "round"

    def add(self, kind: str) -> None:
        if kind not in self.kinds:
            self.kinds.append(kind)


def merge_levels(raw: list[tuple[float, str]], merge: float) -> list[Level]:
    """Cluster nearby prices into zones (price = the strongest member: the first-listed kind wins)."""
    out: list[Level] = []
    for price, kind in sorted(raw, key=lambda x: x[0]):
        if out and price - out[-1].price <= merge:
            out[-1].add(kind)
        else:
            out.append(Level(price, [kind]))
    return out


def round_levels(lo: float, hi: float, step: float) -> list[float]:
    first = np.ceil(lo / step) * step
    return [float(x) for x in np.arange(first, hi + step / 2, step)]


# ------------------------------------------------------------------ SL hunts


@dataclass(frozen=True)
class Hunt:
    level: float
    level_kinds: tuple[str, ...]
    side: Literal["below", "above"]  # below support (buyers' SLs taken) / above resistance (sellers')
    break_ts: datetime
    extreme: float
    depth: float
    reclaim_ts: datetime


def find_hunts(
    day_bars: pd.DataFrame,
    levels: list[Level],
    prev_close: float,
    min_depth: float,
    max_depth: float,
    reclaim_bars: int,
    rearm_bars: int,
    armed_bars: int = 1,
) -> list[Hunt]:
    """A quick break beyond a level that comes straight back (R11).

    The level must first hold: `armed_bars` consecutive closes on the right side of it (an
    opening above yesterday's close counts as held). Wicks that only graze a level don't count.
    """
    lo, hi, cl = day_bars["low"].to_numpy(), day_bars["high"].to_numpy(), day_bars["close"].to_numpy()
    ts = list(day_bars["ts"])
    n = len(day_bars)
    out: list[Hunt] = []
    for lv in levels:
        L = lv.price  # noqa: N806 (L = the level, as in the docs)
        for side in ("below", "above"):
            held = armed_bars if (prev_close > L if side == "below" else prev_close < L) else 0
            k = 0
            while k < n:
                beyond = lo[k] < L - min_depth if side == "below" else hi[k] > L + min_depth
                if held >= armed_bars and beyond:
                    extreme, reclaimed, m = (lo[k], None, k) if side == "below" else (hi[k], None, k)
                    for m in range(k, min(n, k + reclaim_bars + 1)):
                        if side == "below":
                            extreme = min(extreme, lo[m])
                            if L - extreme > max_depth:
                                break
                            if cl[m] > L:
                                reclaimed = m
                                break
                        else:
                            extreme = max(extreme, hi[m])
                            if extreme - L > max_depth:
                                break
                            if cl[m] < L:
                                reclaimed = m
                                break
                    if reclaimed is not None:
                        depth = (L - extreme) if side == "below" else (extreme - L)
                        out.append(
                            Hunt(L, tuple(lv.kinds), side, ts[k], float(extreme), float(depth), ts[reclaimed])
                        )
                        k = reclaimed + rearm_bars
                        held = 0
                        continue
                    k = m + 1
                    held = 0
                    continue
                ok = cl[k] > L if side == "below" else cl[k] < L
                through = cl[k] < L - min_depth if side == "below" else cl[k] > L + min_depth
                # a close AT the level (price testing it) keeps the hold; a close clearly through it resets
                held = held + 1 if ok else 0 if through else held
                k += 1
    return sorted(out, key=lambda h: h.break_ts)


# ------------------------------------------------------------------ open gaps


@dataclass(frozen=True)
class Gap:
    direction: Literal["up", "down"]
    formed: date  # the day that opened with the gap
    low: float  # remaining unfilled zone
    high: float
    original_low: float
    original_high: float

    @property
    def size(self) -> float:
        return self.high - self.low

    @property
    def filled_frac(self) -> float:
        orig = self.original_high - self.original_low
        return 1 - self.size / orig if orig else 1.0


def open_gaps(daily: pd.DataFrame) -> list[Gap]:
    """Unfilled daily gaps (high-to-low), with how much of each is left."""
    hi, lo = daily["high"].to_numpy(dtype=float), daily["low"].to_numpy(dtype=float)
    days = [t.date() for t in daily["ts"]]
    out: list[Gap] = []
    for t in range(1, len(daily)):
        if lo[t] > hi[t - 1]:
            zlo, zhi, direction = float(hi[t - 1]), float(lo[t]), "up"
        elif hi[t] < lo[t - 1]:
            zlo, zhi, direction = float(hi[t]), float(lo[t - 1]), "down"
        else:
            continue
        lo_cur, hi_cur = zlo, zhi
        for u in range(t + 1, len(daily)):
            if direction == "up":
                hi_cur = min(hi_cur, float(lo[u]))  # price coming down eats the gap from the top
            else:
                lo_cur = max(lo_cur, float(hi[u]))  # price coming up eats it from the bottom
            if hi_cur <= lo_cur:
                break
        if hi_cur > lo_cur:
            out.append(Gap(direction, days[t], lo_cur, hi_cur, zlo, zhi))  # type: ignore[arg-type]
    return out
