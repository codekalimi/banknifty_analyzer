"""Rule backtest: every directional rule (and a few lesson-based combinations) vs next-day outcomes,
in-sample and out-of-sample, against base rates and a follow-yesterday baseline."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from bna.backtest.outcomes import FLAT_PCT, next_day_outcomes
from bna.backtest.stats import SideStats, evaluate, follow_yesterday, verdict

# Lesson-based combinations: (id, description, rules that must all fire, rule whose side is used)
COMBOS: list[tuple[str, str, list[str], str]] = [
    ("C1", "R18 close at extreme + R52 Nifty confirms", ["R18", "R52"], "R18"),
    ("C2", "R18 close at extreme on Friday/pre-holiday (R27)", ["R18", "R27"], "R18"),
    ("C3", "R11 SL hunt + R18 close at extreme", ["R11", "R18"], "R18"),
    ("C4", "R18 close at extreme, not an expiry day", ["R18"], "R18"),
    ("C5", "R21 still running + R18 close at extreme", ["R21", "R18"], "R18"),
]


@dataclass
class RuleRow:
    rule: str
    name: str
    side: str
    ins: SideStats
    oos: SideStats
    verdict: str


def add_combos(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for cid, _, rules, side_rule in COMBOS:
        fired = pd.Series(True, index=out.index)
        for r in rules:
            fired &= out[f"{r}_fired"]
        if cid == "C4":
            fired &= ~out["expiry"]
        out[f"{cid}_fired"] = fired
        out[f"{cid}_side"] = out[f"{side_rule}_side"].where(fired, 0)
        out[f"{cid}_strength"] = out[f"{side_rule}_strength"].where(fired, 0.0)
    return out


def run(
    signals: pd.DataFrame, daily: pd.DataFrame, split: date, names: dict[str, str]
) -> tuple[list[RuleRow], dict]:
    oc = next_day_outcomes(daily)
    df = add_combos(signals.merge(oc, on="day", how="inner"))
    ins, oos = df[df["day"] < split], df[df["day"] >= split]
    p_in = f"{ins['day'].min()}..{ins['day'].max()}"
    p_out = f"{oos['day'].min()}..{oos['day'].max()}"
    rules = sorted(
        {c[: -len("_side")] for c in df.columns if c.endswith("_side")}, key=lambda r: (r[0], int(r[1:]))
    )
    rows: list[RuleRow] = []
    for r in rules:
        for s in (1, -1):
            if not (df[f"{r}_side"] == s).any():
                continue
            a, b = evaluate(ins, r, s, p_in), evaluate(oos, r, s, p_out)
            rows.append(RuleRow(r, names.get(r, r), a.side, a, b, verdict(a, b)))
    base = {
        "in_sample": [x.to_dict() for x in follow_yesterday(ins, p_in)],
        "out_of_sample": [x.to_dict() for x in follow_yesterday(oos, p_out)],
        "days": {"in_sample": len(ins), "out_of_sample": len(oos)},
        "up_rate": {
            "in_sample": float((ins["cc_pct"] >= FLAT_PCT).mean()),
            "out_of_sample": float((oos["cc_pct"] >= FLAT_PCT).mean()),
        },
    }
    return rows, base


def write_report(rows: list[RuleRow], base: dict, out_dir: Path, rules_version: int, split: date) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    data = {
        "rules_version": rules_version,
        "split": str(split),
        "flat_pct": FLAT_PCT,
        "baselines": base,
        "rows": [
            {
                "rule": r.rule,
                "name": r.name,
                "side": r.side,
                "verdict": r.verdict,
                "in_sample": r.ins.to_dict(),
                "out_of_sample": r.oos.to_dict(),
            }
            for r in rows
        ],
    }
    path = out_dir / f"rules_v{rules_version:03d}_{stamp}.json"
    path.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    return path
