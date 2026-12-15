# 15. The chat page

**Code:** [`app/static/index.html`](../../app/static/index.html),
[`app/static/styles.css`](../../app/static/styles.css),
[`app/static/app.js`](../../app/static/app.js) · **Checks:**
[`scripts/check_contrast.py`](../../scripts/check_contrast.py),
[`tests/test_page.py`](../../tests/test_page.py) · **Without the UI:**
[`examples/demo.http`](../../examples/demo.http), [`examples/demo.sh`](../../examples/demo.sh)

Plain HTML, CSS and JavaScript served by the app at `/`: no framework, no build step, so there
is nothing to compile on Render and every line can be read in the browser.

## What's on it (R-6.1)

- **Who are you?** A profile picker (the 20 mock employees, from `/employees`). Changing it
  starts a new conversation. "No profile" gives general policy only.
- **Run a demo task:** two buttons from `/demo-tasks`. Each switches to the right profile
  (E1004 for Demo A, E1007 for Demo B) and sends the question.
- **The conversation:** your messages, and for each answer:
  - the answer, with markdown rendered and citations highlighted
  - a notice when the question was a sensitive matter (`escalated`)
  - **Sources (n)**: each citation with the policy text it points to
  - **the ticket preview** with **Confirm and create ticket** / **Cancel**, when there is one
  - **How I got this answer (n tool calls)**: the trace, one row per step (tool, result,
    time), with each call's arguments behind a disclosure; guardrail steps show what they changed
  - the time the answer took
- **The status line** in the header, from `/health`: "Ready: 8 tools, 12 policies", or what's
  missing.

## Safety: one place where HTML is built

Answers can contain text that came from the user or from documents. The page never inserts
server text as HTML, with one exception: the answer, which goes through `renderMarkdown()`.
That function **escapes everything first** (`<` becomes `&lt;`) and then adds only its own tags:
paragraphs, bold, italics, lists, code, headings, quotes and `<cite>` for citations. It never
makes links, so a `javascript:` URL in an answer stays plain text. Everything else (citations,
trace rows, ticket fields) is set with `textContent`. A test checks that `innerHTML` appears
exactly once, on the rendered answer. Tested with Node: `<script>`, `<img onerror>`, and raw
links all come out as text.

## Accessibility (R-6.5)

**Contrast, by calculation.** `scripts/check_contrast.py` reads the colour variables from
`styles.css` (light and dark) and computes the WCAG ratio for 20 pairs: every text colour on
every background it's used on (4.5:1), and control borders, focus rings and button shapes
(3:1). All pass; the lowest is 4.34:1 for input borders on the page background (needs 3:1). A
test runs the same check, so changing a colour to one that fails breaks the build. The test also
checks that both modes define the same colours, so dark mode can't silently miss one. Decorative
dividers use a separate `--border` colour that is never the edge of a control. The placeholder
text uses the checked muted colour instead of the browser's default grey.

**Keyboard.** Everything is a native control (`select`, `textarea`, `button`, `details`), so Tab,
Enter and Space work without extra code. First Tab shows "Skip to the question box". Every
focusable element gets the same 3px focus ring. Enter sends, Shift+Enter adds a line. After an
answer, focus returns to the question box. Checked by hand in Chrome: Tab to "Demo A", Enter,
and the demo runs.

**Screen readers.** The conversation is an ordered list with `role="log"` and `aria-live="polite"`,
so new answers are announced; it is marked busy while waiting. Every control has a label (the
accessibility tree shows "Employee profile" and "Your question"). The status line is
`role="status"`, the trace is a real table with column headers and a caption, and the ticket
preview is a labelled section whose outcome is announced.

## Found while testing it in the browser

- Numbered steps restarted at 1 after a nested bullet list (Demo A's approvals under step 2). The
  renderer now keeps each item's own number and renders indented bullets as a sub-list.
- The ticket outcome repeated the ticket number; guardrail details were labelled "Problem". Fixed.

## How to show it in the demo

Open the page; the header says Ready. Click Demo B, open Sources and the trace, click Confirm.
Then Tab through the page to show keyboard use, and run `python scripts/check_contrast.py`.
For the grader without a browser: `examples/demo.sh <url>` runs both demos with curl.
