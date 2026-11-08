import { useMemo } from "react";
import { type DayView, useDayBars } from "../api";
import { CandleChart, ROLE_COLOR, useColors } from "../components/charts";
import { PlanCards } from "../components/plan";
import { Loading } from "../components/ui";
import { n0 } from "../format";

export function ChartTab({ day }: { day: DayView }) {
  const q = useDayBars(day.made_on);
  const c = useColors();
  const lines = useMemo(
    () =>
      (day.ai?.key_levels ?? []).map((lv) => ({
        price: lv.price,
        color: ROLE_COLOR(c)[lv.role] ?? c.grey,
        label: `${n0(lv.price)} ${lv.role}`,
      })),
    [day.ai, c],
  );
  if (!q.data) return <Loading />;
  return (
    <div>
      <CandleChart bars={q.data.bars} lines={lines} multiDay height={560} />
      <p className="caption">
        {day.ai
          ? "Last 3 sessions, 5-minute candles. Dotted lines are the Claude plan's key levels (green support/target, orange resistance, blue operator, grey gaps and invalidation)."
          : "Last 3 sessions, 5-minute candles. Make the Claude plan to see its levels here."}
      </p>
    </div>
  );
}

export function RulesTab({ day }: { day: DayView }) {
  return (
    <div>
      <p className="caption">The mechanical plan from the rules engine. Free, made instantly, same format as Claude's.</p>
      <PlanCards plan={day.rules} />
      <p>
        <b>Why:</b> {day.rules.reasoning}
      </p>
    </div>
  );
}

export function HelpTab() {
  return (
    <div style={{ maxWidth: 820 }}>
      <p>
        <a className="btn inline" href="/api/book" download>
          📘 Download my data-study book (PDF)
        </a>
      </p>
      <h3 style={{ marginTop: 18 }}>Daily routine (after 15:30)</h3>
      <ol>
        <li>Press <b>1 · Log in to Kite</b> and log in on the page that opens (once a day, after 06:00).</li>
        <li>Press <b>2 · Update data</b> (candles from Kite, then NSE's open-interest file).</li>
        <li>Open <b>Claude plan</b>, tick the box and press <b>Make the Claude plan</b>.</li>
        <li>Before the open: check which opening happened (gap up, flat or gap down) and read that card.</li>
        <li>
          During the day: <b>Open interest → Live today</b> with <b>Auto</b> on refreshes the build-up every 5 minutes.
        </li>
        <li>Next evening, after <b>Update data</b>, open <b>Plan vs market</b> and <b>Track record</b>.</li>
      </ol>
      <h3>Reading the plan</h3>
      <ul>
        <li><b>Flat open</b> means the first price is within the band on the card. Above it is a gap up, below it a gap down.</li>
        <li><b>Opening range</b> plans wait for the first 30 minutes, then trade the break of that range.</li>
        <li><b>Book a little before the target.</b> Stops are placed beyond the usual stop-hunt depth (about 50–100 pts).</li>
      </ul>
      <h3>If something fails</h3>
      <p>
        The terminal still works: <code>uv run bna doctor</code> checks everything. After code changes, restart this page
        (Ctrl+C in its terminal, then <code>uv run bna web</code>).
      </p>
    </div>
  );
}
