import { useEffect, useState } from "react";
import { type Job, useDay, useDays, useJob, useStatus } from "./api";
import { ErrorNote, JobNote, Loading, Metric, Tabs, tone } from "./components/ui";
import { dayLabel, dayLong, n0, pct0, signed0, signed2 } from "./format";
import { recall, remember } from "./storage";
import { OiTab } from "./tabs/OiTab";
import { PlanTab } from "./tabs/PlanTab";
import { RecordTab } from "./tabs/RecordTab";
import { ReviewTab } from "./tabs/ReviewTab";
import { ChartTab, HelpTab, RulesTab } from "./tabs/SimpleTabs";

type Tab = "plan" | "review" | "record" | "chart" | "oi" | "rules" | "help";
const TABS: Array<[Tab, string]> = [
  ["plan", "🧠 Claude plan"],
  ["review", "✅ Plan vs market"],
  ["record", "📈 Track record"],
  ["chart", "📊 Chart"],
  ["oi", "🧭 Open interest"],
  ["rules", "⚙️ Rules plan (free)"],
  ["help", "📘 Book & help"],
];

// ?day=YYYY-MM-DD&tab=oi keeps the view in the address bar, so a link or a reload opens the same place.
function useUrlState() {
  const p = new URLSearchParams(window.location.search);
  const [day, setDay] = useState<string | null>(p.get("day"));
  const [tab, setTab] = useState<Tab>((p.get("tab") as Tab) ?? "plan");
  useEffect(() => {
    const q = new URLSearchParams();
    if (day) q.set("day", day);
    if (tab !== "plan") q.set("tab", tab);
    const s = q.toString();
    window.history.replaceState(null, "", s ? `?${s}` : window.location.pathname);
  }, [day, tab]);
  return { day, setDay, tab, setTab };
}

function ThemeSwitch() {
  const [theme, setTheme] = useState<string>(() => recall("bna.theme") ?? "auto");
  useEffect(() => {
    if (theme === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", theme);
    remember("bna.theme", theme);
  }, [theme]);
  return (
    <select aria-label="Theme" value={theme} onChange={(e) => setTheme(e.target.value)} style={{ width: "auto" }}>
      <option value="auto">Theme: system</option>
      <option value="light">Theme: light</option>
      <option value="dark">Theme: dark</option>
    </select>
  );
}

function Sidebar(props: { days: string[]; day: string; onDay: (d: string) => void }) {
  const st = useStatus();
  const login = useJob("login");
  const update = useJob("update");
  const s = st.data;
  const running = (k: Job["kind"]) => s?.jobs.some((j) => j.kind === k);
  return (
    <aside className="sidebar">
      <div>
        <div className="brand">📈 BankNifty</div>
        <div className="muted small">Analysis only. It never places orders; you decide.</div>
      </div>
      <div>
        <div className="side-h">Status</div>
        {s ? (
          <div className="small stack" style={{ gap: 2 }}>
            <div>
              <b>Kite login:</b>{" "}
              {s.login.status === "valid" ? `✅ valid until ${s.login.expires}` : `⚠️ ${s.login.status}`}
            </div>
            <div>
              <b>Candles up to:</b> {dayLabel(s.data_up_to)}
            </div>
            <div>
              <b>OI file up to:</b> {dayLabel(s.oi_up_to)}
            </div>
            <div>
              <b>AI spend this month:</b> ${s.spend.toFixed(2)} of ${s.budget.toFixed(0)}
            </div>
            <div className="progress" aria-hidden>
              <div style={{ width: `${Math.min(100, (100 * s.spend) / s.budget)}%` }} />
            </div>
            {s.market_open ? <div className="pill up" style={{ marginTop: 6, width: "fit-content" }}>Market open</div> : null}
          </div>
        ) : (
          <Loading />
        )}
      </div>
      <div className="stack">
        <div className="side-h">Daily steps</div>
        <div className="muted small">After 15:30 on a trading day: 1, then 2, then make the plan.</div>
        <button className="btn" disabled={login.running || running("login")} onClick={() => login.run()}>
          1 · Log in to Kite
        </button>
        <JobNote job={login.job} error={login.error} running="Waiting for you to log in on the Kite page (up to 5 minutes)…" />
        <button className="btn" disabled={update.running || running("update")} onClick={() => update.run()}>
          2 · Update data
        </button>
        <JobNote job={update.job} error={update.error} running="Downloading candles, then NSE's open-interest file…" />
      </div>
      <div>
        <div className="side-h">Plan day</div>
        <div className="muted small" style={{ marginBottom: 4 }}>
          Plan made at the close of
        </div>
        <select value={props.day} onChange={(e) => props.onDay(e.target.value)}>
          {props.days.map((d) => (
            <option key={d} value={d}>
              {dayLabel(d)}
            </option>
          ))}
        </select>
        <div className="caption">The plan is for the next trading session after this day.</div>
      </div>
      <div style={{ marginTop: "auto" }}>
        <ThemeSwitch />
      </div>
    </aside>
  );
}

export function App() {
  const days = useDays();
  const url = useUrlState();
  const list = days.data?.days ?? [];
  const day = url.day && list.includes(url.day) ? url.day : list[0];
  const q = useDay(day);
  const d = q.data;

  if (days.error) return <div className="main"><ErrorNote error={days.error} /></div>;
  if (!day) return <div className="main"><Loading what="Loading days" /></div>;

  return (
    <div className="app">
      <Sidebar days={list} day={day} onDay={url.setDay} />
      <main className="main">
        <h1>{d?.for_day ? `Plan for ${dayLong(d.for_day)}` : "Plan"}</h1>
        <div className="caption">Made from the close of {dayLong(day)}. Analysis only: it never trades.</div>
        {q.error ? <ErrorNote error={q.error} /> : null}
        {d ? (
          <div className="grid g5" style={{ marginTop: 18 }}>
            <Metric label="Close" value={n0(d.today.close)} delta={`${signed0(d.today.change)} pts`} tone={tone(d.today.change)} />
            <Metric label="Day range" value={`${n0(d.today.range)} pts`} sub={`${n0(d.today.low)} to ${n0(d.today.high)}`} />
            <Metric label="Close position" value={pct0(d.today.close_pos)} sub="0% = at the low, 100% = at the high" />
            <Metric
              label="VIX"
              value={d.vix?.toFixed(2) ?? "–"}
              delta={d.vix_change != null ? signed2(d.vix_change) : null}
              tone={tone(d.vix_change, true)}
            />
            <Metric
              label="Expected range"
              value={d.expected ? `~${n0(d.expected.pts)} pts` : "–"}
              sub={d.expected ? `VIX × 0.076 = ${d.expected.pct.toFixed(2)}%` : undefined}
            />
          </div>
        ) : (
          <Loading />
        )}
        <Tabs tabs={TABS} value={url.tab} onChange={url.setTab} />
        {url.tab === "oi" ? <OiTab day={day} /> : null}
        {url.tab === "record" ? <RecordTab onPickDay={(x) => { url.setDay(x); url.setTab("review"); }} /> : null}
        {url.tab === "help" ? <HelpTab /> : null}
        {d && url.tab === "plan" ? <PlanTab day={d} /> : null}
        {d && url.tab === "review" ? <ReviewTab day={d} /> : null}
        {d && url.tab === "chart" ? <ChartTab day={d} /> : null}
        {d && url.tab === "rules" ? <RulesTab day={d} /> : null}
      </main>
    </div>
  );
}
