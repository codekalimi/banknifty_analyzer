"""`bna ai ...` commands: the Claude analyst."""

from __future__ import annotations

import json
from datetime import date
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from bna.data.calendar import TradingCalendar
from bna.data.marketview import CandleCache, MarketView
from bna.data.store import CandleStore
from bna.engine.facts import build_facts
from bna.engine.params import load_params

ai_app = typer.Typer(help="The Claude analyst (reads the facts and the lessons, writes the plan).")
console = Console()


def _settings():
    from bna.cli import _settings as load

    return load()


def _day(s, day: str) -> date:
    return date.fromisoformat(day) if day else CandleStore(s.data_dir).last_ts("BANKNIFTY", "day").date()  # type: ignore[union-attr]


@ai_app.command("pack")
def pack() -> None:
    """Size of the knowledge packs in tokens (token counting is free)."""
    from bna.agent.analyst import make_client
    from bna.agent.knowledge import build_pack

    s = _settings()
    client = make_client(s)
    t = Table(title="Knowledge packs")
    for col in ("Pack", "SHA", "Characters", "Tokens", "Uncached input cost", "Cached read cost"):
        t.add_column(col)
    from bna.agent.knowledge import PACKS

    for name in PACKS:
        kp = build_pack(name)  # type: ignore[arg-type]
        n = client.messages.count_tokens(
            model=s.ai.model_live, system=kp.text, messages=[{"role": "user", "content": "x"}]
        ).input_tokens
        pr = s.ai.price(s.ai.model_live)
        t.add_row(
            name,
            kp.short,
            f"{len(kp.text):,}",
            f"{n:,}",
            f"${n * pr.input / 1e6:.3f}",
            f"${n * pr.cache_read / 1e6:.4f}",
        )
    console.print(t)


@ai_app.command("book-extract")
def book_extract() -> None:
    """Extract the study book PDF into knowledge/study_book.txt (for the *_book packs)."""
    from bna.agent.knowledge import extract_book

    out = extract_book()
    console.print(f"Wrote {out} ({len(out.read_text(encoding='utf-8')):,} characters)")


@ai_app.command("payload")
def payload(day: Annotated[str, typer.Argument()] = "") -> None:
    """Show exactly what the analyst receives for a day (no API call)."""
    from bna.agent.payload import build_payload

    s = _settings()
    d = _day(s, day)
    cal = TradingCalendar.load(s.data_dir)
    f = build_facts(MarketView(CandleCache(CandleStore(s.data_dir)), d), cal, load_params())
    console.print(build_payload(f, load_params(), cal).text, markup=False, highlight=False)


@ai_app.command("plan")
def plan(
    day: Annotated[str, typer.Argument(help="Plan made at this day's close (default: latest)")] = "",
    research: Annotated[bool, typer.Option(help="Use the research model/pool instead of live")] = False,
) -> None:
    """Ask the Claude analyst for the next session's plan."""
    from bna.agent.analyst import analyze, make_client
    from bna.ops.budget import ledger_for

    s = _settings()
    d = _day(s, day)
    p = load_params()
    cal = TradingCalendar.load(s.data_dir)
    f = build_facts(MarketView(CandleCache(CandleStore(s.data_dir)), d), cal, p)
    with console.status("The analyst is reading the chart…"):
        r = analyze(f, p, cal, s, make_client(s), ledger_for(s), purpose="research" if research else "live")
    pl = r.plan
    head = "AI plan" if r.used_ai else "[yellow]Rules-only plan (AI not used)[/]"
    console.print(
        f"[bold]{head} for {pl.for_day}[/] (made at the {pl.made_on} close {pl.prev_close:,.2f}) · "
        f"model {r.model} · cost ${r.cost_usd:.3f} · attempts {r.attempts}"
    )
    if r.note:
        console.print(f"[yellow]{r.note}[/]")
    if r.problems:
        console.print("Check problems: " + "; ".join(r.problems))
    if r.answers:
        for k, v in r.answers.model_dump().items():
            console.print(f"[bold]{k.replace('_', ' ').capitalize()}:[/] {v}")
    console.print(
        f"\n[bold]Bias:[/] {pl.bias} (confidence {pl.confidence:.0%})  rules: {', '.join(pl.rules_used)}"
    )
    for ot in ("gap_up", "flat", "gap_down"):
        sc = pl.scenarios[ot]  # type: ignore[index]
        if sc.action == "none":
            console.print(f"  {ot:<8} stand aside. {sc.note}")
        elif sc.entry_type == "opening_range":
            console.print(
                f"  {ot:<8} {sc.action.upper()} the break of the first {(sc.or_bars or 0) * 5} min range, "
                f"target {sc.target:,.0f}. {sc.note}"
            )
        else:
            console.print(
                f"  {ot:<8} {sc.action.upper()} ({sc.entry_type}) {sc.entry:,.0f}  SL {sc.stop:,.0f}  "
                f"target {sc.target:,.0f}  until {sc.entry_until:%H:%M}. {sc.note}"
            )
    console.print(f"[bold]Invalidation:[/] {pl.invalidation}")
    console.print(f"\n[bold]Reasoning:[/] {pl.reasoning}")
    out = s.data_dir / "plans" / ("ai" if r.used_ai else "rules") / f"{pl.made_on}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "plan": pl.model_dump(mode="json"),
                "answers": r.answers.model_dump() if r.answers else None,
                "calls": r.calls,
                "pack": r.pack,
                "pack_sha": r.pack_sha,
                "note": r.note,
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    console.print(f"Saved: {out}")


@ai_app.command("spend")
def spend() -> None:
    """AI spend this month vs the budget."""
    from bna.ops.budget import ledger_for

    s = _settings()
    led = ledger_for(s)
    b = s.budget
    t = Table(title="AI spend this month")
    for col in ("Purpose", "Model", "Calls", "Cost"):
        t.add_column(col)
    for purpose, model, n, cost in led.month_summary():
        t.add_row(purpose, model, str(n), f"${cost:.2f}")
    console.print(t)
    console.print(
        f"Total ${led.month_spend():.2f} of ${b.monthly_usd:.0f} · "
        f"research ${led.month_spend('research'):.2f} "
        f"of ${b.research_usd:.0f} · live ${led.month_spend('live'):.2f}"
    )
