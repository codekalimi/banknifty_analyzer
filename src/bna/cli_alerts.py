"""`bna alerts ...`: live buy/sell alerts from the day's plans (analysis only, never places orders)."""

from __future__ import annotations

import time as _time
from contextlib import suppress
from datetime import date, datetime, time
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
def live(
    oi: Annotated[bool, typer.Option(help="Also record the OI contracts (futures, options, banks)")] = True,
    strikes: Annotated[int, typer.Option(help="Option strikes each side of the price")] = 12,
) -> None:
    """Today's market stream from Kite until 15:31: plan alerts, plus live OI for the OI tab.

    Start any time; it catches up on the candles since 09:15. One websocket carries everything;
    if it goes quiet during market hours it reconnects and fills the gap from Kite's candles."""
    from bna.data.auth import NeedLoginError, valid_token
    from bna.data.calendar import past_trading_days
    from bna.data.instruments import resolve
    from bna.data.kite_client import api_credentials, connect
    from bna.data.live_oi import fetch_contracts, fetch_session_contracts, tidy
    from bna.data.store import CandleStore
    from bna.live import runner as rn
    from bna.live.feed import KiteFeed
    from bna.live.oi_recorder import OiRecorder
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

    rec: OiRecorder | None = None
    if oi:
        prev = [d for d in past_trading_days(CandleStore(s.data_dir)) if d < today]
        try:
            if not prev:
                raise LookupError("no earlier trading day in the candle data")
            with console.status("Fetching today's OI candles from Kite…"):
                df, contracts = fetch_session_contracts(client, s.data_dir, today, prev[-1], strikes)
            rec = OiRecorder(contracts, df)
            console.print(f"Recording OI for {len(contracts)} contracts.")
        except LookupError as e:
            console.print(f"[yellow]OI not recorded today: {e}[/]")

    over = rn.market_over(s.app.tz)
    tokens = [token] + (list(rec.by_token) if rec else [])
    feed = KiteFeed(key, tok.access_token, tokens, s.app.tz, lambda: over() or sess.stop_file.exists())
    sess.note = "Live from Kite"
    saved_at = 0.0

    def save_oi(force: bool = False) -> None:
        nonlocal saved_at
        if rec is None or (not force and _time.monotonic() - saved_at < 30):
            return
        saved_at = _time.monotonic()
        try:
            rec.save(s.data_dir, today)
        except OSError:
            console.print("[yellow]Could not save the OI file this time.[/]")

    def fill_gap() -> None:
        """After a stale spell: Kite's candles for what the stream missed."""
        n = datetime.now(s.app.tz).replace(tzinfo=None)
        try:
            sess.backfill(rn.seed_from_kite(client, token, today, n), n)
            if rec is not None:
                start = datetime.combine(today, time(9, 15))
                rec.seed(tidy(fetch_contracts(client, list(rec.by_token.values()), start, n)))
            feed.health.note(n, "gap filled from Kite candles")
        except Exception as e:  # keep streaming even if the catch-up fails
            feed.health.note(n, f"gap fill failed: {e}")

    def ticks():
        for batch in feed:
            sess.extra = {
                "feed": feed.health.public(),
                "oi": {"contracts": len(rec.by_token), "ticks": rec.ticks} if rec else None,
            }
            if feed.recovered:
                feed.recovered = False
                fill_gap()
            if batch is None:
                save_oi()
                yield None
                continue
            for m in batch:
                if m.token == token:
                    yield (m.ts, m.price)
                elif rec is not None:
                    rec.add(m.token, m.ts, m.price, m.volume, m.oi)
            save_oi()
            yield None

    console.print("Listening to Kite's price stream. Ctrl+C or the Stop button ends it.")
    try:
        with suppress(KeyboardInterrupt):
            sess.run(ticks(), over)
    finally:
        save_oi(force=True)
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
