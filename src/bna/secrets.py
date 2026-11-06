"""Secret storage.

Dev (Mac): macOS Keychain via `keyring`.
Prod (server): one file per secret in a directory readable only by the app user.
Secret values must never be printed, logged or sent anywhere except the service they belong to.
"""

from __future__ import annotations

import contextlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import keyring
import keyring.errors

from bna.config import Settings

KEYCHAIN_SERVICE = "banknifty_analyzer"


@dataclass(frozen=True)
class SecretSpec:
    name: str
    label: str
    needed_from_phase: int
    managed: bool = False  # written by the app itself (e.g. the daily Kite token), not typed by the user


SECRETS: dict[str, SecretSpec] = {
    s.name: s
    for s in (
        SecretSpec("kite_api_key", "Zerodha Kite Connect API key", 1),
        SecretSpec("kite_api_secret", "Zerodha Kite Connect API secret", 1),
        SecretSpec("kite_access_token", "Today's Kite login (set by `bna auth login`)", 1, managed=True),
        SecretSpec("anthropic_api_key", "Anthropic (Claude) API key", 4),
        SecretSpec("telegram_bot_token", "Telegram bot token", 5),
        SecretSpec("telegram_chat_id", "Your Telegram chat id", 5),
    )
}


class UnknownSecretError(KeyError):
    pass


def _check_name(name: str) -> None:
    if name not in SECRETS:
        raise UnknownSecretError(f"unknown secret {name!r}; known: {', '.join(SECRETS)}")


class SecretStore(Protocol):
    backend: str

    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class KeychainStore:
    backend = "keychain"

    def get(self, name: str) -> str | None:
        _check_name(name)
        return keyring.get_password(KEYCHAIN_SERVICE, name)

    def set(self, name: str, value: str) -> None:
        _check_name(name)
        keyring.set_password(KEYCHAIN_SERVICE, name, value.strip())

    def delete(self, name: str) -> None:
        _check_name(name)
        with contextlib.suppress(keyring.errors.PasswordDeleteError):
            keyring.delete_password(KEYCHAIN_SERVICE, name)


class FileStore:
    """One file per secret. Directory 0700, files 0600."""

    backend = "file"

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _path(self, name: str) -> Path:
        _check_name(name)
        return self.directory / name

    def get(self, name: str) -> str | None:
        p = self._path(name)
        if not p.is_file():
            return None
        value = p.read_text(encoding="utf-8").strip()
        return value or None

    def set(self, name: str, value: str) -> None:
        p = self._path(name)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.directory.chmod(stat.S_IRWXU)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(value.strip())
        p.chmod(0o600)

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)

    def loose_permissions(self) -> list[Path]:
        """Files (or the directory) readable by group/others. Should be empty."""
        bad: list[Path] = []
        if self.directory.exists() and self.directory.stat().st_mode & 0o077:
            bad.append(self.directory)
        if self.directory.is_dir():
            bad += [p for p in self.directory.iterdir() if p.stat().st_mode & 0o077]
        return bad


def get_store(settings: Settings) -> SecretStore:
    if settings.secrets_backend == "file":
        assert settings.secrets_dir is not None  # enforced by Settings validation
        return FileStore(settings.secrets_dir)
    return KeychainStore()


def mask(value: str) -> str:
    """Safe display: never shows more than the last 2 characters."""
    return f"set ({len(value)} chars, …{value[-2:]})" if len(value) >= 8 else "set"
