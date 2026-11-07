"""The knowledge pack: the analyst's instructions plus the lessons, as one stable system prompt.

Two packs:
- live:     instructions + Core Rules + Operator Checklist + worked examples + backtest evidence
            + the 13 lesson transcripts
- backtest: instructions + Core Rules + Operator Checklist + transcripts only. The worked
            examples and evidence contain prices and results from late 2026, which would leak
            the future into a backtest of earlier days.
The text is byte-stable (fixed order, no timestamps) so it can be prompt-cached; its hash is
stored with every AI plan.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from bna.config import PROJECT_ROOT

KNOWLEDGE_DIR = PROJECT_ROOT / "knowledge"
Pack = Literal["live", "backtest"]
PARTS: dict[Pack, list[str]] = {
    "live": ["core_rules.md", "operator_checklist.md", "worked_examples.md", "evidence.md"],
    "backtest": ["core_rules.md", "operator_checklist.md"],
}


@dataclass(frozen=True)
class KnowledgePack:
    name: Pack
    text: str
    sha: str

    @property
    def short(self) -> str:
        return self.sha[:12]


def build_pack(name: Pack, directory: Path = KNOWLEDGE_DIR) -> KnowledgePack:
    chunks = [(directory / "analyst_prompt.md").read_text(encoding="utf-8").strip(), "", "# Knowledge"]
    for part in PARTS[name]:
        chunks += [
            "",
            f'<document name="{part}">',
            (directory / part).read_text(encoding="utf-8").strip(),
            "</document>",
        ]
    for t in sorted((directory / "transcripts").glob("*.txt")):
        title = t.stem.replace(" - transcript", "")
        chunks += [
            "",
            f'<lesson_transcript title="{title}">',
            t.read_text(encoding="utf-8").strip(),
            "</lesson_transcript>",
        ]
    text = "\n".join(chunks) + "\n"
    return KnowledgePack(name, text, hashlib.sha256(text.encode()).hexdigest())
