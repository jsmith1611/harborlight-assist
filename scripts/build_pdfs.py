"""Build the PDF policy docs in corpus/ from Markdown sources in docs/pdf_src/.

Usage:  python scripts/build_pdfs.py          # write corpus/*.pdf
        python scripts/build_pdfs.py --check  # fail if a committed PDF is out of date

Supports the Markdown the policy sources use: YAML-style front-matter, headings (h1-h3),
paragraphs with bold/italic/code, single-level bullet and numbered lists, tables and
blockquotes. Front-matter goes into the PDF info dictionary (Title, Subject = doc_id,
Keywords = key=value pairs) and a metadata line under the title. Output is byte-for-byte
reproducible (reportlab invariant mode).
"""

from __future__ import annotations

import html
import io
import sys
from pathlib import Path

from markdown_it import MarkdownIt
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    ListFlowable,
    ListItem,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

rl_config.invariant = 1  # no timestamps or random IDs: identical bytes on every build

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "pdf_src"
OUT = ROOT / "corpus"

base = getSampleStyleSheet()
S = {
    "h1": ParagraphStyle("h1", parent=base["Heading1"], fontSize=18, spaceAfter=6),
    "h2": ParagraphStyle("h2", parent=base["Heading2"], fontSize=14, spaceBefore=12, spaceAfter=4),
    "h3": ParagraphStyle("h3", parent=base["Heading3"], fontSize=11.5, spaceBefore=8, spaceAfter=3),
    "p": ParagraphStyle("p", parent=base["BodyText"], fontSize=10, leading=13.5, spaceAfter=5),
    "meta": ParagraphStyle(
        "meta", parent=base["BodyText"], fontSize=9, textColor=colors.HexColor("#3e4c59")
    ),
    "quote": ParagraphStyle(
        "quote",
        parent=base["BodyText"],
        fontSize=9,
        leading=12,
        leftIndent=10,
        textColor=colors.HexColor("#3e4c59"),
        spaceAfter=8,
    ),
    "cell": ParagraphStyle(
        "cell", parent=base["BodyText"], fontSize=9, leading=11.5, alignment=TA_LEFT
    ),
}


def front_matter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        raise ValueError("missing front-matter")
    _, fm, body = text.split("---", 2)
    meta = {}
    for line in fm.strip().splitlines():
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip().strip('"')
    return meta, body


def inline(tok) -> str:
    """Render a markdown-it inline token as reportlab paragraph markup."""
    out = []
    for c in tok.children or []:
        if c.type == "text":
            out.append(html.escape(c.content, quote=False))
        elif c.type in ("softbreak", "hardbreak"):
            out.append(" " if c.type == "softbreak" else "<br/>")
        elif c.type == "strong_open":
            out.append("<b>")
        elif c.type == "strong_close":
            out.append("</b>")
        elif c.type == "em_open":
            out.append("<i>")
        elif c.type == "em_close":
            out.append("</i>")
        elif c.type == "code_inline":
            out.append(f'<font face="Courier">{html.escape(c.content, quote=False)}</font>')
        else:
            raise ValueError(f"unsupported inline token {c.type}")
    return "".join(out)


def flowables(body: str) -> list:
    tokens = MarkdownIt("commonmark").enable("table").parse(body)
    story: list = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t.type == "heading_open":
            story.append(Paragraph(inline(tokens[i + 1]), S[t.tag]))
            i += 3
        elif t.type == "paragraph_open":
            story.append(Paragraph(inline(tokens[i + 1]), S["p"]))
            i += 3
        elif t.type == "blockquote_open":
            j = i + 1
            parts = []
            while tokens[j].type != "blockquote_close":
                if tokens[j].type == "inline":
                    parts.append(inline(tokens[j]))
                j += 1
            story.append(Paragraph(" ".join(parts), S["quote"]))
            i = j + 1
        elif t.type in ("bullet_list_open", "ordered_list_open"):
            close = t.type.replace("open", "close")
            items, j = [], i + 1
            while tokens[j].type != close:
                if tokens[j].type == "inline":
                    items.append(ListItem(Paragraph(inline(tokens[j]), S["p"]), leftIndent=14))
                elif tokens[j].type in ("bullet_list_open", "ordered_list_open"):
                    raise ValueError("nested lists are not supported")
                j += 1
            kind = (
                {"bulletType": "1"}
                if t.type.startswith("ordered")
                else {"bulletType": "bullet", "start": "•"}
            )
            story.append(ListFlowable(items, leftIndent=14, bulletFontSize=9, **kind))
            i = j + 1
        elif t.type == "table_open":
            rows, row, j = [], [], i + 1
            while tokens[j].type != "table_close":
                tt = tokens[j]
                if tt.type == "inline":
                    row.append(inline(tt))
                elif tt.type == "tr_close":
                    rows.append(row)
                    row = []
                j += 1
            story.append(table(rows))
            story.append(Spacer(1, 6))
            i = j + 1
        elif t.type == "hr":
            story.append(Spacer(1, 8))
            i += 1
        else:
            raise ValueError(f"unsupported block token {t.type}")
    return story


def table(rows: list[list[str]]) -> Table:
    width = LETTER[0] - 2 * inch
    ncols = len(rows[0])
    # width proportional to the longest text in each column, with a floor
    longest = [max(len(r[c]) for r in rows) for c in range(ncols)]
    weights = [max(w, 12) ** 0.7 for w in longest]
    widths = [width * w / sum(weights) for w in weights]
    data = [
        [Paragraph(f"<b>{c}</b>" if r == 0 else c, S["cell"]) for c in row]
        for r, row in enumerate(rows)
    ]
    tbl = Table(data, colWidths=widths, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#9aa5b1")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e4e7eb")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return tbl


def build_one(src: Path) -> bytes:
    text = src.read_text(encoding="utf-8")
    bad = sorted({ch for ch in text if ch.encode("cp1252", "ignore") == b"" and ch not in "\n•"})
    if bad:  # standard PDF fonts only cover WinAnsi; anything else renders as a box
        raise ValueError(f"{src.name}: characters the PDF fonts can't render: {bad}")
    meta, body = front_matter(text)
    title = meta["title"]
    meta_line = (
        f"Document ID {meta['doc_id']} &middot; Version {meta['version']} &middot; "
        f"Effective {meta['effective_date']} &middot; Owner: {meta['owner']}"
    )

    def page_decor(canvas, doc):  # running header and footer (boilerplate for the parser to strip)
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#52606d"))
        canvas.drawString(inch, LETTER[1] - 0.6 * inch, f"Harborlight Analytics | {title}")
        canvas.drawRightString(LETTER[0] - inch, LETTER[1] - 0.6 * inch, meta["doc_id"])
        canvas.drawString(
            inch, 0.6 * inch, "Internal use only. Synthetic document for a course project."
        )
        canvas.drawRightString(LETTER[0] - inch, 0.6 * inch, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=LETTER,
        leftMargin=inch,
        rightMargin=inch,
        topMargin=inch,
        bottomMargin=inch,
        title=title,
        author=meta["owner"],
        subject=meta["doc_id"],
        keywords="; ".join(f"{k}={v}" for k, v in meta.items()),
        creator="scripts/build_pdfs.py",
    )
    story = flowables(body)
    # metadata line goes right after the H1 (first flowable after the synthetic notice)
    h1 = next(k for k, f in enumerate(story) if isinstance(f, Paragraph) and f.style.name == "h1")
    story.insert(h1 + 1, Paragraph(meta_line, S["meta"]))
    story.insert(h1 + 2, Spacer(1, 6))
    doc.build(story, onFirstPage=page_decor, onLaterPages=page_decor)
    return buf.getvalue()


def main() -> int:
    sources = sorted(SRC.glob("*.md"))
    if not sources:
        print(f"No sources in {SRC}")
        return 1
    stale = []
    for src in sources:
        pdf = build_one(src)
        target = OUT / (src.stem + ".pdf")
        if "--check" in sys.argv:
            if not target.exists() or target.read_bytes() != pdf:
                stale.append(target.name)
        else:
            target.write_bytes(pdf)
            print(f"wrote corpus/{target.name} ({len(pdf):,} bytes)")
    if stale:
        print(f"Out of date: {stale}. Run python scripts/build_pdfs.py")
        return 1
    if "--check" in sys.argv:
        print("corpus PDFs are up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
