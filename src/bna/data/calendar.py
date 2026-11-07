"""Trading calendar: trading days, holidays and BankNifty expiry days.

Sources:
- Past trading days: the days with BankNifty daily candles (weekday sessions only; weekend
  special sessions and one-hour Muhurat sessions are not regular days).
- Future trading days: weekdays minus NSE's published holidays (calendar/nse_holidays.csv).
- Expiries: rules in calendar/expiry_rules.yaml, each date verified against NSE's F&O bhavcopy
  by `bna calendar build`, which writes calendar/banknifty_expiries.csv.
"""

from __future__ import annotations

import bisect
import calendar as pycal
import itertools
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import pandas as pd
import yaml
from pydantic import BaseModel, field_validator

from bna.config import PROJECT_ROOT
from bna.data.nse import NseFetcher
from bna.data.store import CandleStore

log = logging.getLogger(__name__)

CALENDAR_DIR = PROJECT_ROOT / "calendar"
RULES_FILE = CALENDAR_DIR / "expiry_rules.yaml"
EXPIRIES_FILE = CALENDAR_DIR / "banknifty_expiries.csv"
HOLIDAYS_FILE = CALENDAR_DIR / "nse_holidays.csv"
WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4}
MUHURAT_MAX_BARS = (
    15  # a weekday with this few 5-minute bars in total is a special session, not a trading day
)

Kind = Literal["weekly", "monthly"]


class Regime(BaseModel):
    model_config = {"extra": "forbid", "populate_by_name": True}
    from_: date
    to: date | None = None
    weekday: Literal["mon", "tue", "wed", "thu", "fri"]
    source: str

    def __init__(self, **data: object) -> None:
        if "from" in data:
            data["from_"] = data.pop("from")
        super().__init__(**data)

    def covers(self, d: date) -> bool:
        return self.from_ <= d and (self.to is None or d <= self.to)


class ExpiryRules(BaseModel):
    model_config = {"extra": "forbid"}
    monthly: list[Regime]
    weekly: list[Regime]

    @field_validator("monthly", "weekly")
    @classmethod
    def _no_overlap(cls, v: list[Regime]) -> list[Regime]:
        for a, b in itertools.pairwise(v):
            if a.to is None or a.to >= b.from_:
                raise ValueError(f"regimes overlap or are unordered: {a.from_}..{a.to} and {b.from_}")
        return v


def load_rules(path: Path = RULES_FILE) -> ExpiryRules:
    return ExpiryRules.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


# ---------------------------------------------------------------- trading days


def past_trading_days(store: CandleStore, symbol: str = "BANKNIFTY") -> list[date]:
    daily = store.read(symbol, "day")
    days = {d for d in daily["ts"].dt.date if d.weekday() < 5}
    intra = store.read(symbol, "5minute")
    if not intra.empty:
        counts = intra.groupby(intra["ts"].dt.date).size()
        days -= {d for d, n in counts.items() if n <= MUHURAT_MAX_BARS}
    return sorted(days)


def load_holidays(path: Path | None = None) -> dict[date, str]:
    path = path or HOLIDAYS_FILE
    if not path.exists():
        return {}
    df = pd.read_csv(path)
    return {date.fromisoformat(d): desc for d, desc in zip(df["date"], df["description"], strict=True)}


def future_trading_days(after: date, until: date, holidays: dict[date, str]) -> list[date]:
    out, d = [], after + timedelta(days=1)
    while d <= until:
        if d.weekday() < 5 and d not in holidays:
            out.append(d)
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------- expiry generation


@dataclass(frozen=True)
class Expiry:
    day: date
    kind: Kind
    nominal: date  # rule date before holiday adjustment
    source: str


def _last_weekday(year: int, month: int, wd: int) -> date:
    last = date(year, month, pycal.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - wd) % 7)


def _adjust(nominal: date, trading: list[date]) -> date:
    """Holiday -> previous trading day."""
    i = bisect.bisect_right(trading, nominal)
    if i == 0:
        return nominal
    return trading[i - 1]


def generate_expiries(rules: ExpiryRules, trading: list[date], start: date, end: date) -> list[Expiry]:
    out: dict[date, Expiry] = {}
    monthly_weeks: set[tuple[int, int]] = set()
    y, m = start.year, start.month
    while date(y, m, 1) <= end:
        for r in rules.monthly:
            nominal = _last_weekday(y, m, WEEKDAYS[r.weekday])
            if r.covers(nominal):
                day = _adjust(nominal, trading)
                if start <= day <= end:
                    out[day] = Expiry(day, "monthly", nominal, r.source)
                monthly_weeks.add(nominal.isocalendar()[:2])
                monthly_weeks.add(day.isocalendar()[:2])
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    for r in rules.weekly:
        d = r.from_ + timedelta(days=(WEEKDAYS[r.weekday] - r.from_.weekday()) % 7)
        last = min(r.to or end, end)
        while d <= last:
            if d.isocalendar()[:2] not in monthly_weeks:
                day = _adjust(d, trading)
                if start <= day <= end and day not in out:
                    out[day] = Expiry(day, "weekly", d, r.source)
            d += timedelta(days=7)
    return [out[k] for k in sorted(out)]


# ---------------------------------------------------------------- verification against NSE


@dataclass
class Verification:
    expiry: Expiry
    status: Literal["verified", "mismatch", "no_file", "future", "kite_confirmed"]
    detail: str = ""


def verify(expiries: Iterable[Expiry], fetcher: NseFetcher, last_data_day: date) -> list[Verification]:
    """For each expiry day, NSE's bhavcopy of that day must list BANKNIFTY contracts expiring that day."""
    out: list[Verification] = []
    for e in expiries:
        if e.day > last_data_day:
            out.append(Verification(e, "future"))
            continue
        df = fetcher.fo_contracts(e.day)
        if df is None:
            out.append(Verification(e, "no_file", "NSE has no bhavcopy for this day"))
            continue
        todays = df[df["expiry"] == e.day]
        insts = set(todays["instrument"])
        if e.kind == "monthly" and "FUTIDX" not in insts:
            listed = sorted(set(df["expiry"]))[:4]
            out.append(Verification(e, "mismatch", f"no future expiring today; listed expiries: {listed}"))
        elif e.kind == "weekly" and "OPTIDX" not in insts:
            listed = sorted(x for x in set(df["expiry"]) if x >= e.day)[:4]
            out.append(Verification(e, "mismatch", f"no option expiring today; listed expiries: {listed}"))
        else:
            out.append(Verification(e, "verified", ",".join(sorted(insts))))
    return out


def kite_expiries(data_dir: Path, symbol: str = "BANKNIFTY") -> set[date]:
    """Expiry dates of currently listed contracts, from the latest cached Kite NFO instrument list."""
    files = sorted((data_dir / "instruments").glob("NFO_*.csv"))
    if not files:
        return set()
    df = pd.read_csv(files[-1], usecols=["name", "expiry"])
    return {date.fromisoformat(str(x)) for x in df[df["name"] == symbol]["expiry"].dropna().unique()}


def check_future(results: list[Verification], listed: set[date]) -> None:
    """Future expiries vs Kite's live contracts.

    Kite lists the next three monthly contracts plus a few quarterlies. Up to the third listed
    expiry (+7 days) every generated date must be listed; after that, a date is only judged when
    Kite lists a contract within 7 days of it (a quarterly).
    """
    if not listed:
        return
    ordered = sorted(listed)
    dense_until = ordered[min(2, len(ordered) - 1)] + timedelta(days=7)
    for v in results:
        if v.status != "future":
            continue
        d = v.expiry.day
        near = [x for x in ordered if abs((x - d).days) <= 7]
        if d in listed:
            v.status, v.detail = "kite_confirmed", "listed by Kite"
        elif d <= dense_until or near:
            shown = ", ".join(x.isoformat() for x in near) or "nothing"
            v.status, v.detail = "mismatch", f"Kite lists {shown} instead (holiday missing from the file?)"


def write_expiries(results: list[Verification], path: Path | None = None) -> None:
    path = path or EXPIRIES_FILE
    rows = [
        {
            "date": v.expiry.day.isoformat(),
            "weekday": v.expiry.day.strftime("%a"),
            "kind": v.expiry.kind,
            "nominal": v.expiry.nominal.isoformat(),
            "holiday_shifted": v.expiry.day != v.expiry.nominal,
            "status": v.status,
            "source": v.expiry.source,
        }
        for v in results
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(path, index=False)


# ---------------------------------------------------------------- runtime API


@dataclass(frozen=True)
class ExpiryInfo:
    day: date
    kind: Kind
    status: str


class TradingCalendar:
    """What the rest of the system asks: is it a trading day? is it expiry? how far to the next one?"""

    def __init__(
        self, trading_days: list[date], expiries: list[ExpiryInfo], holidays: dict[date, str]
    ) -> None:
        self.days = sorted(set(trading_days))
        self._dayset = set(self.days)
        self.expiries = sorted(expiries, key=lambda e: e.day)
        self._exp = {e.day: e for e in self.expiries}
        self._exp_days = [e.day for e in self.expiries]
        self.holidays = holidays

    @classmethod
    def load(cls, data_dir: Path, until: date | None = None) -> TradingCalendar:
        store = CandleStore(data_dir)
        past = past_trading_days(store)
        hol = load_holidays()
        last = past[-1] if past else date.today()
        future = future_trading_days(last, until or last + timedelta(days=400), hol)
        exp: list[ExpiryInfo] = []
        if EXPIRIES_FILE.exists():
            df = pd.read_csv(EXPIRIES_FILE)
            exp = [
                ExpiryInfo(date.fromisoformat(d), k, s)
                for d, k, s in zip(df["date"], df["kind"], df["status"], strict=True)
            ]
        return cls(past + future, exp, hol)

    def is_trading_day(self, d: date) -> bool:
        return d in self._dayset

    def next_trading_day(self, d: date) -> date | None:
        i = bisect.bisect_right(self.days, d)
        return self.days[i] if i < len(self.days) else None

    def prev_trading_day(self, d: date) -> date | None:
        i = bisect.bisect_left(self.days, d)
        return self.days[i - 1] if i > 0 else None

    def expiry(self, d: date) -> ExpiryInfo | None:
        return self._exp.get(d)

    def next_expiry(self, d: date, include_today: bool = True) -> ExpiryInfo | None:
        i = bisect.bisect_left(self._exp_days, d) if include_today else bisect.bisect_right(self._exp_days, d)
        return self.expiries[i] if i < len(self.expiries) else None

    def trading_days_to_expiry(self, d: date) -> int | None:
        """0 on expiry day, 1 the trading day before, ..."""
        e = self.next_expiry(d)
        if e is None:
            return None
        return bisect.bisect_left(self.days, e.day) - bisect.bisect_left(self.days, d)
