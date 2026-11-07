"""`bna doctor`: one command that checks the whole setup.

Each check returns OK, WARN or FAIL. Any FAIL makes the command exit with code 1.
Later phases register more checks (Kite connectivity, Telegram, Anthropic, data quality).
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from bna.config import PROJECT_ROOT, Settings
from bna.secrets import SECRETS, FileStore, SecretStore, mask

CURRENT_PHASE = 1
DATA_SUBDIRS = ("parquet", "reports", "logs")


class Status(StrEnum):
    OK = "OK"
    WARN = "WARN"
    FAIL = "FAIL"


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: Status
    detail: str


@dataclass
class Context:
    settings: Settings
    store: SecretStore


Check = Callable[[Context], list[CheckResult]]
CHECKS: list[Check] = []


def check(fn: Check) -> Check:
    CHECKS.append(fn)
    return fn


@check
def python_version(_: Context) -> list[CheckResult]:
    v = sys.version_info
    ok = (v.major, v.minor) == (3, 12)
    return [CheckResult("python", Status.OK if ok else Status.FAIL, f"{v.major}.{v.minor}.{v.micro}")]


@check
def packages(_: Context) -> list[CheckResult]:
    missing = []
    for mod in ("pydantic", "pydantic_settings", "typer", "rich", "keyring", "tzdata"):
        try:
            importlib.import_module(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        return [CheckResult("packages", Status.FAIL, "missing: " + ", ".join(missing) + " (run: uv sync)")]
    return [CheckResult("packages", Status.OK, "all required packages import")]


@check
def config(ctx: Context) -> list[CheckResult]:
    s = ctx.settings
    b = s.budget
    return [
        CheckResult("config", Status.OK, f"env={s.env}, models={s.ai.model_live} / {s.ai.model_research}"),
        CheckResult(
            "budget",
            Status.OK,
            f"${b.monthly_usd:.0f}/month (live ${b.live_reserved_usd:.0f}, research ${b.research_usd:.0f})",
        ),
    ]


@check
def clock(ctx: Context) -> list[CheckResult]:
    now = datetime.now(ctx.settings.app.tz)
    return [CheckResult("timezone", Status.OK, f"{ctx.settings.app.timezone}, now {now:%a %d %b %Y %H:%M}")]


@check
def data_dir(ctx: Context) -> list[CheckResult]:
    root = ctx.settings.data_dir
    try:
        for sub in DATA_SUBDIRS:
            (root / sub).mkdir(parents=True, exist_ok=True)
        probe = root / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        return [CheckResult("data dir", Status.FAIL, f"{root}: {e}")]
    return [CheckResult("data dir", Status.OK, f"{root} (writable)")]


@check
def secrets(ctx: Context) -> list[CheckResult]:
    out: list[CheckResult] = []
    store = ctx.store
    if isinstance(store, FileStore) and (bad := store.loose_permissions()):
        out.append(
            CheckResult("secret files", Status.FAIL, "too open (need 600/700): " + ", ".join(map(str, bad)))
        )
    for spec in SECRETS.values():
        if spec.managed:
            continue
        try:
            value = store.get(spec.name)
        except Exception as e:  # keychain locked / unavailable
            out.append(CheckResult(f"secret {spec.name}", Status.FAIL, f"{store.backend} error: {e}"))
            continue
        if value:
            out.append(CheckResult(f"secret {spec.name}", Status.OK, mask(value)))
        else:
            needed_now = spec.needed_from_phase <= CURRENT_PHASE
            out.append(
                CheckResult(
                    f"secret {spec.name}",
                    Status.FAIL if needed_now else Status.WARN,
                    f"not set; needed from phase {spec.needed_from_phase} (bna secrets set {spec.name})",
                )
            )
    return out


@check
def kite_login(ctx: Context) -> list[CheckResult]:
    from bna.data.auth import describe, load_token

    rec = load_token(ctx.store)
    info = describe(rec)
    if info["status"] == "valid":
        return [CheckResult("kite login", Status.OK, f"{info['user']}, valid until {info['expires']}")]
    # Not a failure: the login is a daily step, and many jobs (backtests) don't need it.
    return [CheckResult("kite login", Status.WARN, f"{info['status']}; run: bna auth login")]


@check
def market_data(ctx: Context) -> list[CheckResult]:
    from bna.data.store import CandleStore

    store = CandleStore(ctx.settings.data_dir)
    out: list[CheckResult] = []
    for sym in ctx.settings.market.instruments():
        for tf in ctx.settings.market.timeframes:
            i = store.info(sym, tf)
            name = f"data {sym} {tf}"
            if not i.rows or i.first is None or i.last is None:
                out.append(CheckResult(name, Status.WARN, "no data yet (bna data update)"))
            else:
                out.append(
                    CheckResult(name, Status.OK, f"{i.rows:,} rows, {i.first:%Y-%m-%d} .. {i.last:%Y-%m-%d}")
                )
    return out


@check
def trading_calendar(ctx: Context) -> list[CheckResult]:
    import pandas as pd

    from bna.data import calendar as cal

    if not cal.EXPIRIES_FILE.exists():
        return [CheckResult("calendar", Status.WARN, "no expiry calendar yet (bna calendar build)")]
    df = pd.read_csv(cal.EXPIRIES_FILE)
    counts = df["status"].value_counts().to_dict()
    today = datetime.now(ctx.settings.app.tz).date()
    hol = cal.load_holidays()
    out = []
    bad = counts.get("mismatch", 0) + counts.get("no_file", 0)
    detail = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    out.append(CheckResult("calendar expiries", Status.FAIL if bad else Status.OK, detail))
    if not any(d.year == today.year for d in hol):
        out.append(
            CheckResult(
                "calendar holidays", Status.WARN, f"no NSE holidays for {today.year} (bna calendar holidays)"
            )
        )
    else:
        nxt = df[(df["date"] >= today.isoformat())]["date"].min()
        out.append(
            CheckResult("calendar holidays", Status.OK, f"{len(hol)} holidays stored; next expiry {nxt}")
        )
    return out


@check
def git_repo(_: Context) -> list[CheckResult]:
    if os.environ.get("BNA_ENV") == "prod":
        return []  # the Docker image has no .git
    try:
        r = subprocess.run(  # noqa: S603
            ["git", "-C", str(PROJECT_ROOT), "status", "--porcelain"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return [CheckResult("git", Status.WARN, f"git not available: {e}")]
    if r.returncode != 0:
        return [CheckResult("git", Status.WARN, "not a git repository")]
    changed = len([ln for ln in r.stdout.splitlines() if ln.strip()])
    return [CheckResult("git", Status.OK, "clean" if not changed else f"{changed} uncommitted change(s)")]


def run_checks(ctx: Context) -> list[CheckResult]:
    results: list[CheckResult] = []
    for fn in CHECKS:
        try:
            results += fn(ctx)
        except Exception as e:  # a broken check must not hide the others
            results.append(CheckResult(fn.__name__, Status.FAIL, f"check crashed: {e!r}"))
    return results
