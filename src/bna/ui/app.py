"""BankNifty analyzer web UI (local only). Start it with `uv run bna ui`.

Analysis only: nothing here places orders. Actions that change state (Kite login, data
download, the paid Claude plan) run the same `bna` commands as the terminal, so the UI and
the CLI always behave the same.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from bna.agent.rules_only import make_plan
from bna.agent.schemas import Plan
from bna.backtest.review import summary
from bna.config import load_settings
from bna.data import auth
from bna.data.calendar import TradingCalendar
from bna.data.live_oi import live_path, load_live, recorded_days
from bna.data.marketview import CandleCache, MarketView
from bna.data.oi import OiStore
from bna.data.store import CandleStore
from bna.engine.facts import Facts, build_facts
from bna.engine.oi_live_read import agreement, banks, blocks, option_flow, so_far
from bna.engine.oi_read import BUILD_UP_LABEL, OiRead, daily_closes, read_day
from bna.engine.oi_read import history as oi_history
from bna.engine.params import load_params
from bna.ops.budget import ledger_for
from bna.secrets import get_store
from bna.ui import service as sv

st.set_page_config(page_title="BankNifty Analyzer", page_icon="📈", layout="wide")

UP, DOWN, BLUE, GREY = "#1baf7a", "#eb6834", "#2a78d6", "#8a8984"
ROLE_COLOR = {
    "support": UP,
    "resistance": DOWN,
    "operator": BLUE,
    "target": UP,
    "gap": GREY,
    "invalidation": GREY,
}
BIAS_ICON = {"bullish": "🟢 Bullish", "bearish": "🔴 Bearish", "neutral": "⚪ Neutral"}

s = load_settings()
store = CandleStore(s.data_dir)


# ------------------------------------------------------------------ cached data


def _data_stamp() -> float:
    files = store.files("BANKNIFTY", "5minute")
    return max((f.stat().st_mtime for f in files), default=0.0)


@st.cache_data(show_spinner=False)
def _facts(day: date, stamp: float) -> Facts:
    cal = TradingCalendar.load(s.data_dir)
    return build_facts(MarketView(CandleCache(store), day), cal, load_params())


@st.cache_data(show_spinner=False)
def _daily(symbol: str, day: date, stamp: float) -> pd.DataFrame:
    return store.read(symbol, "day", day - timedelta(days=60), day + timedelta(days=1))


@st.cache_data(show_spinner=False)
def _bars(day: date, stamp: float) -> pd.DataFrame:
    return store.read("BANKNIFTY", "5minute", day - timedelta(days=4), day + timedelta(days=1))


def _plans_stamp() -> float:
    return max((f.stat().st_mtime for f in sv.saved_plans(s.data_dir)), default=0.0)


@st.cache_data(show_spinner="Checking past plans against the market…")
def _reviews(stamp: float, plans_stamp: float, rules_days: int) -> pd.DataFrame:
    cache = CandleCache(store)
    return sv.collect_reviews(s.data_dir, cache, TradingCalendar.load(s.data_dir), load_params(), rules_days)


def _oi_stamp() -> float:
    root = OiStore(s.data_dir).root
    return max((p.stat().st_mtime for p in root.glob("*/*.parquet")), default=0.0) if root.exists() else 0.0


@st.cache_data(show_spinner=False)
def _oi(day: date, stamp: float, oi_stamp: float) -> tuple[OiRead | None, pd.DataFrame]:
    """The day's OI reading and the last 15 days of readings."""
    ois = OiStore(s.data_dir)
    closes = daily_closes(CandleCache(store))
    have = [d for d in ois.days() if d <= day][-75:]  # 60 days for the PCR normal, 15 shown
    hist = oi_history(ois, closes, have)
    if len(hist):
        mu, sd = hist["pcr"].rolling(60).mean().shift(1), hist["pcr"].rolling(60).std().shift(1)
        hist["pcr_z"] = (hist["pcr"] - mu) / sd
        hist = hist.tail(15)
    prev = closes[closes.index < day]
    r = read_day(ois.load(day), day, closes.get(day), float(prev.iloc[-1]) if len(prev) else None)
    return r, hist


@st.cache_data(show_spinner=False)
def _session(day: date, stamp: float) -> pd.DataFrame:
    b = store.read("BANKNIFTY", "5minute", day, day + timedelta(days=1))
    b["ts"] = pd.to_datetime(b["ts"])
    return b


def candle_fig(bars: pd.DataFrame, xfmt: str, height: int = 520) -> go.Figure:
    fig = go.Figure(
        go.Candlestick(
            x=bars.ts.dt.strftime(xfmt),
            open=bars.open,
            high=bars.high,
            low=bars.low,
            close=bars.close,
            increasing_line_color=UP,
            increasing_fillcolor=UP,
            decreasing_line_color=DOWN,
            decreasing_fillcolor=DOWN,
            name="BankNifty 5 min",
        )
    )
    fig.update_layout(
        height=height,
        xaxis_rangeslider_visible=False,
        margin={"l": 10, "r": 120, "t": 30, "b": 10},
        showlegend=False,
        xaxis={"type": "category", "nticks": 12},
        yaxis={"tickformat": ",.0f"},
    )
    return fig


def hline(
    fig: go.Figure, y: float, color: str, text: str, dash: str = "dot", pos: str = "bottom right"
) -> None:
    fig.add_hline(
        y=y,
        line_width=1.5,
        line_dash=dash,
        line_color=color,
        annotation_text=text,
        annotation_position=pos,
        annotation_font_size=11,
    )


def _trading_days(stamp: float) -> list[date]:
    d = store.read("BANKNIFTY", "day", date.today() - timedelta(days=120))
    return sorted({ts.date() for ts in pd.to_datetime(d["ts"])}, reverse=True)


# ------------------------------------------------------------------ sidebar: status + actions

stamp = _data_stamp()
with st.sidebar:
    st.title("📈 BankNifty")
    st.caption("Analysis only. It never places orders; you decide.")

    tok = auth.describe(auth.load_token(get_store(s)), datetime.now(s.app.tz))
    last = store.last_ts("BANKNIFTY", "day")
    led = ledger_for(s)
    spent = led.month_spend()

    st.subheader("Status")
    st.markdown(
        f"**Kite login:** {'✅ valid until ' + tok['expires'] if tok['status'] == 'valid' else '⚠️ ' + tok['status']}  \n"
        f"**Data up to:** {last:%a %d %b %Y}  \n"
        f"**AI spend this month:** ${spent:.2f} of ${s.budget.monthly_usd:.0f}"
        if last
        else "No data yet."
    )
    st.progress(min(spent / s.budget.monthly_usd, 1.0))

    st.subheader("Daily steps")
    st.caption("After 15:30 on a trading day: 1, then 2, then make the plan.")
    if st.button("1 · Log in to Kite", width="stretch", help="Opens the Kite login page in your browser"):
        with st.spinner("Waiting for you to log in on the Kite page (up to 5 minutes)…"):
            code, out = sv.run_bna(["auth", "login", "--timeout", "300"], timeout=330)
        (st.success if code == 0 else st.error)(out.splitlines()[-1] if out else f"exit {code}")
    if st.button("2 · Update data", width="stretch", help="Downloads today's candles from Kite"):
        with st.spinner("Downloading new candles…"):
            code, out = sv.run_bna(["data", "update"], timeout=1800)
        if code == 0:
            with st.spinner("Reading NSE's open-interest file…"):
                oi_code, oi_out = sv.run_bna(["oi", "update"], timeout=600)
            out += "\n\n" + oi_out
            st.success(
                "Data updated."
                if oi_code == 0
                else "Candles updated; the NSE open-interest file failed (try again later)."
            )
            st.cache_data.clear()
        elif code == 3:
            st.error("Kite login needed: press step 1 first.")
        else:
            st.error("Update failed.")
        with st.expander("Details"):
            st.code(out or "(no output)")

    days = _trading_days(stamp)
    if not days:
        st.stop()
    st.subheader("Plan day")
    qd = st.query_params.get("day")
    made_on = st.selectbox(
        "Plan made at the close of",
        days,
        index=next((i for i, d in enumerate(days) if str(d) == qd), 0),
        format_func=lambda d: f"{d:%a %d %b %Y}",
        help="The plan is for the next trading session after this day.",
    )


# ------------------------------------------------------------------ main

facts = _facts(made_on, stamp)
cal = facts.calendar
for_day = cal.next_trading_day
st.header(f"Plan for {for_day:%A %d %b %Y}" if for_day else "Plan")
st.caption(f"Made from the close of {made_on:%A %d %b %Y}. Analysis only: it never trades.")

# ---- numbers row
daily = _daily("BANKNIFTY", made_on, stamp)
daily = daily[pd.to_datetime(daily.ts).dt.date <= made_on]
vix = _daily("VIX", made_on, stamp)
vix = vix[pd.to_datetime(vix.ts).dt.date <= made_on]
vix_close = float(vix.close.iloc[-1]) if len(vix) else None
t = facts.today
cols = st.columns(5)
cols[0].metric("Close", f"{t.close:,.0f}", f"{t.change:+,.0f} pts")
cols[1].metric("Day range", f"{t.range:,.0f} pts")
cols[1].caption(f"{t.low:,.0f} to {t.high:,.0f}")
cols[2].metric("Close position", f"{t.close_pos:.0%}")
cols[2].caption("0% = at the low, 100% = at the high")
if vix_close:
    pct, pts = sv.expected_range(vix_close, t.close)
    vix_chg = vix_close - float(vix.close.iloc[-2]) if len(vix) > 1 else None
    cols[3].metric(
        "VIX", f"{vix_close:.2f}", f"{vix_chg:+.2f}" if vix_chg is not None else None, delta_color="inverse"
    )
    cols[4].metric("Expected range", f"~{pts:,.0f} pts")
    cols[4].caption(f"VIX x 0.076 = {pct:.2f}%")

tab_plan, tab_review, tab_record, tab_chart, tab_oi, tab_rules, tab_book = st.tabs(
    [
        "🧠 Claude plan",
        "✅ Plan vs market",
        "📈 Track record",
        "📊 Chart",
        "🧭 Open interest",
        "⚙️ Rules plan (free)",
        "📘 Book & help",
    ]
)

next_is_expiry = bool(cal.next_expiry and cal.next_expiry == for_day)
notes = sv.data_notes(daily, vix_close, next_is_expiry)


def show_plan(plan: Plan) -> None:
    st.subheader(f"{BIAS_ICON[plan.bias]} · confidence {plan.confidence:.0%}")
    st.caption("Confidence 30–50% is normal; above 70% is rare. The chart explains maybe 70–80% (R32).")
    bands = sv.open_bands(plan)
    for col, ot in zip(st.columns(3), sv.OPEN_TYPES, strict=True):
        sc = plan.scenarios[ot]  # type: ignore[index]
        with col.container(border=True):
            st.markdown(f"#### {sv.OPEN_LABEL[ot]}")
            st.caption(f"If it {bands[ot]}")
            st.markdown("\n".join(f"- {line}" for line in sv.scenario_lines(sc)))
            if sc.note:
                st.info(sc.note)
            if sc.rules:
                st.caption("Rules: " + ", ".join(sc.rules))
    if plan.invalidation:
        st.warning(f"**The plan is wrong if:** {plan.invalidation}")


with tab_plan:
    saved = sv.saved_for(s.data_dir, made_on)
    left, right = st.columns([3, 2])
    with right, st.container(border=True):
        st.markdown("**Ask Claude for this plan**")
        st.caption(
            "Costs about $0.40–0.90 per plan (it reads all the lessons each time). "
            "If the monthly budget is used up, you get the free rules plan instead."
        )
        sure = st.checkbox("Yes, spend for one plan", key=f"sure-{made_on}")
        label = "Make a new Claude plan" if saved else "Make the Claude plan"
        if st.button(label, disabled=not sure, type="primary", width="stretch"):
            with st.spinner("The analyst is reading the chart (about 1–3 minutes)…"):
                code, out = sv.run_bna(["ai", "plan", str(made_on)], timeout=900)
            if code == 0:
                st.success("Plan ready.")
                saved = sv.saved_for(s.data_dir, made_on)
            else:
                st.error("The plan failed.")
            with st.expander("Details"):
                st.code(out or "(no output)")
    with left:
        st.markdown("**From my 11-year data study**")
        st.markdown("\n".join(f"- {n}" for n in notes))

    if saved is None:
        st.info("No Claude plan yet for this day. Tick the box and press the button on the right.")
    else:
        if saved.note:
            st.warning(saved.note)
        show_plan(saved.plan)
        if saved.answers:
            st.markdown("### The 7 operator questions")
            for k, v in saved.answers.items():
                with st.expander(k.replace("_", " ").capitalize()):
                    st.write(v)
        st.markdown("### Teacher's explanation")
        st.write(saved.plan.reasoning)
        with st.expander("Key levels"):
            st.dataframe(sv.as_records(saved.plan.key_levels), hide_index=True, width="stretch")
        cost = f" · cost ${saved.cost_usd:.2f}" if saved.cost_usd else ""
        st.caption(f"Saved in {saved.path.name} · model {saved.plan.policy}{cost}")


with tab_chart:
    bars = _bars(made_on, stamp)
    bars["ts"] = pd.to_datetime(bars["ts"])
    bars = bars[bars.ts.dt.date <= made_on]
    days_shown = sorted(set(bars.ts.dt.date))[-3:]
    bars = bars[bars.ts.dt.date.isin(days_shown)]
    fig = candle_fig(bars, "%a %H:%M", height=560)
    plan_for_chart = saved.plan if saved else None
    if plan_for_chart:
        lo, hi = float(bars.low.min()), float(bars.high.max())
        pad = (hi - lo) * 0.6
        last_y = None
        for lv in sorted(plan_for_chart.key_levels, key=lambda v: v.price):
            if not lo - pad <= lv.price <= hi + pad:
                continue
            near = last_y is not None and lv.price - last_y < (hi - lo) * 0.04
            fig.add_hline(
                y=lv.price,
                line_width=1,
                line_dash="dot",
                line_color=ROLE_COLOR.get(lv.role, GREY),
                annotation_text=f"{lv.price:,.0f} {lv.role}",
                annotation_position="top right" if near else "bottom right",
                annotation_font_size=11,
            )
            last_y = lv.price
    st.plotly_chart(fig, width="stretch", theme="streamlit")
    st.caption(
        "Last 3 sessions, 5-minute candles. Dotted lines are the Claude plan's key levels "
        "(green support/target, orange resistance, blue operator, grey gaps and invalidation)."
        if plan_for_chart
        else "Last 3 sessions, 5-minute candles. Make the Claude plan to see its levels here."
    )


def _oi_bars(
    chain: pd.DataFrame, close: float, cols: tuple[str, str], title: str, r: OiRead | None = None
) -> go.Figure:
    c = chain[(chain["strike"] - close).abs() <= close * 0.04]
    fig = go.Figure()
    for col, name, color in ((cols[0], "Calls", DOWN), (cols[1], "Puts", UP)):
        fig.add_bar(
            x=c["strike"], y=c[col] / 1e5, name=name, marker_color=color,
            hovertemplate="%{x:,.0f}: %{y:,.1f} lakh<extra>" + name + "</extra>",
        )  # fmt: skip
    fig.add_vline(
        x=close,
        line_dash="dot",
        line_color=GREY,
        annotation_text=f"close {close:,.0f}",
        annotation_font_size=11,
    )
    fig.update_layout(
        title={"text": title, "font": {"size": 14}},
        height=330,
        barmode="group",
        bargap=0.25,
        margin={"l": 10, "r": 10, "t": 40, "b": 10},
        legend={"orientation": "h", "y": 1.12, "x": 1, "xanchor": "right"},
        xaxis={"tickformat": ",.0f", "title": None},
        yaxis={"title": "lakh units", "tickformat": ",.2~f"},
    )
    return fig


FINDINGS = Path(__file__).resolve().parents[3] / "research" / "oi_study" / "FINDINGS.md"

with tab_oi:
    sub_live, sub_eod = st.tabs(["⚡ Live today (Kite)", "🌙 End of day (NSE)"])
with sub_eod:
    r, oi_hist = _oi(made_on, stamp, _oi_stamp())
    if r is None:
        st.info(
            "No open-interest data for this day yet. Press **2 · Update data** "
            "(it also reads NSE's daily F&O file, published in the evening)."
        )
    else:
        st.caption(
            f"From NSE's end-of-day F&O file. Options of the {r.expiry:%d %b} expiry ({r.days_to_expiry} days), "
            "the nearest one still alive tomorrow. OI is in lakh units (contracts x lot size)."
        )
        bu = BUILD_UP_LABEL.get(r.build_up or "", "?")
        c = st.columns([1.5, 1, 1, 1, 1])
        c[0].metric("Futures build-up", bu)
        c[0].caption(
            f"price {r.price_pct:+.2f}%, futures OI {r.fut_oi_pct:+.1f}%" if r.price_pct is not None else ""
        )
        c[1].metric("Call wall", f"{r.call_wall.strike:,.0f}" if r.call_wall else "-")
        c[1].caption("most call OI above the close")
        c[2].metric("Put wall", f"{r.put_wall.strike:,.0f}" if r.put_wall else "-")
        c[2].caption("most put OI below the close")
        z = oi_hist["pcr_z"].iloc[-1] if len(oi_hist) and oi_hist["day"].iloc[-1] == made_on else float("nan")
        c[3].metric(
            "PCR",
            f"{r.pcr:.2f}" if r.pcr else "-",
            f"z {z:+.1f} vs 60 days" if z == z else None,
            delta_arrow="off",
        )
        c[3].caption("put OI / call OI")
        c[4].metric("Max pain", f"{r.max_pain:,.0f}" if r.max_pain else "-")
        c[4].caption("least value to option buyers")

        meaning = {
            "long_build": "New buyers came in with the rise. They are the next late-buyer pool: their stops sit below.",
            "short_cover": "Sellers were closing (stops and exits) into the rise: the fuel move. Fresh buyers did not add.",
            "short_build": "New sellers came in with the fall. Their stops sit above: fuel for a squeeze later.",
            "long_unwind": "Buyers were closing (stops and exits) into the fall. Fresh sellers did not add.",
            "neutral": "Price or OI moved too little to read.",
        }
        st.markdown(f"**{bu}:** {meaning.get(r.build_up or '', '')}")
        if z == z and z >= sv.PCR_HIGH_Z and (r.price_pct or 0) >= 0.5:
            st.success(
                f"**High PCR on an up day** (z {z:+.1f}). In 2016-2026 the next day was up about 60% of the time "
                "(other up days 52%), average +0.25%. A small lean for tomorrow, not a signal.",
                icon="📐",
            )

        left, right = st.columns(2)
        left.plotly_chart(
            _oi_bars(r.chain, r.spot, ("call_oi", "put_oi"), "Open interest by strike", r), width="stretch"
        )
        right.plotly_chart(
            _oi_bars(r.chain, r.spot, ("call_chg", "put_chg"), "Change in OI today", r), width="stretch"
        )
        st.caption(
            "Big call OI above the price = call writers who want it to stay below. Big put OI below = put writers who "
            "want it to stay above. Big OI on the wrong side of the price (calls below, puts above) = writers who are "
            "losing and may have to cover."
        )

        if len(oi_hist):
            st.subheader("Last days")
            h = oi_hist.sort_values("day", ascending=False)
            st.dataframe(
                pd.DataFrame(
                    {
                        "Day": h["day"],
                        "Close": h["spot"],
                        "Change %": h["price_pct"],
                        "Futures OI %": h["fut_oi_pct"],
                        "Build-up": h["build_up"].map(BUILD_UP_LABEL),
                        "Put wall": h["put_wall"],
                        "Call wall": h["call_wall"],
                        "PCR": h["pcr"],
                        "PCR z": h["pcr_z"],
                        "Max pain": h["max_pain"],
                    }
                ),
                hide_index=True,
                width="stretch",
                column_config={
                    "Day": st.column_config.DateColumn(format="ddd DD MMM"),
                    "Close": st.column_config.NumberColumn(format="%,.0f"),
                    "Change %": st.column_config.NumberColumn(format="%+.2f"),
                    "Futures OI %": st.column_config.NumberColumn(format="%+.1f"),
                    "Put wall": st.column_config.NumberColumn(format="%,.0f"),
                    "Call wall": st.column_config.NumberColumn(format="%,.0f"),
                    "PCR": st.column_config.NumberColumn(format="%.2f"),
                    "PCR z": st.column_config.NumberColumn(
                        format="%+.1f", help="PCR vs its own last 60 days"
                    ),
                    "Max pain": st.column_config.NumberColumn(format="%,.0f"),
                },
            )
        st.warning(sv.OI_VERDICT, icon="🔬")
        if FINDINGS.exists():
            with st.expander("The full study (11 years of NSE data)"):
                st.markdown(FINDINGS.read_text(encoding="utf-8"))


# ---- live intraday OI (Kite)

BU_COLOR = {
    "long_build": UP,  # price up, new positions
    "short_cover": "#8fd9bd",  # price up, positions closing
    "short_build": DOWN,  # price down, new positions
    "long_unwind": "#f5b39a",  # price down, positions closing
    "neutral": GREY,
}


@st.cache_data(show_spinner=False)
def _live(day: date, mtime: float) -> pd.DataFrame | None:
    return load_live(s.data_dir, day)


def _live_fig(bl: pd.DataFrame, day_df: pd.DataFrame) -> go.Figure:
    fut = day_df.sort_values("ts")
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.6, 0.4], vertical_spacing=0.06)
    fig.add_scatter(
        x=fut["ts"], y=fut["close"], mode="lines", line={"color": BLUE, "width": 2}, name="Futures price",
        hovertemplate="%{x|%H:%M}  %{y:,.0f}<extra></extra>", row=1, col=1,
    )  # fmt: skip
    for k, label in BUILD_UP_LABEL.items():
        g = bl[bl["build_up"] == k]
        if g.empty:
            continue
        fig.add_bar(
            x=g["start"] + (g["end"] - g["start"]) / 2, y=g["oi_change"] / 1e3, width=(g["end"] - g["start"]).dt.total_seconds() * 900,
            marker_color=BU_COLOR[k], name=label, customdata=g["price_pct"],
            hovertemplate="%{x|%H:%M}: OI %{y:+,.1f}k, price %{customdata:+.2f}%<extra>" + label + "</extra>",
            row=2, col=1,
        )  # fmt: skip
    fig.update_layout(
        height=480, margin={"l": 10, "r": 10, "t": 30, "b": 10}, bargap=0.1,
        legend={"orientation": "h", "y": 1.08, "x": 1, "xanchor": "right"},
    )  # fmt: skip
    fig.update_yaxes(tickformat=",.0f", row=1, col=1)
    fig.update_yaxes(title_text="OI change (k units)", row=2, col=1)
    fig.update_xaxes(tickformat="%H:%M")
    return fig


with sub_live:
    now = datetime.now(s.app.tz)
    live_days = set(recorded_days(s.data_dir))
    if now.weekday() < 5:
        live_days.add(now.date())
    live_days |= {d for d in days[:5] if d.weekday() < 5}
    opts = sorted(live_days, reverse=True)
    c1, c2, c3 = st.columns([2, 2, 1.4])
    lday = c1.selectbox("Session", opts, format_func=lambda d: f"{d:%a %d %b %Y}", key="live_day")
    win = c2.radio("Block", [15, 30, 60], horizontal=True, format_func=lambda m: f"{m} min", key="live_win")
    c3.write("")
    if c3.button("🔄 Refresh from Kite", width="stretch", help="Needs today's Kite login. About 20 seconds."):
        with st.spinner("Fetching 5-minute candles with OI from Kite…"):
            code, out = sv.run_bna(["oi", "live", str(lday), "--window", str(win)], timeout=300)
        if code == 3:
            st.error("Kite login needed: press **1 · Log in to Kite** first.")
        elif code != 0:
            st.error("Kite fetch failed.")
            st.code(out or "(no output)")
        _live.clear()
    lp = live_path(s.data_dir, lday)
    ldf = _live(lday, lp.stat().st_mtime if lp.exists() else 0.0)
    if ldf is None or not (ldf["ts"].dt.date == lday).any():
        st.info(
            "Nothing fetched for this session yet. In market hours press **Refresh from Kite** whenever you want "
            "a fresh read (every 15-30 minutes is plenty). Each refresh also saves the day for later study."
        )
    else:
        sf = so_far(ldf, lday)
        bl = blocks(ldf, lday, win)
        bk = banks(ldf, lday, win)
        ag = agreement(bk)
        c = st.columns([1.4, 1.4, 0.8, 1.4])
        if sf:
            c[0].metric(f"Futures so far ({sf['as_of']:%H:%M})", BUILD_UP_LABEL[sf["build_up"]])
            c[0].caption(f"price {sf['price_pct']:+.2f}%, OI {sf['oi_pct']:+.2f}% (live feed)")
        if len(bl):
            last = bl.iloc[-1]
            c[1].metric(
                f"Last block ({last['start']:%H:%M})", BUILD_UP_LABEL[last["build_up"]].replace(" ", "\u00a0")
            )
            c[1].caption(
                f"price {last['price_pct']:+.2f}%, OI {last['oi_pct']:+.2f}%"
                + ("" if last["complete"] else ", still open")
            )
        if ag:
            c[2].metric("Banks with the index", f"{ag[0]} of {ag[1]}")
            c[2].caption("today's direction")
        official = OiStore(s.data_dir).load(lday)
        closes = daily_closes(CandleCache(store))
        prev = closes[closes.index < lday]
        off = read_day(official, lday, closes.get(lday), float(prev.iloc[-1]) if len(prev) else None)
        if off is not None and off.build_up:
            c[3].metric("Official (NSE, evening)", BUILD_UP_LABEL[off.build_up])
            c[3].caption(f"futures OI {off.fut_oi_pct:+.1f}%, all months")
        else:
            c[3].metric("Official (NSE, evening)", "not yet")
            c[3].caption("published after the close")

        day_fut = ldf[(ldf["name"] == "BANKNIFTY") & (ldf["kind"] == "FUT") & (ldf["ts"].dt.date == lday)]
        st.plotly_chart(_live_fig(bl, day_fut), width="stretch")
        st.caption(
            "Bars: change in near-month futures OI in each block. Green = price up, orange = price down; "
            "dark = new positions (build-up), light = positions closing (covering / unwinding). "
            "Live-feed OI can differ from the official end-of-day figure: read the blocks as the flow within the day."
        )

        flow = option_flow(ldf, lday, win)
        if len(flow) and sf:
            left, right = st.columns(2)
            left.plotly_chart(
                _oi_bars(
                    flow, sf["close"], ("call_win", "put_win"), f"Option OI added in the last {win} min"
                ),
                width="stretch",
            )
            right.plotly_chart(
                _oi_bars(
                    flow, sf["close"], ("call_day", "put_day"), "Option OI added since the previous close"
                ),
                width="stretch",
            )

        lt, rt = st.columns([3, 2])
        with lt:
            st.markdown(f"**{win}-minute blocks**")
            st.dataframe(
                pd.DataFrame(
                    {
                        "Block": bl["start"].dt.strftime("%H:%M") + np.where(bl["complete"], "", " …"),
                        "Close": bl["close"],
                        "Price %": bl["price_pct"],
                        "OI change": bl["oi_change"],
                        "Build-up": bl["build_up"].map(BUILD_UP_LABEL),
                    }
                ).iloc[::-1],
                hide_index=True,
                width="stretch",
                height=360,
                column_config={
                    "Close": st.column_config.NumberColumn(format="%,.0f"),
                    "Price %": st.column_config.NumberColumn(format="%+.2f"),
                    "OI change": st.column_config.NumberColumn(format="%+,.0f"),
                },
            )
        with rt:
            st.markdown("**Bank futures**")
            if len(bk):
                st.dataframe(
                    pd.DataFrame(
                        {
                            "Name": bk["name"],
                            "Today %": bk["price_pct"],
                            "Today": bk["build_up"].map(BUILD_UP_LABEL),
                            f"Last {win} min": bk["win_build_up"].map(BUILD_UP_LABEL),
                        }
                    ),
                    hide_index=True,
                    width="stretch",
                    column_config={"Today %": st.column_config.NumberColumn(format="%+.2f")},
                )
        st.caption(
            "Not tested as a predictor yet: Kite keeps no intraday OI for expired contracts, so there is no past to "
            "test on. Every refresh saves the day; after a few months we can measure it like the end-of-day study."
        )


with tab_rules:
    rp = make_plan(facts, load_params())
    st.caption("The mechanical plan from the rules engine. Free, made instantly, same format as Claude's.")
    show_plan(rp)
    st.markdown("**Why:** " + rp.reasoning)


OUTCOME_TEXT = {
    "target": "🎯 Target hit",
    "stop": "🛑 Stopped out",
    "time": "⏱ Closed at 15:15",
    "no_fill": "⏸ Entry never reached",
    "no_trade": "⏸ No trade",
}
rev_all = _reviews(stamp, _plans_stamp(), 60)


def _review_card(r: pd.Series, title: str) -> None:
    with st.container(border=True):
        st.markdown(f"#### {title}")
        bias_txt = BIAS_ICON[r.bias]
        verdict = "–" if pd.isna(r.bias_right) else ("✅ right" if r.bias_right else "❌ wrong")
        st.markdown(f"**Bias:** {bias_txt} → {verdict}")
        st.markdown(f"**Scenario used:** {sv.OPEN_LABEL[r.open_type]} → {r.planned_action.upper()}")
        st.markdown(f"**Result:** {OUTCOME_TEXT.get(r.outcome, r.outcome)}")
        if r.outcome in ("target", "stop", "time"):
            st.metric("Points (after costs)", f"{r.points:+,.0f}", f"{r.r:+.2f} R", delta_color="normal")
            st.caption(
                f"Entry {r.entry:,.0f} at {pd.Timestamp(r.entry_time):%H:%M} · "
                f"exit {r.exit:,.0f} at {pd.Timestamp(r.exit_time):%H:%M} · stop {r.stop:,.0f} · target {r.target:,.0f}"
            )
        elif r.planned_action != "none" and not pd.isna(r.target_touched):
            st.caption(
                "The target price " + ("was" if r.target_touched else "was not") + " traded during the day."
            )


with tab_review:
    rv = rev_all[rev_all.made_on == made_on] if len(rev_all) else rev_all
    if for_day is None or rv.empty:
        st.info(
            f"{for_day:%A %d %b} hasn't been traded yet (or its data isn't downloaded). "
            "After 15:30 that day, press **2 · Update data** and come back here."
            if for_day
            else "No next session found."
        )
    else:
        first = rv.iloc[0]
        if not first.complete:
            st.warning("This session is still in progress: the review will change until the close.")
        st.subheader(f"What happened on {for_day:%A %d %b}")
        c = st.columns(5)
        c[0].metric("Open", f"{first.open:,.0f}", f"{first.gap:+,.0f} gap")
        c[1].metric("Opening type", sv.OPEN_LABEL[first.open_type])
        c[2].metric(
            "High / low", f"{first.high:,.0f}", f"low {first.low:,.0f}", delta_color="off", delta_arrow="off"
        )
        c[3].metric("Close", f"{first.close:,.0f}", f"{first.change:+,.0f} pts")
        exp_txt = None
        if vix_close:
            exp_txt = f"expected ~{sv.expected_range(vix_close, t.close)[1]:,.0f}"
        c[4].metric("Range", f"{first.range:,.0f} pts", exp_txt, delta_color="off", delta_arrow="off")

        ai = rv[rv.source == "ai"]
        ru = rv[rv.source == "rules"]
        cols = st.columns(2)
        with cols[0]:
            if len(ai):
                _review_card(ai.iloc[0], "🧠 Claude plan")
            else:
                st.info("No Claude plan was made for this day.")
        with cols[1]:
            if len(ru):
                _review_card(ru.iloc[0], "⚙️ Rules plan")

        show = ai.iloc[0] if len(ai) else (ru.iloc[0] if len(ru) else None)
        bars_d = _session(for_day, stamp)
        if show is not None and len(bars_d):
            fig = candle_fig(bars_d, "%H:%M")
            hline(fig, first.prev_close, GREY, f"{first.prev_close:,.0f} prev close", dash="dash")
            if show.outcome in ("target", "stop", "time", "no_fill") and not pd.isna(show.target):
                if not pd.isna(show.entry):
                    hline(fig, show.entry, BLUE, f"{show.entry:,.0f} entry", pos="top right")
                if not pd.isna(show.stop):
                    hline(fig, show.stop, DOWN, f"{show.stop:,.0f} stop")
                hline(fig, show.target, UP, f"{show.target:,.0f} target", pos="top right")
            for when, label, sym in (
                (show.entry_time, "entry", "triangle-up"),
                (show.exit_time, "exit", "x"),
            ):
                if not pd.isna(when):
                    ts = pd.Timestamp(when)
                    row = bars_d[bars_d.ts == ts]
                    if len(row):
                        price = show.entry if label == "entry" else show.exit
                        fig.add_trace(
                            go.Scatter(
                                x=[ts.strftime("%H:%M")],
                                y=[price],
                                mode="markers+text",
                                marker={
                                    "size": 12,
                                    "symbol": sym,
                                    "color": BLUE,
                                    "line": {"width": 2, "color": "#fcfcfb"},
                                },
                                text=[label],
                                textposition="middle left",
                                hovertemplate=f"{label} %{{y:,.0f}} at %{{x}}<extra></extra>",
                            )
                        )
            st.plotly_chart(fig, width="stretch", theme="streamlit")
            who = "Claude" if len(ai) else "rules"
            st.caption(f"The {who} plan's lines for the scenario that applied. Grey dashed = previous close.")


def _kpis(df: pd.DataFrame, title: str) -> None:
    k = summary(df)
    with st.container(border=True):
        st.markdown(f"**{title}**")
        c = st.columns(2)
        c[0].metric("Trades", f"{k['trades']}", f"of {k['days']} days", delta_color="off", delta_arrow="off")
        c[1].metric("Total points", f"{k['total_points']:+,.0f}")
        c = st.columns(2)
        c[0].metric("Win rate", f"{k['win_rate']:.0%}" if k["win_rate"] is not None else "–")
        c[1].metric("Bias right", f"{k['bias_hit']:.0%}" if k["bias_hit"] is not None else "–")
        pf = f"{k['profit_factor']:.2f}" if k["profit_factor"] is not None else "–"
        ar = f"{k['avg_r']:+.2f}" if k["avg_r"] is not None else "–"
        st.caption(f"Targets {k['targets']} · stops {k['stops']} · avg R {ar} · profit factor {pf}")


with tab_record:
    rules_days = st.radio(
        "Rules plan history",
        [30, 60, 120, 250],
        index=1,
        horizontal=True,
        format_func=lambda n: f"last {n} days",
    )
    rev = rev_all if rules_days == 60 else _reviews(stamp, _plans_stamp(), rules_days)
    ai = rev[rev.source == "ai"] if len(rev) else rev
    ru = rev[rev.source == "rules"] if len(rev) else rev
    cols = st.columns(3)
    with cols[0]:
        _kpis(ai, "🧠 Claude plans")
    with cols[1]:
        _kpis(
            ru[ru.made_on.isin(set(ai.made_on))] if len(ai) else ru.iloc[0:0], "⚙️ Rules, same days as Claude"
        )
    with cols[2]:
        _kpis(ru, f"⚙️ Rules, last {rules_days} days")
    st.caption(
        "Plans are played on the next day's 5-minute candles with conservative fills and costs, "
        "the same way as the backtests. Only finished sessions count. Few days = mostly luck: "
        "judge after 50+ days."
    )

    if len(rev):
        fig = go.Figure()
        for src, name, color in (("rules", "Rules plan", GREY), ("ai", "Claude plan", BLUE)):
            d = rev[(rev.source == src) & rev.complete].sort_values("for_day")
            if d.empty:
                continue
            cum = d.points.where(d.outcome.isin(["target", "stop", "time"]), 0).cumsum()
            fig.add_trace(
                go.Scatter(
                    x=d.for_day,
                    y=cum,
                    name=name,
                    mode="lines+markers",
                    line={"color": color, "width": 2},
                    marker={"size": 8, "line": {"width": 2, "color": "#fcfcfb"}},
                    hovertemplate="%{x|%a %d %b}: %{y:+,.0f} pts<extra>" + name + "</extra>",
                )
            )
            fig.add_annotation(
                x=d.for_day.iloc[-1],
                y=cum.iloc[-1],
                text=f"{name} {cum.iloc[-1]:+,.0f}",
                showarrow=False,
                xanchor="left",
                xshift=8,
                font={"size": 12},
            )
        fig.add_hline(y=0, line_width=1, line_color=GREY)
        fig.update_layout(
            height=360,
            margin={"l": 10, "r": 140, "t": 30, "b": 10},
            yaxis={"title": "Cumulative points", "tickformat": "+,.0f"},
            legend={"orientation": "h", "y": 1.12},
            hovermode="x unified",
        )
        st.markdown("**Cumulative points**")
        st.plotly_chart(fig, width="stretch", theme="streamlit")

        table = rev.sort_values(["for_day", "source"], ascending=[False, True]).copy()
        table = pd.DataFrame(
            {
                "For day": table.for_day,
                "Plan": table.source.map({"ai": "🧠 Claude", "rules": "⚙️ Rules"}),
                "Bias": table.bias,
                "Bias right": table.bias_right.map({True: "✅", False: "❌"}).fillna("–"),
                "Opening": table.open_type.map(sv.OPEN_LABEL),
                "Action": table.planned_action.str.upper(),
                "Result": table.outcome.map(OUTCOME_TEXT),
                "Points": table.points.astype(float).where(table.outcome.isin(["target", "stop", "time"])),
                "R": table.r.astype(float).where(table.outcome.isin(["target", "stop", "time"])),
                "Day change": table.change,
                "Range": table.range,
                "Finished": table.complete.map({True: "", False: "in progress"}),
            }
        )
        st.markdown("**Every reviewed day** (pick a day in the sidebar to see its full review)")
        st.dataframe(
            table,
            hide_index=True,
            width="stretch",
            column_config={
                "Points": st.column_config.NumberColumn(format="%+.0f"),
                "R": st.column_config.NumberColumn(format="%+.2f"),
                "Day change": st.column_config.NumberColumn(format="%+.0f"),
                "Range": st.column_config.NumberColumn(format="%.0f"),
            },
        )
    pending = [
        sv.load_saved(p).plan
        for p in sv.saved_plans(s.data_dir)
        if p.stem not in {str(d) for d in ai.made_on}
    ]
    if pending:
        st.markdown(
            "**Claude plans waiting for their session:** "
            + ", ".join(f"{pl.for_day:%a %d %b}" for pl in pending)
        )


with tab_book:
    from bna.config import PROJECT_ROOT

    book = PROJECT_ROOT / "research" / "own_findings" / "BANKNIFTY_OWN_FINDINGS.pdf"
    if book.exists():
        st.download_button(
            "📘 Download my data-study book (PDF)",
            book.read_bytes(),
            file_name=book.name,
            mime="application/pdf",
        )
    st.markdown(
        """
**Daily routine (after 15:30):**
1. Press **Log in to Kite** and log in on the page that opens (once a day, after 06:00).
2. Press **Update data**.
3. Open **Claude plan**, tick the box and press **Make the Claude plan**.
4. Before the open: check which opening happened (gap up, flat or gap down) and read that card.
5. Next evening, after **Update data**, open **Plan vs market** to see how the plan did, and **Track record** for the running score.

**Reading the plan:**
- **Flat open** means the first price is within the band shown on the card. Above it is a gap up, below it a gap down.
- **Opening range** plans wait for the first 30 minutes, then trade the break of that range.
- **Book a little before the target.** Stops are placed beyond the usual stop-hunt depth (about 50–100 pts).

**If something fails:** the terminal still works: `uv run bna doctor` checks everything.
"""
    )
