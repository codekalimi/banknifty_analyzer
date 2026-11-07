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
        if r.policy == "rules_v1":
            parts = ", ".join(
                f"{k} {v['trades']} tr win {v['win_rate']:.0%} avgR {v['avg_r']:+.2f}"
                for k, v in r.by_open.items()
            )
            console.print(f"rules_v1 {r.period} by open: {parts}; outcomes {r.outcomes}")
    console.print(f"Report: {path}")
