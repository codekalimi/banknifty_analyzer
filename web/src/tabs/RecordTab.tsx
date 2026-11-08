import { useMemo, useState } from "react";
import { type ReviewRow, type Summary, useRecord } from "../api";
import { CumChart } from "../components/charts";
import { Card, DataTable, ErrorNote, Loading, Metric, Seg } from "../components/ui";
import { OPEN_LABEL, OUTCOME_TEXT, dayShort, n0, pct0, signed0, signed2 } from "../format";

function Kpis({ k, title }: { k: Summary; title: string }) {
  return (
    <Card>
      <b>{title}</b>
      <div className="grid g2" style={{ marginTop: 8, gap: 10 }}>
        <Metric compact label="Trades" value={k.trades} sub={`of ${k.days} days`} />
        <Metric compact label="Total points" value={signed0(k.total_points)} />
        <Metric compact label="Win rate" value={pct0(k.win_rate)} />
        <Metric compact label="Bias right" value={pct0(k.bias_hit)} />
      </div>
      <p className="caption">
        Targets {k.targets} · stops {k.stops} · avg R {k.avg_r == null ? "–" : signed2(k.avg_r)} · profit factor{" "}
        {k.profit_factor == null ? "–" : k.profit_factor.toFixed(2)}
      </p>
    </Card>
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
    <div>
      <div className="row">
        <span className="muted small">Rules plan history</span>
        <Seg options={[[30, "30 days"], [60, "60 days"], [120, "120 days"], [250, "250 days"]]} value={days} onChange={setDays} />
      </div>
      {q.isLoading ? <Loading what="Replaying past plans" /> : null}
      {q.error ? <ErrorNote error={q.error} /> : null}
      {q.data ? (
        <>
          <div className="grid g3" style={{ marginTop: 14 }}>
            <Kpis k={q.data.summary.ai} title="🧠 Claude plans" />
            <Kpis k={q.data.summary.rules_same} title="⚙️ Rules, same days as Claude" />
            <Kpis k={q.data.summary.rules} title={`⚙️ Rules, last ${days} days`} />
          </div>
          <p className="caption">
            Plans are played on the next day's 5-minute candles with conservative fills and costs, the same way as the
            backtests. Only finished sessions count. Few days = mostly luck: judge after 50+ days.
          </p>
          {series.length ? (
            <div className="section">
              <h3>Cumulative points</h3>
              <CumChart series={series} />
            </div>
          ) : null}
          <div className="section">
            <h3>Every reviewed day</h3>
            <p className="caption">Click a row to open that day's plan and review.</p>
            <div>
              <DataTable
                rows={q.data.rows}
                onRowClick={(r) => onPickDay(r.made_on)}
                maxHeight={520}
                columns={[
                  { key: "d", label: "For day", render: (r) => dayShort(r.for_day) },
                  { key: "p", label: "Plan", render: (r) => (r.source === "ai" ? "🧠 Claude" : "⚙️ Rules") },
                  { key: "b", label: "Bias", render: (r) => r.bias },
                  { key: "br", label: "Bias right", render: (r) => (r.bias_right == null ? "–" : r.bias_right ? "✅" : "❌") },
                  { key: "o", label: "Opening", render: (r) => OPEN_LABEL[r.open_type] },
                  { key: "a", label: "Action", render: (r) => r.planned_action.toUpperCase() },
                  { key: "res", label: "Result", render: (r) => OUTCOME_TEXT[r.outcome] },
                  { key: "pts", label: "Points", right: true, render: (r) => (traded(r) ? signed0(r.points) : "") },
                  { key: "r", label: "R", right: true, render: (r) => (traded(r) ? signed2(r.r) : "") },
                  { key: "ch", label: "Day change", right: true, render: (r) => signed0(r.change) },
                  { key: "rg", label: "Range", right: true, render: (r) => n0(r.range) },
                  { key: "f", label: "", render: (r) => (r.complete ? "" : "in progress") },
                ]}
              />
            </div>
          </div>
          {q.data.pending.length ? (
            <p>
              <b>Claude plans waiting for their session:</b> {q.data.pending.map(dayShort).join(", ")}
            </p>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
