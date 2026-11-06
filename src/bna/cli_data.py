"""`bna auth ...` and `bna data ...` commands."""

from __future__ import annotations

import webbrowser
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

import typer
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TaskID, TextColumn, TimeElapsedColumn
from rich.table import Table

from bna.config import Settings
from bna.data import auth, jobs
from bna.data.ingest import IngestResult
from bna.data.kite_client import KiteClient, api_credentials, connect, sdk
from bna.data.store import CandleStore
from bna.secrets import get_store

auth_app = typer.Typer(help="Daily Kite login.")
data_app = typer.Typer(help="Download and check market data.")
console = Console()

SymbolOpt = Annotated[
    list[str] | None, typer.Option("--symbol", "-s", help="BANKNIFTY, NIFTY or VIX (repeatable)")
]
TfOpt = Annotated[list[str] | None, typer.Option("--tf", help="Timeframe, e.g. 5minute or day (repeatable)")]


def _settings() -> Settings:
    from bna.cli import _settings as load  # shared loader (config errors, logging)

    return load()


def _now(s: Settings) -> datetime:
    return datetime.now(s.app.tz)


def _state_file(s: Settings) -> Path:
    return s.data_dir / "state" / "kite_login_state"


def _client_or_exit(s: Settings) -> KiteClient:
    try:
        client = connect(s, get_store(s))
        client.check_session()
        return client
    except auth.NeedLoginError as e:
        console.print(f"[bold red]{e}[/]")
        raise typer.Exit(3) from e


def _finish_login(s: Settings, request_token: str) -> None:
    store = get_store(s)
    key, secret = api_credentials(store)
    try:
        rec = auth.exchange(sdk(key), secret, request_token, now=_now(s))
    except Exception as e:
        console.print(f"[bold red]Login failed:[/] {e}")
        raise typer.Exit(1) from e
    auth.save_token(store, rec)
    _state_file(s).unlink(missing_ok=True)
    profile = KiteClient(sdk(key, rec.access_token)).profile()
    console.print(
        f"[green]Logged in[/] as {profile.get('user_name', rec.user_id)} ({rec.user_id}). "
        f"Valid until {rec.expires_at:%a %d %b %H:%M} IST."
    )


@auth_app.command("login")
def login(
    no_browser: Annotated[bool, typer.Option(help="Only print the link, don't open the browser")] = False,
    timeout: Annotated[int, typer.Option(help="Seconds to wait for the login")] = 300,
) -> None:
    """Log in to Kite for today (opens the browser)."""
    s = _settings()
    key, _ = api_credentials(get_store(s))
    state = auth.new_state()
    sf = _state_file(s)
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(state, encoding="utf-8")
    url = auth.login_url(key, state)
    local = urlparse(s.kite.redirect_url).hostname in ("127.0.0.1", "localhost")
    console.print(f"Log in to Kite here:\n[link={url}]{url}[/link]")
    if not no_browser:
        webbrowser.open(url)
    if not local:
        console.print(
            "After logging in, copy the address from the browser and run:  bna auth manual '<address>'"
        )
        return
    console.print(f"Waiting for the login (up to {timeout}s)…")
    try:
        r = auth.wait_for_redirect(s.kite.redirect_url, state, timeout_s=timeout)
    except auth.AuthError as e:
        console.print(f"[bold red]{e}[/]")
        raise typer.Exit(1) from e
    _finish_login(s, r.request_token)


@auth_app.command("manual")
def manual(address: Annotated[str, typer.Argument(help="Full address from the browser after login")]) -> None:
    """Finish a login by pasting the redirected address (when the local listener can't be used)."""
    s = _settings()
    try:
        r = auth.parse_redirect(address)
    except auth.AuthError as e:
        console.print(f"[bold red]{e}[/]")
        raise typer.Exit(1) from e
    sf = _state_file(s)
    expected = sf.read_text(encoding="utf-8").strip() if sf.exists() else None
    if r.state is not None and expected is not None and r.state != expected:
        console.print("[bold red]This address is from an older login link. Run `bna auth login` again.[/]")
        raise typer.Exit(1)
    _finish_login(s, r.request_token)


@auth_app.command("status")
def status() -> None:
    """Show whether today's Kite login is valid."""
    s = _settings()
    info = auth.describe(auth.load_token(get_store(s)), _now(s))
    for k, v in info.items():
        console.print(f"{k:>10}: {v}")
    if info["status"] != "valid":
        raise typer.Exit(3)


def _progress() -> tuple[Progress, Callable[[IngestResult, int, int], None]]:
    bar = Progress(
        TextColumn("{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        console=console,
    )
    tasks: dict[tuple[str, str], TaskID] = {}

    def cb(res: IngestResult, i: int, n: int) -> None:
        key = (res.symbol, res.timeframe)
        if key not in tasks:
            tasks[key] = bar.add_task(f"{res.symbol:<9} {res.timeframe:<8}", total=n)
        bar.update(
            tasks[key], completed=i, description=f"{res.symbol:<9} {res.timeframe:<8} +{res.rows_added:,}"
        )

    return bar, cb


def _results_table(results: list[IngestResult]) -> None:
    t = Table(title="Download")
    for c in ("Symbol", "TF", "From", "To", "Requests", "Empty", "Refused", "Rows", "New"):
        t.add_column(c)
    for r in results:
        t.add_row(r.symbol, r.timeframe, str(r.start), str(r.end), str(r.chunks), str(r.empty_chunks),
                  str(len(r.errors)), f"{r.rows_received:,}", f"{r.rows_added:,}")  # fmt: skip
    console.print(t)
    for r in results:
        if r.errors:
            first = r.errors[0]
            console.print(f"[yellow]{r.symbol} {r.timeframe}: {len(r.errors)} refused; first: {first}[/]")


@data_app.command("update")
def update(symbol: SymbolOpt = None, tf: TfOpt = None) -> None:
    """Download new candles (everything from backfill_start if the store is empty)."""
    s = _settings()
    client = _client_or_exit(s)
    tg = jobs.targets(client, s, symbol, tf)
    bar, cb = _progress()
    try:
        with bar:
            results = jobs.run_update(client, s, tg, _now(s).date(), cb)
    except auth.NeedLoginError as e:
        console.print(f"[bold red]Stopped: {e}[/] Already-downloaded data is kept; re-run to continue.")
        raise typer.Exit(3) from e
    _results_table(results)
    console.print(f"{client.requests} Kite requests.")


@data_app.command("backfill")
def backfill(
    start: Annotated[str, typer.Option("--from", help="YYYY-MM-DD (default: backfill_start)")] = "",
    symbol: SymbolOpt = None,
    tf: TfOpt = None,
) -> None:
    """Download history before the first stored candle."""
    s = _settings()
    client = _client_or_exit(s)
    first = date.fromisoformat(start) if start else s.market.backfill_start
    tg = jobs.targets(client, s, symbol, tf)
    bar, cb = _progress()
    try:
        with bar:
            results = jobs.run_backfill(client, s, tg, first, cb)
    except auth.NeedLoginError as e:
        console.print(f"[bold red]Stopped: {e}[/] Already-downloaded data is kept; re-run to continue.")
        raise typer.Exit(3) from e
    if results:
        _results_table(results)
    else:
        console.print("Nothing to backfill: history already starts at or before that date.")


@data_app.command("status")
def data_status() -> None:
    """What's stored: rows and date range per series."""
    s = _settings()
    store = CandleStore(s.data_dir)
    t = Table(title="Stored candles")
    for c in ("Symbol", "TF", "Rows", "First", "Last"):
        t.add_column(c)
    for sym, tf in store.series():
        i = store.info(sym, tf)
        t.add_row(sym, tf, f"{i.rows:,}", f"{i.first:%Y-%m-%d %H:%M}" if i.first else "-",
                  f"{i.last:%Y-%m-%d %H:%M}" if i.last else "-")  # fmt: skip
    console.print(t if store.series() else "No data yet. Run: bna data update")


@data_app.command("quality")
def data_quality(
    recent: Annotated[int, typer.Option(help="Show problems from the last N days in detail")] = 30,
) -> None:
    """Check all stored data. Exit code 1 if there are errors or warnings in the recent period."""
    s = _settings()
    now = _now(s)
    reports = jobs.run_quality(s, now)
    t = Table(title="Data quality")
    for c in ("Symbol", "TF", "Days", "Full days", "Errors", "Warnings", "Info", "Issue kinds"):
        t.add_column(c)
    for r in reports:
        kinds = ", ".join(f"{k} {v}" for k, v in sorted(r.by_kind().items()))
        t.add_row(r.symbol, r.timeframe, f"{r.days:,}", f"{r.full_days:,}", str(r.count("error")),
                  str(r.count("warn")), str(r.count("info")), kinds or "-")  # fmt: skip
    console.print(t)
    problems = jobs.recent_problems(reports, now.date(), recent)
    if problems:
        console.print(f"[yellow]{len(problems)} problem(s) in the last {recent} days:[/]")
        for i in problems[:50]:
            console.print(f"  {i.day} {i.severity:<5} {i.kind}: {i.detail}")
        raise typer.Exit(1)
    console.print(f"[green]No errors or warnings in the last {recent} days.[/]")


@data_app.command("show")
def show(
    symbol: str,
    tf: Annotated[str, typer.Argument()] = "5minute",
    last: Annotated[int, typer.Option(help="Number of candles")] = 12,
) -> None:
    """Print the latest candles of a series."""
    s = _settings()
    df = CandleStore(s.data_dir).read(symbol.upper(), tf)
    if df.empty:
        console.print("No data.")
        raise typer.Exit(1)
    console.print(df.tail(last).to_string(index=False))
