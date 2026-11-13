import { type ReactNode, useCallback, useEffect, useState } from "react";
import { type Alert, LOUD, chime, istToday, notify, unlockAudio, useAlertPrefs, useAlertStream } from "./alerts";
import { type DayView, type Job, useDay, useDays, useJob, useStatus } from "./api";
import { DayPicker } from "./components/DayPicker";
import { ErrorNote, JobNote, Loading, tone } from "./components/ui";
import { dayLong, dayShort, n0, n2, pct0, signed0, signed2 } from "./format";
import { recall, remember } from "./storage";
import { AlertsTab } from "./tabs/AlertsTab";
import { OiTab } from "./tabs/OiTab";
import { PlanTab } from "./tabs/PlanTab";
import { RecordTab } from "./tabs/RecordTab";
import { ReviewTab } from "./tabs/ReviewTab";
import { ChartTab, HelpTab, RulesTab } from "./tabs/SimpleTabs";

type Tab = "plan" | "alerts" | "review" | "record" | "chart" | "oi" | "rules" | "help";
const I = (d: ReactNode) => (
  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    {d}
  </svg>
);
const TABS: Array<[Tab, string, ReactNode, string]> = [
  ["plan", "Claude plan", I(<><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z" /><path d="M18.5 15.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z" /></>), "Plan"],
  ["alerts", "Live alerts", I(<><path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z" /><path d="M10 20.5a2 2 0 0 0 4 0" /></>), "Alerts"],
  ["review", "Plan vs market", I(<><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="12" r="4.5" /><circle cx="12" cy="12" r="1" /></>), "vs Market"],
  ["record", "Track record", I(<><path d="M3.5 19.5h17" /><path d="M5 15.5l4.5-5 3.5 3 6-7" /><path d="M15.5 6.5H19v3.5" /></>), "Record"],
  ["chart", "Chart", I(<><path d="M7 3.5v17M17 3.5v17M12 6.5v11" /><rect x="5" y="7.5" width="4" height="7" rx=".5" /><rect x="15" y="9.5" width="4" height="6" rx=".5" /><rect x="10" y="9" width="4" height="5" rx=".5" /></>), "Chart"],
  ["oi", "Open interest", I(<><path d="M4 20.5h16" /><rect x="5" y="11" width="3" height="7" /><rect x="10.5" y="6" width="3" height="12" /><rect x="16" y="13" width="3" height="5" /></>), "OI"],
  ["rules", "Rules plan", I(<><path d="M9 6.5h11M9 12h11M9 17.5h11" /><path d="M4 6.5h1M4 12h1M4 17.5h1" /></>), "Rules"],
  ["help", "Help", I(<><circle cx="12" cy="12" r="8.5" /><path d="M9.6 9.4a2.5 2.5 0 0 1 4.8.9c0 1.7-2.4 2.2-2.4 3.7" /><path d="M12 17h.01" /></>), "Help"],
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

function RailStatus() {
  const st = useStatus();
  const s = st.data;
  if (!s) return <div className="rail-status" />;
  const loginOk = s.login.status === "valid";
  const spendPct = Math.min(100, (100 * s.spend) / s.budget);
  return (
    <div className="rail-status">
      <div className="rs-row" title={loginOk ? `Kite login valid until ${s.login.expires}` : `Kite login: ${s.login.status}`}>
        <span className={`led ${loginOk ? "up" : "amber"}`} />
        <span className="rs-k">Kite</span>
        <span className="rs-v">{loginOk ? "Connected" : s.login.status}</span>
      </div>
      <div className="rs-row" title="Last day of 5-minute candles from Kite">
        <span className="led dim" />
        <span className="rs-k">Candles</span>
        <span className="rs-v mono">{dayShort(s.data_up_to)}</span>
      </div>
      <div className="rs-row" title="Last NSE open-interest file">
        <span className="led dim" />
        <span className="rs-k">NSE OI</span>
        <span className="rs-v mono">{dayShort(s.oi_up_to)}</span>
      </div>
      <div className="rs-row col" title="Claude spend this month">
        <div className="rs-line">
          <span className="rs-k">AI budget</span>
          <span className="rs-v mono">
            ${n2(s.spend)} / {s.budget.toFixed(0)}
          </span>
        </div>
        <div className="meter" aria-hidden>
          <div style={{ width: `${spendPct}%`, background: spendPct > 85 ? "var(--down)" : undefined }} />
        </div>
      </div>
    </div>
  );
}

function useMedia(q: string) {
  const [m, setM] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const on = () => setM(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [q]);
  return m;
}

function Rail(props: { tab: Tab; onTab: (t: Tab) => void; collapsed: boolean; canToggle: boolean; onToggle: () => void }) {
  const c = props.collapsed;
  return (
    <aside className="rail">
      <div className="rail-brand" title="Kalimi Quant Labs · BankNifty analyzer">
        <img className="seal" src="/kg-96.png" alt="" aria-hidden />
        <span className="words">
          <span className="w1">KALIMI</span>
          <span className="w2">QUANT LABS</span>
        </span>
      </div>
      <div className="rail-sec">Bank Nifty desk</div>
      <nav className="rail-nav" role="tablist" aria-label="Sections">
        {TABS.map(([id, label, icon, short]) => (
          <button key={id} role="tab" aria-selected={props.tab === id} className={props.tab === id ? "on" : ""} onClick={() => props.onTab(id)} title={label}>
            {icon}
            <span className="lbl">{label}</span>
            <span className="short">{short}</span>
          </button>
        ))}
      </nav>
      <div className="rail-foot">
        <RailStatus />
        <div className="rail-end">
          <span className="rail-note">Analysis only · never places orders</span>
          <div className="rail-btns">
            <ThemeToggle />
            {props.canToggle ? (
              <button className="icon-btn" onClick={props.onToggle} aria-label={c ? "Expand the sidebar" : "Collapse the sidebar"} title={c ? "Expand the sidebar" : "Collapse the sidebar"}>
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <rect x="3.5" y="4.5" width="17" height="15" rx="1.5" />
                  <path d="M9 4.5v15" />
                  <path d={c ? "M13 10l2.5 2-2.5 2" : "M15.5 10L13 12l2.5 2"} />
                </svg>
              </button>
            ) : null}
          </div>
        </div>
      </div>
    </aside>
  );
}

function useIstClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(id);
  }, []);
  return new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).format(now);
}

function Q(props: { k: string; v: ReactNode; s?: ReactNode; cls?: string }) {
  return (
    <div className={`q ${props.cls ?? ""}`}>
      <span className="qk">{props.k}</span>
      <span className="qv">{props.v}</span>
      {props.s != null ? <span className="qs">{props.s}</span> : null}
    </div>
  );
}

function QuoteBar({ d, day }: { d: DayView | undefined; day: string | undefined }) {
  const st = useStatus();
  const clock = useIstClock();
  const open = !!st.data?.market_open;
  const t = d?.today;
  const ch = t ? tone(t.change) : "flat";
  const pct = t ? (100 * t.change) / (t.close - t.change) : 0;
  return (
    <header className="quote">
      <div className="q-sym">
        <span className="sym">BANK NIFTY</span>
        <span className="exch">NSE · INDEX · {day ? dayShort(day) : "–"} close</span>
      </div>
      <div className="q-last">
        <span className="last mono">{t ? n2(t.close) : "–"}</span>
        {t ? (
          <span className={`chg mono ${ch}-t`}>
            {signed0(t.change)} ({pct >= 0 ? "+" : ""}
            {pct.toFixed(2)}%)
          </span>
        ) : null}
      </div>
      <div className="q-cells">
        <Q k="Range" v={t ? n0(t.range) : "–"} s={t ? `${n0(t.low)} – ${n0(t.high)}` : undefined} />
        <Q k="Close pos" v={t ? pct0(t.close_pos) : "–"} s="of day range" />
        <Q
          k="India VIX"
          v={d?.vix?.toFixed(2) ?? "–"}
          s={d?.vix_change != null ? <span className={`${tone(d.vix_change, true)}-t`}>{signed2(d.vix_change)}</span> : undefined}
        />
        <Q k="Exp. range" v={d?.expected ? `~${n0(d.expected.pts)}` : "–"} s={d?.expected ? `${d.expected.pct.toFixed(2)}%` : undefined} cls="hide-md" />
      </div>
      <div className="q-clock">
        <span className={`mkt ${open ? "open" : ""}`}>
          <span className={`led ${open ? "up" : ""}`} />
          {open ? "Market open" : "Market closed"}
        </span>
        <span className="clock mono">{clock} IST</span>
      </div>
    </header>
  );
}

function Toolbar(props: { days: string[]; day: string; onDay: (d: string) => void; forDay: string | null | undefined; section: string }) {
  const st = useStatus();
  const login = useJob("login");
  const update = useJob("update");
  const running = (k: Job["kind"]) => st.data?.jobs.some((j) => j.kind === k);
  return (
    <>
      <div className="toolbar">
        <div className="title">
          <span className="over">{props.section}</span>
          <h1>{props.forDay ? `Plan for ${dayLong(props.forDay)}` : "Plan"}</h1>
          <span className="sub">From the close of {dayLong(props.day)}</span>
        </div>
        <div className="tools">
          <div className="row small" style={{ gap: 6 }}>
            <span className="label-caps">Close of</span>
            <DayPicker days={props.days} value={props.day} onChange={props.onDay} label="Plan made at the close of" />
          </div>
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

/** The newest alert, shown on the page for a few seconds (also when OS notifications are off). */
function Toast({ alert, onClose }: { alert: Alert | null; onClose: () => void }) {
  useEffect(() => {
    if (!alert) return;
    const t = window.setTimeout(onClose, 9000);
    return () => window.clearTimeout(t);
  }, [alert, onClose]);
  if (!alert) return null;
  const kind = alert.kind === "stop" ? "bad" : alert.kind === "target" ? "good" : alert.kind === "entry" || alert.kind === "armed" ? "warn" : "info";
  return (
    <div className={`toast callout ${kind}`} role="status" aria-live="polite" onClick={onClose}>
      <span className="ttl">{alert.title}</span>
      {alert.body}
    </div>
  );
}

export function App() {
  const days = useDays();
  const prefs = useAlertPrefs();
  const [alertSid, setAlertSid] = useState(istToday);
  const [toast, setToast] = useState<Alert | null>(null);
  const onAlert = useCallback(
    (a: Alert) => {
      setToast(a);
      if (!prefs.all && !LOUD.includes(a.kind)) return;
      if (prefs.sound) chime(a);
      notify(a);
    },
    [prefs.all, prefs.sound],
  );
  // browsers block audio until the first click/key on the page: unlock the alarm then
  useEffect(() => {
    window.addEventListener("pointerdown", unlockAudio);
    window.addEventListener("keydown", unlockAudio);
    return () => {
      window.removeEventListener("pointerdown", unlockAudio);
      window.removeEventListener("keydown", unlockAudio);
    };
  }, []);
  const stream = useAlertStream(alertSid, onAlert);
  const closeToast = useCallback(() => setToast(null), []);
  const url = useUrlState();
  const list = days.data?.days ?? [];
  const day = url.day && list.includes(url.day) ? url.day : list[0];
  const q = useDay(day);
  const d = q.data;

  const narrow = useMedia("(max-width: 1180px)");
  const [folded, setFolded] = useState(() => recall("bna.rail") === "collapsed");
  useEffect(() => remember("bna.rail", folded ? "collapsed" : "open"), [folded]);
  const collapsed = folded || narrow;

  return (
    <div className={`app${collapsed ? " collapsed" : ""}`}>
      <Rail tab={url.tab} onTab={url.setTab} collapsed={collapsed} canToggle={!narrow} onToggle={() => setFolded((f) => !f)} />
      <div className="main">
        <QuoteBar d={d} day={day} />
        {days.error ? (
          <div className="page">
            <ErrorNote error={days.error} />
          </div>
        ) : !day ? (
          <Loading what="Loading days" />
        ) : (
          <>
            <Toolbar days={list} day={day} onDay={url.setDay} forDay={d?.for_day} section={TABS.find((x) => x[0] === url.tab)?.[1] ?? ""} />
            <main className="page">
              {q.error ? <ErrorNote error={q.error} /> : null}
              {!d && !q.error ? <Loading /> : null}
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
              {url.tab === "alerts" ? (
                <AlertsTab days={list} sid={alertSid} onSid={setAlertSid} alerts={stream.alerts} status={stream.status} connected={stream.connected} />
              ) : null}
              {d && url.tab === "plan" ? <PlanTab day={d} /> : null}
              {d && url.tab === "review" ? <ReviewTab day={d} /> : null}
              {d && url.tab === "chart" ? <ChartTab day={d} /> : null}
              {d && url.tab === "rules" ? <RulesTab day={d} /> : null}
            </main>
          </>
        )}
      </div>
      <Toast alert={toast} onClose={closeToast} />
    </div>
  );
}
