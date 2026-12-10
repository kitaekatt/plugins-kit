"""Apply an explicitly configured maximum age to linked Git worktrees."""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import worktrees as wt
from worktree_closeout import TERMINAL, _resource_closeout
from worktree_paths import path_identity
from worktree_pool import _file_lock

if TYPE_CHECKING:
    from worktree_lifecycle import Lifecycle


def checkout_created_at(admin: Path) -> float:
    """Use registration evidence that survives edits, moves and claim renewal."""
    # Git writes commondir when it makes the linked checkout. It leaves that
    # file in place when it moves the checkout or rebuilds it from another ref.
    control = (admin / "commondir").stat()
    return getattr(control, "st_birthtime", control.st_mtime)


def _administration(source: Path) -> dict[tuple, Path]:
    common = Path(wt.git(source, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    admins = common / "worktrees"
    locations = {}
    for admin in admins.iterdir() if admins.is_dir() else ():
        gitdir = admin / "gitdir"
        if not admin.is_dir() or admin.is_symlink() or not gitdir.is_file() or gitdir.is_symlink():
            continue
        marker = admin / gitdir.read_text(encoding="utf-8").rstrip("\r\n")
        if marker.name == ".git":
            locations[path_identity(marker.parent)] = admin
    return locations


def _raise_walk_error(error: OSError) -> None:
    raise error


def _contains_nested_checkout(path: Path) -> bool:
    """Find embedded Git clones and links owned by any Git repository."""
    for directory, folders, files in os.walk(path, onerror=_raise_walk_error, followlinks=False):
        folder = Path(directory)
        if ".git" in folders:
            folders.remove(".git")
            if folder != path and (folder / ".git/HEAD").is_file():
                return True
        if folder != path and ".git" in files:
            marker = folder / ".git"
            value = marker.read_text(encoding="utf-8", errors="surrogateescape")
            if value.startswith("gitdir: "):
                return True
    return False


def _retire(obj: Lifecycle, source: Path, entry: dict, admin: Path, created: float,
            records: list[dict], commands: list[list[str]]) -> dict[str, Any]:
    from worktree_lifecycle import atomic_json

    path = Path(entry["worktree"])
    checkout_identity = path_identity(path)
    registration_identity = path_identity(admin / "commondir")
    if path.exists():
        actual = Path(wt.git(path, "rev-parse", "--absolute-git-dir"))
        if actual.resolve() != admin.resolve() or wt.git(path, "rev-parse", "HEAD") != entry["HEAD"]:
            raise ValueError("checkout registration or HEAD changed during retirement")
    head = entry["HEAD"]
    key = hashlib.sha256(f"{admin.name}\0{path}\0{created}".encode()).hexdigest()[:20]
    pin = f"refs/git-kit/recovery/age-{key}/{head}"
    wt.git(source, "update-ref", pin, head)
    if wt.git(source, "rev-parse", pin) != head:
        raise ValueError("recovery ref did not verify")

    result = {"path": str(path), "head": head, "created_at": created, "recovery": pin, "state": "removing"}
    for record in records:
        if not record.get("closeout"):
            continue
        try:
            _resource_closeout(obj, record, commands)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            # A service replacement or failed stop cannot extend the age limit.
            result.setdefault("preview_warnings", []).append(str(exc))
    for other in wt.records(source):
        if any(path_identity(parent) == checkout_identity for parent in Path(other["worktree"]).resolve().parents):
            raise ValueError("checkout contains another registered worktree")
    if path.exists() and _contains_nested_checkout(path):
        raise ValueError("checkout contains a nested Git checkout")
    if path_identity(path) != checkout_identity or path_identity(admin / "commondir") != registration_identity:
        raise ValueError("checkout or registration was replaced during retirement")
    if path.exists():
        actual = Path(wt.git(path, "rev-parse", "--absolute-git-dir"))
        if (actual.resolve() != admin.resolve() or checkout_created_at(admin) != created
                or wt.git(path, "rev-parse", "HEAD") != head):
            raise ValueError("checkout registration or HEAD changed after pinning")
    receipt = obj.state / "age-retirements" / f"{key}.json"
    atomic_json(receipt, result)
    wt.git(source, "worktree", "remove", "--force", "--force", "--", str(path))
    return _finish(obj, receipt, result, records)


def _finish(obj: Lifecycle, receipt: Path, result: dict[str, Any], records: list[dict]) -> dict[str, Any]:
    from worktree_lifecycle import atomic_json

    result["state"] = "removed"
    for record in records:
        record.update(state="removed", holder=None, worker=None, waiting=None, error=None,
                      head=result["head"], age_retirement=result)
        if policy := record.get("closeout"):
            policy.update(head=result["head"], recovery=result["recovery"])
        obj.transition(record, "age-retirement", "complete")
    atomic_json(receipt, result)
    return result


def retire_due(obj: Lifecycle, hours: int, commands: list[list[str]]) -> list[dict[str, Any]]:
    """Retire every due linked checkout in the configured source clone."""
    from worktree_config import read_object

    source = obj.source()
    cutoff = time.time() - hours * 3600
    results = []
    with _file_lock(obj.state / "claim.lock", blocking=True):
        registrations = _administration(source)
        records: dict[tuple, list[dict]] = {}
        for record in obj.read_records():
            if record["state"] not in TERMINAL:
                records.setdefault(path_identity(Path(record["path"])), []).append(record)
        entries = wt.records(source)[1:]
        registered = {path_identity(Path(entry["worktree"])) for entry in entries}
        for receipt in sorted((obj.state / "age-retirements").glob("*.json")):
            saved = read_object(receipt)
            if saved["state"] != "removing":
                continue
            path = Path(saved["path"])
            identity = path_identity(path)
            if not path.exists() and identity not in registered:
                if wt.git(source, "rev-parse", saved["recovery"]) != saved["head"]:
                    results.append({"path": str(path), "state": "blocked", "reason": "recovery ref did not verify"})
                else:
                    results.append(_finish(obj, receipt, saved, records.get(identity, [])))
        for entry in sorted(entries, key=lambda row: -len(Path(row["worktree"]).parts)):
            identity = path_identity(Path(entry["worktree"]))
            admin = registrations.get(identity)
            if admin is None:
                continue
            try:
                created = checkout_created_at(admin)
                if created <= cutoff:
                    results.append(_retire(obj, source, entry, admin, created, records.get(identity, []), commands))
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
                results.append({"path": entry["worktree"], "state": "blocked", "reason": detail.strip()})
    return results


def _size_bytes(path: Path) -> int:
    """Disk use of a checkout, counted once per inode, without following links."""
    total, seen = 0, set()
    for directory, folders, files in os.walk(path, onerror=_raise_walk_error, followlinks=False):
        for name in [*folders, *files]:
            info = os.lstat(os.path.join(directory, name))
            if (info.st_dev, info.st_ino) in seen:
                continue
            seen.add((info.st_dev, info.st_ino))
            total += getattr(info, "st_blocks", 0) * 512 or info.st_size
    return total


def _reap_blockers(path: Path, records: list[dict]) -> list[str]:
    import worktree_safety as safety

    blockers = list(safety.path_processes(path)) if path.exists() else []
    for record in records:
        if record.get("holder") and (state := safety.holder_state(record["holder"])) != "dead":
            blockers.append(f"claim {record['id']} holder is {state}")
    return blockers


def reap_aged(obj: Lifecycle, min_hours: int, *, apply: bool, commands: list[list[str]] | None = None) -> dict[str, Any]:
    """Below the disk floor only: list, and with apply retire, linked checkouts past min_hours.

    A Claude session runs this by hand; the schedule never does. Retirement is
    the same as the configured age limit (recovery ref and receipt), but a tree
    with a live process or a claim whose holder is not proven dead is skipped.
    """
    disk = obj.disk()
    if obj.disk_refusal() is None:
        raise ValueError(f"REAP_ABOVE_FLOOR: free {disk['free_percent']:.1f}% > floor {disk['floor_percent']:g}%; "
                         "reap-aged runs only while the disk is at or below the floor")
    source = obj.source()
    if apply and commands is None:
        commands = obj.clone_upstream(source).config.before_finish
    cutoff = time.time() - min_hours * 3600
    rows = []
    with _file_lock(obj.state / "claim.lock", blocking=True):
        registrations = _administration(source)
        records: dict[tuple, list[dict]] = {}
        for record in obj.read_records():
            if record["state"] not in TERMINAL:
                records.setdefault(path_identity(Path(record["path"])), []).append(record)
        for entry in sorted(wt.records(source)[1:], key=lambda row: -len(Path(row["worktree"]).parts)):
            path = Path(entry["worktree"])
            identity = path_identity(path)
            admin = registrations.get(identity)
            if admin is None:
                continue
            try:
                created = checkout_created_at(admin)
                if created > cutoff:
                    continue
                own = records.get(identity, [])
                row = {"path": str(path), "age_hours": round((time.time() - created) / 3600, 1),
                       "size_bytes": _size_bytes(path) if path.exists() else 0, "blockers": _reap_blockers(path, own)}
                if apply and row["blockers"]:
                    row["state"] = "skipped"
                elif apply:
                    row.update(_retire(obj, source, entry, admin, created, own, commands or []))
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
                row = {"path": str(path), "state": "blocked", "reason": detail.strip()}
            rows.append(row)
    return {"outcome": "applied" if apply else "dry-run", "disk": disk, "min_hours": min_hours, "worktrees": rows,
            "report": "Report these worktrees and their age, so the gap that left them can be found and closed."}
