"""The JSON API behind the React UI. Local only (127.0.0.1); analysis only, never places orders.

Reads go straight to the same functions the terminal and the Streamlit page use. Buttons that
change things (Kite login, data update, the paid Claude plan, a live OI fetch) start a background
job that runs the matching `bna` command; the page polls the job.

Requests that start jobs must carry the header `X-BNA: 1`. Browsers will not let another website
send that header to this server (no CORS is allowed), so a page you visit elsewhere cannot start
a paid plan behind your back.
"""

from __future__ import annotations

import asyncio
import json
import math
from datetime import date, datetime, time, timedelta
from typing import Any

import numpy as np
import pandas as pd
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from bna.agent.rules_only import make_plan
from bna.agent.schemas import Plan
from bna.api.jobs import KINDS, Jobs
from bna.backtest.review import summary
from bna.config import PROJECT_ROOT, load_settings
from bna.data import auth
from bna.data.calendar import TradingCalendar, past_trading_days
from bna.data.live_oi import live_path, load_live, recorded_days
from bna.data.marketview import CandleCache, MarketView
from bna.data.oi import OiStore
from bna.data.store import CandleStore
from bna.engine.facts import build_facts
from bna.engine.oi_live_read import agreement, banks, blocks, option_flow, so_far
from bna.engine.oi_read import BUILD_UP_LABEL, daily_closes, read_day
from bna.engine.oi_read import history as oi_history
from bna.engine.params import load_params
from bna.live import runner as alerts_rn
from bna.ops.budget import ledger_for
from bna.secrets import get_store
from bna.ui import service as sv

WEB_DIST = PROJECT_ROOT / "web" / "dist"
FINDINGS = PROJECT_ROOT / "research" / "oi_study" / "FINDINGS.md"
BOOK = PROJECT_ROOT / "research" / "own_findings" / "BANKNIFTY_OWN_FINDINGS.pdf"
MARKET_OPEN, MARKET_CLOSE = time(9, 15), time(15, 30)

BUILD_UP_MEANING = {
    "long_build": "New buyers came in with the rise. They are the next late-buyer pool: "
    "their stops sit below.",
    "short_cover": "Sellers were closing (stops and exits) into the rise: the fuel move. "
    "Fresh buyers did not add.",
    "short_build": "New sellers came in with the fall. Their stops sit above: fuel for a squeeze later.",
    "long_unwind": "Buyers were closing (stops and exits) into the fall. Fresh sellers did not add.",
    "neutral": "Price or OI moved too little to read.",
}

s = load_settings()
store = CandleStore(s.data_dir)
jobs = Jobs()
app = FastAPI(title="BankNifty analyzer", docs_url=None, redoc_url=None)

# ------------------------------------------------------------------ helpers


def clean(x: Any) -> Any:
    """Make numpy/pandas values JSON-safe (NaN -> None, dates -> ISO strings)."""
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [clean(v) for v in x]
    if isinstance(x, pd.DataFrame):
        return [clean(r) for r in x.to_dict("records")]
    if isinstance(x, pd.Timestamp):
        return None if pd.isna(x) else x.isoformat()
    if isinstance(x, datetime | date):
        return x.isoformat()
    if isinstance(x, np.bool_):
        return bool(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, float | np.floating):
        return None if math.isnan(x) or math.isinf(x) else float(x)
    if x is pd.NA or x is pd.NaT:
        return None
    return x


def ok(data: Any) -> JSONResponse:
    return JSONResponse(clean(data))


def parse_day(d: str) -> date:
    try:
        return date.fromisoformat(d)
    except ValueError as e:
        raise HTTPException(400, f"bad date {d!r}") from e


def data_stamp() -> float:
    return max((f.stat().st_mtime for f in store.files("BANKNIFTY", "5minute")), default=0.0)


def plans_stamp() -> float:
    return max((f.stat().st_mtime for f in sv.saved_plans(s.data_dir)), default=0.0)


_cache: dict[tuple, Any] = {}


def cached(key: tuple, fn):
    if key not in _cache:
        if len(_cache) > 200:
            _cache.clear()
        _cache[key] = fn()
    return _cache[key]


def calendar() -> TradingCalendar:
    return cached(("cal", data_stamp()), lambda: TradingCalendar.load(s.data_dir))


def candle_cache() -> CandleCache:
    return cached(("cc", data_stamp()), lambda: CandleCache(store))


def now() -> datetime:
    return datetime.now(s.app.tz).replace(tzinfo=None)


def market_open(t: datetime | None = None) -> bool:
    t = t or now()
    return t.weekday() < 5 and MARKET_OPEN <= t.time() <= MARKET_CLOSE


def plan_json(plan: Plan) -> dict:
    bands = sv.open_bands(plan)
    return {
        "bias": plan.bias,
        "confidence": plan.confidence,
        "made_on": plan.made_on,
        "for_day": plan.for_day,
        "prev_close": plan.prev_close,
        "flat_band": plan.flat_band,
        "invalidation": plan.invalidation,
        "reasoning": plan.reasoning,
        "policy": plan.policy,
        "key_levels": [{"price": lv.price, "role": lv.role, "note": lv.note} for lv in plan.key_levels],
        "scenarios": [
            {
                "type": ot,
                "label": sv.OPEN_LABEL[ot],
                "band": bands[ot],
                "action": plan.scenarios[ot].action,  # type: ignore[index]
                "lines": sv.scenario_lines(plan.scenarios[ot]),  # type: ignore[index]
                "note": plan.scenarios[ot].note,  # type: ignore[index]
                "rules": plan.scenarios[ot].rules,  # type: ignore[index]
            }
            for ot in sv.OPEN_TYPES
        ],
    }


def bars_json(b: pd.DataFrame) -> list[dict]:
    b = b.sort_values("ts")
    return [
        {"t": t.isoformat(), "o": o, "h": h, "l": lo, "c": c}
        for t, o, h, lo, c in zip(
            pd.to_datetime(b["ts"]), b["open"], b["high"], b["low"], b["close"], strict=True
        )
    ]


def reviews(days: int) -> pd.DataFrame:
    return cached(
        ("rev", data_stamp(), plans_stamp(), days),
        lambda: sv.collect_reviews(s.data_dir, candle_cache(), calendar(), load_params(), days),
    )


# ------------------------------------------------------------------ status


@app.get("/api/status")
def status() -> JSONResponse:
    tok = auth.describe(auth.load_token(get_store(s)), datetime.now(s.app.tz))
    last = store.last_ts("BANKNIFTY", "day")
    led = ledger_for(s)
    oi_days = OiStore(s.data_dir).days()
    return ok(
        {
            "login": tok,
            "data_up_to": last.date() if last is not None else None,
            "spend": led.month_spend(),
            "budget": s.budget.monthly_usd,
            "oi_up_to": oi_days[-1] if oi_days else None,
            "now": now(),
            "market_open": market_open(),
            "jobs": [j.public() for j in jobs.running()],
        }
    )


@app.get("/api/days")
def days() -> JSONResponse:
    """Trading days to plan from (newest first; weekend and Muhurat sessions left out)."""
    d = [x for x in past_trading_days(store) if x.weekday() < 5]
    return ok({"days": list(reversed(d[-120:]))})


# ------------------------------------------------------------------ one plan day


def _vix(day: date) -> tuple[float | None, float | None]:
    v = store.read("VIX", "day", day - timedelta(days=15), day + timedelta(days=1))
    v = v[pd.to_datetime(v["ts"]).dt.date <= day]
    if v.empty:
        return None, None
    close = float(v["close"].iloc[-1])
    return close, (close - float(v["close"].iloc[-2]) if len(v) > 1 else None)


@app.get("/api/day/{d}")
def day(d: str) -> JSONResponse:
    made_on = parse_day(d)

    def build() -> dict:
        try:
            facts = build_facts(MarketView(candle_cache(), made_on), calendar(), load_params())
        except ValueError as e:
            raise HTTPException(404, str(e)) from e
        cal = facts.calendar
        t = facts.today
        vix, vix_chg = _vix(made_on)
        daily = store.read("BANKNIFTY", "day", made_on - timedelta(days=60), made_on + timedelta(days=1))
        daily = daily[pd.to_datetime(daily["ts"]).dt.date <= made_on]
        next_is_expiry = bool(cal.next_expiry and cal.next_expiry == cal.next_trading_day)
        exp = sv.expected_range(vix, t.close) if vix else None
        rules = make_plan(facts, load_params())
        return {
            "made_on": made_on,
            "for_day": cal.next_trading_day,
            "next_is_expiry": next_is_expiry,
            "today": {
                "close": t.close,
                "change": t.change,
                "range": t.range,
                "low": t.low,
                "high": t.high,
                "close_pos": t.close_pos,
            },
            "vix": vix,
            "vix_change": vix_chg,
            "expected": {"pct": exp[0], "pts": exp[1]} if exp else None,
            "notes": sv.data_notes(daily, vix, next_is_expiry),
            "rules": plan_json(rules) | {"reasoning": rules.reasoning},
        }

    base = cached(("day", made_on, data_stamp()), build)
    saved = sv.saved_for(s.data_dir, made_on)
    ai = None
    if saved is not None:
        ai = plan_json(saved.plan) | {
            "answers": saved.answers,
            "note": saved.note,
            "cost_usd": saved.cost_usd,
            "file": saved.path.name,
        }
    return ok(base | {"ai": ai})


@app.get("/api/day/{d}/bars")
def day_bars(d: str, sessions: int = 3) -> JSONResponse:
    made_on = parse_day(d)
    b = store.read("BANKNIFTY", "5minute", made_on - timedelta(days=10), made_on + timedelta(days=1))
    b["ts"] = pd.to_datetime(b["ts"])
    b = b[b["ts"].dt.date <= made_on]
    keep = sorted(set(b["ts"].dt.date))[-sessions:]
    return ok({"bars": bars_json(b[b["ts"].dt.date.isin(keep)])})


@app.get("/api/session/{d}")
def session(d: str) -> JSONResponse:
    day_ = parse_day(d)
    b = store.read("BANKNIFTY", "5minute", day_, day_ + timedelta(days=1))
    return ok({"bars": bars_json(b) if len(b) else []})


# ------------------------------------------------------------------ plan vs market, track record


@app.get("/api/review/{d}")
def review(d: str) -> JSONResponse:
    made_on = parse_day(d)
    rv = reviews(60)
    rows = rv[rv["made_on"] == made_on] if len(rv) else rv
    return ok(
        {
            "ai": rows[rows["source"] == "ai"].iloc[0].to_dict()
            if len(rows) and (rows["source"] == "ai").any()
            else None,
            "rules": rows[rows["source"] == "rules"].iloc[0].to_dict()
            if len(rows) and (rows["source"] == "rules").any()
            else None,
        }
    )


@app.get("/api/record")
def record(days: int = 60) -> JSONResponse:
    days = max(10, min(days, 500))
    rv = reviews(days)
    ai = rv[rv["source"] == "ai"] if len(rv) else rv
    ru = rv[rv["source"] == "rules"] if len(rv) else rv
    same = ru[ru["made_on"].isin(set(ai["made_on"]))] if len(ai) else ru.iloc[0:0]
    reviewed = {str(x) for x in ai["made_on"]} if len(ai) else set()
    pending = []
    for p in sv.saved_plans(s.data_dir):
        if p.stem not in reviewed:
            try:
                pending.append(sv.load_saved(p).plan.for_day)
            except Exception:  # noqa: S112 (a broken file is skipped, as in the Streamlit page)
                continue
    rows = rv.sort_values(["for_day", "source"], ascending=[False, True]) if len(rv) else rv
    return ok(
        {
            "summary": {"ai": summary(ai), "rules_same": summary(same), "rules": summary(ru)},
            "rows": rows,
            "pending": pending,
        }
    )


# ------------------------------------------------------------------ open interest: end of day


@app.get("/api/oi/{d}")
def oi_eod(d: str) -> JSONResponse:
    day_ = parse_day(d)
    ois = OiStore(s.data_dir)

    def build() -> dict:
        closes = daily_closes(candle_cache())
        have = [x for x in ois.days() if x <= day_][-75:]
        hist = oi_history(ois, closes, have)
        if len(hist):
            mu, sd = hist["pcr"].rolling(60).mean().shift(1), hist["pcr"].rolling(60).std().shift(1)
            hist["pcr_z"] = (hist["pcr"] - mu) / sd
            hist = hist.tail(15)
        prev = closes[closes.index < day_]
        r = read_day(ois.load(day_), day_, closes.get(day_), float(prev.iloc[-1]) if len(prev) else None)
        if r is None:
            return {"available": False, "verdict": sv.OI_VERDICT}
        z = None
        if len(hist) and hist["day"].iloc[-1] == day_:
            z = hist["pcr_z"].iloc[-1]
        chain = r.chain[(r.chain["strike"] - r.spot).abs() <= r.spot * 0.04]

        def lv(x):
            return {"strike": x.strike, "value": x.value} if x else None

        return {
            "available": True,
            "day": day_,
            "spot": r.spot,
            "price_pct": r.price_pct,
            "expiry": r.expiry,
            "days_to_expiry": r.days_to_expiry,
            "fut_oi_pct": r.fut_oi_pct,
            "build_up": r.build_up,
            "build_up_label": BUILD_UP_LABEL.get(r.build_up or "", "?"),
            "meaning": BUILD_UP_MEANING.get(r.build_up or "", ""),
            "call_wall": lv(r.call_wall),
            "call_wall2": lv(r.call_wall2),
            "put_wall": lv(r.put_wall),
            "put_wall2": lv(r.put_wall2),
            "call_added": lv(r.call_added),
            "put_added": lv(r.put_added),
            "pcr": r.pcr,
            "pcr_z": z,
            "high_pcr_up_day": bool(
                z is not None and not math.isnan(z) and z >= sv.PCR_HIGH_Z and (r.price_pct or 0) >= 0.5
            ),
            "max_pain": r.max_pain,
            "chain": chain,
            "history": hist.iloc[::-1] if len(hist) else [],
            "verdict": sv.OI_VERDICT,
        }

    stamp = (
        max((p.stat().st_mtime for p in ois.root.glob("*/*.parquet")), default=0.0)
        if ois.root.exists()
        else 0
    )
    return ok(cached(("oi", day_, data_stamp(), stamp), build))


@app.get("/api/findings")
def findings() -> JSONResponse:
    return ok({"markdown": FINDINGS.read_text(encoding="utf-8") if FINDINGS.exists() else ""})


# ------------------------------------------------------------------ open interest: live (Kite)


@app.get("/api/live/days")
def live_days() -> JSONResponse:
    n = now()
    ds = set(recorded_days(s.data_dir))
    if n.weekday() < 5:
        ds.add(n.date())
    ds |= {x for x in past_trading_days(store)[-5:] if x.weekday() < 5}
    return ok({"days": sorted(ds, reverse=True), "today": n.date(), "market_open": market_open(n)})


@app.get("/api/live/{d}")
def live(d: str, window: int = 15) -> JSONResponse:
    day_ = parse_day(d)
    window = window if window in (15, 30, 60) else 15
    p = live_path(s.data_dir, day_)
    job = jobs.latest("live")
    job_info = job.public() if job else None
    if not p.exists():
        return ok({"available": False, "job": job_info})
    mtime = p.stat().st_mtime

    def build() -> dict:
        df = load_live(s.data_dir, day_)
        if df is None or not (df["ts"].dt.date == day_).any():
            return {"available": False}
        sf = so_far(df, day_)
        bl = blocks(df, day_, window)
        bk = banks(df, day_, window)
        flow = option_flow(df, day_, window)
        if sf is not None and len(flow):
            flow = flow[(flow["strike"] - sf["close"]).abs() <= sf["close"] * 0.04]
        fut = df[(df["name"] == "BANKNIFTY") & (df["kind"] == "FUT") & (df["ts"].dt.date == day_)]
        closes = daily_closes(candle_cache())
        prev = closes[closes.index < day_]
        off = read_day(
            OiStore(s.data_dir).load(day_),
            day_,
            closes.get(day_),
            float(prev.iloc[-1]) if len(prev) else None,
        )
        return {
            "available": True,
            "so_far": (sf | {"label": BUILD_UP_LABEL[sf["build_up"]]}) if sf else None,
            "blocks": bl.assign(label=bl["build_up"].map(BUILD_UP_LABEL)) if len(bl) else [],
            "banks": bk.assign(
                label=bk["build_up"].map(BUILD_UP_LABEL), win_label=bk["win_build_up"].map(BUILD_UP_LABEL)
            )
            if len(bk)
            else [],
            "agreement": agreement(bk),
            "flow": flow,
            "price": [{"t": t.isoformat(), "c": c} for t, c in zip(fut["ts"], fut["close"], strict=True)],
            "official": {
                "build_up": off.build_up,
                "label": BUILD_UP_LABEL.get(off.build_up, "?"),
                "fut_oi_pct": off.fut_oi_pct,
            }
            if off is not None and off.build_up
            else None,
        }

    out = cached(("live", day_, window, mtime, data_stamp()), build)
    return ok(out | {"fetched_at": datetime.fromtimestamp(mtime), "job": job_info})


# ------------------------------------------------------------------ live plan alerts


def _sid(sid: str) -> str:
    day_ = sid.removeprefix("replay-")
    parse_day(day_)
    return sid


def _alert_status(sid: str) -> dict | None:
    st = alerts_rn.read_status(s.data_dir, sid)
    if st and st.get("running") and not alerts_rn.pid_alive(st.get("pid")):
        st["running"] = False  # the process died without saying so
    return st


@app.get("/api/alerts/{sid}")
def alerts(sid: str) -> JSONResponse:
    """All alerts so far for a session ('YYYY-MM-DD' live, 'replay-YYYY-MM-DD' replay) and its status."""
    sid = _sid(sid)
    return ok({"sid": sid, "alerts": alerts_rn.read_alerts(s.data_dir, sid), "status": _alert_status(sid)})


@app.get("/api/alerts/{sid}/stream")
async def alerts_stream(sid: str, request: Request, after: int = 0) -> StreamingResponse:
    """Server-sent events: each new alert as `alert`, the status every 2 seconds as `status`."""
    sid = _sid(sid)

    async def gen():
        last_id = request.headers.get("last-event-id", "")  # sent by the browser on a reconnect
        sent, beat = max(after, int(last_id) if last_id.isdigit() else 0), 0
        while not await request.is_disconnected():
            for a in alerts_rn.read_alerts(s.data_dir, sid, sent):
                sent += 1
                yield f"event: alert\nid: {sent}\ndata: {json.dumps(a)}\n\n"
            if beat % 2 == 0:
                yield f"event: status\ndata: {json.dumps(clean(_alert_status(sid)))}\n\n"
            beat += 1
            await asyncio.sleep(1)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@app.post("/api/alerts/{sid}/stop")
def alerts_stop(sid: str, request: Request, x_bna: str | None = Header(default=None)) -> JSONResponse:
    _guard(request, x_bna)
    sid = _sid(sid)
    alerts_rn.request_stop(s.data_dir, sid)
    return ok({"stopping": sid})


# ------------------------------------------------------------------ jobs (buttons)


class JobRequest(BaseModel):
    kind: str
    day: str | None = None
    window: int | None = None


def _steps(req: JobRequest) -> list[tuple[list[str], int]]:
    if req.kind == "login":
        return [(["auth", "login", "--timeout", "300"], 330)]
    if req.kind == "update":
        return [(["data", "update"], 1800), (["oi", "update"], 600)]
    if req.kind == "plan":
        if not req.day:
            raise HTTPException(400, "plan needs a day")
        parse_day(req.day)
        return [(["ai", "plan", req.day], 900)]
    if req.kind == "alerts":
        return [(["alerts", "live"], 8 * 3600)]
    if req.kind == "replay":
        if not req.day:
            raise HTTPException(400, "replay needs a day")
        parse_day(req.day)
        speed = req.window if req.window in (0, 30, 60, 120, 300) else 60
        return [(["alerts", "replay", req.day, "--speed", str(speed)], 3600)]
    if req.kind == "live":
        args = ["oi", "live"] + ([req.day] if req.day else [])
        parse_day(req.day) if req.day else None
        return [([*args, "--window", str(req.window or 15)], 300)]
    raise HTTPException(400, f"unknown job {req.kind!r}; one of {KINDS}")


def _guard(request: Request, x_bna: str | None) -> None:
    if x_bna != "1":
        raise HTTPException(403, "missing X-BNA header")
    origin = request.headers.get("origin")
    if origin and not origin.startswith(("http://127.0.0.1", "http://localhost")):
        raise HTTPException(403, "requests from other sites are refused")


@app.post("/api/jobs")
def start_job(req: JobRequest, request: Request, x_bna: str | None = Header(default=None)) -> JSONResponse:
    _guard(request, x_bna)
    steps = _steps(req)
    job = jobs.start(req.kind, [c for st in steps for c in st[0]], steps)
    return ok(job.public())


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> JSONResponse:
    j = jobs.get(job_id)
    if j is None:
        raise HTTPException(404, "no such job")
    return ok(j.public())


def _after_job(job) -> None:
    _cache.clear()


jobs.on_finish.append(_after_job)


@app.get("/api/book")
def book() -> FileResponse:
    if not BOOK.exists():
        raise HTTPException(404, "book not found")
    return FileResponse(BOOK, media_type="application/pdf", filename=BOOK.name)


# ------------------------------------------------------------------ the page


@app.middleware("http")
async def no_cache_api(request: Request, call_next):
    resp = await call_next(request)
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


if WEB_DIST.exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str) -> FileResponse:
    if path.startswith("api/"):
        raise HTTPException(404, "not found")
    f = (WEB_DIST / path).resolve()
    if path and f.is_file() and WEB_DIST.resolve() in f.parents:
        return FileResponse(f)
    index = WEB_DIST / "index.html"
    if not index.exists():
        raise HTTPException(503, "The page is not built yet. Run: uv run bna web (it builds it).")
    return FileResponse(index)
