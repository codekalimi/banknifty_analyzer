"""BankNifty analyzer web UI (local only). Start it with `uv run bna ui`.

Analysis only: nothing here places orders. Actions that change state (Kite login, data
download, the paid Claude plan) run the same `bna` commands as the terminal, so the UI and
the CLI always behave the same.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from bna.agent.rules_only import make_plan
from bna.agent.schemas import Plan
from bna.config import load_settings
from bna.data import auth
from bna.data.calendar import TradingCalendar
from bna.data.marketview import CandleCache, MarketView
from bna.data.store import CandleStore
from bna.engine.facts import Facts, build_facts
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
            st.success("Data updated.")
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
    made_on = st.selectbox(
        "Plan made at the close of",
        days,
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

tab_plan, tab_chart, tab_rules, tab_history, tab_book = st.tabs(
    ["🧠 Claude plan", "📊 Chart", "⚙️ Rules plan (free)", "🗂 Saved plans", "📘 Book & help"]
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
    x = bars.ts.dt.strftime("%a %H:%M")
    fig = go.Figure(
        go.Candlestick(
            x=x,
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
    fig.update_layout(
        height=560,
        xaxis_rangeslider_visible=False,
        margin={"l": 10, "r": 120, "t": 30, "b": 10},
        showlegend=False,
        xaxis={"type": "category", "nticks": 12},
        yaxis={"tickformat": ",.0f"},
    )
    st.plotly_chart(fig, width="stretch", theme="streamlit")
    st.caption(
        "Last 3 sessions, 5-minute candles. Dotted lines are the Claude plan's key levels "
        "(green support/target, orange resistance, blue operator, grey gaps and invalidation)."
        if plan_for_chart
        else "Last 3 sessions, 5-minute candles. Make the Claude plan to see its levels here."
    )


with tab_rules:
    rp = make_plan(facts, load_params())
    st.caption("The mechanical plan from the rules engine. Free, made instantly, same format as Claude's.")
    show_plan(rp)
    st.markdown("**Why:** " + rp.reasoning)


with tab_history:
    rows = []
    for p in sv.saved_plans(s.data_dir):
        try:
            sp = sv.load_saved(p)
        except Exception:
            continue
        pl = sp.plan
        rows.append(
            {
                "For day": pl.for_day,
                "Made at close of": pl.made_on,
                "Close": f"{pl.prev_close:,.0f}",
                "Bias": pl.bias,
                "Confidence": f"{pl.confidence:.0%}",
                "Gap up": sv.scenario_lines(pl.scenarios["gap_up"])[0],
                "Flat": sv.scenario_lines(pl.scenarios["flat"])[0],
                "Gap down": sv.scenario_lines(pl.scenarios["gap_down"])[0],
                "Cost": f"${sp.cost_usd:.2f}" if sp.cost_usd else "",
            }
        )
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption("Pick a day in the sidebar to see its full plan.")
    else:
        st.info("No saved Claude plans yet.")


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

**Reading the plan:**
- **Flat open** means the first price is within the band shown on the card. Above it is a gap up, below it a gap down.
- **Opening range** plans wait for the first 30 minutes, then trade the break of that range.
- **Book a little before the target.** Stops are placed beyond the usual stop-hunt depth (about 50–100 pts).

**If something fails:** the terminal still works: `uv run bna doctor` checks everything.
"""
    )
