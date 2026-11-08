import { useMemo } from "react";
import { type DayView, type ReviewRow, useReview, useSession } from "../api";
import { useColors, CandleChart, type HLine, type Marker } from "../components/charts";
import { Callout, Card, ErrorNote, Loading, Metric, tone } from "../components/ui";
import { BIAS_TEXT, OPEN_LABEL, OUTCOME_TEXT, dayLong, hhmm, n0, signed0, signed2 } from "../format";

function ReviewCard({ r, title }: { r: ReviewRow; title: string }) {
  const verdict = r.bias_right == null ? "–" : r.bias_right ? "✅ right" : "❌ wrong";
  const traded = ["target", "stop", "time"].includes(r.outcome);
  return (
    <Card>
      <h4>{title}</h4>
      <p>
        <b>Bias:</b> {BIAS_TEXT[r.bias]} → {verdict}
      </p>
      <p>
        <b>Scenario used:</b> {OPEN_LABEL[r.open_type]} → {r.planned_action.toUpperCase()}
      </p>
      <p>
        <b>Result:</b> {OUTCOME_TEXT[r.outcome] ?? r.outcome}
      </p>
      {traded ? (
        <>
          <Metric
            label="Points (after costs)"
            value={signed0(r.points)}
            delta={`${signed2(r.r)} R`}
            tone={tone(r.points)}
            compact
          />
          <p className="caption">
            Entry {n0(r.entry)} at {hhmm(r.entry_time)} · exit {n0(r.exit)} at {hhmm(r.exit_time)} · stop {n0(r.stop)} ·
            target {n0(r.target)}
          </p>
        </>
      ) : r.planned_action !== "none" && r.target_touched != null ? (
        <p className="caption">The target price {r.target_touched ? "was" : "was not"} traded during the day.</p>
      ) : null}
    </Card>
  );
}

export function ReviewTab({ day }: { day: DayView }) {
  const rv = useReview(day.made_on);
  const forDay = day.for_day;
  const has = !!(rv.data?.ai || rv.data?.rules);
  const sess = useSession(has ? forDay : null);
  const c = useColors();
  const show = rv.data?.ai ?? rv.data?.rules ?? null;

  const { lines, markers } = useMemo(() => {
    const l: HLine[] = [];
    const m: Marker[] = [];
    if (show) {
      l.push({ price: show.prev_close, color: c.grey, label: `${n0(show.prev_close)} prev close`, dashed: true });
      if (["target", "stop", "time", "no_fill"].includes(show.outcome) && show.target != null) {
        if (show.entry != null) l.push({ price: show.entry, color: c.blue, label: `${n0(show.entry)} entry` });
        if (show.stop != null) l.push({ price: show.stop, color: c.down, label: `${n0(show.stop)} stop` });
        l.push({ price: show.target, color: c.up, label: `${n0(show.target)} target` });
      }
      if (show.entry_time && show.entry != null) m.push({ time: show.entry_time, price: show.entry, label: "entry" });
      if (show.exit_time && show.exit != null) m.push({ time: show.exit_time, price: show.exit, label: "exit" });
    }
    return { lines: l, markers: m };
  }, [show, c]);

  if (rv.isLoading) return <Loading what="Checking the plan against the market" />;
  if (rv.error) return <ErrorNote error={rv.error} />;
  if (!forDay || !has || !show)
    return (
      <Callout kind="info">
        {forDay
          ? `${dayLong(forDay)} hasn't been traded yet (or its data isn't downloaded). After 15:30 that day, press 2 · Update data and come back here.`
          : "No next session found."}
      </Callout>
    );
  const f = show;
  return (
    <div>
      {!f.complete ? <Callout kind="warn">This session is still in progress: the review will change until the close.</Callout> : null}
      <h2>What happened on {dayLong(forDay)}</h2>
      <div className="grid g5" style={{ marginTop: 12 }}>
        <Metric label="Open" value={n0(f.open)} delta={`${signed0(f.gap)} gap`} tone={tone(f.gap)} />
        <Metric label="Opening type" value={OPEN_LABEL[f.open_type]} />
        <Metric label="High / low" value={n0(f.high)} sub={`low ${n0(f.low)}`} />
        <Metric label="Close" value={n0(f.close)} delta={`${signed0(f.change)} pts`} tone={tone(f.change)} />
        <Metric label="Range" value={`${n0(f.range)} pts`} sub={day.expected ? `expected ~${n0(day.expected.pts)}` : undefined} />
      </div>
      <div className="grid g2 section" style={{ alignItems: "start" }}>
        {rv.data?.ai ? <ReviewCard r={rv.data.ai} title="🧠 Claude plan" /> : <Callout kind="info">No Claude plan was made for this day.</Callout>}
        {rv.data?.rules ? <ReviewCard r={rv.data.rules} title="⚙️ Rules plan" /> : null}
      </div>
      <div className="section">
        {sess.data ? <CandleChart bars={sess.data.bars} lines={lines} markers={markers} height={460} /> : <Loading />}
        <p className="caption">
          The {rv.data?.ai ? "Claude" : "rules"} plan's lines for the scenario that applied. Grey dashed = previous close.
        </p>
      </div>
    </div>
  );
}
