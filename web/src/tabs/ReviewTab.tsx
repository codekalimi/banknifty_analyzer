import { useMemo } from "react";
import { type DayView, type ReviewRow, useReview, useSession } from "../api";
import { useColors, CandleChart, type HLine, type Marker } from "../components/charts";
import { Callout, ErrorNote, Loading, Metric, Panel, Strip, Tag, tone } from "../components/ui";
import { BIAS_KIND, BIAS_TEXT, OPEN_LABEL, OUTCOME_KIND, OUTCOME_TEXT, dayLong, hhmm, n0, signed0, signed2 } from "../format";

function ReviewCard({ r, title }: { r: ReviewRow; title: string }) {
  const traded = ["target", "stop", "time"].includes(r.outcome);
  return (
    <Panel title={title} right={<Tag kind={OUTCOME_KIND[r.outcome]}>{(OUTCOME_TEXT[r.outcome] ?? r.outcome).toUpperCase()}</Tag>}>
      <table className="data" style={{ marginBottom: traded ? 8 : 0 }}>
        <tbody>
          <tr>
            <td className="muted">Bias</td>
            <td>
              <Tag kind={BIAS_KIND[r.bias]}>{BIAS_TEXT[r.bias].toUpperCase()}</Tag>{" "}
              {r.bias_right == null ? "" : r.bias_right ? <Tag kind="up">RIGHT</Tag> : <Tag kind="down">WRONG</Tag>}
            </td>
          </tr>
          <tr>
            <td className="muted">Scenario used</td>
            <td>
              {OPEN_LABEL[r.open_type]} → <b>{r.planned_action.toUpperCase()}</b>
            </td>
          </tr>
          {traded ? (
            <tr>
              <td className="muted">Trade</td>
              <td className="mono small">
                in {n0(r.entry)} @ {hhmm(r.entry_time)} · out {n0(r.exit)} @ {hhmm(r.exit_time)} · SL {n0(r.stop)} · TGT{" "}
                {n0(r.target)}
              </td>
            </tr>
          ) : r.planned_action !== "none" && r.target_touched != null ? (
            <tr>
              <td className="muted">Target</td>
              <td>{r.target_touched ? "was traded during the day" : "was not traded during the day"}</td>
            </tr>
          ) : null}
        </tbody>
      </table>
      {traded ? (
        <Strip>
          <Metric compact label="Points after costs" value={signed0(r.points)} valueTone={tone(r.points)} />
          <Metric compact label="R multiple" value={signed2(r.r)} valueTone={tone(r.r)} />
        </Strip>
      ) : null}
    </Panel>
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
      <Panel>
        <div className="empty">
          {forDay
            ? `${dayLong(forDay)} hasn't been traded yet (or its data isn't downloaded). After 15:30 that day, press Update data and come back here.`
            : "No next session found."}
        </div>
      </Panel>
    );
  const f = show;
  return (
    <div className="stack" style={{ gap: 12 }}>
      {!f.complete ? <Callout kind="warn">This session is still in progress: the review will change until the close.</Callout> : null}
      <div className="label-caps">What happened on {dayLong(forDay)}</div>
      <Strip>
        <Metric label="Open" value={n0(f.open)} delta={`${signed0(f.gap)} gap`} tone={tone(f.gap)} />
        <Metric label="Opening type" value={OPEN_LABEL[f.open_type]} text />
        <Metric label="High / low" value={n0(f.high)} sub={`low ${n0(f.low)}`} />
        <Metric label="Close" value={n0(f.close)} delta={`${signed0(f.change)} pts`} tone={tone(f.change)} />
        <Metric label="Range" value={n0(f.range)} sub={day.expected ? `expected ~${n0(day.expected.pts)}` : undefined} />
      </Strip>
      <div className="grid g2" style={{ alignItems: "start" }}>
        {rv.data?.ai ? (
          <ReviewCard r={rv.data.ai} title="Claude plan" />
        ) : (
          <Panel title="Claude plan">
            <div className="empty">No Claude plan was made for this day.</div>
          </Panel>
        )}
        {rv.data?.rules ? <ReviewCard r={rv.data.rules} title="Rules plan" /> : null}
      </div>
      <Panel
        title={`${dayLong(forDay)} · 5 min`}
        right={<span className="small muted">{rv.data?.ai ? "Claude" : "Rules"} plan levels · dashed = previous close</span>}
      >
        {sess.data ? <CandleChart bars={sess.data.bars} lines={lines} markers={markers} height={460} /> : <Loading />}
      </Panel>
    </div>
  );
}
