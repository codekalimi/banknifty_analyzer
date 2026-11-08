import { useMemo, useState } from "react";
import { type ReviewRow, type Summary, useRecord } from "../api";
import { CumChart } from "../components/charts";
import { DataTable, ErrorNote, Loading, Metric, Panel, Seg, Signed, Strip, Tag, tone } from "../components/ui";
import { BIAS_KIND, BIAS_TEXT, OPEN_LABEL, OUTCOME_KIND, OUTCOME_TEXT, dayShort, n0, pct0, signed0, signed2 } from "../format";

function Kpis({ k, title }: { k: Summary; title: string }) {
  return (
    <Panel title={title} flush>
      <Strip cols="repeat(4, minmax(0, 1fr))">
        <Metric compact label="Trades" value={k.trades} sub={`of ${k.days} days`} />
        <Metric compact label="Points" value={signed0(k.total_points)} valueTone={tone(k.total_points)} />
        <Metric compact label="Win rate" value={pct0(k.win_rate)} />
        <Metric compact label="Bias right" value={pct0(k.bias_hit)} />
      </Strip>
      <div className="small muted mono" style={{ padding: "8px 12px", borderTop: "1px solid var(--border)" }}>
        TGT {k.targets} · SL {k.stops} · avg R {k.avg_r == null ? "–" : signed2(k.avg_r)} · PF{" "}
        {k.profit_factor == null ? "–" : k.profit_factor.toFixed(2)}
      </div>
    </Panel>
  );
}

const traded = (r: ReviewRow) => ["target", "stop", "time"].includes(r.outcome);

export function RecordTab({ onPickDay }: { onPickDay: (d: string) => void }) {
  const [days, setDays] = useState(60);
  const q = useRecord(days);
  const series = useMemo(() => {
    if (!q.data) return [];
    const mk = (src: "ai" | "rules", name: string, color: "blue" | "grey") => {
      const rows = q.data.rows.filter((r) => r.source === src && r.complete).sort((a, b) => a.for_day.localeCompare(b.for_day));
      let cum = 0;
      return { name, color, points: rows.map((r) => [r.for_day, (cum += traded(r) ? (r.points ?? 0) : 0)] as [string, number]) };
    };
    return [mk("rules", "Rules plan", "grey"), mk("ai", "Claude plan", "blue")].filter((s) => s.points.length);
  }, [q.data]);

  return (
    <div className="stack" style={{ gap: 12 }}>
      <div className="row">
        <span className="label-caps">Rules plan history</span>
        <Seg options={[[30, "30D"], [60, "60D"], [120, "120D"], [250, "250D"]]} value={days} onChange={setDays} />
        <span className="caption" style={{ margin: "0 0 0 auto" }}>
          Played on the next day's 5-minute candles with conservative fills and costs. Judge after 50+ days.
        </span>
      </div>
      {q.isLoading ? <Loading what="Replaying past plans" /> : null}
      {q.error ? <ErrorNote error={q.error} /> : null}
      {q.data ? (
        <>
          <div className="grid g3">
            <Kpis k={q.data.summary.ai} title="Claude plans" />
            <Kpis k={q.data.summary.rules_same} title="Rules · same days as Claude" />
            <Kpis k={q.data.summary.rules} title={`Rules · last ${days} days`} />
          </div>
          {series.length ? (
            <Panel title="Cumulative points">
              <CumChart series={series} />
            </Panel>
          ) : null}
          <Panel title="Every reviewed day" right={<span className="small muted">Click a row to open that day</span>} flush>
            <DataTable
              rows={q.data.rows}
              onRowClick={(r) => onPickDay(r.made_on)}
              maxHeight={520}
              columns={[
                { key: "d", label: "For day", render: (r) => <span className="mono">{dayShort(r.for_day)}</span> },
                { key: "p", label: "Plan", render: (r) => (r.source === "ai" ? <Tag kind="blue">CLAUDE</Tag> : <Tag>RULES</Tag>) },
                { key: "b", label: "Bias", render: (r) => <span className={BIAS_KIND[r.bias] ? `${BIAS_KIND[r.bias]}-t` : ""}>{BIAS_TEXT[r.bias]}</span> },
                {
                  key: "br",
                  label: "Bias right",
                  render: (r) => (r.bias_right == null ? <span className="muted">–</span> : r.bias_right ? <span className="up-t">Yes</span> : <span className="down-t">No</span>),
                },
                { key: "o", label: "Opening", render: (r) => OPEN_LABEL[r.open_type] },
                { key: "a", label: "Action", render: (r) => r.planned_action.toUpperCase() },
                { key: "res", label: "Result", render: (r) => (OUTCOME_KIND[r.outcome] ? <Tag kind={OUTCOME_KIND[r.outcome]}>{OUTCOME_TEXT[r.outcome]}</Tag> : <span className="muted">{OUTCOME_TEXT[r.outcome]}</span>) },
                { key: "pts", label: "Points", right: true, render: (r) => (traded(r) ? <Signed value={r.points} text={signed0(r.points)} /> : "") },
                { key: "r", label: "R", right: true, render: (r) => (traded(r) ? <Signed value={r.r} text={signed2(r.r)} /> : "") },
                { key: "ch", label: "Day chg", right: true, render: (r) => <Signed value={r.change} text={signed0(r.change)} /> },
                { key: "rg", label: "Range", right: true, render: (r) => n0(r.range) },
                { key: "f", label: "", render: (r) => (r.complete ? "" : <Tag kind="amber">LIVE</Tag>) },
              ]}
            />
          </Panel>
          {q.data.pending.length ? (
            <p className="muted small">
              Claude plans waiting for their session: <span className="mono">{q.data.pending.map(dayShort).join(", ")}</span>
            </p>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
