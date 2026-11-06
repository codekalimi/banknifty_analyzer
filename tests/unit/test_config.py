from __future__ import annotations

from datetime import time
from pathlib import Path

import pytest

from bna.config import ConfigError, load_settings


def test_default_config_loads(isolated_env: Path) -> None:
    s = load_settings()
    assert s.app.timezone == "Asia/Kolkata"
    assert s.schedule.morning_plan == time(8, 45)
    assert s.budget.monthly_usd == 100
    assert s.budget.research_usd == 60
    assert s.data_dir == isolated_env / "data"


def test_env_overrides_toml(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BNA_BUDGET__MONTHLY_USD", "80")
    assert load_settings().budget.monthly_usd == 80


def test_missing_file(isolated_env: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_settings(isolated_env / "nope.toml")


@pytest.mark.parametrize(
    ("toml", "msg"),
    [
        ("[budget]\nmonthly_usd = 50\nlive_reserved_usd = 60\n", "live_reserved_usd"),
        ('[app]\ntimezone = "Mars/Base"\n', "unknown timezone"),
        ('[schedule]\nmorning_plan = "07:00"\n', "in order"),
        ("[budegt]\nmonthly_usd = 1\n", "budegt"),  # typo in a section name must fail, not be ignored
    ],
)
def test_invalid_config(isolated_env: Path, toml: str, msg: str) -> None:
    f = isolated_env / "bad.toml"
    f.write_text(toml, encoding="utf-8")
    with pytest.raises(ConfigError, match=msg):
        load_settings(f)


def test_file_backend_needs_dir(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BNA_SECRETS_DIR")
    with pytest.raises(ConfigError, match="BNA_SECRETS_DIR"):
        load_settings()
