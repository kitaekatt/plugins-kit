"""Conservative evidence for retirement. Unknown process evidence blocks it."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any

import worktree_processes as procs
import worktrees as wt
from worktree_extensions import pending_blockers
from worktree_config import rebuildable_matches, relative_path
from worktree_paths import registration_matches
from worktree_records import unique_blocker


def process_identity(pid: int) -> dict[str, Any]:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid < 1:
        raise ValueError("process pid must be a positive integer")
    if os.name == "nt":
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                 f"$p=Get-Process -Id {pid} -ErrorAction SilentlyContinue; if ($null -eq $p) {{exit 3}}; $p.StartTime.ToUniversalTime().Ticks"],
                                capture_output=True, text=True, check=False, timeout=15)
        if result.returncode == 3:
            raise ProcessLookupError(f"Process {pid} has exited")
        if result.returncode != 0 or not result.stdout.strip():
            raise ValueError(f"Cannot establish process start identity for pid {pid}: {result.stderr.strip()}")
        return {"pid": pid, "start": result.stdout.strip()}
    try:
        return {"pid": pid, "start": procs.start(pid)}
    except ProcessLookupError:
        raise
    except OSError as exc:
        raise ValueError(f"Cannot establish process start identity for pid {pid}: {exc}") from exc


def process_state(identity: dict[str, Any]) -> str:
    pid, start = identity.get("pid"), identity.get("start")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid < 1 or not isinstance(start, str) or not start:
        return "uncertain"
    # macOS reads the start identity natively (sysctl), which a sandbox allows; it
    # returns EPERM for kill(pid, 0) on a live process, so the probe would hide it.
    if os.name != "nt" and sys.platform != "darwin":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return "dead"
        except PermissionError:
            return "uncertain"
    try:
        actual = process_identity(pid)
    except ProcessLookupError:
        return "dead"
    except (ValueError, OSError, subprocess.SubprocessError):
        return "uncertain"
    return "live" if actual["start"] == start else "dead"


def process_info(pid: int) -> dict[str, Any]:
    """Read parent and executable evidence without trusting a caller's argv."""
    if os.name == "nt":
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
            f"Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}' | Select-Object ParentProcessId,Name,CommandLine | ConvertTo-Json -Compress"],
            capture_output=True, text=True, check=True, timeout=15)
        row = json.loads(result.stdout)
        if not isinstance(row, dict):
            raise ValueError(f"Cannot inspect process {pid}")
        return {"ppid": int(row["ParentProcessId"]), "executable": row["Name"],
                "command": row.get("CommandLine") or ""}
    return procs.info(pid)


def holder_identity(explicit: dict[str, Any] | None = None, *,
                    executable: str | None = None) -> dict[str, Any]:
    """Find a live owning ancestor, using the existing Claude default when unspecified."""
    from worktree_migration import claude_command

    if executable is not None and (not executable or Path(executable).name != executable):
        raise ValueError("Holder executable must be a basename")
    pid = os.getppid()
    seen: set[int] = set()
    while pid > 0 and pid not in seen:
        seen.add(pid)
        try:
            identity = process_identity(pid)
            info = process_info(pid)
            matches = (Path(info["executable"]).name == executable if executable is not None
                       else claude_command(info["executable"], info["command"]))
            if matches:
                if process_state(identity) != "live":
                    raise ValueError("Holder changed during process inspection")
                return {**identity, "executable": info["executable"], "command": info["command"]}
            pid = info["ppid"]
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            break  # An incomplete chain cannot establish an automatic holder.
    if executable is not None:
        raise ValueError(f"No live holder ancestor with executable {executable!r} found")
    if explicit is None:
        raise ValueError("No live Claude session ancestor found; provide --holder-pid <pid> explicitly")
    if process_state(explicit) != "live":
        raise ValueError("Holder process identity must be live and certain")
    info = process_info(explicit["pid"])
    if process_state(explicit) != "live":
        raise ValueError("Holder changed during process inspection")
    return {**explicit, "executable": info["executable"], "command": info["command"]}


def caller_chain(holder: dict[str, Any]) -> list[dict[str, Any]]:
    """Identities from this process's parent up to and including the holder.

    Each one waits for this process to return, so a cwd or open file it keeps
    in the worktree is not use that this process can break. A chain that does
    not reach the recorded holder (same PID and start) gives no identities.
    """
    chain: list[dict[str, Any]] = []
    pid = os.getppid()
    seen: set[int] = set()
    while pid > 0 and pid not in seen:
        seen.add(pid)
        identity = process_identity(pid)
        chain.append(identity)
        if pid == holder.get("pid") and identity["start"] == holder.get("start"):
            return chain
        pid = process_info(pid)["ppid"]
    return []


def descendant_processes(roots: Collection[int]) -> list[dict[str, Any]]:
    """Start identities of every process below ``roots``, at any depth."""
    children: dict[int, list[int]] = {}
    for row in procs.table():
        children.setdefault(row["ppid"], []).append(row["pid"])
    found, queue = [], list(roots)
    while queue:
        parent = queue.pop()
        below = children.get(parent, [])
        if os.name == "nt" and below:
            below = _born_after(parent, below)
        for pid in below:
            queue.append(pid)
            try:
                found.append(process_identity(pid))
            except (ValueError, ProcessLookupError):
                continue  # Exited after the listing; an unknown process is never excluded.
    return found


def _born_after(parent: int, pids: list[int]) -> list[int]:
    """The real children of ``parent``: Windows keeps a dead parent's pid, which a later process can reuse."""
    kept = []
    try:
        started = int(process_identity(parent)["start"])
    except (ValueError, ProcessLookupError):
        return kept
    for pid in pids:
        try:
            if int(process_identity(pid)["start"]) >= started:
                kept.append(pid)
        except (ValueError, ProcessLookupError):
            continue
    return kept


def release_callers(holder: dict[str, Any]) -> list[dict[str, Any]]:
    """Processes whose use of the worktree does not block a release.

    The caller chain (``caller_chain``) plus the whole subtree of each chain
    member strictly below the holder: every process of the shell command that
    runs release, such as ``grep`` in ``release ... | grep``, including one
    that runs through a shell function or a ``( ... )`` subshell. The holder's
    other children and their subtrees (other shell commands of the session,
    background jobs, servers) are not included.
    """
    chain = caller_chain(holder)
    if not chain:
        return []
    known = {caller["pid"] for caller in chain}
    below = descendant_processes({caller["pid"] for caller in chain[:-1]})
    return [*chain, *(process for process in below if process["pid"] not in known)]


def holder_state(identity: dict[str, Any]) -> str:
    """Only proven Claude-session death can end a claim automatically."""
    from worktree_migration import claude_command, claude_processes

    state = process_state(identity)
    if state != "dead":
        return state
    if not claude_command(identity.get("executable", ""), identity.get("command", "")):
        return "uncertain"  # Legacy shell holders provide no session-death evidence.
    session = identity.get("session")
    if not session:
        return "dead"
    try:
        processes = claude_processes()
        if any(session in row["command"] for row in processes):
            return "live"
        sessions = [session_file_id(row["pid"]) for row in processes]
        if any(found and session in found for found in sessions):
            return "live"
        # A process with no session evidence could be the holder resumed
        # (claude --continue). Keep ownership until all possible holders end.
        if any(found is None for found in sessions):
            return "uncertain"
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return "uncertain"
    return "dead"


def session_file_id(pid: int) -> str | None:
    """The session ID in Claude Code's sessions/<pid>.json for a live Claude process.

    The file counts only when its procStart matches the live process, so a
    file left by an earlier process with a reused pid is no evidence.
    """
    from worktree_config import home_config, read_object

    if os.name == "nt":
        return None  # procStart there is not in ps lstart form; keep the uncertain default.
    record = read_object(home_config() / "sessions" / f"{pid}.json")
    found = record.get("sessionId")
    if not isinstance(found, str) or not found:
        return None
    # Claude Code writes procStart as ps lstart in UTC.
    return found if record.get("procStart") == procs.start(pid, utc=True) else None


def last_activity(path: Path) -> float:
    """Newest mtime of the worktree's Git state (HEAD, index, HEAD log) and its changed paths."""
    gitdir = Path(wt.git(path, "rev-parse", "--absolute-git-dir"))
    stamps = [item.stat().st_mtime for item in (gitdir / "HEAD", gitdir / "index", gitdir / "logs" / "HEAD")
              if item.exists()]
    changed = wt.git(path, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
    for entry in filter(None, changed.split("\0")):
        target = path / entry[3:]
        if target.exists() or target.is_symlink():
            stamps.append(target.lstat().st_mtime)
    return max(stamps, default=0.0)


def claim_idle(path: Path, hours: int) -> bool:
    """No change for ``hours`` and no process using the path (cwd, open files, argv); 0 hours never."""
    if not hours or time.time() - last_activity(path) < hours * 3600:
        return False
    return not path_processes(path)


def process_cwd(pid: int) -> str | None:
    """Report a process cwd; directory-use inspection still owns safety evidence."""
    if sys.platform.startswith("linux"):
        try:
            return str((Path("/proc") / str(pid) / "cwd").resolve(strict=True))
        except (FileNotFoundError, PermissionError):
            return None
    if sys.platform == "darwin" and (executable := shutil.which("lsof")):
        result = subprocess.run([executable, "-nP", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
                                capture_output=True, text=True, check=False, timeout=30)
        if not result.stderr.strip() and result.returncode == 0:
            return next((line[1:] for line in result.stdout.splitlines() if line.startswith("n")), None)
    return None


def path_processes(path: Path, *, pids: set[int] | None = None, exclude: Collection[int] = ()) -> list[str]:
    """Include cwd and open runtime files, including processes absent from records.

    ``exclude`` names processes whose use of the path is known not to block:
    release passes its callers (``release_callers``). The inspecting process
    itself never blocks, and the scanner runs from the filesystem root, so a
    caller whose cwd is inside the path cannot make its own scan report it.
    Any other process blocks unless ``exclude`` names it.
    """
    exclude = {os.getpid(), *exclude}
    if sys.platform.startswith("linux"):
        blockers = []
        for process in Path("/proc").iterdir():
            if not process.name.isdigit():
                continue
            if (pids is not None and int(process.name) not in pids) or int(process.name) in exclude:
                continue
            try:
                if pids is None and process.stat().st_uid != os.getuid():
                    continue  # Other users' processes are outside our inspection scope.
                commandline = (process / "cmdline").read_bytes().decode("utf-8", errors="replace")
                if pids is None and str(path) in commandline:
                    blockers.append(f"live process runtime {process.name}: {commandline.replace(chr(0), ' ')}")
                targets = [process / "cwd", process / "exe", *(process / "fd").iterdir()]
                for target in targets:
                    try:
                        resolved = target.resolve(strict=True)
                    except FileNotFoundError:
                        continue  # Descriptor/process exited during the observation.
                    if resolved.is_relative_to(path):
                        blockers.append(f"live process {process.name}: {resolved}")
                        break
            except FileNotFoundError:
                continue
            except PermissionError as exc:
                blockers.append(f"uncertain process {process.name}: {exc}")
        return blockers
    if sys.platform == "darwin":
        executable = shutil.which("lsof")
        if not executable:
            return ["uncertain process evidence: lsof is unavailable"]
        selection = ["-a", "-p", ",".join(str(pid) for pid in sorted(pids))] if pids is not None else []
        # lsof and the helper it forks inherit this cwd; keep it outside every worktree.
        # One listing of all open files is filtered here: "+D <path>" walks every file in
        # the tree (node_modules included) and cost seconds per worktree.
        result = subprocess.run([executable, "-nP", "-Fpn", *selection], cwd=os.sep,
                                capture_output=True, text=True, check=False, timeout=30)
        if result.stderr.strip() or result.returncode not in (0, 1):
            return [f"uncertain process evidence: {result.stderr.strip() or result.returncode}"]
        # -F output: a "p<pid>" line, then that process's "n<name>" lines.
        kept, owner, prefix = [], None, str(path).rstrip("/") + "/"
        for line in result.stdout.strip().splitlines():
            if line.startswith("p"):
                owner = int(line[1:])
            elif line.startswith("n") and owner not in exclude and (line[1:] == str(path) or line[1:].startswith(prefix)):
                kept.extend([f"p{owner}", line])
        blockers = [f"live process/runtime: {chr(10).join(kept)}"] if kept else []
        if pids is not None:
            return blockers
        skipped = {str(pid) for pid in exclude}
        for row in procs.table():
            if str(row["pid"]) in skipped:
                continue
            if row["command"] is None:
                blockers.append(f"uncertain process {row['pid']}: its command line is hidden from this process")
            elif str(path) in row["command"]:
                blockers.append(f"live process runtime {row['pid']}: {row['command']}")
        return blockers
    if os.name == "nt":
        return _windows_processes(path, pids, exclude)
    return ["uncertain process/runtime evidence: directory-use inspection is unavailable on this platform"]


def _windows_processes(path: Path, pids: set[int] | None, exclude: Collection[int]) -> list[str]:
    import worktree_windows as windows

    rows = procs.table() if pids is None else []
    try:
        used = windows.users(path, {row["pid"] for row in rows} if pids is None else pids)
    except OSError as exc:
        return [f"uncertain process evidence: {exc}"]
    blockers = [f"live process {pid}: {target}" for pid, target in used.items()
                if pid not in exclude and (pids is None or pid in pids)]
    named = os.path.normcase(path)
    blockers.extend(f"live process runtime {row['pid']}: {row['command']}" for row in rows
                    if row["pid"] not in exclude and named in os.path.normcase(row["command"]))
    return blockers


def outputs(path: Path, declared: list[str], rebuildable: Sequence[str] = ()) -> tuple[list[str], list[str]]:
    ignored = [p for p in wt.git(path, "ls-files", "--others", "--ignored", "--exclude-standard", "-z").split("\0") if p]
    tracked = rebuildable_matches(path, rebuildable, tracked=True)
    if tracked:
        raise ValueError(f"rebuildable glob matches tracked data: {sorted(tracked)}")
    matched = rebuildable_matches(path, rebuildable)
    links: dict[Path, Path | None] = {}
    # Dicts keep the listing order and drop the repeats of a link that Git listed through.
    reproducible: dict[str, None] = {}
    unique: dict[str, None] = {}
    for name in ignored:
        link = linked_parent(path, Path(name).parent, links)
        entry = name if link is None else link.as_posix()
        (reproducible if name in matched or links_outside(path, entry)
         or any(Path(name) == Path(p) or Path(name).is_relative_to(p) for p in declared) else unique)[entry] = None
    return list(reproducible), list(unique)


def linked_parent(root: Path, folder: Path, seen: dict[Path, Path | None]) -> Path | None:
    """The topmost link at or above ``folder``, relative to ``root``; ``seen`` caches the answers.

    Git for Windows lists the files behind a junction as if they were in the
    worktree. Removal deletes the link only, so the link is the entry that counts.
    """
    if folder == Path("."):
        return None
    if folder not in seen:
        above = linked_parent(root, folder.parent, seen)
        seen[folder] = above or (folder if is_link(root / folder) else None)
    return seen[folder]


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def links_outside(root: Path, name: str) -> bool:
    """True when an ignored entry is a link whose target lies outside the worktree.

    Removing the worktree deletes the link and never its target, so the link
    holds no unique data. A dangling link counts by its non-strict target.
    """
    entry = root / name
    if not is_link(entry):
        return False
    return not entry.resolve(strict=False).is_relative_to(root.resolve(strict=True))


def output_path(root: Path, name: Path, *, resolve_target: bool = True) -> Path:
    """Refuse linked parents; contain selected links by their parent for unlink."""
    target = root / name
    if any(is_link(parent) for parent in target.parents if parent.is_relative_to(root)):
        raise ValueError(f"Output path traverses a symlink or junction: {target}")
    if resolve_target:
        linked = is_link(target)
        resolved = target.parent.resolve() if linked else target.resolve()
        if (not linked and resolved == root) or not resolved.is_relative_to(root):
            raise ValueError(f"Output path escapes the worktree: {target}")
    return target


def remove_directory(target: Path) -> None:
    """One native recursive delete per directory; propagate every failure."""
    if sys.platform == "win32":
        # Expand a quoted environment value, never interpolate a path as CMD code.
        argv = 'cmd.exe /d /v:off /c rmdir /s /q "%GIT_KIT_OUTPUT_PATH%"'
        env = {**os.environ, "GIT_KIT_OUTPUT_PATH": str(target)}
    else:
        argv, env = ["rm", "-rf", "--", str(target)], None
    subprocess.run(argv, env=env, capture_output=True, text=True, check=True)


def remove_outputs(path: Path, declared: list[str]) -> None:
    """Collapse fully approved ignored directories, then delete remaining files.

    A stored record keeps long lists compacted (count, sample, digest). Deleting
    from one would act on a partial list, so only freshly computed lists are accepted.
    """
    if isinstance(declared, dict):
        raise ValueError("Refusing to remove outputs from compacted stored evidence; recompute safety evidence first")
    if not declared:
        return
    if any(is_link(parent) for parent in (path, *path.parents)):
        raise ValueError(f"Worktree path traverses a symlink or junction: {path}")
    root = path.resolve(strict=True)
    approved = {Path(relative_path(name)) for name in declared}

    def covered(name: Path) -> bool:
        return any(parent in approved for parent in (name, *name.parents))

    candidates: set[Path] = set()
    for name in approved:
        # Nested links are unlinked by the native directory delete. Resolve only
        # the selected deletion roots after collapsing fully approved outputs.
        output_path(root, name, resolve_target=False)
        candidates.update(parent for parent in (name, *name.parents) if parent != Path("."))
    # Three batched Git queries replace two subprocesses per output file.
    protected = wt.git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    blocked: set[Path] = set()
    for name in filter(None, protected.split("\0")):
        relative = Path(name)
        if covered(relative):
            raise ValueError(f"Reproducible output contains tracked or unignored data: {root / relative}")
        blocked.update((relative, *relative.parents))
    ignored = wt.git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "-z")
    for name in filter(None, ignored.split("\0")):
        relative = Path(name)
        if not covered(relative):
            blocked.update((relative, *relative.parents))
    result = subprocess.run(["git", "-C", str(root), "check-ignore", "--stdin", "-z"],
                            input="\0".join(p.as_posix() for p in candidates) + "\0",
                            capture_output=True, text=True, check=False)
    if result.returncode not in (0, 1):
        raise subprocess.CalledProcessError(result.returncode, result.args, result.stdout, result.stderr)
    matched = {Path(name) for name in result.stdout.split("\0") if name}
    for name in approved:
        target = root / name
        if (is_link(target) or target.exists()) and name not in matched:
            raise ValueError(f"Reproducible output is not ignored: {target}")
    selected: set[Path] = set()
    for name in sorted(matched - blocked, key=lambda p: (len(p.parts), p.as_posix())):
        if not any(parent in selected for parent in name.parents):
            selected.add(name)
    # Validate again at deletion, after collapsing; directories precede single files.
    targets = [output_path(root, name) for name in selected]
    for target in sorted(targets, key=lambda p: (is_link(p) or not p.is_dir(), str(p))):
        output_path(root, target.relative_to(root))
        if is_link(target) or target.is_file():
            target.unlink()  # Deletes a junction or symlink itself, never its target.
        elif target.exists():
            remove_directory(target)


def declared_process_blockers(record: dict[str, Any]) -> list[str]:
    blockers = []
    for process in record.get("processes", []):
        state = process_state(process)
        if state != "dead":
            blockers.append(f"{state} declared process: {process}")
    return [*blockers, *pending_blockers(record)]


def delivered_refs(path: Path, patterns: Sequence[str]) -> list[str]:
    """The remote-tracking refs that ``remote/branch-pattern`` entries name, as last fetched."""
    import fnmatch

    found: list[str] = []
    for pattern in patterns:
        remote, _, branch = pattern.partition("/")
        prefix = f"refs/remotes/{remote}/"
        for ref in wt.git(path, "for-each-ref", "--format=%(refname)", prefix).splitlines():
            name = ref[len(prefix):]
            if name != "HEAD" and fnmatch.fnmatchcase(name, branch) and ref not in found:
                found.append(ref)
    return found


def inspect(record: dict[str, Any], upstream: str, declared: list[str], rebuildable: Sequence[str] = (),
            callers: Sequence[dict[str, Any]] = (), delivery: Sequence[str] = (),
            recovered_head: str | None = None) -> dict[str, Any]:
    """``callers`` (from ``release_callers``) do not block; a caller that changed does.

    A commit outside upstream still counts as delivered when a ref that ``delivery`` names reaches it.
    """
    path = Path(record["path"])
    blockers = []
    if path.is_symlink():
        blockers.append("worktree path is a symlink")
    registrations = wt.records(path)
    if registration_matches(registrations[0], path):
        blockers.append("main checkout cannot be retired")
    registration = next((r for r in registrations if registration_matches(r, path)), None)
    if registration is None or "locked" in registration:
        blockers.append("missing or locked Git registration")
    if record.get("holder"):
        blockers.append("holder claim remains")
    dirty = wt.git(path, "status", "--porcelain=v1", "--untracked-files=all", "--ignored=no")
    if dirty:
        blockers.append("uncommitted files (including untracked)")
    cherry = wt.git(path, "cherry", upstream, "HEAD")
    outside = [line[2:].strip() for line in cherry.splitlines() if line.startswith("+")]
    refs = delivered_refs(path, delivery) if outside and delivery else []
    if refs:
        undelivered = set(wt.git(path, "rev-list", "HEAD", "--not", *refs).splitlines())
        outside = [commit for commit in outside if commit in undelivered]
    if outside and (recovered_head is None or recovered_head != wt.git(path, "rev-parse", "HEAD")):
        blockers.append("commits outside fresh upstream")
    if dirty or "commits outside fresh upstream" in blockers:
        # Local work already blocks removal. The ignored-file and process scans
        # cost seconds per worktree and can list every reproducible file, so
        # skip them: a parked worktree with work stays cheap to recheck.
        return {"safe": False, "at": time.time(), "upstream": upstream,
                "head": wt.git(path, "rev-parse", "HEAD"), "blockers": blockers,
                "reproducible": [], "unique_ignored": [],
                "excluded_callers": [caller["pid"] for caller in callers]}
    reproducible, unique = outputs(path, declared, rebuildable)
    if unique:
        blockers.append(unique_blocker(unique))
    blockers.extend(declared_process_blockers(record))
    blockers.extend(path_processes(path, exclude={caller["pid"] for caller in callers}))
    # A PID can be reused only after its process exits; prove each one is unchanged.
    blockers.extend(f"caller process changed during inspection: {caller}"
                    for caller in callers if process_state(caller) != "live")
    return {"safe": not blockers, "at": time.time(), "upstream": upstream,
            "head": wt.git(path, "rev-parse", "HEAD"), "blockers": blockers,
            "reproducible": reproducible, "unique_ignored": unique,
            "excluded_callers": [caller["pid"] for caller in callers]}
