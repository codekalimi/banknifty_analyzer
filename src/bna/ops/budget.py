"""AI spend: every Claude call is recorded in data/journal.sqlite, and checked against the budget first.

Pools (settings.budget): 'live' calls may use the whole monthly budget; 'research' calls (AI
backtests, experiments) are capped at monthly - live_reserved, so they can never eat the live reserve.
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from bna.config import ModelPrice, Settings

log = logging.getLogger(__name__)
Purpose = Literal["live", "research"]


class BudgetExceededError(RuntimeError):
    pass


def cost_usd(
    price: ModelPrice, input_tokens: int, output_tokens: int, cache_read: int, cache_write: int
) -> float:
    return (
        input_tokens * price.input
        + output_tokens * price.output
        + cache_read * price.cache_read
        + cache_write * price.cache_write
    ) / 1_000_000


class Ledger:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as c, c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS ai_calls (
                    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, month TEXT NOT NULL, purpose TEXT NOT NULL,
                    model TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER, cache_read INTEGER,
                    cache_write INTEGER, cost_usd REAL NOT NULL, request_id TEXT, note TEXT)"""
            )

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path)
        c.execute("PRAGMA journal_mode=WAL")
        return c

    def record(
        self,
        purpose: Purpose,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_read: int,
        cache_write: int,
        cost: float,
        request_id: str | None,
        note: str = "",
    ) -> None:
        now = datetime.now(UTC)
        with closing(self._conn()) as c, c:
            c.execute(
                "INSERT INTO ai_calls (ts, month, purpose, model, input_tokens, output_tokens, cache_read,"
                " cache_write, cost_usd, request_id, note) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    now.isoformat(),
                    now.strftime("%Y-%m"),
                    purpose,
                    model,
                    input_tokens,
                    output_tokens,
                    cache_read,
                    cache_write,
                    cost,
                    request_id,
                    note,
                ),
            )

    def month_spend(self, purpose: Purpose | None = None, month: str | None = None) -> float:
        m = month or datetime.now(UTC).strftime("%Y-%m")
        q = "SELECT COALESCE(SUM(cost_usd), 0) FROM ai_calls WHERE month = ?"
        args: list[str] = [m]
        if purpose:
            q += " AND purpose = ?"
            args.append(purpose)
        with closing(self._conn()) as c:
            return float(c.execute(q, args).fetchone()[0])

    def month_summary(self, month: str | None = None) -> list[tuple[str, str, int, float]]:
        m = month or datetime.now(UTC).strftime("%Y-%m")
        with closing(self._conn()) as c:
            rows = c.execute(
                "SELECT purpose, model, COUNT(*), SUM(cost_usd) FROM ai_calls"
                " WHERE month = ? GROUP BY purpose, model",
                (m,),
            ).fetchall()
        return [(r[0], r[1], int(r[2]), float(r[3])) for r in rows]


def ledger_for(settings: Settings) -> Ledger:
    return Ledger(settings.data_dir / "journal.sqlite")


def check(settings: Settings, ledger: Ledger, purpose: Purpose, estimate: float) -> None:
    """Raise BudgetExceededError if this call could take the month over its limit."""
    b = settings.budget
    total = ledger.month_spend()
    if total + estimate > b.monthly_usd:
        raise BudgetExceededError(
            f"monthly AI budget ${b.monthly_usd:.0f} would be exceeded (spent ${total:.2f})"
        )
    if purpose == "research":
        spent = ledger.month_spend("research")
        if spent + estimate > b.research_usd:
            raise BudgetExceededError(
                f"research budget ${b.research_usd:.0f} would be exceeded (spent ${spent:.2f})"
            )
    for t in b.alert_thresholds:
        if total < t * b.monthly_usd <= total + estimate:
            log.warning("AI spend crossing %.0f%% of the monthly budget ($%.2f)", t * 100, total + estimate)
