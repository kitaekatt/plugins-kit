"""read_reach.py -- which project docs an agent is expected to read.

A project doc is `agent-read` when an agent surface reaches it through read
links, followed transitively; every other project doc is `unread`. The seeds
are only the markdown audit_skill and audit_claude_md subjects: SKILL.md, a
skill's reference docs, CLAUDE.md and AGENTS.md. Only markdown files carry a
chain: a non-markdown file (YAML, JSON, a script, a hook, settings, a .txt or
.rst doc) is never a seed and never passes reach on, though a markdown read
link to a .txt or .rst project doc still makes that doc agent-read. Every file
in a chain is a project doc or a seed, so a file outside the repo never is.

A link is a markdown link target, a backtick-quoted doc path, or an `@path`
import. A link on a line that says "Search when" is a search link and adds no
target. So is the link right after the word "search" in the inline form
search `<path>` for "<section>" (or search [Name](path) for "<section>");
other links on that line stay read links. Any other link is a read link.
A doc reached by any read link is agent-read, so a read link wins over a
search link to the same doc. The link forms are owned by cohesion-principles.md
`summarize_and_reference`.

A path resolves against the citer's directory, then the project root
(discover_project_doc.resolve_path_reference). A directory target reaches its
README.md, AGENTS.md or index.md.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Iterable

import discover_project_doc

AGENT_READ = "agent-read"
UNREAD = "unread"

_DOC_SUFFIX = r"\.(?:md|mdx|markdown|rst|txt|adoc)"
# Markdown link target, backtick-quoted doc path, or @import.
_LINK_RE = re.compile(
    r"\]\(<?([^)\s#>]+)"
    rf"|`([^`\s]+{_DOC_SUFFIX})(?:#[^`\s]*)?`"
    rf"|(?<![\w.])@([\w./-]+{_DOC_SUFFIX})"
)
_SEARCH_RE = re.compile(r"\bsearch when\b", re.IGNORECASE)
# Inline search link: search `<path>` for "<section>" (or a markdown link).
_INLINE_SEARCH_RE = re.compile(
    r'\bsearch\s+(?:`[^`\s]+`|\[[^\]]*\]\([^)\s]+\))\s+for\s+"', re.IGNORECASE
)
_INDEX_NAMES = ("README.md", "AGENTS.md", "index.md")
# Only these files carry a reach chain.
_MARKDOWN_SUFFIXES = (".md", ".mdx", ".markdown")


def _is_markdown(path: Path) -> bool:
    return path.suffix.lower() in _MARKDOWN_SUFFIXES


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _resolve(target: str, citer: Path, root: Path, known: dict[str, Path]) -> list[Path]:
    """The known docs a link target names: the file, or a directory's index docs."""
    if "://" in target or target.startswith("mailto:"):
        return []
    target = target.split("#", 1)[0]
    if not target:
        return []
    hit = discover_project_doc.resolve_path_reference(target, citer.parent, root, known)
    if hit is not None:
        return [hit]
    for base in (citer.parent, root):
        folder = os.path.normpath(os.path.join(str(base), target))
        if os.path.isdir(folder):
            return [
                known[key]
                for key in (os.path.join(folder, name) for name in _INDEX_NAMES)
                if key in known
            ]
    return []


def read_link_targets(citer: Path, root: Path, known: dict[str, Path]) -> list[Path]:
    """The known docs a markdown file reaches through read links."""
    out: list[Path] = []
    for line in _read(citer).splitlines():
        if _SEARCH_RE.search(line):
            continue
        searched = [m.span() for m in _INLINE_SEARCH_RE.finditer(line)]
        for match in _LINK_RE.finditer(line):
            if any(start <= match.start() < end for start, end in searched):
                continue
            target = next(g for g in match.groups() if g)
            out.extend(_resolve(target, citer, root, known))
    return out


def classify(
    docs: Iterable[Path],
    seeds: Iterable[Path],
    root: Path,
    exclude=None,
) -> tuple[dict[str, str], int]:
    """Map each project doc path (str) to AGENT_READ or UNREAD.

    `docs` are the project-doc subjects; `seeds` are the audit_skill and
    audit_claude_md subjects. Also returns how many seed files were used: the
    markdown seeds. `exclude` is an optional PathExcluder (the resolved
    `exclude_paths` config): a matching doc is dropped from the result and
    never followed, and a matching seed is not used.
    """
    docs = list(docs)
    seeds = list(seeds)
    if exclude:
        docs = [d for d in docs if not exclude.excluded(d)]
        seeds = [s for s in seeds if not exclude.excluded(s)]
    known = {os.path.normpath(str(d)): d for d in docs}
    reached: set[str] = set()
    frontier: list[Path] = []

    def reach(targets: list[Path]) -> None:
        for target in targets:
            key = os.path.normpath(str(target))
            if key not in reached:
                reached.add(key)
                if _is_markdown(target):
                    frontier.append(target)

    seeds = [seed for seed in seeds if _is_markdown(Path(seed))]
    for seed in seeds:
        reach(read_link_targets(seed, root, known))
    while frontier:
        reach(read_link_targets(frontier.pop(), root, known))

    groups = {
        str(d): AGENT_READ if os.path.normpath(str(d)) in reached else UNREAD for d in docs
    }
    return groups, len(seeds)
