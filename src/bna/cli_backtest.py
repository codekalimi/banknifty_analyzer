"""`bna backtest ...` commands."""

from __future__ import annotations

from datetime import date
from typing import Annotated

import typer
from rich.console import Console
from rich.progress import Progress
from rich.table import Table

from bna.backtest import rules_report, signals
from bna.backtest.rules_report import COMBOS
from bna.data.calendar import TradingCalendar
from bna.data.store import CandleStore
from bna.engine.params import load_params

backtest_app = typer.Typer(help="Backtests: do the rules predict the next day?")
console = Console()


def _settings():
    from bna.cli import _settings as load

    return load()


def _pct(x: float) -> str:
    return "-" if x != x else f"{x:.0%}"  # NaN check


@backtest_app.command("rules")
def rules(
    start: Annotated[str, typer.Option("--from")] = "2015-02-01",
    split: Annotated[str, typer.Option(help="First day of the out-of-sample period")] = "2023-01-01",
    rebuild: Annotated[bool, typer.Option(help="Rebuild the signal table even if cached")] = False,
) -> None:
    """Each rule's next-day hit rate vs the market's base rate, in-sample and out-of-sample."""
    s = _settings()
    p = load_params()
    cal = TradingCalendar.load(s.data_dir)
    store = CandleStore(s.data_dir)
    with Progress(console=console) as bar:
        task = bar.add_task("Building facts for every day", total=None)
        sig = signals.load_or_build(
            s.data_dir,
            cal,
            p,
            date.fromisoformat(start),
            date(2999, 1, 1),
            progress=lambda i, n: bar.update(task, completed=i, total=n),
            rebuild=rebuild,
        )
    names = {c[0]: c[1] for c in COMBOS}
    names.update(_detector_names())
    sp = date.fromisoformat(split)
    rows, base = rules_report.run(sig, store.read("BANKNIFTY", "day"), sp, names)
    path = rules_report.write_report(rows, base, s.data_dir / "reports" / "backtest", p.version, sp)

    d = base["days"]
    console.print(
        f"[bold]Rule backtest, rules v{p.version}[/]  in-sample {d['in_sample']} days (before {sp}), "
        f"out-of-sample {d['out_of_sample']} days. Next-day close-to-close; moves under 0.15% are flat."
    )
    t = Table(show_lines=False)
    for col in (
        "Rule",
        "Side",
        "Days IS",
        "Hit IS",
        "Base IS",
        "Edge IS",
        "p IS",
        "Days OOS",
        "Hit OOS",
        "Base OOS",
        "Edge OOS",
        "Verdict",
    ):
        t.add_column(col)
    for r in sorted(
        rows,
        key=lambda x: (
            x.verdict != "EDGE (holds out-of-sample)",
            -(x.ins.edge if x.ins.edge == x.ins.edge else -9),
        ),
    ):
        style = (
            "green"
            if r.verdict.startswith("EDGE")
            else "yellow"
            if "only" in r.verdict or "REVERSE" in r.verdict
            else ""
        )
        t.add_row(
            f"{r.rule} {r.name[:34]}",
            r.side,
            str(r.ins.n),
            _pct(r.ins.hit_rate),
            _pct(r.ins.base_rate),
            f"{r.ins.edge:+.1%}" if r.ins.edge == r.ins.edge else "-",
            f"{r.ins.p_value:.3f}",
            str(r.oos.n),
            _pct(r.oos.hit_rate),
            _pct(r.oos.base_rate),
            f"{r.oos.edge:+.1%}" if r.oos.edge == r.oos.edge else "-",
            f"[{style}]{r.verdict}[/]" if style else r.verdict,
        )
    console.print(t)
    for label, key in (("in-sample", "in_sample"), ("out-of-sample", "out_of_sample")):
        b = base[key]
        console.print(
            f"Baseline 'follow yesterday' {label}: after up days next day up {b[0]['hit_rate']:.0%} "
            f"(base {b[0]['base_rate']:.0%}); after down days next day down {b[1]['hit_rate']:.0%} "
            f"(base {b[1]['base_rate']:.0%})"
        )
    console.print(f"Full report: {path}")


def _detector_names() -> dict[str, str]:
    return {
        "R5": "Big gap open",
        "R8": "Very fast move",
        "R11": "SL hunt",
        "R13": "4-5 days of falling",
        "R14": "Distance (operator)",
        "R15": "Sideways day",
        "R18": "Close near high/low",
        "R20": "Holds near broken level",
        "R21": "Keeps going, no retrace",
        "R22": "Bounce into level, no cross",
        "R24": "Rally closes on support",
        "R27": "Friday/pre-holiday",
        "R28": "Expiry",
        "R33": "Open gaps",
        "R37": "Flat opening",
        "R38": "Double top/bottom",
        "R45": "Fibonacci 0.618",
        "R47": "Trend day",
        "R52": "Second index confirms",
    }


@backtest_app.command("plans")
def plans(
    start: Annotated[str, typer.Option("--from")] = "2015-02-01",
    split: Annotated[str, typer.Option(help="First day of the out-of-sample period")] = "2023-01-01",
) -> None:
    """Rules-only plans played on the next day's 5-minute bars, vs 'always buy' and 'follow yesterday'."""
    from bna.backtest import plans_report
    from bna.data.marketview import CandleCache

    s = _settings()
    p = load_params()
    cal = TradingCalendar.load(s.data_dir)
    store = CandleStore(s.data_dir)
    last = store.last_ts("BANKNIFTY", "day")
    days = [d for d in cal.days if date.fromisoformat(start) <= d and last is not None and d < last.date()]
    with Progress(console=console) as bar:
        task = bar.add_task("Plans for every day", total=len(days))
        trades = plans_report.run_trades(
            CandleCache(store),
            cal,
            p,
            days,
            plans_report.POLICY_NAMES,
            progress=lambda i, n: bar.update(task, completed=i),
        )
    sp = date.fromisoformat(split)
    rows = plans_report.report(trades, sp)
    path = plans_report.save(trades, rows, s.data_dir / "reports" / "backtest", p.version, sp)
    t = Table(title=f"Plan backtest, rules v{p.version} (slippage {p.plan.slippage_pts:g} pts/side at 50k)")
    for col in (
        "Period",
        "Policy",
        "Trades",
        "Fill",
        "Win",
        "Avg R",
        "Avg pts",
        "Total pts",
        "PF",
        "Max DD (R)",
        "p",
    ):
        t.add_column(col)
    for r in rows:
        t.add_row(
            r.period,
            r.policy,
            str(r.trades),
            _pct(r.fill_rate),
            _pct(r.win_rate),
            f"{r.avg_r:+.3f}",
            f"{r.avg_points:+.1f}",
            f"{r.total_points:+,.0f}",
            f"{r.profit_factor:.2f}",
            f"{r.max_dd_r:.1f}",
            f"{r.p_value:.3f}",
        )
    console.print(t)
    for r in rows:
        if r.policy in ("rules_v1", "trap_v1"):
            parts = ", ".join(
                f"{k} {v['trades']} tr win {v['win_rate']:.0%} avgR {v['avg_r']:+.2f}"
                for k, v in r.by_open.items()
            )
            console.print(f"{r.policy} {r.period} by open: {parts}; outcomes {r.outcomes}")
    console.print(f"Report: {path}")


@backtest_app.command("ai")
def ai_backtest(
    start: Annotated[
        str, typer.Option("--from", help="First plan day (after the model's training cutoff)")
    ] = "2026-07-01",
    end: Annotated[
        str, typer.Option("--to", help="Last plan day (before the worked examples, 28 Oct 2026)")
    ] = "2026-10-22",
    model: Annotated[str, typer.Option(help="live (the daily model) or research (cheaper)")] = "live",
    max_usd: Annotated[float, typer.Option(help="Stop when this run has spent this much")] = 12.0,
    factor: Annotated[float, typer.Option(help="Price scaling to hide real levels (1 = off)")] = 1.0,
    pack: Annotated[
        str, typer.Option(help="Knowledge pack: backtest (transcripts) or backtest_book")
    ] = "backtest",
) -> None:
    """AI plans vs rules-only plans on the same days, both played on next-day 5-minute bars.

    Uses the backtest knowledge pack (no worked examples or evidence, which contain later data).
    Results are saved per day and the run resumes where it stopped.
    """
    import pandas as pd

    from bna.agent.analyst import analyze, make_client
    from bna.agent.knowledge import build_pack
    from bna.agent.rules_only import make_plan
    from bna.backtest.simulate import simulate
    from bna.data.marketview import CandleCache, MarketView
    from bna.engine.facts import build_facts
    from bna.ops.budget import ledger_for

    s = _settings()
    if model == "live":  # run the daily model, but charge the research pool
        s = s.model_copy(
            update={
                "ai": s.ai.model_copy(
                    update={"model_research": s.ai.model_live, "effort_research": s.ai.effort_live}
                )
            }
        )
    p = load_params()
    cal = TradingCalendar.load(s.data_dir)
    store = CandleStore(s.data_dir)
    cache = CandleCache(store)
    five = cache.frame("BANKNIFTY", "5minute")
    by_day = {d: g.reset_index(drop=True) for d, g in five.groupby(five["ts"].dt.date)}
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    days = [d for d in cal.days if d0 <= d <= d1 and cal.next_trading_day(d) in by_day]
    if pack not in ("backtest", "backtest_book"):
        raise typer.BadParameter(
            "use a backtest pack (no worked examples/evidence): backtest or backtest_book"
        )
    suffix = "" if pack == "backtest" else f"_{pack}"  # each pack has its own results file
    name = f"ai_{s.ai.model_research}_{start}_{end}_f{factor:g}{suffix}.parquet"
    out_path = s.data_dir / "reports" / "backtest" / name
    done = pd.read_parquet(out_path) if out_path.exists() else pd.DataFrame()
    done_days = set(pd.to_datetime(done["made_on"]).dt.date) if not done.empty else set()
    client, ledger, kp = make_client(s), ledger_for(s), build_pack(pack)  # type: ignore[arg-type]
    spent, rows = 0.0, done.to_dict("records") if not done.empty else []
    console.print(
        f"{len(days)} days, {len(done_days)} already done. Model {s.ai.model_research}, "
        f"pack {kp.short}, cap ${max_usd:.2f}"
    )
    for d in days:
        if d in done_days:
            continue
        if spent >= max_usd:
            console.print(f"[yellow]Stopped at the ${max_usd:.2f} cap.[/]")
            break
        f = build_facts(MarketView(cache, d), cal, p)
        bars = by_day[cal.next_trading_day(d)]  # type: ignore[index]
        r = analyze(f, p, cal, s, client, ledger, purpose="research", pack=kp, factor=factor, cache=True)
        spent += r.cost_usd
        slip = p.plan.slippage_pts * f.scale
        for pol, plan_ in (("ai", r.plan if r.used_ai else None), ("rules_v1", make_plan(f, p))):
            if plan_ is None:
                continue
            t = simulate(plan_, bars, slip)
            rows.append(
                {
                    "made_on": d,
                    "policy": pol,
                    "bias": plan_.bias,
                    "confidence": plan_.confidence,
                    "open_type": t.open_type,
                    "action": t.action,
                    "outcome": t.outcome,
                    "points": t.points,
                    "r": t.r,
                    "ai_cost": r.cost_usd if pol == "ai" else 0.0,
                    "ai_note": r.note if pol == "ai" else "",
                    "attempts": r.attempts if pol == "ai" else 0,
                    "plan_json": plan_.model_dump_json(),
                }
            )
        mark = "AI" if r.used_ai else f"[yellow]rules ({r.note[:40]})[/]"
        last = [x for x in rows if x["made_on"] == d]
        console.print(
            f"{d} {mark}: "
            + "  ".join(
                f"{x['policy']} {x['bias'][:4]} {x['open_type']} {x['outcome']} {x['points']:+.0f}"
                for x in last
            )
            + f"  ${r.cost_usd:.3f}"
        )
        pd.DataFrame(rows).to_parquet(out_path, index=False)
    df = pd.DataFrame(rows)
    if df.empty:
        return
    t = Table(title=f"AI vs rules-only, {df['made_on'].nunique()} days ({start}..{end})")
    for col in ("Policy", "Plans", "Trades", "Win", "Avg R", "Total pts", "PF", "AI cost"):
        t.add_column(col)
    for pol, g in df.groupby("policy"):
        tr = g[g["outcome"].isin(["target", "stop", "time"])]
        wins, losses = tr[tr["points"] > 0]["points"].sum(), -tr[tr["points"] < 0]["points"].sum()
        t.add_row(
            str(pol),
            str(len(g)),
            str(len(tr)),
            _pct(float((tr["points"] > 0).mean()) if len(tr) else float("nan")),
            f"{tr['r'].mean():+.3f}" if len(tr) else "-",
            f"{tr['points'].sum():+,.0f}",
            f"{wins / losses:.2f}" if losses else "-",
            f"${g['ai_cost'].sum():.2f}",
        )
    console.print(t)
    paired = df.pivot_table(index="made_on", columns="policy", values="r", aggfunc="sum").dropna()
    if {"ai", "rules_v1"} <= set(paired.columns) and len(paired) > 5:
        from scipy.stats import ttest_rel

        diff = paired["ai"] - paired["rules_v1"]
        pv = float(getattr(ttest_rel(paired["ai"], paired["rules_v1"]), "pvalue"))  # noqa: B009
        console.print(
            f"Same days ({len(paired)}): AI minus rules = {diff.mean():+.3f} R per day (paired p = {pv:.3f})"
        )
    console.print(f"Saved: {out_path}")
