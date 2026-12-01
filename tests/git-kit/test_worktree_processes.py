"""POSIX process facts. Run: uv run --extra dev pytest tests/git-kit/test_worktree_processes.py -q.

Trigger: a change to worktree_processes or to its callers in worktree_safety
and worktree_migration. Holder records store `ps -o lstart=` text (local time)
and Claude Code's sessions/<pid>.json stores it in UTC: a different string
reads a live holder as dead. On macOS, /bin/ps is setuid root and the Codex
sandbox refuses to run it, so the evidence must come from the kernel.
"""

from __future__ import annotations

import calendar
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import worktree_safety as safety

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX process facts")


def ps(*args: str, utc: bool = False) -> str:
    env = {**os.environ, "TZ": "UTC"} if utc else None
    return subprocess.run(["ps", *args], capture_output=True, text=True, check=True, env=env).stdout


def test_start_text_pads_a_single_digit_day() -> None:
    """ps lstart is "%a %b %e %H:%M:%S %Y": a one-digit day gets a leading space."""
    import worktree_processes as procs

    assert procs.start_text(calendar.timegm((2026, 12, 1, 10, 8, 40, 0, 0, 0)), utc=True) == "Tue Dec  1 10:08:40 2026"
    assert procs.start_text(calendar.timegm((2026, 11, 30, 23, 59, 9, 0, 0, 0)), utc=True) == "Mon Nov 30 23:59:09 2026"


@posix
@pytest.mark.parametrize("utc", [False, True], ids=["local", "utc"])
def test_start_equals_ps_lstart_for_every_live_process(utc: bool) -> None:
    import worktree_processes as procs

    compared = 0
    for line in ps("-axo", "pid=,lstart=", utc=utc).splitlines():
        pid, expected = line.strip().split(None, 1)
        try:
            actual = procs.start(int(pid), utc=utc)
        except ProcessLookupError:
            continue  # Exited after the listing.
        assert actual == expected, f"pid {pid}"
        compared += 1
    assert compared >= 3


@posix
def test_info_and_census_equal_ps_for_a_child() -> None:
    import worktree_processes as procs

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "two words", "x"],
                             stdin=subprocess.DEVNULL)
    try:
        parent, executable = ps("-p", str(child.pid), "-o", "ppid=,comm=").strip().split(None, 1)
        expected = {"ppid": int(parent), "executable": executable,
                    "command": ps("-p", str(child.pid), "-o", "args=").strip()}
        assert procs.info(child.pid) == expected
        assert {**expected, "pid": child.pid} in procs.table()
    finally:
        child.kill()
        child.wait()
    with pytest.raises(ProcessLookupError):
        procs.start(child.pid)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS reads the kernel; Linux runs ps, which is not setuid")
def test_macos_process_evidence_runs_no_ps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import worktree_migration as migration

    utc_start = ps("-p", str(os.getpid()), "-o", "lstart=", utc=True).strip()
    real_run = subprocess.run

    def refuse_ps(argv, *args, **kwargs):
        if Path(argv[0]).name == "ps":
            raise PermissionError(1, "Operation not permitted", argv[0])  # As the Codex sandbox refuses it.
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", refuse_ps)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.DEVNULL)
    try:
        identity = safety.process_identity(os.getpid())
        assert safety.process_state(identity) == "live"
        assert safety.process_info(os.getpid())["ppid"] == os.getppid()
        assert safety.process_identity(child.pid) in safety.descendant_processes({os.getpid()})
        assert isinstance(migration.claude_processes(), list)
        assert safety.path_processes(tmp_path) == []
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
        (tmp_path / "sessions").mkdir()
        (tmp_path / "sessions" / f"{os.getpid()}.json").write_text(json.dumps(
            {"sessionId": "s-1", "procStart": utc_start}))
        assert safety.session_file_id(os.getpid()) == "s-1"
    finally:
        child.kill()
        child.wait()


@posix
def test_hidden_command_line_is_unknown_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A sandbox (Codex Seatbelt) hides other processes' argv: never read that as "no Claude, no use"."""
    import worktree_processes as procs

    monkeypatch.setattr(procs, "table", lambda: [{"pid": 4242, "ppid": 1, "executable": "2.1.333", "command": None}])
    assert safety.holder_state({"pid": 99999999, "start": "gone", "executable": "claude",
                                "session": "still-working"}) == "uncertain"
    if sys.platform == "darwin":
        assert any("uncertain process 4242" in blocker for blocker in safety.path_processes(tmp_path))


@pytest.mark.skipif(sys.platform != "darwin", reason="KERN_PROCARGS2 is macOS")
@pytest.mark.parametrize("error", ["EINVAL", "EIO"])
def test_unreadable_argv_reads_as_ps_shows_it(monkeypatch: pytest.MonkeyPatch, error: str) -> None:
    """EINVAL (another user) and EIO (exec or exit during the read): ps shows "(name)", no argv."""
    import errno

    import worktree_processes as procs

    real_sysctl = procs._sysctl

    def argv_read_fails(name: list[int], size: int) -> bytes:
        if name[:2] == [1, 49]:
            raise OSError(getattr(errno, error), error)
        return real_sysctl(name, size)

    monkeypatch.setattr(procs, "_sysctl", argv_read_fails)
    short_name = ps("-p", str(os.getpid()), "-o", "ucomm=").strip()
    assert procs.info(os.getpid()) == {"ppid": os.getppid(), "executable": short_name, "command": ""}


@pytest.mark.skipif(sys.platform != "darwin", reason="KERN_PROCARGS2 is macOS")
def test_sandboxed_zombie_is_no_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Codex sandbox refuses a zombie's argv (EPERM); a zombie holds nothing, so it is not hidden evidence."""
    import errno
    import time

    import worktree_processes as procs

    real_sysctl = procs._sysctl

    def sandboxed(name: list[int], size: int) -> bytes:
        if name[:2] == [1, 49]:
            raise OSError(errno.EPERM, "Operation not permitted")
        return real_sysctl(name, size)

    monkeypatch.setattr(procs, "_sysctl", sandboxed)
    exited = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        while not ps("-p", str(exited.pid), "-o", "stat=").strip().startswith("Z"):  # Exited, not yet reaped.
            time.sleep(0.05)
        assert procs.info(exited.pid)["command"] == ""
        assert procs.info(os.getpid())["command"] is None
    finally:
        exited.wait()


@pytest.mark.skipif(sys.platform != "darwin", reason="the sandbox EPERM case is macOS Seatbelt")
def test_process_state_ignores_kill_eperm_and_still_sees_exit(monkeypatch):
    """A sandbox returns EPERM for kill(pid, 0) on a live caller; the native start identity decides."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.DEVNULL)
    identity = safety.process_identity(child.pid)

    def eperm(pid, sig):
        raise PermissionError(1, "Operation not permitted")

    try:
        with monkeypatch.context() as patched:
            patched.setattr(os, "kill", eperm)
            assert safety.process_state(identity) == "live"
    finally:
        child.kill()
        child.wait()
    with monkeypatch.context() as patched:
        patched.setattr(os, "kill", eperm)
        assert safety.process_state(identity) == "dead"
