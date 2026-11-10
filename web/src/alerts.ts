// Live plan alerts: follow the server's alert stream, and ring + notify on each new alert.
// Alerts only: nothing here places orders.
import { useEffect, useRef, useState } from "react";
import { recall, remember } from "./storage";

export interface Alert {
  ts: string;
  source: "rules" | "ai";
  kind: "open" | "armed" | "entry" | "target" | "stop" | "time_exit" | "no_entry" | "skip";
  title: string;
  body: string;
  side: "buy" | "sell" | null;
  price: number | null;
  points: number | null;
}

export interface AlertPlanState {
  source: "rules" | "ai";
  bias: string;
  made_on: string;
  prev_close: number;
  state: string;
}

export interface AlertStatus {
  sid: string;
  mode: "live" | "replay";
  running: boolean;
  started: string;
  updated: string;
  ticks: number;
  last_price: number | null;
  last_tick: string | null;
  bars: number;
  note: string;
  plans: AlertPlanState[];
}

/** Today's date in India, YYYY-MM-DD: the id of today's live session. */
export const istToday = () =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());

// ------------------------------------------------------------------ sound and notifications

let ctx: AudioContext | null = null;

/** A short chime: rising for a buy, falling for a sell, a low double note for a stop. */
export function chime(a: Pick<Alert, "kind" | "side">) {
  try {
    ctx = ctx ?? new AudioContext();
    const notes =
      a.kind === "stop" ? [330, 247] : a.kind === "target" ? [523, 659, 784] : a.side === "sell" ? [659, 494] : [494, 659];
    notes.forEach((f, i) => {
      const o = ctx!.createOscillator();
      const g = ctx!.createGain();
      const t = ctx!.currentTime + i * 0.16;
      o.frequency.value = f;
      o.type = "sine";
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.15);
      o.connect(g).connect(ctx!.destination);
      o.start(t);
      o.stop(t + 0.16);
    });
  } catch {
    /* no audio: the notification still shows */
  }
}

export const notifySupported = () => typeof window !== "undefined" && "Notification" in window;

export function notify(a: Alert) {
  if (!notifySupported() || Notification.permission !== "granted") return;
  const big = a.kind === "entry" || a.kind === "armed";
  try {
    const n = new Notification(a.title, { body: a.body, tag: `${a.source}-${a.kind}`, requireInteraction: big });
    n.onclick = () => {
      window.focus();
      n.close();
    };
  } catch {
    /* some browsers only allow notifications from a service worker */
  }
}

/** Which alerts ring and notify. "open" and "no entry" are quiet unless asked for. */
export const LOUD: Alert["kind"][] = ["armed", "entry", "target", "stop", "time_exit"];

export function useAlertPrefs() {
  const [sound, setSound] = useState(() => recall("bna.alerts.sound") !== "off");
  const [all, setAll] = useState(() => recall("bna.alerts.all") === "on");
  useEffect(() => remember("bna.alerts.sound", sound ? "on" : "off"), [sound]);
  useEffect(() => remember("bna.alerts.all", all ? "on" : "off"), [all]);
  return { sound, setSound, all, setAll };
}

// ------------------------------------------------------------------ the stream

/**
 * Follow one alert session ("YYYY-MM-DD" live, "replay-YYYY-MM-DD" replay).
 * Alerts already in the log when the page opens are shown but don't ring; new ones do.
 */
export function useAlertStream(sid: string, onNew: (a: Alert) => void) {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [status, setStatus] = useState<AlertStatus | null>(null);
  const [connected, setConnected] = useState(false);
  const cb = useRef(onNew);
  cb.current = onNew;

  useEffect(() => {
    let es: EventSource | null = null;
    let stop = false;
    setAlerts([]);
    setStatus(null);
    (async () => {
      let after = 0;
      try {
        const r = await fetch(`/api/alerts/${sid}`);
        if (r.ok) {
          const d = (await r.json()) as { alerts: Alert[]; status: AlertStatus | null };
          after = d.alerts.length;
          if (!stop) {
            setAlerts(d.alerts);
            setStatus(d.status);
          }
        }
      } catch {
        /* the stream below retries on its own */
      }
      if (stop) return;
      es = new EventSource(`/api/alerts/${sid}/stream?after=${after}`);
      es.onopen = () => setConnected(true);
      es.onerror = () => setConnected(false);
      es.addEventListener("alert", (e) => {
        const a = JSON.parse((e as MessageEvent).data) as Alert;
        setAlerts((xs) => [...xs, a]);
        cb.current(a);
      });
      es.addEventListener("status", (e) => setStatus(JSON.parse((e as MessageEvent).data)));
    })();
    return () => {
      stop = true;
      es?.close();
    };
  }, [sid]);

  return { alerts, status, connected };
}

export async function stopAlerts(sid: string) {
  const r = await fetch(`/api/alerts/${sid}/stop`, { method: "POST", headers: { "X-BNA": "1" } });
  if (!r.ok) throw new Error((await r.json()).detail ?? r.statusText);
}
