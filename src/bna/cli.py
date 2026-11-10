"""Command line: `bna <command>`. Every job in the system is runnable from here."""

from __future__ import annotations

import json
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from bna import __version__
from bna.config import ConfigError, Settings, load_settings
from bna.ops.doctor import Context, Status, run_checks
from bna.ops.logsetup import register_secret, setup_logging
from bna.secrets import SECRETS, UnknownSecretError, get_store, mask

app = typer.Typer(help="BankNifty analysis agent (analysis only, never places orders).", no_args_is_help=True)
secrets_app = typer.Typer(help="Manage API keys and tokens (stored in the Keychain or secret files).")
config_app = typer.Typer(help="Show configuration.")
app.add_typer(secrets_app, name="secrets")
app.add_typer(config_app, name="config")


def _register_subcommands() -> None:
    from bna.cli_ai import ai_app
    from bna.cli_alerts import alerts_app
    from bna.cli_backtest import backtest_app
    from bna.cli_calendar import calendar_app
    from bna.cli_data import auth_app, data_app
    from bna.cli_engine import facts_app
    from bna.cli_oi import oi_app

    app.add_typer(auth_app, name="auth")
    app.add_typer(data_app, name="data")
    app.add_typer(calendar_app, name="calendar")
    app.add_typer(facts_app, name="facts")
    app.add_typer(backtest_app, name="backtest")
    app.add_typer(ai_app, name="ai")
    app.add_typer(oi_app, name="oi")
    app.add_typer(alerts_app, name="alerts")


console = Console()
STYLE = {Status.OK: "green", Status.WARN: "yellow", Status.FAIL: "bold red"}


def _settings() -> Settings:
    try:
        s = load_settings()
    except ConfigError as e:
        console.print(f"[bold red]Config error:[/] {e}")
        raise typer.Exit(2) from e
    setup_logging(s.data_dir / "logs")
    return s


def _version(value: bool) -> None:
    if value:
        console.print(f"bna {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[bool, typer.Option("--version", callback=_version, is_eager=True)] = False,
) -> None:
    """BankNifty analysis agent."""


@app.command()
def ui(
    port: Annotated[int, typer.Option(help="Port on this Mac")] = 8501,
    no_browser: Annotated[bool, typer.Option(help="Don't open the browser")] = False,
) -> None:
    """Open the web UI in your browser (local only, nobody else can reach it)."""
    import subprocess
    import sys
    import threading
    import webbrowser
    from pathlib import Path

    page = Path(__file__).parent / "ui" / "app.py"
    cmd = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(page),
        "--server.address",
        "127.0.0.1",
        "--server.port",
        str(port),
        "--server.headless",  # no first-run e-mail question; we open the browser ourselves
        "true",
        "--client.toolbarMode",
        "minimal",
        "--browser.gatherUsageStats",
        "false",
        "--theme.base",
        "light",
    ]
    url = f"http://127.0.0.1:{port}"
    console.print(f"Opening {url}  (keep this window open; press Ctrl+C here to stop)")
    if not no_browser:
        threading.Timer(2.5, webbrowser.open, [url]).start()
    raise typer.Exit(subprocess.call(cmd))  # noqa: S603 (fixed command)


@app.command()
def web(
    port: Annotated[int, typer.Option(help="Port on this Mac")] = 8502,
    no_browser: Annotated[bool, typer.Option(help="Don't open the browser")] = False,
    dev: Annotated[bool, typer.Option(help="API only, for `npm run dev` in web/ (page on :5173)")] = False,
    rebuild: Annotated[bool, typer.Option(help="Rebuild the page even if it looks up to date")] = False,
) -> None:
    """Open the React web UI (local only). Builds the page first when its source changed."""
    import shutil
    import subprocess
    import threading
    import webbrowser

    import uvicorn

    from bna.config import PROJECT_ROOT

    web_dir = PROJECT_ROOT / "web"
    dist = web_dir / "dist" / "index.html"
    if not dev:
        newest_src = max(
            (
                p.stat().st_mtime
                for p in [*web_dir.glob("src/**/*"), web_dir / "package.json", web_dir / "index.html"]
            ),
            default=0.0,
        )
        if rebuild or not dist.exists() or dist.stat().st_mtime < newest_src:
            npm = shutil.which("npm")
            if npm is None:
                console.print("[red]Node.js (npm) is needed to build the page: https://nodejs.org[/]")
                raise typer.Exit(1)
            console.print("Building the page (only after changes, about 10 seconds)…")
            if not (web_dir / "node_modules").exists():
                subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=web_dir, check=True)  # noqa: S603
            subprocess.run([npm, "run", "build"], cwd=web_dir, check=True)  # noqa: S603
    url = f"http://127.0.0.1:{5173 if dev else port}"
    console.print(f"Opening {url}  (keep this window open; press Ctrl+C here to stop)")
    if not no_browser:
        threading.Timer(2.0, webbrowser.open, [url]).start()
    uvicorn.run("bna.api.server:app", host="127.0.0.1", port=port, log_level="warning")


@app.command()
def review(
    day: Annotated[str, typer.Argument(help="Plan made at this day's close (default: all recent)")] = "",
    days: Annotated[int, typer.Option(help="Rules-plan history length")] = 60,
) -> None:
    """Plan vs market: how the saved Claude plans and the rules plan did on the next session."""
    from datetime import date

    from bna.backtest.review import summary
    from bna.data.calendar import TradingCalendar
    from bna.data.marketview import CandleCache
    from bna.data.store import CandleStore
    from bna.engine.params import load_params
    from bna.ui.service import collect_reviews

    s = _settings()
    df = collect_reviews(
        s.data_dir,
        CandleCache(CandleStore(s.data_dir)),
        TradingCalendar.load(s.data_dir),
        load_params(),
        days,
    )
    if df.empty:
        console.print("Nothing to review yet.")
        return
    if day:
        df = df[df.made_on == date.fromisoformat(day)]
        if df.empty:
            console.print(f"No reviewed plan made on {day} (its next session may not be downloaded yet).")
            raise typer.Exit(1)
    t = Table(title="Plan vs market")
    for col in ("For day", "Plan", "Bias", "Right?", "Opening", "Action", "Result", "Points", "R"):
        t.add_column(col)
    traded = {"target", "stop", "time"}
    for r in df.sort_values(["for_day", "source"]).itertuples():
        ok = {True: "yes", False: "no"}.get(r.bias_right, "-")  # type: ignore[arg-type]
        t.add_row(
            str(r.for_day) + ("" if r.complete else " (in progress)"),
            "Claude" if r.source == "ai" else "rules",
            str(r.bias),
            ok,
            str(r.open_type),
            str(r.planned_action),
            str(r.outcome),
            f"{r.points:+.0f}" if r.outcome in traded else "",
            f"{r.r:+.2f}" if r.outcome in traded else "",
        )
    console.print(t)
    for src, name in (("ai", "Claude"), ("rules", "Rules")):
        k = summary(df[df.source == src])
        if k["days"]:
            wr = f"{k['win_rate']:.0%}" if k["win_rate"] is not None else "-"
            console.print(
                f"[bold]{name}:[/] {k['days']} days, {k['trades']} trades, win {wr}, "
                f"total {k['total_points']:+,.0f} pts, targets {k['targets']}, stops {k['stops']}"
            )


@app.command()
def doctor() -> None:
    """Check the whole setup. Exit code 1 if anything is broken."""
    s = _settings()
    store = get_store(s)
    results = run_checks(Context(settings=s, store=store))
    table = Table(title=f"bna doctor · v{__version__}", show_lines=False)
    table.add_column("Check")
    table.add_column("Status")
    table.add_column("Detail", overflow="fold")
    for r in results:
        table.add_row(r.name, f"[{STYLE[r.status]}]{r.status}[/]", r.detail)
    console.print(table)
    fails = sum(r.status is Status.FAIL for r in results)
    warns = sum(r.status is Status.WARN for r in results)
    console.print(f"{len(results)} checks: {fails} failed, {warns} warnings")
    if fails:
        raise typer.Exit(1)


@secrets_app.command("list")
def secrets_list() -> None:
    """Show which secrets are set (never shows values)."""
    s = _settings()
    store = get_store(s)
    table = Table(title=f"Secrets ({store.backend})")
    for col in ("Name", "What", "Needed from", "Status"):
        table.add_column(col)
    for spec in SECRETS.values():
        v = store.get(spec.name)
        table.add_row(
            spec.name, spec.label, f"phase {spec.needed_from_phase}", mask(v) if v else "[yellow]not set[/]"
        )
    console.print(table)


@secrets_app.command("set")
def secrets_set(name: Annotated[str, typer.Argument(help="Secret name, see `bna secrets list`")]) -> None:
    """Store a secret. You type it in hidden; it is never shown or logged."""
    s = _settings()
    if name not in SECRETS:
        console.print(f"[red]Unknown secret {name!r}.[/] Known: {', '.join(SECRETS)}")
        raise typer.Exit(2)
    value: str = typer.prompt(SECRETS[name].label, hide_input=True, confirmation_prompt=True)
    if not value.strip():
        console.print("[red]Empty value, nothing saved.[/]")
        raise typer.Exit(2)
    register_secret(value)
    try:
        get_store(s).set(name, value)
    except UnknownSecretError as e:
        raise typer.Exit(2) from e
    console.print(f"[green]Saved[/] {name} ({get_store(s).backend}).")


@secrets_app.command("delete")
def secrets_delete(name: str) -> None:
    """Remove a secret."""
    s = _settings()
    if name not in SECRETS:
        console.print(f"[red]Unknown secret {name!r}.[/]")
        raise typer.Exit(2)
    get_store(s).delete(name)
    console.print(f"Deleted {name}.")


@config_app.command("show")
def config_show() -> None:
    """Print the effective configuration (contains no secrets)."""
    s = _settings()
    console.print_json(json.dumps(s.model_dump(mode="json"), indent=2))


_register_subcommands()
