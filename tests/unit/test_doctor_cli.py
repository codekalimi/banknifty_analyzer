from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from bna.cli import app
from bna.config import load_settings
from bna.ops.doctor import Context, Status, run_checks
from bna.secrets import get_store

runner = CliRunner()


def test_doctor_passes_with_missing_later_phase_secrets(with_kite_keys: Path) -> None:
    s = load_settings()
    results = run_checks(Context(settings=s, store=get_store(s)))
    assert not [r for r in results if r.status is Status.FAIL]
    assert any(r.name == "secret telegram_bot_token" and r.status is Status.WARN for r in results)  # phase 5
    assert any(r.name == "kite login" and r.status is Status.WARN for r in results)
    assert (with_kite_keys / "data" / "logs").is_dir()


def test_doctor_cli_exit_code(with_kite_keys: Path) -> None:
    r = runner.invoke(app, ["doctor"])
    assert r.exit_code == 0, r.output
    assert "failed" in r.output


def test_doctor_fails_without_kite_keys(isolated_env: Path) -> None:
    r = runner.invoke(app, ["doctor"])
    assert r.exit_code == 1


def test_doctor_fails_on_bad_config(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BNA_BUDGET__MONTHLY_USD", "-5")
    r = runner.invoke(app, ["doctor"])
    assert r.exit_code == 2


def test_secrets_set_and_list_hide_value(isolated_env: Path) -> None:
    r = runner.invoke(app, ["secrets", "set", "kite_api_key"], input="abcdefgh1234\nabcdefgh1234\n")
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["secrets", "list"])
    assert "abcdefgh1234" not in r.output
    assert "…34" in r.output


def test_version() -> None:
    r = runner.invoke(app, ["--version"])
    assert r.exit_code == 0 and "bna 0.1.0" in r.output
