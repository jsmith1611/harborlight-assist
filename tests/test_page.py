"""The chat page: served by the app, and its colours pass WCAG AA by calculation (R-6.5)."""

import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from tests.agent_fakes import FakeMcp, ScriptedLlm

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "check_contrast", ROOT / "scripts" / "check_contrast.py"
)
check_contrast = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_contrast)


def test_the_page_and_its_files_are_served():
    app = create_app(llm=ScriptedLlm(), mcp=FakeMcp({"search_policy_documents": {}}))
    with TestClient(app) as client:
        page = client.get("/")
        css = client.get("/static/styles.css")
        js = client.get("/static/app.js")
    assert page.status_code == 200 and "<title>Harborlight Assist" in page.text
    assert (
        'role="log"' in page.text and 'for="persona"' in page.text and 'for="message"' in page.text
    )
    assert css.status_code == 200 and js.status_code == 200


def test_every_colour_pair_passes_wcag_aa_in_light_and_dark():
    css = (ROOT / "app" / "static" / "styles.css").read_text(encoding="utf-8")
    assert check_contrast.check(css) == []


def test_the_checked_pairs_cover_colours_that_exist_in_both_modes():
    css = (ROOT / "app" / "static" / "styles.css").read_text(encoding="utf-8")
    palettes = check_contrast.palettes(css)
    names = {name for fg, bg, _, _ in check_contrast.PAIRS for name in (fg, bg)}
    for mode, colours in palettes.items():
        assert names <= set(colours), (mode, names - set(colours))
    assert set(palettes["light"]) == set(palettes["dark"])  # nothing defined in one mode only


def test_the_answer_is_only_inserted_after_escaping():
    js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert js.count("innerHTML") == 1 and "innerHTML = renderMarkdown(" in js
    assert "escapeHtml(source)" in js
