from datetime import date, datetime, timedelta

import pandas as pd

from bna.agent.schemas import Plan, Scenario
from bna.backtest.review import review, summary


def _bars(prices: list[tuple[float, float, float, float]], start: str = "2026-11-09 09:15") -> pd.DataFrame:
    t0 = datetime.fromisoformat(start)
    return pd.DataFrame(
        [
            {"ts": t0 + timedelta(minutes=5 * i), "open": o, "high": h, "low": lo, "close": c}
            for i, (o, h, lo, c) in enumerate(prices)
        ]
    )


def _plan(bias: str = "bullish") -> Plan:
    buy = Scenario(action="buy", entry_type="limit", entry=59000, stop=58800, target=59400)
    return Plan(
        source="ai",
        policy="test",
        made_on=date(2026, 11, 6),
        for_day=date(2026, 11, 9),
        prev_close=59086,
        flat_band=71,
        bias=bias,  # type: ignore[arg-type]
        confidence=0.45,
        scenarios={"gap_up": buy, "flat": buy, "gap_down": buy},
        reasoning="test",
    )


def full_day(path: list[tuple[float, float, float, float]]) -> pd.DataFrame:
    # pad to a full session (75 bars) by repeating the last close
    last = path[-1][3]
    return _bars(path + [(last, last, last, last)] * (75 - len(path)))


def test_review_target_hit_and_bias_right():
    b = full_day([(59080, 59090, 58990, 59010), (59010, 59200, 59000, 59190), (59190, 59450, 59180, 59420)])
    r = review(_plan(), b, slippage=0)
    assert r.complete and r.open_type == "flat" and r.planned_action == "buy"
    assert r.trade.outcome == "target"
    assert r.trade.points == 400
    assert r.bias_right is True
    assert r.target_touched is True


def test_review_stop_bias_wrong_and_in_progress():
    b = _bars([(59080, 59090, 58990, 59000), (59000, 59010, 58700, 58750)])
    r = review(_plan(), b, slippage=0)
    assert not r.complete
    assert r.trade.outcome == "stop"
    assert r.bias_right is False
    assert r.change == 58750 - 59086


def test_neutral_bias_and_summary():
    b = full_day([(59080, 59090, 59050, 59060)])
    r = review(_plan("neutral"), b, slippage=0)
    assert r.bias_right is None and r.trade.outcome == "no_fill"
    df = pd.DataFrame([r.row()])
    k = summary(df)
    assert k["days"] == 1 and k["trades"] == 0 and k["bias_hit"] is None
