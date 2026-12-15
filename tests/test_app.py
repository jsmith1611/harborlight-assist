"""The web app: startup, /health, /chat, sessions, citations, Confirm/Cancel (R-6, R-8.2)."""

import json

import pytest
from fastapi.testclient import TestClient

from app.main import DEMO_TASKS, create_app
from tests.agent_fakes import FakeMcp, ScriptedLlm, call

NOTICE = "[POL-PTO-001 §Requesting PTO › Notice and approval]"
SEARCH = {
    "error": None,
    "results": [{"citation": NOTICE, "score": 0.8, "snippet": "Give at least 3 business days."}],
}
PREVIEW = {
    "error": None,
    "status": "preview",
    "preview": {"employee_id": "E1007", "summary": "PTO 13-15 Jan"},
    "confirmation_token": "SERVER-TOKEN",
}
CREATED = {"error": None, "ticket": {"ticket_id": "HR-1006"}, "message": "Created."}


@pytest.fixture(autouse=True)
def no_project_files(tmp_path, monkeypatch):
    """Logs and tickets from these tests go to a temp folder, never the project's runtime/."""
    monkeypatch.setenv("TRACE_LOG", str(tmp_path / "traces.jsonl"))
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path))


def fake_client(*replies, outputs=None, precheck=None):
    mcp = FakeMcp(
        outputs
        or {
            "search_policy_documents": SEARCH,
            "create_mock_hr_ticket": PREVIEW,
        }
    )
    llm = ScriptedLlm(*replies, precheck=precheck)
    return TestClient(create_app(llm=llm, mcp=mcp)), llm, mcp


# --- startup with the real MCP server (CI's app-start and MCP discovery test) -----------------


def test_app_starts_and_health_reports_mcp_index_and_llm(index_path, monkeypatch):
    monkeypatch.setenv("INDEX_DIR", str(index_path))
    monkeypatch.setenv("INDEX_COLLECTION", "test")
    with TestClient(create_app(llm=ScriptedLlm())) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["mcp"]["connected"] is True and len(body["mcp"]["tools"]) == 8
    assert "check_policy_compliance" in body["mcp"]["tools"]
    assert body["index"]["docs"] == 12 and body["index"]["chunks"] > 100
    assert body["llm"]["configured"] is True
    assert "memory" in body  # None on Windows, numbers on Linux


def test_health_is_degraded_without_an_index(tmp_path, monkeypatch):
    monkeypatch.setenv("INDEX_DIR", str(tmp_path / "nothing-here"))
    client, _, _ = fake_client()
    with client:
        body = client.get("/health").json()
    assert body["status"] == "degraded" and body["index"]["chunks"] is None


def test_demo_b_over_http_with_the_real_server_through_confirm(index_path, tmp_path, monkeypatch):
    monkeypatch.setenv("INDEX_DIR", str(index_path))
    monkeypatch.setenv("INDEX_COLLECTION", "test")
    llm = ScriptedLlm(
        [
            call("search_policy_documents", "s", query="PTO notice and approval", category="pto"),
            call(
                "check_policy_compliance",
                "a",
                employee_id="E1007",
                request_type="pto",
                details={"start_date": "2027-01-13", "end_date": "2027-01-15"},
            ),
        ],
        [
            call(
                "create_mock_hr_ticket",
                "t",
                employee_id="E1007",
                category="pto",
                summary="PTO 2027-01-13 to 2027-01-15",
            ),
        ],
        f"Yes, you can {NOTICE}. Confirm the ticket below.",
    )
    with TestClient(create_app(llm=llm)) as client:
        chat = client.post(
            "/chat", json={"message": DEMO_TASKS[1]["message"], "employee_id": "E1007"}
        )
        assert chat.status_code == 200
        body = chat.json()
        action_id = body["pending_action"]["action_id"]
        assert not (tmp_path / "tickets.json").exists()
        confirmed = client.post(f"/actions/{action_id}/confirm", json={"employee_id": "E1007"})
    assert body["citations"][0]["citation"] == NOTICE and body["citations"][0]["snippet"]
    assert "SERVER-TOKEN" not in chat.text and "confirmation_token" not in chat.text
    assert confirmed.status_code == 200 and confirmed.json()["ticket"]["ticket_id"] == "HR-1006"
    saved = json.loads((tmp_path / "tickets.json").read_text(encoding="utf-8"))
    assert [t["ticket_id"] for t in saved["tickets"]] == ["HR-1006"]


# --- /chat ------------------------------------------------------------------------------------


def test_chat_returns_the_contract_fields():
    client, _, _ = fake_client(
        [call("search_policy_documents", query="PTO notice")], f"Three business days {NOTICE}."
    )
    with client:
        body = client.post("/chat", json={"message": "Notice?", "employee_id": "E1007"}).json()
    assert set(body) >= {
        "answer",
        "citations",
        "trace",
        "pending_action",
        "escalated",
        "latency_ms",
    }
    assert body["answer"] == f"Three business days {NOTICE}."
    assert body["citations"] == [
        {
            "citation": NOTICE,
            "doc_id": "POL-PTO-001",
            "section": "Requesting PTO › Notice and approval",
            "snippet": "Give at least 3 business days.",
        }
    ]
    assert body["pending_action"] is None and body["escalated"] is False
    assert [s["type"] for s in body["trace"]] == ["plan", "tool_call", "tool_result", "final"]


def test_sensitive_questions_are_marked_escalated():
    precheck = {"intent": "hr_policy", "sensitive": True, "search_query": "harassment"}
    client, _, _ = fake_client("Here is how to report it.", precheck=precheck)
    with client:
        body = client.post("/chat", json={"message": "...", "employee_id": "E1007"}).json()
    assert body["escalated"] is True


def test_a_follow_up_gets_the_conversation_and_a_new_persona_starts_afresh():
    client, llm, _ = fake_client("Yes, 3 days are fine.", "Ten days need more approval.", "Hi.")
    with client:
        first = client.post("/chat", json={"message": "3 days off?", "employee_id": "E1007"})
        sid = first.json()["session_id"]
        second = client.post(
            "/chat", json={"message": "What about 10?", "employee_id": "E1007", "session_id": sid}
        )
        other = client.post(
            "/chat", json={"message": "hi", "employee_id": "E1004", "session_id": sid}
        )
    assert second.json()["session_id"] == sid
    sent = [m["content"] for m in llm.requests[1][0][1:]]
    assert sent == ["3 days off?", "Yes, 3 days are fine.", "What about 10?"]
    assert other.json()["session_id"] != sid  # E1004 can't continue E1007's conversation
    assert [m["role"] for m in llm.requests[2][0]] == ["system", "user"]


@pytest.mark.parametrize(
    "body",
    [
        {"message": ""},
        {"message": "x" * 2001},
        {"message": "hi", "employee_id": "1007"},
        {"message": "hi", "employee_id": "E1007; DROP"},
    ],
)
def test_invalid_requests_are_rejected(body):
    client, _, _ = fake_client()
    with client:
        assert client.post("/chat", json=body).status_code == 422


# --- Confirm and Cancel -----------------------------------------------------------------------


def chat_with_preview(client):
    body = client.post("/chat", json={"message": "Ticket please", "employee_id": "E1007"}).json()
    return body["pending_action"]


def preview_client():
    return fake_client(
        [call("search_policy_documents", query="PTO"), call("create_mock_hr_ticket", "c2")],
        "Confirm the preview.",
        outputs={
            "search_policy_documents": SEARCH,
            "create_mock_hr_ticket": PREVIEW,
        },
    )


def test_the_browser_gets_an_action_id_not_the_token():
    client, _, _ = preview_client()
    with client:
        pending = chat_with_preview(client)
    assert pending["preview"] == {"employee_id": "E1007", "summary": "PTO 13-15 Jan"}
    assert pending["expires_in_seconds"] == 600 and "SERVER-TOKEN" not in json.dumps(pending)


def test_confirm_creates_once_and_other_employees_get_404():
    client, _, mcp = preview_client()
    with client:
        action_id = chat_with_preview(client)["action_id"]
        mcp.outputs["create_mock_hr_ticket"] = CREATED
        wrong = client.post(f"/actions/{action_id}/confirm", json={"employee_id": "E1004"})
        ok = client.post(f"/actions/{action_id}/confirm", json={"employee_id": "E1007"})
        again = client.post(f"/actions/{action_id}/confirm", json={"employee_id": "E1007"})
    assert wrong.status_code == 404
    assert ok.status_code == 200 and ok.json()["status"] == "created"
    assert again.status_code == 404
    confirm_calls = [args for name, args in mcp.calls if args.get("confirm")]
    assert confirm_calls == [{"confirm": True, "confirmation_token": "SERVER-TOKEN"}]


def test_cancel_ends_the_action():
    client, _, mcp = preview_client()
    with client:
        action_id = chat_with_preview(client)["action_id"]
        cancelled = client.post(f"/actions/{action_id}/cancel", json={"employee_id": "E1007"})
        after = client.post(f"/actions/{action_id}/confirm", json={"employee_id": "E1007"})
    assert cancelled.json()["status"] == "cancelled" and after.status_code == 404
    assert not any(args.get("confirm") for _, args in mcp.calls)


# --- the small endpoints ----------------------------------------------------------------------


def test_demo_tasks_and_employees():
    client, _, _ = fake_client()
    with client:
        tasks = client.get("/demo-tasks").json()
        people = client.get("/employees").json()
    assert [t["id"] for t in tasks] == ["A", "B"]
    ids = {p["employee_id"] for p in people}
    assert {t["employee_id"] for t in tasks} <= ids and len(people) == 20
