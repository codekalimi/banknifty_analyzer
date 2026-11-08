import { useMemo } from "react";
import { type DayView, useDayBars } from "../api";
import { CandleChart, ROLE_COLOR, useColors } from "../components/charts";
import { PlanCards } from "../components/plan";
import { Loading, Panel } from "../components/ui";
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
  return (
    <Panel
      title="BANKNIFTY · 5 min · last 3 sessions"
      right={<span className="small muted">{day.ai ? "Dotted lines: Claude plan key levels" : "Make the Claude plan to see its levels here"}</span>}
    >
      {q.data ? <CandleChart bars={q.data.bars} lines={lines} multiDay height={580} /> : <Loading />}
      {day.ai ? (
        <p className="caption">Green = support / target · red = resistance · blue = operator · grey = gaps and invalidation.</p>
      ) : null}
    </Panel>
  );
}

export function RulesTab({ day }: { day: DayView }) {
  return (
    <div className="stack" style={{ gap: 12 }}>
      <p className="muted" style={{ margin: 0 }}>
        The mechanical plan from the rules engine. Free, made instantly, same format as Claude's.
      </p>
      <PlanCards plan={day.rules} />
      <Panel title="Why">
        <p style={{ margin: 0 }}>{day.rules.reasoning}</p>
      </Panel>
    </div>
  );
}

export function HelpTab() {
  return (
    <div className="grid g-side" style={{ alignItems: "start" }}>
      <Panel title="Daily routine">
        <div className="prose">
          <ol style={{ marginTop: 0 }}>
            <li>
              After 06:00 press <b>1 Log in to Kite</b> (top right) and log in on the page that opens.
            </li>
            <li>
              After 15:30 press <b>2 Update data</b> (candles from Kite, then NSE's open-interest file).
            </li>
            <li>
              Open <b>Claude plan</b>, tick the box and press <b>Make the Claude plan</b>.
            </li>
            <li>Before the open: check which opening happened (gap up, flat or gap down) and read that card.</li>
            <li>
              During the day: <b>Open interest → Live today</b> with <b>Auto</b> on refreshes the build-up every 5 minutes.
            </li>
            <li>
              Next evening, after <b>Update data</b>, open <b>Plan vs market</b> and <b>Track record</b>.
            </li>
          </ol>
          <h3>Reading the plan</h3>
          <ul>
            <li>
              <b>Flat open</b> means the first price is within the band on the card. Above it is a gap up, below it a gap
              down.
            </li>
            <li>
              <b>Opening range</b> plans wait for the first 30 minutes, then trade the break of that range.
            </li>
            <li>
              <b>Book a little before the target.</b> Stops are placed beyond the usual stop-hunt depth (about 50–100 pts).
            </li>
          </ul>
          <h3>If something fails</h3>
          <p>
            The terminal still works: <code>uv run bna doctor</code> checks everything. After code changes, restart this
            page (Ctrl+C in its terminal, then <code>uv run bna web</code>).
          </p>
        </div>
      </Panel>
      <Panel title="Study book">
        <p className="muted" style={{ marginTop: 0 }}>
          The 11-year data study behind the rules, as a PDF.
        </p>
        <a className="btn block" href="/api/book" download>
          Download the PDF
        </a>
      </Panel>
    </div>
  );
}
