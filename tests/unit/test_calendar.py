from __future__ import annotations

from datetime import date, timedelta

import pytest

from bna.data import calendar as cal

RULES = cal.load_rules()


def weekdays(start: date, end: date, holidays: set[date] = frozenset()) -> list[date]:  # type: ignore[assignment]
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and d not in holidays:
            out.append(d)
        d += timedelta(days=1)
    return out


def gen(start: date, end: date, holidays: set[date] = frozenset()) -> dict[date, str]:  # type: ignore[assignment]
    td = weekdays(start - timedelta(days=10), end + timedelta(days=10), holidays)
    return {e.day: e.kind for e in cal.generate_expiries(RULES, td, start, end)}


def test_last_weekday() -> None:
    assert cal._last_weekday(2026, 11, 1) == date(2026, 11, 24)  # last Tuesday
    assert cal._last_weekday(2023, 9, 3) == date(2023, 9, 28)  # last Thursday


def test_monthly_only_before_weeklies() -> None:
    g = gen(date(2016, 4, 1), date(2016, 6, 10))
    assert g == {date(2016, 4, 28): "monthly", date(2016, 5, 26): "monthly", date(2016, 6, 2): "weekly",
                 date(2016, 6, 9): "weekly"}  # fmt: skip


def test_sept_2023_switch_to_wednesday_and_no_weekly_in_monthly_week() -> None:
    g = gen(date(2023, 8, 28), date(2023, 10, 31))
    assert g[date(2023, 8, 31)] == "monthly"
    assert [d for d, k in g.items() if k == "weekly"][:3] == [
        date(2023, 9, 6),
        date(2023, 9, 13),
        date(2023, 9, 20),
    ]
    assert g[date(2023, 9, 28)] == "monthly" and date(2023, 9, 27) not in g
    assert date(2023, 10, 25) not in g and g[date(2023, 10, 26)] == "monthly"


def test_monthly_regimes() -> None:
    assert gen(date(2024, 2, 1), date(2024, 2, 29)).get(date(2024, 2, 29)) == "monthly"  # last Thu
    assert gen(date(2024, 3, 1), date(2024, 3, 31)).get(date(2024, 3, 27)) == "monthly"  # last Wed
    assert gen(date(2025, 1, 1), date(2025, 1, 31)) == {date(2025, 1, 30): "monthly"}  # last Thu, no weeklies
    assert gen(date(2025, 8, 1), date(2025, 8, 31)) == {date(2025, 8, 28): "monthly"}
    assert gen(date(2025, 9, 1), date(2025, 9, 30)) == {date(2025, 9, 30): "monthly"}  # last Tue


def test_weeklies_end_13_nov_2024() -> None:
    g = gen(date(2024, 11, 1), date(2024, 12, 31))
    assert max(d for d, k in g.items() if k == "weekly") == date(2024, 11, 13)
    assert (
        g[date(2024, 11, 27)] == "monthly" and g[date(2024, 12, 25)] == "monthly"
    )  # no holidays in this test


def test_holiday_moves_expiry_to_previous_trading_day() -> None:
    hol = {date(2026, 11, 24), date(2027, 1, 26)}
    g = gen(date(2026, 11, 1), date(2027, 1, 31), hol)
    assert g == {date(2026, 11, 23): "monthly", date(2026, 12, 29): "monthly", date(2027, 1, 25): "monthly"}


def test_overlapping_regimes_rejected() -> None:
    a = {"from": "2020-01-01", "to": "2021-01-01", "weekday": "thu", "source": "a"}
    b = {"from": "2020-06-01", "to": None, "weekday": "wed", "source": "b"}
    bad = {"monthly": [a, b], "weekly": []}
    with pytest.raises(ValueError, match="overlap"):
        cal.ExpiryRules.model_validate(bad)


def test_trading_calendar_queries() -> None:
    hol = {date(2026, 11, 10), date(2026, 11, 24)}
    days = weekdays(date(2026, 11, 2), date(2026, 12, 31), hol)
    exp = [
        cal.ExpiryInfo(date(2026, 11, 23), "monthly", "verified"),
        cal.ExpiryInfo(date(2026, 12, 29), "monthly", "future"),
    ]
    tc = cal.TradingCalendar(days, exp, {d: "holiday" for d in hol})
    assert not tc.is_trading_day(date(2026, 11, 10))
    assert tc.next_trading_day(date(2026, 11, 9)) == date(2026, 11, 11)
    assert tc.prev_trading_day(date(2026, 11, 11)) == date(2026, 11, 9)
    assert tc.trading_days_to_expiry(date(2026, 11, 23)) == 0
    assert tc.trading_days_to_expiry(date(2026, 11, 20)) == 1
    assert tc.trading_days_to_expiry(date(2026, 11, 9)) == 9  # 10th is a holiday
    nxt = tc.next_expiry(date(2026, 11, 25))
    assert nxt is not None and nxt.day == date(2026, 12, 29)


def test_future_dates_checked_against_kite() -> None:
    td = weekdays(
        date(2026, 11, 1), date(2027, 2, 28), {date(2026, 11, 24)}
    )  # 2027 holidays not published yet
    exp = cal.generate_expiries(RULES, td, date(2026, 11, 1), date(2027, 2, 28))
    res = [cal.Verification(e, "future") for e in exp]
    cal.check_future(res, {date(2026, 11, 23), date(2026, 12, 29), date(2027, 1, 25)})
    st = {v.expiry.day: v.status for v in res}
    assert st[date(2026, 11, 23)] == "kite_confirmed"
    assert st[date(2027, 1, 26)] == "mismatch"  # Republic Day not yet in the holiday file; Kite says 25 Jan
    assert st[date(2027, 2, 23)] == "future"  # beyond Kite's listed horizon


def test_quarterly_listing_does_not_flag_unlisted_months() -> None:
    td = weekdays(date(2026, 11, 1), date(2027, 6, 30), {date(2026, 11, 24), date(2027, 1, 26)})
    res = [
        cal.Verification(e, "future")
        for e in cal.generate_expiries(RULES, td, date(2026, 11, 1), date(2027, 6, 30))
    ]
    cal.check_future(
        res, {date(2026, 11, 23), date(2026, 12, 29), date(2027, 1, 25), date(2027, 3, 30), date(2027, 6, 29)}
    )
    st = {v.expiry.day: v.status for v in res}
    assert st[date(2027, 2, 23)] == "future" and st[date(2027, 4, 27)] == "future"
    assert st[date(2027, 3, 30)] == "kite_confirmed" and st[date(2027, 6, 29)] == "kite_confirmed"
    assert "mismatch" not in st.values()
