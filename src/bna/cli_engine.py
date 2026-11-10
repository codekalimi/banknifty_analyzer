"""`bna facts ...` commands."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from bna.data.calendar import TradingCalendar
from bna.data.marketview import CandleCache, MarketView
from bna.data.store import CandleStore
from bna.engine.facts import Facts, build_facts
from bna.engine.params import load_params

facts_app = typer.Typer(help="Fact engine: what the market did, measured rule by rule.")
console = Console()


def _settings():
    from bna.cli import _settings as load

    return load()


def _build(day: date) -> Facts:
    s = _settings()
    cache = CandleCache(CandleStore(s.data_dir))
    return build_facts(MarketView(cache, day), TradingCalendar.load(s.data_dir), load_params())


def print_facts(f: Facts) -> None:
    t, pv, c = f.today, f.previous, f.calendar
    incomplete = "" if f.complete else "  [yellow](incomplete day)[/]"
    console.print(
        f"[bold]BANKNIFTY facts as of {f.as_of} ({c.weekday})[/]  rules v{f.params_version}{incomplete}"
    )
    gap = f"  TRUE GAP {t.true_gap.upper()}" if t.true_gap else ""
    console.print(
        f"O {t.open:,.2f}  H {t.high:,.2f} ({t.high_time})  L {t.low:,.2f} ({t.low_time})  C {t.close:,.2f}  "
        f"chg {t.change:+,.1f}  range {t.range:,.0f}  close at {t.close_pos:.0%} of range  "
        f"open gap {t.open_gap:+,.1f}{gap}"
    )
    console.print(f"Previous {pv.day}: H {pv.high:,.2f} L {pv.low:,.2f} C {pv.close:,.2f}")
    exp = "  EXPIRY TODAY" if c.is_expiry else ""
    console.print(
        f"Calendar: next session {c.next_trading_day}, next expiry {c.next_expiry} "
        f"({c.trading_days_to_expiry} trading days){exp}"
    )
    rt = Table(title="Rules")
    for col in ("Rule", "Name", "Fired", "Side", "Level", "Note"):
        rt.add_column(col, overflow="fold")
    for r in f.rules:
        fired = "[green]yes[/]" if r.fired else "-"
        rt.add_row(
            r.rule, r.name, fired, r.side if r.fired else "", f"{r.level:,.0f}" if r.level else "", r.note
        )
    console.print(rt)
    hunts = [
        f"{h.day:%d %b} {h.break_time:%H:%M} {h.side} {h.level:,.0f} -> {h.extreme:,.0f} "
        f"back {h.reclaim_time:%H:%M}"
        for h in f.hunts
    ]
    if hunts:
        console.print("SL hunts: " + "; ".join(hunts))
    gaps = [f"{g.direction} {g.low:,.0f}-{g.high:,.0f} ({g.formed:%d %b %Y}, {g.position})" for g in f.gaps]
    if gaps:
        console.print("Open gaps: " + "; ".join(gaps))
    legs = [
        f"{lg.start:%d %b %H:%M} {lg.start_price:,.0f}->{lg.end_price:,.0f} ({lg.size:+,.0f})"
        for lg in f.legs[-5:]
    ]
    console.print("Legs: " + "; ".join(legs))
    boxes = [
        f"{b.day:%d %b} {b.start:%H:%M}-{b.end:%H:%M} {b.low:,.0f}-{b.high:,.0f} "
        f"{b.breakout or 'no breakout'}"
        for b in f.boxes
    ]
    console.print("Boxes: " + "; ".join(boxes))


@facts_app.command("show")
def show(
    day: Annotated[str, typer.Argument(help="YYYY-MM-DD (default: latest stored day)")] = "",
    as_json: Annotated[bool, typer.Option("--json", help="Print the full facts as JSON")] = False,
) -> None:
    """Facts for one trading day."""
    s = _settings()
    d = date.fromisoformat(day) if day else CandleStore(s.data_dir).last_ts("BANKNIFTY", "day").date()  # type: ignore[union-attr]
    f = _build(d)
    if as_json:
        console.print_json(f.model_dump_json())
    else:
        print_facts(f)


@facts_app.command("scan")
def scan(
    start: Annotated[str, typer.Option("--from")],
    end: Annotated[str, typer.Option("--to")] = "",
) -> None:
    """How often each rule fired over a period (sanity check of the detectors)."""
    s = _settings()
    cache = CandleCache(CandleStore(s.data_dir))
    cal, p = TradingCalendar.load(s.data_dir), load_params()
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end) if end else datetime.now().date()
    days = [
        d
        for d in cal.days
        if d0 <= d <= d1 and d <= (CandleStore(s.data_dir).last_ts("BANKNIFTY", "day") or datetime.min).date()
    ]
    fired: Counter[str] = Counter()
    names: dict[str, str] = {}
    n = 0
    with console.status(f"Building facts for {len(days)} days…"):
        for d in days:
            try:
                f = build_facts(MarketView(cache, d), cal, p)
            except ValueError:
                continue
            n += 1
            for r in f.rules:
                names[r.rule] = r.name
                fired[r.rule] += r.fired
    t = Table(title=f"Rule firing rate, {n} days")
    for col in ("Rule", "Name", "Fired", "Rate"):
        t.add_column(col)
    for rule in sorted(names, key=lambda x: int(x[1:])):
        t.add_row(rule, names[rule], str(fired[rule]), f"{fired[rule] / n:.0%}" if n else "-")
    console.print(t)


@facts_app.command("plan")
def plan_cmd(
    day: Annotated[str, typer.Argument(help="Plan made at this day's close (default: latest)")] = "",
    policy: Annotated[str, typer.Option(help="rules_v1 or trap_v1 (fade gaps, R1/R4)")] = "rules_v1",
) -> None:
    """The rules-only plan for the next session."""
    from bna.agent.rules_only import make_plan

    s = _settings()
    d = date.fromisoformat(day) if day else CandleStore(s.data_dir).last_ts("BANKNIFTY", "day").date()  # type: ignore[union-attr]
    f = _build(d)
    pl = make_plan(f, load_params(), policy)
    console.print(
        f"[bold]Plan for {pl.for_day} (made at {pl.made_on} close {pl.prev_close:,.2f})[/]  "
        f"bias [bold]{pl.bias}[/] confidence {pl.confidence:.0%}  rules {', '.join(pl.rules_used) or '-'}"
    )
    console.print(f"Why: {pl.reasoning}")
    console.print(f"Flat open = within ±{pl.flat_band:.0f} of {pl.prev_close:,.0f}. {pl.invalidation}")
    for ot in ("gap_up", "flat", "gap_down"):
        sc = pl.scenarios[ot]  # type: ignore[index]
        if sc.action == "none":
            console.print(f"  {ot:<8} stand aside")
        elif sc.entry_type == "opening_range":
            console.print(
                f"  {ot:<8} {sc.action.upper()} the break of the first {(sc.or_bars or 0) * 5} min range, "
                f"target {sc.target:,.0f}  [{', '.join(sc.rules)}] {sc.note}"
            )
        else:
            console.print(
                f"  {ot:<8} {sc.action.upper()} at {sc.entry:,.0f}  SL {sc.stop:,.0f}  "
                f"target {sc.target:,.0f}  "
                f"(until {sc.entry_until:%H:%M}) [{', '.join(sc.rules)}] {sc.note}"
            )
