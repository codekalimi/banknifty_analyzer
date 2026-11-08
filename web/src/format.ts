// Number and date formatting, Indian-style grouping is not used: the chart software and the book use 59,086.
const nf0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const n0 = (x: number | null | undefined) => (x == null ? "–" : nf0.format(x));
export const n2 = (x: number | null | undefined) => (x == null ? "–" : nf2.format(x));
export const signed0 = (x: number | null | undefined) => (x == null ? "–" : (x > 0 ? "+" : "") + nf0.format(x));
export const signed2 = (x: number | null | undefined) => (x == null ? "–" : (x > 0 ? "+" : "") + nf2.format(x));
export const pct0 = (x: number | null | undefined) => (x == null ? "–" : `${Math.round(x * 100)}%`);
export const pctSigned = (x: number | null | undefined, d = 2) =>
  x == null ? "–" : `${x > 0 ? "+" : ""}${x.toFixed(d)}%`;
export const lakh = (x: number | null | undefined) => (x == null ? "–" : `${(x / 1e5).toFixed(1)} lakh`);

const DAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "2-digit", month: "short", year: "numeric" });
const DAY_LONG = new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "2-digit", month: "short", year: "numeric" });
const DAY_SHORT = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "2-digit", month: "short" });

// Dates from the API are ISO strings in IST without a zone; parse them as local wall-clock values.
export function parseLocal(s: string): Date {
  const [d, t = "00:00:00"] = s.split("T");
  const [y, m, dd] = d.split("-").map(Number);
  const [hh, mm, ss] = t.split(":").map((v) => Number.parseFloat(v));
  return new Date(y, m - 1, dd, hh || 0, mm || 0, Math.floor(ss || 0));
}
export const dayLabel = (s: string | null | undefined) => (s ? DAY.format(parseLocal(s)) : "–");
export const dayLong = (s: string | null | undefined) => (s ? DAY_LONG.format(parseLocal(s)) : "–");
export const dayShort = (s: string | null | undefined) => (s ? DAY_SHORT.format(parseLocal(s)) : "–");
export const hhmm = (s: string | null | undefined) => {
  if (!s) return "–";
  const d = parseLocal(s);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

export const OPEN_LABEL: Record<string, string> = { gap_up: "Gap up", flat: "Flat open", gap_down: "Gap down" };
export const OUTCOME_TEXT: Record<string, string> = {
  target: "Target hit",
  stop: "Stopped out",
  time: "Closed at 15:15",
  no_fill: "Entry never reached",
  no_trade: "No trade",
};
export const OUTCOME_KIND: Record<string, "up" | "down" | "amber" | undefined> = {
  target: "up",
  stop: "down",
  time: "amber",
};
export const BIAS_TEXT: Record<string, string> = { bullish: "Bullish", bearish: "Bearish", neutral: "Neutral" };
export const BIAS_KIND: Record<string, "up" | "down" | undefined> = { bullish: "up", bearish: "down" };
