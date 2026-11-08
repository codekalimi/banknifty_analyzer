from datetime import date

import pandas as pd
import pytest

from bna.data.oi import OiStore, normalize, weekdays
from bna.engine.oi_read import build_up, max_pain, option_expiry, read_day


def _old() -> pd.DataFrame:
    cols = ["INSTRUMENT", "SYMBOL", "EXPIRY_DT", "STRIKE_PR", "OPTION_TYP", "CLOSE", "OPEN_INT", "CHG_IN_OI"]
    rows = [
        ("FUTIDX", "BANKNIFTY", "28-Jan-2016", 0, "XX", 100, 1000, 50, 104603),
        ("OPTIDX", "BANKNIFTY", "28-Jan-2016", 16000, "PE", 10, 500, 20, 9),
        ("OPTIDX", "BANKNIFTY", "28-Jan-2016", 16500, "CE", 12, 800, -10, 7),
        ("FUTIDX", "NIFTY", "28-Jan-2016", 0, "XX", 1, 1, 1, 1),
    ]
    df = pd.DataFrame(rows, columns=[*cols, "CONTRACTS"])
    for c in ("OPEN", "HIGH", "LOW"):
        df[c] = df["CLOSE"]
    return df


def _new() -> pd.DataFrame:
    cols = [
        "FinInstrmTp",
        "TckrSymb",
        "XpryDt",
        "StrkPric",
        "OptnTp",
        "ClsPric",
        "OpnIntrst",
        "ChngInOpnIntrst",
    ]
    rows = [
        ("IDF", "BANKNIFTY", "2026-11-23", None, None, 58979.4, 2176290, -104610, 44749),
        ("IDO", "BANKNIFTY", "2026-11-23", 60000.0, "CE", 300.0, 727320, 89160, 100),
        ("STO", "HDFCBANK", "2026-11-23", 1000.0, "CE", 1.0, 1, 1, 1),
    ]
    df = pd.DataFrame(rows, columns=[*cols, "TtlTradgVol"])
    for c in ("OpnPric", "HghPric", "LwPric"):
        df[c] = df["ClsPric"]
    df["UndrlygPric"] = 59086.0
    return df


def test_normalize_both_formats():
    old = normalize(_old())
    assert set(old["kind"]) == {"FUT", "CE", "PE"}
    assert len(old) == 3 and old["expiry"].iloc[0] == date(2016, 1, 28)
    assert old.loc[old["kind"] == "PE", "oi"].item() == 500
    new = normalize(_new())
    assert len(new) == 2
    fut = new[new["kind"] == "FUT"].iloc[0]
    assert fut["strike"] == 0 and fut["oi_change"] == -104610 and fut["underlying"] == 59086


def test_build_up_words():
    assert build_up(2.6, -3.9) == "short_cover"
    assert build_up(1.0, 3.0) == "long_build"
    assert build_up(-1.0, 3.0) == "short_build"
    assert build_up(-1.0, -3.0) == "long_unwind"
    assert build_up(0.2, 5.0) == "neutral"


def _day() -> pd.DataFrame:
    e1, e0 = date(2026, 11, 23), date(2026, 11, 9)
    rows = [
        # kind, expiry, strike, oi, oi_change
        ("FUT", e1, 0, 1000, 100),
        ("CE", e1, 10000, 50, 5),
        ("CE", e1, 10200, 400, 300),
        ("CE", e1, 10300, 900, 10),
        ("PE", e1, 10000, 700, 50),
        ("PE", e1, 9900, 300, 200),
        ("PE", e1, 10200, 100, 0),
        ("CE", e0, 10200, 99999, 0),  # expires on the day: must be ignored
    ]
    df = pd.DataFrame(rows, columns=["kind", "expiry", "strike", "oi", "oi_change"])
    for c in ("open", "high", "low", "close", "volume", "underlying"):
        df[c] = 1.0
    return df


def test_read_day_walls_and_expiry():
    df = _day()
    d = date(2026, 11, 9)
    assert option_expiry(df, d) == date(2026, 11, 23)
    r = read_day(df, d, spot=10100.0, prev_close=10000.0)
    assert r is not None
    assert r.call_wall and r.call_wall2 and r.put_wall and r.put_wall2 and r.call_added and r.put_added
    assert r.call_wall.strike == 10300 and r.call_wall2.strike == 10200
    assert r.put_wall.strike == 10000 and r.put_wall2.strike == 9900
    assert r.call_added.strike == 10200 and r.put_added.strike == 9900
    assert r.pcr == pytest.approx(1100 / 1350)
    assert r.fut_oi_pct == pytest.approx(100 / 900 * 100)
    assert r.build_up == "long_build"


def test_max_pain_is_between_heavy_strikes():
    ch = pd.DataFrame({"strike": [90, 100, 110], "call_oi": [0, 10, 100], "put_oi": [100, 10, 0]})
    assert max_pain(ch) == 100


def test_store_roundtrip(tmp_path):
    st = OiStore(tmp_path)
    d = date(2026, 11, 6)
    st.save(d, normalize(_new()))
    st.save(date(2026, 11, 7), None)
    assert st.days() == [d]
    assert st.known(date(2026, 11, 7))
    loaded = st.load(d)
    assert loaded is not None and len(loaded) == 2


def test_weekdays():
    assert weekdays(date(2026, 11, 6), date(2026, 11, 9)) == [date(2026, 11, 6), date(2026, 11, 9)]
