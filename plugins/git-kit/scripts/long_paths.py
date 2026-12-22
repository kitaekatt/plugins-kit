"""Paths over Windows MAX_PATH (260): the extended-length form and tree removal."""

from __future__ import annotations

import ntpath
import os
import shutil
import stat
import sys
from pathlib import Path

_EXTENDED_PREFIX = "\\\\?\\"
_EXTENDED_UNC_PREFIX = "\\\\?\\UNC\\"


def extended_path(path: str) -> str:
    r"""Windows extended-length form of `path` (pure string logic, any host).

    `C:\a` -> `\\?\C:\a`; `\\server\share\a` -> `\\?\UNC\server\share\a`.
    A path already carrying a `\\?\` or `\\.\` prefix is returned unchanged.
    """
    path = path.replace("/", "\\")
    if path.startswith((_EXTENDED_PREFIX, "\\\\.\\")):
        return path
    full = ntpath.abspath(path)
    if full.startswith("\\\\"):
        return _EXTENDED_UNC_PREFIX + full[2:]
    return _EXTENDED_PREFIX + full


def rmtree(path: Path, *, windows: bool) -> None:
    """Remove a directory tree, clearing read-only bits; failures raise.

    `shutil.rmtree` builds every child path from the root it is given, so
    prefixing the root once covers the whole tree. It removes a symlink or
    junction inside the tree without following it.
    """

    def _onexc(func, p, exc):  # noqa: ANN001
        if isinstance(exc, PermissionError):
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            func(p)
            return
        raise exc

    target = extended_path(str(path)) if windows else path
    if sys.version_info >= (3, 12):
        shutil.rmtree(target, onexc=_onexc)
    else:  # pragma: no cover - the repo pins 3.12
        shutil.rmtree(target, onerror=lambda f, p, e: _onexc(f, p, e[1]))
