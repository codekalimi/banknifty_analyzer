import { useEffect, useState } from "react";
import { type Job, useDay, useDays, useJob, useStatus } from "./api";
import { ErrorNote, JobNote, Loading, Metric, Strip, Tabs, tone } from "./components/ui";
import { dayLabel, dayLong, dayShort, n0, n2, pct0, signed0, signed2 } from "./format";
import { recall, remember } from "./storage";
import { OiTab } from "./tabs/OiTab";
import { PlanTab } from "./tabs/PlanTab";
import { RecordTab } from "./tabs/RecordTab";
import { ReviewTab } from "./tabs/ReviewTab";
import { ChartTab, HelpTab, RulesTab } from "./tabs/SimpleTabs";

type Tab = "plan" | "review" | "record" | "chart" | "oi" | "rules" | "help";
const TABS: Array<[Tab, string]> = [
  ["plan", "Claude plan"],
  ["review", "Plan vs market"],
  ["record", "Track record"],
  ["chart", "Chart"],
  ["oi", "Open interest"],
  ["rules", "Rules plan"],
  ["help", "Help"],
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

function ThemeToggle() {
  const [theme, setTheme] = useState<"dark" | "light">(() => (recall("bna.theme") === "light" ? "light" : "dark"));
  useEffect(() => {
    if (theme === "light") document.documentElement.setAttribute("data-theme", "light");
    else document.documentElement.removeAttribute("data-theme");
    remember("bna.theme", theme);
  }, [theme]);
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button className="icon-btn" aria-label={`Switch to ${next} theme`} title={`Switch to ${next} theme`} onClick={() => setTheme(next)}>
      {theme === "dark" ? (
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
        </svg>
      ) : (
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
          <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
        </svg>
      )}
    </button>
  );
}

function StatusBar() {
  const st = useStatus();
  const s = st.data;
  if (!s) return <div className="status" />;
  const loginOk = s.login.status === "valid";
  const spendPct = Math.min(100, (100 * s.spend) / s.budget);
  return (
    <div className="status">
      <div className="item" title={loginOk ? `Kite login valid until ${s.login.expires}` : `Kite login: ${s.login.status}`}>
        <span className={`led ${loginOk ? "up" : "amber"}`} />
        <span className="k">Kite</span>
        <span className="hide-sm">{loginOk ? "connected" : s.login.status}</span>
      </div>
      <div className="item" title={s.market_open ? "NSE market is open" : "NSE market is closed"}>
        <span className={`led ${s.market_open ? "up" : ""}`} />
        <span className="k">Market</span>
        <span className="hide-sm">{s.market_open ? "open" : "closed"}</span>
      </div>
      <div className="item hide-md" title="Last day of 5-minute candles / NSE open-interest file">
        <span className="k">Data</span>
        <span className="mono">{dayShort(s.data_up_to)}</span>
        <span className="k">OI</span>
        <span className="mono">{dayShort(s.oi_up_to)}</span>
      </div>
      <div className="item hide-sm" title="Claude spend this month">
        <span className="k">AI</span>
        <span className="mono">
          ${n2(s.spend)}/{s.budget.toFixed(0)}
        </span>
        <div className="meter" aria-hidden>
          <div style={{ width: `${spendPct}%`, background: spendPct > 85 ? "var(--down)" : undefined }} />
        </div>
      </div>
      <div className="item">
        <ThemeToggle />
      </div>
    </div>
  );
}

function Toolbar(props: { days: string[]; day: string; onDay: (d: string) => void; forDay: string | null | undefined }) {
  const st = useStatus();
  const login = useJob("login");
  const update = useJob("update");
  const running = (k: Job["kind"]) => st.data?.jobs.some((j) => j.kind === k);
  return (
    <>
      <div className="toolbar">
        <div className="title">
          <h1>{props.forDay ? `Plan for ${dayLong(props.forDay)}` : "Plan"}</h1>
          <span className="sub">From the close of {dayLong(props.day)} · analysis only, it never places orders</span>
        </div>
        <div className="tools">
          <label className="row small" style={{ gap: 6 }}>
            <span className="label-caps">Close of</span>
            <select value={props.day} onChange={(e) => props.onDay(e.target.value)} aria-label="Plan made at the close of">
              {props.days.map((d) => (
                <option key={d} value={d}>
                  {dayLabel(d)}
                </option>
              ))}
            </select>
          </label>
          <button
            className="btn"
            disabled={login.running || running("login")}
            onClick={() => login.run()}
            title="Step 1, once a day after 06:00"
          >
            <span className="step">1</span> Log in to Kite
          </button>
          <button
            className="btn"
            disabled={update.running || running("update")}
            onClick={() => update.run()}
            title="Step 2, after 15:30: candles from Kite, then NSE's open-interest file"
          >
            <span className="step">2</span> Update data
          </button>
        </div>
      </div>
      {login.job || login.error || update.job || update.error ? (
        <div className="jobs">
          <JobNote name="Log in." job={login.job} error={login.error} running="Waiting for you to log in on the Kite page (up to 5 minutes)…" />
          <JobNote name="Update." job={update.job} error={update.error} running="Downloading candles, then NSE's open-interest file…" />
        </div>
      ) : null}
    </>
  );
}

export function App() {
  const days = useDays();
  const url = useUrlState();
  const list = days.data?.days ?? [];
  const day = url.day && list.includes(url.day) ? url.day : list[0];
  const q = useDay(day);
  const d = q.data;

  return (
    <div>
      <header className="topbar">
        <div className="brand">
          <span className="mark" aria-hidden>
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 17l6-6 4 4 8-8" />
            </svg>
          </span>
          BANKNIFTY
        </div>
        <Tabs nav tabs={TABS} value={url.tab} onChange={url.setTab} />
        <StatusBar />
      </header>
      {days.error ? (
        <div className="page">
          <ErrorNote error={days.error} />
        </div>
      ) : !day ? (
        <Loading what="Loading days" />
      ) : (
        <>
          <Toolbar days={list} day={day} onDay={url.setDay} forDay={d?.for_day} />
          <main className="page">
            {q.error ? <ErrorNote error={q.error} /> : null}
            {d ? (
              <Strip>
                <Metric label="Close" value={n2(d.today.close)} delta={`${signed0(d.today.change)} pts`} tone={tone(d.today.change)} />
                <Metric label="Day range" value={`${n0(d.today.range)}`} sub={`${n0(d.today.low)} – ${n0(d.today.high)}`} />
                <Metric label="Close position" value={pct0(d.today.close_pos)} sub="0% low · 100% high" />
                <Metric
                  label="India VIX"
                  value={d.vix?.toFixed(2) ?? "–"}
                  delta={d.vix_change != null ? signed2(d.vix_change) : null}
                  tone={tone(d.vix_change, true)}
                />
                <Metric
                  label="Expected range"
                  value={d.expected ? `~${n0(d.expected.pts)}` : "–"}
                  sub={d.expected ? `${d.expected.pct.toFixed(2)}% · VIX × 0.076` : undefined}
                />
              </Strip>
            ) : (
              <Loading />
            )}
            <div className="section">
              {url.tab === "oi" ? <OiTab day={day} /> : null}
              {url.tab === "record" ? (
                <RecordTab
                  onPickDay={(x) => {
                    url.setDay(x);
                    url.setTab("review");
                  }}
                />
              ) : null}
              {url.tab === "help" ? <HelpTab /> : null}
              {d && url.tab === "plan" ? <PlanTab day={d} /> : null}
              {d && url.tab === "review" ? <ReviewTab day={d} /> : null}
              {d && url.tab === "chart" ? <ChartTab day={d} /> : null}
              {d && url.tab === "rules" ? <RulesTab day={d} /> : null}
            </div>
          </main>
        </>
      )}
    </div>
  );
}
