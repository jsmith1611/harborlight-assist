"""Parsers: turn Markdown, HTML and PDF policy files into the same Document shape.

Every parser works in two stages:

1. Read the format and produce a flat list of *blocks*, in reading order:
       ("heading", level, text)   e.g. ("heading", 2, "Accrual")
       ("text", text)             a paragraph, a list, a table or an FAQ entry, as plain text
2. Hand the blocks to `build_document`, which is shared by all formats. It drops the title
   block (everything before the first H2: the H1, the synthetic-data notice and the metadata
   line) and groups the remaining blocks into Sections with heading paths.

So the only format-specific work is stage 1: finding headings and plain text, and dropping
boilerplate (front-matter, page chrome, running headers and footers).
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from bs4 import BeautifulSoup, Tag
from markdown_it import MarkdownIt
from pypdf import PdfReader

from rag.models import Document, Section

REPO_ROOT = Path(__file__).resolve().parent.parent
METADATA_FIELDS = ("doc_id", "title", "version", "effective_date", "owner", "category")

Block = tuple  # ("heading", level, text) | ("text", text)


# --- Shared helpers ------------------------------------------------------------------------
def clean(text: str) -> str:
    """Normalize whitespace: non-breaking spaces to spaces, collapse runs of spaces,
    strip each line and drop empty lines. Keeps line breaks (they separate list items)."""
    text = text.replace("\xa0", " ").replace("\x7f", "-").replace("•", "-")
    lines = (re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def table_to_text(header: list[str], rows: list[list[str]]) -> str:
    """Linearize a table so each row reads as a self-contained sentence-like line.

    | Destination   | Nightly limit |
    | Within the US | $250 a night  |
    becomes  "Destination: Within the US; Nightly limit: $250 a night"

    Each row then makes sense on its own after chunking, which a grid of cells does not.
    A blank header cell (row labels) just keeps the cell text.
    """
    lines = []
    for row in rows:
        parts = [f"{h}: {c}" if h else c for h, c in zip(header, row, strict=False) if c]
        lines.append("; ".join(parts))
    return "\n".join(lines)


def build_document(meta: dict[str, str], blocks: list[Block], path: Path, fmt: str) -> Document:
    """Stage 2, shared by every format: blocks -> Sections with heading paths."""
    missing = [f for f in METADATA_FIELDS if not meta.get(f)]
    if missing:
        raise ValueError(f"{path.name}: missing metadata {missing}")

    sections: list[Section] = []
    path_stack: list[str] = []  # current heading path, e.g. ["Accrual", "Interns"]
    buffer: list[str] = []
    seen_h2 = False

    def flush() -> None:
        text = clean("\n".join(buffer))
        if text and path_stack:
            sections.append(Section(tuple(path_stack), text))
        buffer.clear()

    for block in blocks:
        if block[0] == "heading":
            _, level, text = block
            if level == 1:
                continue  # the document title, stored as metadata
            seen_h2 = seen_h2 or level == 2
            flush()
            # H2 starts a new path; H3 goes under the current H2
            del path_stack[level - 2 :]
            path_stack.append(clean(text))
        elif seen_h2:
            buffer.append(block[1])
        # text before the first H2 is the title block (notice, metadata line): dropped
    flush()

    try:
        source = path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        source = path.as_posix()
    return Document(
        doc_id=meta["doc_id"],
        title=meta["title"],
        version=meta["version"],
        effective_date=meta["effective_date"],
        owner=meta["owner"],
        category=meta["category"],
        source_file=source,
        source_format=fmt,
        sections=sections,
    )


# --- Markdown ------------------------------------------------------------------------------
_md = MarkdownIt("commonmark").enable("table")


def _md_inline(token) -> str:
    """Plain text of an inline token: keep the words, drop **bold**/_italic_ markers."""
    out = []
    for child in token.children or []:
        if child.type in ("text", "code_inline"):
            out.append(child.content)
        elif child.type == "softbreak":
            out.append(" ")
        elif child.type == "hardbreak":
            out.append("\n")
    return "".join(out)


def _front_matter(text: str) -> tuple[dict[str, str], str]:
    """Split '---\\nkey: value\\n---' front-matter from the body."""
    if not text.startswith("---"):
        return {}, text
    _, fm, body = text.split("---", 2)
    meta = {}
    for line in fm.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip().strip('"')
    return meta, body


def parse_markdown(path: Path) -> Document:
    meta, body = _front_matter(path.read_text(encoding="utf-8"))
    tokens = _md.parse(body)
    blocks: list[Block] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.type == "heading_open":
            blocks.append(("heading", int(tok.tag[1]), _md_inline(tokens[i + 1])))
            i += 3
        elif tok.type == "paragraph_open":
            blocks.append(("text", _md_inline(tokens[i + 1])))
            i += 3
        elif tok.type in ("bullet_list_open", "ordered_list_open", "blockquote_open"):
            # a whole list (or quote) becomes one text block, one line per item
            close, depth, j, lines, n = tok.type.replace("_open", "_close"), 1, i + 1, [], 0
            while depth:
                t = tokens[j]
                depth += (t.type == tok.type) - (t.type == close)
                if t.type == "list_item_open":
                    n += 1
                if t.type == "inline":
                    prefix = {"bullet_list_open": "- ", "ordered_list_open": f"{n}. "}.get(
                        tok.type, ""
                    )
                    lines.append(prefix + _md_inline(t))
                j += 1
            blocks.append(("text", "\n".join(lines)))
            i = j
        elif tok.type == "table_open":
            header, rows, row, j = [], [], [], i + 1
            while tokens[j].type != "table_close":
                t = tokens[j]
                if t.type == "inline":
                    row.append(_md_inline(t))
                elif t.type == "tr_close":
                    if header:
                        rows.append(row)
                    else:
                        header = row
                    row = []
                j += 1
            blocks.append(("text", table_to_text(header, rows)))
            i = j + 1
        else:
            i += 1  # hr, html comments, etc.
    return build_document(meta, blocks, path, "markdown")


# --- HTML ----------------------------------------------------------------------------------
BOILERPLATE_TAGS = ["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]


def _html_text(el: Tag) -> str:
    return el.get_text(" ", strip=True)


def _html_blocks(el: Tag, blocks: list[Block]) -> None:
    """Walk the content element's children in order and emit blocks."""
    for child in el.find_all(recursive=False):
        name = child.name
        if name in ("h1", "h2", "h3"):
            blocks.append(("heading", int(name[1]), _html_text(child)))
        elif name == "p":
            blocks.append(("text", _html_text(child)))
        elif name in ("ul", "ol"):
            items = child.find_all("li", recursive=False)
            prefix = (lambda k: f"{k}. ") if name == "ol" else (lambda k: "- ")
            blocks.append(
                ("text", "\n".join(prefix(k) + _html_text(li) for k, li in enumerate(items, 1)))
            )
        elif name == "table":
            header = [_html_text(th) for th in child.find("tr").find_all(["th", "td"])]
            rows = [
                [_html_text(td) for td in tr.find_all(["th", "td"])]
                for tr in child.find_all("tr")[1:]
            ]
            blocks.append(("text", table_to_text(header, rows)))
        elif name == "dl":  # FAQ: each question + answer pair becomes one block
            question = ""
            for item in child.find_all(["dt", "dd"], recursive=False):
                if item.name == "dt":
                    question = _html_text(item)
                else:
                    blocks.append(("text", f"{question} {_html_text(item)}"))
        elif name in ("div", "section"):
            _html_blocks(child, blocks)  # layout wrappers: look inside


def parse_html(path: Path) -> Document:
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    meta = {
        m["name"]: m["content"]
        for m in soup.find_all("meta", attrs={"name": True, "content": True})
    }
    # Keep only the main content. <article> if there is one, else <main>, else <body>.
    # Site chrome (navigation, header, footer, sidebars, scripts, cookie banner) is dropped.
    for tag in soup(BOILERPLATE_TAGS):
        tag.decompose()
    content = soup.find("article") or soup.find("main") or soup.body
    blocks: list[Block] = []
    _html_blocks(content, blocks)
    return build_document(meta, blocks, path, "html")


# --- PDF -----------------------------------------------------------------------------------
def _join_run(previous: str, text: str, step: str) -> str:
    """Append a PDF text run to the text so far.

    step is "same" (same line: a bullet and its item, or the next table cell), "wrap" (the next
    visual line of the same paragraph) or "new" (a new paragraph, list item or table row).
    On the same line or a wrap, add a space unless there is one already or the run starts with
    punctuation ("anything" + ". Submit")."""
    if step == "new":
        return previous + "\n" + text
    if previous.endswith((" ", "\n")) or text.startswith((" ", ".", ",", ";", ":", ")")):
        return previous + text
    return previous + " " + text


# A run that starts a list item: a bullet glyph, or a number like "1." / "12."
_LIST_MARKER = re.compile(r"^\s*(?:[•\-–]|\d+\.)(?:\s|$)")


def _line_spacing(runs: list[tuple[float, float, str]], body: float) -> float:
    """The most common drop between consecutive body-text lines: the distance from one
    wrapped line to the next inside a paragraph (paragraph breaks add extra space)."""
    drops = Counter()
    for (s1, y1, _), (s2, y2, _) in zip(runs, runs[1:], strict=False):
        if s1 == s2 == body and y1 - y2 > 3:
            drops[round(y1 - y2, 1)] += 1
    return drops.most_common(1)[0][0] if drops else 0.0


def parse_pdf(path: Path) -> Document:
    """PDFs have no headings, only text drawn at different sizes. We infer structure from that:

    - the most common font size (by characters) is body text
    - text clearly larger than body text is a heading; the largest size is H1, the next H2,
      then H3
    - text clearly smaller than body text (under 85% of it) is page chrome, such as running
      headers, footers and page numbers, and is dropped
    - a PDF has no paragraphs either, only lines placed on the page. A line exactly one
      line-spacing below the previous one continues the same paragraph (the text wrapped), so
      it is joined with a space. A bigger gap, a list marker or a new page starts a new line.
      Without this, each visual line would be a separate "line", and the chunker, which
      never cuts inside a line, could cut mid-sentence.

    Limitation: table cells come out as separate runs of text, so PDF tables lose their
    row/column structure (Markdown and HTML tables keep it).
    """
    reader = PdfReader(path)
    meta = dict(
        kv.split("=", 1) for kv in (reader.metadata.get("/Keywords") or "").split("; ") if "=" in kv
    )

    runs: list[tuple[float, float, str]] = []  # (font size, y position, text) in reading order

    def visit(text, cm, tm, font_dict, font_size):  # called by pypdf for every text run
        # The position on the page is the text matrix (tm) moved by the current transform (cm).
        # Generators like reportlab place table cells and bullets by changing cm, so tm alone
        # would put every cell of a table on the "same line".
        if text.strip():
            y = cm[5] + tm[5] * cm[3]
            # pypdf ends a wrapped line's run with "\n"; whether it is really a new line is
            # decided below from the positions, so the run's own line break is dropped here.
            runs.append((round(font_size * tm[0], 1), round(y, 1), text.rstrip("\n")))

    for page in reader.pages:
        page.extract_text(visitor_text=visit)

    chars = Counter()
    for size, _, text in runs:
        chars[size] += len(text)
    body = chars.most_common(1)[0][0]
    heading_sizes = sorted((s for s in chars if s > body * 1.05), reverse=True)[:3]
    level_of = {size: level for level, size in enumerate(heading_sizes, start=1)}

    spacing = _line_spacing(runs, body)

    blocks: list[Block] = []
    last_y = None
    for size, y, text in runs:
        if size < body * 0.85:
            continue  # running header/footer, page number
        if size in level_of:
            level = level_of[size]
            if blocks and blocks[-1][0] == "heading" and blocks[-1][1] == level:
                blocks[-1] = ("heading", level, blocks[-1][2] + " " + text)  # wrapped heading
            else:
                blocks.append(("heading", level, text))
        elif blocks and blocks[-1][0] == "text":
            drop = 0.0 if last_y is None else last_y - y  # moving down the page is positive
            if abs(drop) <= 3:  # a bullet glyph sits slightly off its item's baseline
                step = "same"
            elif 3 < drop <= spacing * 1.2 and not _LIST_MARKER.match(text):
                step = "wrap"
            else:  # paragraph gap, list item, table row, or the top of the next page
                step = "new"
            blocks[-1] = ("text", _join_run(blocks[-1][1], text, step))
        else:
            blocks.append(("text", text))
        last_y = y
    return build_document(meta, blocks, path, "pdf")


# --- Entry points --------------------------------------------------------------------------
PARSERS = {".md": parse_markdown, ".html": parse_html, ".htm": parse_html, ".pdf": parse_pdf}


def parse_file(path: Path) -> Document:
    try:
        parser = PARSERS[path.suffix.lower()]
    except KeyError:
        raise ValueError(f"No parser for {path.suffix} files: {path}") from None
    return parser(path)


def parse_corpus(folder: Path = REPO_ROOT / "corpus") -> list[Document]:
    """Parse every supported file in the corpus folder, sorted by doc_id."""
    docs = [parse_file(p) for p in sorted(folder.iterdir()) if p.suffix.lower() in PARSERS]
    return sorted(docs, key=lambda d: d.doc_id)


def main(argv: list[str]) -> None:
    """Demo helper.  python -m rag.parsers                     -> one line per document
    python -m rag.parsers POL-TRV-004            -> that document's sections
    python -m rag.parsers POL-TRV-004 Lodging    -> full text of matching sections"""
    docs = parse_corpus()
    if not argv:
        for d in docs:
            print(
                f"{d.doc_id}  {d.source_format:8} {len(d.sections):3} sections "
                f"{d.word_count:5} words  {d.source_file}"
            )
        return
    doc = next(d for d in docs if d.doc_id == argv[0].upper())
    for s in doc.sections:
        if len(argv) == 1:
            print(f"{s.name}  ({len(s.text.split())} words)")
        elif argv[1].lower() in s.name.lower():
            print(f"== {doc.doc_id} · {s.name} ==\n{s.text}\n")


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252 (no "›")
    main(sys.argv[1:])
