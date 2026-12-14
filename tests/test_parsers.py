"""Parser tests: every format yields clean, correctly structured Documents."""

import re
from collections import Counter
from pathlib import Path

import pytest

from rag.parsers import REPO_ROOT, parse_corpus, parse_file, parse_markdown

CORPUS = REPO_ROOT / "corpus"
BOILERPLATE = [
    "Synthetic document",  # notice in every doc's title block
    "Document ID",  # metadata line under the title
    "Internal use only",  # PDF running footer
    "Page 2",  # PDF page number
    "Harborlight Analytics |",  # PDF running header
    "cookies",  # HTML cookie banner
    "Popular pages",  # HTML sidebar
    "Report a problem",  # HTML footer
    "Search the intranet",  # HTML header
    "intranetAnalytics",  # HTML script
]


@pytest.fixture(scope="module")
def docs():
    return {d.doc_id: d for d in parse_corpus(CORPUS)}


def sections(doc):
    return {s.name: s.text for s in doc.sections}


def test_all_twelve_docs_parse_with_metadata(docs):
    assert len(docs) == 12
    assert Counter(d.source_format for d in docs.values()) == {"markdown": 8, "html": 2, "pdf": 2}
    for d in docs.values():
        assert d.title and d.version and d.owner and d.category
        assert d.effective_date == "2027-01-01"
        assert d.sections[0].name == "Purpose and Scope", d.doc_id  # title block dropped
        assert len(d.sections) >= 8
        assert d.word_count > 1000


@pytest.mark.parametrize(
    ("doc_id", "fmt", "category", "owner"),
    [
        ("POL-PTO-001", "markdown", "pto", "People Operations"),
        ("POL-BEN-006", "html", "benefits", "People Operations"),
        ("POL-TRV-004", "pdf", "expenses", "Finance"),
    ],
)
def test_metadata_read_from_each_format(docs, doc_id, fmt, category, owner):
    d = docs[doc_id]
    assert (d.source_format, d.category, d.owner) == (fmt, category, owner)
    assert d.source_file.startswith("corpus/")


def test_boilerplate_is_removed(docs):
    for d in docs.values():
        text = " ".join(s.text for s in d.sections)
        for junk in BOILERPLATE:
            assert junk not in text, f"{d.doc_id}: {junk!r} survived parsing"


def test_heading_paths_nest_h3_under_h2(docs):
    names = sections(docs["POL-PTO-001"])
    assert "Accrual › Part-time employees" in names
    assert "Requesting PTO › Notice and approval" in names


@pytest.mark.parametrize("stem", ["POL-TRV-004-travel-expenses", "POL-LOA-009-leaves-of-absence"])
def test_pdf_structure_matches_its_markdown_source(stem):
    """Headings inferred from PDF font sizes must equal the real headings in the source."""
    pdf = parse_file(CORPUS / f"{stem}.pdf")
    src = parse_markdown(REPO_ROOT / "docs" / "pdf_src" / f"{stem}.md")
    assert [s.heading_path for s in pdf.sections] == [s.heading_path for s in src.sections]
    assert abs(pdf.word_count - src.word_count) / src.word_count < 0.05


@pytest.mark.parametrize("stem", ["POL-TRV-004-travel-expenses", "POL-LOA-009-leaves-of-absence"])
def test_pdf_paragraphs_are_not_split_at_visual_line_wraps(stem):
    """Every paragraph and list item of the source comes out of the PDF as one whole line.

    Skipped: table rows (they contain "; ", and PDF tables lose their structure, a known
    limitation). List numbers are ignored: the PDF shows "1" where Markdown has "1."."""

    def lines(doc):
        return {
            re.sub(r"^\d+\.? ", "", line)
            for s in doc.sections
            for line in s.text.split("\n")
            if line and "; " not in line
        }

    pdf = parse_file(CORPUS / f"{stem}.pdf")
    src = parse_markdown(REPO_ROOT / "docs" / "pdf_src" / f"{stem}.md")
    assert lines(src) <= lines(pdf), sorted(lines(src) - lines(pdf))[:3]


def test_tables_become_readable_rows(docs):
    pto = sections(docs["POL-PTO-001"])["Requesting PTO › Notice and approval"]
    assert "1 to 5 days; Minimum notice: 3 business days; Who approves: Your manager" in pto
    ben = sections(docs["POL-BEN-006"])["Medical Plans"]
    assert "Annual deductible (in network); Harbor PPO: $500 individual / $1,000 family" in ben
    lodging = sections(docs["POL-TRV-004"])["Business Travel › Lodging"]
    assert "Within the US $250 a night" in lodging  # PDF: row kept on one line


def test_lists_keep_one_item_per_line(docs):
    stipend = sections(docs["POL-TRV-004"])["Remote and Hybrid Stipends › Home-Office Stipend"]
    assert "\n- you have completed the 90-day introductory period (POL-ONB-007)" in stipend


def test_html_faq_keeps_question_with_answer(docs):
    faq = sections(docs["POL-BEN-006"])["Common Questions"]
    assert "I'm a contractor. Can I join the medical plan or the 401(k)? No." in faq


def test_cited_sections_exist(docs):
    """Sections that compliance rules and the SPEC's demo cite must be real headings."""
    cited = {
        "POL-RMT-003": "International Remote Work",
        "POL-PTO-001": "Accrual",
        "POL-SEC-005": "Travel",
        "POL-TRV-004": "Remote and Hybrid Stipends › Home-Office Stipend",
        "POL-LOA-009": "Personal Leave",
        "POL-PAY-011": "Final Pay",
    }
    for doc_id, name in cited.items():
        assert any(s.name.startswith(name) for s in docs[doc_id].sections), (doc_id, name)


def test_unknown_extension_is_rejected(tmp_path: Path):
    f = tmp_path / "notes.txt"
    f.write_text("hello")
    with pytest.raises(ValueError, match="No parser"):
        parse_file(f)


def test_missing_metadata_is_rejected(tmp_path: Path):
    f = tmp_path / "bad.md"
    f.write_text("---\ntitle: No ID\n---\n# T\n## Section\nText\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing metadata"):
        parse_file(f)
