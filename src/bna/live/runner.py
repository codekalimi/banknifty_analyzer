"""Run the live alerts for one session: Kite's price stream (or a replay) -> watchers -> alert log.

Writes, per session id (the day, or "replay-<day>" for a replay):
  data/alerts/<sid>.jsonl        one line per alert, in order (the browser reads this)
  data/alerts/<sid>.status.json  last price, last tick, each plan's current state
  data/alerts/<sid>.bars.parquet the 5-minute bars built from the ticks (to check against Kite later)
A file data/alerts/<sid>.stop asks the runner to end.

Read-only: Kite's websocket gives prices only. This never places orders.
"""

from __future__ import annotations

import json
import logging
import os
import time as _time
from collections.abc import Callable, Iterator
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd

from bna.agent.rules_only import make_plan
from bna.agent.schemas import Plan
from bna.data.calendar import TradingCalendar
from bna.data.marketview import CandleCache, MarketView
from bna.data.store import CandleStore
from bna.engine.facts import build_facts
from bna.engine.params import Params
from bna.live.watcher import SESSION_END, Alert, BarBuilder, PlanWatcher
from bna.ui import service as sv

log = logging.getLogger(__name__)
BANKNIFTY_TOKEN = 260105  # NSE:NIFTY BANK (fallback if the instrument list can't be read)
Tick = tuple[datetime, float]


def alerts_dir(data_dir: Path) -> Path:
    return data_dir / "alerts"


def session_id(day: date, replay: bool) -> str:
    return f"replay-{day}" if replay else str(day)


def read_alerts(data_dir: Path, sid: str, start: int = 0) -> list[dict]:
    p = alerts_dir(data_dir) / f"{sid}.jsonl"
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()
    return [json.loads(x) for x in lines[start:] if x.strip()]


def read_status(data_dir: Path, sid: str) -> dict | None:
    p = alerts_dir(data_dir) / f"{sid}.status.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def request_stop(data_dir: Path, sid: str) -> None:
    d = alerts_dir(data_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}.stop").write_text("stop", encoding="utf-8")


def plans_for(
    day: date, data_dir: Path, cache: CandleCache, cal: TradingCalendar, p: Params
) -> dict[str, Plan]:
    """The plans made at the previous session's close: the rules plan, and Claude's if saved."""
    prev = cal.prev_trading_day(day)
    if prev is None:
        raise ValueError(f"no trading day before {day}")
    out = {"rules": make_plan(build_facts(MarketView(cache, prev), cal, p), p)}
    saved = sv.saved_for(data_dir, prev)
    if saved is not None:
        out["ai"] = saved.plan
    return out


class Session:
    """Ticks in, alerts out. Kept free of Kite so it can be tested with made-up ticks."""

    def __init__(self, data_dir: Path, sid: str, plans: dict[str, Plan], p: Params, mode: str) -> None:
        self.dir = alerts_dir(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.sid, self.mode = sid, mode
        self.bars = BarBuilder()
        self.watchers = [
            PlanWatcher(pl, src, p.plan.slippage_pts * p.scale(pl.prev_close)) for src, pl in plans.items()
        ]
        self.plans = plans
        self.last: Tick | None = None
        self.ticks = 0
        self.started = datetime.now()
        self.note = ""
        self.extra: dict = {}  # more status fields (the feed's health, the OI recorder)
        self._status_at = 0.0
        for suffix in (".jsonl", ".stop"):
            (self.dir / f"{sid}{suffix}").unlink(missing_ok=True)

    @property
    def stop_file(self) -> Path:
        return self.dir / f"{self.sid}.stop"

    def seed(self, bars: pd.DataFrame, now: datetime) -> list[Alert]:
        """Start from candles fetched at start-up, and send the alerts they already imply."""
        self.bars.seed(bars)
        return self._emit([a for w in self.watchers for a in w.update(self.bars.frame(), now)])

    def backfill(self, bars: pd.DataFrame, now: datetime) -> list[Alert]:
        """Fill a gap in the stream with Kite's candles (after a reconnect); the forming candle keeps
        what the ticks saw. Alerts already sent are not sent again."""
        if bars.empty:
            return []
        rows = {r[0]: r for r in self.bars.rows}
        for r in bars.to_dict("records"):
            ts = pd.Timestamp(r["ts"]).to_pydatetime()
            old = rows.get(ts)
            new = [ts, float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])]
            if old is not None and self.bars.rows and ts == self.bars.rows[-1][0]:
                new = [ts, new[1], max(new[2], old[2]), min(new[3], old[3]), old[4]]
            rows[ts] = new
        self.bars.rows = [rows[k] for k in sorted(rows)]
        return self._emit([a for w in self.watchers for a in w.update(self.bars.frame(), now)])

    def _emit(self, out: list[Alert]) -> list[Alert]:
        if out:
            with (self.dir / f"{self.sid}.jsonl").open("a", encoding="utf-8") as f:
                for a in out:
                    f.write(json.dumps(a.public()) + "\n")
                    log.info("ALERT %s | %s", a.title, a.body)
        return out

    def on_tick(self, ts: datetime, price: float) -> list[Alert]:
        self.ticks += 1
        self.last = (ts, price)
        if not self.bars.add(ts, price):
            return []
        frame = self.bars.frame()
        return self._emit([a for w in self.watchers for a in w.update(frame, ts)])

    def write_status(self, running: bool = True, force: bool = False) -> None:
        if not force and _time.monotonic() - self._status_at < 1.0:
            return
        self._status_at = _time.monotonic()
        st = {
            "sid": self.sid,
            "mode": self.mode,
            "running": running,
            "pid": os.getpid() if running else None,
            "started": self.started.isoformat(),
            "updated": datetime.now().isoformat(),
            "ticks": self.ticks,
            "last_price": self.last[1] if self.last else None,
            "last_tick": self.last[0].isoformat() if self.last else None,
            "bars": len(self.bars.rows),
            "note": self.note,
            **self.extra,
            "plans": [
                {
                    "source": w.source,
                    "bias": w.plan.bias,
                    "made_on": str(w.plan.made_on),
                    "prev_close": w.plan.prev_close,
                    "state": w.state,
                }
                for w in self.watchers
            ],
        }
        tmp = self.dir / f"{self.sid}.status.tmp"
        tmp.write_text(json.dumps(st), encoding="utf-8")
        tmp.replace(self.dir / f"{self.sid}.status.json")

    def save_bars(self) -> None:
        if self.bars.rows:
            self.bars.frame().to_parquet(self.dir / f"{self.sid}.bars.parquet", index=False)

    def run(self, ticks: Iterator[Tick | None], until: Callable[[], bool]) -> None:
        """Consume ticks (None = no tick this second) until `until()` or a stop file."""
        try:
            self.write_status(force=True)
            for t in ticks:
                if t is not None:
                    self.on_tick(*t)
                self.write_status()
                if self.stop_file.exists() or until():
                    break
        finally:
            self.save_bars()
            self.write_status(running=False, force=True)
            self.stop_file.unlink(missing_ok=True)


# ------------------------------------------------------------------ tick sources


def replay_ticks(
    bars: pd.DataFrame, speed: float, sleep: Callable[[float], None] = _time.sleep
) -> Iterator[Tick]:
    """Ticks made from stored 5-minute bars: open, then the nearer extreme, the other, the close.

    speed = how many market seconds pass per real second (60: a 5-minute bar every 5 seconds;
    0: as fast as possible)."""
    cols = [bars[c].astype(float).tolist() for c in ("open", "high", "low", "close")]
    stamps: list[datetime] = [t.to_pydatetime() for t in pd.to_datetime(bars["ts"])]
    for ts, o, h, lo, c in zip(stamps, *cols, strict=True):
        path = [o, lo, h, c] if c >= o else [o, h, lo, c]
        offs = [0, 60, 180, 299]
        prev = 0
        for off, px in zip(offs, path, strict=True):
            if speed > 0:
                sleep((off - prev) / speed)
            prev = off
            yield ts + timedelta(seconds=off), px
        if speed > 0:
            sleep(1 / speed)


def market_over(tz) -> Callable[[], bool]:
    end = (datetime.combine(date.today(), SESSION_END) + timedelta(minutes=1)).time()
    return lambda: datetime.now(tz).time() >= end


def seed_from_kite(client, token: int, day: date, now: datetime) -> pd.DataFrame:
    """Today's 5-minute candles so far, so a start after 09:15 still knows the open and the range."""
    rows = client.historical(token, datetime.combine(day, time(9, 15)), now, "5minute")
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["ts"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
    return df[["ts", "open", "high", "low", "close"]]


def candles_for(store: CandleStore, day: date) -> pd.DataFrame:
    b = store.read("BANKNIFTY", "5minute", day, day + timedelta(days=1))
    return b[b["ts"].dt.date == day].reset_index(drop=True)
