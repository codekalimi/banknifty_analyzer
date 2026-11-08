import { useState } from "react";
import { type DayView, useJob } from "../api";
import { PlanCards } from "../components/plan";
import { Callout, Card, DataTable, Expander, JobNote } from "../components/ui";
import { n0 } from "../format";

export function PlanTab({ day }: { day: DayView }) {
  const [sure, setSure] = useState(false);
  const job = useJob("plan");
  const ai = day.ai;
  return (
    <div>
      <div className="grid g-plan">
        <div>
          <b>From my 11-year data study</b>
          <ul>
            {day.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </div>
        <Card>
          <b>Ask Claude for this plan</b>
          <p className="caption">
            Costs about $0.40–0.90 per plan (it reads all the lessons each time). If the monthly budget is used up, you
            get the free rules plan instead.
          </p>
          <label className="check" style={{ margin: "10px 0" }}>
            <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />
            Yes, spend for one plan
          </label>
          <button
            className="btn primary"
            disabled={!sure || job.running}
            onClick={() => {
              setSure(false);
              job.run({ day: day.made_on });
            }}
          >
            {ai ? "Make a new Claude plan" : "Make the Claude plan"}
          </button>
          <JobNote job={job.job} error={job.error} running="The analyst is reading the chart (about 1–3 minutes)…" />
        </Card>
      </div>

      {!ai ? (
        <Callout kind="info">No Claude plan yet for this day. Tick the box and press the button.</Callout>
      ) : (
        <div className="section">
          {ai.note ? <Callout kind="warn">{ai.note}</Callout> : null}
          <PlanCards plan={ai} />
          {ai.answers ? (
            <div className="section">
              <h3>The 7 operator questions</h3>
              {Object.entries(ai.answers).map(([k, v]) => (
                <Expander key={k} title={k.replace(/_/g, " ").replace(/^./, (x) => x.toUpperCase())}>
                  <p>{v}</p>
                </Expander>
              ))}
            </div>
          ) : null}
          <div className="section">
            <h3>Teacher's explanation</h3>
            <p>{ai.reasoning}</p>
            <Expander title="Key levels">
              <DataTable
                rows={[...ai.key_levels].sort((a, b) => b.price - a.price)}
                columns={[
                  { key: "p", label: "Price", right: true, render: (r) => n0(r.price) },
                  { key: "r", label: "Role", render: (r) => r.role },
                  { key: "n", label: "Note", render: (r) => <span style={{ whiteSpace: "normal" }}>{r.note}</span> },
                ]}
              />
            </Expander>
            <p className="caption">
              Saved in {ai.file} · model {ai.policy}
              {ai.cost_usd ? ` · cost $${ai.cost_usd.toFixed(2)}` : ""}
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
