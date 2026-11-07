"""Application settings.

Priority (highest first): explicit arguments > BNA_* environment variables > config/settings.toml.
Nested values use a double underscore, e.g. BNA_BUDGET__MONTHLY_USD=80.
Secrets are NOT settings; see bna.secrets.
"""

from __future__ import annotations

import os
from contextvars import ContextVar
from datetime import date, time
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_FILE = PROJECT_ROOT / "config" / "settings.toml"

_config_file: ContextVar[Path] = ContextVar("bna_config_file", default=DEFAULT_CONFIG_FILE)


class ConfigError(RuntimeError):
    """The configuration file is missing or invalid."""


class _Section(BaseModel):
    model_config = {"extra": "forbid"}


class AppSection(_Section):
    timezone: str = "Asia/Kolkata"

    @field_validator("timezone")
    @classmethod
    def _valid_tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError as e:
            raise ValueError(f"unknown timezone {v!r}") from e
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


class MarketSection(_Section):
    banknifty: str = "NSE:NIFTY BANK"
    nifty: str = "NSE:NIFTY 50"
    vix: str = "NSE:INDIA VIX"
    timeframes: list[Literal["minute", "3minute", "5minute", "15minute", "30minute", "60minute", "day"]] = [
        "5minute",
        "15minute",
        "day",
    ]
    backfill_start: date = date(2015, 1, 1)

    def instruments(self) -> dict[str, str]:
        """Our short symbol name -> Kite "EXCHANGE:TRADINGSYMBOL"."""
        return {"BANKNIFTY": self.banknifty, "NIFTY": self.nifty, "VIX": self.vix}


class ScheduleSection(_Section):
    login_reminder: time = time(8, 0)
    login_second_reminder: time = time(8, 30)
    morning_plan: time = time(8, 45)
    opening_update: time = time(9, 20)
    evening_review: time = time(16, 0)
    weekly_day: Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"] = "sat"
    weekly_time: time = time(10, 0)

    @model_validator(mode="after")
    def _ordered(self) -> ScheduleSection:
        if not (self.login_reminder < self.login_second_reminder < self.morning_plan < self.opening_update):
            raise ValueError(
                "morning times must be in order: login_reminder < second reminder < plan < opening"
            )
        return self


class ModelPrice(_Section):
    """US dollars per million tokens. cache_write is the 5-minute TTL price (1.25x input)."""

    input: float = Field(gt=0)
    output: float = Field(gt=0)
    cache_read: float = Field(gt=0)
    cache_write: float = Field(gt=0)


Effort = Literal["low", "medium", "high", "xhigh", "max"]


class AISection(_Section):
    model_live: str = "claude-opus-5-5"
    model_research: str = "claude-sonnet-5-5"
    effort_live: Effort = "high"
    effort_research: Effort = "medium"
    max_tokens: int = Field(default=16000, ge=1024)
    use_fallbacks: bool = True  # server-side fallback model if the main model declines
    expected_output_tokens: int = Field(default=6000, ge=0)  # for pre-call budget estimates
    prices: dict[str, ModelPrice] = {
        "claude-opus-5-5": ModelPrice(input=4.0, output=20.0, cache_read=0.20, cache_write=5.0),
        "claude-sonnet-5-5": ModelPrice(input=2.0, output=10.0, cache_read=0.20, cache_write=2.5),
    }

    def price(self, model: str) -> ModelPrice:
        """Price for a model. Unknown models (e.g. a fallback) cost the most expensive known rate."""
        if model in self.prices:
            return self.prices[model]
        return max(self.prices.values(), key=lambda x: x.output)


class BudgetSection(_Section):
    monthly_usd: float = Field(default=100, gt=0)
    live_reserved_usd: float = Field(default=40, ge=0)
    alert_thresholds: list[float] = [0.5, 0.8, 1.0]

    @model_validator(mode="after")
    def _consistent(self) -> BudgetSection:
        if self.live_reserved_usd > self.monthly_usd:
            raise ValueError("live_reserved_usd cannot be more than monthly_usd")
        if any(not 0 < t <= 1 for t in self.alert_thresholds):
            raise ValueError("alert_thresholds must be between 0 and 1")
        return self

    @property
    def research_usd(self) -> float:
        return self.monthly_usd - self.live_reserved_usd


class KiteSection(_Section):
    redirect_url: str = "http://127.0.0.1:8765/kite/callback"
    request_interval_s: float = Field(default=0.35, ge=0.0)  # Kite historical API allows ~3 requests/second
    max_retries: int = Field(default=5, ge=0)

    @field_validator("redirect_url")
    @classmethod
    def _valid_url(cls, v: str) -> str:
        u = urlparse(v)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError(f"redirect_url must be an http(s) URL, got {v!r}")
        return v


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BNA_", env_nested_delimiter="__", extra="forbid")

    env: Literal["dev", "prod"] = "dev"
    data_dir: Path = PROJECT_ROOT / "data"
    secrets_backend: Literal["keychain", "file"] = "keychain"
    secrets_dir: Path | None = None

    app: AppSection = AppSection()
    market: MarketSection = MarketSection()
    schedule: ScheduleSection = ScheduleSection()
    ai: AISection = AISection()
    budget: BudgetSection = BudgetSection()
    kite: KiteSection = KiteSection()

    @model_validator(mode="after")
    def _secrets_dir_for_file_backend(self) -> Settings:
        if self.secrets_backend == "file" and self.secrets_dir is None:
            raise ValueError("secrets_backend='file' needs BNA_SECRETS_DIR")
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            TomlConfigSettingsSource(settings_cls, toml_file=_config_file.get()),
        )


def config_file_path() -> Path:
    return Path(os.environ.get("BNA_CONFIG_FILE", DEFAULT_CONFIG_FILE))


def load_settings(config_file: Path | None = None) -> Settings:
    """Load and validate settings. Raises ConfigError with a readable message."""
    path = config_file or config_file_path()
    if not path.is_file():
        raise ConfigError(f"config file not found: {path}")
    token = _config_file.set(path)
    try:
        return Settings()
    except ValueError as e:  # pydantic ValidationError subclasses ValueError
        raise ConfigError(f"invalid config ({path}):\n{e}") from e
    finally:
        _config_file.reset(token)
