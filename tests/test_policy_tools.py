"""Policy tools, called directly (no MCP transport): search and section reading."""

from typing import get_args

import pytest

from mcp_server.errors import ErrorCode
from mcp_server.policy_tools import Category, PolicyTools, find_sections
from rag.retriever import Retriever


@pytest.fixture
def tools(index_path):
    return PolicyTools(index_path=index_path, collection="test")


def test_search_returns_cited_passages(tools):
    result = tools.search("How many PTO days can I carry over?", k=3)
    assert result.error is None and result.note is None
    top = result.results[0]
    assert top.citation == "[POL-PTO-001 §Accrual › Carryover]"
    assert "carry over up to 5 days" in top.snippet
    assert len(result.results) <= 3


def test_search_with_nothing_relevant_says_so(tools):
    result = tools.search("How do I bake sourdough bread?")
    assert result.error is None and result.results == []
    assert "policies don't cover this" in result.note


def test_search_bad_arguments_are_invalid_args(tools):
    result = tools.search("parental leave", category="vacation")
    assert result.error.code == ErrorCode.INVALID_ARGS
    assert "remote_work" in result.error.message  # lists the valid categories


def test_search_without_an_index_is_index_unavailable(tmp_path):
    result = PolicyTools(index_path=tmp_path, collection="missing").search("PTO carryover")
    assert result.error.code == ErrorCode.INDEX_UNAVAILABLE
    assert "rag.ingest --rebuild" in result.error.message


def test_schema_categories_match_the_index(index_path):
    assert sorted(get_args(Category)) == Retriever(path=index_path, name="test").categories


def test_outline_lists_every_heading_including_bare_parents(tools):
    result = tools.get_section("POL-RMT-003")
    assert result.error is None and result.text is None
    assert result.title == "Remote, Hybrid & International Work Policy"
    assert "Where You Can Work in the US" in result.outline  # has only subsections
    assert "International Remote Work › Examples" in result.outline


@pytest.mark.parametrize(
    ("doc_id", "query", "expected"),
    [
        ("POL-PTO-001", "Accrual › Carryover", "Accrual › Carryover"),  # full path
        ("POL-PTO-001", "carryover", "Accrual › Carryover"),  # last heading, any case
        ("POL-PTO-001", "§Accrual > Carryover", "Accrual › Carryover"),  # typed by an LLM
        ("pol-pto-001", "Carryover", "Accrual › Carryover"),  # doc_id in lower case
        ("POL-RMT-003", "International", "International Remote Work"),  # parent of all
    ],
)
def test_section_lookup(tools, doc_id, query, expected):
    result = tools.get_section(doc_id, query)
    assert result.error is None
    assert result.section == expected
    assert result.citation == f"[{result.doc_id} §{expected}]"


def test_parent_section_includes_its_subsections(tools):
    result = tools.get_section("POL-RMT-003", "International Remote Work")
    assert "International Remote Work › Examples" in result.subsections
    assert "Six weeks in Portugal" in result.text  # text from the Examples subsection


def test_heading_with_no_text_of_its_own_returns_its_subsections(tools):
    result = tools.get_section("POL-RMT-003", "Where You Can Work in the US")
    assert result.error is None and len(result.subsections) == 3
    assert result.text.startswith("Where You Can Work in the US › Payroll-registered states")


def test_ambiguous_section_lists_the_choices(tools):
    result = tools.get_section("POL-RMT-003", "work")
    assert result.error.code == ErrorCode.SECTION_AMBIGUOUS
    assert "Work Arrangements" in result.error.message


def test_unknown_section_lists_the_sections(tools):
    result = tools.get_section("POL-PTO-001", "Sabbaticals")
    assert result.error.code == ErrorCode.SECTION_NOT_FOUND
    assert "Accrual › Carryover" in result.error.message


def test_unknown_policy_lists_the_policies(tools):
    result = tools.get_section("POL-XYZ-999", "Carryover")
    assert result.error.code == ErrorCode.DOC_NOT_FOUND
    assert "POL-PTO-001" in result.error.message


def test_find_sections_rules_are_tried_in_order():
    names = ["Accrual", "Accrual › Carryover", "Carryover Exceptions"]
    assert find_sections(names, "Accrual") == ["Accrual"]  # exact beats substring
    assert find_sections(names, "carryover") == ["Accrual › Carryover"]  # last heading
    assert find_sections(names, "exceptions") == ["Carryover Exceptions"]  # substring
    assert find_sections(names, "sabbatical") == []
