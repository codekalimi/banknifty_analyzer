"""5-minute candles with volume and OI, built from Kite's ticks for the OI contracts.

It starts from the candles fetched at start-up (the previous close onward, as `bna oi live` saves
them) and keeps them current from the stream, so the OI view needs no more Kite downloads.
The result is saved in the same file and layout (data/oi_live/<day>.parquet).

Volume: Kite sends the day's running total with each tick; each candle gets the increase
while it was the current candle. OI: the last value seen in the candle.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from bna.data.live_oi import Contract, save_live, tidy
from bna.live.watcher import SESSION_END, SESSION_START

Key = tuple[str, str, float]  # name, kind, strike


def slot(ts: datetime, minutes: int = 5) -> datetime:
    start = datetime.combine(ts.date(), SESSION_START)
    return start + timedelta(minutes=minutes * int((ts - start).total_seconds() // (60 * minutes)))


class OiRecorder:
    def __init__(self, contracts: list[Contract], seed: pd.DataFrame | None = None) -> None:
        self.by_token = {k.token: k for k in contracts}
        # per contract: ts -> [open, high, low, close, volume, oi]
        self.bars: dict[int, dict[datetime, list[float]]] = {k.token: {} for k in contracts}
        self.cum: dict[int, float] = {}  # last running day volume seen per token
        self.ticks = 0
        if seed is not None and len(seed):
            self.seed(seed)

    def _key(self, k: Contract) -> Key:
        return (k.name, k.kind, float(k.strike))

    def seed(self, df: pd.DataFrame) -> None:
        """Load (or refresh) candles from Kite's history; the stream carries on from there."""
        tokens = {self._key(k): t for t, k in self.by_token.items()}
        latest = {t: max(rows) if rows else None for t, rows in self.bars.items()}
        for r in df.to_dict("records"):
            t = tokens.get((str(r["name"]), str(r["kind"]), float(r["strike"])))
            if t is None:
                continue
            rows = self.bars[t]
            ts = pd.Timestamp(r["ts"]).to_pydatetime()
            old = rows.get(ts)
            new = [float(r[c]) for c in ("open", "high", "low", "close", "volume", "oi")]
            if old is not None and ts == latest[t]:
                # the forming candle: keep what the ticks saw too
                new[1], new[2] = max(new[1], old[1]), min(new[2], old[2])
                new[3], new[4], new[5] = old[3], max(new[4], old[4]), old[5]
            rows[ts] = new

    def add(self, token: int, ts: datetime, price: float, volume: float | None, oi: float | None) -> bool:
        rows = self.bars.get(token)
        if rows is None or not (SESSION_START <= ts.time() < SESSION_END):
            return False
        self.ticks += 1
        s = slot(ts)
        last_cum = self.cum.get(token)
        delta = 0.0
        if volume is not None:
            if last_cum is not None and volume >= last_cum:
                delta = volume - last_cum
            self.cum[token] = volume
        latest = max(rows) if rows else None
        if latest is not None and s < latest:
            rows[latest][4] += delta  # a late tick: its candle has closed; keep the volume in the total
            return False
        r = rows.get(s)
        if r is None:
            prev_oi = rows[latest][5] if latest is not None else 0.0
            rows[s] = [price, price, price, price, delta, float(oi) if oi else prev_oi]
        else:
            r[1], r[2], r[3] = max(r[1], price), min(r[2], price), price
            r[4] += delta
            if oi:
                r[5] = float(oi)
        return True

    def frame(self) -> pd.DataFrame:
        parts = []
        for t, rows in self.bars.items():
            if not rows:
                continue
            k = self.by_token[t]
            ts = sorted(rows)
            parts.append(
                pd.DataFrame(
                    [rows[x] for x in ts], columns=["open", "high", "low", "close", "volume", "oi"]
                ).assign(ts=ts, name=k.name, kind=k.kind, expiry=k.expiry, strike=float(k.strike))
            )
        return tidy(parts)

    def save(self, data_dir: Path, day: date) -> None:
        save_live(self.frame(), data_dir, day)
