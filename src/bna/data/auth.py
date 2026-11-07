"""Daily Kite login.

Flow: open the Kite login page -> user logs in -> Kite redirects to our redirect URL with a
one-time `request_token` -> we exchange it (with the API secret) for an `access_token`.
The access token is valid until 06:00 IST the next morning.

`state` is a random value we pass through Kite (`redirect_params`) and check on the way back,
so a stray or forged redirect can't log us in.
"""

from __future__ import annotations

import html
import http.server
import logging
import queue
import secrets as pysecrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from urllib.parse import parse_qs, quote, urlencode, urlparse
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from bna.ops.logsetup import register_secret
from bna.secrets import SecretStore

log = logging.getLogger(__name__)

KITE_LOGIN_URL = "https://kite.zerodha.com/connect/login"
TOKEN_SECRET = "kite_access_token"  # noqa: S105 (the secret's name, not its value)
IST = ZoneInfo("Asia/Kolkata")
EXPIRY_HOUR = 6  # tokens expire at 06:00 IST the next day


class AuthError(RuntimeError):
    pass


class NeedLoginError(AuthError):
    """There is no valid Kite token for today. Run `bna auth login`."""


class TokenRecord(BaseModel):
    access_token: str
    user_id: str
    login_time: datetime  # tz-aware IST

    @property
    def expires_at(self) -> datetime:
        lt = self.login_time.astimezone(IST)
        cutoff = lt.replace(hour=EXPIRY_HOUR, minute=0, second=0, microsecond=0)
        return cutoff if lt < cutoff else cutoff + timedelta(days=1)

    def is_valid(self, now: datetime | None = None) -> bool:
        return (now or datetime.now(IST)) < self.expires_at


def load_token(store: SecretStore) -> TokenRecord | None:
    raw = store.get(TOKEN_SECRET)
    if not raw:
        return None
    try:
        rec = TokenRecord.model_validate_json(raw)
    except ValueError:
        log.warning("stored Kite token is unreadable; ignoring it")
        return None
    register_secret(rec.access_token)
    return rec


def valid_token(store: SecretStore, now: datetime | None = None) -> TokenRecord:
    rec = load_token(store)
    if rec is None:
        raise NeedLoginError("not logged in to Kite today. Run: bna auth login")
    if not rec.is_valid(now):
        raise NeedLoginError(f"Kite login expired at {rec.expires_at:%d %b %H:%M} IST. Run: bna auth login")
    return rec


def save_token(store: SecretStore, rec: TokenRecord) -> None:
    register_secret(rec.access_token)
    store.set(TOKEN_SECRET, rec.model_dump_json())


def new_state() -> str:
    return pysecrets.token_urlsafe(24)


def login_url(api_key: str, state: str) -> str:
    return (
        f"{KITE_LOGIN_URL}?v=3&api_key={quote(api_key)}&redirect_params={quote(urlencode({'state': state}))}"
    )


@dataclass(frozen=True)
class Redirect:
    request_token: str
    state: str | None


def parse_redirect(url_or_token: str) -> Redirect:
    """Accept the full redirected URL (copied from the browser) or a bare request token."""
    text = url_or_token.strip()
    if "request_token=" not in text:
        if not text or any(c in text for c in "/?&= "):
            raise AuthError("paste the full address from the browser after login, or the request_token")
        return Redirect(text, None)
    q = parse_qs(urlparse(text).query)
    if q.get("status", ["success"])[0] != "success":
        raise AuthError(f"Kite login was not successful (status={q.get('status')})")
    token = q.get("request_token", [""])[0]
    if not token:
        raise AuthError("no request_token in the address")
    return Redirect(token, q.get("state", [None])[0])


class SessionMaker(Protocol):
    def generate_session(self, request_token: str, api_secret: str) -> Any: ...


def exchange(
    kite: SessionMaker, api_secret: str, request_token: str, now: datetime | None = None
) -> TokenRecord:
    register_secret(request_token)
    data = kite.generate_session(request_token, api_secret=api_secret)
    if not isinstance(data, dict):
        raise AuthError("unexpected reply from Kite while logging in")
    token = data.get("access_token")
    if not token:
        raise AuthError("Kite did not return an access token")
    return TokenRecord(
        access_token=str(token),
        user_id=str(data.get("user_id", "")),
        login_time=(now or datetime.now(IST)),
    )


_PAGE = """<!doctype html><meta charset="utf-8"><title>banknifty_analyzer</title>
<body style="font-family:system-ui;max-width:32rem;margin:4rem auto;line-height:1.5">
<h2>{title}</h2><p>{body}</p></body>"""


def wait_for_redirect(redirect_url: str, expected_state: str, timeout_s: float = 300) -> Redirect:
    """Run a one-shot local HTTP listener on the redirect URL's host/port and wait for Kite's redirect."""
    u = urlparse(redirect_url)
    if u.hostname not in ("127.0.0.1", "localhost"):
        raise AuthError(f"local listener only works for a 127.0.0.1 redirect URL, not {redirect_url}")
    port = u.port or (443 if u.scheme == "https" else 80)
    path = u.path or "/"
    results: queue.Queue[Redirect | AuthError] = queue.Queue()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != path:
                self._reply(404, "Not found", "")
                return
            try:
                r = parse_redirect(f"http://x{self.path}")
                if r.state != expected_state:
                    raise AuthError("login state did not match (old or foreign login link). Try again.")
            except AuthError as e:
                self._reply(400, "Login failed", str(e))
                results.put(e)
                return
            self._reply(200, "Logged in", "You can close this tab and go back to the terminal.")
            results.put(r)

        def _reply(self, code: int, title: str, body: str) -> None:
            page = _PAGE.format(title=html.escape(title), body=html.escape(body)).encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, format: str, *args: object) -> None:  # keep tokens out of stderr
            pass

    server = http.server.HTTPServer((u.hostname, port), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    thread.start()
    try:
        try:
            got = results.get(timeout=timeout_s)
        except queue.Empty as e:
            raise AuthError(f"no login within {timeout_s:.0f} seconds") from e
    finally:
        server.shutdown()
        server.server_close()
    if isinstance(got, AuthError):
        raise got
    return got


def describe(rec: TokenRecord | None, now: datetime | None = None) -> dict[str, str]:
    if rec is None:
        return {"status": "not logged in"}
    return {
        "status": "valid" if rec.is_valid(now) else "expired",
        "user": rec.user_id,
        "logged_in": f"{rec.login_time.astimezone(IST):%a %d %b %H:%M} IST",
        "expires": f"{rec.expires_at:%a %d %b %H:%M} IST",
    }
