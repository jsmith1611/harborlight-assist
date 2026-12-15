"""How much memory the container uses, for /health (R-7: the free plan allows 512 MB).

Render limits the whole container (the web app plus the MCP server it starts), and Linux keeps
that total in the container's "cgroup" files. Reading them gives the exact number the limit is
checked against, with no extra package and no paid metrics plan.

Two layouts exist: cgroup v2 (one folder) and the older v1 (a memory/ subfolder). Whichever is
found is used. On Windows or macOS neither exists, and the function returns None.
"""

from __future__ import annotations

from pathlib import Path

CGROUP = Path("/sys/fs/cgroup")

# (current use, peak use, limit) file names for each layout.
LAYOUTS = (
    ("memory.current", "memory.peak", "memory.max"),  # v2
    (
        "memory/memory.usage_in_bytes",
        "memory/memory.max_usage_in_bytes",
        "memory/memory.limit_in_bytes",
    ),  # v1
)


def _mb(path: Path) -> int | None:
    """The number in a cgroup file, in MB. None if missing or 'max' (no limit)."""
    try:
        text = path.read_text().strip()
    except OSError:
        return None
    return round(int(text) / 1024 / 1024) if text.isdigit() else None


def container_memory(root: Path = CGROUP) -> dict[str, int | None] | None:
    """{"current_mb", "peak_mb", "limit_mb"} for this container, or None off Linux."""
    for current, peak, limit in LAYOUTS:
        used = _mb(root / current)
        if used is not None:
            return {"current_mb": used, "peak_mb": _mb(root / peak), "limit_mb": _mb(root / limit)}
    return None
