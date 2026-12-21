"""Opt-in take/work/push/reuse transactions shared by all clones of a remote."""

from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Callable

import worktrees as wt
from bootstrap_guard import data_dir
from worktree_config import (SETTINGS_FILE, Pool, Settings, Step, floor_refusal, free_percent, home_config, inventory_api, load, read_object, require_enabled,
                             require_install, upstream_of, validate_config)
from worktree_pool import PoolEmpty, _file_lock, remote_url, repo_identity
from worktree_paths import path_identity, registration_matches
import worktree_safety as safety
import worktree_extensions as extensions
import worktree_discard as discard_work
import worktree_cow as cow
import worktree_preparation as preparation
import worktree_closeout as closeout
import worktree_records as records

ERRORS = (OSError, ValueError, subprocess.SubprocessError)
# A full checkout of a large repository (Afterplay: 35k files, 6 GB) takes minutes under load.
CHECKOUT_TIMEOUT = 1800
TEXT_LIMIT = 500  # Characters of one stored text that status output keeps.
SUMMARIZED = ("safety", "discard", "error")  # Record fields that hold unbounded evidence.
STABLE_POOL_WAIT_SECONDS = 120


class SparePreparationFailed(ValueError):
    """The worktree failed before a claim was ready to hand over."""


def summarize_evidence(value: Any) -> Any:
    """Bound stored evidence for output: a list, or a stored compact list,
    becomes <key>_count, except blockers, and long text is cut."""
    if isinstance(value, dict):
        summary = {}
        for key, item in value.items():
            if isinstance(item, list) and key != "blockers":
                summary[f"{key}_count"] = len(item)
            elif records.is_compact(item):
                summary[f"{key}_count"] = item["count"]
            else:
                summary[key] = summarize_evidence(item)
        return summary
    if isinstance(value, list):
        return [summarize_evidence(item) for item in value]
    if isinstance(value, str) and len(value) > TEXT_LIMIT:
        return f"{value[:TEXT_LIMIT]}... ({len(value)} characters; full text in record_file)"
    return value


def atomic_json(path: Path, value: dict[str, Any]) -> None:
    atomic_text(path, json.dumps(value, indent=2) + "\n", newline=None)


def atomic_text(path: Path, text: str, *, newline: str | None = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline=newline) as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def upstream_operation(method: Callable) -> Callable:
    """Share fetch results, including refusals, only within one operation."""
    @functools.wraps(method)
    def run(self: Lifecycle, *args: Any, **kwargs: Any) -> dict[str, Any]:
        previous = self._operation_upstreams
        if previous is None:
            self._operation_upstreams = {}
        try:
            return method(self, *args, **kwargs)
        finally:
            self._operation_upstreams = previous
    return run


def operation(method: Callable) -> Callable:
    """One request per public operation, even on refusal. Internal work stays inline."""
    method = upstream_operation(method)
    @functools.wraps(method)
    def run(self: Lifecycle, *args: Any, **kwargs: Any) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            result = method(self, *args, **kwargs)
        except ERRORS as exc:
            outcome = self.request_maintenance()
            raise ValueError(f"{method.__name__}: {exc}; maintenance: {json.dumps(outcome)}") from exc
        maintenance_started = time.perf_counter()
        result["maintenance"] = self.request_maintenance()
        if "timings" in result:
            finished = time.perf_counter()
            result["timings"].update(maintenance=finished - maintenance_started, total=finished - started)
        return result
    return run


def read_manifest(target: Path) -> dict[str, Any]:
    """Read the repository manifest; a file configure --apply cannot update raises ValueError."""
    try:
        return read_object(target)
    except ValueError as exc:
        raise ValueError(f"{target} is not valid JSON object content ({exc}); "
                         "repair or remove it before configure --apply") from exc


def current_settings(repo: Path) -> dict[str, str]:
    """Diagnose existing settings without making them a prerequisite for recovery."""
    try:
        manifest = read_manifest(repo / ".claude/bootstrap.json")
    except ValueError as exc:
        return {"status": "invalid", "message": f"Current settings are invalid; configure --apply cannot run until the file is repaired: {exc}"}
    section = manifest.get("git_kit", {})
    if not isinstance(section, dict):
        return {"status": "invalid", "message":
                "Current settings are invalid: git_kit is not an object; configure --apply replaces it "
                "with an object holding only the approved worktrees"}
    raw = section.get("worktrees")
    if raw is None:
        return {"status": "unconfigured"}
    try:
        validate_config(raw, repo)
    except ValueError as exc:
        return {"status": "invalid", "message":
                f"Current settings are invalid or legacy and will be replaced by configure --apply: {exc}"}
    return {"status": "valid"}


def replace_git_kit(text: str, expected: dict[str, Any]) -> str:
    """Replace one top-level value, or insert before the last top-level member."""
    original = json.loads(text)
    if not isinstance(original, dict):
        raise ValueError("Repository manifest must be a JSON object")
    decoder = json.JSONDecoder()

    def skip_space(index: int) -> int:
        while index < len(text) and text[index] in " \t\r\n":
            index += 1
        return index

    cursor = skip_space(0) + 1  # Opening object brace; JSON was validated above.
    members = []
    while text[skip_space(cursor)] != "}":
        key_start = skip_space(cursor)
        key, key_end = decoder.raw_decode(text, key_start)
        value_start = skip_space(skip_space(key_end) + 1)  # Colon, then value.
        _, value_end = decoder.raw_decode(text, value_start)
        members.append((key, key_start, value_start, value_end, text[cursor:key_start]))
        cursor = skip_space(value_end)
        if text[cursor] == "}":
            break
        cursor += 1  # Comma before the next member.
    value = json.dumps(expected["git_kit"])
    matches = [member for member in members if member[0] == "git_kit"]
    if matches:
        # JSON's last duplicate key is authoritative, as in read_manifest.
        _, _, start, end, _ = matches[-1]
        result = text[:start] + value + text[end:]
    elif members:
        _, start, _, _, spacing = members[-1]
        result = text[:start] + '"git_kit": ' + value + "," + spacing + text[start:]
    else:
        start = skip_space(cursor)
        result = text[:start] + '"git_kit": ' + value + text[start:]
    if json.loads(result) != expected:
        raise ValueError("Manifest text update does not match the approved object; file preserved")
    return result


def source_missing(record: dict[str, Any]) -> str | None:
    """Name a recorded source clone that no longer exists.

    Git is never run in it: without its own Git marker, ``git -C`` would fail
    or search a parent directory for some other repository.
    """
    source = Path(record["repo"]["source_clone"])
    if (source / ".git").exists():
        return None
    return f"Source clone no longer exists: {source}; record and any files preserved"


ABSENT_STATEMENT = ("Nothing remains on disk to lose: the worktree path, its source clone and that clone's "
                    "Git directory do not exist, so no files, Git registration, branch ref or commits remain "
                    "at the recorded locations. Applying discard retires the record and deletes nothing.")


def absent_scope(record: dict[str, Any]) -> dict[str, Any] | None:
    """The loss inventory of a record when nothing of it remains on disk, else None."""
    checked = {"path": record["path"], "source_clone": record["repo"]["source_clone"],
               "common_dir": record["repo"]["common_dir"]}
    if any(os.path.lexists(value) for value in checked.values()):
        return None
    return {"absent": True, "checked": checked, "files": [], "commits": [], "branch_refs": [],
            "statement": ABSENT_STATEMENT}


def require_free_agent(rows: list[dict[str, Any]], agent: str) -> None:
    """Refuse an agent ID that a live claim holds, and name that holder."""
    for row in rows:
        held = row.get("holder") or {}
        if held.get("agent") == agent:
            raise ValueError(
                f"Agent {agent} already holds a claim: session {held.get('session')}, "
                f"worktree {row.get('path')}, claim {held.get('claim')}. "
                "The --agent value is the claim ID and names the claim's branch, so it must be unique; "
                "the worktree folder is the returned path, not necessarily the --agent value; "
                "choose a different, unique --agent, for example the task name")


def configure_repository(repo: Path, approved: dict[str, Any] | None = None) -> dict[str, Any]:
    """Propose or replace settings without loading the existing lifecycle."""
    repo = wt.project_root(repo)
    require_install(repo)
    if approved is None:
        steps = []
        reruns: dict[str, list[str]] = {}
        tracked = {p for p in wt.git(repo, "ls-files", "-z").split("\0") if p}
        lockfiles = sorted(p for p in tracked if Path(p).name == "package-lock.json")
        for index, lockfile in enumerate(lockfiles):
            directory = Path(lockfile).parent
            identifier = "root" if directory == Path(".") else f"npm-{index}"
            steps.append({"id": identifier, "argv": ["npm", "ci", *(["--prefix", directory.as_posix()] if directory != Path(".") else [])],
                          "recreate": [(directory / "node_modules").as_posix()]})
            reruns[lockfile] = [identifier]
        if steps and ".nvmrc" in tracked:
            reruns[".nvmrc"] = [step["id"] for step in steps]
        steps.append({"id": "bootstrap", "argv": ["bootstrap", "run", "--project-only"],
                      "path_bound": True, "recreate": [".venv"]})
        if "uv.lock" in tracked:
            reruns["uv.lock"] = ["bootstrap"]
        return {"current_settings": current_settings(repo),
                "defaults": {"enabled": False, "pool_size": 2, "disk_floor_percent": 10},
                "proposal": {"enabled": True, "pool": {"size": 2,
                    "upstream": wt.default_upstream(repo).removeprefix("refs/remotes/"),
                    "setup": steps, "rerun_files": reruns}},
                "approval": "Review and approve the proposal, then pass that JSON file to configure --apply"}
    validate_config(approved, repo)
    # Configuration replaces approved settings without touching legacy worktrees.
    # Existing namespace identity must still match before any write.
    url = remote_url(repo)
    state = data_dir("git-kit") / "worktrees" / repo_identity(url)
    identity = read_object(state / "namespace.json")
    if identity and (identity.get("version") != 1 or identity.get("remote") != url):
        raise ValueError("Namespace remote identity collision")
    target = repo / ".claude/bootstrap.json"
    payload = read_manifest(target)
    section = payload.get("git_kit")
    payload["git_kit"] = {**section, "worktrees": approved} if isinstance(section, dict) else {"worktrees": approved}
    text = target.read_bytes().decode("utf-8") if target.exists() else "{}\n"
    atomic_text(target, replace_git_kit(text, payload))
    return {"applied": str(target), "settings": approved,
            "takes_effect": f"Lifecycle operations read git_kit.worktrees from {upstream_of(approved, repo)}:{SETTINGS_FILE}; "
                            "this change takes effect when the commit that holds it reaches that branch"}


# bootstrap_cli._wait_for_lock writes this when another bootstrap pass holds the engine lock.
LOCK_WAIT_PREFIX = "bootstrap run: another pass "


def lock_waits(log: Path, offset: int) -> list[str]:
    """A setup step's bootstrap lock-wait lines: its output in ``log`` after ``offset``."""
    with log.open("rb") as stream:
        stream.seek(offset)
        output = stream.read().decode("utf-8", errors="replace")
    return [line for line in output.splitlines() if line.startswith(LOCK_WAIT_PREFIX)]


class Lifecycle:
    def __init__(self, repo: Path) -> None:
        self.repo = wt.project_root(repo)
        self.url = remote_url(self.repo)
        inventory_api()
        self.settings = load(self.repo)
        self.namespace = wt.resolve_settings(self.repo).root / repo_identity(self.url)
        self.state = data_dir("git-kit") / "worktrees" / repo_identity(self.url)
        self._operation_upstreams: dict[Path, Settings | str] | None = None

    def gate(self, *, namespace: bool = True) -> None:
        require_install(self.repo)
        require_enabled(self.settings)
        if namespace:
            self.check_namespace()

    def check_namespace(self) -> None:
        if self.namespace.is_symlink() or self.state.is_symlink():
            raise ValueError(f"Refusing symlinked lifecycle namespace: {self.namespace}")
        for name in ("ready", ".staging"):
            self.validate_path(self.namespace / name)
        migration = read_object(self.state / "migration.json")
        if migration and migration.get("phase") != "complete":
            raise ValueError("Legacy migration is incomplete; resume worktrees.py migrate --apply before lifecycle mutation")
        identity = self.state / "namespace.json"
        if identity.exists():
            data = read_object(identity)
            if data.get("version") != 1 or data.get("remote") != self.url:
                raise ValueError(f"Namespace remote identity collision: {identity}")
        else:
            entries = set(self.namespace.iterdir()) if self.namespace.exists() else set()
            state_entries = set(self.state.iterdir()) if self.state.exists() else set()
            if entries or any(p.name != "claim.lock" for p in state_entries):
                raise ValueError(f"Legacy namespace requires migration before lifecycle mutation: {self.namespace}")

    def validate_path(self, path: Path) -> None:
        if not path.is_absolute() or not path.resolve().is_relative_to(self.namespace.resolve()):
            raise ValueError(f"Path escapes lifecycle namespace: {path}")
        for parent in (path, *path.parents):
            if parent == self.namespace.parent:
                break
            if parent.is_symlink():
                raise ValueError(f"Refusing symlink in lifecycle namespace: {parent}")

    def initialize(self) -> None:
        self.gate()
        with _file_lock(self.state / "claim.lock", blocking=True):
            self.check_namespace()
            identity = self.state / "namespace.json"
            if not identity.exists():
                self.namespace.mkdir(parents=True, exist_ok=True)
                atomic_json(identity, {"version": 1, "remote": self.url, "source_clone": str(self.repo),
                                       "common_dir": wt.git(self.repo, "rev-parse", "--path-format=absolute", "--git-common-dir")})

    def source(self) -> Path:
        data = read_object(self.state / "namespace.json")
        source = Path(data["source_clone"])
        if not source.is_dir() or remote_url(source) != self.url:
            raise ValueError(f"Recorded source clone missing or identity changed: {source}")
        if wt.git(source, "rev-parse", "--path-format=absolute", "--git-common-dir") != data["common_dir"]:
            raise ValueError("Source clone common directory changed; repair registrations before use")
        return source

    def read_records(self) -> list[dict[str, Any]]:
        """The live records. Terminal records are in the archive (read_archive).

        A record archived after the listing is skipped: it is no longer live.
        """
        return [r for p in sorted((self.state / "records").glob("*.json")) if (r := stored_record(p)) is not None]

    def read_archive(self) -> list[dict[str, Any]]:
        """Removed and retired-duplicate records. No take, status or pool-filling path reads these."""
        return [r for p in sorted((self.state / "archive").glob("*.json")) if (r := stored_record(p)) is not None]

    def record_file(self, identifier: str) -> Path:
        return self.state / "records" / f"{identifier}.json"

    def archive_file(self, identifier: str) -> Path:
        return self.state / "archive" / f"{identifier}.json"

    def output_row(self, record: dict[str, Any]) -> dict[str, Any]:
        """One record as status-like commands print it, with evidence bounded."""
        stored = self.archive_file if records.archived(record) else self.record_file
        return {**record, **{key: summarize_evidence(record[key]) for key in SUMMARIZED if key in record},
                "record_file": str(stored(record["id"]))}

    def save(self, record: dict[str, Any]) -> None:
        """Write the compact form; an archived record (records.archived) moves to archive/, any other to records/.

        The record is written where it is and then renamed, so exactly one file holds it at all times.
        """
        if not valid_id(record.get("id")):
            raise ValueError("Invalid stable worktree ID")
        live, archived = self.record_file(record["id"]), self.archive_file(record["id"])
        if live.exists() and archived.exists():
            raise ValueError(f"Duplicate stored worktree ID: {record['id']}")
        current = archived if archived.exists() else live
        target = archived if records.archived(record) else live
        atomic_json(current, records.compact_record(record))
        if current != target:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(current, target)

    def lookup(self, identifier: str) -> dict[str, Any] | None:
        """One record by ID, live or archived, reading only its own file; None when unknown."""
        if not valid_id(identifier):
            return None
        # Archiving renames records/ to archive/, so a record that leaves the first is in the second.
        for path in (self.record_file(identifier), self.archive_file(identifier)):
            record = stored_record(path)
            if record is not None:
                if record.get("id") != identifier:
                    raise ValueError(f"Record file {path} holds ID {record.get('id')}")
                return record
        return None

    def get(self, identifier: str) -> dict[str, Any]:
        record = self.lookup(identifier)
        if record is None:
            raise ValueError(f"Unknown worktree ID: {identifier}")
        return record

    def disk(self) -> dict[str, Any]:
        return {"free_percent": free_percent(self.namespace), "floor_percent": self.settings.disk_floor_percent}

    def disk_refusal(self) -> str | None:
        disk = self.disk()
        return floor_refusal(disk["free_percent"], disk["floor_percent"])

    def fresh(self) -> tuple[str, str]:
        settings = self.clone_upstream(self.source())
        return settings.upstream_ref, settings.commit

    def delivery_refs(self, config: Pool | None = None) -> list[str]:
        """Repository ``pool.delivery_refs`` plus this user's entries for the repository."""
        from worktree_config import user_delivery_refs
        if config is None and self.settings.config:
            config = self.settings.config.pool
        tracked = config.delivery_refs if config else []
        return tracked + [ref for ref in user_delivery_refs(repo_identity(self.url)) if ref not in tracked]

    @staticmethod
    def declared_outputs(config: Pool) -> list[str]:
        return [p for step in config.setup for p in step.recreate]

    def record_upstream(self, record: dict[str, Any]) -> Settings:
        """Resolve the upstream and its settings in the record's own object database."""
        try:
            return self.clone_upstream(Path(record["repo"]["source_clone"]))
        except ValueError as exc:
            record["safety"] = {"safe": False, "at": time.time(), "blockers": [str(exc)]}
            # Release clears its holder only in memory during inspection. Retain
            # durable ownership when recording a failed freshness observation.
            stored = self.lookup(record["id"])
            if stored:
                stored["safety"] = record["safety"]
                self.save(stored)
            raise

    def clone_upstream(self, source: Path) -> Settings:
        """Fetch and resolve under the lock in the database that will use the OID.

        Each fresh fetch reloads the repository settings from the fetched upstream
        commit, so the decisions that follow use settings of the commit they act on.
        """
        source = source.resolve()
        cache = self._operation_upstreams
        with _file_lock(self.state / "fetch.lock", blocking=True):
            result = cache.get(source) if cache is not None else None
            if result is None:
                try:
                    if (self.state / "namespace.json").exists():
                        self.source()  # The configured clone must still exist with its identity.
                    wt.refresh(source)
                    result = load(source)
                    require_enabled(result)
                except ERRORS as exc:
                    detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc)
                    result = f"Source clone upstream fetch/resolve failed for {source}: {exc}; {detail}"
                if cache is not None:
                    cache[source] = result
            if isinstance(result, str):
                raise ValueError(result)
            return result

    def safety(self, record: dict[str, Any], *, persist: bool = True,
               callers: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
        self.record_path(record)
        settings = self.record_upstream(record)
        config = settings.config.pool
        evidence = safety.inspect(record, settings.commit, self.declared_outputs(config), config.rebuildable, callers,
                                  self.delivery_refs(config))
        evidence["upstream_ref"] = settings.upstream_ref
        record["safety"] = evidence
        if persist:
            self.save(record)
        return evidence

    def record_path(self, record: dict[str, Any]) -> Path:
        path = Path(record["path"])
        from worktree_migration import legacy_path
        migrated = legacy_path(self, record)
        if migrated:
            if not path.is_absolute() or path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
                raise ValueError(f"Unsafe migrated worktree path: {path}")
        else:
            self.validate_path(path)
        problem = source_missing(record)
        if problem:
            raise ValueError(problem)
        source = Path(record["repo"]["source_clone"])
        if remote_url(source) != self.url or wt.git(source, "rev-parse", "--path-format=absolute", "--git-common-dir") != record["repo"]["common_dir"]:
            raise ValueError(f"Record repository identity changed: {record['id']}")
        if path.exists() and (not migrated or (path / ".git").exists()) and wt.git(path, "rev-parse", "--path-format=absolute", "--git-common-dir") != record["repo"]["common_dir"]:
            raise ValueError(f"Worktree common directory disagrees with record: {path}")
        return path

    @upstream_operation
    def migrate(self, *, apply: bool = False, clones: list[Path] | None = None) -> dict[str, Any]:
        from worktree_migration import run
        return run(self, apply=apply, clones=clones)

    def transition(self, record: dict[str, Any], name: str, phase: str, **extra: Any) -> None:
        record["operation"] = {"name": name, "phase": phase, "previous": record["state"], "at": time.time(), **extra}
        self.save(record)

    def fail(self, record: dict[str, Any], exc: BaseException) -> None:
        detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        record["error"] = {"step": record["operation"]["phase"], "reason": detail,
                           "exit": getattr(exc, "returncode", None),
                           "log": getattr(exc, "log", str(self.state / "logs" / f"{record['id']}.log"))}
        self.save(record)

    def end_claim(self, record: dict[str, Any], reason: str) -> None:
        """End a claim nobody needs; the caller holds claim.lock and saves.

        A closeout claim gets finish, the same as the finish command; the next closeout
        pass removes it only when safety allows. A plain claim parks with its files;
        last_claim lets the session's own later release succeed as a no-op.
        """
        policy = record.get("closeout")
        if policy:
            if not policy.get("requested"):
                policy.pop("delivery_head", None)
                policy.pop("portable", None)
                policy["requested"] = "finish"
            policy.pop("next_check", None)
            record["waiting"] = f"{reason}; closeout requested"
            return
        record["last_holder"] = record["holder"]
        record["last_claim"] = record["holder"]["claim"]
        record["holder"] = None
        record["state"] = "parked"
        record["waiting"] = f"{reason}; inspect preserved work before adoption"

    def park_removal(self, record: dict[str, Any], exc: BaseException) -> None:
        detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        reason = f"removal failed: {exc}; {detail}"
        record["safety"] = {**(record.get("safety") or {}), "safe": False, "at": time.time(), "blockers": [reason]}
        record.update(state="parked", worker=None, waiting=reason)
        record["operation"]["phase"] = "failed"
        self.fail(record, exc)

    def setup(self, record: dict[str, Any], selected: list[Step], config: Pool, *, exact_recreate: bool = False) -> None:
        from worktree_retirement import remove_setup_root, setup_roots

        path = self.record_path(record)
        log = self.state / "logs" / f"{record['id']}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        record["setup"]["selected"] = [s.id for s in selected]
        source = Path(record["repo"]["source_clone"])
        probe: list[str | None] = []  # One probe clone per call, made only when a step qualifies.
        for step in selected:
            self.transition(record, record["operation"]["name"], f"setup:{step.id}")
            if exact_recreate:
                for output in setup_roots(path, step.recreate):
                    remove_setup_root(path, output)
            else:
                safety.remove_outputs(path, step.recreate)
            started = time.perf_counter()
            inputs = [name for name, ids in config.rerun_files.items() if step.id in ids]
            reason = "pool.copy_on_write is false" if not config.copy_on_write else cow.source_reason(source, path, step, inputs)
            if reason is None:
                if not probe:
                    probe.append(cow.unavailable(source / inputs[0], path))
                reason = probe[0]
            waits: list[str] = []
            exit_code = 0
            with log.open("a", encoding="utf-8") as stream:
                if reason is None:
                    stream.write(f"copy-on-write {step.id}: clone {', '.join(step.recreate)} from {source}\n")
                    stream.flush()
                    for output in step.recreate:
                        cow.clone_tree(source / output, path / output)
                else:
                    stream.write(f"copy-on-write {step.id}: not used: {reason}\ncwd={path}\n$ {' '.join(step.argv)}\n")
                    stream.flush()
                    executable = shutil.which(step.argv[0])
                    if executable is None:
                        raise ValueError(f"setup {step.id}: executable missing: {step.argv[0]}; log: {log}")
                    offset = log.stat().st_size
                    exit_code = subprocess.run([executable, *step.argv[1:]], cwd=path, stdin=subprocess.DEVNULL,
                                               stdout=stream, stderr=subprocess.STDOUT).returncode
                    waits = lock_waits(log, offset)
                seconds = round(time.perf_counter() - started, 3)
                outcome = f"failed with exit {exit_code}" if exit_code else "cloned" if reason is None else "ran"
                stream.write(f"setup {step.id}: {outcome} in {seconds}s\n")
            result = {"method": "clone" if reason is None else "run", "reason": reason, "seconds": seconds}
            if waits:
                result["lock_wait"] = waits
            if exit_code:
                result["exit"] = exit_code
            # A failed step is recorded too: its lock wait may explain the failure.
            record["setup"].setdefault("steps", {})[step.id] = result
            if exit_code:
                raise subprocess.CalledProcessError(exit_code, step.argv,
                                                    stderr=f"setup {step.id} exited {exit_code}; log: {log}")
            if record.get("stable_path"):
                unusable = [output for output in step.recreate if not preparation.output_ready(path, output)]
                if unusable:
                    raise ValueError(f"setup {step.id} did not produce usable outputs {', '.join(unusable)}; log: {log}")
        record["setup"].update(built_oid=wt.git(path, "rev-parse", "HEAD"),
            definition_hash=hashlib.sha256(config.model_dump_json().encode()).hexdigest(),
            definitions=preparation.definitions(config), inputs=preparation.inputs(config, path),
            final_path_result={"path": str(path), "at": time.time(), "passed": True})
        self.save(record)

    def relocate(self, record: dict[str, Any], destination: Path, name: str) -> None:
        previous = self.record_path(record)
        self.validate_path(destination)
        if previous.exists() and path_identity(previous) == path_identity(destination):
            # Already there: a build that failed after its move to ready/ is recycled in place.
            return
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"Claim destination already exists: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        self.transition(record, name, "rename", **{"from": str(previous), "to": str(destination)})
        os.rename(previous, destination)
        wt.git(destination, "worktree", "repair")
        record["path"] = str(destination)
        self.transition(record, name, "relocated")

    def unheld_path(self, record: dict[str, Any], rows: list[dict[str, Any]] | None = None) -> Path:
        """Require an unambiguous managed target with no owner or process use.

        ``rows`` is a live-record snapshot of the caller's phase; see require_unused.
        """
        if record.get("holder"):
            raise ValueError(f"Worktree has a holder claim: {record['holder']}")
        path = self.record_path(record)
        if not path.is_dir() or registration_matches(wt.records(path)[0], path):
            raise ValueError(f"Missing target or main checkout: {path}")
        registrations = [r for r in wt.records(path) if registration_matches(r, path)]
        if len(registrations) != 1 or "locked" in registrations[0]:
            raise ValueError(f"Ambiguous or locked worktree scope: {record['id']} at {path}")
        self.require_unused(record, path_processes=safety.path_processes(path), rows=rows)
        return path

    def require_unused(self, record: dict[str, Any], *, path_processes: list[str],
                       rows: list[dict[str, Any]] | None = None) -> None:
        """One live record for the path, and no live or uncertain process evidence.

        With a ``rows`` snapshot, each record it names at the path is read again
        by ID. Only maintenance creates records, so a snapshot taken in its own
        phase names every record at the path.
        """
        from worktree_paths import path_identity
        path = Path(record["path"])
        if rows is None:
            rows = self.read_records()
        else:
            rows = [current for row in rows if path_identity(Path(row["path"])) == path_identity(path)
                    and (current := self.lookup(row["id"])) is not None]
        matches = [r for r in rows if r["state"] not in records.TERMINAL
                   and path_identity(Path(r["path"])) == path_identity(path)]
        if len(matches) != 1:
            raise ValueError(f"Ambiguous or locked worktree scope: {record['id']} at {path}")
        blockers = safety.declared_process_blockers(record)
        if record.get("worker") and safety.process_state(record["worker"]) != "dead":
            blockers.append(f"{safety.process_state(record['worker'])} worker process: {record['worker']}")
        blockers.extend(path_processes)
        if blockers:
            raise ValueError(f"Live or uncertain process blocks operation: {blockers}")

    def unheld_absent(self, record: dict[str, Any]) -> dict[str, Any] | None:
        """For a record with nothing left on disk, the same owner and process checks."""
        lost = absent_scope(record)
        if lost is not None:
            if record.get("holder"):
                raise ValueError(f"Worktree has a holder claim: {record['holder']}")
            # No directory exists for a process to use; declared processes still count.
            self.require_unused(record, path_processes=[])
        return lost

    def parked_rows(self) -> list[dict[str, Any]]:
        rows = [r for r in self.snapshot()["records"] if r["state"] == "parked"]
        for record in rows:
            record["session"] = (record.get("last_holder") or {}).get("session")
        return rows

    @operation
    def parked(self, *, session: str | None = None, task: str | None = None) -> dict[str, Any]:
        self.check_namespace()
        if session is not None and task is not None:
            raise ValueError("parked accepts either --session or --task")
        return {"parked": [r for r in self.parked_rows()
                           if (session is None or r["session"] == session)
                           and (task is None or r.get("task") == task)]}

    @operation
    def check_task_close(self, task: str, task_ref: str | None = None) -> dict[str, Any]:
        """Report unresolved work before a task changes to closed or archived."""
        self.check_namespace()
        slug = task.removeprefix("dev/tasks/")
        refs = {task, slug, f"dev/tasks/{slug}"}
        if task_ref:
            refs.add(task_ref)
        records = [r for r in self.read_records() if r.get("task") in refs
                   and r["state"] not in {"removed", "retired-duplicate"}]
        parked = [self.output_row(r) for r in records if r["state"] == "parked"]
        claimed = [self.output_row(r) for r in records
                   if r["state"] != "parked" and (r["state"] == "taken" or r.get("holder"))]
        for row in parked:
            row["session"] = (row.get("last_holder") or {}).get("session")
        return {"allowed": not (parked or claimed), "parked": parked, "claimed": claimed}

    @operation
    def discard(self, identifier: str, *, approved: dict[str, Any] | None = None, force: bool = False) -> dict[str, Any]:
        """A force flag grants nothing; only targeted user direction applies a proposal."""
        self.initialize()
        with _file_lock(self.state / "claim.lock", blocking=True):
            record = self.get(identifier)
            if record["state"] != "parked":
                raise ValueError("Discard requires a parked target without a holder claim")
            lost = self.unheld_absent(record)
            if lost is None:
                path = self.unheld_path(record)
                settings = self.record_upstream(record)
                config = settings.config.pool
                lost = discard_work.inventory(record, settings.commit, self.declared_outputs(config), config.rebuildable)
            else:
                path = Path(record["path"])
            scope = {"id": identifier, "path": str(path), "repo": record["repo"], "lost_work": lost}
            # The fingerprint covers every path; the proposal shows long lists as count, sample and digest.
            fingerprint = hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
            if approved is None:
                if force:
                    raise ValueError("Discard requires targeted user direction; --force gives no authority")
                proposal = {**scope, "lost_work": records.compact_evidence(lost), "fingerprint": fingerprint,
                            "token": f"d-{uuid.uuid4().hex}", "at": time.time()}
                record["discard"] = {"proposal": proposal, "user_direction": None, "outcome": "proposed"}
                self.save(record)
                return {"proposal": proposal}
            direction = approved.get("user_direction")
            if (not isinstance(direction, dict) or direction.get("actor") != "user" or direction.get("id") != identifier
                    or not isinstance(direction.get("text"), str) or not direction["text"].strip()):
                raise ValueError("Discard requires explicit targeted user direction (actor=user, id, text)")
            proposal = (record.get("discard") or {}).get("proposal")
            supplied = {key: value for key, value in approved.items() if key != "user_direction"}
            if not proposal or supplied != proposal or proposal.get("fingerprint") != fingerprint:
                raise ValueError("Discard proposal or target inventory changed; propose again and obtain targeted user direction")
            record["discard"].update(user_direction=direction, outcome="applying", at=time.time())
            self.transition(record, "discard", "remove")
            try:
                # Repeat ownership/process checks immediately before the approved removal.
                if lost.get("absent"):
                    if self.unheld_absent(record) != lost:
                        raise ValueError("Discard target reappeared on disk; propose again")
                else:
                    self.unheld_path(record)
                    wt.git(Path(record["repo"]["source_clone"]), "worktree", "remove", "--force", str(path))
                record.update(state="removed", worker=None, error=None)
                record["discard"].update(outcome="removed", finished=time.time())
                self.transition(record, "discard", "complete")
            except ERRORS as exc:
                record["discard"].update(outcome="incomplete", reason=str(exc), finished=time.time())
                self.fail(record, exc)
                raise ValueError(f"Discard incomplete for {identifier}; record retained: {exc}") from exc
            return {"id": identifier, "state": record["state"], "discard": record["discard"]}

    @operation
    def adopt(self, identifier: str, agent: str, session: str, *, process: dict[str, Any] | None = None,
              holder_executable: str | None = None) -> dict[str, Any]:
        from worktree_retirement import setup_roots, validate_trimmed_setup

        self.initialize()
        wt.validate_task(self.repo, agent)
        if agent in {".state", ".staging"} or not session.strip():
            raise ValueError("adopt requires a portable agent ID and a nonempty session")
        identity = safety.holder_identity(process, executable=holder_executable)
        with _file_lock(self.state / "claim.lock", blocking=True):
            record = self.get(identifier)
            if record["state"] != "parked" or record.get("holder"):
                raise ValueError(f"Adopt requires parked unheld work; winner/holder: {record.get('holder')}")
            closeout.check_adoptable(self, record)
            require_free_agent(self.read_records(), agent)
            path = self.unheld_path(record)
            config = self.record_upstream(record).config
            trimmed = record.get("setup", {}).get("trimmed_steps", {})
            selected = [step for step in config.pool.setup
                        if step.id in trimmed or (step.path_bound and not record.get("stable_path"))]
            if trimmed:
                validate_trimmed_setup(path, trimmed, config.pool)
                for step in selected:
                    setup_roots(path, step.recreate)
            destination = path if record.get("stable_path") else self.namespace / agent
            if destination != path and (destination.exists() or destination.is_symlink()):
                raise ValueError(f"Claim destination already exists: {destination}")
            record.update(holder={"agent": agent, "session": session, "claim": f"c-{uuid.uuid4().hex}",
                                  "since": time.time(), **identity}, worker=safety.process_identity(os.getpid()),
                          state="taken", last_waiting=record.get("waiting"), waiting=None)
            if record.get("closeout"):
                record["closeout"].update(claim=record["holder"]["claim"], session=session,
                                          generation=uuid.uuid4().hex)
            self.transition(record, "adopt", "reserved")
            try:
                if destination != path:
                    self.relocate(record, destination, "adopt")
                else:
                    wt.git(path, "worktree", "repair")
            except ERRORS as exc:
                record["worker"] = None
                self.fail(record, exc)
                raise ValueError(f"adopt kept claim {record['holder']['claim']}: {exc}") from exc
        try:
            # Adoption preserves the branch, commits and working files.
            if selected or not record.get("stable_path"):
                if trimmed:
                    self.setup(record, selected, config.pool, exact_recreate=True)
                else:
                    self.setup(record, selected, config.pool)
                record["setup"].pop("trimmed_steps", None)
            extensions.run(record, "after_take", config.after_take, self.state, self.save)
            path = self.record_path(record)
            record.update(branch=wt.git(path, "branch", "--show-current"), head=wt.git(path, "rev-parse", "HEAD"),
                          worker=None, error=None)
            self.transition(record, "adopt", "complete")
            return {"id": identifier, "path": record["path"], "branch": record["branch"],
                    "head": record["head"], "claim": record["holder"]["claim"], "setup": record["setup"]}
        except ERRORS as exc:
            record["worker"] = None
            self.fail(record, exc)
            raise ValueError(f"adopt kept claim {record['holder']['claim']} at {record['path']}: {exc}; log: {record['error']['log']}") from exc

    @operation
    def configure(self, approved: dict[str, Any] | None = None) -> dict[str, Any]:
        result = configure_repository(self.repo, approved)
        if approved is not None:
            # Settings stay those of the upstream ref until the change reaches it.
            self.namespace = wt.resolve_settings(self.repo).root / repo_identity(self.url)
        return result

    @operation
    def prepare_finish(self, work_id: str, ref: str, sha: str, claim: str) -> dict[str, Any]:
        return closeout.prepare(self, work_id, ref, sha, claim)

    @operation
    def reconcile_finish(self, work_id: str) -> dict[str, Any]:
        return closeout.reconcile_delivery(self, work_id)

    @operation
    def finish(self, **selection: Any) -> dict[str, Any]:
        return closeout.finish(self, **selection)

    @operation
    def take(self, agent: str, session: str, task: str | None = None, *, process: dict[str, Any] | None = None,
             holder_executable: str | None = None,
             wait_seconds: int | None = None, progress: Callable[[str], None] | None = None,
             work_id: str | None = None, purpose: str = "development") -> dict[str, Any]:
        config = load(self.repo).config
        policy = closeout.claim_policy(config.pool.closeout_hours if config and config.pool else None, work_id, purpose)
        stable_paths = bool(config and config.pool and config.pool.stable_paths)
        if wait_seconds is None:
            wait_seconds = STABLE_POOL_WAIT_SECONDS if stable_paths else 0
        if wait_seconds < 0:
            raise ValueError("--wait must be zero or more seconds")
        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                return self.take_ready(agent, session, task, process=process, stable_paths=stable_paths,
                                       policy=policy, holder_executable=holder_executable)
            except (PoolEmpty, SparePreparationFailed) as exc:
                # Handing out a ready tree is allowed below the floor; waiting for a build is not.
                refusal = self.disk_refusal()
                if refusal:
                    raise PoolEmpty(f"{refusal}; take found no ready worktree: {exc}") from exc
                if time.monotonic() >= deadline:
                    raise
                if not self.wait_for_spare(deadline, progress):
                    # Refresh the final diagnostic, or claim a spare that became ready in the meantime.
                    return self.take_ready(agent, session, task, process=process, stable_paths=stable_paths,
                                           policy=policy, holder_executable=holder_executable)

    def wait_for_spare(self, deadline: float, progress: Callable[[str], None] | None) -> bool:
        launched = self.request_maintenance()
        if launched["outcome"] == "failed":
            return False
        last = None
        while time.monotonic() < deadline:
            rows = self.read_records()
            if any(row["state"] == "ready" and not row["holder"] and not source_missing(row) for row in rows):
                return True
            worker = read_object(self.state / "maintenance.json")
            preparing = [f"{Path(row['path']).name}: {row['operation']['phase']}" for row in rows
                         if row["state"] in {"building", "recycled"}]
            failed = [f"{Path(row['path']).name}: {row['error']['step']} ({row['error']['log']})" for row in rows
                      if row["state"] == "failed" and row.get("error")]
            parts = [*preparing, *(f"failed {detail}" for detail in failed)]
            status = f"waiting for a ready worktree ({worker.get('outcome', launched['outcome'])})"
            if parts:
                status += f": {'; '.join(parts)}"
            if progress is not None and status != last:
                progress(status)
            last = status
            if worker.get("finished"):
                return False
            time.sleep(min(0.25, max(0, deadline - time.monotonic())))
        return False

    def take_ready(self, agent: str, session: str, task: str | None, *, process: dict[str, Any] | None,
                   stable_paths: bool, policy: dict[str, Any] | None = None,
                   holder_executable: str | None = None) -> dict[str, Any]:
        timings: dict[str, float] = {}
        phase_started = time.perf_counter()

        def mark(phase: str) -> None:
            nonlocal phase_started
            finished = time.perf_counter()
            timings[phase] = finished - phase_started
            phase_started = finished

        self.initialize()
        mark("initialize")
        wt.validate_task(self.repo, agent)
        if agent in {".state", ".staging"} or not session.strip():
            raise ValueError("take requires a portable agent ID and a nonempty session")
        identity = safety.holder_identity(process, executable=holder_executable)
        mark("holder")
        record = None
        with _file_lock(self.state / "claim.lock", blocking=True):
            rows = self.read_records()
            if policy:
                closeout.check_group_open(self, policy["work_id"])
            # Historical hints only. Inspecting parked paths belongs to maintenance
            # and the explicit parked/status commands, never the take fast path.
            parked = [{**r, "session": (r.get("last_holder") or {}).get("session")}
                      for r in rows if r["state"] == "parked"]
            own_parked = [r for r in parked if r["session"] == session or (task is not None and r.get("task") == task)]
            require_free_agent(rows, agent)
            # Maintenance parks a spare whose source clone was deleted; skip it until then.
            ready = [r for r in rows if r["state"] == "ready" and not r["holder"] and not source_missing(r)]
            if not ready:
                summary = self.inventory(rows)
                summary["records"] = [r for r in summary["records"] if r["state"] != "parked"]
                own_rows = [self.output_row(r) for r in own_parked]
                summary.update(parked=own_rows, other_parked_count=len(parked) - len(own_parked))
                summary["failures"] = [r["error"] for r in [*summary["records"], *own_rows] if r.get("error")]
                raise PoolEmpty(f"READY_POOL_EMPTY: {json.dumps(summary)}; use take --wait <seconds> to wait for the next ready spare")
            record = ready[0]
            stable = stable_paths or record.get("stable_path", False)
            destination = Path(record["path"]) if stable else self.namespace / agent
            if not stable and (destination.exists() or destination.is_symlink()):
                raise ValueError(f"Claim destination already exists: {destination}")
            if stable:
                record["stable_path"] = True
            record["holder"] = {"agent": agent, "session": session, "claim": f"c-{uuid.uuid4().hex}", "since": time.time(), **identity}
            record["worker"] = safety.process_identity(os.getpid())
            record["task"] = task
            if policy:
                record["closeout"] = {**policy, "claim": record["holder"]["claim"], "session": session}
            else:
                record.pop("closeout", None)
            # Reserve before rename; a crash leaves a holder and a journal.
            try:
                record["state"] = "taken"
                self.transition(record, "take", "reserved")
                if not stable:
                    self.relocate(record, destination, "take")
            except ERRORS as exc:
                self.fail(record, exc)
                raise
        mark("claim")
        handoff = False
        try:
            settings = self.record_upstream(record)
            ref, oid = settings.upstream_ref, settings.commit
            path = self.record_path(record)
            if wt.git(path, "status", "--porcelain=v1", "--untracked-files=all"):
                raise ValueError("Ready spare has uncommitted work; preserving claim")
            base = wt.git(path, "rev-parse", "HEAD")
            try:
                wt.git(path, "merge-base", "--is-ancestor", base, oid)
            except subprocess.CalledProcessError as exc:
                raise ValueError(f"Cannot prove fast-forward from {base} to fresh upstream {oid}") from exc
            self.transition(record, "take", "fast-forward")
            wt.git(path, "merge", "--ff-only", oid, env=preparation.checkout_env(record))
            mark("freshness")
            branch = f"agent/{agent}/{record['holder']['claim']}"
            wt.git(path, "checkout", "--no-track", "-b", branch, env=preparation.checkout_env(record))
            record.update(branch=branch, head=oid, upstream={"ref": ref, "oid": oid})
            mark("branch")
            config = settings.config.pool
            inputs = preparation.inputs(config, path)
            # Freeze the union before setup refreshes the recorded input blobs.
            selected = preparation.steps_to_refresh(record, config, inputs)
            timings.update(path_bound=0.0, rerun=0.0)
            for step in selected:
                started = time.perf_counter()
                self.setup(record, [step], config)
                # Overlapping selectors count once, under path_bound.
                phase = "path_bound" if step.path_bound else "rerun"
                timings[phase] += time.perf_counter() - started
            if stable and wt.git(path, "status", "--porcelain=v1", "--untracked-files=all"):
                raise ValueError("Setup left uncommitted files; preserving claim")
            if selected:
                record["setup"]["selected"] = [step.id for step in selected]
            phase_started = time.perf_counter()
            record["setup"]["inputs"] = inputs
            handoff = True
            extensions.run(record, "after_take", settings.config.after_take, self.state, self.save)
            mark("after_take")
            record["worker"] = None
            record["error"] = None
            self.transition(record, "take", "complete")
            disk = self.disk()
            mark("finalize")
            result = {"id": record["id"], "path": record["path"], "claim": record["holder"]["claim"],
                      "branch": branch, "head": oid, "disk": disk, "setup": record["setup"], "timings": timings,
                      "parked": own_parked, "other_parked_count": len(parked) - len(own_parked)}
            if policy:
                result["closeout"] = record["closeout"]
            return result
        except ERRORS as exc:
            record["worker"] = None
            if stable and not handoff:
                record.update(state="failed", holder=None)
                self.fail(record, exc)
                raise SparePreparationFailed(f"Spare {record['path']} failed before handoff: {exc}; log: {record['error']['log']}") from exc
            self.fail(record, exc)
            raise ValueError(f"take kept claim {record['holder']['claim']} at {record['path']}: {record['error']['step']}: {exc}; "
                             f"log: {record['error']['log']}; setup steps: {json.dumps(record['setup'].get('steps', {}))}") from exc

    @operation
    def release(self, claim: str) -> dict[str, Any]:
        self.initialize()
        with _file_lock(self.state / "claim.lock", blocking=True):
            rows = self.read_records()
            matches = [r for r in rows if (r.get("holder") or {}).get("claim") == claim
                       or (not r.get("holder") and r.get("last_claim") == claim)]
            if not matches:
                # A repeated release after maintenance removed the released tree.
                matches = [r for r in self.read_archive() if not r.get("holder") and r.get("last_claim") == claim]
            if len(matches) != 1:
                raise ValueError(f"Unknown or duplicate claim: {claim}")
            record = matches[0]
            if not record["holder"]:
                return {"id": record["id"], "state": record["state"]}
            if record.get("closeout"):
                raise ValueError(f"Use finish --id {record['id']} for a closeout claim")
            if record.get("worker") and safety.process_state(record["worker"]) != "dead":
                raise ValueError("Release blocked by a live or uncertain builder worker")
            self.record_path(record)
            saved = record["holder"]
            worker = safety.process_identity(os.getpid())
            record["worker"] = worker
            self.transition(record, "release", "before_release")
        try:
            # Project callbacks can inspect lifecycle state without re-entering a
            # lock held by their caller. The durable reservation retains ownership.
            extensions.run(record, "before_release", self.settings.config.before_release, self.state, self.save)
            with _file_lock(self.state / "claim.lock", blocking=True):
                record = self.get(record["id"])
                if record.get("holder") != saved or record.get("worker") != worker:
                    raise ValueError("Release holder or worker reservation changed; preserving current ownership")
                self.transition(record, "release", "safety")
                record["holder"] = None  # Clear only in memory until safety is proven.
                # The caller chain up to the holder, and the other processes of the
                # same shell command, do not block. Every other process still does;
                # maintenance has no callers and removes nothing they still use.
                evidence = self.safety(record, persist=False, callers=safety.release_callers(saved))
                if not evidence["safe"]:
                    raise ValueError(f"Release safety failed: {evidence['blockers']}")
                record.update(state="released", last_claim=claim, error=None, worker=None, head=evidence["head"])
                self.transition(record, "release", "complete")
        except ERRORS as exc:
            with _file_lock(self.state / "claim.lock", blocking=True):
                current = self.get(record["id"])
                if current.get("holder") == saved and current.get("worker") == worker:
                    current["worker"] = None
                    self.fail(current, exc)
            raise ValueError(f"release failed; current ownership preserved for claim {claim}; push outcome belongs to caller: {exc}") from exc
        return {"id": record["id"], "state": "released"}

    def snapshot(self) -> dict[str, Any]:
        rows = self.read_records()
        failures = []
        for record in rows:
            try:
                self.observe(record)
            except ERRORS as exc:
                # One broken record must not hide the others: report it in failures.
                detail = f"{exc}; {exc.stderr}" if isinstance(exc, subprocess.CalledProcessError) else str(exc)
                record["observed"] = {"git_blockers": [detail], "at": time.time()}
                failures.append({"id": record["id"], "path": record["path"], "step": "status",
                                 "reason": detail, "exit": getattr(exc, "returncode", None)})
        summary = self.inventory(rows)
        summary["failures"].extend(failures)
        return summary

    def observe(self, record: dict[str, Any]) -> None:
        """Add what status sees on disk now to one record, in memory."""
        from worktree_migration import legacy_problem
        if record["state"] in {"removed", "retired-duplicate"}:
            return
        problem = source_missing(record) or legacy_problem(self, record)
        if problem:
            record["observed"] = {"git_blockers": [problem], "at": time.time()}
            return
        path = self.record_path(record)
        if path.exists():
            record["observed"] = {"head": wt.git(path, "rev-parse", "HEAD"),
                "branch": wt.git(path, "branch", "--show-current"),
                "dirty": bool(wt.git(path, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none")),
                "holder_process": safety.holder_state(record["holder"]) if record["holder"] else None,
                "process_blockers": [*safety.path_processes(path), *safety.declared_process_blockers(record)], "at": time.time()}
            record["safety_is_historical"] = record.get("safety") is not None

    def inventory(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        """Summarize stored metadata without inspecting any worktree."""
        rows = [self.output_row(r) for r in rows]
        return {"namespace": str(self.namespace), "enabled": bool(self.settings.config and self.settings.config.enabled),
                "configured": self.settings.config is not None, "records": rows, "disk": self.disk(),
                "failures": [r["error"] for r in rows if r.get("error")],
                "worker": read_object(self.state / "maintenance.json"),
                "launcher_error": read_object(self.state / "launcher-error.json")}

    @operation
    def status(self) -> dict[str, Any]:
        self.check_namespace()
        return self.snapshot()

    def reconcile(self) -> None:
        from worktree_migration import legacy_path, legacy_problem
        for record in self.read_records():
            if record["state"] in records.TERMINAL:
                if records.archived(record):
                    self.save(record)  # A save interrupted before its archive rename left it here.
                continue
            if record.get("closeout", {}).get("removing"):
                continue  # Closeout checks its recovery ref before marking removal complete.
            pending_discard = (record["operation"].get("name") == "discard"
                               and (record.get("discard") or {}).get("outcome") == "applying")
            if record["state"] == "parked" and (record.get("holder") or not pending_discard):
                continue  # Preserve claims; only explicit discard recovery runs here.
            worker = record.get("worker")
            if worker and safety.process_state(worker) != "dead":
                continue
            op = record["operation"]
            problem = source_missing(record)
            if problem:
                # Git cannot inspect or repair this record. Keep claims; park the rest.
                if pending_discard and absent_scope(record):
                    record.update(state="removed", worker=None)
                    record["discard"].update(outcome="removed", reconciled=True, finished=time.time())
                    self.transition(record, "reconcile", "discarded record with nothing on disk")
                elif not record.get("holder") and record["state"] != "parked":
                    record["safety"] = {"safe": False, "at": time.time(), "blockers": [problem]}
                    record.update(state="parked", worker=None, waiting=problem)
                    self.save(record)
                continue
            if op.get("phase") == "rename":
                before, after = Path(op["from"]), Path(op["to"])
                if legacy_path(self, {**record, "path": str(before)}):
                    if not before.is_absolute() or before.is_symlink() or any(parent.is_symlink() for parent in before.parents):
                        raise ValueError(f"Unsafe migrated rename source: {before}")
                else:
                    self.validate_path(before)
                self.validate_path(after)
                if before != after and before.exists() == after.exists():
                    raise ValueError(f"Ambiguous interrupted rename: {record['id']}")
                path = after if after.exists() else before
                wt.git(path, "worktree", "repair")
                record["path"] = str(path)
            if legacy_problem(self, record):
                continue  # Orphaned files remain parked until explicit repair.
            path = self.record_path(record)
            registered = any(registration_matches(r, path)
                             for r in wt.records(Path(record["repo"]["source_clone"])))
            if not path.exists() and not registered:
                record.update(state="removed", holder=None, worker=None)
                if op.get("name") == "discard" and (record.get("discard") or {}).get("outcome") == "applying":
                    record["discard"].update(outcome="removed", reconciled=True, finished=time.time())
                self.transition(record, "reconcile", "never-created or already removed")
                continue
            if (record["state"] == "failed" and registered
                    and (record.get("error") or {}).get("step") == "git worktree add"
                    and self.remove_partial_build(record)):
                continue  # A build that stopped inside `git worktree add` left only a partial tree.
            if record.get("holder"):
                record["state"] = "taken"
                state = safety.holder_state(record["holder"])
                if state == "dead":
                    record["last_holder"] = record["holder"]
                    record["holder"] = None
                    record["state"] = "parked"
                    record["waiting"] = "Holder ended; inspect preserved work before adoption"
                    self.fail(record, ValueError("Interrupted claim or dead holder; files preserved"))
                elif (not worker and not (record.get("closeout") or {}).get("requested")
                      and safety.claim_idle(path, self.settings.config.pool.idle_claim_hours
                                            if self.settings.config else 0)):
                    # A live session that never released: nothing uses the worktree.
                    self.end_claim(record, "Claim idle while its session lives")
                    if record["state"] == "parked":
                        self.fail(record, ValueError("Idle claim: no process uses the worktree and nothing changed in it; files preserved"))
                elif worker:
                    self.fail(record, ValueError(f"Interrupted {op['name']}; holder claim and files preserved"))
            elif worker:
                record["state"] = "failed"
                self.fail(record, ValueError("Interrupted build/recycle; unavailable until safety reconciliation"))
            record["worker"] = None
            self.save(record)

    def missing_sources(self) -> list[dict[str, Any]]:
        """One failure line per deleted source clone; caller holds claim.lock.

        A deleted clone leaves namespace ``sources`` only when no live record
        names it. The configured source clone never leaves. Nothing on disk changes.
        """
        identity_file = self.state / "namespace.json"
        identity = read_object(identity_file)
        live = [r for r in self.read_records() if r["state"] not in {"removed", "retired-duplicate"}]
        listed = identity.get("sources", [])
        lines, kept = [], []
        for path in dict.fromkeys([*(s["path"] for s in listed), *(r["repo"]["source_clone"] for r in live)]):
            if (Path(path) / ".git").exists():
                continue
            needed = sorted(r["id"] for r in live if r["repo"]["source_clone"] == path)
            if needed or path == identity.get("source_clone"):
                reason = "Source clone no longer exists; it stays in namespace sources while these records name it"
                kept.append(path)
            else:
                reason = "Source clone no longer exists and no live record names it; dropped from namespace sources"
            lines.append({"source_clone": path, "records": needed, "reason": reason})
        remaining = [s for s in listed if (Path(s["path"]) / ".git").exists() or s["path"] in kept]
        if remaining != listed:
            atomic_json(identity_file, {**identity, "sources": remaining})
        return lines

    def new_record(self, config: Pool | None = None, rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Choose an unused path. The caller reserves it under claim.lock.

        ``rows`` is the caller's live-record snapshot, including records it created since.
        """
        identifier = f"w-{uuid.uuid4().hex}"
        source = self.source()
        stable = (config or self.settings.config.pool).stable_paths
        path = (preparation.spare_path(self.namespace, self.read_records() if rows is None else rows) if stable
                else self.namespace / ".staging" / identifier)
        return {"version": 1, "id": identifier, "repo": {"remote": self.url, "source_clone": str(source),
                "common_dir": wt.git(source, "rev-parse", "--path-format=absolute", "--git-common-dir")},
                "path": str(path), "state": "building", "stable_path": stable,
                "operation": {"name": "build", "phase": "reserved", "previous": None, "at": time.time()},
                "holder": None, "task": None, "branch": None, "head": None, "upstream": None,
                "boundary": None, "waiting": None, "setup": {}, "processes": [], "extension": None,
                "safety": None, "worker": safety.process_identity(os.getpid()), "error": None}

    def prepare(self, record: dict[str, Any], *, recycle: bool) -> None:
        if self._operation_upstreams is not None:
            # Fetch again per build: a long refill run must not build from the commit it saw at its start.
            self._operation_upstreams.pop(Path(record["repo"]["source_clone"]).resolve(), None)
        adding = False
        try:
            settings = self.record_upstream(record)
            ref, oid = settings.upstream_ref, settings.commit
            config = settings.config.pool
            stable = record.get("stable_path", False)
            if recycle:
                record["state"] = "recycled"
                if not stable:
                    self.relocate(record, self.namespace / "ready" / record["id"], "recycle")
                path = self.record_path(record)
                wt.git(path, "checkout", "--detach", oid, env=preparation.checkout_env(record))
            else:
                path = Path(record["path"])
                self.validate_path(path)
                path.parent.mkdir(parents=True, exist_ok=True)
                self.transition(record, "build", "git worktree add")
                adding = True
                from worktree_enforcement import require_managed_build
                # Serialize changes to shared Git worktree metadata. Checkout
                # hooks can still inspect claims while Git creates the spare.
                with _file_lock(self.state / "git-worktree.lock", blocking=True):
                    require_managed_build(self, record, stable_paths=config.stable_paths)
                    # Parallel builds pass the refill check together; check again right before each add.
                    refusal = self.disk_refusal()
                    if refusal:
                        raise ValueError(refusal)
                    env = preparation.checkout_env(record)
                    if not config.sparse_exclude:
                        wt.git(self.source(), "worktree", "add", "--detach", str(path), oid, env=env,
                               timeout=CHECKOUT_TIMEOUT)
                    else:
                        # Excluded paths are never written (and never smudged); the index keeps them, so commits do too.
                        wt.git(self.source(), "worktree", "add", "--no-checkout", "--detach", str(path), oid, env=env)
                        wt.git(path, "sparse-checkout", "set", "--no-cone", "/*",
                               *(f"!/{excluded}" for excluded in config.sparse_exclude))
                        wt.git(path, "checkout", "--detach", oid, env=env, timeout=CHECKOUT_TIMEOUT)
                adding = False
                # Leave the add phase: a later failure must not look like a partial tree to reconcile.
                self.transition(record, "build", "worktree added")
            record["upstream"] = {"ref": ref, "oid": oid}
            selected = (preparation.steps_to_refresh(record, config, preparation.inputs(config, path))
                        if recycle and stable else config.setup)
            if selected:
                self.setup(record, selected, config)
            if not recycle and not stable:
                self.relocate(record, self.namespace / "ready" / record["id"], "build")
                self.setup(record, [step for step in config.setup if step.path_bound], config)
            if wt.git(Path(record["path"]), "status", "--porcelain=v1", "--untracked-files=all"):
                raise ValueError("Setup left uncommitted files; cannot publish ready")
            record.update(state="ready", worker=None, error=None, head=oid, branch=None)
            self.transition(record, "build", "complete")
        except ERRORS as exc:
            record["state"] = "failed"
            record["worker"] = None
            self.fail(record, exc)
            if adding and self.remove_partial_build(record):
                raise ValueError(f"prepare {record['id']} removed its partial tree: {exc}") from exc
            raise ValueError(f"prepare {record['id']} kept {record['path']}: {exc}; log: {record['error']['log']}") from exc

    def remove_partial_build(self, record: dict[str, Any]) -> bool:
        """Remove a tree whose build stopped while Git created it (callers check that).

        Nobody took it and no setup ran, so it holds no work. A killed add leaves it
        locked "initializing" with an empty index; "--force --force" removes it.
        """
        op = record["operation"]
        if op.get("name") != "build" or record.get("holder"):
            return False
        path = Path(record["path"])
        source = Path(record["repo"]["source_clone"])
        if not any(registration_matches(r, path) for r in wt.records(source)):
            return False
        wt.git(source, "worktree", "remove", "--force", "--force", "--", str(path))
        record.update(state="removed", worker=None)
        self.transition(record, "build", "partial tree removed")
        return True

    def maintain(self, *, closeouts_only: bool = False) -> dict[str, Any]:
        self.initialize()
        from worktree_migration import legacy_problem
        from worktree_enforcement import maintenance_lock
        with maintenance_lock(self) as held:
            if not held:
                return {"outcome": "already active", "built": []}
            worker = {"outcome": "running", **safety.process_identity(os.getpid()), "at": time.time()}
            # The launcher holds launch.lock while recording the accepted child.
            # This handshake prevents a fast child outcome being overwritten.
            with _file_lock(self.state / "launch.lock", blocking=True):
                atomic_json(self.state / "maintenance.json", worker)
            result: dict[str, Any] = {"outcome": "complete", "built": [], "recycled": [], "removed": []}
            recycled = []
            previous_upstreams = self._operation_upstreams
            if previous_upstreams is None:
                self._operation_upstreams = {}
            try:
                converted = records.convert(self)
                if converted is not None:
                    result["records_format"] = converted
                approved = self.clone_upstream(self.source()).config
                config = approved.pool
                if config.max_checkout_hours is not None:
                    from worktree_age import retire_due
                    result["age_retirement"] = retire_due(self, config.max_checkout_hours, approved.before_finish)
                    if any(row["state"] == "blocked" for row in result["age_retirement"]):
                        result["outcome"] = "failed"
                if closeouts_only:
                    result["closeouts"] = closeout.run_due(self, config)
                    atomic_json(self.state / "maintenance.json", {**worker, **result, "finished": time.time()})
                    return result
                # Only maintenance and migrate change archived records, so this read
                # outside claim.lock stays current for duplicate retirement.
                archived = self.read_archive()
                with _file_lock(self.state / "claim.lock", blocking=True):
                    from worktree_adoption import adopt_unrecorded
                    from worktree_retirement import retire_duplicates
                    result["unrecorded"] = adopt_unrecorded(self)
                    result["duplicates_retired"] = retire_duplicates(self, archived)
                    self.reconcile()
                    from worktree_retirement import recheck_parked
                    parked_ids = {r["id"] for r in self.read_records() if r["state"] == "parked"}
                if config.closeout_hours is not None:
                    result["closeouts"] = closeout.run_due(self, config)
                # Each parked tree takes claim.lock itself, so take, release and status wait for one tree, not all.
                result["parked_recheck"] = recheck_parked(self, lock_each=True)
                result["removed"] = [identifier for identifier in sorted(parked_ids)
                                     if (self.lookup(identifier) or {}).get("state") == "removed"]
                with _file_lock(self.state / "claim.lock", blocking=True):
                    missing = self.missing_sources()
                    if missing:
                        result.setdefault("failures", []).extend(missing)
                from worktree_migration import orphan_directories
                result["orphan_directories"] = orphan_directories(self, archived)
                # One snapshot for this phase: each record is read again by ID under the
                # lock, and the spare count changes only through this loop's recycling
                # (a concurrent take can only lower it, which removes instead of recycling).
                rows = self.read_records()
                ready = sum(r["state"] in {"ready", "building", "recycled"} for r in rows)
                for record in rows:
                    if record["state"] in {"ready", "taken", "removed", "retired-duplicate", "building", "recycled", "parked"}:
                        continue
                    if record.get("closeout"):
                        continue
                    with _file_lock(self.state / "claim.lock", blocking=True):
                        record = self.get(record["id"])
                        if record["holder"]:
                            continue
                        if legacy_problem(self, record):
                            continue
                        try:
                            evidence = self.safety(record)
                        except ERRORS as exc:
                            detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc)
                            record["safety"] = {"safe": False, "at": time.time(),
                                                "blockers": [f"safety evidence unavailable: {exc}; {detail}"]}
                            record["state"] = "parked"
                            self.save(record)
                            continue
                        if not evidence["safe"]:
                            continue
                        record["worker"] = safety.process_identity(os.getpid())
                        self.transition(record, "recycle" if ready < config.size else "remove", "reserved")
                        if ready < config.size:
                            ready += 1
                            record["state"] = "recycled"
                            if config.stable_paths and not record.get("migration"):
                                record["stable_path"] = True
                            self.save(record)
                            recycle = True
                        else:
                            try:
                                # Reservation is durable before the final safety observation.
                                if not self.safety(record)["safe"]:
                                    record.update(state="parked", worker=None)
                                    self.save(record)
                                    continue
                                path = self.record_path(record)
                                safety.remove_outputs(path, record["safety"]["reproducible"])
                                wt.git(Path(record["repo"]["source_clone"]), "worktree", "remove", str(path))
                            except ERRORS as exc:
                                self.park_removal(record, exc)
                                result.setdefault("failures", []).append({"id": record["id"], **record["error"]})
                                continue
                            record.update(state="removed", worker=None)
                            self.transition(record, "remove", "complete")
                            result["removed"].append(record["id"])
                            recycle = False
                    if recycle:
                        recycled.append(record)
                self.fill_pool(recycled, result, config)
                atomic_json(self.state / "maintenance.json", {**worker, **result, "finished": time.time()})
                return result
            except ERRORS as exc:
                atomic_json(self.state / "maintenance.json", {**worker, "outcome": "failed", "reason": str(exc), "finished": time.time()})
                raise
            finally:
                self._operation_upstreams = previous_upstreams

    def fill_pool(self, recycled: list[dict[str, Any]], result: dict[str, Any], config: Pool) -> None:
        """Keep a bounded number of setup jobs active, publishing each independently."""
        from worktree_retirement import trim_parked_setup

        workers = min(config.build_workers, config.size)
        pending: dict[Future[None], tuple[str, bool]] = {}
        failed = 0
        trimmed = False
        # Read once per finished build, never per slot; records this pass creates are appended.
        rows = self.read_records()
        with ThreadPoolExecutor(max_workers=workers) as executor:
            while True:
                while len(pending) < workers:
                    if recycled:
                        record, recycle = recycled.pop(0), True
                    else:
                        reserved = {identifier for identifier, _ in pending.values()}
                        occupied = sum(row["id"] in reserved or row["state"] in {"ready", "building", "recycled"}
                                       for row in rows)
                        if occupied + failed >= config.size:
                            break
                        disk = self.disk()
                        disk["blocked"] = floor_refusal(disk["free_percent"], disk["floor_percent"]) is not None
                        result["disk"] = disk
                        if disk["blocked"]:
                            if not pending and not trimmed:
                                result["parked_trim"] = trim_parked_setup(self, rows)
                                trimmed = True
                                continue
                            break
                        with _file_lock(self.state / "claim.lock", blocking=True):
                            record, recycle = self.new_record(config, rows), False
                            self.save(record)
                        rows.append(dict(record))
                    future = executor.submit(self.prepare, record, recycle=recycle)
                    pending[future] = (record["id"], recycle)
                if not pending:
                    return
                complete, _ = wait(pending, return_when=FIRST_COMPLETED)
                rows = self.read_records()
                for future in complete:
                    identifier, recycle = pending.pop(future)
                    try:
                        future.result()
                    except ERRORS as exc:
                        # The failed record still takes a slot for this pass. Report
                        # its failure while other records keep preparing.
                        failed += 1
                        result["outcome"] = "failed"
                        result.setdefault("failures", []).append({"id": identifier, "reason": str(exc)})
                    else:
                        result["recycled" if recycle else "built"].append(identifier)

    def request_maintenance(self) -> dict[str, Any]:
        if not self.settings.config or not self.settings.config.enabled:
            return {"outcome": "disabled or unconfigured"}
        try:
            self.initialize()
            with _file_lock(self.state / "launch.lock", blocking=True):
                previous = read_object(self.state / "maintenance.json")
                if previous.get("outcome") in {"starting", "running"} and safety.process_state(previous) != "dead":
                    return {"outcome": "already active", "worker": previous}
                log = self.state / "maintenance.log"
                kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
                with log.open("a", encoding="utf-8") as stream:
                    child = subprocess.Popen([sys.executable, str(_maintenance_script()),
                        "maintenance", "--repo", str(self.repo)], cwd=self.repo, stdin=subprocess.DEVNULL,
                        stdout=stream, stderr=stream, **kwargs)
                    identity = safety.process_identity(child.pid)
                    atomic_json(self.state / "maintenance.json", {"outcome": "starting", **identity, "log": str(log)})
                return {"outcome": "started", **identity, "log": str(log)}
        except ERRORS as exc:
            # A rejected gate never creates a namespace merely to log its refusal.
            outcome = {"outcome": "failed", "reason": str(exc)}
            if (self.state / "namespace.json").exists():
                atomic_json(self.state / "launcher-error.json", outcome)
            return outcome


def stored_record(path: Path) -> dict[str, Any] | None:
    """One record file, or None when it no longer exists (a concurrent save renamed it)."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return data


def valid_id(identifier: Any) -> bool:
    """A stable worktree ID: it names a file under the state directory, so it cannot hold a path."""
    return (isinstance(identifier, str) and identifier.startswith("w-")
            and all(c in "w-0123456789abcdef" for c in identifier))


def _maintenance_script() -> Path:
    """The installed git-kit runs maintenance, so a session on an older version gets current fixes."""
    registry = Path.home() / ".claude/plugins/installed_plugins.json"
    if registry.is_file():
        for entry in json.loads(registry.read_text(encoding="utf-8")).get("plugins", {}).get("git-kit@plugins-kit", []):
            script = Path(entry["installPath"]) / "scripts/worktrees.py"
            if script.is_file():
                return script
    return Path(__file__).with_name("worktrees.py")


def claim_for_agent(obj: Lifecycle, agent: str) -> str:
    """The live claim of a take --agent value; release re-validates it under claim.lock."""
    claims = [r["holder"]["claim"] for r in obj.read_records() if (r.get("holder") or {}).get("agent") == agent]
    if len(claims) != 1:
        raise ValueError(f"No single live claim for agent {agent}: {len(claims)} found")
    return claims[0]


def release(repo: Path, claim: str) -> dict[str, Any]:
    """A full-push caller invokes this after delivery, from any directory."""
    return Lifecycle(repo).release(claim)
