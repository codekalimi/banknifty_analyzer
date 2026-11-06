from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from bna.data import auth
from bna.secrets import FileStore
from tests.fakes import FakeKite

IST = ZoneInfo("Asia/Kolkata")


@pytest.mark.parametrize(
    ("login", "expires"),
    [
        (datetime(2026, 11, 9, 8, 0, tzinfo=IST), datetime(2026, 11, 10, 6, 0, tzinfo=IST)),
        (datetime(2026, 11, 9, 23, 30, tzinfo=IST), datetime(2026, 11, 10, 6, 0, tzinfo=IST)),
        (datetime(2026, 11, 10, 2, 0, tzinfo=IST), datetime(2026, 11, 10, 6, 0, tzinfo=IST)),
    ],
)
def test_token_expires_at_6am(login: datetime, expires: datetime) -> None:
    rec = auth.TokenRecord(access_token="x" * 10, user_id="AB1234", login_time=login)
    assert rec.expires_at == expires
    assert rec.is_valid(expires.replace(hour=5, minute=59))
    assert not rec.is_valid(expires)


def test_valid_token_and_need_login(tmp_path: Path) -> None:
    store = FileStore(tmp_path)
    with pytest.raises(auth.NeedLoginError, match="not logged in"):
        auth.valid_token(store)
    login = datetime(2026, 11, 9, 8, 0, tzinfo=IST)
    rec = auth.exchange(FakeKite(), "SECRET", "REQTOKEN123", now=login)
    auth.save_token(store, rec)
    assert auth.valid_token(store, now=login.replace(hour=15)).access_token == "ACCESSTOKEN999"
    with pytest.raises(auth.NeedLoginError, match="expired"):
        auth.valid_token(store, now=datetime(2026, 11, 10, 6, 1, tzinfo=IST))


def test_login_url_carries_state() -> None:
    url = auth.login_url("mykey", "abc123")
    assert url.startswith("https://kite.zerodha.com/connect/login?v=3&api_key=mykey")
    assert "redirect_params=state%3Dabc123" in url


@pytest.mark.parametrize(
    ("text", "token", "state"),
    [
        (
            "http://127.0.0.1:8765/kite/callback?request_token=RT1&action=login&status=success&state=S1",
            "RT1",
            "S1",
        ),
        ("https://x.com/kite/callback?status=success&request_token=RT2", "RT2", None),
        ("RT3abc", "RT3abc", None),
    ],
)
def test_parse_redirect(text: str, token: str, state: str | None) -> None:
    r = auth.parse_redirect(text)
    assert (r.request_token, r.state) == (token, state)


@pytest.mark.parametrize("text", ["", "http://x/cb?status=cancelled&request_token=R", "http://x/cb?a=b c"])
def test_parse_redirect_rejects(text: str) -> None:
    with pytest.raises(auth.AuthError):
        auth.parse_redirect(text)


def _get(url: str) -> int:
    for _ in range(50):
        try:
            with urllib.request.urlopen(url, timeout=2) as r:  # noqa: S310
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
        except OSError:
            time.sleep(0.05)
    raise AssertionError("listener never came up")


def test_local_listener_accepts_matching_state() -> None:
    port = 18765
    redirect = f"http://127.0.0.1:{port}/kite/callback"
    result: dict[str, object] = {}

    def run() -> None:
        result["r"] = auth.wait_for_redirect(redirect, "GOOD", timeout_s=10)

    th = threading.Thread(target=run)
    th.start()
    assert _get(f"{redirect}?request_token=RT9&status=success&state=GOOD") == 200
    th.join(5)
    r = result["r"]
    assert isinstance(r, auth.Redirect) and r.request_token == "RT9"


def test_local_listener_rejects_wrong_state() -> None:
    port = 18766
    redirect = f"http://127.0.0.1:{port}/kite/callback"
    result: dict[str, object] = {}

    def run() -> None:
        try:
            auth.wait_for_redirect(redirect, "GOOD", timeout_s=10)
        except auth.AuthError as e:
            result["e"] = e

    th = threading.Thread(target=run)
    th.start()
    assert _get(f"{redirect}?request_token=RT9&status=success&state=EVIL") == 400
    th.join(5)
    assert "state did not match" in str(result["e"])
