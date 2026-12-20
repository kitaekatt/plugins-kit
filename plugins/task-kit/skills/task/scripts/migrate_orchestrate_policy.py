#!/usr/bin/env python3
"""Add task-local orchestrate policy guidance and report copied policy facts."""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence


SECTION = "### Sub-agent orchestration -- main-context preservation"
ROUTING_RULE = (
    "Before routing task work, follow `awesome-kit:orchestrate` step 2. Render once for the "
    "project and model when you start, resume, or compact the session, and reuse that output "
    "across tasks in the same context."
)
SECTION_RE = re.compile(r"^### Sub-agent orchestration\s+--\s+main-context preservation\s*$")
PINNED_PATTERNS = (
    re.compile(r"out of quota until", re.IGNORECASE),
    re.compile(r"\[default\]", re.IGNORECASE),
    re.compile(r"awesome-kit\s+0\.", re.IGNORECASE),
    re.compile(r"orchestration_guidance\.py", re.IGNORECASE),
    re.compile(r"reserve\s+is\s+held", re.IGNORECASE),
    re.compile(
        r"\b(?:claude|codex|gpt|opus|sonnet|haiku|gemini|o[0-9])"
        r"[\w .-]{0,40}\beffort\s*[:=]?\s*(?:high|medium)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\beffort\s*[:=]?\s*(?:high|medium)\b[\w .-]{0,40}"
        r"\b(?:claude|codex|gpt|opus|sonnet|haiku|gemini|o[0-9])",
        re.IGNORECASE,
    ),
)


@dataclass(frozen=True)
class PinnedLine:
    path: Path
    line_number: int
    text: str


@dataclass(frozen=True)
class MigrationResult:
    files_changed: int
    pinned_lines: tuple[PinnedLine, ...]


def _read_text(path: Path) -> tuple[str, str]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise OSError(f"cannot read {path}: {exc}") from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UnicodeError(f"cannot decode {path} as UTF-8: {exc}") from exc
    newline = "\r\n" if b"\r\n" in raw else "\n"
    return text, newline


def _task_folders(roots: Sequence[Path]) -> Iterable[Path]:
    found: set[Path] = set()
    for supplied_root in roots:
        root = supplied_root.expanduser().resolve()
        if not root.is_dir():
            raise NotADirectoryError(f"task root is not a readable directory: {root}")

        def onerror(error: OSError) -> None:
            raise OSError(f"cannot walk task root {root}: {error}") from error

        for current, directories, files in os.walk(root, topdown=True, onerror=onerror):
            directories.sort()
            if "task.yaml" in files:
                folder = Path(current)
                marker = folder / "task.yaml"
                # Reading the marker makes permission and encoding errors visible rather than
                # silently treating an unreadable directory as a task.
                _read_text(marker)
                if folder not in found:
                    found.add(folder)
                    yield folder


def _with_rule(text: str, newline: str) -> str | None:
    lines = text.splitlines(keepends=True)
    headings: list[tuple[int, str]] = []
    fence_char: str | None = None
    fence_length = 0
    for index, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        fence = re.match(r"^ {0,3}(`{3,}|~{3,})", stripped)
        if fence_char is None and fence:
            fence_char = fence.group(1)[0]
            fence_length = len(fence.group(1))
            continue
        if fence_char is not None:
            if re.match(rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_length},}}[ \t]*$", stripped):
                fence_char = None
                fence_length = 0
            continue
        heading = re.match(r"^ {0,3}(#{1,3})\s+", stripped)
        if heading:
            headings.append((index, line))
    section_start = next(
        (index for index, line in headings if SECTION_RE.fullmatch(line.strip())),
        None,
    )
    if section_start is None:
        return None

    section_end = len(lines)
    for index, _heading_line in headings:
        if index > section_start:
            section_end = index
            break
    active_lines: dict[int, str] = {}
    fence_char = None
    fence_length = 0
    for index in range(section_start, section_end):
        line = lines[index]
        stripped = line.rstrip("\r\n")
        fence = re.match(r"^ {0,3}(`{3,}|~{3,})", stripped)
        if fence_char is None and fence:
            fence_char = fence.group(1)[0]
            fence_length = len(fence.group(1))
            continue
        if fence_char is not None:
            if re.match(rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_length},}}[ \t]*$", stripped):
                fence_char = None
                fence_length = 0
            continue
        active_lines[index] = line.strip()
    if f"- {ROUTING_RULE}" in active_lines.values():
        return None

    heading = lines[section_start]
    if heading.endswith(("\n", "\r")):
        insertion = section_start + 1
        lines.insert(insertion, f"- {ROUTING_RULE}{newline}")
    else:
        lines[section_start] = f"{heading}{newline}- {ROUTING_RULE}{newline}"
    return "".join(lines)


def _is_pinned(line: str) -> bool:
    return any(pattern.search(line) for pattern in PINNED_PATTERNS)


def migrate(roots: Sequence[Path], *, apply: bool = False) -> MigrationResult:
    changed = 0
    pinned: list[PinnedLine] = []
    for folder in sorted(_task_folders(roots)):
        path = folder / "CLAUDE.md"
        if not path.exists():
            continue
        original, newline = _read_text(path)
        for line_number, line in enumerate(original.splitlines(), start=1):
            if _is_pinned(line):
                pinned.append(PinnedLine(path, line_number, line))
        migrated = _with_rule(original, newline)
        if migrated is not None and migrated != original:
            changed += 1
            if apply:
                try:
                    path.write_bytes(migrated.encode("utf-8"))
                except OSError as exc:
                    raise OSError(f"cannot write {path}: {exc}") from exc
    return MigrationResult(changed, tuple(pinned))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="+", type=Path, help="roots containing task folders")
    parser.add_argument("--apply", action="store_true", help="write changes; default is dry-run")
    args = parser.parse_args(argv)
    try:
        result = migrate(args.roots, apply=args.apply)
    except (OSError, UnicodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    action = "changed" if args.apply else "would change"
    print(f"Files {action}: {result.files_changed}")
    print(f"Pinned policy lines reported: {len(result.pinned_lines)}")
    for item in result.pinned_lines:
        print(f"{item.path}:{item.line_number}: {item.text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
