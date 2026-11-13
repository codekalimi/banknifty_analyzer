import { useState } from "react";
import { type Alert, type AlertStatus, chime, istToday, notify, notifySupported, stopAlerts, useAlertPrefs } from "../alerts";
import { useJob, useStatus } from "../api";
import { DayPicker } from "../components/DayPicker";
import { Callout, DataTable, JobNote, Metric, Panel, Seg, Strip, Tag } from "../components/ui";
import { dayLong, n0, n2 } from "../format";

const KIND: Record<Alert["kind"], [string, "up" | "down" | "blue" | "amber" | undefined]> = {
  open: ["OPEN", undefined],
  armed: ["ARMED", "amber"],
  entry: ["ENTRY", "blue"],
  target: ["TARGET", "up"],
  stop: ["STOP", "down"],
  time_exit: ["15:15 EXIT", undefined],
  no_entry: ["NO ENTRY", undefined],
  skip: ["NO TRADE", undefined],
};
const SRC: Record<string, string> = { rules: "Rules", ai: "Claude" };
const time = (iso: string | null | undefined) => (iso ? iso.slice(11, 19) : "–");

const FEED: Record<string, string> = {
  connecting: "Connecting",
  live: "Live",
  stale: "Feed stale",
  reconnecting: "Reconnecting",
  closed: "Closed",
};

/** The page's link to the app first; then, while running, the Kite feed's own state. */
function feedLabel(connected: boolean, s: AlertStatus | null) {
  if (!connected) return "Page reconnecting";
  if (!s?.running) return "Not running";
  return s.feed ? FEED[s.feed.state] ?? s.feed.state : "Connected";
}
function feedTone(connected: boolean, s: AlertStatus | null): "up" | "down" | undefined {
  if (!connected) return "down";
  if (!s?.running || !s.feed) return s?.running ? "up" : undefined;
  return s.feed.state === "live" ? "up" : s.feed.state === "connecting" ? undefined : "down";
}
function feedSub(s: AlertStatus | null) {
  const f = s?.running ? s.feed : undefined;
  if (!f) return s?.note || undefined;
  if (f.state === "stale") return `No ticks for ${f.quiet_s} s; reconnecting`;
  const parts = [`${f.instruments} instruments`];
  if (f.stale_events) parts.push(`${f.stale_events} stale spell${f.stale_events > 1 ? "s" : ""} fixed`);
  return parts.join(" · ");
}

export function AlertsTab(props: {
  days: string[];
  sid: string;
  onSid: (sid: string) => void;
  alerts: Alert[];
  status: AlertStatus | null;
  connected: boolean;
}) {
  const st = useStatus();
  const live = useJob("alerts");
  const replay = useJob("replay");
  const prefs = useAlertPrefs();
  const [perm, setPerm] = useState(() => (notifySupported() ? Notification.permission : "unsupported"));
  const [rday, setRday] = useState(props.days[0]);
  const [speed, setSpeed] = useState(60);
  const [err, setErr] = useState<string | null>(null);

  const today = istToday();
  const isReplay = props.sid.startsWith("replay-");
  const s = props.status;
  const running = !!s?.running;
  const loginOk = st.data?.login.status === "valid";
  const marketOpen = !!st.data?.market_open;

  const ask = async () => {
    if (!notifySupported()) return;
    setPerm(await Notification.requestPermission());
  };
  const test = () => {
    const a: Alert = {
      ts: new Date().toISOString(),
      source: "rules",
      kind: "entry",
      title: "Rules plan: BUY at 59,520 (test)",
      body: "This is what an alert looks like. Stop 59,390, target 59,940.",
      side: "buy",
      price: 59520,
      points: null,
    };
    if (prefs.sound) chime(a);
    notify(a);
  };
  const stop = async () => {
    setErr(null);
    try {
      await stopAlerts(props.sid);
    } catch (e) {
      setErr(String(e));
    }
  };

  return (
    <div className="stack" style={{ gap: 12 }}>
      <Callout kind="info" title="Alerts only.">
        The app watches Kite's live price and tells you when a step of the day's plan happens: the open type, the trigger, the entry, the target or
        stop and the 15:15 exit. It never places orders. The alerts follow the same rules as the backtest, so every alert can be scored later.
      </Callout>

      <div className="grid g-plan">
        <Panel
          title="Live session"
          right={
            <span className="row small" style={{ gap: 6 }}>
              <span className={`led ${running && !isReplay ? "up" : ""}`} />
              {running && !isReplay ? "Watching" : "Not running"}
            </span>
          }
        >
          <p className="muted small" style={{ marginTop: 0 }}>
            Start it any time on a market day (it catches up on the candles since 09:15) and keep this page open. One Kite stream carries the
            index for the alerts and the futures, options and banks for the OI tab. If it goes quiet it reconnects and fills the gap. It stops by
            itself at 15:31.
            {!loginOk ? " Log in to Kite first (step 1 above)." : ""}
          </p>
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            <button
              className="btn primary"
              disabled={live.running || (running && !isReplay) || !loginOk}
              onClick={() => {
                props.onSid(today);
                live.run();
              }}
              title={marketOpen ? "Connect to Kite's price stream" : "The market is closed now; it will exit if the session is over"}
            >
              Start live alerts
            </button>
            {props.sid !== today ? (
              <button className="btn" onClick={() => props.onSid(today)}>
                Show today
              </button>
            ) : null}
            <button className="btn" disabled={!running} onClick={stop}>
              Stop
            </button>
          </div>
          <JobNote
            name="Live alerts."
            job={live.job}
            error={live.error ?? err}
            running="Connected to Kite's stream: alerts appear below, and the OI tab updates every 30 s."
          />
          {s?.running && s.feed?.log?.length ? (
            <details className="small muted" style={{ marginTop: 8 }}>
              <summary>Feed log</summary>
              <pre className="mono" style={{ margin: "6px 0 0", whiteSpace: "pre-wrap" }}>
                {s.feed.log.join("\n")}
              </pre>
            </details>
          ) : null}
        </Panel>

        <Panel title="This browser">
          <div className="stack" style={{ gap: 8 }}>
            <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
              {perm === "granted" ? (
                <Tag kind="up">NOTIFICATIONS ON</Tag>
              ) : perm === "denied" ? (
                <Tag kind="down">NOTIFICATIONS BLOCKED</Tag>
              ) : perm === "unsupported" ? (
                <Tag>NOT SUPPORTED HERE</Tag>
              ) : (
                <button className="btn primary" onClick={ask}>
                  Turn on notifications
                </button>
              )}
              <button className="btn" onClick={test}>
                Test alert
              </button>
            </div>
            <label className="check">
              <input type="checkbox" checked={prefs.sound} onChange={(e) => prefs.setSound(e.target.checked)} />
              Play a sound
            </label>
            <label className="check">
              <input type="checkbox" checked={prefs.all} onChange={(e) => prefs.setAll(e.target.checked)} />
              Also ring for the open, "no trade" and "no entry"
            </label>
            {perm === "denied" ? (
              <p className="muted small" style={{ margin: 0 }}>
                Allow notifications for this site in the browser's address bar (the lock icon), then reload.
              </p>
            ) : null}
            <p className="muted small" style={{ margin: 0 }}>
              Notifications show while this page is open in a tab (it can be in the background). After opening or reloading the page, click
              anywhere on it once: browsers keep the sound muted until then.
            </p>
          </div>
        </Panel>
      </div>

      <Panel title="Test with a past day">
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <span className="label-caps">Replay</span>
          {rday ? <DayPicker days={props.days} value={rday} onChange={setRday} label="Session to replay" /> : null}
          <Seg
            options={[
              [30, "30×"],
              [60, "60×"],
              [120, "120×"],
              [0, "Instant"],
            ]}
            value={speed}
            onChange={setSpeed}
          />
          <button
            className="btn"
            disabled={replay.running || !rday}
            onClick={() => {
              props.onSid(`replay-${rday}`);
              replay.run({ day: rday, window: speed });
            }}
          >
            Replay this session
          </button>
          <span className="muted small">60× plays one 5-minute candle every 5 seconds (a full day in about 6 minutes).</span>
        </div>
        <JobNote name="Replay." job={replay.job} error={replay.error} running="Replaying the stored candles tick by tick…" />
      </Panel>

      <Strip>
        <Metric label={isReplay ? "Replay of" : "Session"} value={isReplay ? dayLong(props.sid.slice(7)) : dayLong(props.sid)} text compact />
        <Metric label="Last price" value={s?.last_price != null ? n2(s.last_price) : "–"} sub={time(s?.last_tick)} compact />
        <Metric label="Ticks" value={s ? n0(s.ticks) : "–"} sub={s ? `${s.bars} candles` : undefined} compact />
        <Metric
          label="Kite feed"
          value={feedLabel(props.connected, s)}
          valueTone={feedTone(props.connected, s)}
          sub={feedSub(s)}
          text
          compact
        />
      </Strip>

      {s?.plans?.length ? (
        <div className="grid g-plan">
          {s.plans.map((p) => (
            <Panel
              key={p.source}
              title={`${SRC[p.source] ?? p.source} plan`}
              right={<Tag kind={p.bias === "bullish" ? "up" : p.bias === "bearish" ? "down" : undefined}>{p.bias.toUpperCase()}</Tag>}
            >
              <p style={{ margin: 0 }}>{p.state}</p>
              <p className="muted small" style={{ margin: "6px 0 0" }}>
                Made at the {dayLong(p.made_on)} close, {n2(p.prev_close)}.
              </p>
            </Panel>
          ))}
        </div>
      ) : null}

      <Panel title="Alerts" right={<span className="mono small muted">{props.alerts.length}</span>} flush>
        {props.alerts.length ? (
          <DataTable
            rows={[...props.alerts].reverse()}
            columns={[
              { key: "t", label: "Time", render: (a) => <span className="mono">{time(a.ts)}</span> },
              { key: "s", label: "Plan", render: (a) => SRC[a.source] ?? a.source },
              { key: "k", label: "What", render: (a) => <Tag kind={KIND[a.kind][1]}>{KIND[a.kind][0]}</Tag> },
              {
                key: "b",
                label: "Details",
                render: (a) => (
                  <span style={{ whiteSpace: "normal" }}>
                    <b>{a.title.replace(/^[^:]+: /, "")}</b> {a.body}
                  </span>
                ),
              },
            ]}
          />
        ) : (
          <div className="empty">
            {isReplay ? "No alerts yet for this replay." : "No alerts yet today. Start live alerts during market hours, or replay a past day to see how they look."}
          </div>
        )}
      </Panel>
    </div>
  );
}
