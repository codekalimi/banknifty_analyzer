// Typed access to the local Python API (src/bna/api/server.py).
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

export type BuildUp = "long_build" | "short_cover" | "short_build" | "long_unwind" | "neutral";

export interface Status {
  login: { status: string; expires?: string; user?: string };
  data_up_to: string | null;
  spend: number;
  budget: number;
  oi_up_to: string | null;
  now: string;
  market_open: boolean;
  jobs: Job[];
}

export interface Scenario {
  type: "gap_up" | "flat" | "gap_down";
  label: string;
  band: string;
  action: string;
  lines: string[];
  note: string | null;
  rules: string[];
}

export interface KeyLevel {
  price: number;
  role: string;
  note: string;
}

export interface PlanView {
  bias: "bullish" | "bearish" | "neutral";
  confidence: number;
  made_on: string;
  for_day: string;
  prev_close: number;
  flat_band: number;
  invalidation: string | null;
  reasoning: string;
  policy: string;
  key_levels: KeyLevel[];
  scenarios: Scenario[];
  answers?: Record<string, string> | null;
  note?: string | null;
  cost_usd?: number | null;
  file?: string;
}

export interface DayView {
  made_on: string;
  for_day: string | null;
  next_is_expiry: boolean;
  today: { close: number; change: number; range: number; low: number; high: number; close_pos: number };
  vix: number | null;
  vix_change: number | null;
  expected: { pct: number; pts: number } | null;
  notes: string[];
  rules: PlanView;
  ai: PlanView | null;
}

export interface Bar {
  t: string;
  o: number;
  h: number;
  l: number;
  c: number;
}

export interface ReviewRow {
  made_on: string;
  for_day: string;
  source: "ai" | "rules";
  bias: string;
  confidence: number;
  complete: boolean;
  open: number;
  high: number;
  low: number;
  close: number;
  prev_close: number;
  change: number;
  range: number;
  gap: number;
  open_type: Scenario["type"];
  planned_action: string;
  bias_right: boolean | null;
  target_touched: boolean | null;
  outcome: "target" | "stop" | "time" | "no_fill" | "no_trade";
  entry: number | null;
  stop: number | null;
  target: number | null;
  exit: number | null;
  entry_time: string | null;
  exit_time: string | null;
  points: number | null;
  r: number | null;
}

export interface Summary {
  days: number;
  trades: number;
  win_rate: number | null;
  total_points: number;
  avg_r: number | null;
  profit_factor: number | null;
  bias_hit: number | null;
  targets: number;
  stops: number;
}

export interface Level {
  strike: number;
  value: number;
}

export interface ChainRow {
  strike: number;
  call_oi: number;
  put_oi: number;
  call_chg: number;
  put_chg: number;
}

export interface OiView {
  available: boolean;
  verdict: string;
  day?: string;
  spot?: number;
  price_pct?: number | null;
  expiry?: string;
  days_to_expiry?: number;
  fut_oi_pct?: number;
  build_up?: BuildUp | null;
  build_up_label?: string;
  meaning?: string;
  call_wall?: Level | null;
  call_wall2?: Level | null;
  put_wall?: Level | null;
  put_wall2?: Level | null;
  call_added?: Level | null;
  put_added?: Level | null;
  pcr?: number | null;
  pcr_z?: number | null;
  high_pcr_up_day?: boolean;
  max_pain?: number | null;
  chain?: ChainRow[];
  history?: Array<{
    day: string;
    spot: number;
    price_pct: number | null;
    fut_oi_pct: number;
    build_up: BuildUp | null;
    put_wall: number | null;
    call_wall: number | null;
    pcr: number | null;
    pcr_z: number | null;
    max_pain: number | null;
  }>;
}

export interface LiveBlock {
  start: string;
  end: string;
  close: number;
  price_pct: number;
  oi: number;
  oi_change: number;
  oi_pct: number;
  build_up: BuildUp;
  label: string;
  complete: boolean;
}

export interface FlowRow {
  strike: number;
  call_oi: number | null;
  put_oi: number | null;
  call_win: number | null;
  put_win: number | null;
  call_day: number | null;
  put_day: number | null;
}

export interface LiveView {
  available: boolean;
  job: Job | null;
  fetched_at?: string;
  so_far?: {
    as_of: string;
    close: number;
    price_pct: number;
    oi_pct: number;
    oi_change: number;
    build_up: BuildUp;
    label: string;
  } | null;
  blocks?: LiveBlock[];
  banks?: Array<{
    name: string;
    price_pct: number;
    oi_pct: number;
    build_up: BuildUp;
    label: string;
    win_price_pct: number | null;
    win_oi_pct: number | null;
    win_build_up: BuildUp;
    win_label: string;
    is_index: boolean;
  }>;
  agreement?: [number, number] | null;
  flow?: FlowRow[];
  price?: Array<{ t: string; c: number }>;
  official?: { build_up: BuildUp; label: string; fut_oi_pct: number } | null;
}

export interface Job {
  id: string;
  kind: "login" | "update" | "plan" | "live" | "alerts" | "replay";
  args: string[];
  status: "running" | "done" | "failed" | "login_needed";
  output: string;
  started: number;
  finished: number | null;
}

async function get<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) {
    let msg = `${r.status}`;
    try {
      msg = (await r.json()).detail ?? msg;
    } catch {
      /* not JSON */
    }
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}

export async function startJob(body: { kind: Job["kind"]; day?: string; window?: number }): Promise<Job> {
  const r = await fetch("/api/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-BNA": "1" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error((await r.json()).detail ?? r.statusText);
  return r.json();
}

export const useStatus = () =>
  useQuery({ queryKey: ["status"], queryFn: () => get<Status>("/api/status"), refetchInterval: 30_000 });
export const useDays = () => useQuery({ queryKey: ["days"], queryFn: () => get<{ days: string[] }>("/api/days") });
export const useDay = (d?: string) =>
  useQuery({ queryKey: ["day", d], queryFn: () => get<DayView>(`/api/day/${d}`), enabled: !!d });
export const useDayBars = (d?: string) =>
  useQuery({ queryKey: ["bars", d], queryFn: () => get<{ bars: Bar[] }>(`/api/day/${d}/bars`), enabled: !!d });
export const useSession = (d?: string | null) =>
  useQuery({ queryKey: ["session", d], queryFn: () => get<{ bars: Bar[] }>(`/api/session/${d}`), enabled: !!d });
export const useReview = (d?: string) =>
  useQuery({
    queryKey: ["review", d],
    queryFn: () => get<{ ai: ReviewRow | null; rules: ReviewRow | null }>(`/api/review/${d}`),
    enabled: !!d,
  });
export const useRecord = (days: number) =>
  useQuery({
    queryKey: ["record", days],
    queryFn: () =>
      get<{
        summary: { ai: Summary; rules_same: Summary; rules: Summary };
        rows: ReviewRow[];
        pending: string[];
      }>(`/api/record?days=${days}`),
  });
export const useOi = (d?: string) =>
  useQuery({ queryKey: ["oi", d], queryFn: () => get<OiView>(`/api/oi/${d}`), enabled: !!d });
export const useFindings = () =>
  useQuery({ queryKey: ["findings"], queryFn: () => get<{ markdown: string }>("/api/findings") });
export const useLiveDays = () =>
  useQuery({
    queryKey: ["liveDays"],
    queryFn: () => get<{ days: string[]; today: string; market_open: boolean }>("/api/live/days"),
    refetchInterval: 60_000,
  });
export const useLive = (d: string | undefined, window: number, poll: boolean) =>
  useQuery({
    queryKey: ["live", d, window],
    queryFn: () => get<LiveView>(`/api/live/${d}?window=${window}`),
    enabled: !!d,
    refetchInterval: poll ? 20_000 : false,
  });

/** Start a job and follow it until it ends; refreshes all data when it finishes. */
export function useJob(kind: Job["kind"]) {
  const qc = useQueryClient();
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!job || job.status !== "running") return;
    const t = setInterval(async () => {
      try {
        const j = await get<Job>(`/api/jobs/${job.id}`);
        setJob(j);
        if (j.status !== "running") qc.invalidateQueries();
      } catch (e) {
        setError(String(e));
      }
    }, 1500);
    return () => clearInterval(t);
  }, [job, qc]);

  const run = async (body: { day?: string; window?: number } = {}) => {
    setError(null);
    try {
      setJob(await startJob({ kind, ...body }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  return { job, run, error, running: job?.status === "running", clear: () => setJob(null) };
}
