#!/usr/bin/env bash
# Harborlight Assist: rerun both demo tasks with curl (R-6.4).
#   ./examples/demo.sh                      # against a local run on port 8000
#   ./examples/demo.sh https://<your-app>   # against the deployed app
# Needs curl and python (for pretty JSON and to read the action_id).
set -euo pipefail
BASE="${1:-http://127.0.0.1:8000}"
pretty() { python -m json.tool; }
field() { python -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

echo "== Health (the first call can take ~60 s after a cold start)"
curl -s --max-time 120 "$BASE/health" | pretty

echo; echo "== Demo A: E1004, Lisbon for six weeks"
curl -s --max-time 120 -X POST "$BASE/chat" -H "Content-Type: application/json" \
  -d '{"employee_id": "E1004", "message": "I want to work from Lisbon from 1 February to 14 March. Is that allowed, and what do I need to do?"}' \
  | field 'd["answer"] + "\n\nTools: " + ", ".join(s["tool"] for s in d["trace"] if s["type"] == "tool_call") + "\nLatency: " + str(d["latency_ms"]) + " ms"'

echo; echo "== Demo B: E1007, next Wednesday to Friday, with an email and a ticket"
B=$(curl -s --max-time 120 -X POST "$BASE/chat" -H "Content-Type: application/json" \
  -d '{"employee_id": "E1007", "message": "Can I take next Wednesday to Friday off? If so, draft an email to my manager and open a ticket for it."}')
echo "$B" | field 'd["answer"] + "\n\nTools: " + ", ".join(s["tool"] for s in d["trace"] if s["type"] == "tool_call") + "\nLatency: " + str(d["latency_ms"]) + " ms"'
ACTION=$(echo "$B" | field '(d.get("pending_action") or {}).get("action_id", "")')

if [ -n "$ACTION" ]; then
  echo; echo "== Confirm the ticket preview"
  curl -s -X POST "$BASE/actions/$ACTION/confirm" -H "Content-Type: application/json" \
    -d '{"employee_id": "E1007"}' | field 'd["message"]'
else
  echo; echo "(No ticket preview in this answer; ask again or confirm from the UI.)"
fi
