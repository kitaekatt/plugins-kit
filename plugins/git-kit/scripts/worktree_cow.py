"""Copy-on-write clones of setup outputs from the source clone.

A setup step's ``recreate`` outputs come from a copy-on-write clone of the
source clone's outputs when the step's inputs are the same there. macOS uses
clonefile(2) (APFS); Linux uses a reflink copy. Other platforms, and a
filesystem pair that cannot clone, run the step instead: ``unavailable``
detects that with a probe clone before any output is touched. A clone that
fails after the probe passed raises.
"""

from __future__ import annotations

import ctypes
import errno
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import worktrees as wt

PLATFORM = sys.platform  # Read at call time, so a test can select another platform.
CLONE_NOFOLLOW = 0x0001  # clonefile(2): do not follow a symbolic link at the source.
FICLONE = 0x40049409  # Linux ioctl: share the source file's extents with the target.
# Errors that mean "these two paths cannot share blocks", not a broken system.
UNSUPPORTED = frozenset({errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV, errno.ENOTTY, errno.EINVAL})


def method() -> str | None:
    if PLATFORM == "darwin":
        return "clonefile"
    if PLATFORM.startswith("linux"):
        return "reflink"
    return None


def _clonefile(source: Path, target: Path) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.clonefile(os.fsencode(source), os.fsencode(target), CLONE_NOFOLLOW) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(source), None, str(target))


def _reflink_file(source: Path, target: Path) -> None:
    import fcntl

    with source.open("rb") as src, target.open("xb") as dst:
        fcntl.ioctl(dst.fileno(), FICLONE, src.fileno())


def unavailable(probe_source: Path, directory: Path) -> str | None:
    """Return why a clone from ``probe_source``'s filesystem into ``directory`` is impossible, or None."""
    kind = method()
    if kind is None:
        return f"copy-on-write is not supported on {PLATFORM}"
    target = directory / f".git-kit-cow-probe-{uuid.uuid4().hex}"
    try:
        (_clonefile if kind == "clonefile" else _reflink_file)(probe_source, target)
    except OSError as exc:
        if exc.errno in UNSUPPORTED:
            return f"copy-on-write unavailable from {probe_source} to {directory}: {exc.strerror}"
        raise
    finally:
        target.unlink(missing_ok=True)
    return None


def clone_tree(source: Path, target: Path) -> None:
    """Clone a file or directory tree; symbolic links stay links. Raises on any failure."""
    if target.exists() or target.is_symlink():
        raise ValueError(f"Clone target already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    kind = method()
    if kind == "clonefile":
        _clonefile(source, target)
        return
    if kind != "reflink":
        raise ValueError(f"copy-on-write is not supported on {PLATFORM}")
    cp = shutil.which("cp")
    if cp is None:
        raise ValueError("copy-on-write needs cp on PATH")
    subprocess.run([cp, "-R", "-P", "-T", "--reflink=always", "--", str(source), str(target)],
                   stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True)


def source_reason(source: Path, worktree: Path, step: Any, inputs: list[str]) -> str | None:
    """Return why the source clone's outputs cannot stand in for ``step``, or None.

    The source qualifies when every input that ``rerun_files`` maps to the step
    has the worktree's blob, and every output exists and is not older than
    the newest of those inputs (an input changed after the last build is stale).
    """
    if step.path_bound:
        return "path-bound steps always run"
    if not step.recreate:
        return "the step declares no recreate paths"
    if not inputs:
        return "no rerun_files input names this step"
    for name in inputs:
        if not (source / name).is_file():
            return f"source clone lacks input {name}"
        if wt.git(source, "hash-object", "--", name) != wt.git(worktree, "rev-parse", f"HEAD:{name}"):
            return f"input {name} differs in the source clone"
    newest = max((source / name).stat().st_mtime_ns for name in inputs)
    for name in step.recreate:
        output = source / name
        if output.is_symlink() or not output.exists():
            return f"source clone lacks output {name}"
        if output.lstat().st_mtime_ns < newest:
            return f"source output {name} is older than its inputs"
    return None
