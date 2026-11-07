"""The knowledge pack: the analyst's instructions plus the lessons, as one stable system prompt.

Packs (lesson source x purpose):
- live / backtest:           lessons from the 13 audio transcripts
- live_book / backtest_book: lessons from the study book (knowledge/study_book.txt, extracted
                             from BANKNIFTY_COMPLETE_STUDY_BOOK.pdf by `bna ai book-extract`)
live = instructions + Core Rules + Operator Checklist + worked examples + backtest evidence + lessons.
backtest = the same without the worked examples and evidence, which contain prices and results
from late 2026 and would leak the future into a backtest of earlier days.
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
Pack = Literal["live", "backtest", "live_book", "backtest_book"]
PACKS: tuple[Pack, ...] = ("live", "backtest", "live_book", "backtest_book")
_LIVE = ["core_rules.md", "operator_checklist.md", "worked_examples.md", "evidence.md"]
_BACKTEST = ["core_rules.md", "operator_checklist.md"]
PARTS: dict[Pack, list[str]] = {
    "live": _LIVE,
    "backtest": _BACKTEST,
    "live_book": _LIVE,
    "backtest_book": _BACKTEST,
}
BOOK_PDF = "BANKNIFTY_COMPLETE_STUDY_BOOK.pdf"
BOOK_TXT = "study_book.txt"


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
    if name.endswith("_book"):
        chunks += [
            "",
            '<study_book title="BankNifty Trading - Complete Study Book (13 lessons)">',
            (directory / BOOK_TXT).read_text(encoding="utf-8").strip(),
            "</study_book>",
        ]
        text = "\n".join(chunks) + "\n"
        return KnowledgePack(name, text, hashlib.sha256(text.encode()).hexdigest())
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


def extract_book(directory: Path = KNOWLEDGE_DIR) -> Path:
    """PDF -> knowledge/study_book.txt (page headers removed). Stored as a file so the pack text
    doesn't change if the PDF library's extraction changes."""
    import re

    from pypdf import PdfReader

    pages = []
    for i, page in enumerate(PdfReader(directory / BOOK_PDF).pages, 1):
        lines = [ln.rstrip() for ln in (page.extract_text() or "").splitlines()]
        lines = [
            ln
            for ln in lines
            if not re.fullmatch(r"\s*(BankNifty Trading . Complete Study Book|Page \d+)\s*", ln)
        ]
        pages.append(f"[page {i}]\n" + "\n".join(lines).strip())
    out = directory / BOOK_TXT
    out.write_text("\n\n".join(pages) + "\n", encoding="utf-8")
    return out
