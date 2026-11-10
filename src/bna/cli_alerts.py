"""`bna alerts ...`: live buy/sell alerts from the day's plans (analysis only, never places orders)."""

from __future__ import annotations

from contextlib import suppress
from datetime import date, datetime
from typing import Annotated

import typer
from rich.console import Console

alerts_app = typer.Typer(help="Live plan alerts from Kite's price stream (alerts only, never places orders).")
console = Console()


def _settings():
    from bna.cli import _settings as load

    return load()


def _session(day: date, replay: bool):
    from bna.data.calendar import TradingCalendar
    from bna.data.marketview import CandleCache
    from bna.data.store import CandleStore
    from bna.engine.params import load_params
    from bna.live import runner as rn

    s = _settings()
    sid = rn.session_id(day, replay)
    st = rn.read_status(s.data_dir, sid)
    if st and st.get("running") and rn.pid_alive(st.get("pid")):
        console.print(f"Alerts for {sid} are already running (pid {st['pid']}).")
        raise typer.Exit(0)
    store = CandleStore(s.data_dir)
    p = load_params()
    cal = TradingCalendar.load(s.data_dir, until=day)
    try:
        plans = rn.plans_for(day, s.data_dir, CandleCache(store), cal, p)
    except ValueError as e:
        console.print(f"[red]No plan for {day}: {e}[/]")
        raise typer.Exit(1) from e
    mode = "replay" if replay else "live"
    sess = rn.Session(s.data_dir, sid, plans, p, mode)
    for src, pl in plans.items():
        console.print(f"{src}: plan made at {pl.made_on} close {pl.prev_close:,.2f}, bias {pl.bias}")
    return s, store, sess


def _print(sess) -> None:
    from bna.live.runner import read_alerts

    for a in read_alerts(sess.dir.parent, sess.sid):
        console.print(f"{a['ts'][11:16]}  [bold]{a['title']}[/]  {a['body']}")


@alerts_app.command("live")
def live() -> None:
    """Watch today's session from Kite's websocket until 15:31 (start any time; it catches up)."""
    from bna.data.auth import NeedLoginError, valid_token
    from bna.data.instruments import resolve
    from bna.data.kite_client import api_credentials, connect
    from bna.live import runner as rn
    from bna.secrets import get_store

    s = _settings()
    now = datetime.now(s.app.tz).replace(tzinfo=None)
    today = now.date()
    sec = get_store(s)
    try:
        key, _ = api_credentials(sec)
        tok = valid_token(sec)
        client = connect(s, sec)
    except NeedLoginError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(3) from e
    try:
        token = resolve(client, s.data_dir, {"BANKNIFTY": s.market.banknifty})["BANKNIFTY"]
    except Exception:
        token = rn.BANKNIFTY_TOKEN
    s, _, sess = _session(today, replay=False)
    if rn.market_over(s.app.tz)():
        console.print("The session is over for today (after 15:31).")
        raise typer.Exit(0)
    seeded = rn.seed_from_kite(client, token, today, now)
    if len(seeded):
        sess.seed(seeded, now)
        console.print(f"Caught up on {len(seeded)} candles since 09:15.")
    sess.note = "Live from Kite"
    console.print("Listening to Kite's price stream. Ctrl+C or the Stop button ends it.")
    over = rn.market_over(s.app.tz)
    with suppress(KeyboardInterrupt):
        sess.run(
            rn.kite_ticks(key, tok.access_token, token, s.app.tz, lambda: over() or sess.stop_file.exists()),
            over,
        )
    _print(sess)


@alerts_app.command("replay")
def replay(
    day: Annotated[str, typer.Argument(help="A past session (YYYY-MM-DD) to replay from stored candles")],
    speed: Annotated[
        float, typer.Option(help="Market seconds per real second (60 = a candle every 5 s; 0 = instant)")
    ] = 60,
) -> None:
    """Replay a past session tick by tick to test the alerts (and browser notifications)."""
    from bna.live import runner as rn

    d = date.fromisoformat(day)
    _, store, sess = _session(d, replay=True)
    bars = rn.candles_for(store, d)
    if bars.empty:
        console.print(f"[red]No stored 5-minute candles for {d}.[/]")
        raise typer.Exit(1)
    sess.note = f"Replay of {d} at {speed:g}x"
    sess.run(iter(rn.replay_ticks(bars, speed)), lambda: False)
    _print(sess)
