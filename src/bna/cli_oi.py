"""`bna oi ...` commands: open interest from NSE's daily F&O bhavcopy (free, no login)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

oi_app = typer.Typer(help="Open interest (OI) from NSE's daily F&O file: build-up, walls, PCR, max pain.")
console = Console()


def _settings():
    from bna.cli import _settings as load

    return load()


@oi_app.command("update")
def update(
    start: Annotated[
        str | None, typer.Option("--from", help="First day (YYYY-MM-DD). Default: after the last stored day")
    ] = None,
) -> None:
    """Download the days not stored yet (BANKNIFTY rows only, about 30 KB a day)."""
    from bna.data.nse import NseFetcher
    from bna.data.oi import OiStore, weekdays

    s = _settings()
    store = OiStore(s.data_dir)
    if start:
        first = date.fromisoformat(start)
    else:
        have = store.days()
        first = have[-1] + timedelta(days=1) if have else date.today() - timedelta(days=60)
    days = weekdays(first, date.today())
    if not days:
        console.print("Up to date.")
        return
    with console.status(f"Reading NSE bhavcopies, {days[0]} to {days[-1]}…") as st:
        counts = store.update(
            NseFetcher(s.data_dir / "nse"), days, lambda d, r: st.update(f"Reading NSE bhavcopies… {d} {r}")
        )
    have = store.days()
    console.print(
        f"Added {counts['added']}, holidays {counts['holiday']}, not published yet {counts['not_yet']}, "
        f"failed {counts['failed']}. Stored: {len(have)} days"
        + (f", {have[0]} to {have[-1]}." if have else ".")
    )
    if counts["failed"]:
        raise typer.Exit(1)


@oi_app.command("show")
def show(
    day: Annotated[str | None, typer.Argument(help="YYYY-MM-DD (default: last stored day)")] = None,
) -> None:
    """The day's OI reading: build-up, walls, where OI was added, PCR and max pain."""
    from bna.data.marketview import CandleCache
    from bna.data.oi import OiStore
    from bna.data.store import CandleStore
    from bna.engine.oi_read import BUILD_UP_LABEL, daily_closes, read_day

    s = _settings()
    store = OiStore(s.data_dir)
    have = store.days()
    if not have:
        console.print("[red]No OI data yet. Run: bna oi update[/]")
        raise typer.Exit(1)
    d = date.fromisoformat(day) if day else have[-1]
    closes = daily_closes(CandleCache(CandleStore(s.data_dir)))
    prev = closes[closes.index < d]
    r = read_day(store.load(d), d, closes.get(d), float(prev.iloc[-1]) if len(prev) else None)
    if r is None:
        console.print(f"[red]No OI for {d}.[/]")
        raise typer.Exit(1)

    def lv(x) -> str:
        return f"{x.strike:,.0f}  ({x.value / 1e5:,.1f} lakh)" if x else "-"

    t = Table(title=f"BANKNIFTY open interest, {d} (close {r.spot:,.0f})", show_header=False)
    t.add_column(style="bold")
    t.add_column()
    chg = f"{r.price_pct:+.2f}%" if r.price_pct is not None else "?"
    t.add_row(
        "Futures build-up",
        f"{BUILD_UP_LABEL.get(r.build_up or '', '?')}  (price {chg}, futures OI {r.fut_oi_pct:+.1f}%)",
    )
    t.add_row("Options expiry read", f"{r.expiry} ({r.days_to_expiry} days)")
    t.add_row("Call wall (most call OI above)", lv(r.call_wall))
    t.add_row("  next", lv(r.call_wall2))
    t.add_row("Put wall (most put OI below)", lv(r.put_wall))
    t.add_row("  next", lv(r.put_wall2))
    t.add_row("Most call OI added today", lv(r.call_added))
    t.add_row("Most put OI added today", lv(r.put_added))
    t.add_row("PCR (puts / calls)", f"{r.pcr:.2f}" if r.pcr else "-")
    t.add_row("Max pain", f"{r.max_pain:,.0f}" if r.max_pain else "-")
    console.print(t)
    console.print(
        "[dim]Whether these help predict the next day is measured in research/oi_study/FINDINGS.md.[/]"
    )


@oi_app.command("live")
def live(
    day: Annotated[
        str | None, typer.Argument(help="YYYY-MM-DD (default: today, or the last session)")
    ] = None,
    strikes: Annotated[int, typer.Option(help="Option strikes each side of the price")] = 12,
    window: Annotated[int, typer.Option(help="Block size in minutes: 15, 30 or 60")] = 15,
) -> None:
    """Intraday OI from Kite (needs today's login): build-up per block, options, banks. Saves the day."""
    from datetime import datetime

    from bna.cli_data import _client_or_exit
    from bna.data.calendar import past_trading_days
    from bna.data.live_oi import fetch_session
    from bna.data.store import CandleStore
    from bna.engine.oi_live_read import agreement, banks, blocks, so_far
    from bna.engine.oi_read import BUILD_UP_LABEL

    s = _settings()
    now = datetime.now(s.app.tz)
    past = past_trading_days(CandleStore(s.data_dir))
    if day:
        d = date.fromisoformat(day)
    elif now.weekday() < 5 and now.time() >= datetime.strptime("09:15", "%H:%M").time():
        d = now.date()
    else:
        d = past[-1] if past else now.date()
    prev = [x for x in past if x < d]
    if not prev:
        console.print("[red]No earlier trading day in the candle data. Run: bna data update[/]")
        raise typer.Exit(1)
    client = _client_or_exit(s)
    with console.status(f"Fetching {d} from Kite…") as st:
        try:
            df = fetch_session(
                client, s.data_dir, d, prev[-1], strikes, lambda x: st.update(f"Fetching {d}: {x}")
            )
        except LookupError as e:
            console.print(f"[red]{e}[/]")
            raise typer.Exit(1) from e
    console.print(f"Saved {df['ts'].dt.date.eq(d).sum()} candles of {d} ({client.requests} Kite requests).")

    sf = so_far(df, d)
    if sf:
        console.print(
            f"[bold]Futures so far ({sf['as_of']:%H:%M}):[/] {BUILD_UP_LABEL[sf['build_up']]}, "
            f"price {sf['price_pct']:+.2f}%, OI {sf['oi_pct']:+.2f}%"
        )
    b = blocks(df, d, window)
    t = Table(title=f"BANKNIFTY futures, {window}-minute blocks, {d}")
    for col in ("Block", "Close", "Price %", "OI change", "OI %", "Build-up"):
        t.add_column(col, justify="right" if col not in ("Block", "Build-up") else "left")
    for r in b.itertuples():
        t.add_row(
            f"{r.start:%H:%M}" + ("" if r.complete else " (open)"),
            f"{r.close:,.0f}",
            f"{r.price_pct:+.2f}",
            f"{r.oi_change:+,.0f}",
            f"{r.oi_pct:+.2f}",
            BUILD_UP_LABEL[str(r.build_up)],
        )
    console.print(t)
    bk = banks(df, d)
    a = agreement(bk)
    if a:
        console.print(f"Banks moving with the index today: {a[0]} of {a[1]}")
