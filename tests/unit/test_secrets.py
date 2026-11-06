from __future__ import annotations

import logging
from pathlib import Path

import pytest

from bna.ops.logsetup import register_secret, setup_logging
from bna.secrets import FileStore, UnknownSecretError, mask


def test_file_store_roundtrip_and_permissions(tmp_path: Path) -> None:
    store = FileStore(tmp_path / "s")
    assert store.get("kite_api_key") is None
    store.set("kite_api_key", "  abcdefgh1234 \n")
    assert store.get("kite_api_key") == "abcdefgh1234"
    assert (tmp_path / "s" / "kite_api_key").stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "s").stat().st_mode & 0o777 == 0o700
    assert store.loose_permissions() == []
    store.delete("kite_api_key")
    assert store.get("kite_api_key") is None


def test_loose_permissions_detected(tmp_path: Path) -> None:
    store = FileStore(tmp_path / "s")
    store.set("kite_api_key", "abcdefgh1234")
    (tmp_path / "s" / "kite_api_key").chmod(0o644)
    assert store.loose_permissions() == [tmp_path / "s" / "kite_api_key"]


def test_unknown_name_rejected(tmp_path: Path) -> None:
    with pytest.raises(UnknownSecretError):
        FileStore(tmp_path).set("kite_api_kye", "x")


def test_mask_never_reveals_value() -> None:
    assert mask("abcdefgh1234") == "set (12 chars, …34)"
    assert mask("short") == "set"


def test_secrets_redacted_in_logs(tmp_path: Path) -> None:
    setup_logging(tmp_path, console=False)
    register_secret("SUPERSECRET123")
    logging.getLogger("t").info("token is %s", "SUPERSECRET123")
    for h in logging.getLogger().handlers:
        h.flush()
    text = (tmp_path / "bna.jsonl").read_text(encoding="utf-8")
    assert "SUPERSECRET123" not in text
    assert "token is ***" in text
