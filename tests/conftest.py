from __future__ import annotations

from pathlib import Path

import pytest

from bna.config import DEFAULT_CONFIG_FILE


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point data + secrets at a temp dir and use the file secret store (never the real Keychain)."""
    for k in list(__import__("os").environ):
        if k.startswith("BNA_"):
            monkeypatch.delenv(k)
    monkeypatch.setenv("BNA_CONFIG_FILE", str(DEFAULT_CONFIG_FILE))
    monkeypatch.setenv("BNA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BNA_SECRETS_BACKEND", "file")
    monkeypatch.setenv("BNA_SECRETS_DIR", str(tmp_path / "secrets"))
    from bna.data import calendar as cal

    # never read or write the project's real calendar files from tests
    monkeypatch.setattr(cal, "EXPIRIES_FILE", tmp_path / "calendar" / "banknifty_expiries.csv")
    monkeypatch.setattr(cal, "HOLIDAYS_FILE", tmp_path / "calendar" / "nse_holidays.csv")
    return tmp_path


@pytest.fixture
def with_kite_keys(isolated_env: Path) -> Path:
    """isolated_env plus fake Kite API key/secret (required from phase 1)."""
    from bna.secrets import FileStore

    store = FileStore(isolated_env / "secrets")
    store.set("kite_api_key", "testkey12345")
    store.set("kite_api_secret", "testsecret12345")
    store.set("anthropic_api_key", "sk-ant-test-12345")
    return isolated_env
