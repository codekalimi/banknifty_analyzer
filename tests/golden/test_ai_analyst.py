"""AI analyst plumbing with a fake Claude client (no network, no cost)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bna.agent import ai_schema
from bna.agent.analyst import analyze
from bna.agent.knowledge import build_pack
from bna.agent.payload import build_payload
from bna.config import load_settings
from bna.engine.facts import Facts
from bna.engine.params import load_params
from bna.ops.budget import Ledger, cost_usd
from tests.golden.test_worked_examples import cache, facts, tc  # noqa: F401  (pytest fixtures)

NOV6 = date(2026, 11, 6)


def good_plan(entry: float = 59000, stop: float = 58880, target: float = 59400) -> ai_schema.AIPlanOut:
    none = ai_schema.AIScenario(
        action="none",
        entry_type="limit",
        entry=None,
        stop=None,
        target=None,
        or_bars=None,
        entry_until="13:30",
        note="stand aside",
        rules=["R50"],
    )
    flat = ai_schema.AIScenario(
        action="buy",
        entry_type="limit",
        entry=entry,
        stop=stop,
        target=target,
        or_bars=None,
        entry_until="13:30",
        note="buy the dip",
        rules=["R11"],
    )
    return ai_schema.AIPlanOut(
        answers=ai_schema.AIAnswers(
            who_entered_last="b",
            where_are_the_stops="s",
            operator="o",
            close_and_booking="c",
            breakout_status="r",
            special_day="d",
            crowd_expectation="e",
        ),
        bias="bullish",
        confidence=0.45,
        key_levels=[],
        gap_up=none,
        flat=flat,
        gap_down=none,
        invalidation="close below 57,600",
        rules_used=["R14"],
        reasoning="why",
    )


class FakeMessages:
    def __init__(self, outputs: list[Any], stop_reason: str = "end_turn") -> None:
        self.outputs, self.stop_reason, self.calls = list(outputs), stop_reason, []

    def parse(self, **kw: Any) -> Any:
        self.calls.append(kw)
        out = self.outputs.pop(0)
        usage = SimpleNamespace(
            input_tokens=6000,
            output_tokens=3000,
            cache_read_input_tokens=80000,
            cache_creation_input_tokens=0,
        )
        return SimpleNamespace(
            usage=usage,
            model=kw["model"],
            stop_reason=self.stop_reason,
            parsed_output=out,
            content=[{"type": "text", "text": "{}"}],
            _request_id="req_test",
        )


def fake_client(outputs: list[Any], stop_reason: str = "end_turn") -> Any:
    return SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages(outputs, stop_reason)))


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("BNA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BNA_SECRETS_BACKEND", "file")
    monkeypatch.setenv("BNA_SECRETS_DIR", str(tmp_path / "s"))
    return load_settings(), Ledger(tmp_path / "journal.sqlite")


def test_payload_uses_relative_days_and_scales(facts: dict[date, Facts], tc) -> None:  # noqa: F811
    f = facts[NOV6]
    pl = build_payload(f, load_params(), tc)
    assert "2026" not in pl.text and "06 Nov" not in pl.text  # no calendar dates leak
    assert '"today_weekday": "Fri"' in pl.text and "D-1" in pl.text
    assert any(abs(c.price - 59000) < 1 for c in pl.candidates)
    scaled = build_payload(f, load_params(), tc, factor=0.9)
    assert any(abs(c.price - 59000 * 0.9) < 1 for c in scaled.candidates)
    assert "59086" not in scaled.text.replace(",", "")


def test_checks_catch_bad_prices(facts: dict[date, Facts], tc) -> None:  # noqa: F811
    pl = build_payload(facts[NOV6], load_params(), tc)
    assert ai_schema.check(good_plan(), pl) == []
    bad = ai_schema.check(good_plan(entry=59237, stop=59200, target=59250), pl)
    assert any("not within" in x for x in bad) and any("risk" in x for x in bad)


def test_scaled_plan_converts_back(facts: dict[date, Facts], tc) -> None:  # noqa: F811
    f = facts[NOV6]
    pl = build_payload(f, load_params(), tc, factor=0.9)
    out = good_plan(entry=59000 * 0.9, stop=58880 * 0.9, target=59400 * 0.9)
    plan = ai_schema.to_plan(out, f, pl, "m")
    assert plan.scenarios["flat"].entry == pytest.approx(59000, abs=0.2)
    assert plan.prev_close == 59086.0


def test_analyst_success_records_cost(facts: dict[date, Facts], tc, env) -> None:  # noqa: F811
    s, led = env
    client = fake_client([good_plan()])
    r = analyze(
        facts[NOV6],
        load_params(),
        tc,
        s,
        client,
        led,
        purpose="research",
        pack=build_pack("backtest"),
        cache=True,
    )
    assert r.used_ai and r.attempts == 1 and r.plan.source == "ai"
    call = client.beta.messages.calls[0]
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert call["output_config"] == {"effort": s.ai.effort_research}
    expected = cost_usd(s.ai.price(s.ai.model_research), 6000, 3000, 80000, 0)
    assert r.cost_usd == pytest.approx(expected) and led.month_spend("research") == pytest.approx(expected)


def test_analyst_retries_then_falls_back(facts: dict[date, Facts], tc, env) -> None:  # noqa: F811
    s, led = env
    bad = good_plan(entry=59237, stop=59200, target=59250)
    r = analyze(
        facts[NOV6], load_params(), tc, s, fake_client([bad, good_plan()]), led, pack=build_pack("backtest")
    )
    assert r.used_ai and r.attempts == 2  # fixed on the second try
    r2 = analyze(facts[NOV6], load_params(), tc, s, fake_client([bad, bad]), led, pack=build_pack("backtest"))
    assert not r2.used_ai and r2.plan.source == "rules_only" and "twice" in r2.note


def test_refusal_and_budget(facts: dict[date, Facts], tc, env, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    s, led = env
    r = analyze(
        facts[NOV6], load_params(), tc, s, fake_client([None], "refusal"), led, pack=build_pack("backtest")
    )
    assert not r.used_ai and "declined" in r.note
    led.record("research", "x", 0, 0, 0, 0, s.budget.research_usd, None)  # research pool used up
    client = fake_client([good_plan()])
    r2 = analyze(
        facts[NOV6], load_params(), tc, s, client, led, purpose="research", pack=build_pack("backtest")
    )
    assert not r2.used_ai and "budget" in r2.note and client.beta.messages.calls == []  # no call made
    r3 = analyze(
        facts[NOV6],
        load_params(),
        tc,
        s,
        fake_client([good_plan()]),
        led,
        purpose="live",
        pack=build_pack("backtest"),
    )
    assert r3.used_ai  # live still has its reserve


def test_packs_are_stable_and_backtest_pack_has_no_future() -> None:
    a, b = build_pack("backtest"), build_pack("backtest")
    assert a.sha == b.sha
    assert "59,086" not in a.text and "worked_examples.md" not in a.text and "evidence.md" not in a.text
    live = build_pack("live")
    assert "worked_examples.md" in live.text and live.sha != a.sha
