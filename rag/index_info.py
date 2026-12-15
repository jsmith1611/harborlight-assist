"""Where the index lives, and what it was built from, without importing Chroma.

The web app reports the index in GET /health. Opening Chroma there would load the index into the
app process as well as the MCP server, which matters with 512 MB on Render's free tier. So
ingestion also writes a small JSON file next to the index, and the app reads that.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INDEX_DIR = Path(os.getenv("INDEX_DIR", REPO_ROOT / "index" / "chroma"))
COLLECTION = os.getenv("INDEX_COLLECTION", "policies")


def info_path(path: Path = INDEX_DIR, name: str = COLLECTION) -> Path:
    return Path(path) / f"{name}.build_info.json"


def write_build_info(info: dict, path: Path = INDEX_DIR, name: str = COLLECTION) -> None:
    target = info_path(path, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(info, indent=2), encoding="utf-8")


def read_build_info(path: Path | None = None, name: str | None = None) -> dict | None:
    """The build info, or None if the index hasn't been built. Reads the environment each time,
    so tests (and the app) can point INDEX_DIR elsewhere."""
    path = Path(path or os.getenv("INDEX_DIR", REPO_ROOT / "index" / "chroma"))
    name = name or os.getenv("INDEX_COLLECTION", "policies")
    try:
        return json.loads(info_path(path, name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
