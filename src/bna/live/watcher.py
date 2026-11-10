"""Live plan alerts: turn price ticks into 5-minute bars and say when a step of the plan happens.

The trade logic is not written a second time here. On every tick the day's plan is played by
the same `simulate()` the backtest uses, on the bars so far (the last one still forming), and
every change of state becomes one alert. So an alert means exactly what the backtest counts:
the same open type, entry, stop, target and 15:15 exit.

Analysis only: alerts never place orders.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta

import pandas as pd

from bna.agent.schemas import Plan
from bna.backtest.simulate import simulate

SESSION_START, SESSION_END = time(9, 15), time(15, 30)
OPEN_LABEL = {"gap_up": "Gap up", "flat": "Flat open", "gap_down": "Gap down"}
SOURCE_LABEL = {"rules": "Rules plan", "ai": "Claude plan"}


@dataclass
class Alert:
    ts: datetime  # market time of the tick that caused it
    source: str  # "rules" or "ai"
    kind: str  # open, armed, entry, target, stop, time_exit, no_entry, skip
    title: str
    body: str
    side: str | None = None  # "buy" / "sell"
    price: float | None = None
    points: float | None = None

    def public(self) -> dict:
        d = asdict(self)
        d["ts"] = self.ts.isoformat()
        return d


class BarBuilder:
    """5-minute bars (09:15, 09:20, ...) from ticks. The last bar may still be forming."""

    def __init__(self, minutes: int = 5) -> None:
        self.minutes = minutes
        self.rows: list[list] = []  # [ts, open, high, low, close]

    def slot(self, ts: datetime) -> datetime:
        start = datetime.combine(ts.date(), SESSION_START)
        k = int((ts - start).total_seconds() // (60 * self.minutes))
        return start + timedelta(minutes=self.minutes * k)

    def seed(self, bars: pd.DataFrame) -> None:
        """Start from candles already fetched (e.g. Kite's 5-minute candles so far today)."""
        self.rows = [[r.ts, r.open, r.high, r.low, r.close] for r in bars.itertuples()]

    def add(self, ts: datetime, price: float) -> bool:
        """Add one tick. Ticks outside 09:15-15:30 are ignored. Returns True if it was used."""
        if not (SESSION_START <= ts.time() < SESSION_END):
            return False
        s = self.slot(ts)
        if self.rows and self.rows[-1][0] == s:
            r = self.rows[-1]
            r[2], r[3], r[4] = max(r[2], price), min(r[3], price), price
        elif not self.rows or s > self.rows[-1][0]:
            self.rows.append([s, price, price, price, price])
        else:
            return False  # an old tick arriving late: the bar is already closed
        return True

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.rows, columns=["ts", "open", "high", "low", "close"])


class PlanWatcher:
    """Follows one plan through the day and returns each new alert once."""

    def __init__(self, plan: Plan, source: str, slippage: float) -> None:
        self.plan, self.source, self.slip = plan, source, slippage
        self.sent: set[str] = set()
        self.state = "Waiting for the open (09:15)."

    def _alert(
        self, out: list[Alert], key: str, now: datetime, kind: str, title: str, body: str, **kw
    ) -> None:
        if key in self.sent:
            return
        self.sent.add(key)
        out.append(
            Alert(
                now, self.source, kind, f"{SOURCE_LABEL.get(self.source, self.source)}: {title}", body, **kw
            )
        )

    def update(self, bars: pd.DataFrame, now: datetime) -> list[Alert]:
        out: list[Alert] = []
        if bars.empty:
            return out
        pl = self.plan
        day_open = float(bars["open"].iloc[0])
        ot = pl.open_type(day_open)
        sc = pl.scenarios[ot]
        gap = day_open - pl.prev_close
        head = f"{OPEN_LABEL[ot]} at {day_open:,.0f} ({gap:+,.0f} vs {pl.prev_close:,.0f})"
        if sc.action == "none":
            self._alert(out, "open", now, "open", head, "The plan says stand aside today.")
            self.state = f"{head}. Stand aside."
            return out
        side = sc.action.upper()
        if sc.entry_type == "opening_range":
            plan_txt = (
                f"{side} on a break of the first {(sc.or_bars or 0) * 5} min range, target {sc.target:,.0f}."
            )
        else:
            how = "at or below" if (sc.action == "buy") == (sc.entry_type == "limit") else "at or above"
            if sc.entry_type == "stop":
                how = "above" if sc.action == "buy" else "below"
            plan_txt = f"{side} {how} {sc.entry:,.0f}, stop {sc.stop:,.0f}, target {sc.target:,.0f}."
        self._alert(out, "open", now, "open", head, f"Plan: {plan_txt}", side=sc.action)
        self.state = f"{head}. Waiting: {plan_txt}"

        r = simulate(pl, bars, self.slip)
        n = sc.or_bars or 0
        if sc.entry_type == "opening_range" and len(bars) > n:
            hi, lo = float(bars["high"].iloc[:n].max()), float(bars["low"].iloc[:n].min())
            trig, stop = (hi, lo) if sc.action == "buy" else (lo, hi)
            if r.outcome == "no_trade" and r.entry_time is None:
                self._alert(
                    out,
                    "skip",
                    now,
                    "skip",
                    "no trade",
                    f"The gap already filled inside the first {n * 5} minutes (target {sc.target:,.0f}).",
                )
                self.state = "No trade: the gap filled inside the opening range."
                return out
            self._alert(
                out,
                "armed",
                now,
                "armed",
                f"{side} trigger set at {trig:,.0f}",
                f"First {n * 5} min range {lo:,.0f}-{hi:,.0f}. {side} when price trades "
                f"{'above' if sc.action == 'buy' else 'below'} {trig:,.0f}. Stop {stop:,.0f}, "
                f"target {sc.target:,.0f}. No entry after {sc.entry_until:%H:%M}.",
                side=sc.action,
                price=trig,
            )
            self.state = f"Armed: {side} past {trig:,.0f}, stop {stop:,.0f}, target {sc.target:,.0f}."
        if r.entry_time is not None and r.entry is not None:
            if r.outcome == "no_trade":
                self._alert(
                    out,
                    "skip",
                    now,
                    "skip",
                    "no trade",
                    "Price opened beyond the stop: the idea is already wrong.",
                )
                self.state = "No trade: opened beyond the stop."
                return out
            self._alert(
                out,
                "entry",
                now,
                "entry",
                f"{side} at {r.entry:,.0f}",
                f"Entry {r.entry:,.0f} at {r.entry_time:%H:%M}. Stop {r.stop:,.0f}, target {r.target:,.0f}. "
                f"Exit by {sc.exit_at:%H:%M}.",
                side=sc.action,
                price=r.entry,
            )
            self.state = f"In trade: {side} {r.entry:,.0f}, stop {r.stop:,.0f}, target {r.target:,.0f}."
        if r.outcome in ("target", "stop") and r.exit is not None:
            word = "Target hit" if r.outcome == "target" else "Stop hit"
            self._alert(
                out,
                r.outcome,
                now,
                r.outcome,
                f"{word} at {r.exit:,.0f}",
                f"{side} {r.entry:,.0f} -> {r.exit:,.0f}: {r.points:+,.0f} pts ({r.r:+.2f}R).",
                side=sc.action,
                price=r.exit,
                points=r.points,
            )
            self.state = f"Done: {word.lower()}, {r.points:+,.0f} pts."
        elif (
            r.outcome == "time"
            and r.exit_time is not None
            and r.exit_time.time() >= sc.exit_at
            and bars["ts"].iloc[-1] > r.exit_time  # the exit candle has closed (as in the backtest)
        ):
            self._alert(
                out,
                "time_exit",
                now,
                "time_exit",
                f"Exit at {sc.exit_at:%H:%M}, {r.exit:,.0f}",
                f"{side} {r.entry:,.0f} -> {r.exit:,.0f}: {r.points:+,.0f} pts ({r.r:+.2f}R).",
                side=sc.action,
                price=r.exit,
                points=r.points,
            )
            self.state = f"Done: time exit, {r.points:+,.0f} pts."
        elif r.outcome == "no_fill" and now.time() > sc.entry_until:
            self._alert(
                out,
                "no_entry",
                now,
                "no_entry",
                "no entry today",
                f"The entry wasn't reached by {sc.entry_until:%H:%M}.",
            )
            self.state = "Done: no entry today."
        return out
