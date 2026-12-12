"""User-only disk floor for new worktrees and clones. Stdlib only: the creation hook imports it before any venv."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any


def home_config() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def read_object(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return data


def user_disk_floor() -> float:
    """The user layer alone sets the free-space floor below which nothing new is created."""
    floor: float = 10
    for name in ("bootstrap.json", "bootstrap.local.json"):
        value = read_object(home_config() / name).get("git_kit", {}).get("worktrees", {})
        if "disk_floor_percent" in value:
            floor = value["disk_floor_percent"]
    if isinstance(floor, bool) or not isinstance(floor, (int, float)) or not 0 <= floor <= 100:
        raise ValueError("user git_kit.worktrees.disk_floor_percent must be between 0 and 100")
    return float(floor)


def free_percent(path: Path) -> float:
    """Free space on the filesystem that holds path, or its nearest existing parent."""
    while not path.exists() and path != path.parent:
        path = path.parent
    usage = shutil.disk_usage(path)
    return usage.free * 100 / usage.total


def floor_refusal(free: float, floor: float) -> str | None:
    """The refusal for a new worktree or clone, or None when the disk has room."""
    if free > floor:
        return None
    script = Path(__file__).with_name("worktrees.py")
    return (f"DISK_BELOW_FLOOR: free {free:.1f}% <= floor {floor:g}%; no new worktree or clone is created "
            "until disk space is freed (user git_kit.worktrees.disk_floor_percent). To free space from a Claude "
            f"session, run {script} reap-aged --min-hours 72 --repo <source clone> (a dry run; add --apply to "
            "retire unused worktrees older than 72 h), and report which worktrees were old so the gap that "
            "left them can be found. Do not work around this limit: make no clone, copy or checkout in another "
            "place. If reap-aged frees nothing, stop and ask the user how to free disk space")
