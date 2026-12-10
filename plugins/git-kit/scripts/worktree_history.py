"""Move bulky worktree history out of the files that every lifecycle pass reads.

The migration journal and the records of removed worktrees once kept full safety
evidence (megabytes per tree). No live decision reads it: a terminal record is
never removed again, and the journal is read only for its phases and paths. This
module keeps the full files as hard-linked archives and leaves summaries in place.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from worktree_config import read_object

if TYPE_CHECKING:
    from worktree_lifecycle import Lifecycle

TERMINAL = ("removed", "retired-duplicate")


def _archive(source: Path, archive: Path) -> None:
    """Keep the current file content at archive. The caller then replaces source with
    a new file (atomic_json gives a new inode), so the link keeps the old content."""
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive.exists():
        if not os.path.samefile(source, archive):
            raise ValueError(f"History archive already holds a different file: {archive}")
        return
    os.link(source, archive)


def compact_history(obj: Lifecycle) -> dict[str, Any]:
    """Idempotent. The caller holds claim.lock."""
    from worktree_lifecycle import SUMMARIZED, atomic_json, summarize_evidence

    result: dict[str, Any] = {"journal_archived": False, "records_archived": []}
    journal_path = obj.state / "migration.json"
    journal = read_object(journal_path)
    if any("safety" in row for row in journal.get("candidates", [])):
        identity = os.stat(journal_path)
        _archive(journal_path, obj.state / "migration-history" / f"migration-{identity.st_ino}-{identity.st_mtime_ns}.json")
        for row in journal["candidates"]:
            row.pop("safety", None)
        atomic_json(journal_path, journal)
        result["journal_archived"] = True
    for path in sorted((obj.state / "records").glob("*.json")):
        record = read_object(path)
        if record.get("state") not in TERMINAL:
            continue
        summary = {key: summarize_evidence(record[key]) for key in SUMMARIZED if key in record}
        if all(record[key] == value for key, value in summary.items()):
            continue
        _archive(path, obj.state / "records-history" / path.name)
        obj.save({**record, **summary})
        result["records_archived"].append(record["id"])
    return result
