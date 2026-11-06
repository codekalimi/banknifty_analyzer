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
    return tmp_path
