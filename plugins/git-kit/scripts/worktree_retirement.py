"""Re-evaluate parked work under the maintenance and claim locks."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import worktree_migration as migration
import worktree_preparation as preparation
import worktree_safety as safety
import worktrees as wt
from worktree_config import read_object
from worktree_paths import case_insensitive, path_identity, registration_matches

if TYPE_CHECKING:
    from worktree_config import Pool
    from worktree_lifecycle import Lifecycle


def aliases(rows: list[dict[str, Any]], record: dict[str, Any]) -> list[str]:
    """IDs of the other snapshot records at the same path."""
    identity = path_identity(Path(record["path"]))
    return [row["id"] for row in rows if row["id"] != record["id"] and path_identity(Path(row["path"])) == identity]


def alias_in_use(obj: Lifecycle, rows: list[dict[str, Any]], record: dict[str, Any]) -> bool:
    """An alias still reports a holder or an uncertain worker. Each alias is read again by ID.

    A terminal record that keeps a holder or worker is not archived, so the live snapshot names every alias that counts.
    """
    for identifier in aliases(rows, record):
        other = obj.lookup(identifier)
        if other and (other.get("holder") or (other.get("worker") and safety.process_state(other["worker"]) != "dead")):
            return True
    return False


def trim_parked_setup(obj: Lifecycle, rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Recover disk space for spares without retiring their parked neighbors.

    ``rows`` is the caller's live-record snapshot; it is read once here when absent.
    """
    from worktree_pool import _file_lock

    result: dict[str, Any] = {"roots_removed": 0, "trimmed": [], "skipped": 0, "skip_reasons": []}
    rows = obj.read_records() if rows is None else rows
    for listed in rows:
        if listed["state"] != "parked":
            continue
        disk = obj.disk()
        if disk["free_percent"] > disk["floor_percent"]:
            break
        removed: list[str] = []
        with _file_lock(obj.state / "claim.lock", blocking=True):
            record = obj.get(listed["id"])
            if record["state"] != "parked":
                continue
            try:
                _trim_setup(obj, record, removed, rows)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                result["skipped"] += 1
                if len(result["skip_reasons"]) < 20:
                    result["skip_reasons"].append({"id": record["id"], "path": record["path"],
                                                    "reason": str(exc)[:500]})
        if removed:
            result["roots_removed"] += len(removed)
            if len(result["trimmed"]) < 20:
                result["trimmed"].append({"id": record["id"], "path": record["path"], "outputs": removed[:20]})
    return result


def _trim_setup(obj: Lifecycle, record: dict[str, Any], removed: list[str], rows: list[dict[str, Any]]) -> None:
    """Caller holds claim.lock through the evidence, journal write and removal."""
    if record.get("holder") or migration.legacy_problem(obj, record):
        return
    path = obj.record_path(record)
    marker = path / ".git"
    if not marker.is_file() or marker.is_symlink():
        return
    # Include inactive aliases if they still report a holder or uncertain worker.
    if alias_in_use(obj, rows, record):
        return
    config = obj.record_upstream(record).config.pool
    trimmed = record.get("setup", {}).get("trimmed_steps", {})
    definitions = validate_trimmed_setup(path, trimmed, config)
    for step in config.setup:
        if not any((path / name).exists() for name in step.recreate):
            continue
        roots = setup_roots(path, step.recreate)
        for name in roots:
            disk = obj.disk()
            if disk["free_percent"] > disk["floor_percent"]:
                return
            obj.unheld_path(record, rows)
            migration.process_check([record])
            steps = record.setdefault("setup", {}).setdefault("trimmed_steps", {})
            if step.id not in steps:
                # An interrupted or partial deletion also needs this setup step on adoption.
                steps[step.id] = definitions[step.id]
                obj.save(record)
            remove_setup_root(path, name)
            removed.append(name)


def validate_trimmed_setup(path: Path, trimmed: dict[str, str], config: Pool) -> dict[str, str]:
    """Restore only the replaceable scope recorded when space was reclaimed."""
    current = preparation.definitions(config)
    for step_id, definition in trimmed.items():
        if current.get(step_id) != definition:
            raise ValueError(f"Cannot restore trimmed setup step {step_id}: the setup definition changed or was removed")
    # Pool validates overlap between declared roots. Check case aliases on this filesystem too.
    if case_insensitive(path):
        roots = [Path(name.casefold()) for step in config.setup for name in step.recreate]
        if any(left.is_relative_to(right) or right.is_relative_to(left)
               for index, left in enumerate(roots) for right in roots[:index]):
            raise ValueError("Setup output roots overlap on this filesystem")
    return current


def setup_roots(path: Path, names: list[str]) -> list[str]:
    """Validate every root of a step before replacing any of them."""
    present = []
    for name in names:
        relative = Path(name)
        if relative.parts[0].casefold() == ".git":
            raise ValueError(f"Git metadata cannot be a setup output: {name}")
        target = safety.output_path(path, relative)
        if target.is_symlink() or target.is_junction():
            raise ValueError(f"Setup output is linked: {target}")
        # Case-insensitive pathspecs also protect tracked names on case-folding filesystems.
        git_name = relative.as_posix()
        scope = ["ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", f":(icase,literal){git_name}"]
        if wt.git(path, *scope):
            raise ValueError(f"Setup output contains tracked or unignored data: {target}")
        if not target.exists():
            continue
        result = subprocess.run(["git", "-C", str(path), "check-ignore", "-q", "--", git_name],
                                capture_output=True, text=True, encoding="utf-8", check=False, timeout=120)
        if result.returncode == 1 or not (target.is_dir() or target.is_file()):
            raise ValueError(f"Setup output is not an ignored file or directory: {target}")
        result.check_returncode()
        present.append(name)
    return present


def remove_setup_root(path: Path, name: str) -> None:
    """Full retirement may collapse ignored ancestors. Replace only this root."""
    target = safety.output_path(path, Path(name))
    if target.is_symlink() or target.is_junction():
        raise ValueError(f"Setup output is linked: {target}")
    if target.is_dir():
        safety.remove_directory(target)
    else:
        target.unlink()


def retire_duplicates(obj: Lifecycle, archived: list[dict[str, Any]] | None = None) -> int:
    """Retire alias records only; caller holds maintenance and claim locks.

    Removed records take part, so they come from the archive too. Only
    maintenance and migrate change archived records, so ``archived`` may be read
    before claim.lock was taken.
    """
    from worktree_lifecycle import atomic_json

    groups: dict[tuple, list[dict[str, Any]]] = {}
    stored = [*obj.read_records(), *(obj.read_archive() if archived is None else archived)]
    for record in stored:
        if record["state"] != "retired-duplicate":
            groups.setdefault(path_identity(Path(record["path"])), []).append(record)
    retired = 0
    for group in groups.values():
        if len(group) < 2 or any(r.get("holder") or (r.get("worker") and safety.process_state(r["worker"]) != "dead") for r in group):
            continue
        path = Path(group[0]["path"])
        common = None
        if path.is_dir() and not path.is_symlink() and (path / ".git").exists() and not (path / ".git").is_symlink():
            try:
                common = path_identity(Path(wt.git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")))
            except subprocess.CalledProcessError as exc:
                if exc.returncode != 128:
                    raise

        def priority(record: dict[str, Any]) -> tuple:
            origins = record.get("migration", {}).get("origins", [])
            return (common is not None and path_identity(Path(record["repo"]["common_dir"])) == common,
                    record["state"] == "removed" if not path.exists() else record["state"] != "removed",
                    "registered" in origins or "legacy-agent" in origins,
                    record["id"])

        keeper = max(group, key=priority)
        for record in group:
            if record["id"] == keeper["id"]:
                continue
            record.update(state="retired-duplicate", duplicate_of=keeper["id"], worker=None, waiting=None, error=None)
            obj.transition(record, "retire-duplicate", "complete")
            retired += 1
    # Also finish a journal write interrupted after the durable record write.
    journal_path = obj.state / "migration.json"
    journal = read_object(journal_path)
    retired_ids = {r["id"] for r in stored if r["state"] == "retired-duplicate"}
    changed = False
    for row in journal.get("candidates", []):
        if row["id"] in retired_ids and row["phase"] != "retired-duplicate":
            row["phase"] = "retired-duplicate"
            changed = True
    if changed:
        atomic_json(journal_path, journal)
    return retired


def evidence(obj: Lifecycle, record: dict[str, Any], *, recover_removed: bool = False) -> dict[str, Any]:
    from worktree_lifecycle import source_missing

    problem = source_missing(record)
    if problem:
        return {"safe": False, "at": time.time(), "blockers": [problem]}
    path = Path(record["path"])
    op = record["operation"]
    if recover_removed and not path.exists() and not path.is_symlink():
        obj.record_path(record)
        source = Path(record["repo"]["source_clone"])
        if not any(registration_matches(row, path) for row in wt.records(source)):
            # Nothing remains at the path for a removal to lose; retiring the record deletes nothing.
            ours = op.get("name") == "parked-recheck" and op.get("phase") == "reserved"
            reason = ("reserved removal completed; directory and registration absent" if ours else
                      "directory and Git registration already removed outside the lifecycle")
            return {"safe": True, "at": time.time(), "blockers": [], "absent": True, "reason": reason}
        return {"safe": False, "at": time.time(), "blockers": [
            f"worktree directory is missing but Git still registers it: {path}; restore the directory, or run "
            f"git -C {source} worktree prune to drop the stale registration and let maintenance retire the record"]}
    problem = migration.legacy_problem(obj, record)
    if problem:
        return {"safe": False, "at": time.time(), "blockers": [problem]}
    obj.record_path(record)
    return migration.evidence(obj, record) if record.get("migration") else obj.safety(record, persist=False)


def recheck_parked(obj: Lifecycle, *, exclude: set[str] | None = None, lock_each: bool = False) -> dict[str, Any]:
    """Recheck parked records; reservation and removal always run under claim.lock.

    Migration holds claim.lock for the whole call. Maintenance passes
    ``lock_each``: each record's first evidence is read without the lock, and
    an unsafe result is saved under a short lock. A record that looks safe is
    rechecked in full under the lock before any removal.
    """
    from contextlib import nullcontext

    from worktree_lifecycle import atomic_json
    from worktree_pool import _file_lock

    result: dict[str, Any] = {"rechecked": 0, "removed": 0, "still_parked": 0, "by_reason": {}}
    journal_path = obj.state / "migration.json"
    journal = read_object(journal_path)
    rows = obj.read_records()
    for listed in rows:
        if listed["state"] != "parked" or listed.get("closeout"):
            continue
        first = _unlocked_evidence(obj, listed, exclude, journal) if lock_each else None
        with _file_lock(obj.state / "claim.lock", blocking=True) if lock_each else nullcontext():
            record = obj.get(listed["id"]) if lock_each else listed
            if record["state"] != "parked":
                continue
            if first is not None and not first["safe"] and not first.get("absent") and not record.get("holder"):
                result["rechecked"] += 1
                record["safety"] = first
                record["worker"] = None
                obj.transition(record, "parked-recheck", "complete")
                _journal_row(journal, journal_path, record, atomic_json)
                blockers = first["blockers"]
            else:
                blockers = _recheck_one(obj, record, result, journal, journal_path, exclude, atomic_json, rows)
            if record["state"] == "parked":
                result["still_parked"] += 1
                for reason in {blocker.split(":", 1)[0] for blocker in blockers}:
                    result["by_reason"][reason] = result["by_reason"].get(reason, 0) + 1
    return result


def _unlocked_evidence(obj: Lifecycle, record: dict[str, Any], exclude: set[str] | None,
                       journal: dict[str, Any]) -> dict[str, Any] | None:
    """First evidence for a parked record, read on a copy; None leaves the record to the locked path."""
    worker = record.get("worker")
    if record["id"] in (exclude or set()) or record.get("holder") or (worker and safety.process_state(worker) != "dead"):
        return None
    record = {**record}
    row = next((row for row in journal.get("candidates", [])
                if row["id"] == record["id"] and row["path"] == record["path"]), None)
    if row and record.get("migration"):
        record["repo"] = {"remote": obj.url, "source_clone": row["source_clone"], "common_dir": row["common_dir"]}
    try:
        return evidence(obj, record, recover_removed=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None  # The locked path records this error with park_removal.


def _journal_row(journal: dict[str, Any], journal_path: Path, record: dict[str, Any], atomic_json) -> dict[str, Any] | None:
    """Rewrite migration.json only when the row changes: the journal can be hundreds of MB."""
    row = next((row for row in journal.get("candidates", [])
                if row["id"] == record["id"] and row["path"] == record["path"]), None)
    if row and row.get("phase") != record["state"]:
        row["phase"] = record["state"]
        atomic_json(journal_path, journal)
    return row


def _recheck_one(obj: Lifecycle, record: dict[str, Any], result: dict[str, Any], journal: dict[str, Any],
                 journal_path: Path, exclude: set[str] | None, atomic_json, rows: list[dict[str, Any]]) -> list[str]:
    """Caller holds claim.lock through reservation and removal."""
    worker = record.get("worker")
    if record["id"] in (exclude or set()):
        return record["safety"]["blockers"]
    if record.get("holder"):
        return ["holder claim remains"]
    if alias_in_use(obj, rows, record):
        return ["holder or live/uncertain worker remains on duplicate record"]
    if worker and safety.process_state(worker) != "dead":
        return ["live or uncertain worker"]
    result["rechecked"] += 1
    row = next((row for row in journal.get("candidates", [])
                if row["id"] == record["id"] and row["path"] == record["path"]), None)
    try:
        if row and record.get("migration"):
            # A prior record may have inherited the configured clone.
            # The journal mapping still has to pass live Git validation.
            record["repo"] = {"remote": obj.url, "source_clone": row["source_clone"], "common_dir": row["common_dir"]}
        record["safety"] = evidence(obj, record, recover_removed=True)
        if record["safety"].get("absent"):
            record.update(state="removed", waiting=None, error=None)
        elif record["safety"]["safe"]:
            record["worker"] = safety.process_identity(os.getpid())
            obj.transition(record, "parked-recheck", "reserved")
            # Re-read Git, ignored outputs and process evidence after
            # persisting the reservation, just as migration does.
            record["safety"] = evidence(obj, record)
            migration.process_check([record])
            if record["safety"]["safe"]:
                path = Path(record["path"])
                safety.remove_outputs(path, record["safety"]["reproducible"])
                wt.git(Path(record["repo"]["source_clone"]), "worktree", "remove", str(path))
                record.update(state="removed", waiting=None, error=None)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        obj.park_removal(record, exc)
    if record["state"] == "removed":
        result["removed"] += 1
    record["worker"] = None
    obj.transition(record, "parked-recheck", "complete")
    _journal_row(journal, journal_path, record, atomic_json)
    return record["safety"]["blockers"]
