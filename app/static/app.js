// Harborlight Assist chat page. Plain JavaScript, no build step.
//
// Talks to the API in app/main.py: GET /health, /employees, /demo-tasks; POST /chat and
// /actions/{id}/confirm|cancel. Safety rule for this file: text from the server is never
// inserted as HTML, except the answer, which goes through renderMarkdown() and is escaped first.

"use strict";

const state = { sessionId: null, busy: false };
const $ = (id) => document.getElementById(id);

// --- small DOM helpers -------------------------------------------------------------------
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else node.setAttribute(key, value);
  }
  for (const child of children) if (child) node.append(child);
  return node;
}

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// --- markdown: escape everything, then add only these tags --------------------------------
function inline(text) {
  return text
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[\s(])_([^_]+)_(?=[\s).,;:!?]|$)/g, "$1<em>$2</em>")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*(?=[\s).,;:!?]|$)/g, "$1<em>$2</em>")
    .replace(/\[(POL-[A-Z]{3}-\d{3} §[^\]]+)\]/g, "<cite>[$1]</cite>");
}

function renderMarkdown(source) {
  const lines = escapeHtml(source).split(/\r?\n/);
  const out = [];
  let list = null; // "ul", "ul sub" (indented bullets) or "ol" while inside a list
  let para = [];
  const flushPara = () => { if (para.length) { out.push(`<p>${inline(para.join("<br>"))}</p>`); para = []; } };
  const closeList = () => { if (list) { out.push(list === "ol" ? "</ol>" : "</ul>"); list = null; } };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.trim().startsWith("```")) { // code block: copied as is
      flushPara(); closeList();
      const code = [];
      while (++i < lines.length && !lines[i].trim().startsWith("```")) code.push(lines[i]);
      out.push(`<pre><code>${code.join("\n")}</code></pre>`);
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    const bullet = line.match(/^(\s*)[-*•]\s+(.*)$/);
    const numbered = line.match(/^\s*(\d+)[.)]\s+(.*)$/);
    const quote = line.match(/^&gt;\s?(.*)$/);
    if (!line.trim()) { flushPara(); closeList(); }
    else if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) { flushPara(); closeList(); }
    else if (heading) { flushPara(); closeList(); out.push(`<h4>${inline(heading[1])}</h4>`); }
    else if (bullet || numbered) {
      flushPara();
      // An indented bullet under a numbered step becomes a sub-list; numbered items keep their
      // own number, so a list interrupted by a sub-list continues at 3, not 1.
      const kind = numbered ? "ol" : bullet[1].length >= 2 ? "ul sub" : "ul";
      if (list !== kind) {
        closeList();
        out.push(kind === "ol" ? "<ol>" : kind === "ul sub" ? '<ul class="sub">' : "<ul>");
        list = kind;
      }
      out.push(numbered ? `<li value="${numbered[1]}">${inline(numbered[2])}</li>` : `<li>${inline(bullet[2])}</li>`);
    }
    else if (quote) { flushPara(); closeList(); out.push(`<blockquote>${inline(quote[1])}</blockquote>`); }
    else { closeList(); para.push(line.trim()); }
  }
  flushPara(); closeList();
  return out.join("");
}

// --- API ----------------------------------------------------------------------------------
async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail?.toString?.() || data.error || `HTTP ${response.status}`);
  return data;
}

// --- the conversation ---------------------------------------------------------------------
function addMessage(node) {
  $("log").append(node);
  node.scrollIntoView({ block: "nearest", behavior: "smooth" });
  return node;
}

function userMessage(text) {
  return addMessage(el("li", { class: "message user" }, el("p", { class: "who", text: "You" }), el("div", { text })));
}

function note(text) {
  return addMessage(el("li", { class: "message note", text }));
}

function citationsBlock(citations) {
  if (!citations.length) return null;
  const items = citations.map((c) => el("li", {},
    el("cite", { text: c.citation }),
    c.snippet ? el("blockquote", { text: c.snippet }) : null));
  return el("details", {}, el("summary", { text: `Sources (${citations.length})` }), el("ol", { class: "citations" }, ...items));
}

function traceBlock(trace) {
  const rows = trace.map((step, n) => {
    const result = el("td", {});
    if (step.output_summary) result.append(el("div", { text: step.output_summary }));
    if (step.error) {
      const label = step.type === "guardrail" ? "Details" : "Problem";
      result.append(el("div", { class: "error", text: `${label}: ${step.error}` }));
    }
    if (step.args) result.append(el("details", {}, el("summary", { text: "Arguments" }), el("pre", { text: JSON.stringify(step.args, null, 2) })));
    return el("tr", {},
      el("td", { class: "num", text: String(n + 1) }),
      el("td", { text: step.type }),
      el("td", { text: step.tool || "" }),
      result,
      el("td", { class: "num", text: step.duration_ms != null ? `${step.duration_ms} ms` : "" }));
  });
  const head = el("tr", {}, ...["#", "Step", "Tool", "Result", "Time"].map((h) => el("th", { scope: "col", text: h })));
  const table = el("table", { class: "trace" }, el("caption", { class: "visually-hidden", text: "Steps the assistant took" }), el("thead", {}, head), el("tbody", {}, ...rows));
  const tools = trace.filter((s) => s.type === "tool_call").length;
  return el("details", {}, el("summary", { text: `How I got this answer (${tools} tool call${tools === 1 ? "" : "s"})` }), table);
}

function pendingBlock(pending, employeeId) {
  const fields = Object.entries(pending.preview).flatMap(([key, value]) => [
    el("dt", { text: key.replace(/_/g, " ") }), el("dd", { text: String(value) })]);
  const outcome = el("p", { class: "outcome", role: "status" });
  const confirm = el("button", { class: "primary", type: "button", text: "Confirm and create ticket" });
  const cancel = el("button", { class: "secondary", type: "button", text: "Cancel" });
  const decide = async (what) => {
    confirm.disabled = cancel.disabled = true;
    try {
      const result = await api(`/actions/${encodeURIComponent(pending.action_id)}/${what}`, { employee_id: employeeId });
      outcome.textContent = result.message; // e.g. "Mock ticket HR-1006 created. ..."
    } catch (error) {
      outcome.textContent = `That didn't work: ${error.message}`;
    }
  };
  confirm.addEventListener("click", () => decide("confirm"));
  cancel.addEventListener("click", () => decide("cancel"));
  const minutes = Math.round(pending.expires_in_seconds / 60);
  return el("section", { class: "pending", "aria-label": "Ticket preview waiting for your decision" },
    el("h3", { text: "Mock HR ticket: preview" }),
    el("dl", {}, ...fields),
    el("p", { class: "hint", text: `Nothing is created until you confirm. This preview expires in ${minutes} minutes.` }),
    el("div", { class: "buttons" }, confirm, cancel),
    outcome);
}

function assistantMessage(data, employeeId) {
  const card = el("li", { class: "message assistant" }, el("p", { class: "who", text: "Harborlight Assist" }));
  if (data.escalated) {
    card.append(el("p", { class: "notice", text: "Sensitive matter: the answer follows the HR case escalation policy. A person from People Operations handles these cases." }));
  }
  const answer = el("div", { class: "answer" });
  answer.innerHTML = renderMarkdown(data.answer); // escaped inside renderMarkdown
  card.append(answer, citationsBlock(data.citations || []));
  if (data.pending_action) card.append(pendingBlock(data.pending_action, employeeId));
  card.append(traceBlock(data.trace || []));
  card.append(el("p", { class: "meta", text: `Answered in ${(data.latency_ms / 1000).toFixed(1)} s` }));
  return addMessage(card);
}

async function ask(text) {
  if (state.busy || !text.trim()) return;
  state.busy = true;
  $("send").disabled = true;
  document.querySelectorAll(".demo-button").forEach((b) => (b.disabled = true));
  const employeeId = $("persona").value || null;
  userMessage(text);
  const thinking = addMessage(el("li", { class: "message assistant thinking", text: "Checking the policies… (this can take 10–20 seconds)" }));
  $("log").setAttribute("aria-busy", "true");
  try {
    const data = await api("/chat", { message: text, employee_id: employeeId, session_id: state.sessionId });
    state.sessionId = data.session_id;
    thinking.remove();
    assistantMessage(data, employeeId);
  } catch (error) {
    thinking.remove();
    note(`Sorry, something went wrong: ${error.message}. Please try again.`);
  } finally {
    $("log").setAttribute("aria-busy", "false");
    state.busy = false;
    $("send").disabled = false;
    document.querySelectorAll(".demo-button").forEach((b) => (b.disabled = false));
    $("message").focus();
  }
}

// --- setup --------------------------------------------------------------------------------
async function showStatus() {
  const status = $("status");
  try {
    const health = await api("/health");
    const ok = health.status === "ok";
    status.className = `status ${ok ? "ok" : "degraded"}`;
    status.textContent = ok
      ? `Ready: ${health.mcp.tools.length} tools, ${health.index.docs} policies`
      : `Limited: ${!health.mcp.connected ? "HR tools unavailable" : !health.index.chunks ? "policy index missing" : "language model not configured"}`;
  } catch {
    status.className = "status degraded";
    status.textContent = "Can't reach the service";
  }
}

async function loadPersonas() {
  const select = $("persona");
  for (const person of await api("/employees")) {
    select.append(el("option", { value: person.employee_id, text: `${person.name}, ${person.title} (${person.employee_id})` }));
  }
  select.addEventListener("change", () => {
    state.sessionId = null;
    const chosen = select.options[select.selectedIndex].text;
    note(`New conversation as ${select.value ? chosen : "no profile"}.`);
  });
}

async function loadDemoTasks() {
  const box = $("demo-tasks");
  for (const task of await api("/demo-tasks")) {
    const button = el("button", { class: "secondary demo-button", type: "button" },
      `Demo ${task.id}: ${task.title}`, el("span", { text: `As ${task.employee_id}` }));
    button.addEventListener("click", () => {
      const select = $("persona");
      if (select.value !== task.employee_id) {
        select.value = task.employee_id;
        select.dispatchEvent(new Event("change"));
      }
      ask(task.message);
    });
    box.append(button);
  }
}

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("message").value;
  $("message").value = "";
  ask(text);
});
$("message").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    $("composer").requestSubmit();
  }
});

showStatus();
loadPersonas().catch(() => note("Couldn't load the employee profiles."));
loadDemoTasks().catch(() => note("Couldn't load the demo tasks."));
