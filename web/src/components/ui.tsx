import type { ReactNode } from "react";
import type { Job } from "../api";

export function Metric(props: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  delta?: string | null;
  tone?: "up" | "down" | "flat";
  compact?: boolean;
  title?: string;
}) {
  return (
    <div className={`metric${props.compact ? " compact" : ""}`} title={props.title}>
      <div className="label">{props.label}</div>
      <div className="value">{props.value}</div>
      {props.delta ? <span className={`pill ${props.tone ?? "flat"}`}>{props.delta}</span> : null}
      {props.sub ? <div className="sub">{props.sub}</div> : null}
    </div>
  );
}

export const tone = (x: number | null | undefined, inverse = false): "up" | "down" | "flat" =>
  x == null || x === 0 ? "flat" : (x > 0) !== inverse ? "up" : "down";

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`card ${className}`}>{children}</div>;
}

export function Callout({ kind = "info", children }: { kind?: "info" | "warn" | "good" | "bad"; children: ReactNode }) {
  return <div className={`callout ${kind}`}>{children}</div>;
}

export function Tabs<T extends string>(props: {
  tabs: Array<[T, string]>;
  value: T;
  onChange: (t: T) => void;
  sub?: boolean;
}) {
  return (
    <div className={`tabs${props.sub ? " sub" : ""}`} role="tablist">
      {props.tabs.map(([id, label]) => (
        <button
          key={id}
          role="tab"
          aria-selected={props.value === id}
          className={props.value === id ? "on" : ""}
          onClick={() => props.onChange(id)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

export function Seg<T extends string | number>(props: {
  options: Array<[T, string]>;
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div className="seg">
      {props.options.map(([v, label]) => (
        <button key={String(v)} className={props.value === v ? "on" : ""} onClick={() => props.onChange(v)}>
          {label}
        </button>
      ))}
    </div>
  );
}

export function Expander({ title, children, open }: { title: ReactNode; children: ReactNode; open?: boolean }) {
  return (
    <details className="exp" open={open}>
      <summary>{title}</summary>
      <div>{children}</div>
    </details>
  );
}

export interface Column<R> {
  key: string;
  label: string;
  right?: boolean;
  render: (r: R) => ReactNode;
}

export function DataTable<R>({
  rows,
  columns,
  maxHeight,
  onRowClick,
}: {
  rows: R[];
  columns: Column<R>[];
  maxHeight?: number;
  onRowClick?: (r: R) => void;
}) {
  return (
    <div className="table-wrap" style={maxHeight ? { maxHeight } : undefined}>
      <table className="data">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} className={c.right ? "r" : ""}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr
              key={i}
              onClick={onRowClick ? () => onRowClick(r) : undefined}
              style={onRowClick ? { cursor: "pointer" } : undefined}
            >
              {columns.map((c) => (
                <td key={c.key} className={c.right ? "r" : ""}>
                  {c.render(r)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const Spinner = () => <span className="spinner" aria-hidden />;

export function Loading({ what = "Loading" }: { what?: string }) {
  return (
    <p className="muted">
      <Spinner />
      {what}…
    </p>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  return <Callout kind="bad">Could not load: {error instanceof Error ? error.message : String(error)}</Callout>;
}

const JOB_TEXT: Record<Job["status"], string> = {
  running: "Working…",
  done: "Done.",
  failed: "It failed.",
  login_needed: "Kite login needed: press 1 · Log in to Kite first.",
};

export function JobNote({ job, error, running }: { job: Job | null; error: string | null; running?: string }) {
  if (error) return <Callout kind="bad">{error}</Callout>;
  if (!job) return null;
  const kind = job.status === "running" ? "info" : job.status === "done" ? "good" : "bad";
  return (
    <div>
      <Callout kind={kind}>
        {job.status === "running" ? <Spinner /> : null}
        {job.status === "running" && running ? running : JOB_TEXT[job.status]}
      </Callout>
      {job.status !== "running" && job.output ? (
        <Expander title="Details">
          <pre className="out">{job.output}</pre>
        </Expander>
      ) : null}
    </div>
  );
}
