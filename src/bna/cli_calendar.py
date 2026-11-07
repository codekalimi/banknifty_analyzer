"""`bna calendar ...` commands."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Annotated

import pandas as pd
import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from bna.data import calendar as cal
from bna.data.nse import NseFetcher
from bna.data.store import CandleStore

calendar_app = typer.Typer(help="Trading days, holidays and expiry days.")
console = Console()


def _settings():
    from bna.cli import _settings as load

    return load()


@calendar_app.command("holidays")
def holidays() -> None:
    """Download NSE's trading-holiday list for this year into calendar/nse_holidays.csv (merged)."""
    s = _settings()
    new = NseFetcher(s.data_dir / "nse").holidays()
    old = cal.load_holidays()
    merged = {**{d.isoformat(): v for d, v in old.items()}, **{r["date"]: r["description"] for r in new}}
    df = pd.DataFrame(sorted(merged.items()), columns=["date", "description"])
    df.to_csv(cal.HOLIDAYS_FILE, index=False)
    t = Table(title=f"NSE F&O holidays ({len(new)} downloaded, {len(df)} stored)")
    t.add_column("Date")
    t.add_column("Day")
    t.add_column("Holiday")
    for r in new:
        d = date.fromisoformat(r["date"])
        t.add_row(r["date"], d.strftime("%a"), r["description"])
    console.print(t)


@calendar_app.command("build")
def build(
    start: Annotated[str, typer.Option("--from")] = "2015-01-01",
    ahead_days: Annotated[int, typer.Option(help="How far into the future to list expiries")] = 400,
) -> None:
    """Generate expiry days from the rules and verify each one against NSE's bhavcopy."""
    s = _settings()
    store = CandleStore(s.data_dir)
    past = cal.past_trading_days(store)
    if not past:
        console.print("[red]No daily candles yet. Run: bna data update[/]")
        raise typer.Exit(1)
    hol = cal.load_holidays()
    end = past[-1] + timedelta(days=ahead_days)
    trading = past + cal.future_trading_days(past[-1], end, hol)
    rules = cal.load_rules()
    exp = cal.generate_expiries(rules, trading, date.fromisoformat(start), end)
    fetcher = NseFetcher(s.data_dir / "nse")
    with console.status(f"Checking {len(exp)} expiry days against NSE bhavcopies…"):
        results = cal.verify(exp, fetcher, past[-1])
    cal.check_future(results, cal.kite_expiries(s.data_dir))
    cal.write_expiries(results)
    c = Counter(v.status for v in results)
    console.print(
        f"{len(results)} expiries ({sum(v.expiry.kind == 'weekly' for v in results)} weekly, "
        f"{sum(v.expiry.kind == 'monthly' for v in results)} monthly): "
        + ", ".join(f"{k} {n}" for k, n in sorted(c.items()))
        + f". {fetcher.downloads} files downloaded."
    )
    bad = [v for v in results if v.status in ("mismatch", "no_file")]
    for v in bad[:60]:
        e = v.expiry
        console.print(
            f"  [yellow]{v.status}[/] {e.day} {e.day:%a} {e.kind} (rule {e.nominal}): {escape(v.detail)}"
        )
    console.print(f"Written to {cal.EXPIRIES_FILE}")
    if any(v.status == "mismatch" for v in results):
        raise typer.Exit(1)


@calendar_app.command("show")
def show(
    start: Annotated[str, typer.Option("--from")] = "",
    days: Annotated[int, typer.Option(help="Number of days to show")] = 45,
) -> None:
    """Upcoming trading days with expiry and holiday markers."""
    s = _settings()
    tc = cal.TradingCalendar.load(s.data_dir)
    d0 = date.fromisoformat(start) if start else date.today()
    t = Table(title="Calendar")
    for col in ("Date", "Day", "Trading", "Expiry", "To expiry", "Note"):
        t.add_column(col)
    for i in range(days):
        d = d0 + timedelta(days=i)
        if d.weekday() >= 5:
            continue
        e = tc.expiry(d)
        t.add_row(
            d.isoformat(), d.strftime("%a"), "yes" if tc.is_trading_day(d) else "[red]no[/]",
            f"[bold]{e.kind}[/]" if e else "",
            str(tc.trading_days_to_expiry(d) if tc.is_trading_day(d) else ""),
            tc.holidays.get(d, ""),
        )  # fmt: skip
    console.print(t)
