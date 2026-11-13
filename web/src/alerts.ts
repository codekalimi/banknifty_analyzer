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

export interface FeedHealth {
  state: "connecting" | "live" | "stale" | "reconnecting" | "closed";
  connected_at: string | null;
  last_tick: string | null;
  quiet_s: number;
  reconnects: number;
  stale_events: number;
  instruments: number;
  log: string[];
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
  feed?: FeedHealth; // live sessions only
  oi?: { contracts: number; ticks: number } | null;
}

/** Today's date in India, YYYY-MM-DD: the id of today's live session. */
export const istToday = () =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());

// ------------------------------------------------------------------ sound and notifications

let ctx: AudioContext | null = null;

/**
 * Browsers keep audio muted until the person clicks or types on the page. Call this from
 * the first click/key so later alerts (which arrive with no click) can ring.
 */
export function unlockAudio() {
  try {
    ctx = ctx ?? new AudioContext();
    if (ctx.state === "suspended") void ctx.resume();
  } catch {
    /* no audio */
  }
}

/**
 * A loud alarm of about 2 seconds, so it is heard across the room:
 * buy = rising notes, sell = falling notes, target = a bright run up, stop = a low siren.
 * Each pattern repeats 3 times. A compressor keeps it loud without crackling.
 */
export function chime(a: Pick<Alert, "kind" | "side">) {
  try {
    ctx = ctx ?? new AudioContext();
    if (ctx.state === "suspended") void ctx.resume();
    const c = ctx;
    const comp = c.createDynamicsCompressor();
    comp.threshold.value = -10;
    comp.ratio.value = 4;
    const master = c.createGain();
    master.gain.value = 0.9;
    comp.connect(master).connect(c.destination);

    const notes =
      a.kind === "stop"
        ? [440, 330, 440, 330]
        : a.kind === "target"
          ? [523, 659, 784, 1047]
          : a.side === "sell"
            ? [880, 740, 587]
            : [587, 740, 880];
    const step = 0.18; // seconds per note
    const gapBetween = 0.15; // pause between repeats
    const repeats = 3;
    let t = c.currentTime + 0.02;
    for (let r = 0; r < repeats; r++) {
      for (const f of notes) {
        // two oscillators a little apart: a fuller, harsher sound than a plain sine
        for (const [type, detune, level] of [
          ["square", 0, 0.35],
          ["sawtooth", 7, 0.25],
        ] as const) {
          const o = c.createOscillator();
          const g = c.createGain();
          o.type = type;
          o.frequency.value = f;
          o.detune.value = detune;
          g.gain.setValueAtTime(0.0001, t);
          g.gain.exponentialRampToValueAtTime(level, t + 0.01);
          g.gain.setValueAtTime(level, t + step - 0.04);
          g.gain.exponentialRampToValueAtTime(0.0001, t + step - 0.005);
          o.connect(g).connect(comp);
          o.start(t);
          o.stop(t + step);
        }
        t += step;
      }
      t += gapBetween;
    }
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
