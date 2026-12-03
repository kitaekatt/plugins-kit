"""Keep a session's SessionStart env files bounded, whichever hook wrote them.

Claude Code joins every ``setup-hook-N.sh`` and ``sessionstart-hook-N.sh`` in
``<config dir>/session-env/<session id>/`` into the set-up it runs before EACH
Bash command. On Windows it refuses every command once that set-up passes
about 7.7 KB (8000 bytes less a 300-byte margin, each double quote and
backslash counted twice), with "the set-up that it runs before each command
takes up nearly all that the shell on Windows accepts". Claude Code reuses one
file per hook for the whole session and never truncates it, so a hook that
appends on every SessionStart (each startup, resume, compact and clear) grows
its file until every Bash command in the session is refused. Measured
2026-12-03: one session's openai-codex block appeared 16 times (4.8 KB).

Bootstrap's own block is already bounded (``session_env.flush`` rewrites it).
This module bounds the other hooks' files too. For a file whose every line is
a plain literal assignment -- the shape Claude Code itself recognises, so no
line can read another variable or run a command -- it keeps only the last
assignment of each name, in the order those last assignments appear. Sourcing
the result exports exactly what sourcing the original did. A file with any
other line is left alone, as is a file that both exports a name and assigns it
without ``export``.

The UserPromptSubmit hook runs this in the background on each prompt, after
SessionStart hooks have finished. Claude Code caches the joined set-up per
session and rebuilds it only after a SessionStart hook run, a CwdChanged or
FileChanged hook, or a working-directory change, so a compaction takes effect
at the next SessionStart: a file holds at most one appended block more than
its compact form.

Usage: session_env_compact.py --dir <session-env dir>

Stdlib only: the hook runs it as a file under bootstrap's standalone
interpreter, with ``-I``.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import OrderedDict
from pathlib import Path
from typing import List, Optional

# Claude Code's own test for "a plain assignment" (2.1.335), plus the name
# group and the export prefix as separate groups.
_LINE_RE = re.compile(
    r"""^(?:\s*(?:\#.*)?|(export\ +|declare\ -x\ +)?([A-Za-z_]\w*)="""
    r"""((?:[\w@%+=:,./-]|'[^'\0]*'|"(?:[^"\\$`\0]|\\[^\0])*")*))$""",
    re.VERBOSE,
)

_FILE_RE = re.compile(r"^(?:setup|sessionstart)-hook-\d+\.sh$")

TMP_PREFIX = "."
TMP_SUFFIX = ".compact-tmp"


def compact_text(text: str) -> Optional[str]:
    """The compact form of ``text``, or ``None`` when it must stay as it is.

    ``None`` means the text is already compact, or holds a line that is not a
    plain literal assignment, or exports a name it also assigns plainly.
    """
    last: "OrderedDict[str, str]" = OrderedDict()
    exported: dict[str, bool] = {}
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        match = _LINE_RE.match(line)
        if match is None:
            return None
        name = match.group(2)
        if name is None:
            continue  # blank line or comment
        is_export = match.group(1) is not None
        if exported.setdefault(name, is_export) != is_export:
            return None
        last.pop(name, None)
        last[name] = line + "\n"
    compact = "".join(last.values())
    return None if compact == text else compact


def _replace_if_unchanged(path: Path, original: str, new: str) -> bool:
    """Write ``new`` over ``path`` unless the file changed since it was read."""
    tmp = path.with_name(TMP_PREFIX + path.name + TMP_SUFFIX)
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(new)
    try:
        if path.read_text(encoding="utf-8") != original:
            return False  # another writer got there first; the next prompt retries
        os.replace(tmp, path)
        return True
    finally:
        if tmp.exists():
            tmp.unlink()


def compact_dir(env_dir: Path) -> List[str]:
    """Compact every eligible file in ``env_dir``; return the names rewritten."""
    env_dir = Path(env_dir)
    if not env_dir.is_dir():
        return []
    changed = []
    for path in sorted(env_dir.iterdir()):
        if not _FILE_RE.match(path.name) or not path.is_file():
            continue
        original = path.read_text(encoding="utf-8")
        new = compact_text(original)
        if new is not None and _replace_if_unchanged(path, original, new):
            changed.append(path.name)
    return changed


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", required=True, help="the session's session-env directory")
    args = parser.parse_args(argv)
    env_dir = Path(args.dir)
    sizes = {}
    if env_dir.is_dir():
        sizes = {p.name: p.stat().st_size for p in env_dir.iterdir() if p.is_file()}
    for name in compact_dir(env_dir):
        after = (env_dir / name).stat().st_size
        print(f"session-env compact: {name} {sizes.get(name, 0)} -> {after} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
