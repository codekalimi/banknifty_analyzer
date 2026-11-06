"""Logging: JSON lines to data/logs/bna.jsonl (rotating) plus readable console output.

Secret values registered with `register_secret` are replaced by *** in every log record.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

_secret_values: set[str] = set()


def register_secret(value: str | None) -> None:
    if value and len(value) >= 4:
        _secret_values.add(value)


def _redact(text: str) -> str:
    for s in _secret_values:
        text = text.replace(s, "***")
    return text


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _redact(record.getMessage())
        record.args = None
        return True


class JsonFormatter(logging.Formatter):
    _std: ClassVar[set[str]] = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message"}

    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        extra = {k: v for k, v in vars(record).items() if k not in self._std}
        if extra:
            out["extra"] = extra
        if record.exc_info:
            out["exc"] = _redact(self.formatException(record.exc_info))
        return json.dumps(out, default=str, ensure_ascii=False)


def setup_logging(log_dir: Path, level: int = logging.INFO, console: bool = True) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)

    fh = logging.handlers.RotatingFileHandler(
        log_dir / "bna.jsonl", maxBytes=10_000_000, backupCount=10, encoding="utf-8"
    )
    fh.setFormatter(JsonFormatter())
    fh.addFilter(RedactFilter())
    root.addHandler(fh)

    if console:
        ch = logging.StreamHandler()
        ch.setLevel(logging.WARNING)
        ch.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        ch.addFilter(RedactFilter())
        root.addHandler(ch)
