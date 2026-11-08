import { type CSSProperties, type ReactNode, useState } from "react";
import type { Job } from "../api";

export type Tone = "up" | "down" | "flat";

export const tone = (x: number | null | undefined, inverse = false): Tone =>
  x == null || x === 0 ? "flat" : (x > 0) !== inverse ? "up" : "down";

const ARROW: Record<Tone, string> = { up: "▲ ", down: "▼ ", flat: "" };

/** One number with a caps label; `text` switches the value to the body font for words like "Long build-up". */
export function Metric(props: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  delta?: string | null;
  tone?: Tone;
  compact?: boolean;
  text?: boolean;
  valueTone?: Tone;
  title?: string;
}) {
  const vt = props.valueTone && props.valueTone !== "flat" ? ` ${props.valueTone}-t` : "";
  return (
    <div className={`metric${props.compact ? " compact" : ""}`} title={props.title}>
      <div className="label">{props.label}</div>
      <div className={`value${props.text ? " text" : ""}${vt}`}>{props.value}</div>
      {props.delta || props.sub ? (
        <div className="line2">
          {props.delta ? (
            <span className={`delta ${props.tone ?? "flat"}`}>
              {ARROW[props.tone ?? "flat"]}
              {props.delta}
            </span>
          ) : null}
          {props.sub ? <span className="sub">{props.sub}</span> : null}
        </div>
      ) : null}
    </div>
  );
}

/** A row of metrics in one bordered strip with dividers. */
export function Strip({ children, cols }: { children: ReactNode; cols?: string }) {
  return (
    <div className="strip" style={cols ? { gridTemplateColumns: cols, gridAutoFlow: "row" } : undefined}>
      {children}
    </div>
  );
}

export function Panel(props: {
  title?: ReactNode;
  right?: ReactNode;
  children: ReactNode;
  flush?: boolean;
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <section className={`panel ${props.className ?? ""}`} style={props.style}>
      {props.title || props.right ? (
        <div className="panel-h">
          {typeof props.title === "string" ? <span className="label-caps">{props.title}</span> : props.title}
          {props.right ? <div className="right">{props.right}</div> : null}
        </div>
      ) : null}
      <div className={`panel-b${props.flush ? " flush" : ""}`}>{props.children}</div>
    </section>
  );
}

export function Tag({ kind, children, title }: { kind?: "up" | "down" | "blue" | "amber"; children: ReactNode; title?: string }) {
  return (
    <span className={`tag ${kind ?? ""}`} title={title}>
      {children}
    </span>
  );
}

export function Callout({
  kind = "info",
  title,
  children,
}: {
  kind?: "info" | "warn" | "good" | "bad";
  title?: string;
  children: ReactNode;
}) {
  return (
    <div className={`callout ${kind}`}>
      {title ? <span className="ttl">{title}</span> : null}
      {children}
    </div>
  );
}

export function Tabs<T extends string>(props: {
  tabs: Array<[T, string]>;
  value: T;
  onChange: (t: T) => void;
  nav?: boolean;
}) {
  return (
    <nav className={props.nav ? "nav" : "tabs"} role="tablist">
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
    </nav>
  );
}

export function Seg<T extends string | number>(props: {
  options: Array<[T, string]>;
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div className="seg" role="group">
      {props.options.map(([v, label]) => (
        <button
          key={String(v)}
          className={props.value === v ? "on" : ""}
          aria-pressed={props.value === v}
          onClick={() => props.onChange(v)}
        >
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
  if (!rows.length) return <div className="empty">No rows.</div>;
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
            <tr key={i} onClick={onRowClick ? () => onRowClick(r) : undefined} className={onRowClick ? "click" : ""}>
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

/** A signed number coloured green or red. */
export function Signed({ value, text }: { value: number | null | undefined; text: string }) {
  const t = tone(value);
  return <span className={t === "flat" ? "" : `${t}-t`}>{text}</span>;
}

export const Spinner = () => <span className="spinner" aria-hidden />;

export function Loading({ what = "Loading" }: { what?: string }) {
  return (
    <div className="empty">
      <Spinner />
      {what}…
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  return (
    <Callout kind="bad" title="Could not load.">
      {error instanceof Error ? error.message : String(error)}
    </Callout>
  );
}

const JOB_TEXT: Record<Job["status"], string> = {
  running: "Working…",
  done: "Done.",
  failed: "It failed.",
  login_needed: "Kite login needed: press Log in first.",
};

function CloseX({ onClick }: { onClick: () => void }) {
  return (
    <button className="icon-btn close-x" aria-label="Close" title="Close" onClick={onClick}>
      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
        <path d="M6 6l12 12M18 6L6 18" />
      </svg>
    </button>
  );
}

/** Status of a background job, with an x to hide it. A new job (or a new error) shows it again. */
export function JobNote({
  job,
  error,
  running,
  name,
}: {
  job: Job | null;
  error: string | null;
  running?: string;
  name?: string;
}) {
  const [hidden, setHidden] = useState<string | null>(null);
  const key = error ? `e:${error}` : job ? `${job.id}:${job.status}` : null;
  if (!key || hidden === key) return null;
  const close = () => setHidden(key);
  if (error)
    return (
      <div className="callout bad closable">
        {name ? <span className="ttl">{name}</span> : null}
        {error}
        <CloseX onClick={close} />
      </div>
    );
  const kind = job!.status === "running" ? "info" : job!.status === "done" ? "good" : "bad";
  return (
    <div className={`callout ${kind} closable`} style={{ padding: 0 }}>
      <div style={{ padding: "8px 12px" }}>
        {job!.status === "running" ? <Spinner /> : null}
        {name ? <span className="ttl">{name}</span> : null}
        {job!.status === "running" && running ? running : JOB_TEXT[job!.status]}
      </div>
      {job!.status !== "running" && job!.output ? (
        <Expander title={<span className="small">Details</span>}>
          <pre className="out">{job!.output}</pre>
        </Expander>
      ) : null}
      <CloseX onClick={close} />
    </div>
  );
}
