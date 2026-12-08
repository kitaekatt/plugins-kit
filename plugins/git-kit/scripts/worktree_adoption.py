"""Record the linked worktrees of a source clone that git-kit never recorded."""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import worktree_migration as migration
import worktrees as wt
from worktree_config import read_object
from worktree_paths import path_identity
from worktree_pool import remote_url

if TYPE_CHECKING:
    from worktree_lifecycle import Lifecycle

# A worktree younger than this may belong to a session that is still starting; leave it for a later pass.
GRACE_SECONDS = 3600


def unrecorded_sources(obj: Lifecycle) -> list[Path]:
    """Existing source clones of this repository: the configured one and those the namespace lists."""
    listed = [obj.repo, *(Path(s["path"]) for s in read_object(obj.state / "namespace.json").get("sources", []))]
    found: dict[tuple, Path] = {}
    for path in listed:
        if path.is_symlink() or not (path / ".git").exists() or remote_url(path) != obj.url:
            continue  # A deleted or foreign clone is reported elsewhere; nothing here touches it.
        found.setdefault(path_identity(wt.project_root(path)), wt.project_root(path))
    return list(found.values())


def adopt_unrecorded(obj: Lifecycle) -> dict[str, Any]:
    """Park a record for each worktree of a source clone that has none; caller holds claim.lock.

    Parking removes nothing. The parked-record recheck then applies the usual
    safety proof, so only a clean, delivered worktree is ever retired.
    """
    live = {path_identity(Path(r["path"])) for r in obj.read_records() if r["state"] not in {"removed", "retired-duplicate"}}
    result: dict[str, Any] = {"adopted": [], "deferred": []}
    for source in unrecorded_sources(obj):
        info = {"path": str(source), "common_dir": wt.git(source, "rev-parse", "--path-format=absolute", "--git-common-dir")}
        mains = {path_identity(Path(s["path"])) for s in [info]}
        for path, origin in migration.source_worktrees(source):
            key = path_identity(path)
            if key in live or key in mains:
                continue
            marker = path / ".git"
            if not path.is_symlink() and marker.is_file() and not marker.is_symlink() and time.time() - marker.stat().st_mtime < GRACE_SECONDS:
                result["deferred"].append(str(path))
                continue
            row = {"id": f"w-{uuid.uuid4().hex}", "path": str(path.absolute()), "source_clone": info["path"],
                   "common_dir": info["common_dir"], "origins": [origin, "unrecorded"], "legacy": {}}
            record = migration.migrated_record(obj, row)
            record["migration"]["unrecorded"] = True
            record["waiting"] = "Worktree had no git-kit record; inspect blockers before adoption"
            record["safety"] = {"safe": False, "at": time.time(), "blockers": ["adopted without a record; safety check pending"]}
            record["operation"] = {"name": "adopt-unrecorded", "phase": "complete", "previous": "unrecorded", "at": time.time()}
            obj.save(record)
            live.add(key)
            result["adopted"].append({"id": record["id"], "path": row["path"], "origin": origin})
    return result
