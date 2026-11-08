import type { PlanView } from "../api";
import { BIAS_TEXT } from "../format";
import { Callout, Card } from "./ui";

export function PlanCards({ plan }: { plan: PlanView }) {
  return (
    <div>
      <h2 style={{ marginTop: 8 }}>
        {BIAS_TEXT[plan.bias]} · confidence {Math.round(plan.confidence * 100)}%
      </h2>
      <p className="caption">Confidence 30–50% is normal; above 70% is rare. The chart explains maybe 70–80% (R32).</p>
      <div className="grid g3" style={{ marginTop: 12 }}>
        {plan.scenarios.map((sc) => (
          <Card key={sc.type}>
            <h4>{sc.label}</h4>
            <div className="muted small">If it {sc.band}</div>
            <ul>
              {sc.lines.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
            {sc.note ? <Callout kind="info">{sc.note}</Callout> : null}
            {sc.rules.length ? <div className="caption">Rules: {sc.rules.join(", ")}</div> : null}
          </Card>
        ))}
      </div>
      {plan.invalidation ? (
        <Callout kind="warn">
          <b>The plan is wrong if:</b> {plan.invalidation}
        </Callout>
      ) : null}
    </div>
  );
}
