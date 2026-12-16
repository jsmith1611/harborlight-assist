"""Guardrails checked in code: own employee ID only, and citations backed by tool results."""

from agent.guardrails import check_citations, check_employee_scope, supported_citations
from agent.loop import run_agent
from agent.mcp_client import ToolCallResult
from tests.agent_fakes import FakeMcp, ScriptedLlm, call

NOTICE = "[POL-PTO-001 §Requesting PTO › Notice and approval]"


def result(name, content, ok=True):
    return ToolCallResult(name, ok, content, None, 5, 1)


# --- employee scope -------------------------------------------------------------------------


def test_own_id_is_allowed_in_any_case():
    assert check_employee_scope({"employee_id": "e1007"}, "E1007") is None


def test_another_employees_id_is_refused():
    assert "only use the signed-in employee's own ID (E1007)" in check_employee_scope(
        {"employee_id": "E1004"}, "E1007"
    )


def test_no_selected_employee_means_no_employee_tools():
    assert "No employee is selected" in check_employee_scope({"employee_id": "E1004"}, None)


def test_tools_without_employee_id_are_not_affected():
    assert check_employee_scope({"query": "PTO notice"}, None) is None


async def test_the_loop_refuses_another_employee_without_calling_the_tool():
    mcp = FakeMcp({"check_pto_balance": {"error": None, "balance": {"eligible": True}}})
    llm = ScriptedLlm([call("check_pto_balance", employee_id="E1004")], "I can't share that.")
    outcome = await run_agent("What is E1004's PTO balance?", "E1007", llm, mcp)
    assert mcp.calls == []  # never reached the MCP server
    step = outcome.trace.as_list()[1]  # after the pre-check's plan step
    assert step["type"] == "guardrail" and step["tool"] == "check_pto_balance"
    assert "Not allowed" in llm.requests[1][0][-1]["content"]


# --- which citations the tools returned ---------------------------------------------------


def test_supported_citations_come_from_citation_fields_and_policy_refs():
    found = supported_citations(
        [
            result("search_policy_documents", {"results": [{"citation": NOTICE}]}),
            result("check_pto_balance", {"policy_refs": ["[POL-PTO-001 §Purpose and Scope]"]}),
            result(
                "check_policy_compliance",
                {"rule_results": [{"citation": "[POL-RMT-003 §International Remote Work]"}]},
            ),
        ]
    )
    assert found == {
        ("POL-PTO-001", "Requesting PTO › Notice and approval"),
        ("POL-PTO-001", "Purpose and Scope"),
        ("POL-RMT-003", "International Remote Work"),
    }


def test_an_outline_does_not_count_as_retrieved_text():
    outline = {"doc_id": "POL-PTO-001", "outline": [{"citation": "[POL-PTO-001 §Accrual]"}]}
    assert supported_citations([result("get_policy_section", outline)]) == set()


def test_failed_tool_results_do_not_count():
    failed = result("search_policy_documents", {"results": [{"citation": NOTICE}]}, ok=False)
    assert supported_citations([failed]) == set()


# --- checking the answer --------------------------------------------------------------------

SUPPORTED = {("POL-PTO-001", "Requesting PTO › Notice and approval"), ("POL-PTO-001", "Accrual")}


def test_supported_citations_are_kept():
    check = check_citations(f"Three business days {NOTICE}.", SUPPORTED)
    assert check.answer == f"Three business days {NOTICE}." and check.removed == []


def test_parent_and_child_sections_are_accepted():
    answer = "Notice [POL-PTO-001 §Requesting PTO]. Carryover [POL-PTO-001 §Accrual › Carryover]."
    assert check_citations(answer, SUPPORTED).removed == []


def test_unsupported_citations_are_removed():
    check = check_citations("Ten days [POL-PTO-001 §Holidays] and [POL-LOA-009 §FMLA].", SUPPORTED)
    assert check.answer == "Ten days and."
    assert check.removed == ["[POL-PTO-001 §Holidays]", "[POL-LOA-009 §FMLA]"]


def test_a_section_shortened_to_its_last_heading_is_expanded_and_kept():
    # Seen live (16 Dec): all of a valid answer's citations were removed because the model wrote
    # the last heading only.
    check = check_citations("Three days [POL-PTO-001 §notice and approval].", SUPPORTED)
    assert check.answer == f"Three days {NOTICE}."
    assert check.kept == [NOTICE] and check.removed == []


def test_no_break_spaces_inside_a_citation_become_ordinary_spaces():
    # Seen live (16 Dec): 14 valid citations removed because of U+202F around the ›.
    answer = "Notice \u202fapplies [POL-PTO-001 §Requesting PTO\u202f›\u202fNotice and approval]."
    check = check_citations(answer, SUPPORTED)
    assert check.answer == f"Notice \u202fapplies {NOTICE}."  # text outside citations untouched
    assert check.kept == [NOTICE] and check.removed == []


def test_a_shortened_section_that_matches_several_is_removed():
    supported = {
        ("POL-RMT-003", "International Remote Work › Examples"),
        ("POL-RMT-003", "Hybrid Work › Examples"),
    }
    check = check_citations("See [POL-RMT-003 §Examples].", supported)
    assert check.answer == "See." and check.removed == ["[POL-RMT-003 §Examples]"]


def test_markdown_line_breaks_survive():
    answer = "**Short answer**  \nYes."
    assert check_citations(answer, SUPPORTED).answer == answer


def test_gpt_oss_brackets_are_repaired_and_tool_names_removed():
    answer = f"Allowed【{NOTICE}】. Deadline 7 January【check_policy_compliance result】."
    check = check_citations(answer, SUPPORTED)
    assert check.answer == f"Allowed {NOTICE}. Deadline 7 January."
    assert check.removed == ["【check_policy_compliance result】"]


def test_look_alike_hyphens_in_policy_ids_are_normalised_then_checked():
    check = check_citations("Register with IT [POL‑SEC‑005 §Travel].", SUPPORTED)  # U+2011
    assert check.answer == "Register with IT." and check.removed == ["[POL-SEC-005 §Travel]"]
    kept = check_citations("Notice [POL‑PTO‑001 §Accrual].", SUPPORTED)
    assert kept.answer == "Notice [POL-PTO-001 §Accrual]."


def test_tool_names_in_square_brackets_are_removed_but_links_are_not():
    answer = "Shorten to 30 days [check_policy_compliance alternatives]. See [the_guide](x.md)."
    check = check_citations(answer, SUPPORTED)
    assert check.answer == "Shorten to 30 days. See [the_guide](x.md)."
    assert check.removed == ["[check_policy_compliance alternatives]"]


def test_fancy_brackets_without_inner_square_brackets_are_repaired_not_removed():
    # Seen live from gpt-oss: 【POL-PTO-001 §Accrual】, and rule IDs such as 【RMT‑R4】.
    check = check_citations("Carryover rules【POL-PTO-001 §Accrual】. Failed【RMT‑R4】.", SUPPORTED)
    assert check.answer == "Carryover rules [POL-PTO-001 §Accrual]. Failed."
    assert check.removed == ["【RMT‑R4】"]


# --- contact details --------------------------------------------------------------------------

from agent.guardrails import UNVERIFIED_CONTACT, check_contacts  # noqa: E402

ETHICS = result("search_policy_documents", {"results": [{"snippet": "Ethics Line 1-800-555-0142"}]})


def test_a_made_up_phone_number_is_replaced():
    # Seen live: the model gave the Ethics Line as 555-123-4567.
    check = check_contacts("Call the Ethics Line (555‑123‑4567).", [ETHICS])
    assert check.answer == f"Call the Ethics Line ({UNVERIFIED_CONTACT})."
    assert check.removed == ["555‑123‑4567"]


def test_a_known_number_is_kept_in_any_format():
    for written in ("1-800-555-0142", "(800) 555-0142", "800.555.0142", "1‑800‑555‑0142"):
        assert check_contacts(f"Call {written}.", [ETHICS]).removed == [], written


def test_emails_must_be_known_from_tools_or_the_system_prompt():
    answer = "Email people@harborlight.example or ceo@harborlight.example."
    check = check_contacts(answer, [ETHICS], also_known="... people@harborlight.example ...")
    assert check.answer == f"Email people@harborlight.example or {UNVERIFIED_CONTACT}."


def test_dates_and_amounts_are_not_mistaken_for_phone_numbers():
    answer = "From 2027-02-01 to 2027-03-14, up to $1,500, policy POL-PTO-001."
    assert check_contacts(answer, []).answer == answer


def test_text_without_citation_problems_is_left_exactly_as_it_was():
    answer = "Note: ...  two spaces, a list:\n- item ; odd spacing , kept."
    assert check_citations(answer, SUPPORTED).answer == answer
