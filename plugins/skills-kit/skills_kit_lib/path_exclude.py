"""path_exclude -- the `exclude_paths:` config key, matched against file paths.

`exclude_paths:` is a top-level key in a skills-kit config layer. Its value is
a list of glob strings relative to the project root. A file that matches is no
audit subject in any lane and no link in a read-reach chain.

Glob rules (matched against the project-root-relative POSIX path, case
sensitive):

- `**` matches any number of directories, including none. `**/x` matches `x`
  at any depth; `d/**` matches `d` and everything under it.
- `*` and `?` match inside one path segment; they never cross `/`.
- A pattern that matches a directory excludes every file under it.

validate_patterns checks one layer's value; PathExcluder does the matching.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

KEY = "exclude_paths"

#: The `skipped` reason discover_all and the per-lane scripts report.
REASON = "config-exclude"


def validate_patterns(value, source: str) -> list[str]:
    """One layer's `exclude_paths:` value as a list of patterns.

    Raises ValueError naming `source` for a non-list value, a non-string or
    empty entry, or an absolute path.
    """
    if not isinstance(value, list):
        raise ValueError(
            f"{source}: '{KEY}:' must be a list of project-root-relative glob "
            f"strings; got {type(value).__name__} {value!r}"
        )
    patterns: list[str] = []
    for entry in value:
        if not isinstance(entry, str) or not entry.strip():
            raise ValueError(
                f"{source}: every '{KEY}:' entry must be a non-empty glob string; got {entry!r}"
            )
        pattern = entry.strip().replace("\\", "/")
        if pattern.startswith("/") or re.match(r"^[A-Za-z]:", pattern):
            raise ValueError(
                f"{source}: '{KEY}:' entry {entry!r} is absolute; give a path "
                "relative to the project root"
            )
        while pattern.startswith("./"):
            pattern = pattern[2:]
        patterns.append(pattern)
    return patterns


def _translate(pattern: str) -> re.Pattern:
    out: list[str] = []
    i = 0
    n = len(pattern)
    while i < n:
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("/**", i) and i + 3 == n:
            out.append("(?:/.*)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out))


class PathExcluder:
    """Match paths under `root` against a list of exclude_paths patterns."""

    def __init__(self, patterns: Iterable[str], root: Path) -> None:
        self.patterns = list(patterns)
        self.root = Path(root).resolve()
        self._regexes = [_translate(p.rstrip("/")) for p in self.patterns]

    def __bool__(self) -> bool:
        return bool(self._regexes)

    def relative(self, path: Path) -> str | None:
        """The root-relative POSIX path, or None for a path outside the root."""
        try:
            return Path(path).resolve().relative_to(self.root).as_posix()
        except ValueError:
            return None

    def excluded(self, path: Path) -> bool:
        if not self._regexes:
            return False
        rel = self.relative(path)
        if rel is None:
            return False
        parts = rel.split("/")
        prefixes = ["/".join(parts[: k + 1]) for k in range(len(parts))]
        return any(rx.fullmatch(prefix) for rx in self._regexes for prefix in prefixes)

    def split(self, paths: Iterable[Path]) -> tuple[list[Path], list[Path]]:
        """(kept, excluded), each in input order."""
        kept: list[Path] = []
        dropped: list[Path] = []
        for path in paths:
            (dropped if self.excluded(path) else kept).append(path)
        return kept, dropped
