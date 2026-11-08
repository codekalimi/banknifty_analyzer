from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from bna.data.live_oi import option_strikes
from bna.engine.oi_live_read import agreement, banks, blocks, option_flow, so_far

DAY = date(2026, 11, 6)


def _rows(name, kind, strike, closes, ois, start=datetime(2026, 11, 6, 9, 15)):
    return [
        {
            "name": name, "kind": kind, "expiry": date(2026, 11, 23), "strike": float(strike),
            "ts": start + timedelta(minutes=5 * i), "open": c, "high": c, "low": c, "close": c,
            "volume": 1.0, "oi": o,
        }
        for i, (c, o) in enumerate(zip(closes, ois, strict=True))
    ]  # fmt: skip


def _frame() -> pd.DataFrame:
    prev = datetime(2026, 11, 5, 15, 25)
    rows = _rows("BANKNIFTY", "FUT", 0, [100.0], [1000.0], prev)
    # 6 candles = two 15-minute blocks: up with OI up (long build-up), then up with OI down (short covering)
    rows += _rows(
        "BANKNIFTY",
        "FUT",
        0,
        [100.1, 100.2, 100.3, 100.4, 100.5, 100.6],
        [1005, 1010, 1020, 1015, 1010, 1000],
    )
    rows += _rows("HDFCBANK", "FUT", 0, [50.0], [10.0], prev) + _rows(
        "HDFCBANK", "FUT", 0, [50.5] * 6, [11.0] * 6
    )
    rows += _rows("SBIN", "FUT", 0, [50.0], [10.0], prev) + _rows("SBIN", "FUT", 0, [49.0] * 6, [12.0] * 6)
    rows += _rows("BANKNIFTY", "CE", 101, [5.0], [100.0], prev) + _rows(
        "BANKNIFTY", "CE", 101, [5.0] * 6, [110, 120, 130, 140, 150, 160]
    )
    rows += _rows("BANKNIFTY", "PE", 99, [5.0], [200.0], prev) + _rows(
        "BANKNIFTY", "PE", 99, [5.0] * 6, [200.0] * 6
    )
    return pd.DataFrame(rows)


def test_blocks_build_up():
    b = blocks(_frame(), DAY, 15)
    assert list(b["build_up"]) == ["long_build", "short_cover"]
    assert b["oi_change"].tolist() == [20.0, -20.0]
    assert b["complete"].all()


def test_so_far_from_previous_close():
    sf = so_far(_frame(), DAY)
    assert sf is not None
    assert sf["price_pct"] == pytest.approx(0.6)
    assert sf["oi_change"] == 0.0 and sf["build_up"] == "neutral"


def test_option_flow_window_and_day():
    f = option_flow(_frame(), DAY, 15).set_index("strike")
    assert f.loc[101.0, "call_day"] == 60.0
    assert f.loc[101.0, "call_win"] == 30.0  # 160 now vs 130 fifteen minutes earlier
    assert f.loc[99.0, "put_day"] == 0.0


def test_banks_agreement():
    b = banks(_frame(), DAY, 15)
    assert b.iloc[0]["name"] == "BANKNIFTY"
    assert agreement(b) == (1, 2)  # HDFCBANK up with the index, SBIN down


def test_option_strikes_pick_nearest_expiry_and_window():
    nfo = pd.DataFrame(
        {
            "name": ["BANKNIFTY"] * 8,
            "instrument_type": ["CE", "PE", "CE", "PE", "CE", "PE", "CE", "CE"],
            "expiry": [date(2026, 11, 23)] * 6 + [date(2026, 12, 29), date(2026, 11, 23)],
            "strike": [100, 100, 200, 200, 300, 300, 200, 400],
        }
    )
    o = option_strikes(nfo, DAY, 210, 1)
    assert sorted(o["strike"].unique()) == [200, 300]
    assert (o["expiry"] == date(2026, 11, 23)).all()
