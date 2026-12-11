"""Bind an explicit loss decision to the files and commits in one worktree."""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import worktrees as wt
from worktree_config import relative_path
from worktree_safety import outputs


def file_fingerprint(root: Path, name: str) -> dict[str, Any]:
    relative_path(name)
    path = root / name
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        return {"path": name, "link": os.readlink(path)}
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Ambiguous discard scope: non-file or nested repository at {path}")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"path": name, "sha256": digest, "mode": stat.S_IMODE(info.st_mode)}


def hidden_index_flags(root: Path) -> None:
    """Refuse index flags that can hide work; sparse-checkout exclusions are expected.

    A skip-worktree entry is expected only in a sparse checkout, when the tree's own
    sparse patterns exclude the path and the path is absent from disk.
    """
    skipped = []
    for entry in wt.git(root, "ls-files", "-v", "-z").split("\0"):
        if not entry:
            continue
        if entry[0].islower():
            raise ValueError("Ambiguous discard scope: assume-unchanged index flags may hide work")
        if entry[0] == "S":
            skipped.append(entry[2:])
    if not skipped:
        return
    if wt.git(root, "config", "--type=bool", "--default=false", "core.sparseCheckout") != "true":
        raise ValueError("Ambiguous discard scope: skip-worktree index flags outside a sparse checkout may hide work")
    # Git's own matcher reports which paths the tree's sparse patterns include.
    included = [p for p in wt.git(root, "sparse-checkout", "check-rules", "-z",
                                  input="\0".join(skipped) + "\0").split("\0") if p]
    if included:
        raise ValueError(f"Ambiguous discard scope: skip-worktree on {len(included)} path(s) the sparse patterns "
                         f"include may hide work, e.g. {included[0]}")
    present = next((name for name in skipped if os.path.lexists(root / name)), None)
    if present:
        raise ValueError(f"Ambiguous discard scope: skip-worktree path present on disk may hide work: {present}")


def inventory(record: dict[str, Any], upstream: str, declared: list[str], rebuildable: Sequence[str] = ()) -> dict[str, Any]:
    path = Path(record["path"])
    index = wt.git(path, "ls-files", "--stage", "-z")
    if any(line.startswith("160000 ") for line in index.split("\0")):
        raise ValueError("Ambiguous discard scope: submodules require separate preservation")
    hidden_index_flags(path)
    untracked = sorted(p for p in wt.git(path, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if p)
    reproducible, unique = outputs(path, declared, rebuildable)
    patch = wt.git(path, "diff", "HEAD", "--binary", "--no-ext-diff", "--no-textconv")
    return {"head": wt.git(path, "rev-parse", "HEAD"), "branch": wt.git(path, "branch", "--show-current"),
            "upstream": upstream, "commits": wt.git(path, "cherry", upstream, "HEAD").splitlines(),
            "tracked_status": wt.git(path, "status", "--porcelain=v1", "--untracked-files=no"),
            "tracked_patch_sha256": hashlib.sha256(patch.encode()).hexdigest(),
            "index_sha256": hashlib.sha256(index.encode()).hexdigest(),
            "untracked": untracked, "ignored": sorted(unique), "reproducible": sorted(reproducible),
            "files": [file_fingerprint(path, name) for name in sorted(set(untracked + unique))]}
