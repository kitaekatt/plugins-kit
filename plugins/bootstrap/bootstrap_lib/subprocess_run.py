"""Shared bounded subprocess capture for bootstrap installers."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from typing import Mapping


def run_captured(
    argv: str | Sequence[str],
    *,
    timeout: float,
    env: Mapping[str, str] | None = None,
    stdin_devnull: bool = True,
    kill_tree_on_timeout: bool = False,
) -> tuple[int, str, str]:
    """Run a command with separate stdout/stderr and an optional closed stdin."""
    if kill_tree_on_timeout:
        return _run_with_process_cleanup(argv, timeout, env, stdin_devnull)
    kwargs: dict[str, object] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "env": env,
    }
    if stdin_devnull:
        kwargs["stdin"] = subprocess.DEVNULL
    if isinstance(argv, str):
        kwargs["shell"] = True
    result = subprocess.run(argv, **kwargs)
    return result.returncode, result.stdout, result.stderr


def _run_with_process_cleanup(argv, timeout, env, stdin_devnull):
    # Files let us read partial output without waiting for EOF if a child
    # escapes cleanup while still holding an inherited output handle.
    with (
        tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as stdout,
        tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as stderr,
    ):
        proc = subprocess.Popen(
            argv, shell=isinstance(argv, str), env=env,
            stdin=subprocess.DEVNULL if stdin_devnull else None,
            stdout=stdout, stderr=stderr, start_new_session=sys.platform != "win32",
        )
        try:
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_process_tree(proc)
            stdout.seek(0)
            stderr.seek(0)
            raise subprocess.TimeoutExpired(argv, timeout, stdout.read(), stderr.read()) from None
        except BaseException:
            kill_process_tree(proc)
            raise
        stdout.seek(0)
        stderr.seek(0)
        return returncode, stdout.read(), stderr.read()


def kill_process_tree(proc: subprocess.Popen) -> None:
    """Terminate a child started in its own POSIX session, or a Windows tree."""
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=30,
            )
        else:
            # The leader may have exited already, but its group can still exist.
            os.killpg(proc.pid, signal.SIGKILL)
    except (subprocess.SubprocessError, OSError):
        pass

    # Fall back to the direct child if group cleanup failed. Cleanup errors
    # must leave the original timeout and captured diagnostic intact.
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=30)
    except (subprocess.SubprocessError, OSError):
        pass
