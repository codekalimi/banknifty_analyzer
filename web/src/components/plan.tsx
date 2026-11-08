import type { PlanView } from "../api";
import { BIAS_KIND, BIAS_TEXT } from "../format";
import { Callout, Panel, Tag } from "./ui";

const ACTION_KIND = { buy: "up", sell: "down" } as const;

export function PlanCards({ plan }: { plan: PlanView }) {
  const conf = Math.round(plan.confidence * 100);
  return (
    <div>
      <div className="row" style={{ gap: 14, marginBottom: 10 }}>
        <span className="label-caps">Bias</span>
        <Tag kind={BIAS_KIND[plan.bias]}>{BIAS_TEXT[plan.bias].toUpperCase()}</Tag>
        <span className="label-caps" style={{ marginLeft: 8 }}>
          Confidence
        </span>
        <span className="mono">{conf}%</span>
        <div className="meter" style={{ width: 90 }} aria-hidden>
          <div style={{ width: `${conf}%` }} />
        </div>
        <span className="caption" style={{ margin: 0 }}>
          30–50% is normal; above 70% is rare (R32).
        </span>
      </div>
      <div className="grid g3">
        {plan.scenarios.map((sc) => {
          const k = ACTION_KIND[sc.action as keyof typeof ACTION_KIND];
          return (
            <Panel
              key={sc.type}
              className={`scenario ${k === "up" ? "long" : k === "down" ? "short" : ""}`}
              title={
                <span>
                  <span className="label-caps" style={{ color: "var(--ink)" }}>
                    {sc.label}
                  </span>
                </span>
              }
              right={<Tag kind={k}>{sc.action === "none" ? "NO TRADE" : sc.action.toUpperCase()}</Tag>}
            >
              <div className="muted small mono">If it {sc.band}</div>
              <ul>
                {sc.lines.map((l) => (
                  <li key={l}>{l}</li>
                ))}
              </ul>
              {sc.note ? <Callout kind="info">{sc.note}</Callout> : null}
              {sc.rules.length ? <div className="caption">Rules {sc.rules.join(" · ")}</div> : null}
            </Panel>
          );
        })}
      </div>
      {plan.invalidation ? (
        <Callout kind="warn" title="The plan is wrong if:">
          {plan.invalidation}
        </Callout>
      ) : null}
    </div>
  );
}
