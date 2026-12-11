"""Stored record format: bounded evidence, and terminal records outside the live set.

A saved record never holds a long evidence list, and a migration journal row
keeps its phase but no safety evidence (the record holds that). A list
longer than ``SAMPLE_LIMIT`` is stored as ``{"count", "sample", "sha256"}``:
its length, the first ``SAMPLE_LIMIT`` items in canonical order, and the digest
of the canonical full list. The operation that computed the evidence keeps the
full list in memory; nothing deletes from a stored list.

Format 2 also moves ``removed`` and ``retired-duplicate`` records without a
holder or worker from ``records/`` to ``archive/``. ``convert`` brings older state to format 2.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from worktree_config import read_object

if TYPE_CHECKING:
    from worktree_lifecycle import Lifecycle

SAMPLE_LIMIT = 20
TERMINAL = frozenset({"removed", "retired-duplicate"})
FORMAT_FILE = "records-format.json"
FORMAT_VERSION = 2
UNIQUE_PREFIX = "unique ignored data must be preserved: "
_COMPACT_KEYS = frozenset({"count", "sample", "sha256"})


def canonical(item: Any) -> str:
    return json.dumps(item, sort_keys=True, separators=(",", ":"))


def digest(values: list[Any]) -> str:
    """sha256 of the sorted canonical JSON items, joined by newlines."""
    return hashlib.sha256("\n".join(sorted(canonical(item) for item in values)).encode()).hexdigest()


def is_compact(value: Any) -> bool:
    return isinstance(value, dict) and set(value) == _COMPACT_KEYS


def compact_list(value: Any) -> Any:
    """A list longer than SAMPLE_LIMIT becomes count, sorted sample and digest; other values are unchanged."""
    if not isinstance(value, list) or len(value) <= SAMPLE_LIMIT:
        return value
    ordered = sorted(value, key=canonical)
    return {"count": len(value), "sample": ordered[:SAMPLE_LIMIT], "sha256": digest(value)}


def archived(record: dict[str, Any]) -> bool:
    """A terminal record with no holder or worker lives in the archive.

    One that still names a holder or worker stays in records/, so the alias
    checks that read only live records still see it.
    """
    return record["state"] in TERMINAL and not record.get("holder") and not record.get("worker")


def unique_blocker(unique: list[str]) -> str:
    """The blocker for unique ignored data: the full list when short, else count, digest and sample."""
    compact = compact_list(unique)
    if not is_compact(compact):
        return f"{UNIQUE_PREFIX}{unique}"
    return (f"{UNIQUE_PREFIX}{compact['count']} paths (sha256 {compact['sha256']}); "
            f"first {SAMPLE_LIMIT}: {compact['sample']}")


# git-kit 0.75 cut long stored text in place (summarize_evidence): already bounded, list incomplete.
_SUMMARIZED_TEXT = re.compile(r"\.\.\. \(\d+ characters; full text in record_file\)\Z")


def _blocker(text: Any) -> Any:
    """Re-render an old unique-ignored blocker that embeds the full list; other unparseable text raises."""
    if (not isinstance(text, str) or not text.startswith(UNIQUE_PREFIX) or not text[len(UNIQUE_PREFIX):].startswith("[")
            or _SUMMARIZED_TEXT.search(text)):
        return text
    return unique_blocker(ast.literal_eval(text[len(UNIQUE_PREFIX):]))


def compact_evidence(evidence: Any) -> Any:
    """Compact every list of an evidence object except ``blockers``, whose texts are bounded instead."""
    if not isinstance(evidence, dict):
        return evidence
    return {key: [_blocker(text) for text in value] if key == "blockers" and isinstance(value, list)
            else compact_list(value) for key, value in evidence.items()}


def _with_safety(value: dict[str, Any]) -> dict[str, Any]:
    """A copy whose ``safety`` and legacy ``safety`` are compact."""
    result = {**value, "safety": compact_evidence(value["safety"])} if isinstance(value.get("safety"), dict) else dict(value)
    legacy = value.get("legacy")
    if isinstance(legacy, dict) and isinstance(legacy.get("safety"), dict):
        result["legacy"] = {**legacy, "safety": compact_evidence(legacy["safety"])}
    return result


def compact_record(record: dict[str, Any]) -> dict[str, Any]:
    """The stored form of a record; the argument is not changed."""
    result = _with_safety(record)
    discard = record.get("discard")
    if isinstance(discard, dict) and isinstance(discard.get("proposal"), dict) and "lost_work" in discard["proposal"]:
        proposal = discard["proposal"]
        result["discard"] = {**discard, "proposal": {**proposal, "lost_work": compact_evidence(proposal["lost_work"])}}
    if isinstance(record.get("migration"), dict):
        result["migration"] = _with_safety(record["migration"])
    return result


def compact_row(row: dict[str, Any]) -> dict[str, Any]:
    """The stored form of a migration journal candidate: no safety evidence, compact legacy evidence."""
    return {key: value for key, value in _with_safety(row).items() if key != "safety"}


def _identity(path: Path) -> tuple[int, int, int] | None:
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_ino, info.st_size, info.st_mtime_ns


def convert(obj: Lifecycle) -> dict[str, Any] | None:
    """Bring state written before format 2 to it; None when it already is.

    The caller holds the maintenance lock. Every writer of ``migration.json``
    (maintenance and migrate) holds it too, so the journal is rewritten without
    claim.lock. Each record is converted under its own short claim.lock hold.
    A rerun changes nothing: compaction and archiving are idempotent.
    """
    from worktree_lifecycle import atomic_json, stored_record
    from worktree_pool import _file_lock

    marker = obj.state / FORMAT_FILE
    if read_object(marker).get("version") == FORMAT_VERSION:
        return None
    result = {"compacted": 0, "archived": 0, "journal": False}
    journal_path = obj.state / "migration.json"
    journal = read_object(journal_path)
    if journal.get("candidates"):
        rows = [compact_row(row) for row in journal["candidates"]]
        if rows != journal["candidates"]:
            atomic_json(journal_path, {**journal, "candidates": rows})
            result["journal"] = True
    for path in sorted((obj.state / "records").glob("*.json")):
        # Parse and compact a large old record before the lock; under it, only an
        # unchanged file (same inode, size and mtime) is written from that work.
        seen = _identity(path)
        record = stored_record(path)
        compact = compact_record(record) if record is not None else None
        with _file_lock(obj.state / "claim.lock", blocking=True):
            if _identity(path) != seen:
                record = stored_record(path)
                compact = compact_record(record) if record is not None else None
            if record is None:
                continue  # Archived since the listing.
            if archived(record):
                obj.save(compact)
                result["archived"] += 1
            elif compact != record:
                obj.save(compact)
                result["compacted"] += 1
    atomic_json(marker, {"version": FORMAT_VERSION})
    return result
