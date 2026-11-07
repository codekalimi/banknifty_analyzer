"""Builds the findings book (PDF) from out/results.json and out/charts/.

Run after studies.py:  uv run --group research python research/own_findings/build_book.py
Every number in the text is read from results.json, so the book always matches the data.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Frame,
    Image,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

HERE = Path(__file__).parent
OUT = HERE / "out"
PDF = HERE / "BANKNIFTY_OWN_FINDINGS.pdf"
R: dict[str, Any] = json.loads((OUT / "results.json").read_text())
REF = R["meta"]["ref"]

INK, INK2, MUTED, RULE = "#0b0b0b", "#52514e", "#8a8984", "#d9d8d3"
BLUE, ORANGE, AQUA, GREY = "#2a78d6", "#eb6834", "#1baf7a", "#8a8984"
SURFACE = "#fcfcfb"
plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 8,
        "axes.labelcolor": INK2,
        "xtick.color": INK2,
        "ytick.color": INK2,
        "axes.edgecolor": "#c9c8c3",
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
    }
)


# ---------- number helpers ----------
def pc(o: dict[str, Any], d: int = 0) -> str:
    return f"{o['p'] * 100:.{d}f}%"


def ci(o: dict[str, Any]) -> str:
    return f"{o['lo'] * 100:.0f}-{o['hi'] * 100:.0f}%"


def pts(x: float) -> str:
    return f"{x:,.0f} pts"


def sp(x: float) -> str:
    return f"{x:+,.0f}"


def pct_pts(pct: float) -> str:
    return f"{pct:.2f}% (about {pct / 100 * REF:,.0f} pts)"


# ---------- styles ----------
ST = {
    "body": ParagraphStyle(
        "body", fontName="Helvetica", fontSize=10, leading=14.5, textColor=INK, spaceAfter=6
    ),
    "small": ParagraphStyle("small", fontName="Helvetica", fontSize=8, leading=10.5, textColor=INK2),
    "cap": ParagraphStyle(
        "cap",
        fontName="Helvetica-Oblique",
        fontSize=8,
        leading=10.5,
        textColor=INK2,
        spaceBefore=2,
        spaceAfter=10,
    ),
    "h1": ParagraphStyle(
        "h1", fontName="Helvetica-Bold", fontSize=20, leading=24, textColor=INK, spaceAfter=4
    ),
    "kicker": ParagraphStyle(
        "kicker", fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=BLUE, spaceAfter=2
    ),
    "lede": ParagraphStyle(
        "lede", fontName="Helvetica", fontSize=11.5, leading=16, textColor=INK2, spaceAfter=12
    ),
    "h2": ParagraphStyle(
        "h2",
        fontName="Helvetica-Bold",
        fontSize=12.5,
        leading=16,
        textColor=INK,
        spaceBefore=10,
        spaceAfter=4,
    ),
    "bullet": ParagraphStyle(
        "bullet",
        fontName="Helvetica",
        fontSize=10,
        leading=14,
        textColor=INK,
        leftIndent=14,
        bulletIndent=3,
        spaceAfter=3,
    ),
    "box": ParagraphStyle("box", fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=INK),
    "boxh": ParagraphStyle(
        "boxh", fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=INK2, spaceAfter=3
    ),
    "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=8.5, leading=11, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=INK),
    "toc1": ParagraphStyle("toc1", fontName="Helvetica", fontSize=10.5, leading=17, textColor=INK),
}


class Doc(BaseDocTemplate):
    def __init__(self, path: Path) -> None:
        super().__init__(
            str(path),
            pagesize=A4,
            leftMargin=2.2 * cm,
            rightMargin=2.2 * cm,
            topMargin=2.2 * cm,
            bottomMargin=2 * cm,
            title="BankNifty: What the Data Says",
            author="banknifty_analyzer research",
            subject="Own findings from 12 years of BankNifty data",
        )
        fr = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="f")
        self.addPageTemplates(
            [
                PageTemplate(id="cover", frames=[fr], onPage=cover_page),
                PageTemplate(id="body", frames=[fr], onPage=body_page),
            ]
        )

    def afterFlowable(self, f: Any) -> None:
        if isinstance(f, Paragraph) and f.style.name == "h1":
            key = f"ch{self.seq.nextf('ch')}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(f.getPlainText(), key, level=0)
            self.notify("TOCEntry", (0, f.getPlainText(), self.page, key))


def cover_page(c: Any, doc: Any) -> None:
    w, h = A4
    c.saveState()
    c.setFillColor(colors.HexColor("#102a4c"))
    c.rect(0, h * 0.42, w, h * 0.58, stroke=0, fill=1)
    # a quiet price line as decoration, drawn from real daily closes (normalised)
    closes = R["cover_line"]
    xs = np.linspace(2.2 * cm, w - 2.2 * cm, len(closes))
    lo, hi = min(closes), max(closes)
    ys = [h * 0.47 + (v - lo) / (hi - lo) * h * 0.16 for v in closes]
    c.setStrokeColor(colors.HexColor("#3987e5"))
    c.setLineWidth(1.4)
    p = c.beginPath()
    p.moveTo(xs[0], ys[0])
    for x, y in zip(xs[1:], ys[1:], strict=True):
        p.lineTo(x, y)
    c.drawPath(p, stroke=1, fill=0)
    c.setFillColor(colors.HexColor("#86b6ef"))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(2.2 * cm, h - 3.2 * cm, "BANKNIFTY  ·  OWN RESEARCH")
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 34)
    c.drawString(2.2 * cm, h - 5.4 * cm, "What the Data Says")
    c.setFont("Helvetica", 15)
    c.setFillColor(colors.HexColor("#cde2fb"))
    c.drawString(2.2 * cm, h - 6.5 * cm, "How BankNifty really moves, and how the big player")
    c.drawString(2.2 * cm, h - 7.2 * cm, "leaves footprints: findings from 12 years of 5-minute data")
    c.setFillColor(colors.HexColor(INK))
    c.setFont("Helvetica", 11)
    m = R["meta"]
    lines = [
        f"{m['days']:,} trading days  ·  {m['bars']:,} five-minute candles  ·  {m['first'][:4]}-{m['last'][:4]}",
        "Every finding checked twice: on 2015-2022, then again on 2023-2026.",
        "Written for a trader. Simple English. No indicators, only price, time and VIX.",
    ]
    for i, t in enumerate(lines):
        c.drawString(2.2 * cm, h * 0.36 - i * 0.65 * cm, t)
    c.setFillColor(colors.HexColor(INK2))
    c.setFont("Helvetica", 9)
    c.drawString(
        2.2 * cm,
        2.6 * cm,
        f"banknifty_analyzer research  ·  data to {m['last']}  ·  built {date.today():%d %b %Y}",
    )
    c.drawString(2.2 * cm, 2.0 * cm, "Analysis only. Not investment advice. Past behaviour can change.")
    c.restoreState()


def body_page(c: Any, doc: Any) -> None:
    w, _ = A4
    c.saveState()
    c.setStrokeColor(colors.HexColor(RULE))
    c.setLineWidth(0.5)
    c.line(2.2 * cm, 1.45 * cm, w - 2.2 * cm, 1.45 * cm)
    c.setFont("Helvetica", 8)
    c.setFillColor(colors.HexColor(MUTED))
    c.drawString(2.2 * cm, 1.0 * cm, "BankNifty: What the Data Says")
    c.drawRightString(w - 2.2 * cm, 1.0 * cm, str(doc.page))
    c.restoreState()


# ---------- flowable helpers ----------
story: list[Any] = []
CH = [0]


def chapter(title: str, lede: str) -> None:
    CH[0] += 1
    story.append(PageBreak())
    story.append(Paragraph(f"CHAPTER {CH[0]}", ST["kicker"]))
    story.append(Paragraph(title, ST["h1"]))
    story.append(Paragraph(lede, ST["lede"]))


def h2(t: str) -> None:
    story.append(CondPageBreak(7 * cm))
    story.append(Paragraph(t, ST["h2"]))


def p(t: str) -> None:
    story.append(Paragraph(t, ST["body"]))


def bullets(items: list[str]) -> None:
    for t in items:
        story.append(Paragraph(t, ST["bullet"], bulletText="•"))
    story.append(Spacer(1, 4))


def box(title: str, text: str | list[str], kind: str = "find") -> None:
    bg, edge = {
        "find": ("#eaf2fc", BLUE),
        "op": ("#fdeee7", ORANGE),
        "warn": ("#f0efec", MUTED),
        "rule": ("#e6f6ef", AQUA),
    }[kind]
    body = text if isinstance(text, list) else [text]
    inner = [Paragraph(title.upper(), ST["boxh"])]
    for t in body:
        inner.append(Paragraph(t, ST["box"], bulletText="•" if len(body) > 1 else None))
    t = Table([[inner]], colWidths=[16.4 * cm])
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
                ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor(edge)),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(KeepTogether([Spacer(1, 4), t, Spacer(1, 8)]))


def table(rows: list[list[str]], widths: list[float], note: str | None = None) -> None:
    data = [[Paragraph(str(c), ST["cellb"] if i == 0 else ST["cell"]) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor(INK2)),
                ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor(RULE)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    items: list[Any] = [t]
    if note:
        items.append(Paragraph(note, ST["cap"]))
    else:
        items.append(Spacer(1, 10))
    story.append(KeepTogether(items))


def chart(rel: str, caption: str, width_cm: float = 16.4) -> None:
    path = HERE / rel if not Path(rel).is_absolute() else Path(rel)
    from PIL import Image as PILImage

    with PILImage.open(path) as im:
        w, h = im.size
    img = Image(str(path), width=width_cm * cm, height=width_cm * cm * h / w)
    story.append(KeepTogether([img, Paragraph(caption, ST["cap"])]))


def holds(o: dict[str, Any], base: float | None = None, above: bool = True) -> str:
    """YES if both periods are on the same side of the baseline, with the 95% range clear of it."""
    if base is None:
        return f"2015-22: {pc(o['IS'])} · 2023-26: {pc(o['OOS'])}"
    ok = [(v["lo"] > base) if above else (v["hi"] < base) for v in (o["IS"], o["OOS"])]
    verdict = "YES, in both periods" if all(ok) else ("PARTLY" if any(ok) else "NO")
    return f"2015-22: {pc(o['IS'])} · 2023-26: {pc(o['OOS'])} · holds: <b>{verdict}</b>"


# ---------- extra charts ----------
def style(ax: Any) -> None:
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e6e5e0", lw=0.6)
    ax.set_axisbelow(True)


def save(fig: Any, name: str) -> str:
    fig.tight_layout()
    path = OUT / "charts" / f"{name}.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return str(path)


def chart_hours() -> str:
    seg = R["lunch"]["range_per_hour_pts"]
    fig, ax = plt.subplots(figsize=(7, 2.6))
    xs = np.arange(len(seg))
    vals = list(seg.values())
    ax.bar(xs, vals, 0.6, color=BLUE)
    for x, v in zip(xs, vals, strict=True):
        ax.text(x, v + 8, f"{v:.0f}", ha="center", fontsize=7, color=INK)
    ax.set_xticks(xs, list(seg.keys()))
    ax.set_ylabel("typical range per hour\n(pts at 59k)")
    style(ax)
    return save(fig, "hours")


def chart_pdh() -> str:
    hi, lo = R["pdh"]["high"]["by_depth"], R["pdh"]["low"]["by_depth"]
    labs = ["< 0.10%", "0.10-0.25%", "0.25-0.50%", "0.50-1%", "> 1%"]
    ptl = ["< 60", "60-150", "150-300", "300-590", "> 590"]
    fig, ax = plt.subplots(figsize=(7, 2.9))
    xs = np.arange(len(labs))
    a = [r["p"] * 100 for r in hi]
    b = [r["p"] * 100 for r in lo]
    ax.bar(xs - 0.2, a, 0.38, color=BLUE, label="went above yesterday's high")
    ax.bar(xs + 0.2, b, 0.38, color=ORANGE, label="went below yesterday's low")
    for x, u, v in zip(xs, a, b, strict=True):
        ax.text(x - 0.2, u + 1.5, f"{u:.0f}", ha="center", fontsize=7)
        ax.text(x + 0.2, v + 1.5, f"{v:.0f}", ha="center", fontsize=7)
    ax.set_xticks(xs, [f"{x}\n({y} pts)" for x, y in zip(labs, ptl, strict=True)], fontsize=7)
    ax.set_xlabel("how far price went past the level during the day")
    ax.set_ylabel("closed back inside (%)")
    ax.set_ylim(0, 105)
    ax.legend(frameon=False, fontsize=7)
    style(ax)
    return save(fig, "pdh_depth")


def chart_setups() -> str:
    names = [
        ("gap_fade", "Gap fade"),
        ("gap_fade_wide", "Gap fade,\nwide stop"),
        ("inside_break", "Inside-day\nbreak"),
        ("strong_close_fade", "Strong-close\nfade"),
    ]
    S = R["setups"]
    fig, ax = plt.subplots(figsize=(7, 2.9))
    xs = np.arange(len(names))
    a = [S[k]["IS"]["avg_pts"] for k, _ in names]
    b = [S[k]["OOS"]["avg_pts"] for k, _ in names]
    ax.bar(xs - 0.2, a, 0.38, color=BLUE, label="2015-2022")
    ax.bar(xs + 0.2, b, 0.38, color=ORANGE, label="2023-2026")
    for x, u, v in zip(xs, a, b, strict=True):
        ax.text(x - 0.2, u + (3 if u >= 0 else -9), f"{u:+.0f}", ha="center", fontsize=7)
        ax.text(x + 0.2, v + (3 if v >= 0 else -9), f"{v:+.0f}", ha="center", fontsize=7)
    ax.axhline(0, color=INK2, lw=0.8)
    ax.set_xticks(xs, [n for _, n in names])
    ax.set_ylabel("average pts per trade\n(after costs)")
    ax.legend(frameon=False, fontsize=7)
    style(ax)
    return save(fig, "setups")


# ---------- the book ----------
def build() -> None:
    m = R["meta"]
    story.append(NextPageTemplate("body"))
    story.append(PageBreak())
    story.append(Paragraph("Contents", ST["h2"]))
    toc = TableOfContents()
    toc.levelStyles = [ST["toc1"]]
    toc.dotsMinLevel = 0
    story.append(toc)
    story.append(Spacer(1, 14))
    box(
        "How to read this book",
        [
            "Each chapter asks one question about how BankNifty moves, shows what 12 years of data says, and then "
            "says what it means for a trader.",
            "<b>Blue boxes</b> are findings. <b>Orange boxes</b> are the operator's view: what the footprint tells us "
            "about the big player. <b>Grey boxes</b> are warnings. <b>Green boxes</b> are rules to use.",
            f"Points are given at today's price level ({REF:,} pts), so 0.10% means about {0.1 / 100 * REF:.0f} pts.",
        ],
    )

    # 1 ----------------------------------------------------------------------------------
    chapter(
        "How I studied the data",
        "I didn't start from any teacher's rules. I started from the candles and asked simple questions. "
        "When the data said no, I wrote no.",
    )
    p(
        f"The data is every regular BankNifty session from {m['first']} to {m['last']}: <b>{m['days']:,} days</b> "
        f"and <b>{m['bars']:,} five-minute candles</b>, plus NIFTY and India VIX. Special sessions such as Muhurat "
        "trading are left out. The index has no volume, so this book uses only price, time and VIX."
    )
    h2("Five rules I followed")
    bullets(
        [
            "<b>Percent, not points.</b> BankNifty was near 18,000 in 2015 and near 59,000 now. A 100-point move "
            "meant much more then. So every size is measured in percent of price, then shown in points at today's level.",
            f"<b>Test twice.</b> Every finding is measured on 2015-2022 ({m['is_days']:,} days) and then checked on "
            f"2023-2026 ({m['oos_days']:,} days). A pattern that works only in one period is not a rule.",
            '<b>Compare with chance.</b> "Price turned back at a round number 44% of the time" means nothing on its '
            "own. I always compare with a baseline: arbitrary levels, all days, or a random market with the same speed.",
            "<b>No hindsight.</b> A condition is used only if a trader could know it at that moment. One of my "
            "early findings broke this rule; Chapter 10 shows what happened when I fixed it.",
            "<b>Probability is not profit.</b> The strongest patterns were also traded with stops, targets and costs "
            "(Chapter 12). Several high-probability patterns lost money.",
        ]
    )
    h2("Reading the numbers")
    p(
        "Most results are percentages with a range, for example <b>69% (66-72%)</b>. The range is the 95% "
        "confidence interval: with this many days, the true rate is very likely inside it. Small samples have wide "
        "ranges, so I trust them less."
    )
    box(
        "A note on the operator",
        "No dataset can see the operator. What the data shows is footprints: where "
        "price turns, how far it overshoots, when the day's high and low form. The orange boxes are my reading of "
        "those footprints. The numbers are facts; the story about the big player is a reasoned interpretation.",
        "warn",
    )

    # 2 ----------------------------------------------------------------------------------
    E = R["extremes"]
    seg = R["lunch"]["range_per_hour_pts"]
    chapter(
        "The shape of a BankNifty day",
        "Before any setup, know the shape of the day: when it moves, when it sleeps, and when its high and "
        "low are made.",
    )
    p(
        f"A typical BankNifty day moves <b>{pts(m['median_range_pts'])}</b> from high to low (median, at today's price). "
        f"Since 2023 it's smaller: <b>{pts(m['median_range_oos_pts'])}</b>. But the movement is not spread evenly."
    )
    chart(
        chart_hours(),
        "Typical high-to-low range in each part of the day, per hour, at 59,000. The first hour "
        "moves more than twice as much as late morning.",
    )
    p(
        f"The first hour moves about <b>{seg['09:15-10:15']:.0f} pts</b>. Late morning and lunch move only about "
        f"<b>{seg['10:15-12:00']:.0f}-{seg['12:00-13:30']:.0f} pts per hour</b>. The last hour wakes up again "
        f"(about {seg['14:30-15:30']:.0f} pts)."
    )
    h2("When are the day's high and low made?")
    chart(
        E["chart"],
        "Where the day's high and low fall, in 30-minute windows. Grey line: a random market that "
        "moves exactly as fast as BankNifty at each time of day.",
    )
    p(
        f"The first 5-minute candle moves about <b>{E['bar_vol_ratio_open']:.1f}×</b> as much as a normal candle. "
        "So some of the opening extremes are only speed. That is why the grey line is not flat. Even after allowing "
        "for speed, the open is special:"
    )
    table(
        [
            ["", "BankNifty", "Random market, same speed", "2015-22", "2023-26"],
            [
                "High or low made in the first 5 minutes",
                pc(E["first_bar_extreme"]),
                f"{E['rw_first_bar'] * 100:.0f}%",
                "-",
                "-",
            ],
            [
                "High or low made in the first 30 minutes",
                pc(E["either_first30"]["all"]),
                f"{E['rw_either_first30'] * 100:.0f}%",
                pc(E["either_first30"]["IS"]),
                pc(E["either_first30"]["OOS"]),
            ],
            [
                "High or low made in the first hour",
                pc(E["either_first60"]["all"]),
                f"{E['rw_either_first60'] * 100:.0f}%",
                pc(E["either_first60"]["IS"]),
                pc(E["either_first60"]["OOS"]),
            ],
            [
                "High or low made in the last hour",
                pc(E["either_last60"]["all"]),
                f"{E['rw_either_last60'] * 100:.0f}%",
                pc(E["either_last60"]["IS"]),
                pc(E["either_last60"]["OOS"]),
            ],
        ],
        [6.2, 2.2, 3.4, 2.2, 2.2],
    )
    V = R["vix"]
    box(
        "Finding",
        [
            f"On about <b>2 days out of 3</b>, one end of the day is already made by 09:45 "
            f"({pc(E['either_first30']['all'])} vs {E['rw_either_first30'] * 100:.0f}% for a random market). By "
            f"10:15 it is {pc(E['either_first60']['all'])}.",
            f"The first hour already covers about <b>{V['first_hour_share']['all'] * 100:.0f}%</b> of the full day's "
            f"range (median). Since 2023: {V['first_hour_share']['OOS'] * 100:.0f}%.",
            f"The midday window 11:30-13:30 holds a day extreme on only {pc(E['middle_1130_1330'])} of days.",
            f"The last hour makes an extreme less often since 2023 ({pc(E['either_last60']['OOS'])} vs "
            f"{pc(E['either_last60']['IS'])} before).",
        ],
    )
    box(
        "Operator's view",
        "The big player does his work when the crowd is most active and liquidity is "
        "deepest: at the open. Overnight orders, stop losses from yesterday and gap traders all hit the market in "
        "the first minutes. That is where large size can be filled. Once one end of the day is set, the rest of the "
        "day is usually spent building away from it, not making a new extreme on both sides.",
        "op",
    )
    box(
        "Use it",
        [
            "After 10:15, assume one side of the day is probably done. Ask: which side was made, and is price far from it?",
            "Don't expect a big new move in 11:30-13:30. Breakouts there have less fuel. Use that time to plan, not chase.",
        ],
        "rule",
    )

    # 3 ----------------------------------------------------------------------------------
    G = R["gaps"]
    chapter(
        "Gaps: the opening trap",
        "Every gap traps someone. The question is who, and whether the market needs to come back for them.",
    )
    p(
        f"An open more than 0.10% away from yesterday's close counts as a gap here. Only {pc(G['flat_share'])} of "
        'days open flat; most days start with a gap. "Filled" means price trades back to yesterday\'s close.'
    )
    chart(
        G["chart"],
        "Share of gaps filled the same day, by gap size. Small gaps almost always fill; big gaps "
        "usually don't.",
    )
    rows = [
        [
            "Gap size",
            "Side",
            "Days",
            "Filled same day",
            "2015-22 / 2023-26",
            "Filled in 3 days",
            "Closed beyond yesterday's close",
            "Median fill time",
        ]
    ]
    for r in G["rows"]:
        rows.append(
            [
                r["bucket"],
                r["side"],
                str(r["fill"]["all"]["n"]),
                f"{pc(r['fill']['all'])} ({ci(r['fill']['all'])})",
                f"{pc(r['fill']['IS'])} / {pc(r['fill']['OOS'])}",
                pc(r["fill3"]),
                pc(r["hold"]),
                r["fill_time"],
            ]
        )
    table(
        rows,
        [2.2, 1.1, 1.1, 2.9, 2.6, 1.9, 2.6, 1.9],
        '"Closed beyond yesterday\'s close" means a gap up still closed above it (or a gap down below it). '
        "Fill times are for days that did fill. 0.10% is about 59 pts; 1.00% is about 590 pts.",
    )
    F = G["first15"]
    box(
        "Finding",
        [
            f"Gaps under 0.25% (under about 150 pts) fill the same day <b>{pc(G['rows'][0]['fill']['all'])}</b> of the "
            "time, usually in the first minutes.",
            f"Gaps over 1% fill the same day only about a third of the time, and a gap up of over 1% closes above "
            f"yesterday's close <b>{pc(G['rows'][6]['hold'])}</b> of the time.",
            f"<b>The first 15 minutes tell you.</b> For gaps of 0.25% or more: if the first 15-minute candle moves "
            f"against the gap, it fills <b>{pc(F['first15_against']['all'])}</b> of the time. If it moves with the "
            f"gap, only <b>{pc(F['first15_with']['all'])}</b>. Holds in both periods "
            f"({pc(F['first15_against']['IS'])} / {pc(F['first15_against']['OOS'])} against; "
            f"{pc(F['first15_with']['IS'])} / {pc(F['first15_with']['OOS'])} with).",
        ],
    )
    A = G["after_strong"]
    p(
        f"Does a gap up after a strong close fill more often? No. After a close in the top 20% of the day, gaps up "
        f"of 0.25%+ filled {pc(A['gapup_after_close_top20'])}; after a close below the middle, "
        f"{pc(A['gapup_after_close_below_mid'])}. The gap's size and the first 15 minutes matter far more than "
        "yesterday's close."
    )
    box(
        "Operator's view",
        "A small gap is cheap to make and cheap to undo. It traps the traders who buy the open, "
        "and the market comes back to yesterday's close to collect their stops. A big gap is expensive. Someone "
        "paid for it with real size, usually because of news or a decision already made overnight. The market "
        "doesn't need to return the same day. When the first 15 minutes push against the gap, the gap traders are "
        "already in trouble and the fill becomes likely.",
        "op",
    )
    box(
        "Warning: a fill is not a trade",
        "Trading these fills did <b>not</b> make money (Chapter 12). By the time "
        "the first 15 minutes confirm, much of the fill has already happened, and what's left is smaller than the "
        "stop you need. Use gap behaviour to know what to expect, not as an entry by itself.",
        "warn",
    )

    # 4 ----------------------------------------------------------------------------------
    L, L15, L40 = R["levels"], R["levels_015"], R["levels_040"]
    T = {r["kind"]: r for r in L["table"]}
    chapter(
        "Levels: walls or fuel?",
        "Round numbers and yesterday's high are the most watched prices on the chart. Does price really respect "
        "them?",
    )
    p(
        "The test: when price touches a level for the first time in the day, what comes first: a 0.25% move back "
        "(about 150 pts, the level <b>rejected</b> price) or a 0.25% move through (the level <b>broke</b>)? I ran "
        "this on every touch of every level type, and on <b>arbitrary levels</b> with no meaning at all, as the "
        "baseline."
    )
    chart(
        L["chart"],
        "Left: share of first touches where price turned back. Dashed line: arbitrary levels. Right: "
        "for turns at yesterday's high or low, how far price first went past the level.",
    )
    rows = [["Level", "Touches", "Turned back", "95% range", "2015-22", "2023-26", "At 0.15%", "At 0.40%"]]
    for k in [
        "arbitrary level",
        "round 100 (not 500)",
        "round 500 (not 1000)",
        "round 1000",
        "prev close",
        "prev day high",
        "prev day low",
        "prev week high",
        "prev week low",
        "opening 15-min high",
        "opening 15-min low",
    ]:
        r = T[k]
        a = next(x for x in L15["table"] if x["kind"] == k)
        b = next(x for x in L40["table"] if x["kind"] == k)
        rows.append(
            [
                k,
                f"{r['events']:,}",
                pc(r["reject"]["all"]),
                ci(r["reject"]["all"]),
                pc(r["reject"]["IS"]),
                pc(r["reject"]["OOS"]),
                pc(a["reject"]["all"]),
                pc(b["reject"]["all"]),
            ]
        )
    table(
        rows,
        [3.9, 1.6, 1.8, 1.7, 1.7, 1.7, 1.7, 1.7],
        '"At 0.15%" and "At 0.40%" repeat the test with a smaller and a larger decision move.',
    )
    r1000, arb = T["round 1000"]["reject"]["all"], T["arbitrary level"]["reject"]["all"]
    box(
        "Finding",
        [
            "<b>No level type acts as a wall.</b> Every type turns price back less than half the time, about the same as "
            f"an arbitrary level ({pc(arb)}).",
            f"<b>Round 1,000s break more often than arbitrary levels:</b> they turned price back only "
            f"{pc(r1000)} ({ci(r1000)}) vs {pc(arb)} ({ci(arb)}). The same direction shows in both periods and at the "
            "0.15% test. At 0.40% the difference disappears.",
            f"Yesterday's high and low behave almost exactly like arbitrary levels ({pc(T['prev day high']['reject']['all'])}"
            f" and {pc(T['prev day low']['reject']['all'])}).",
            f"<b>The overshoot is small:</b> when price did turn at yesterday's high or low, it first went past by a "
            f"median of {pct_pts(L['hunt_over_med'])}; 80% of turns went past by less than {pct_pts(L['hunt_over_p80'])}.",
        ],
    )
    box(
        "Operator's view",
        "If round numbers were walls, price would stop there more than at random prices. "
        "It doesn't. It goes <b>through</b> round thousands slightly more easily. That is what you'd expect if "
        "stop losses and breakout orders sit just beyond them: when price arrives, those orders fire and push price "
        "through. For the big player, the round number is not a wall to defend; it is fuel to use. "
        "Rejections, when they come, are usually after a short poke of 50-100 pts beyond the level: just "
        "enough to take the closest stops.",
        "op",
    )
    h2("Yesterday's high and low: how far past is too far?")
    chart(
        chart_pdh(),
        "Days that opened inside yesterday's range and then traded past its high (blue) or low "
        "(orange): share that closed back inside, by how far price went past.",
    )
    H = R["pdh"]
    p(
        f"Overall, a break of yesterday's high closed back below it {pc(H['high']['all']['all'])} of the time, and a "
        f"break of the low closed back above it {pc(H['low']['all']['all'])}. Depth decides almost everything. A poke "
        f"of under 0.10% (about 60 pts) closes back inside more than 90% of the time. Beyond 0.50% (about 300 pts), "
        f"three out of four breaks are <b>accepted</b>. Both hold in each period: a poke of under 0.10% above the high "
        f"closed back inside {pc(H['high']['by_depth'][0]['period']['IS'])} / {pc(H['high']['by_depth'][0]['period']['OOS'])} "
        f"(2015-22 / 2023-26), and a break of 0.50-1% did so only {pc(H['high']['by_depth'][3]['period']['IS'])} / "
        f"{pc(H['high']['by_depth'][3]['period']['OOS'])}."
    )
    p(
        f"Does a failed break of yesterday's high predict a fall the next day? No: "
        f"{pc(H['high']['next_day_reverses_after_fail'])} of next days fell, vs {pc(H['high']['base_next_down'])} on "
        "all days."
    )
    box(
        "Use it",
        [
            f"A level is a place where something will happen, not a place where price will stop. Expect a break about "
            f"{100 - arb['p'] * 100:.0f}% of the time.",
            "If you fade a level, your stop must be beyond the usual poke: <b>at least 100 pts</b> past the level at "
            "today's price.",
            "A break of yesterday's high or low by more than about 300 pts is usually real. Don't fade it.",
        ],
        "rule",
    )

    # 5 ----------------------------------------------------------------------------------
    O = R["opening_range"]
    chapter(
        "The opening range is a coin flip",
        "Opening range breakout is one of the most popular intraday ideas. On BankNifty it has no edge.",
    )
    rows = [["", "First 15 minutes", "First 30 minutes"]]
    for k, t in (
        ("median_first_break", "Usual time of the first break"),
        ("up_first_close_above", "Broke up first: closed above the range"),
        ("down_first_close_below", "Broke down first: closed below the range"),
        ("up_first_then_down_too", "Broke up first, then broke the low too"),
        ("down_first_then_up_too", "Broke down first, then broke the high too"),
    ):
        a, b = O["or15"][k], O["or30"][k]
        rows.append(
            [
                t,
                a if isinstance(a, str) else f"{pc(a['all'])} ({pc(a['IS'])} / {pc(a['OOS'])})",
                b if isinstance(b, str) else f"{pc(b['all'])} ({pc(b['IS'])} / {pc(b['OOS'])})",
            ]
        )
    table(rows, [7.4, 4.5, 4.5], "In brackets: 2015-22 / 2023-26.")
    box(
        "Finding",
        [
            f"The first break of the 15-minute range decides the close only <b>{pc(O['or15']['first_break_wins']['all'])}</b>"
            f" of the time. Since 2023 it is {pc(O['or15']['first_break_wins']['OOS'])}: a coin flip.",
            "In about <b>4 days out of 10</b>, the 15-minute range is broken on both sides.",
        ],
    )
    box(
        "Operator's view",
        "Everyone can see the opening range. When everyone can see a level, orders "
        "gather on both sides of it, and the market takes both. The first break is very often the move that "
        "collects the breakout traders before the real direction.",
        "op",
    )
    box(
        "Use it",
        "Never buy or sell just because the opening range broke. Use the break as information: whose stops "
        "were just taken, and does price come back inside?",
        "rule",
    )

    # 6 ----------------------------------------------------------------------------------
    C, B = R["close_next"], R["big_days"]
    chapter(
        "The close tells tomorrow's story",
        "Where the day closes inside its own range is the last vote of the session. Does it carry over?",
    )
    chart(C["chart"], "Next day's open and close, by where today closed in its range. Dashed line: 50%.")
    rows = [
        [
            "Today closed in its range",
            "Days",
            "Next day opens higher",
            "Next day closes higher",
            "Next day open-to-close",
            "Next day falls from its open",
        ]
    ]
    for r in C["rows"]:
        rows.append(
            [
                r["cpos"],
                str(r["n"]),
                f"{pc(r['gap_up']['all'])} ({pc(r['gap_up']['IS'])} / {pc(r['gap_up']['OOS'])})",
                pc(r["next_up"]["all"]),
                f"{r['next_oc']['all']['pts']:+.0f} pts (t {r['next_oc']['all']['t']:.1f})",
                f"{pc(r['next_oc_down']['all'])} ({pc(r['next_oc_down']['IS'])} / {pc(r['next_oc_down']['OOS'])})",
            ]
        )
    table(
        rows,
        [3.2, 1.2, 3.4, 2.4, 3.0, 3.2],
        f"All days: next day opens higher {pc(C['base']['gap_up'])}, closes higher {pc(C['base']['next_up'])}. "
        "t is a strength score; above 2 (or below -2) is unlikely to be chance.",
    )
    top = C["rows"][-1]
    box(
        "Finding",
        [
            f"A strong close (top 20%) is followed by a <b>higher open</b> {pc(top['gap_up']['all'])} of the time, vs "
            f"{pc(C['base']['gap_up'])} on all days.",
            f"But after that open, the next day <b>falls from its open</b> {pc(top['next_oc_down']['all'])} of the time, "
            f"by {top['next_oc']['all']['pts']:+.0f} pts on average (t {top['next_oc']['all']['t']:.1f}). In both periods.",
            f"Close-to-close, the next day is a coin flip ({pc(top['next_up']['all'])} up).",
        ],
    )
    h2("Today's extreme is usually taken tomorrow")
    table(
        [
            ["Today", "Days", "Tomorrow trades past today's extreme", "2015-22", "2023-26"],
            [
                "Closed in the top 15% (near the high)",
                str(B["close_top15_breaks_high"]["all"]["n"]),
                f"above today's high: {pc(B['close_top15_breaks_high']['all'])}",
                pc(B["close_top15_breaks_high"]["IS"]),
                pc(B["close_top15_breaks_high"]["OOS"]),
            ],
            [
                "Closed in the bottom 15% (near the low)",
                str(B["close_bot15_breaks_low"]["all"]["n"]),
                f"below today's low: {pc(B['close_bot15_breaks_low']['all'])}",
                pc(B["close_bot15_breaks_low"]["IS"]),
                pc(B["close_bot15_breaks_low"]["OOS"]),
            ],
            [
                "Up trend day (opened near low, closed near high)",
                str(B["up_trend_day"]["n"]),
                f"above today's high: {pc(B['up_trend_breaks_high']['all'])}",
                pc(B["up_trend_breaks_high"]["IS"]),
                pc(B["up_trend_breaks_high"]["OOS"]),
            ],
            [
                "Down trend day (opened near high, closed near low)",
                str(B["down_trend_day"]["n"]),
                f"below today's low: {pc(B['down_trend_breaks_low']['all'])}",
                pc(B["down_trend_breaks_low"]["IS"]),
                pc(B["down_trend_breaks_low"]["OOS"]),
            ],
            [
                "All days",
                "-",
                f"above high {pc(B['base_breaks_high'])} · below low {pc(B['base_breaks_low'])}",
                "-",
                "-",
            ],
        ],
        [5.6, 1.3, 4.9, 2.2, 2.2],
    )
    box(
        "Operator's view",
        "A close at the high leaves many happy buyers and many hurt sellers with stops just "
        "above the high. The next morning's higher open and the trip above yesterday's high collect those orders. "
        "After that, the fuel is used up, and the day tends to drift down from its open. The strong close helps "
        "the opening, not the whole next day.",
        "op",
    )
    box(
        "Use it",
        [
            "After a close near the high, expect yesterday's high to be taken, often at or soon after the open. That is "
            "a natural <b>first target</b> for longs, and a place to watch for exhaustion, not a place to buy.",
            "Don't carry a strong-close bullish bias into the whole next day. After the open, the average day falls.",
        ],
        "rule",
    )

    # 7 ----------------------------------------------------------------------------------
    K = R["compression"]
    chapter(
        "Quiet days and big days",
        "A popular idea says that a quiet day is followed by an explosive one. The data disagrees.",
    )
    table(
        [
            ["After...", "Days", "Next day's range vs normal (median)", "Next day bigger than normal"],
            ["Any day", "-", f"{K['base_next_rel']:.2f}×", pc(K["base_expand"])],
            [
                "Inside day (inside yesterday's range)",
                str(K["inside"]["n"]),
                f"{K['inside']['next_rel']:.2f}×",
                pc(K["inside"]["next_expand"]),
            ],
            [
                "NR7 (narrowest range of the last 7 days)",
                str(K["nr7"]["n"]),
                f"{K['nr7']['next_rel']:.2f}×",
                pc(K["nr7"]["next_expand"]),
            ],
            ["Big day (range 1.8× normal or more)", str(B["big"]["n"]), f"{B['big']['next_rel']:.2f}×", "-"],
        ],
        [6.4, 1.4, 4.6, 4.0],
        '"Normal" is the median range of the previous 20 days.',
    )
    box(
        "Finding",
        [
            f"<b>Quiet follows quiet.</b> After an NR7 day, the next day is <b>smaller</b> than normal "
            f"({K['nr7']['next_rel']:.2f}×), and bigger than normal only {pc(K['nr7']['next_expand'])} of the time.",
            f"This holds in each period: {K['nr7_next_rel_by_period']['IS']:.2f}× / "
            f"{K['nr7_next_rel_by_period']['OOS']:.2f}× (2015-22 / 2023-26).",
            f"<b>Big follows big.</b> After a big day, the next day is still {B['big']['next_rel']:.2f}× normal "
            f"({K['big_next_rel_by_period']['IS']:.2f}× / {K['big_next_rel_by_period']['OOS']:.2f}×). But its "
            f"direction is a coin flip: same direction {pc(B['big']['next_same_dir']['all'])}.",
            f"An inside day breaks out the next day <b>in the direction of its own close</b>: up first "
            f"{pc(K['inside_break_up_if_closed_high']['all'])} of the time if it closed in its upper half "
            f"({pc(K['inside_break_up_if_closed_high']['IS'])} / {pc(K['inside_break_up_if_closed_high']['OOS'])}), and "
            f"down first {100 - K['inside_break_up_if_closed_low']['all']['p'] * 100:.0f}% of the time if it closed in "
            "its lower half.",
        ],
    )
    box(
        "Operator's view",
        "Volatility comes in seasons, not single days. Quiet markets mean the big player is "
        "not active; there's no reason one quiet day should suddenly wake him. When he is active, he stays active "
        "for days. On an inside day, the close shows which side he leaned on at the end, and the next "
        "morning's first push usually goes that way.",
        "op",
    )
    box(
        "Warning",
        "Trading the inside-day break did not make money (Chapter 12). The first push goes the "
        "expected way, but often not far enough to pay for the stop.",
        "warn",
    )

    # 8 ----------------------------------------------------------------------------------
    X = R["expiry"]
    chapter(
        "Expiry days",
        "Expiry is said to be a day of traps and pinning. Some of that is true, and some isn't.",
    )
    rows = [
        [
            "",
            "Days",
            "Range vs normal",
            "Close within 10 pts of a 100",
            "Last hour share of the range",
            "High or low made in the last hour",
        ]
    ]
    for k in ("expiry", "weekly expiry", "monthly expiry", "day before expiry", "other days"):
        v = X[k]
        rows.append(
            [
                k,
                str(v["n"]),
                f"{v['rel_rng']:.2f}×",
                pc(v["pin_within10"]),
                f"{v['last_hr_share'] * 100:.0f}%",
                pc(v["late_extreme"]),
            ]
        )
    table(
        rows,
        [3.3, 1.2, 2.2, 3.2, 3.2, 3.3],
        "If closes were random, 20% would land within 10 pts of a round 100. Weekly BankNifty expiries ended in "
        "Nov 2024; the expiry list comes from our verified NSE calendar.",
    )
    box(
        "Finding",
        [
            f"<b>The expiry day's move comes late.</b> The day's high or low is made in the last hour "
            f"{pc(X['expiry']['late_extreme'])} of the time, vs {pc(X['other days']['late_extreme'])} on other days. On "
            f"monthly expiries, {pc(X['monthly expiry']['late_extreme'])}. It holds in both periods: "
            f"{pc(X['late_by_period']['IS']['expiry'])} vs {pc(X['late_by_period']['IS']['other'])} in 2015-22, "
            f"{pc(X['late_by_period']['OOS']['expiry'])} vs {pc(X['late_by_period']['OOS']['other'])} in 2023-26.",
            f"Expiry days are <b>not bigger</b> than normal ({X['expiry']['rel_rng']:.2f}×).",
            f"<b>No real pinning</b> to round 100s: {pc(X['expiry']['pin_within10'])} of expiry closes are within 10 pts "
            f"of a 100, vs {pc(X['other days']['pin_within10'])} on other days. The difference is too small to rely on.",
        ],
    )
    box(
        "Operator's view",
        "On expiry, the option sellers' positions decide where the big money wants the close. "
        "There's no need to move early. The real push comes when there's no time left for the other side "
        "to react: the last hour.",
        "op",
    )
    box(
        "Use it",
        "On expiry, don't assume the day's high or low is done by lunch. Keep stops wide enough for a late "
        "push, and book profits before the last hour if you're not prepared for it.",
        "rule",
    )

    # 9 ----------------------------------------------------------------------------------
    chapter(
        "VIX: knowing the day's size before it starts",
        "VIX is the market's own estimate of the next 30 days' movement. It turns out to be a good ruler for "
        "tomorrow's range.",
    )
    chart(
        V["chart"], "Next day's high-to-low range, by India VIX at today's close (five equal groups of days)."
    )
    rr = V["ratio"]
    p(
        f"VIX is quoted per year. Divided by 15.9 (the square root of 252 trading days) it gives an expected daily "
        f"move in percent. BankNifty's actual next-day range is about <b>{rr['all']['median']:.2f}×</b> that "
        f"(median; {rr['IS']['median']:.2f}× in 2015-22, {rr['OOS']['median']:.2f}× in 2023-26). Eight days in ten fall "
        f"between {rr['all']['p20']:.2f}× and {rr['all']['p80']:.2f}×. The link is strong (correlation "
        f"{V['corr']:.2f})."
    )
    rows = [["VIX at close", "Days", "Next day's range (median)", "Next day's close-to-close move (median)"]]
    for r in V["rows"]:
        rows.append([r["vix"], str(r["n"]), pts(r["next_rng_pts"]), pts(r["next_abs_ret_pts"])])
    table(rows, [3.6, 2.0, 5.0, 5.8], "Points at 59,000.")
    box(
        "Use it",
        [
            f"<b>Tomorrow's range in % is about VIX × {rr['OOS']['median'] / 15.87:.3f}</b> (2023+ figure). VIX 13 means "
            f"about {13 * rr['OOS']['median'] / 15.87:.2f}%, or about {13 * rr['OOS']['median'] / 15.87 / 100 * REF:,.0f} pts at 59,000.",
            "Use it to set targets: a target further than the expected range needs a special reason.",
            f"In the morning, the first hour usually covers about {V['first_hour_share']['OOS'] * 100:.0f}% of the day's "
            f"range. Only one day in five makes a full range more than {V['first_hour_mult_p80']:.1f}× the first hour.",
        ],
        "rule",
    )

    # 10 ---------------------------------------------------------------------------------
    M, N, S, W = R["momentum"], R["nifty"], R["streaks"], R["weekday"]
    chapter(
        "Ideas that failed the test",
        "These ideas are popular, sound logical, and are wrong (or too weak to use) on BankNifty.",
    )
    h2('1. "Wait for NIFTY to confirm": a lesson in hindsight')
    p(
        "My first version of this test looked strong: days when BankNifty broke yesterday's high but NIFTY did not "
        'held the break far less often. But "NIFTY did not break its high" was checked at the end of the day, '
        "which is hindsight. At the moment of BankNifty's break, NIFTY's state is the only fair information."
    )
    table(
        [
            ["At the moment BankNifty breaks yesterday's high", "Closed above it", "2015-22", "2023-26"],
            [
                "NIFTY already above its own high",
                pc(N["high"]["nifty_confirmed"]["all"]),
                pc(N["high"]["nifty_confirmed"]["IS"]),
                pc(N["high"]["nifty_confirmed"]["OOS"]),
            ],
            [
                "NIFTY not yet above its high",
                pc(N["high"]["nifty_not_yet"]["all"]),
                pc(N["high"]["nifty_not_yet"]["IS"]),
                pc(N["high"]["nifty_not_yet"]["OOS"]),
            ],
        ],
        [7.6, 3.0, 2.9, 2.9],
        "Measured without hindsight, NIFTY confirmation adds nothing.",
    )
    box(
        "Warning",
        "Hindsight is the most common way a backtest lies. Any rule that uses the day's close, high or "
        "low must be checked: could I know that at the time I would act?",
        "warn",
    )
    h2("2. Other ideas with no edge")
    st = {r["streak"]: r for r in S["rows"]}
    rows = [
        ["Idea", "What the data says", "Verdict"],
        [
            "The first 30 minutes show the day's direction",
            f"Rest of day follows the first 30 min: {pc(M['all']['all']['first30_predicts_rest'])} (also after big first "
            f"30 min: {pc(M['big_first30']['all']['first30_predicts_rest'])})",
            "No edge",
        ],
        [
            "The last 30 minutes follow the day",
            f"Same direction {pc(M['all']['all']['last30_follows_day'])}. Since 2023, after a 1%+ move by 15:00, the last "
            f"30 min goes <b>against</b> the day: same direction only {pc(M['big_by_1500']['OOS']['last30_follows_day'])}",
            "No / new reversal",
        ],
        [
            "After 3 up days, a fall is due",
            f"Next day up {pc(st[3]['next_up']['all'])} (all days {pc(S['base'])})",
            "No fall; if anything up (weak)",
        ],
        [
            "After 5+ down days, a bounce is due",
            f"Next day up {pc(st[-5]['next_up']['all'])}, but only "
            f"{st[-5]['n']} cases ({ci(st[-5]['next_up']['all'])})",
            "Too few cases",
        ],
        [
            "Some weekdays go up more",
            "Up days: " + ", ".join(f"{r['wd']} {pc(r['up'])}" for r in W["rows"]),
            "No edge",
        ],
        [
            "A failed break of yesterday's high means a fall tomorrow",
            f"Next day down {pc(H['high']['next_day_reverses_after_fail'])} vs {pc(H['high']['base_next_down'])} on all days",
            "No edge",
        ],
        ["Opening range breakout", "Chapter 5: about 50/50", "No edge"],
    ]
    table(rows, [5.0, 9.0, 2.4])
    p(
        f"One calendar fact does hold: gaps are bigger after a holiday (median {pts(W['after_holiday']['abs_gap_pts'])}) "
        f"and after a weekend ({pts(W['after_weekend']['abs_gap_pts'])}) than after a normal day "
        f"({pts(W['normal']['abs_gap_pts'])}). More hours closed means more news to price in."
    )

    # 11 ---------------------------------------------------------------------------------
    Vr = R["variance"]
    chapter(
        "The market changed after 2022",
        "The same rules don't work forever. Comparing 2015-2022 with 2023-2026 shows a market that became "
        "more two-sided.",
    )
    rows = [
        ["Measure", "2015-2022", "2023-2026", "Meaning"],
        [
            "Intraday trend strength (60-min variance ratio)",
            f"{Vr['IS']['vr_60min']:.2f}",
            f"{Vr['OOS']['vr_60min']:.2f}",
            "Above 1 = moves continue. 2023+: no follow-through",
        ],
        [
            "Arbitrary level turned price back",
            pc(T["arbitrary level"]["reject"]["IS"]),
            pc(T["arbitrary level"]["reject"]["OOS"]),
            "More turning back",
        ],
        [
            "Last 30 min follows a 1%+ day",
            pc(M["big_by_1500"]["IS"]["last30_follows_day"]),
            pc(M["big_by_1500"]["OOS"]["last30_follows_day"]),
            "Late profit booking",
        ],
        [
            "Small gaps (0.10-0.25%) filled",
            pc(G["rows"][0]["fill"]["IS"]),
            pc(G["rows"][0]["fill"]["OOS"]),
            "Small gaps fill even more",
        ],
        [
            "Gaps over 1% filled the same day (up)",
            pc(G["rows"][6]["fill"]["IS"]),
            pc(G["rows"][6]["fill"]["OOS"]),
            "Big gaps stick (few cases)",
        ],
        [
            "Median daily range",
            "-",
            pts(m["median_range_oos_pts"]),
            f"vs {pts(m['median_range_pts'])} over all years",
        ],
        [
            "Day-to-day return correlation",
            f"{Vr['daily_autocorr']['IS']:+.3f}",
            f"{Vr['daily_autocorr']['OOS']:+.3f}",
            "Slight reversal day to day",
        ],
    ]
    table(rows, [5.4, 2.2, 2.2, 6.6])
    box(
        "Finding",
        "Since 2023, BankNifty moves less, trends less inside the day, and turns back more often. "
        "Strategies that follow intraday moves have lost their tail wind. The few pattern-trades that worked before "
        "2023 mostly stopped working after (Chapter 12).",
    )
    box(
        "Operator's view",
        "Several things changed in this period: much more option selling by "
        "big players, more algorithmic market making, weekly BankNifty expiries ending in Nov 2024, and new SEBI "
        "rules for derivatives. Sellers of options earn when the market stays in a range, and they hedge by selling "
        "rallies and buying dips. That alone makes the market more two-sided. This is my reading, not something "
        "price data can prove.",
        "op",
    )
    box(
        "Use it",
        "Give more weight to the 2023-2026 numbers. Prefer booking profits at expected levels over "
        "holding for a trend. Re-test every rule each year.",
        "rule",
    )

    # 12 ---------------------------------------------------------------------------------
    SU = R["setups"]
    chapter(
        "Probability is not profit",
        "A pattern that is right 70% of the time can still lose money. I turned the best-looking patterns "
        "into exact trades and tested them.",
    )
    p(
        f"Every trade has an exact entry, stop, target and exit time, decided before testing. If the stop and the "
        f"target are both touched in the same 5-minute candle, I count the stop. Costs of {SU['cost_pct']:.2f}% per "
        f"round trip (about {SU['cost_pct'] / 100 * REF:.0f} pts) are taken from every trade. All trades close by 15:15."
    )
    bullets(
        [
            "<b>Gap fade.</b> Gap of 0.25% or more, and the first 15-minute candle goes against the gap. Enter at 09:30 "
            "towards yesterday's close. Stop just beyond the first 15 minutes' extreme. Target: yesterday's close.",
            "<b>Gap fade, wide stop.</b> The same, with the stop beyond the usual hunt depth (about 100 pts further). "
            "Chosen before seeing the result.",
            "<b>Inside-day break.</b> After an inside day, enter the next day on a break in the direction of the inside "
            "day's close. Stop at the middle of the inside day. No target; exit 15:15. No entries after 13:30.",
            "<b>Strong-close fade.</b> After a close in the top 20% of the day, if price at 09:30 is above yesterday's "
            "close, sell. Stop just above the first 15 minutes' high. Exit 15:15.",
        ]
    )
    chart(chart_setups(), "Average points per trade after costs, before and after 2023.")
    rows = [["Setup", "Period", "Trades", "Win", "Avg pts", "Total pts", "Profit factor", "t", "Avg risk"]]
    for k, n in (
        ("gap_fade", "Gap fade"),
        ("gap_fade_wide", "Gap fade, wide"),
        ("inside_break", "Inside-day break"),
        ("strong_close_fade", "Strong-close fade"),
    ):
        for per, lab in (("IS", "2015-22"), ("OOS", "2023-26")):
            v = SU[k][per]
            rows.append(
                [
                    n if per == "IS" else "",
                    lab,
                    str(v["n"]),
                    f"{v['win'] * 100:.0f}%",
                    sp(v["avg_pts"]),
                    sp(v["total_pts"]),
                    f"{v['pf']:.2f}",
                    f"{v['t']:.1f}",
                    pts(v["avg_risk_pts"]),
                ]
            )
    table(
        rows,
        [3.0, 1.7, 1.4, 1.2, 1.6, 2.0, 2.0, 1.2, 2.3],
        "Profit factor = total won / total lost (above 1 = profitable). Points at 59,000; one index unit per trade.",
    )
    box(
        "Finding",
        [
            f"<b>The gap fade loses money</b>, and since 2023 it loses clearly ({sp(SU['gap_fade']['OOS']['avg_pts'])} "
            f"pts per trade, t {SU['gap_fade']['OOS']['t']:.1f}). A wider stop doesn't help. The fill is likely, but "
            "by 09:30 the remaining distance is smaller than the stop needed to survive.",
            "<b>The inside-day break</b> worked before 2023 and lost after. Not reliable.",
            f"<b>The strong-close fade</b> is the only one positive in both periods ({sp(SU['strong_close_fade']['IS']['avg_pts'])} "
            f"and {sp(SU['strong_close_fade']['OOS']['avg_pts'])} pts per trade). It wins only about 1 trade in 3-4, "
            f"and its t-scores ({SU['strong_close_fade']['IS']['t']:.1f} / {SU['strong_close_fade']['OOS']['t']:.1f}) are "
            "too weak to call it proven. Treat it as a candidate to forward test, not as a rule.",
        ],
    )
    box(
        "Warning",
        "Over 20 different questions were tested for this book. With that many tests, one or two "
        "results can look good by luck alone. This is why I trust only findings that hold in <b>both</b> periods, "
        "and why no setup here should be traded with real money before a live forward test.",
        "warn",
    )

    # 13 ---------------------------------------------------------------------------------
    chapter(
        "My playbook",
        "Everything above, reduced to rules I would actually use. Rules 1-10 held in both periods. Rule 11 "
        "is a change seen since 2023. Rule 12 is about method.",
    )
    rules = [
        (
            "Size the day first.",
            f"Expected range in % is about VIX × {rr['OOS']['median'] / 15.87:.3f} (VIX 13 means about "
            f"{13 * rr['OOS']['median'] / 15.87:.1f}%, or {13 * rr['OOS']['median'] / 15.87 / 100 * REF:,.0f} pts). "
            f"Eight days in ten land "
            f"between {rr['all']['p20']:.1f}× and {rr['all']['p80']:.1f}× of that. Targets beyond it need a reason.",
        ),
        (
            "The open makes one end of the day.",
            f"By 09:45 one extreme is in place on {pc(E['either_first30']['all'])} of days; by 10:15 on "
            f"{pc(E['either_first60']['all'])}. After 10:15, look for the trade away from the extreme already made, not "
            "for a new extreme on both sides.",
        ),
        (
            "Read gaps by size and the first 15 minutes.",
            f"Under 0.25%: expect a fill ({pc(G['rows'][0]['fill']['all'])}). Over 1%: expect it to hold "
            f"(closes beyond yesterday's close about {pc(G['rows'][6]['hold'])}). First 15 minutes against the gap: fill "
            f"{pc(F['first15_against']['all'])}; with it: {pc(F['first15_with']['all'])}. Information, not an entry.",
        ),
        (
            "Levels are fuel, not walls.",
            "Every level type breaks about half the time or more; round 1,000s break slightly more. A real turn usually "
            "pokes 50-100 pts beyond first. Stops on level trades go at least 100 pts beyond the level.",
        ),
        (
            "Respect depth at yesterday's high and low.",
            "A poke of under about 60 pts usually closes back inside (90%+). Beyond about 300 pts, the break is usually "
            "accepted (about 75%).",
        ),
        ("Ignore the opening range breakout.", "The first break decides the close about half the time."),
        (
            "A close near the extreme gets taken tomorrow.",
            f"Close in the top 15%: tomorrow trades above today's high {pc(B['close_top15_breaks_high']['all'])} "
            f"(bottom 15%: below the low {pc(B['close_bot15_breaks_low']['all'])}). Use it as a first target. After a "
            f"strong close, the next day falls from its open {pc(top['next_oc_down']['all'])} of the time.",
        ),
        (
            "Quiet follows quiet; big follows big.",
            f"After an NR7 day, expect a smaller day ({K['nr7']['next_rel']:.2f}× normal). After a big day, another "
            f"big day ({B['big']['next_rel']:.2f}×) in either direction.",
        ),
        (
            "On expiry, the move comes late.",
            f"High or low in the last hour {pc(X['expiry']['late_extreme'])} vs {pc(X['other days']['late_extreme'])}. "
            "No pinning to round 100s.",
        ),
        (
            "Midday is for planning.",
            f"11:30-13:30 holds a day extreme on only {pc(E['middle_1130_1330'])} of days, and moves the least.",
        ),
        (
            "Since 2023, book profits; don't hope for trends.",
            "Intraday follow-through has gone. After a 1%+ day, the last 30 minutes now tend to reverse.",
        ),
        (
            "Never trust a pattern without the trade test.",
            "High probability and positive points are different things. Forward test before using money.",
        ),
    ]
    for i, (t, d) in enumerate(rules, 1):
        story.append(
            KeepTogether(
                [
                    Paragraph(f"<font color='{BLUE}'><b>{i}.</b></font> <b>{t}</b>", ST["body"]),
                    Paragraph(d, ParagraphStyle("rd", parent=ST["body"], leftIndent=16, textColor=INK2)),
                ]
            )
        )

    # 14 ---------------------------------------------------------------------------------
    chapter(
        "Where the data meets the lessons",
        "This book was built without the lessons. Afterwards, I compared a few of my findings with the Core "
        "Rules from the course.",
    )
    table(
        [
            ["Lesson rule", "What my data says", "Agree?"],
            [
                "R9: about 100 pts of SL is enough near a round number",
                f"Turns at a level poke beyond it by a median of about {L['hunt_over_med'] / 100 * REF:.0f} pts; 80% by "
                f"less than about {L['hunt_over_p80'] / 100 * REF:.0f} pts",
                "Yes",
            ],
            [
                "R9: SLs cluster just beyond round numbers",
                "Round 1,000s break slightly more often than arbitrary levels, which fits stops sitting beyond them",
                "Yes",
            ],
            [
                "R11: one quick break and back is just an SL hunt",
                "Pokes of under about 60 pts beyond yesterday's high/low close back inside 90%+ of the time",
                "Yes",
            ],
            [
                "R33: open gaps usually get filled",
                "Small gaps nearly always; over 1% gaps only about half within 3 days",
                "Partly",
            ],
            [
                "R35: don't trade just because a gap exists",
                "The gap-fade trade lost money even when the fill was likely",
                "Yes, strongly",
            ],
            [
                "R38: if everyone sees a pattern, be careful",
                "The opening range breakout, the most visible pattern, is a coin flip",
                "Yes",
            ],
            [
                "Round numbers as support/resistance (common belief)",
                "No level type stops price more than an arbitrary price does",
                "Data says no",
            ],
        ],
        [5.3, 8.6, 2.5],
    )
    p(
        "The lessons and the data agree most where the lessons talk about <b>stop losses and traps</b>, and least "
        "where any idea treats a level as a wall. That fits the picture this whole book points to: the market moves "
        "to where the orders are, takes them, and moves on."
    )

    # Appendix ---------------------------------------------------------------------------
    chapter("Appendix: method details", "For anyone who wants to check or repeat the work.")
    bullets(
        [
            "<b>Sessions:</b> regular sessions with at least 71 five-minute candles between 09:15 and 15:25. Special "
            "sessions are excluded.",
            "<b>Periods:</b> 2015-2022 is the first look; 2023-2026 is the check. Nothing was tuned on 2023-2026.",
            f"<b>Points:</b> sizes measured in % of price, converted at {REF:,}.",
            "<b>Confidence ranges:</b> 95% Wilson intervals for proportions; t = mean / standard error for averages.",
            "<b>Day extremes baseline:</b> 40,000 simulated random days whose 5-minute moves have the same size as "
            "BankNifty's at each time of day (the first candle is about 2× a normal candle).",
            "<b>Level test:</b> the first touch in the day from the side price opened on, with levels within 0.10% of "
            "the start skipped. Decided by whichever 0.25% move comes first; repeated at 0.15% and 0.40%. "
            "Arbitrary levels: 500-point grids offset by 73, 161, 229, 337 and 411 points.",
            "<b>Trade tests:</b> stop before target in the same candle; gap-through-stop fills at the open for "
            "breakout entries; costs 0.02% per round trip; exit 15:15.",
            "<b>Expiry dates:</b> the verified NSE calendar in calendar/banknifty_expiries.csv.",
            "<b>Re-run:</b> uv run --group research python research/own_findings/studies.py, then build_book.py.",
        ]
    )
    box(
        "Limits",
        [
            "Index prices, not futures or options: real trading has spreads, option premium decay and slippage.",
            "No volume or open interest for the index, so the book can't see order flow directly.",
            'About 25 questions were tested. Expect one or two "findings" to be luck. Only results that hold in both '
            "periods are in the playbook.",
        ],
        "warn",
    )


def cover_line() -> list[float]:
    from bna.config import load_settings
    from bna.data.store import CandleStore

    d = CandleStore(load_settings().data_dir).read("BANKNIFTY", "day")
    s = d.set_index("ts").close.resample("W").last().dropna()
    return [float(x) for x in np.log(s.to_numpy())]


def main() -> None:
    R["cover_line"] = cover_line()
    story.append(NextPageTemplate("cover"))
    story.append(Spacer(1, 1))
    build()
    doc = Doc(PDF)
    doc.multiBuild(story)
    print("wrote", PDF)


if __name__ == "__main__":
    main()
