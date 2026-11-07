from datetime import time

import pandas as pd

from bna.agent.schemas import Scenario
from bna.ui import service as sv


def test_expected_range():
    pct, pts = sv.expected_range(13.0, 59_000)
    assert round(pct, 3) == 0.988
    assert round(pts) == 583


def test_scenario_lines_limit_buy():
    sc = Scenario(action="buy", entry_type="limit", entry=59010, stop=58780, target=59460)
    lines = sv.scenario_lines(sc)
    assert lines[0] == "BUY at or below 59,010."
    assert "Risk 230 pts, reward 450 pts (2.0x)." in lines
    assert lines[-1].startswith("No new entry after 13:30")


def test_scenario_lines_opening_range_and_none():
    sc = Scenario(action="sell", entry_type="opening_range", target=58000, or_bars=6, entry_until=time(12, 0))
    lines = sv.scenario_lines(sc)
    assert "first 30 minutes" in lines[0] and "low" in lines[0]
    assert lines[1] == "Stop: the range high."
    assert sv.scenario_lines(Scenario(action="none")) == ["Stand aside (no trade)."]


def _daily(rows):
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"])


def test_data_notes_strong_close_big_day():
    calm = [[100, 101, 99, 100]] * 20
    daily = _daily([*calm, [100, 106, 99, 106]])  # range 7 vs normal 2, close at the high
    notes = " ".join(sv.data_notes(daily, 15.0, next_is_expiry=True))
    assert "big day" in notes
    assert "85%" in notes
    assert "expiry" in notes
    assert "Expected range" in notes


def test_data_notes_inside_nr7_weak_close():
    rows = [[100, 104, 96, 100]] * 8 + [[100, 101, 99, 99.1]]
    notes = " ".join(sv.data_notes(_daily(rows), None, next_is_expiry=False))
    assert "NR7" in notes
    assert "Inside day" in notes and "here down" in notes
    assert "below today's low" in notes
    assert "Expected range" not in notes
