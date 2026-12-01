"""Which harness session is calling (Claude Code or Codex): its session id, its process, and its transcript.

Claude Code exports two variables into the subprocesses it starts (Bash and PowerShell tool commands and
hook commands), documented at https://code.claude.com/docs/en/env-vars:

- ``CLAUDE_CODE_SESSION_ID`` -- the session id; it matches the hook input's ``session_id`` and is updated on
  ``/clear``.
- ``CLAUDE_PID`` -- the Claude Code process's own process id (Claude Code 2.1.214 or later).

The process is NOT found by looking for "claude" in the names of the caller's ancestors: a Bash tool command
runs under a short-lived ``zsh -c "source ~/.claude/shell-snapshots/..."`` shell whose command line contains
"claude", and that shell dies when the command returns. ``CLAUDE_PID`` is accepted only when it names a live
ancestor of the caller, so a stale or copied variable can never name an unrelated process.

Codex exports ``CODEX_THREAD_ID`` (the thread id, the id its rollout transcript is named by) into the commands it
runs, and no process id. Its process is the nearest ancestor whose executable name is ``codex`` (``codex.exe`` on
Windows): the native binary, which runs every tool command beneath it. Inside the Codex sandbox the process table
cannot be listed, so ancestors are read one parent at a time, never through a full process listing.

When both harnesses' variables are present (a Codex run started from a Claude Code tool command inherits
Claude's), the harness whose process is the NEARER ancestor is the caller.

Nothing here imports the dashboard package; ``task.py`` and every other ``task_system`` module may use it.
"""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import psutil

from . import procstamp

SESSION_ID_ENV = "CLAUDE_CODE_SESSION_ID"
PID_ENV = "CLAUDE_PID"
AGENT_DEPTH_ENV = "TASK_KIT_AGENT_DEPTH"
CONFIG_DIR_ENV = "CLAUDE_CONFIG_DIR"
HARNESS = "claude-code"
CODEX_THREAD_ENV = "CODEX_THREAD_ID"
CODEX_HOME_ENV = "CODEX_HOME"
CODEX_HARNESS = "codex"
CODEX_PROCESS_NAMES = ("codex", "codex.exe")
_SESSION_ID_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class IdentityError(RuntimeError):
    """The caller's harness process cannot be established; the message says why."""


@dataclass(frozen=True)
class Identity:
    session_id: str
    pid: int
    stamp: procstamp.Stamp
    harness: str = HARNESS


def _environ(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def session_id(env: Mapping[str, str] | None = None) -> str | None:
    """The Claude Code session id, or None when this is not a Claude Code subprocess."""
    value = _environ(env).get(SESSION_ID_ENV, "").strip()
    return value or None


def codex_thread_id(env: Mapping[str, str] | None = None) -> str | None:
    """The Codex thread id, or None when this is not a Codex subprocess."""
    value = _environ(env).get(CODEX_THREAD_ENV, "").strip()
    return value or None


def in_harness(env: Mapping[str, str] | None = None) -> bool:
    """True when a harness this module recognizes (Claude Code or Codex) started the calling process."""
    return session_id(env) is not None or codex_thread_id(env) is not None


def harness_label(harness: str) -> str:
    """How a record's harness is named in a ``session:`` line."""
    return "Codex thread" if harness == CODEX_HARNESS else "session"


def in_dashboard_run(env: Mapping[str, str] | None = None) -> bool:
    """True inside a dashboard run's command: such a process shows the dashboard's work and never registers."""
    return AGENT_DEPTH_ENV in _environ(env)


def _ancestors(start_pid: int | None = None) -> list[psutil.Process]:
    """The ancestors of ``start_pid`` (default: this process), nearest first, read one parent at a time.

    ``psutil.Process.parents`` lists the whole process table first, which the Codex sandbox refuses. The walk stops
    at the first parent it may not read (above the harness, such as ``login``) or that started after its child
    (a reused process id).
    """
    start = os.getpid() if start_pid is None else start_pid
    try:
        child = psutil.Process(start)
        child_created = child.create_time()
        parent_pid = child.ppid()
    except psutil.NoSuchProcess:
        raise IdentityError(f"process {start} is not running, so its ancestry cannot be read") from None
    except psutil.AccessDenied as exc:
        raise IdentityError(f"the ancestry of process {start} cannot be read: {exc}") from exc
    found: list[psutil.Process] = []
    seen = {start}
    while parent_pid > 0 and parent_pid not in seen:
        try:
            parent = psutil.Process(parent_pid)
            created = parent.create_time()
            if created > child_created:
                break
            next_pid = parent.ppid()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            break
        found.append(parent)
        seen.add(parent_pid)
        child_created, parent_pid = created, next_pid
    return found


def _process_name(process: psutil.Process) -> str:
    try:
        return process.name()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return ""


def codex_process(start_pid: int | None = None,
                  ancestors: list[psutil.Process] | None = None) -> psutil.Process:
    """The Codex process: the nearest ancestor of ``start_pid`` (default: this process) named ``codex``."""
    chain = _ancestors(start_pid) if ancestors is None else ancestors
    for process in chain:
        if _process_name(process).lower() in CODEX_PROCESS_NAMES:
            return process
    raise IdentityError(
        f"{CODEX_THREAD_ENV} is set but no ancestor process is named codex, so the Codex process cannot be "
        "established")


def claude_process(env: Mapping[str, str] | None = None, start_pid: int | None = None,
                   ancestors: list[psutil.Process] | None = None) -> psutil.Process:
    """The Claude Code process: ``CLAUDE_PID``, accepted only as a live ancestor of ``start_pid`` (default: this process)."""
    raw = _environ(env).get(PID_ENV, "").strip()
    if not raw:
        raise IdentityError(
            f"{PID_ENV} is not set, so the Claude Code process cannot be established "
            "(Claude Code 2.1.214 or later sets it in the subprocesses it starts)")
    if not raw.isdigit() or int(raw) <= 0:
        raise IdentityError(f"{PID_ENV} is {raw!r}, not a process id")
    pid = int(raw)
    try:
        process = psutil.Process(pid)
        if process.status() == psutil.STATUS_ZOMBIE:
            raise psutil.NoSuchProcess(pid)
    except psutil.NoSuchProcess:
        raise IdentityError(f"{PID_ENV} names process {pid}, which is not running") from None
    start = os.getpid() if start_pid is None else start_pid
    chain = _ancestors(start_pid) if ancestors is None else ancestors
    if pid not in {parent.pid for parent in chain}:
        raise IdentityError(
            f"{PID_ENV} names process {pid}, which is not an ancestor of process {start}; "
            "it is a stale or copied value, so it is not used")
    return process


def resolve_identity(env: Mapping[str, str] | None = None, start_pid: int | None = None) -> Identity:
    """The caller's session id, harness process and process stamp; raises :class:`IdentityError` when any is missing.

    Windows was measured on 2026-11-12 (Claude Code on Windows 11, Git Bash and PowerShell tool commands):
    ``CLAUDE_PID`` names ``claude.exe`` as a live ancestor of both, and psutil's creation time of that process
    read bit-identically across 200 reads, so the same checks apply on every platform.
    """
    env = _environ(env)
    claude_id, codex_id = session_id(env), codex_thread_id(env)
    if claude_id is None and codex_id is None:
        raise IdentityError(f"neither {SESSION_ID_ENV} nor {CODEX_THREAD_ENV} is set: this is not a Claude Code "
                            "or Codex subprocess")
    chain = _ancestors(start_pid)
    found: list[tuple[int, str, str, psutil.Process]] = []
    errors: list[str] = []
    for sid, name, locate in ((claude_id, HARNESS, lambda: claude_process(env, start_pid, chain)),
                              (codex_id, CODEX_HARNESS, lambda: codex_process(start_pid, chain))):
        if sid is None:
            continue
        try:
            process = locate()
        except IdentityError as exc:
            errors.append(str(exc))
            continue
        nearness = next(i for i, parent in enumerate(chain) if parent.pid == process.pid)
        found.append((nearness, sid, name, process))
    if not found:
        raise IdentityError("; ".join(errors))
    _nearness, sid, name, process = min(found, key=lambda item: item[0])
    try:
        stamp = procstamp.stamp_of(process.pid)
    except procstamp.StampError as exc:
        raise IdentityError(str(exc)) from exc
    if stamp is None:
        raise IdentityError(f"the {name} process {process.pid} stopped running")
    return Identity(sid, process.pid, stamp, name)


@dataclass(frozen=True)
class TranscriptLookup:
    """``path`` is home-relative (``~/...``) when exactly one transcript was found under the home directory."""

    path: str | None
    note: str | None


def find_transcript(session: str, env: Mapping[str, str] | None = None, home: Path | None = None,
                    harness: str = HARNESS) -> TranscriptLookup:
    """The one transcript of ``session``, home-relative; else a note why not.

    Claude Code: ``${CLAUDE_CONFIG_DIR:-~/.claude}/projects/*/<session>.jsonl``. Codex:
    ``${CODEX_HOME:-~/.codex}/sessions/<yyyy>/<mm>/<dd>/rollout-*-<thread>.jsonl``.
    """
    env = _environ(env)
    if not _SESSION_ID_SAFE.match(session):
        return TranscriptLookup(None, f"the session id {session!r} cannot name a transcript")
    home_dir = Path(os.path.expanduser("~")) if home is None else Path(home)
    if harness == CODEX_HARNESS:
        configured = env.get(CODEX_HOME_ENV, "").strip()
        search_dir = (Path(configured) if configured else home_dir / ".codex") / "sessions"
        pattern = os.path.join(glob.escape(str(search_dir)), "*", "*", "*", f"rollout-*-{session}.jsonl")
    else:
        configured = env.get(CONFIG_DIR_ENV, "").strip()
        search_dir = (Path(configured) if configured else home_dir / ".claude") / "projects"
        pattern = os.path.join(glob.escape(str(search_dir)), "*", f"{session}.jsonl")
    matches = sorted(glob.glob(pattern))
    if not matches:
        return TranscriptLookup(None, f"no transcript for session {session[:8]} under {search_dir}")
    if len(matches) > 1:
        return TranscriptLookup(None, f"{len(matches)} transcripts match session {session[:8]} under "
                                      f"{search_dir}; none is recorded")
    found = Path(matches[0])
    for base in (home_dir, home_dir.resolve()):
        for candidate in (found, found.resolve()):
            try:
                relative = candidate.relative_to(base)
            except ValueError:
                continue
            return TranscriptLookup("~/" + relative.as_posix(), None)
    return TranscriptLookup(None, f"the transcript for session {session[:8]} is not under the home directory; "
                                  "it is not recorded")
