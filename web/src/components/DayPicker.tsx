import { useEffect, useMemo, useRef, useState } from "react";
import { dayLabel } from "../format";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];

const iso = (y: number, m: number, d: number) => `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
const monthOf = (d: string) => d.slice(0, 7); // "YYYY-MM"
const addMonths = (ym: string, k: number) => {
  const [y, m] = ym.split("-").map(Number);
  const t = y * 12 + (m - 1) + k;
  return `${Math.floor(t / 12)}-${String((t % 12) + 1).padStart(2, "0")}`;
};
const clamp = (ym: string, lo: string, hi: string) => (ym < lo ? lo : ym > hi ? hi : ym);

function todayIso() {
  const n = new Date();
  return iso(n.getFullYear(), n.getMonth() + 1, n.getDate());
}

const Chevron = ({ d }: { d: string }) => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    <path d={d} />
  </svg>
);

/** A calendar in place of a long date list. Only days in `days` (days with data) can be picked. */
export function DayPicker(props: { days: string[]; value: string | null | undefined; onChange: (d: string) => void; label: string; align?: "left" | "right" }) {
  const [open, setOpen] = useState(false);
  const sorted = useMemo(() => [...props.days].sort(), [props.days]);
  const have = useMemo(() => new Set(props.days), [props.days]);
  const first = sorted[0];
  const latest = sorted[sorted.length - 1];
  const lo = first ? monthOf(first) : "0000-01";
  const hi = latest ? monthOf(latest) : "9999-12";
  const [view, setView] = useState(() => monthOf(props.value ?? latest ?? todayIso()));
  const box = useRef<HTMLDivElement>(null);

  // Opening always starts on the selected month.
  useEffect(() => {
    if (open) setView(monthOf(props.value ?? latest ?? todayIso()));
  }, [open, props.value, latest]);

  // Click outside or Esc closes it.
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const [y, m] = view.split("-").map(Number);
  const lead = (new Date(y, m - 1, 1).getDay() + 6) % 7; // Monday first
  const count = new Date(y, m, 0).getDate();
  const cells: Array<number | null> = [...Array<null>(lead).fill(null), ...Array.from({ length: count }, (_, i) => i + 1)];
  const today = todayIso();
  const go = (k: number) => setView((v) => clamp(addMonths(v, k), lo, hi));
  const pick = (d: string) => {
    props.onChange(d);
    setOpen(false);
  };

  return (
    <div className="dp" ref={box}>
      <button type="button" className="dp-btn" onClick={() => setOpen((o) => !o)} aria-haspopup="dialog" aria-expanded={open} aria-label={props.label}>
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden>
          <rect x="3.5" y="5" width="17" height="15.5" rx="1.5" />
          <path d="M3.5 9.5h17M8 3v4M16 3v4" />
        </svg>
        <span>{dayLabel(props.value)}</span>
        <Chevron d={open ? "M6 15l6-6 6 6" : "M6 9l6 6 6-6"} />
      </button>
      {open ? (
        <div className={`dp-pop${props.align === "left" ? " left" : ""}`} role="dialog" aria-label={props.label}>
          <div className="dp-head">
            <button type="button" className="dp-nav" onClick={() => go(-12)} disabled={view <= lo} aria-label="Previous year" title="Previous year">
              <Chevron d="M12 6l-6 6 6 6M19 6l-6 6 6 6" />
            </button>
            <button type="button" className="dp-nav" onClick={() => go(-1)} disabled={view <= lo} aria-label="Previous month" title="Previous month">
              <Chevron d="M15 6l-6 6 6 6" />
            </button>
            <span className="dp-title">
              {MONTHS[m - 1]} <span className="mono">{y}</span>
            </span>
            <button type="button" className="dp-nav" onClick={() => go(1)} disabled={view >= hi} aria-label="Next month" title="Next month">
              <Chevron d="M9 6l6 6-6 6" />
            </button>
            <button type="button" className="dp-nav" onClick={() => go(12)} disabled={view >= hi} aria-label="Next year" title="Next year">
              <Chevron d="M5 6l6 6-6 6M12 6l6 6-6 6" />
            </button>
          </div>
          <div className="dp-grid">
            {WEEKDAYS.map((w, i) => (
              <span key={w} className={`dp-wd${i >= 5 ? " we" : ""}`}>
                {w}
              </span>
            ))}
            {cells.map((d, i) => {
              if (d == null) return <span key={`e${i}`} />;
              const k = iso(y, m, d);
              const ok = have.has(k);
              const cls = ["dp-day", k === props.value ? "on" : "", k === today ? "today" : ""].filter(Boolean).join(" ");
              return (
                <button key={k} type="button" className={cls} disabled={!ok} onClick={() => pick(k)} title={ok ? dayLabel(k) : "No data: weekend, holiday or not downloaded"}>
                  {d}
                </button>
              );
            })}
          </div>
          <div className="dp-foot">
            <span>Days with data can be picked</span>
            {latest ? (
              <button type="button" className="dp-link" onClick={() => pick(latest)}>
                Latest
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
