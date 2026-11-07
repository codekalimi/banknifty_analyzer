"""The AI analyst: facts + lessons -> a plan in the teacher's style, checked by code.

One call (structured output). If the plan breaks the code checks, the problems are sent back
once for a fix. If it still fails, the model declines, or the budget would be exceeded, the
rules-only plan is used instead and the result says so. Every call is costed and recorded.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import anthropic

from bna.agent import ai_schema
from bna.agent.knowledge import KnowledgePack, Pack, build_pack
from bna.agent.payload import Payload, build_payload
from bna.agent.rules_only import make_plan
from bna.agent.schemas import Plan
from bna.config import Settings
from bna.data.calendar import TradingCalendar
from bna.engine.facts import Facts
from bna.engine.params import Params
from bna.ops import budget
from bna.ops.logsetup import register_secret

log = logging.getLogger(__name__)
FALLBACK_BETA = "server-side-fallback-2026-07-01"
PACK_TOKENS_EST = 75_000  # used only for the pre-call budget estimate


@dataclass
class AnalystResult:
    plan: Plan
    used_ai: bool
    answers: ai_schema.AIAnswers | None = None
    attempts: int = 0
    problems: list[str] = field(default_factory=list)
    model: str = ""
    pack: str = ""
    pack_sha: str = ""
    cost_usd: float = 0.0
    calls: list[dict[str, Any]] = field(default_factory=list)
    note: str = ""


def make_client(settings: Settings) -> anthropic.Anthropic:
    from bna.secrets import get_store

    key = get_store(settings).get("anthropic_api_key")
    if not key:
        raise RuntimeError("Anthropic API key not set. Run: bna secrets set anthropic_api_key")
    register_secret(key)
    return anthropic.Anthropic(api_key=key, max_retries=3, timeout=600)


def _usage(resp: Any) -> tuple[int, int, int, int]:
    u = resp.usage
    return (
        u.input_tokens or 0,
        u.output_tokens or 0,
        u.cache_read_input_tokens or 0,
        u.cache_creation_input_tokens or 0,
    )


def analyze(
    f: Facts,
    p: Params,
    cal: TradingCalendar,
    settings: Settings,
    client: anthropic.Anthropic,
    ledger: budget.Ledger,
    purpose: budget.Purpose = "live",
    pack_name: Pack = "live",
    factor: float = 1.0,
    cache: bool = False,
    pack: KnowledgePack | None = None,
) -> AnalystResult:
    ai = settings.ai
    model = ai.model_live if purpose == "live" else ai.model_research
    effort = ai.effort_live if purpose == "live" else ai.effort_research
    kp = pack or build_pack(pack_name)
    pl: Payload = build_payload(f, p, cal, factor)
    res = AnalystResult(plan=make_plan(f, p), used_ai=False, model=model, pack=kp.name, pack_sha=kp.short)

    price = ai.price(model)
    est = (
        PACK_TOKENS_EST * (price.cache_read if cache else price.input)
        + 8_000 * price.input
        + ai.expected_output_tokens * price.output
    ) / 1e6
    try:
        budget.check(settings, ledger, purpose, est)
    except budget.BudgetExceededError as e:
        res.note = f"AI skipped: {e}. Rules-only plan used."
        log.warning(res.note)
        return res

    system: list[dict[str, Any]] = [{"type": "text", "text": kp.text}]
    if cache:
        system[0]["cache_control"] = {"type": "ephemeral"}
    messages: list[dict[str, Any]] = [{"role": "user", "content": pl.text}]
    extra: dict[str, Any] = {}
    if ai.use_fallbacks:
        extra = {"betas": [FALLBACK_BETA], "fallbacks": "default"}

    for attempt in (1, 2):
        res.attempts = attempt
        try:
            resp = client.beta.messages.parse(
                model=model,
                max_tokens=ai.max_tokens,
                system=system,  # type: ignore[arg-type]
                messages=messages,  # type: ignore[arg-type]
                output_format=ai_schema.AIPlanOut,
                output_config={"effort": effort},
                thinking={"type": "adaptive"},
                **extra,
            )
        except anthropic.APIError as e:
            res.note = f"AI call failed ({type(e).__name__}: {e}). Rules-only plan used."
            log.error(res.note)
            return res
        inp, out, cr, cw = _usage(resp)
        used_model = resp.model or model
        cost = budget.cost_usd(ai.price(used_model), inp, out, cr, cw)
        res.cost_usd += cost
        req_id = getattr(resp, "_request_id", None)
        ledger.record(
            purpose, used_model, inp, out, cr, cw, cost, req_id, note=f"plan {f.as_of} attempt {attempt}"
        )
        res.calls.append(
            {
                "model": used_model,
                "input": inp,
                "output": out,
                "cache_read": cr,
                "cache_write": cw,
                "cost_usd": round(cost, 4),
                "request_id": req_id,
                "stop_reason": resp.stop_reason,
            }
        )
        res.model = used_model
        if resp.stop_reason == "refusal":
            res.note = "The model declined this request. Rules-only plan used."
            return res
        parsed = resp.parsed_output
        if parsed is None:
            res.note = f"No valid plan returned (stop_reason={resp.stop_reason}). Rules-only plan used."
            return res
        problems = ai_schema.check(parsed, pl)
        if not problems:
            try:
                res.plan = ai_schema.to_plan(parsed, f, pl, used_model)
            except ValueError as e:
                problems = [f"plan is inconsistent: {e}"]
            else:
                res.used_ai, res.answers, res.problems = True, parsed.answers, []
                return res
        res.problems = problems
        messages = [
            *messages,
            {"role": "assistant", "content": resp.content},
            {
                "role": "user",
                "content": "Your plan broke these checks:\n- "
                + "\n- ".join(problems)
                + "\nFix them and return the complete plan again.",
            },
        ]
    res.note = "AI plan failed the checks twice. Rules-only plan used."
    return res
