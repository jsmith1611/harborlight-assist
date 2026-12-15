"""Check the chat page's colours against WCAG 2.x AA, by calculation (R-6.5).

    python scripts/check_contrast.py

The palette below must match the custom properties in app/static/styles.css (a test checks
that). Each pair is (foreground, background, minimum): 4.5 for normal text, 3 for large text,
icons, control borders and focus rings. Exits 1 if any pair fails.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "styles.css"

# What has to be readable on what. Names are the CSS custom properties without "--".
PAIRS = [
    ("text", "bg", 4.5, "body text on the page"),
    ("text", "surface", 4.5, "answer text in a message card"),
    ("muted", "bg", 4.5, "secondary text on the page"),
    ("muted", "surface", 4.5, "secondary text in a card (trace, timings)"),
    ("text", "user-bubble", 4.5, "your own message"),
    ("muted", "user-bubble", 4.5, "the 'You' label in your own message"),
    ("text", "code-bg", 4.5, "code and email drafts"),
    ("link", "surface", 4.5, "citations in an answer"),
    ("on-accent", "accent", 4.5, "text on the main buttons"),
    ("ok", "surface", 4.5, "'Ready' status text"),
    ("warn", "surface", 4.5, "'Degraded' and warning text"),
    ("warn", "warn-bg", 4.5, "escalation notice text"),
    ("text", "pending-bg", 4.5, "ticket preview text"),
    ("control-border", "surface", 3.0, "input and select borders"),
    ("control-border", "bg", 3.0, "input borders on the page"),
    ("focus", "bg", 3.0, "focus ring on the page"),
    ("focus", "surface", 3.0, "focus ring in a card"),
    ("accent", "surface", 3.0, "main button shape against the card"),
    ("accent", "bg", 3.0, "main button shape against the page"),
    ("accent", "pending-bg", 3.0, "ticket preview border and buttons inside it"),
]


def luminance(hex_color: str) -> float:
    rgb = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ratio(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def palettes(css: str) -> dict[str, dict[str, str]]:
    """{'light': {...}, 'dark': {...}} from the two blocks in styles.css."""
    light = re.search(r":root\s*\{(.*?)\}", css, re.S).group(1)
    dark = re.search(r"prefers-color-scheme:\s*dark\)\s*\{\s*:root\s*\{(.*?)\}", css, re.S).group(1)
    parse = lambda block: dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", block))  # noqa: E731
    return {"light": parse(light), "dark": parse(dark)}


def check(css: str) -> list[str]:
    failures = []
    for mode, colours in palettes(css).items():
        print(f"\n{mode} mode")
        for fg, bg, minimum, what in PAIRS:
            r = ratio(colours[fg], colours[bg])
            ok = r >= minimum
            print(f"  {'ok ' if ok else 'FAIL'} {r:5.2f}:1 (≥{minimum}) {fg} on {bg}: {what}")
            if not ok:
                failures.append(f"{mode}: {fg} on {bg} is {r:.2f}:1, needs {minimum}")
    return failures


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    problems = check(CSS.read_text(encoding="utf-8"))
    print("\nAll pairs pass WCAG AA." if not problems else "\n" + "\n".join(problems))
    sys.exit(1 if problems else 0)
