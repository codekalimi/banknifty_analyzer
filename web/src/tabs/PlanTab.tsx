import { useState } from "react";
import { type DayView, useJob } from "../api";
import { PlanCards } from "../components/plan";
import { Callout, DataTable, Expander, JobNote, Panel, Tag } from "../components/ui";
import { n0 } from "../format";

const ROLE_KIND: Record<string, "up" | "down" | "blue" | undefined> = {
  support: "up",
  target: "up",
  resistance: "down",
  operator: "blue",
};

export function PlanTab({ day }: { day: DayView }) {
  const [sure, setSure] = useState(false);
  const job = useJob("plan");
  const ai = day.ai;
  return (
    <div className="stack" style={{ gap: 12 }}>
      <div className="grid g-plan">
        <Panel title="From the 11-year data study">
          <ul style={{ margin: 0 }}>
            {day.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </Panel>
        <Panel title="Ask Claude for this plan" right={<span className="mono small muted">~$0.40–0.90</span>}>
          <p className="muted small" style={{ marginTop: 0 }}>
            It reads all the lessons each time. If the monthly budget is used up, you get the free rules plan instead.
          </p>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <label className="check">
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
          </div>
          <JobNote job={job.job} error={job.error} running="The analyst is reading the chart (about 1–3 minutes)…" />
        </Panel>
      </div>

      {!ai ? (
        <Panel>
          <div className="empty">No Claude plan yet for this day. Tick the box and press the button.</div>
        </Panel>
      ) : (
        <>
          {ai.note ? <Callout kind="warn">{ai.note}</Callout> : null}
          <PlanCards plan={ai} />
          <div className="grid g-plan">
            <div className="stack" style={{ gap: 12 }}>
              <Panel title="Teacher's explanation">
                <p style={{ margin: 0 }}>{ai.reasoning}</p>
              </Panel>
              {ai.answers ? (
                <Panel title="The 7 operator questions" flush>
                  {Object.entries(ai.answers).map(([k, v]) => (
                    <Expander key={k} title={k.replace(/_/g, " ").replace(/^./, (x) => x.toUpperCase())}>
                      <p style={{ margin: 0 }}>{v}</p>
                    </Expander>
                  ))}
                </Panel>
              ) : null}
            </div>
            <Panel title="Key levels" flush>
              <DataTable
                rows={[...ai.key_levels].sort((a, b) => b.price - a.price)}
                columns={[
                  { key: "p", label: "Price", right: true, render: (r) => n0(r.price) },
                  { key: "r", label: "Role", render: (r) => <Tag kind={ROLE_KIND[r.role]}>{r.role.toUpperCase()}</Tag> },
                  { key: "n", label: "Note", render: (r) => <span style={{ whiteSpace: "normal" }}>{r.note}</span> },
                ]}
              />
            </Panel>
          </div>
          <p className="caption mono">
            {ai.file} · {ai.policy}
            {ai.cost_usd ? ` · $${ai.cost_usd.toFixed(2)}` : ""}
          </p>
        </>
      )}
    </div>
  );
}
