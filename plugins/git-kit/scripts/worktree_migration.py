"""Journaled cutover of legacy worktrees, with no implicit discard or branch deletion."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Any

import worktree_processes as procs
import worktrees as wt
import worktree_safety as safety
from worktree_config import read_object
from worktree_pool import _file_lock, remote_url
from worktree_paths import path_identity, registration_matches

if TYPE_CHECKING:
    from worktree_lifecycle import Lifecycle


def claude_command(executable: str, command: str | None) -> bool:
    """Identify the native Claude executable or its Node/Bun CLI entry point."""
    command = command or ""  # None: a sandbox hid the argv; the executable alone decides.
    names = {"claude", "claude.exe", "claude-code", "claude-code.exe"}
    if re.search(r"/Claude\.app/Contents/", executable):
        return False  # The desktop app shell and its helpers; its Code sessions run a separate CLI.
    name = re.split(r"[/\\]", executable.strip())[-1].lower()
    if name in names:
        return True
    # The census joins argv without shell escaping. Literal quotes in an unrelated
    # process argument are valid and must not turn the census into a parse error.
    first_match = re.match(r'^\s*(?:"([^"]+)"|(\S+))', command)
    first = re.split(r"[/\\]", next((s for s in first_match.groups() if s), ""))[-1].lower() if first_match else ""
    if first in names:
        return True
    if name not in {"node", "node.exe", "bun", "bun.exe", "nodejs"}:
        return False
    arguments = command[first_match.end():].lstrip() if first_match else ""
    if re.match(r"(?:-e|--eval|-p|--print)(?:\s|=|$)", arguments):
        return False
    return bool(re.search(r'(?:^|[/\\])@anthropic-ai[/\\]claude-code[/\\](?:cli|index)\.(?:[cm]?js)(?:[\s\"\']|$)', arguments))


def claude_processes() -> list[dict[str, Any]]:
    """Inspect live process names and argv. A failed census refuses cutover."""
    if os.name == "nt":
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
            "@(Get-CimInstance Win32_Process | Select-Object ProcessId,Name,CommandLine) | ConvertTo-Json -Compress"],
            capture_output=True, text=True, check=True, timeout=30)
        rows = json.loads(result.stdout)
        if not isinstance(rows, list):
            raise ValueError("Claude process check returned an invalid process census")
        return [{"pid": row["ProcessId"], "executable": row["Name"], "command": row.get("CommandLine") or ""}
                for row in rows if claude_command(row["Name"], row.get("CommandLine") or "")]
    rows = procs.table()
    hidden = [row["pid"] for row in rows if row["command"] is None]
    if hidden:
        raise ValueError(f"Claude process check cannot read the command lines of pids {hidden[:5]} "
                         f"({len(hidden)} hidden, for example by a sandbox)")
    return [{"pid": row["pid"], "executable": row["executable"], "command": row["command"]}
            for row in rows if claude_command(row["executable"], row["command"])]


def claude_file_evidence(pids: set[int]) -> tuple[dict[int, list[Path]], dict[int, str | None], list[str]]:
    """Read all selected macOS processes once, including cwd in the same query."""
    paths: dict[int, list[Path]] = {pid: [] for pid in pids}
    cwds: dict[int, str | None] = {pid: None for pid in pids}
    executable = safety.shutil.which("lsof")
    if not executable:
        return paths, cwds, ["uncertain process evidence: lsof is unavailable"]
    try:
        # f identifies cwd without a second, per-pid `lsof -d cwd` query.
        result = subprocess.run([executable, "-nP", "-Fpnf", "-a", "-p", ",".join(str(pid) for pid in sorted(pids))],
                                capture_output=True, text=True, check=False, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return paths, cwds, [f"uncertain process evidence: {exc}"]
    if result.returncode != 0 or result.stderr.strip():
        return paths, cwds, [f"uncertain process evidence: {result.stderr.strip() or result.returncode}"]
    pid, descriptor = None, None
    for line in result.stdout.splitlines():
        if line.startswith("p"):
            pid, descriptor = int(line[1:]), None
        elif line.startswith("f"):
            descriptor = line[1:]
        elif line.startswith("n") and pid in paths and Path(line[1:]).is_absolute():
            paths[pid].append(Path(line[1:]))
            if descriptor == "cwd":
                cwds[pid] = line[1:]
    uncertain = [f"uncertain process evidence: lsof returned no cwd for pid {pid}" for pid in sorted(pids) if cwds[pid] is None]
    return paths, cwds, uncertain


def candidate_contains(candidate: Path, opened: Path) -> bool:
    """Compare text only for process paths; filesystem probes belong to our root."""
    root = candidate.resolve()
    insensitive = False
    if root.name and root.name.swapcase() != root.name:
        # Probe an alias of our own directory, never an lsof-reported ancestor.
        alias = root.with_name(root.name.swapcase())
        try:
            insensitive = root.samefile(alias)
        except FileNotFoundError:
            pass  # The case alias is absent on a case-sensitive filesystem.

    def normalized(path: Path) -> Path:
        text = os.path.normpath(str(path))
        return Path(text.casefold() if insensitive else text)

    target = normalized(opened)
    return any(target.is_relative_to(normalized(form)) for form in (candidate.absolute(), root))


def process_check(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    processes = claude_processes()
    pids = {row["pid"] for row in processes}
    paths, cwds, uncertain = claude_file_evidence(pids) if pids and safety.sys.platform == "darwin" else ({}, {}, [])
    blockers = []
    for row in candidates:
        candidate = Path(row["path"])
        path = candidate.resolve()
        if pids and path.exists():
            if safety.sys.platform == "darwin":
                blockers.extend(f"{path}: {detail}" for detail in uncertain)
                for pid, opened in paths.items():
                    matching = [target for target in opened if candidate_contains(candidate, target)]
                    if matching:
                        blockers.append(f"{path}: live process/runtime: p{pid}\n" + "\n".join(f"n{target}" for target in matching))
            else:
                blockers.extend(f"{path}: {detail}" for detail in safety.path_processes(path, pids=pids))
    result = {"checked": True, "description": "Claude cwd and open files checked against migration candidates; uncertain evidence blocks migration",
              "running": processes, "blockers": blockers, "at": time.time()}
    if blockers:
        raise ValueError("Claude processes may be using migration candidates; exit Claude sessions using candidate worktrees "
                         f"or resolve uncertain process evidence. Process check: {json.dumps(result)}")
    result["ignored_claude_processes"] = [{"pid": row["pid"], "cwd": cwds[row["pid"]] if row["pid"] in cwds else safety.process_cwd(row["pid"])} for row in processes]
    return result


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def plain_path(root: Path, path: Path) -> None:
    """Guard metadata reads and writes against links below their named home."""
    if not path.is_absolute() or not path.is_relative_to(root) or ".." in path.parts:
        raise ValueError(f"Metadata path escapes its lifecycle home: {path}")
    current = path
    while current != root.parent:
        if current.is_symlink():
            raise ValueError(f"Refusing symlink in lifecycle metadata path: {current}")
        current = current.parent


def legacy_metadata(obj: Lifecycle) -> list[Path]:
    """Only recognized metadata is retired; worktree contents never enter this list."""
    paths: set[Path] = set()
    for root in (obj.namespace, obj.namespace / "ready"):
        plain_path(obj.namespace, root)
        for name in ("pool.json", ".taken.jsonl"):
            plain_path(obj.namespace, root / name)
            if (root / name).is_file() and not (root / name).is_symlink():
                paths.add(root / name)
        for directory in (root / ".state", root / ".state/records"):
            plain_path(obj.namespace, directory)
            paths.update(p for p in directory.glob("*.json") if p.is_file() and not p.is_symlink())
            paths.update(p for p in directory.glob("*.log") if p.is_file() and not p.is_symlink())
    return sorted(paths)


def legacy_values(paths: list[Path]) -> list[tuple[Path, dict[str, Any]]]:
    values = []
    for path in paths:
        if path.name.endswith(".jsonl"):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError(f"{path}:{number}: expected a legacy record object")
                values.append((path, value))
        elif path.suffix == ".json":
            values.append((path, read_object(path)))
    return values


def source_worktrees(source: Path) -> list[tuple[Path, str]]:
    """Every linked worktree Git registers for a source clone, then its Claude app agent directories."""
    rows = [(Path(row["worktree"]), "registered") for row in wt.records(source)[1:]]
    rows.extend((path, "legacy-agent") for path in sorted((source / ".claude/worktrees").glob("*"))
                if path.is_dir() or path.is_symlink())
    return rows


def missing_rows(missing: dict[str, set[str]]) -> list[dict[str, Any]]:
    """Report deleted source clones with the data that still names them."""
    return [{"path": path, "origins": sorted(origins),
             "reason": "Source clone no longer exists; skipped, nothing deleted"} for path, origins in sorted(missing.items())]


def discover(obj: Lifecycle, clones: list[Path], previous: dict[str, Any],
             missing: dict[str, set[str]] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[Path]]:
    """Inventory sources, worktrees and legacy metadata.

    A recorded or explicit source clone that no longer exists is not an error:
    it is added to ``missing`` (path -> the data that names it) and skipped.
    A symlinked clone or one with another remote is still refused.
    """
    metadata = legacy_metadata(obj)
    old = legacy_values(metadata)
    missing = {} if missing is None else missing
    sources: dict[tuple, dict[str, Any]] = {}
    queue: list[tuple[Path, bool, str]] = [(obj.repo, True, "repository"), *((p, True, "explicit") for p in clones)]
    for value in [read_object(obj.state / "namespace.json"), *obj.read_records(), *obj.read_archive(), *(r for _, r in old)]:
        nested = value.get("repo", value)
        origin = "record" if "repo" in value else "namespace" if "sources" in value else "legacy"
        for key in ("source_clone", "source"):
            if nested.get(key):
                queue.append((Path(nested[key]), True, origin))
    queue.extend((Path(source["path"]), True, "journal") for source in previous.get("sources", []))
    loose: set[Path] = set()
    if obj.namespace.exists():
        for path in obj.namespace.iterdir():
            if path.name not in {"ready", ".state", ".staging"} and path.is_dir():
                loose.add(path)
        for directory in (obj.namespace / "ready", obj.namespace / "ready/.staging", obj.namespace / ".staging"):
            loose.update(p for p in directory.glob("*") if p.is_dir() and p.name not in {".state", ".staging", ".nohooks"})
    for path in loose:
        if path.is_symlink() or (path / ".git").is_symlink() or not (path / ".git").is_file():
            continue
        # A linked worktree identifies the source clone even outside sibling roots.
        marker = (path / ".git").read_text(encoding="utf-8", errors="replace").strip()
        if not marker.startswith("gitdir: "):
            continue  # Malformed legacy markers are inventoried and parked below.
        admin = Path(marker.removeprefix("gitdir: "))
        if not admin.is_absolute():
            admin = path / admin
        common = admin.parent.parent
        if common.name == ".git" and common.is_dir():
            queue.append((common.parent, True, "worktree"))
    scanned_parents: set[Path] = set()
    while queue:
        path, required, origin = queue.pop(0)
        path = path.absolute()
        if path_identity(path) in sources:
            continue
        if path.is_symlink():
            if required:
                raise ValueError(f"Recorded or explicit source clone is symlinked: {path}")
            continue
        if not (path / ".git").exists():
            if required:
                missing.setdefault(str(path), set()).add(origin)
            continue
        if remote_url(path) != obj.url:
            if required:
                raise ValueError(f"Source clone remote identity differs from repository: {path}")
            continue
        main = wt.project_root(path)
        common = wt.git(main, "rev-parse", "--path-format=absolute", "--git-common-dir")
        sources[path_identity(main)] = {"path": str(main), "common_dir": common}
        if main.parent not in scanned_parents:
            scanned_parents.add(main.parent)
            queue.extend((sibling, False, "sibling") for sibling in sorted(main.parent.iterdir())
                         if sibling.is_dir() and not sibling.is_symlink() and (sibling / ".git").exists())
    entries: dict[tuple, dict[str, Any]] = {}
    existing = {path_identity(Path(r["path"])): r for r in [*obj.read_records(), *obj.read_archive()]
                if r["state"] != "retired-duplicate"}
    known = {path_identity(Path(r["path"])): r for r in previous.get("candidates", []) if r["phase"] != "retired-duplicate"}

    def add(path: Path, source: dict[str, Any], origin: str, value: dict[str, Any] | None = None) -> None:
        path = path.absolute()
        key = path_identity(path)
        if key in sources and not path.is_symlink():
            return
        if key not in entries:
            prior = known.get(key, {})
            identifier = existing.get(key, {}).get("id") or prior.get("id") or "w-" + hashlib.sha256((obj.url + "\0" + str(path)).encode()).hexdigest()[:32]
            entries[key] = {"id": identifier, "path": str(path), "source_clone": source["path"],
                            "common_dir": source["common_dir"], "origins": [], "legacy": {}, "phase": "pending"}
        candidate = entries[key]
        if (path_identity(Path(candidate["source_clone"])) != path_identity(Path(source["path"]))
                or path_identity(Path(candidate["common_dir"])) != path_identity(Path(source["common_dir"]))):
            raise ValueError(f"Ambiguous registration/source mapping for {path}")
        if origin not in candidate["origins"]:
            candidate["origins"].append(origin)
        if value:
            candidate["legacy"].update(value)

    for source in sources.values():
        for path, origin in source_worktrees(Path(source["path"])):
            add(path, source, origin)
    default_source = sources[path_identity(obj.repo)]
    for path in sorted(loose):
        if path_identity(path) not in entries:
            source = default_source
            if not path.is_symlink() and (path / ".git").is_file() and not (path / ".git").is_symlink():
                try:
                    common = wt.git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
                except subprocess.CalledProcessError as exc:
                    if exc.returncode != 128:
                        raise
                else:
                    matches = [s for s in sources.values() if path_identity(Path(s["common_dir"])) == path_identity(Path(common))]
                    if len(matches) != 1:
                        raise ValueError(f"Cannot map namespace worktree Git common directory to a source clone: {path}")
                    source = matches[0]
            prior = known.get(path_identity(path))
            if source is default_source and prior and path_identity(Path(prior["source_clone"])) not in sources:
                # The Git directory is gone with its deleted clone: keep the journal's mapping.
                source = {"path": prior["source_clone"], "common_dir": prior["common_dir"]}
            add(path, source, "namespace-filesystem")
    for metadata_path, value in old:
        if metadata_path.name == "pool.json":
            if value.get("remote") != obj.url:
                raise ValueError(f"Legacy namespace remote identity collision: {metadata_path}")
            continue
        nested = value.get("repo", value)
        source_path = nested.get("source_clone") or nested.get("source")
        source = sources.get(path_identity(Path(source_path)), default_source) if source_path else default_source
        path = value.get("path")
        if not path and value.get("id"):
            identifier = str(value["id"])
            if "/" in identifier or "\\" in identifier or identifier in {".", ".."}:
                raise ValueError(f"Invalid legacy record ID: {metadata_path}")
            pool = metadata_path.parent.parent
            alternatives = [pool / identifier, pool / ".staging" / identifier, obj.namespace / ".staging" / identifier]
            path = str(next((p for p in alternatives if p.exists()), alternatives[1]))
        if path:
            if path_identity(Path(path)) in entries:
                source = {"path": entries[path_identity(Path(path))]["source_clone"],
                          "common_dir": entries[path_identity(Path(path))]["common_dir"]}
            add(Path(path), source, str(metadata_path), value)
    return sorted(sources.values(), key=lambda row: row["path"]), sorted(entries.values(), key=lambda row: row["path"]), metadata


def orphan_directories(obj: Lifecycle, archived: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """List directories whose ``.git`` file names a Git directory that is gone. Nothing is touched.

    Scope: every directory in this repository's namespace, and every directory
    one level below another namespace of the managed root whose Git directory
    belonged to a source clone this repository once recorded, archived records included.
    """
    known = {str(obj.repo)}
    archived = obj.read_archive() if archived is None else archived
    for value in [read_object(obj.state / "namespace.json"), *obj.read_records(), *archived]:
        source = value.get("repo", value).get("source_clone")
        known.update([str(source)] if source else [])
        known.update(str(source["path"]) for source in value.get("sources", []))
    root, namespace = obj.namespace.parent, obj.namespace
    pools = [namespace, namespace / "ready", namespace / "ready/.staging", namespace / ".staging"]
    pools.extend(p for p in sorted(root.glob("*")) if p.is_dir() and not p.is_symlink() and path_identity(p) != path_identity(namespace))
    found: dict[tuple, dict[str, Any]] = {}
    for pool in pools:
        if pool.is_symlink() or not pool.is_dir():
            continue
        for path in sorted(pool.iterdir()):
            marker = path / ".git"
            if path.is_symlink() or not path.is_dir() or marker.is_symlink() or not marker.is_file():
                continue
            text = marker.read_text(encoding="utf-8", errors="replace").strip()
            if not text.startswith("gitdir: "):
                continue
            admin = Path(text.removeprefix("gitdir: ").strip())
            admin = admin if admin.is_absolute() else path / admin
            if admin.exists():
                continue
            clone = admin.parent.parent.parent if admin.parent.name == "worktrees" and admin.parent.parent.name == ".git" else None
            if pool.is_relative_to(namespace) or (clone is not None and str(clone) in known):
                found.setdefault(path_identity(path), {"path": str(path), "gitdir": str(admin), "source_clone": str(clone) if clone else None})
    return list(found.values())


def report(obj: Lifecycle, missing: dict[str, set[str]]) -> dict[str, Any]:
    """Findings that never change disk: deleted source clones and directories with a deleted Git directory."""
    return {"missing_sources": missing_rows(missing), "orphan_directories": orphan_directories(obj)}


def legacy_path(obj: Lifecycle, record: dict[str, Any]) -> bool:
    """An exact journal mapping permits an old path until adoption relocates it."""
    if (record.get("migration") or {}).get("unrecorded") and record["repo"]["remote"] == obj.url:
        return True  # Maintenance adopted a worktree Git registers for the source clone.
    journal = read_object(obj.state / "migration.json")
    return (journal.get("version") == 1 and journal.get("remote") == obj.url
            and any(row.get("id") == record["id"] and row.get("path") == record["path"]
                    and row.get("source_clone") == record["repo"]["source_clone"]
                    and row.get("common_dir") == record["repo"]["common_dir"]
                    for row in journal.get("candidates", [])))


def legacy_problem(obj: Lifecycle, record: dict[str, Any]) -> str | None:
    """Keep structurally unsafe mapped paths visible without probing through links."""
    if not record.get("migration") or not legacy_path(obj, record):
        return None
    path = Path(record["path"])
    if path.is_symlink() or any(p.is_symlink() for p in path.parents) or (path / ".git").is_symlink():
        return "Legacy path or Git marker traverses a symlink; files preserved"
    if not path.is_dir() or not (path / ".git").exists():
        return "Legacy directory or Git marker is missing; files and registration preserved"
    if (path / ".git").is_file():
        marker = (path / ".git").read_text(encoding="utf-8", errors="replace").strip()
        if not marker.startswith("gitdir: ") or not marker.removeprefix("gitdir: ").strip():
            return "Legacy Git marker is malformed; files and registration preserved"
        admin = Path(marker.removeprefix("gitdir: "))
        if not admin.is_absolute():
            admin = path / admin
        if not admin.is_dir():
            return "Legacy Git directory is missing; files and registration preserved"
    try:
        common = wt.git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    except subprocess.CalledProcessError as exc:
        if exc.returncode != 128:
            raise
        return f"Legacy Git metadata cannot be verified (git exit 128: {exc.stderr.strip()}); files and registration preserved"
    from worktree_lifecycle import source_missing
    problem = source_missing(record)
    if problem:
        return problem
    source = Path(record["repo"]["source_clone"])
    source_common = wt.git(source, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if (common != record["repo"]["common_dir"] or source_common != common
            or record["repo"]["remote"] != obj.url or remote_url(source) != obj.url or remote_url(path) != obj.url):
        return "Legacy Git identity disagrees with the journal mapping; files preserved"
    return None


def evidence(obj: Lifecycle, record: dict[str, Any]) -> dict[str, Any]:
    path = Path(record["path"])
    problem = legacy_problem(obj, record)
    if problem:
        return {"safe": False, "at": time.time(), "blockers": [problem]}
    try:
        settings = obj.record_upstream(record)
    except ValueError:
        return record["safety"]
    config = settings.config.pool
    result = safety.inspect(record, settings.commit, obj.declared_outputs(config), config.rebuildable,
                            delivery=obj.delivery_refs(config))
    result["upstream_ref"] = settings.upstream_ref
    return result


def migrated_record(obj: Lifecycle, row: dict[str, Any]) -> dict[str, Any]:
    prior = obj.lookup(row["id"])
    old = row["legacy"]
    record = prior or {"version": 1, "id": row["id"],
        "repo": {"remote": obj.url, "source_clone": row["source_clone"], "common_dir": row["common_dir"]},
        "path": row["path"], "state": "parked", "operation": {}, "holder": None,
        "task": old.get("task"), "branch": old.get("branch"), "head": old.get("head"),
        "upstream": old.get("upstream"), "boundary": old.get("boundary"), "waiting": None,
        "setup": old.get("setup") or {}, "processes": list(old.get("processes") or []),
        "extension": old.get("extension"), "safety": None, "worker": None, "error": old.get("error")}
    # End legacy ownership without treating an ended Claude as a stopped server.
    for key in ("holder", "worker"):
        identity = record.get(key) or old.get(key)
        if identity:
            if key == "holder":
                record["last_holder"] = identity
            if safety.process_state(identity) != "dead" and identity not in record["processes"]:
                record["processes"].append(identity)
    if old.get("pid") and not old.get("worker"):
        identity = {"pid": old["pid"], "start": old.get("start")}
        if safety.process_state(identity) != "dead":
            record["processes"].append(identity)
    record.update(repo={"remote": obj.url, "source_clone": row["source_clone"], "common_dir": row["common_dir"]},
                  holder=None, worker=None, state="parked", migration={"legacy": old, "origins": row["origins"]})
    return record


def refresh_inventory(obj: Lifecycle, journal: dict[str, Any], clones: list[Path],
                      missing: dict[str, set[str]] | None = None) -> dict[str, Any]:
    sources, candidates, metadata = discover(obj, clones, journal, missing)
    previous = {path_identity(Path(row["path"])): row for row in journal.get("candidates", [])}
    for row in candidates:
        old = previous.get(path_identity(Path(row["path"])))
        if old:
            if any(old[key] != row[key] for key in ("id", "source_clone", "common_dir")):
                raise ValueError(f"Migration candidate mapping changed after inventory: {row['path']}")
            row.update(phase=old["phase"], legacy={**old["legacy"], **row["legacy"]})
        previous[path_identity(Path(row["path"]))] = row
    known_metadata = {row["path"]: row for row in journal.get("metadata", [])}
    for path in metadata:
        if str(path) not in known_metadata:
            known_metadata[str(path)] = {"path": str(path), "sha256": digest(path), "phase": "pending"}
        elif digest(path) != known_metadata[str(path)]["sha256"]:
            raise ValueError(f"Legacy metadata changed after inventory; preserved: {path}")
    return {**journal, "version": 1, "remote": obj.url, "phase": journal.get("phase", "inventory"),
        "sources": sources, "candidates": sorted(previous.values(), key=lambda row: row["path"]),
        "metadata": sorted(known_metadata.values(), key=lambda row: row["path"]),
        "process_check": process_check(list(previous.values())), "at": journal.get("at", time.time())}


def verify_agreement(obj: Lifecycle, journal: dict[str, Any]) -> None:
    """A finished journal phase alone never authorizes retiring legacy metadata."""
    for row in journal["candidates"]:
        record = obj.lookup(row["id"])
        if record is None:
            raise ValueError(f"Migration agreement requires exactly one durable record: {row['id']}")
        path, source = Path(row["path"]), Path(row["source_clone"])
        if (record["path"] != row["path"] or record["repo"]["source_clone"] != row["source_clone"]
                or record["repo"]["common_dir"] != row["common_dir"] or record.get("holder")
                or record["state"] != row["phase"]):
            raise ValueError(f"Migration Git/state agreement failed for record: {row['id']}")
        registered = (source / ".git").exists() and any(registration_matches(r, path) for r in wt.records(source)[1:])
        if row["phase"] == "removed" and (path.exists() or path.is_symlink() or registered):
            raise ValueError(f"Migration removal agreement failed: {path}")
        if row["phase"] == "parked" and not path.exists() and not path.is_symlink() and not registered:
            raise ValueError(f"Migration parked-path agreement failed: {path}")
        if path.is_dir() and not legacy_problem(obj, record):
            if wt.git(path, "rev-parse", "--path-format=absolute", "--git-common-dir") != row["common_dir"]:
                raise ValueError(f"Migration Git registration agreement failed: {path}")


def run(obj: Lifecycle, *, apply: bool = False, clones: list[Path] | None = None) -> dict[str, Any]:
    """Inventory is durable; apply resumes each mapped candidate under the locks."""
    from worktree_lifecycle import atomic_json

    obj.gate(namespace=False)
    if ".claude/bootstrap.json" not in wt.git(obj.repo, "ls-files", "-z", "--", ".claude/bootstrap.json").split("\0"):
        raise ValueError("Migration requires approved settings in tracked .claude/bootstrap.json; configure and track the file first")
    if obj.namespace.is_symlink() or obj.state.is_symlink():
        raise ValueError("Refusing symlinked lifecycle namespace or state")
    for relative in ("ready", ".state", ".state/records", "ready/.state", "ready/.state/records", ".staging", "ready/.staging"):
        plain_path(obj.namespace, obj.namespace / relative)
    for relative in ("records", "archive", "records-format.json", "logs", "migration-legacy", "migration.json", "namespace.json",
                     "migration.lock", "maintenance.lock", "claim.lock", "fetch.lock", "launch.lock"):
        plain_path(obj.state, obj.state / relative)
    identity = read_object(obj.state / "namespace.json")
    if identity and (identity.get("version") != 1 or identity.get("remote") != obj.url):
        raise ValueError("Namespace remote identity collision during migration")
    # Discover without writing so the process guard precedes locks and journals.
    previous = read_object(obj.state / "migration.json")
    missing: dict[str, set[str]] = {}
    _, candidates, _ = discover(obj, clones or [], previous, missing)
    check = process_check([*previous.get("candidates", []), *candidates])
    failed_removals: set[str] = set()
    with ExitStack() as stack:
        for lock in (obj.state / "migration.lock", obj.state / "maintenance.lock", obj.state / "claim.lock"):
            if not stack.enter_context(_file_lock(lock, blocking=False)):
                raise ValueError(f"Migration blocked by an active lifecycle worker or claim: {lock}")
        pool = obj.namespace / "ready"
        legacy_lock = pool / ".refill.lock"
        plain_path(obj.namespace, legacy_lock)
        # Compatibility coordinates an existing old worker only. All newly
        # created lifecycle locks belong to the plugin's data home.
        if legacy_lock.exists() and not stack.enter_context(_file_lock(legacy_lock, blocking=False)):
            raise ValueError("Migration blocked by a live legacy refill worker")
        journal_path = obj.state / "migration.json"
        journal = read_object(journal_path)
        if journal and (journal.get("version") != 1 or journal.get("remote") != obj.url):
            raise ValueError("Migration journal remote identity or version mismatch")
        if journal.get("phase") == "complete":
            if any(str(wt.project_root(clone)) not in {source["path"] for source in journal["sources"]} for clone in clones or []):
                raise ValueError("Migration is complete; an additional clone cannot be silently added to the completed cutover")
            result = {**journal, "process_check": check}
        else:
            journal = refresh_inventory(obj, journal, clones or [], missing)
            check = journal["process_check"]
            atomic_json(journal_path, journal)
            if not apply:
                return {**journal, "process_check": check, "ignored_claude_processes": check["ignored_claude_processes"],
                        **report(obj, missing)}
            journal["phase"] = "classify"
            atomic_json(journal_path, journal)
            for row in journal["candidates"]:
                if row["phase"] in {"removed", "parked"}:
                    continue
                path, source = Path(row["path"]), Path(row["source_clone"])
                gone = not (source / ".git").exists() and not source.is_symlink()  # Deleted clone: evidence below parks the work.
                if not gone and (remote_url(source) != obj.url or wt.git(source, "rev-parse", "--path-format=absolute", "--git-common-dir") != row["common_dir"]):
                    raise ValueError(f"Migration source identity changed: {source}")
                if path.absolute() in {Path(s["path"]).absolute() for s in journal["sources"]}:
                    raise ValueError(f"Main checkout cannot be a migration candidate: {path}")
                record = migrated_record(obj, row)
                registered = not gone and any(registration_matches(r, path) for r in wt.records(source)[1:])
                if not path.exists() and not path.is_symlink() and not registered:
                    check = process_check([row])
                    record.update(state="removed", safety={"safe": True, "at": time.time(), "blockers": [], "reason": "directory and registration absent"})
                    record["operation"] = {"name": "migrate", "phase": "complete", "previous": "legacy", "at": time.time()}
                    obj.save(record)
                    row["phase"] = "removed"
                    atomic_json(journal_path, journal)
                    continue
                record["safety"] = evidence(obj, record)
                record["operation"] = {"name": "migrate", "phase": "remove" if record["safety"]["safe"] else "park", "previous": "legacy", "at": time.time()}
                if record["safety"]["safe"]:
                    row["phase"] = "removing"
                    atomic_json(journal_path, journal)
                    obj.save(record)  # Durable reservation precedes destructive work.
                    record["safety"] = evidence(obj, record)
                check = process_check([row])
                if record["safety"]["safe"]:
                    try:
                        safety.remove_outputs(path, record["safety"]["reproducible"])
                        wt.git(source, "worktree", "remove", str(path))
                        record["state"] = "removed"
                        row["phase"] = "removed"
                    except (OSError, ValueError, subprocess.SubprocessError) as exc:
                        obj.park_removal(record, exc)
                        failed_removals.add(record["id"])
                if record["state"] != "removed":
                    record.update(state="parked", waiting=record.get("waiting") or "Legacy work preserved during migration; inspect blockers before adoption")
                    row["phase"] = "parked"
                record["operation"]["phase"] = "complete"
                obj.save(record)
                # The record keeps the evidence; the journal keeps phases only, so it stays small.
                atomic_json(journal_path, journal)
            verify_agreement(obj, journal)
            journal["phase"] = "metadata"
            atomic_json(journal_path, journal)
            for row in journal["metadata"]:
                if row["phase"] == "retired":
                    continue
                path = Path(row["path"])
                backup = obj.state / "migration-legacy" / hashlib.sha256(str(path).encode()).hexdigest() / path.name
                plain_path(obj.namespace, path)
                plain_path(obj.state, backup)
                if path.exists():
                    if path.is_symlink() or digest(path) != row["sha256"]:
                        raise ValueError(f"Legacy metadata changed after inventory; preserved: {path}")
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    payload = path.read_bytes()
                    backup.write_bytes(payload)
                    if digest(backup) != row["sha256"]:
                        raise ValueError(f"Legacy metadata backup verification failed: {path}")
                    row.update(phase="backed-up", backup=str(backup))
                    atomic_json(journal_path, journal)
                    plain_path(obj.namespace, path)
                    path.unlink()
                elif not backup.exists() or digest(backup) != row["sha256"]:
                    raise ValueError(f"Legacy metadata and verified backup are missing: {path}")
                row.update(phase="retired", backup=str(backup))
                atomic_json(journal_path, journal)
            # Namespace activation is last: ordinary lifecycle operations refuse
            # every incomplete journal, even when an old namespace record existed.
            obj.namespace.mkdir(parents=True, exist_ok=True)
            source = next(s for s in journal["sources"] if s["path"] == str(obj.repo)) if not identity else {
                "path": identity["source_clone"], "common_dir": identity["common_dir"]}
            atomic_json(obj.state / "namespace.json", {"version": 1, "remote": obj.url,
                "source_clone": source["path"], "common_dir": source["common_dir"], "sources": journal["sources"]})
            journal.update(phase="complete", process_check=check, finished=time.time())
            atomic_json(journal_path, journal)
            result = journal
        if apply:
            from worktree_retirement import recheck_parked, retire_duplicates
            retired = retire_duplicates(obj)
            summary = recheck_parked(obj, exclude=failed_removals)
            result = {**read_object(journal_path), "duplicates_retired": retired, "parked_recheck": summary}
    if apply:
        result = {**result, "maintenance": obj.request_maintenance()}
    return {**result, "ignored_claude_processes": check["ignored_claude_processes"], **report(obj, missing)}
