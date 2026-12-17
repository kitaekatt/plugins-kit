#!/usr/bin/env python3
"""check_content_loss.py -- measure what a remediation phase deleted, broke or missed.

The md-domain audit procedure runs this before and after its remediation phase
so that lost content, dangling pointers, undelivered moves and missed size
targets are MEASURED instead of taken from lane self-reports ("applied" has been
reported for edits that missed their targets, and pointers have been added to
files that do not exist).

Two verbs:

    check_content_loss.py snapshot --root R --out SNAP
            [--move SRC=DEST]... [--whole-file-move SRC=DEST]...
            [--target PATH=lines:N|tokens:N|chars:N]... PATH...
        Record the pre-image (the content, or "absent") of every named PATH,
        every move SRC and DEST, and every target PATH, relative to R, into the
        JSON file SNAP, together with the declared moves and targets. Name every
        file the remediation may edit. A move or whole-file-move SRC must exist.
        The tool writes only the file --out names.

        A SRC that also carries a --target is a size source, and every move out
        of it is part of a size plan: snapshot refuses (exit 2, writing nothing)
        each such move whose DEST is outside SRC's directory scope, naming the
        move, the reason and the rule. Scope: a CLAUDE.md, CLAUDE.local.md or
        AGENTS.md scopes to its own directory, a SKILL.md or a file under a
        directory holding one (a skill reference) to the skill's directory, any
        other document to its own directory. DEST is in scope when it is not a
        CLAUDE.md-family file, its directory is the scope directory or below it,
        and no directory strictly below the scope down to DEST's directory holds
        a CLAUDE.md-family file (for a skill: another SKILL.md). So for a
        CLAUDE.md source the nearest CLAUDE.md at or above DEST's directory is
        the source itself. A move out of a source with no --target is not
        checked: a scoping relocation runs in its own round.

    check_content_loss.py check --root R --snapshot SNAP
            [--justify J.json] [--anchor-loss error|report] [--json]
        Compare each snapshotted path's pre-image with its current content.

A UNIT is one of: a list item or paragraph (a line with its wrapped continuation
lines joined), a heading, a fenced code block (the whole block, indentation and
case kept exactly), a table header, or a table row (normalized cell by cell and
joined to its header cells, so a row cannot be read without its columns). HTML
comments are stripped before unitizing, outside code blocks and inline code spans
and only when terminated: they neither deliver nor count.
Prose is normalized by collapsing whitespace outside code spans, stripping
list/quote/heading markers and paired `*` emphasis, and resolving every markdown
link target (inline, reference-style, table cells) to a root-relative path with
the link title dropped, so a correctly rebased link still matches. Case,
operators, digits, negations and punctuation are all kept; a code block (fenced
or indented) is compared exactly, line endings and trailing whitespace aside.
A `[label]: text` line is a reference definition only when text is a URL or
path token (optionally followed by a title); any other such line is prose. Every unit with a word character in any
script is tracked and has a stable id printed with each error:

    <path>#L<pre start line>:<first 8 hex of sha1 of the unit's normalized text>

Accounting is by EXACT normalized match on a MULTISET of units; there is no
similarity-based acceptance. A tracked pre unit of SRC is ACCOUNTED only by
(a) the same unit still in SRC's post units under the SAME heading path (each post
copy accounts once; a unit that moved under another heading is unaccounted),
(b) a unit NEWLY present in a declared destination of SRC, i.e. present in DEST
post more times than in DEST pre (each delivered copy accounts once), (c) a
verified justification. A unit cut in two (a split) is not accounted: it needs a
justification. Every other
pre unit is an error whatever its near matches; the nearest changed or new unit
is only REPORTED on the error (near_match, near_text) to help write a justification.

Errors (exit 1):

    unaccounted_removal  an unaccounted pre unit in a file with no declared
                         destination. One error per unit, no minimum count.
    move_incomplete      the same, for a file with declared destinations; also a
                         declared destination that gained no unit of its source.
    anchor_loss          an unaccounted unit with anchors, none of which appears
                         in its own file's post content or in its destinations'
                         post content. With --anchor-loss report it is a REPORT.
    destination_missing  a declared DEST that is absent after the run; for
                         --move also one whose content is unchanged.
    pointer_missing      a --move SRC whose post content (outside HTML comments,
                         code fences and code spans) holds no inline, full,
                         collapsed or shortcut reference link, or backtick path,
                         resolving to DEST. A link resolves relative to its own
                         file; only a leading "/" means the root.
    target_deleted       a snapshotted path that existed and is absent after,
                         unless declared by --whole-file-move SRC=DEST (or a
                         declared destination, which destination_missing owns).
    target_missed        a --target limit (lines = effective lines, tokens =
                         characters / 4, chars = file characters) exceeded.
    dangling_pointer     a markdown link or backtick relative path to a .md file
                         that the post content carries and the pre content did
                         not, whose target does not exist (a link only beside its
                         own file, a backtick path also under R); and, for a
                         --whole-file-move whose SRC is gone, any link in any
                         markdown file under R that still points at SRC.
    justification_unverified  a corrected or duplicate-of justification that
                         does not verify.

REPORT sections: sizes (pre/post effective lines, non-blank lines, approx
tokens, chars, for every snapshotted path), justified, unused_justifications
and, with --anchor-loss report, anchor_loss.

J.json is a list of {"unit": "<unit id printed by check>", "reason": R}. R is
"falsified: <why>", "default: <why>", "restated-at <path>:<line>: <why>" (an
operator ATTESTATION that a paraphrase of the unit lives there: only checked
mechanically, and listed apart under reports.attested; see below),
"corrected: <why>" (an in-place edit; the
reason must name the replacement, either its post unit id or its full unit text,
and that unit must be in SRC's post content and not in SRC's pre content; one
replacement serves one correction) or "duplicate-of <path>:<line>" (a unit of
the cited file that starts or runs within +-3 lines of the cited line must equal
the unit exactly after normalization; never a substring; a heading never
verifies). restated-at is accepted only when the cited file exists, a non-heading,
non-empty unit starts or runs within +-3 lines of the cited line, and that unit
holds every number (with its unit, so 30 ms is not 30 s) of the removed unit and
has exactly the same negation words (never, not, no, without, cannot, n't) and
operators (< > = !) - otherwise justification_unverified. The unit must be an
id present in the snapshot, the reason prefix must be one of the five with a non-empty remainder (or a path and positive
line), and a unit may be justified once; any violation is a usage error
(exit 2). A justification clears every error of its unit.

Anchors (compared case-insensitively): inline code spans of 3+ characters,
UPPER_SNAKE identifiers, relative paths and filenames with a known extension,
dotted identifiers (a.b, Class._x), and numbers of 2+ digits or with a unit.
Survival is judged on word boundaries (a letter, digit or underscore may not
precede or follow the anchor), the same way anchors are extracted. A unit is lost
only when none of its anchors survives, so one surviving anchor can shield its
neighbours' lost ones.

Cost: units are compared by hash (a Counter of normalized texts), so accounting
is linear in the number of units. Near-match labelling is bounded (NEAR_BUDGET
labels per run, posting lists capped at NEAR_POSTING).

Exit codes: 0 no errors; 1 at least one ERROR; 2 usage error (bad arguments,
unreadable or version-1 snapshot, unreadable or invalid justify file, path
outside R, a size move out of its source's directory scope). An unexpected I/O error propagates as a traceback (exit 1, so a gate
fails closed). Stdlib only; run it under the bootstrap interpreter:

    "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" \\
      "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/check_content_loss.py" snapshot --root R --out SNAP PATH...
"""

import argparse
import functools
import hashlib
import json
import os
import posixpath
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

SNAPSHOT_VERSION = 2
CAP = 50
SHINGLE = 8
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
}
MD_SUFFIXES = (".md", ".markdown", ".mdx")
NEAR_BUDGET = 200                # unaccounted units that get a near-match label per run
NEAR_POSTING = 60                # tokens shared by more candidate units than this are skipped
DUPLICATE_WINDOW = 3
METRICS = ("lines", "tokens", "chars")
ERROR_ORDER = (
    "dangling_pointer", "destination_missing", "target_deleted", "target_missed",
    "pointer_missing", "move_incomplete", "unaccounted_removal", "anchor_loss",
    "justification_unverified",
)
FILE_EXTS = (
    "md|mdx|py|js|mjs|cjs|ts|tsx|jsx|json|jsonl|yaml|yml|toml|ini|cfg|conf|sh|bash|zsh|cmd|bat|ps1|"
    "cs|cpp|c|h|hpp|cc|java|kt|go|rs|rb|php|lua|sql|html|htm|css|scss|xml|csv|tsv|txt|rst|lock|log|"
    "uproject|uplugin|uasset|umap|usf|ush|ini|gradle|sln|csproj|props|targets|png|jpg|svg|pdf|exe|dll"
)


class UsageError(Exception):
    """A bad invocation: reported on stderr, exit code 2."""


# --------------------------------------------------------------------- paths

def _root(value: str) -> Path:
    root = Path(value)
    if not root.is_dir():
        raise UsageError(f"--root is not a directory: {value}")
    return root.resolve()


def _rel(root: Path, value: str) -> str:
    """Normalize PATH to a forward-slash path relative to root, refusing escapes."""
    p = Path(value)
    full = p if p.is_absolute() else root / p
    try:
        rel = Path(os.path.normpath(full)).relative_to(root)
    except ValueError:
        raise UsageError(f"path is outside --root: {value}") from None
    text = rel.as_posix()
    if text in ("", "."):
        raise UsageError(f"path names the root itself: {value}")
    return text


def _read(root: Path, rel: str):
    """Return the file's text, or None when absent. A directory is a usage error."""
    path = root / rel
    if path.is_dir():
        raise UsageError(f"path is a directory, not a file: {rel}")
    if not path.exists():
        return None
    return path.read_bytes().decode("utf-8", errors="replace")


# ------------------------------------------------------------------ measures

def effective_lines(text: str) -> int:
    lines = text.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    return len(lines)


def nonblank_lines(text: str) -> int:
    return sum(1 for ln in text.splitlines() if ln.strip())


def size_row(pre, post) -> dict:
    pre = pre or ""
    post = post or ""
    return {
        "pre_lines": effective_lines(pre), "post_lines": effective_lines(post),
        "pre_nonblank": nonblank_lines(pre), "post_nonblank": nonblank_lines(post),
        "pre_tokens": len(pre) // 4, "post_tokens": len(post) // 4,
        "pre_chars": len(pre), "post_chars": len(post),
    }


def measure(text: str, metric: str) -> int:
    if metric == "lines":
        return effective_lines(text)
    if metric == "tokens":
        return len(text) // 4
    return len(text)


# ------------------------------------------------------------------- anchors

_URL_RE = re.compile(r"[a-z][a-z0-9+.-]*://\S+", re.I)
_CODE_RE = re.compile(r"`([^`\n]{3,80})`")
_UPPER_RE = re.compile(r"(?<![\w])[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?![\w])")
_PATH_RE = re.compile(r"(?<![\w/.:~-])((?:\.{0,2}/)?(?:[\w.-]+/)+[\w.-]*[\w])(?![\w])")
_FILE_RE = re.compile(r"(?<![\w/.-])([\w-]+(?:\.[\w-]+)*\.(?:" + FILE_EXTS + r"))(?![\w])", re.I)
_DOTTED_RE = re.compile(r"(?<![\w.])([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+)(?![\w])")
_NUM_RE = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?)(?:\s?(ms|gb|mb|kb|s|h|d|m|%|x))?(?![\w]|\.\d)", re.I
)
_DOTTED_STOP = {"e.g", "i.e", "etc.", "vs.", "a.k.a"}
_TOKEN_RE = re.compile(r"[\w./-]+")
_TOKEN_CHARS = re.compile(r"^[\w./-]+$")


def _norm_anchor(value: str) -> str:
    v = value.strip().lower().replace("\\", "/")
    while v.startswith("./"):
        v = v[2:]
    return v.rstrip(".,;:-")


def _norm_num(number: str, unit) -> str:
    return (number + (unit or "")).lower()


_ANCHOR_HINT = re.compile(r"[`_/\d]|\w\.\w")


def extract_anchors(text: str) -> list:
    """Load-bearing literals of a unit, as (kind, normalized value) pairs, de-duplicated."""
    if not _ANCHOR_HINT.search(text):
        return []
    seen = {}
    plain = _URL_RE.sub(" ", text)

    def add(kind, value):
        norm = _norm_anchor(value) if kind != "num" else value
        if norm and (kind, norm) not in seen:
            seen[(kind, norm)] = True

    for m in _CODE_RE.finditer(plain):
        add("code", m.group(1))
    prose = _CODE_RE.sub(" ", plain)
    for m in _UPPER_RE.finditer(plain):
        add("upper", m.group(0))
    for m in _FILE_RE.finditer(plain):
        add("path", m.group(1))
    for m in _PATH_RE.finditer(prose):
        value = m.group(1)
        last = value.rsplit("/", 1)[-1]
        if "." in last.strip(".") or value.count("/") >= 2:
            add("path", value)
    for m in _DOTTED_RE.finditer(prose):
        if m.group(1).lower() not in _DOTTED_STOP:
            add("dotted", m.group(1))
    for m in _NUM_RE.finditer(prose):
        number, unit = m.group(1), m.group(2)
        if unit or len(number.split(".")[0]) >= 2:
            add("num", _norm_num(number, unit))
    return list(seen)


class PostTree:
    """The lowercased text of a set of post-run documents, indexed for anchor survival."""

    def __init__(self, texts):
        self.blob = "\n".join(texts).lower().replace("\\", "/")
        self._pos = None
        self._numbers = None

    def _index(self):
        pos = {}
        for m in re.finditer(r"\w+", self.blob):
            pos.setdefault(m.group(0), []).append(m.start())
        self._pos = pos
        self._numbers = {_norm_num(m.group(1), m.group(2)) for m in _NUM_RE.finditer(self.blob)}

    def survives(self, kind: str, value: str) -> bool:
        if self._pos is None:
            self._index()
        if kind == "num":
            return value in self._numbers
        first = _WORD_START.match(value)
        if not first:                                  # an anchor that starts with punctuation
            return re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", self.blob) is not None
        blob, size = self.blob, len(value)
        for start in self._pos.get(first.group(0), ()):    # same boundary the extractors use
            end = start + size
            if blob.startswith(value, start) and not (end < len(blob) and _WORD_CHAR.match(blob[end])):
                return True
        return False


_WORD_START = re.compile(r"\w+")
_WORD_CHAR = re.compile(r"\w")


# ------------------------------------------------------------ words

def words(text: str) -> list:
    return _WORD_START.findall(unicodedata.normalize("NFKC", text).casefold())


# --------------------------------------------------------------------- units

_LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_HEAD_RE = re.compile(r"^\s{0,3}#{1,6}\s")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_QUOTE_UNIT_RE = re.compile(r"^\s*>(?:[ \t]|$)")      # a quote marker needs its space: ">30 ms" is text
_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")
_CODE_SPAN_RE = re.compile(r"(`+)(.+?)\1")
_EMPH_RE = re.compile(r"(?<![\w*])(\*{1,3})(?=\S)(.+?)(?<=\S)\1(?![\w*])")
_LEAD_RE = re.compile(r"^(?:(?:[-+*]|\d+[.)])\s+|#{1,6}\s+)?")


def _quote_depth(raw: str) -> int:
    depth = 0
    while True:
        m = _QUOTE_UNIT_RE.match(raw)
        if not m:
            return depth
        depth, raw = depth + 1, raw[m.end():]


def _strip_quote_n(raw: str, depth: int) -> str:
    for _ in range(depth):
        m = _QUOTE_UNIT_RE.match(raw)
        if not m:
            break
        raw = raw[m.end():]
    return raw


def _strip_quote(raw: str) -> str:
    return _strip_quote_n(raw, 1000)


def _closes(line: str, fence: str) -> bool:
    s = line.strip()
    return len(s) >= len(fence) and s == fence[0] * len(s)


def _strip_comments(text: str) -> str:
    """Blank out HTML comments, keeping line numbers.

    A comment is recognized only outside fenced code and outside inline code spans, and
    only when it is terminated; an unterminated or code-quoted delimiter strips nothing.
    """
    if "<!--" not in text:
        return text
    lines = text.splitlines()
    last = max((i for i, ln in enumerate(lines) if "-->" in ln), default=-1)
    last_col = lines[last].rfind("-->") if last >= 0 else -1
    out, fence, depth, in_comment = [], None, 0, False
    list_ctx = in_code = False
    for i, line in enumerate(lines):
        if not in_comment:
            if fence:
                out.append(line)
                if _closes(_strip_quote_n(line, depth), fence):
                    fence = None
                continue
            fm = _FENCE_RE.match(_strip_quote(line))
            if fm:
                fence, depth = fm.group(1), _quote_depth(line)
                out.append(line)
                continue
            body = _strip_quote(line)
            if body.strip():                      # indented code (outside a list) is code, like a fence
                prev_blank = i == 0 or not _strip_quote(lines[i - 1]).strip()
                if _indent(body) >= 4 and not list_ctx and (prev_blank or in_code):
                    in_code = True
                    out.append(line)
                    continue
                in_code = False
                if _LIST_RE.match(body):
                    list_ctx = True
                elif _indent(body) == 0 and (prev_blank or _HEAD_RE.match(body)):
                    list_ctx = False
        spans = [(m.start(), m.end()) for m in _CODE_SPAN_RE.finditer(line)]
        kept, pos = [], 0
        while True:
            if in_comment:
                j = line.find("-->", pos)
                if j < 0:
                    break
                in_comment, pos = False, j + 3
                continue
            k = line.find("<!--", pos)
            while k >= 0 and any(a <= k < b for a, b in spans):
                k = line.find("<!--", k + 1)
            if k < 0:
                kept.append(line[pos:])
                break
            if not (i < last or (i == last and last_col >= k + 4)):
                kept.append(line[pos:])                       # unterminated: nothing is stripped
                break
            kept.append(line[pos:k])
            j = line.find("-->", k + 4)
            if j < 0:
                in_comment = True
                break
            pos = j + 3
        out.append("".join(kept))
    return "\n".join(out)


def _split_cells(line: str) -> list:
    s = line.strip().replace("\\|", "\x01")
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.replace("\x01", "|") for c in s.split("|")]


def _indent(raw: str) -> int:
    expanded = raw.expandtabs(4)
    return len(expanded) - len(expanded.lstrip(" "))


@functools.lru_cache(maxsize=12)
def _unitize(text: str) -> list:
    """Split text into units: dicts with line, kind (para, heading, fence, head, row) and lines.

    A list item, heading or code block (fenced, or indented outside a list) starts its own
    unit and a whole code block is ONE unit; a table header and each table row are units that
    keep the header cells; a non-blank line that follows a paragraph or list item joins it,
    so a wrapped continuation line is judged with the line it continues. Nothing inside a
    code block is interpreted: only its line endings and trailing whitespace are ignored.
    """
    lines = _strip_comments(text).splitlines()
    out, cur, i, n, list_ctx = [], None, 0, len(lines), False
    while i < n:
        raw = _strip_quote(lines[i])
        number, stripped = i + 1, raw.strip()
        fm = _FENCE_RE.match(raw)
        if fm:
            fence, depth, body, j = fm.group(1), _quote_depth(lines[i]), [], i + 1
            while j < n and not _closes(_strip_quote_n(lines[j], depth), fence):
                body.append(_strip_quote_n(lines[j], depth).rstrip())
                j += 1
            out.append({"line": number, "kind": "fence", "lines": [raw.strip()] + body + ([fence] if j < n else []),
                        "info": fm.group(2).strip(), "body": body})
            cur, i = None, j + 1
            continue
        if not stripped:
            cur, i = None, i + 1
            continue
        prev_blank = i == 0 or not _strip_quote(lines[i - 1]).strip()
        if prev_blank and not list_ctx and _indent(raw) >= 4:
            body, j = [], i
            while j < n:
                r = _strip_quote(lines[j])
                if not r.strip():
                    k = j + 1
                    while k < n and not _strip_quote(lines[k]).strip():
                        k += 1
                    if k < n and _indent(_strip_quote(lines[k])) >= 4:
                        body.append("")
                        j += 1
                        continue
                    break
                if _indent(r) < 4:
                    break
                body.append(r.rstrip())
                j += 1
            out.append({"line": number, "kind": "fence", "lines": body, "info": "indented", "body": body})
            cur, i = None, j
            continue
        if "|" in raw and i + 1 < n and "|" in lines[i + 1] and _SEP_RE.match(_strip_quote(lines[i + 1])):
            header = _split_cells(raw)
            out.append({"line": number, "kind": "head", "lines": [raw], "header": header, "cells": header})
            j = i + 2
            while j < n:
                row = _strip_quote(lines[j])
                if not row.strip() or "|" not in row:
                    break
                out.append({"line": j + 1, "kind": "row", "lines": [row], "header": header, "cells": _split_cells(row)})
                j += 1
            cur, i, list_ctx = None, j, False
            continue
        heading = bool(_HEAD_RE.match(raw))
        if _LIST_RE.match(raw):
            list_ctx = True
        elif _indent(raw) == 0 and (prev_blank or heading):
            list_ctx = False
        standalone = heading or stripped.startswith("|")
        if standalone or bool(_LIST_RE.match(raw)) or cur is None or not cur["join"]:
            cur = {"line": number, "kind": "heading" if heading else "para", "lines": [raw], "join": not standalone}
            out.append(cur)
        else:
            cur["lines"].append(raw)
        i += 1
    return out


# ---------------------------------------------------------------- normalization

_INLINE_LINK_RE = re.compile(
    r"(?<!\\)(\[[^\]\n]*\])\(\s*<?([^)\s>]+)>?(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*\)"
)
_LINK_RE = _INLINE_LINK_RE
_REF_DEF_STRICT = re.compile(
    r"^(\s{0,3}\[([^\]\n]+)\]:)[ \t]*(?:<([^>\n]*)>|(\S+))(?:[ \t]+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?[ \t]*$"
)
_REF_USE_RE = re.compile(r"(?<!\\)\[([^\]\n]+)\]\[([^\]\n]*)\]")
_SHORTCUT_RE = re.compile(r"(?<!\])(?<!\\)\[([^\]\n]+)\](?![(\[:])")
_TICK_RE = re.compile(r"`([^`\n]+)`")
_NOT_LITERAL = re.compile(r"[*<>{}$|?\[\]]|^~")


_FS_ROOT = None


def set_root(root) -> None:
    """Name the tree reference targets are looked up in; drops results cached for another tree."""
    global _FS_ROOT
    _FS_ROOT = root
    _pointer_scan.cache_clear()


def _names_a_file(token: str, rel: str) -> bool:
    if _FS_ROOT is None or not token or token.endswith(".") or _NOT_LITERAL.search(token):
        return False
    return (_FS_ROOT / posixpath.dirname(rel) / token).is_file() or (_FS_ROOT / token).is_file()


def _target_like(token: str, rel: str = "") -> bool:
    return (
        "://" in token or "/" in token or "#" in token or token.lower().startswith("mailto:")
        or re.search(r"\.\w+$", token) is not None or _names_a_file(token, rel)
    )


def _parse_ref_def(line: str, rel: str = ""):
    """(prefix, lowercased label, target) for a real `[label]: target "title"` line, else None.

    Anything else that merely looks like a definition is ordinary text.
    """
    m = _REF_DEF_STRICT.match(line)
    if not m:
        return None
    target = m.group(3) if m.group(3) is not None else m.group(4)
    if m.group(3) is None and not _target_like(target, rel):
        return None
    return m.group(1), m.group(2).strip().lower(), target


def _fold(text: str) -> str:
    """Canonical Unicode form and paired emphasis markers only: case is never folded."""
    text = unicodedata.normalize("NFC", text)
    return _EMPH_RE.sub(r"\2", text) if "*" in text else text


def norm_inline(text: str) -> str:
    """Collapse whitespace and strip emphasis outside code spans; code spans stay exact."""
    parts, pos = [], 0
    for m in _CODE_SPAN_RE.finditer(text):
        parts += [re.sub(r"\s+", " ", _fold(text[pos:m.start()])), m.group(0)]
        pos = m.end()
    parts.append(re.sub(r"\s+", " ", _fold(text[pos:])))
    return "".join(parts).strip()


def norm_text(text: str) -> str:
    """Normalized prose unit text: keeps case, operators, digits, negations and punctuation."""
    return _LEAD_RE.sub("", norm_inline(text), count=1)


def _resolve_target(target: str, rel: str) -> str:
    """Rewrite a relative file link target as a root-relative path; anything else is unchanged."""
    if not target or target.startswith("#") or "://" in target or target.lower().startswith(("mailto:", "tel:")):
        return target
    path, hashmark, frag = target.partition("#")
    if not path or _NOT_LITERAL.search(path):
        return target
    p = unquote(path).replace("\\", "/")
    if p.startswith("/"):
        resolved = posixpath.normpath(p.lstrip("/"))
    else:
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(rel), p))
    return resolved + hashmark + frag


def resolve_links(text: str, rel: str, defs: dict = None) -> str:
    """Resolve every link of text, found in file rel, to a root-relative inline link.

    Inline links, reference-style links (full, collapsed and shortcut, when defs holds their
    label) and reference definitions are rewritten outside code spans; link titles are dropped
    (a title is not what a link points at).
    """
    def links(chunk):
        if "](" in chunk:
            chunk = _INLINE_LINK_RE.sub(lambda m: f"{m.group(1)}({_resolve_target(m.group(2), rel)})", chunk)
        if defs and "][" in chunk:
            def _ref(m):
                label = (m.group(2) or m.group(1)).strip().lower()
                return f"[{m.group(1)}]({_resolve_target(defs[label], rel)})" if label in defs else m.group(0)
            chunk = _REF_USE_RE.sub(_ref, chunk)
        if defs and "[" in chunk:
            def _short(m):
                label = m.group(1).strip().lower()
                return f"[{m.group(1)}]({_resolve_target(defs[label], rel)})" if label in defs else m.group(0)
            chunk = _SHORTCUT_RE.sub(_short, chunk)
        return chunk

    def line_(line):
        d = _parse_ref_def(line, rel) if "]:" in line else None
        if d:                                       # a definition line: rewrite its target (per line, in any file)
            return f"{d[0]} {_resolve_target(d[2], rel)}"
        if "`" not in line:
            return links(line)
        parts, pos = [], 0                          # code spans are literal: nothing inside one is rewritten
        for m in _CODE_SPAN_RE.finditer(line):
            parts += [links(line[pos:m.start()]), m.group(0)]
            pos = m.end()
        parts.append(links(line[pos:]))
        return "".join(parts)

    return "\n".join(line_(ln) for ln in text.split("\n")) if "\n" in text else line_(text)


def _definitions(units_: list, rel: str = "") -> dict:
    defs = {}
    for u in units_:
        if u["kind"] == "para":
            for ln in u["lines"]:
                d = _parse_ref_def(ln, rel)
                if d:
                    defs.setdefault(d[1], d[2])
    return defs


def unit_views(rel: str, text: str) -> list:
    """Every unit of text (file rel) with its link-resolved and normalized forms and heading path."""
    out, stack = [], []
    raw_units = _unitize(text)
    defs = _definitions(raw_units, rel)
    for u in raw_units:
        kind = u["kind"]
        if kind == "fence":
            body = "\n".join(u["body"])
            res_lines, res = list(u["body"]), body
            norm = "\x00fence " + u["info"] + "\n" + body
            shown = "[code] " + " / ".join(b.strip() for b in u["body"] if b.strip())
        elif kind in ("head", "row"):
            header = "\x1f".join(norm_inline(resolve_links(c, rel, defs)) for c in u["header"])
            res = resolve_links(u["lines"][0].strip(), rel, defs)
            res_lines = [res]
            shown = u["lines"][0].strip()
            if kind == "head":
                norm = "\x00head " + header
            else:
                cells = "\x1f".join(norm_inline(resolve_links(c, rel, defs)) for c in u["cells"])
                norm = "\x00row " + header + " // " + cells
        else:
            shown = " ".join(ln.strip() for ln in u["lines"])
            res_lines = [resolve_links(ln.strip(), rel, defs) for ln in u["lines"]]
            res = " ".join(res_lines)
            norm = norm_text(res)
            if kind == "heading":
                norm = "\x00h " + norm
        if kind == "heading":
            level = len(re.match(r"\s{0,3}(#+)", u["lines"][0]).group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            hpath = tuple(t for _, t in stack)
            stack.append((level, norm))
        else:
            hpath = tuple(t for _, t in stack)
        out.append({
            "line": u["line"], "lines": u["lines"], "text": shown, "res": res, "res_lines": res_lines,
            "norm": norm, "kind": kind, "heading": kind == "heading", "hpath": hpath,
        })
    return out


def _digest(norm: str) -> str:
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:8]


def _tracked(text: str) -> bool:
    """A word character in any script, or a symbol such as a check mark or an emoji, makes a unit count."""
    if _WORD_CHAR.search(text):
        return True
    return any(unicodedata.category(c) == "So" for c in text)


def records_of(rel: str, views: list) -> list:
    """Tracked units with their stable ids; a code block with any content is always tracked."""
    return [
        {**v, "id": f"{rel}#L{v['line']}:{_digest(v['norm'])}"}
        for v in views if _tracked(v["res"]) or (v["kind"] == "fence" and v["res"].strip())
    ]


def unit_records(rel: str, text: str) -> list:
    return records_of(rel, unit_views(rel, text))


# ------------------------------------------------------------------ pointers

def _clean_target(raw: str):
    target = raw.strip().split("#", 1)[0].split("?", 1)[0].strip()
    if not target or "://" in raw or raw.lower().startswith(("mailto:", "tel:")):
        return None
    if _NOT_LITERAL.search(target):
        return None
    return unquote(target).replace("\\", "/")


def _pointer_target(raw: str):
    target = _clean_target(raw)
    return target if target and target.lower().endswith(".md") else None


@functools.lru_cache(maxsize=12)
def _pointer_scan(text: str, rel: str = "") -> dict:
    """Links, backtick tokens, reference uses and definitions outside code (fenced, indented, spans) and comments."""
    found = {"direct": [], "defs": {}, "full": [], "short": []}
    for u in _unitize(text):
        if u["kind"] == "fence":
            continue
        for k, line in enumerate(u["lines"]):
            number = u["line"] + k
            d = _parse_ref_def(line, rel)
            if d:
                found["defs"].setdefault(d[1], d[2])
                continue
            scan = _CODE_SPAN_RE.sub(lambda m: " " * len(m.group(0)), line)
            found["direct"] += [(number, m.group(2), "link") for m in _INLINE_LINK_RE.finditer(scan)]
            found["direct"] += [(number, m.group(1), "tick") for m in _TICK_RE.finditer(line)]
            found["full"] += [(number, (m.group(2) or m.group(1)).strip().lower()) for m in _REF_USE_RE.finditer(scan)]
            found["short"] += [(number, m.group(1).strip().lower()) for m in _SHORTCUT_RE.finditer(scan)]
    return found


def _raw_pointers(text: str, rel: str = ""):
    """Yield (line number, raw target, kind): kind is "link", "tick" or "ref" (full, collapsed, shortcut)."""
    found = _pointer_scan(text, rel)
    yield from found["direct"]
    for number, label in found["full"] + found["short"]:
        if label in found["defs"]:
            yield number, found["defs"][label], "ref"


def pointers(text: str, rel: str = ""):
    """Return {(target, "tick" or "link"): first line} for the .md pointers outside code and comments."""
    found = {}
    for number, raw, kind in _raw_pointers(text, rel):
        target = _pointer_target(raw)
        key = (target, "tick" if kind == "tick" else "link")
        if target and key not in found:
            found[key] = number
    return found


def _undefined_references(text: str, rel: str = "") -> list:
    """(line, label) of full, collapsed or shortcut reference links whose definition is not in text."""
    found = _pointer_scan(text, rel)
    return [(n, label) for n, label in found["full"] + found["short"] if label not in found["defs"]]


def _defined_labels(text: str, rel: str = "") -> set:
    return set(_pointer_scan(text, rel)["defs"])


def points_to(text: str, src_rel: str, dest_rel: str, ci: bool = False) -> bool:
    """True when a link or backtick path in text resolves to dest_rel.

    A target resolves relative to its own file; only a leading "/" means the root.
    """
    for _, raw, _kind in _raw_pointers(text, src_rel):
        target = _clean_target(raw)
        if not target:
            continue
        got = _resolve_target(target, src_rel)
        if got == dest_rel or (ci and got.casefold() == dest_rel.casefold()):
            return True
    return False


def _target_exists(root: Path, rel: str, target: str, kind: str = "tick") -> bool:
    """A link must exist beside its own file (or from the root when it starts with "/")."""
    if target.startswith("/"):
        return (root / target.lstrip("/")).is_file()
    if (root / posixpath.dirname(rel) / target).is_file():
        return True
    return kind == "tick" and (root / target).is_file()


def _is_link_dir(path: str) -> bool:
    if os.path.islink(path):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction and isjunction(path))


def _markdown_files(root: Path):
    """Yield the root-relative path of every markdown file under root."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not _is_link_dir(os.path.join(dirpath, d))]
        for name in filenames:
            if name.lower().endswith(MD_SUFFIXES):
                yield (Path(dirpath) / name).relative_to(root).as_posix()


def _inbound_dangling(root: Path, gone_srcs, post: dict, known: set) -> list:
    """Links anywhere under root that still point at a whole-file-move source that is gone."""
    gone = {s.casefold(): s for s in gone_srcs}
    rows = []
    for rel in _markdown_files(root):
        text = post[rel] if rel in post else _read(root, rel)
        if text is None:
            continue
        for line, raw, kind in _raw_pointers(text, rel):
            target = _clean_target(raw)
            if not target:
                continue
            cands = {_resolve_target(target, rel)}
            if kind == "tick":
                cands.add(posixpath.normpath(target.lstrip("/")))
            for cand in cands:
                src = gone.get(cand.casefold())
                if src and (rel, line, target) not in known:
                    known.add((rel, line, target))
                    rows.append({
                        "kind": "dangling_pointer", "path": rel, "line": line, "target": target,
                        "detail": f"{target} points at {src}, which was moved away",
                    })
    return rows


# ------------------------------------------------------------- on-disk path case

def canonical_case(root: Path, rel: str) -> str:
    """The spelling of rel on disk where the filesystem ignores case; unchanged elsewhere."""
    cur, out, parts = root, [], rel.split("/")
    for idx, part in enumerate(parts):
        try:
            names = os.listdir(cur)
        except OSError:
            return "/".join(out + parts[idx:])
        if part in names:
            out.append(part)
        elif (cur / part).exists():                  # present under another case: a case-insensitive filesystem
            hit = sorted(n for n in names if n.casefold() == part.casefold())
            out.append(hit[0] if hit else part)
        else:
            return "/".join(out + parts[idx:])
        cur = cur / out[-1]
    return "/".join(out)


def canonicalize_snapshot(root: Path, snap: dict) -> dict:
    """Re-key a snapshot by on-disk case so aliases of one file are one file (one delivery counter)."""
    canon = {rel: canonical_case(root, rel) for rel in snap["files"]}
    if all(k == v for k, v in canon.items()):
        return snap
    files = {}
    for rel, entry in snap["files"].items():
        key = canon[rel]
        if key not in files or (files[key].get("absent") and not entry.get("absent")):
            files[key] = entry

    def pairs(items):
        return [list(p) for p in dict.fromkeys((canon[a], canon[b]) for a, b in items)]

    targets = {}
    for rel, limits in snap["targets"].items():
        targets.setdefault(canon[rel], {}).update(limits)
    return {**snap, "files": files, "moves": pairs(snap["moves"]),
            "whole_file_moves": pairs(snap["whole_file_moves"]), "targets": targets}


def _fs_case_insensitive(root: Path, rels) -> bool:
    for rel in rels:
        path = root / rel
        alt = path.with_name(path.name.swapcase())
        if path.is_file() and alt.name != path.name:
            try:
                names = os.listdir(path.parent)
            except OSError:
                continue
            return alt.exists() and alt.name not in names
    return False


# ------------------------------------------------------------------ snapshot

def _split_pair(spec: str, flag: str):
    left, sep, right = spec.partition("=")
    if not sep or not left.strip() or not right.strip():
        raise UsageError(f"{flag} needs SRC=DEST, got: {spec}")
    return left.strip(), right.strip()


def _parse_target(spec: str):
    path, sep, limit = spec.rpartition("=")
    metric, colon, number = limit.partition(":")
    if not sep or not path.strip() or not colon or metric not in METRICS or not number.isdigit() or int(number) < 1:
        raise UsageError(f"--target needs PATH=lines:N|tokens:N|chars:N with N >= 1, got: {spec}")
    return path.strip(), metric, int(number)


CLAUDE_NAMES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md")
SCOPE_RULE = (
    "Rule: a size remedy changes only the form -- the content stays inline, or moves to a "
    "document the source references inside its own directory scope -- and never changes the "
    "directory. Moving content to another directory is only the remedy of a scoping finding "
    "(a cited cause, cohesion-principles.md), applied in its own snapshot/apply/check round "
    "without a --target on its source (claude-md-standards.md R-3, project-doc-standards.md "
    "PD-7, skill-standards.md 3.1)."
)


def _parent(rel: str) -> str:
    return posixpath.dirname(rel)


def _within(rel_dir: str, scope: str) -> bool:
    return scope == "" or rel_dir == scope or rel_dir.startswith(scope + "/")


def _between(scope: str, rel_dir: str):
    """Directories strictly below scope down to rel_dir, inclusive of rel_dir."""
    out, d = [], rel_dir
    while d != scope and d not in ("", "."):
        out.append(d)
        d = _parent(d)
    return out


def size_scope(root: Path, src: str):
    """Return (scope directory, kind) of a size source, root-relative.

    A CLAUDE.md-family file scopes to its own directory; a SKILL.md, and any file
    below a directory holding a SKILL.md (a skill reference), to the skill's own
    directory; any other document to its own directory."""
    name, here = posixpath.basename(src), _parent(src)
    if name in CLAUDE_NAMES:
        return here, "claude-md"
    if name == "SKILL.md":
        return here, "skill"
    d = here
    while True:
        if (root / d / "SKILL.md").is_file():
            return d, "skill"
        if d in ("", "."):
            return here, "doc"
        d = _parent(d)


def size_scope_violation(root: Path, src: str, dest: str):
    """Why DEST is out of the directory scope of size source SRC, or None.

    In scope: DEST is not a CLAUDE.md-family file; its directory is the scope
    directory or below it; and no directory strictly below the scope down to
    DEST's directory holds a CLAUDE.md-family file (for a CLAUDE.md source: the
    nearest CLAUDE.md at or above DEST's directory is the source itself) or, for
    a skill, another SKILL.md."""
    scope, kind = size_scope(root, src)
    dest_dir = _parent(dest)
    label = f"{scope}/" if scope else "the project root"
    if posixpath.basename(dest) in CLAUDE_NAMES:
        return f"the destination is a {posixpath.basename(dest)} file, another directory's guidance and never a size destination"
    if not _within(dest_dir, scope):
        return f"the destination is outside the source's directory scope ({label})"
    owner = ("SKILL.md",) if kind == "skill" else CLAUDE_NAMES
    for d in _between(scope, dest_dir):
        for name in owner:
            if (root / d / name).is_file():
                return f"{d}/ holds its own {name}, so the destination is in that directory's scope, not {label}"
    return None


def _check_size_scope(root: Path, moves, wholes, targets) -> None:
    refused = []
    for flag, pairs in (("--move", moves), ("--whole-file-move", wholes)):
        for src, dest in pairs:
            if src not in targets:
                continue
            why = size_scope_violation(root, src, dest)
            if why:
                refused.append(f"  {flag} {src}={dest}: {why}")
    if refused:
        raise UsageError(
            "size move out of directory scope: each source below carries a --target, so its "
            "moves are a size plan, and a size plan never leaves the source's directory scope "
            "(a scoping finding is the only remedy that changes the directory):\n"
            + "\n".join(refused) + "\n" + SCOPE_RULE
        )


def cmd_snapshot(args) -> int:
    root = _root(args.root)
    order = []

    def track(rel):
        if rel not in order:
            order.append(rel)
        return rel

    for p in args.paths:
        track(_rel(root, p))
    moves, wholes = [], []
    for flag, specs, store in (("--move", args.move, moves), ("--whole-file-move", args.whole_file_move, wholes)):
        for spec in specs:
            left, right = _split_pair(spec, flag)
            src, dest = track(_rel(root, left)), track(_rel(root, right))
            if src == dest:
                raise UsageError(f"{flag} source and destination are the same path: {spec}")
            if _read(root, src) is None:
                raise UsageError(f"{flag} source does not exist: {src}")
            if [src, dest] not in store:
                store.append([src, dest])
    targets = {}
    for spec in args.target:
        path, metric, limit = _parse_target(spec)
        rel = track(_rel(root, path))
        if metric in targets.setdefault(rel, {}):
            raise UsageError(f"--target names {metric} twice for {rel}")
        targets[rel][metric] = limit
    if not order:
        raise UsageError("snapshot needs at least one PATH, --move, --whole-file-move or --target")
    _check_size_scope(root, moves, wholes, targets)
    files = {}
    for rel in order:
        text = _read(root, rel)
        files[rel] = {"absent": True} if text is None else {"content": text}
    snap = {
        "version": SNAPSHOT_VERSION, "moves": moves, "whole_file_moves": wholes,
        "targets": targets, "files": files,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snap, indent=1), encoding="utf-8")
    print(
        f"snapshot: {len(files)} path(s), {len(moves)} move(s), {len(wholes)} whole-file move(s),"
        f" {len(targets)} target path(s) -> {out}",
        file=sys.stderr,
    )
    return 0


def _load_snapshot(path: str) -> dict:
    try:
        snap = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UsageError(f"unreadable snapshot {path}: {exc}") from None
    if (
        not isinstance(snap, dict) or snap.get("version") != SNAPSHOT_VERSION
        or not isinstance(snap.get("files"), dict)
        or not isinstance(snap.get("moves"), list)
        or not isinstance(snap.get("whole_file_moves"), list)
        or not isinstance(snap.get("targets"), dict)
    ):
        raise UsageError(f"not a version-{SNAPSHOT_VERSION} snapshot: {path}")
    for rel, entry in snap["files"].items():
        if not isinstance(entry, dict) or not ("absent" in entry or isinstance(entry.get("content"), str)):
            raise UsageError(f"malformed snapshot entry for {rel}")
    for pair in snap["moves"] + snap["whole_file_moves"]:
        if not (isinstance(pair, list) and len(pair) == 2 and all(p in snap["files"] for p in pair)):
            raise UsageError("malformed move in snapshot")
    return snap


# ------------------------------------------------------------- justifications

def _parse_reason(index: int, reason, root: Path) -> dict:
    if not isinstance(reason, str) or not reason.strip():
        raise UsageError(f"justify entry {index} has an empty reason")
    reason = reason.strip()
    for prefix in ("falsified:", "default:", "corrected:"):
        if reason.startswith(prefix):
            if not reason[len(prefix):].strip():
                raise UsageError(f"justify entry {index}: reason '{prefix}' needs text after the colon")
            return {"form": prefix[:-1], "reason": reason, "why": reason[len(prefix):].strip()}
    if reason.startswith("restated-at "):
        m = re.match(r"restated-at\s+(.+?):(\d+):\s*(\S.*)$", reason, re.S)
        if not m or int(m.group(2)) < 1:
            raise UsageError(f"justify entry {index}: restated-at needs <path>:<line>: <why>, got: {reason}")
        return {"form": "restated-at", "reason": reason, "why": m.group(3).strip(),
                "cite_path": _rel(root, m.group(1).strip()), "cite_line": int(m.group(2))}
    if reason.startswith("duplicate-of "):
        cite = reason[len("duplicate-of "):].strip()
        path, sep, line = cite.rpartition(":")
        if not sep or not path.strip() or not line.isdigit() or int(line) < 1:
            raise UsageError(f"justify entry {index}: duplicate-of needs <path>:<line>, got: {cite}")
        return {"form": "duplicate-of", "reason": reason, "cite_path": _rel(root, path.strip()), "cite_line": int(line)}
    raise UsageError(
        f"justify entry {index}: reason must start with 'falsified:', 'default:', 'corrected:', 'restated-at ' or 'duplicate-of ', got: {reason}"
    )


def _load_justify(path, root: Path, known_ids) -> dict:
    """Return {unit id: entry}. Every violation of the entry shape is a usage error."""
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UsageError(f"unreadable justify file {path}: {exc}") from None
    if not isinstance(data, list):
        raise UsageError("justify file must be a JSON list")
    entries = {}
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            raise UsageError(f"justify entry {i} is not an object")
        if set(item) != {"unit", "reason"}:
            raise UsageError(
                f"justify entry {i} must have exactly the keys unit and reason (path and text waivers"
                f" are not supported), got: {sorted(item)}"
            )
        unit = item["unit"]
        parsed = _parse_reason(i, item["reason"], root)
        if not isinstance(unit, str) or unit not in known_ids:
            raise UsageError(f"justify entry {i}: unit is not an id in the snapshot: {unit!r}")
        if unit in entries:
            raise UsageError(f"justify entry {i}: unit justified twice: {unit}")
        entries[unit] = {**parsed, "unit": unit, "used": False}
    return entries


def _verify_duplicate(root: Path, rec: dict, entry: dict):
    """Return (ok, detail) for a duplicate-of justification: a unit of the cited file equals it exactly."""
    if rec["heading"]:
        return False, "a heading is never verified by duplicate-of"
    cite = entry["cite_path"]
    text = _read(root, cite)
    if text is None:
        return False, f"cited file does not exist: {cite}"
    line = entry["cite_line"]
    total = len(text.splitlines())
    if line > total:
        return False, f"{cite} has {total} line(s); cited line {line} is past the end"
    lo, hi = line - DUPLICATE_WINDOW, line + DUPLICATE_WINDOW
    for v in unit_views(cite, text):
        if v["heading"] or v["norm"] != rec["norm"]:
            continue
        if v["line"] <= hi and v["line"] + len(v["lines"]) - 1 >= lo:
            return True, ""
    return False, f"{cite} lines {max(1, lo)}-{hi} hold no unit equal to this one"


_NEG_RE = re.compile(r"\b(?:never|not|no|without|cannot)\b|n't\b")
_OP_RE = re.compile("[<>=!\u2264\u2265\u2260]")
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*(?:\s?(?:ms|gb|mb|kb|s|m|h|d|%|x)(?!\w))?")


def _signals(text: str) -> tuple:
    low = text.casefold()
    return (
        Counter(re.sub(r"\s", "", m.group(0)) for m in _NUMBER_RE.finditer(low)),
        Counter(m.group(0) for m in _NEG_RE.finditer(low)),
        Counter(m.group(0) for m in _OP_RE.finditer(low)),
    )


def _verify_restated(root: Path, rec: dict, entry: dict):
    """Return (cited unit or None, detail): attestation checks; the paraphrase itself is never judged."""
    cite = entry["cite_path"]
    text = _read(root, cite)
    if text is None:
        return None, f"cited file does not exist: {cite}"
    line = entry["cite_line"]
    lo, hi = line - DUPLICATE_WINDOW, line + DUPLICATE_WINDOW
    cands = [v for v in unit_views(cite, text)
             if v["kind"] in ("para", "row", "fence") and _WORD_CHAR.search(v["res"])
             and v["line"] <= hi and v["line"] + len(v["lines"]) - 1 >= lo]
    if not cands:
        return None, f"{cite} lines {max(1, lo)}-{hi} hold no non-heading, non-empty unit"
    nums, negs, ops = _signals(rec["res"])
    problem = ""
    for v in cands:
        cnums, cnegs, cops = _signals(v["res"])
        if nums - cnums:
            problem = "the cited unit lacks number(s) " + ", ".join(sorted(nums - cnums))
        elif set(negs) != set(cnegs):
            problem = "negation words differ: removed " + (", ".join(sorted(negs)) or "none") + ", cited " + (", ".join(sorted(cnegs)) or "none")
        elif set(ops) != set(cops):
            problem = "operators differ: removed " + ("".join(sorted(ops)) or "none") + ", cited " + ("".join(sorted(cops)) or "none")
        else:
            return v, ""
    return None, problem


def _verify_corrected(rel: str, rec: dict, entry: dict, cands: list, claimed: set):
    """Return (ok, detail, path): the reason names a NEW post unit of the file or of a destination.

    cands holds (path, unit view) pairs; the path of the matching unit is returned.
    """
    body = norm_text(entry["why"])
    for path, v in cands:
        key = (path, v["line"])
        if key in claimed or not v["norm"]:
            continue
        vid = f"{path}#L{v['line']}:{_digest(v['norm'])}"
        text_norm = v["norm"] if not v["norm"].startswith("\x00") else None
        if vid in entry["reason"] or (
            text_norm and re.search(r"(?<!\w)" + re.escape(text_norm) + r"(?!\w)", body)
        ):
            claimed.add(key)
            return True, "", path
    return False, (
        f"the reason names no unit that is new in {rel} or its destinations: give the replacement unit's id or its full text"
    ), None


# --------------------------------------------------------------------- check

class _Near:
    """Token-overlap labelling of an unaccounted unit; it labels, it never accounts."""

    def __init__(self, cands):
        self.cands = cands
        self.index = {}
        for i, (_, _, view) in enumerate(cands):
            for tok in set(words(view["res"])):
                self.index.setdefault(tok, []).append(i)

    def best(self, toks):
        want = set(toks)
        score = Counter()
        for tok in want:
            hits = self.index.get(tok)
            if hits and len(hits) <= NEAR_POSTING:
                score.update(hits)
        if not score:
            return None
        i, count = score.most_common(1)[0]
        return self.cands[i] if count * 2 >= len(want) else None


def _new_units(views: list, pre_count: Counter, keyed: bool = False) -> list:
    """The post units beyond what the pre-image already held (multiset difference).

    keyed=True also compares the heading path (same-file accounting); otherwise text only.
    """
    left = Counter(pre_count)
    new = []
    for v in views:
        key = (v["hpath"], v["norm"]) if keyed else v["norm"]
        if left[key] > 0:
            left[key] -= 1
        else:
            new.append(v)
    return new


def run_check(root: Path, snap: dict, justify: dict, anchor_mode: str) -> dict:
    set_root(root)
    snap = canonicalize_snapshot(root, snap)
    files = snap["files"]
    pre = {rel: None if e.get("absent") else e["content"] for rel, e in files.items()}
    post = {rel: _read(root, rel) for rel in files}
    wholes = [tuple(p) for p in snap["whole_file_moves"]]
    moves = [tuple(p) for p in snap["moves"]]
    whole_srcs = {s for s, _ in wholes}
    dests_of = {}
    for src, dest in moves + wholes:
        dests_of.setdefault(src, [])
        if dest not in dests_of[src]:
            dests_of[src].append(dest)
    declared_dests = {d for _, d in moves + wholes}
    ci = _fs_case_insensitive(root, list(files))

    errors, reports_anchor, justified, attested, sizes = [], [], [], [], {}
    for rel in files:
        sizes[rel] = size_row(pre[rel], post[rel])

    # Declared destinations and deleted targets.
    for rel in files:
        if pre[rel] is not None and post[rel] is None and rel not in whole_srcs and rel not in declared_dests:
            errors.append({"kind": "target_deleted", "path": rel,
                           "detail": "existed before the run and is absent after; declare --whole-file-move SRC=DEST if intended"})
    for src, dest in wholes + moves:
        if post[dest] is None:
            errors.append({"kind": "destination_missing", "path": dest, "detail": f"absent after the run (declared for {src})"})
    for src, dest in moves:
        if post[dest] is not None and pre[dest] is not None and post[dest] == pre[dest]:
            errors.append({"kind": "destination_missing", "path": dest, "detail": f"unchanged by the run (declared for {src})"})
    for src, dest in moves:
        if post[src] is not None and not points_to(post[src], src, dest, ci):
            errors.append({"kind": "pointer_missing", "path": src, "dest": dest,
                           "detail": f"{src} holds no markdown link or backtick path to {dest}"})

    # Size targets.
    for rel, limits in snap["targets"].items():
        if post.get(rel) is None:
            continue
        for metric in METRICS:
            if metric in limits and measure(post[rel], metric) > limits[metric]:
                errors.append({
                    "kind": "target_missed", "path": rel, "metric": metric,
                    "limit": limits[metric], "actual": measure(post[rel], metric),
                })

    # Pointers added by the run.
    known_labels = set()
    for rel, text in pre.items():
        if text:
            known_labels |= _defined_labels(text, rel)
    for rel, text in post.items():
        if text is None:
            continue
        before = pointers(pre[rel], rel) if pre[rel] else {}
        sources = [src for src, dest in moves + wholes if dest == rel and pre.get(src)]
        carried_from = {}                             # pointer -> sources whose pre-image held the same pointer text
        for src in sources:
            for key in pointers(pre[src], src):
                carried_from.setdefault(key, []).append(src)
        for (target, kind), line in pointers(text, rel).items():
            if (target, kind) in before or _target_exists(root, rel, target, kind):
                continue
            if (target, kind) in carried_from and not any(
                _target_exists(root, src, target, kind) for src in carried_from[(target, kind)]
            ):
                continue                              # carried from a source where it never resolved: pre-existing
            errors.append({
                "kind": "dangling_pointer", "path": rel, "line": line, "target": target,
                "detail": f"{target} does not exist beside {rel}" + (" or under the root" if kind == "tick" else ""),
            })
        scan_before = _pointer_scan(pre[rel] or "", rel)
        used_before = {label for _, label in scan_before["full"] + scan_before["short"]}
        seen_labels = set()
        for line, label in _undefined_references(text, rel):
            if label in known_labels and label not in used_before and label not in seen_labels:
                seen_labels.add(label)
                errors.append({
                    "kind": "dangling_pointer", "path": rel, "line": line, "target": label,
                    "detail": f"reference [{label}] has no definition in {rel} (its definition stayed behind)",
                })
    gone = {s for s in whole_srcs if not (root / s).is_file()}
    if gone:
        known = {(e["path"], e["line"], e["target"]) for e in errors if e["kind"] == "dangling_pointer"}
        errors += _inbound_dangling(root, gone, post, known)

    # Units: multisets compared by hash. Same-file accounting is keyed by (heading path, text);
    # destination accounting is by text alone.
    pre_views = {rel: unit_views(rel, pre[rel]) for rel in files if pre[rel] is not None}
    post_views = {rel: unit_views(rel, post[rel]) for rel in files if post[rel] is not None}
    pre_count = {rel: Counter(v["norm"] for v in vs) for rel, vs in pre_views.items()}
    post_count = {rel: Counter(v["norm"] for v in vs) for rel, vs in post_views.items()}
    pre_key = {rel: Counter((v["hpath"], v["norm"]) for v in vs) for rel, vs in pre_views.items()}
    post_key = {rel: Counter((v["hpath"], v["norm"]) for v in vs) for rel, vs in post_views.items()}
    gain = {d: post_count.get(d, Counter()) - pre_count.get(d, Counter()) for d in declared_dests}
    records = {rel: records_of(rel, vs) for rel, vs in pre_views.items()}
    by_id = {rec["id"]: rec for recs in records.values() for rec in recs}

    # A declared move must deliver a new unit of its source (credit from old content never counts).
    credit = set()
    for src, dest in dict.fromkeys(moves + wholes):
        for rec in records.get(src, ()):
            if not rec["heading"] and gain[dest][rec["norm"]] > 0:
                credit.add((src, dest))
                break

    near_budget = [NEAR_BUDGET]
    claimed, anchors_of, new_cache, dest_new_cache, near_cache = set(), {}, {}, {}, {}

    def anchors(rec):
        if rec["id"] not in anchors_of:
            anchors_of[rec["id"]] = extract_anchors(rec["res"])
        return anchors_of[rec["id"]]

    def new_src_units(rel):
        if rel not in new_cache:
            new_cache[rel] = _new_units(post_views.get(rel, []), pre_key[rel], keyed=True)
        return new_cache[rel]

    def new_dest_units(d):
        if d not in dest_new_cache:
            dest_new_cache[d] = _new_units(post_views.get(d, []), pre_count.get(d, Counter()))
        return dest_new_cache[d]

    def near_for(rel, dests):
        if rel not in near_cache:
            cands = [("source", rel, v) for v in new_src_units(rel)]
            for d in dests:
                cands += [("destination", d, v) for v in new_dest_units(d)]
            near_cache[rel] = _Near(cands)
        return near_cache[rel]

    def cites(entry, dests):
        return next((d for d in dests if d.casefold() == entry["cite_path"].casefold()), None)

    for rel, recs in records.items():
        if post[rel] is None and rel not in whole_srcs:
            continue                                  # target_deleted owns a vanished file
        dests = [d for d in dests_of.get(rel, []) if post[d] is not None]
        avail = Counter(post_key.get(rel, Counter()))
        tree = None
        for rec in recs:
            key = (rec["hpath"], rec["norm"])
            if avail[key] > 0:
                avail[key] -= 1                       # (a) the unit is still in its file, under its heading
                continue
            got = next((d for d in dests if gain[d][rec["norm"]] > 0), None)
            if got:
                gain[got][rec["norm"]] -= 1           # (b) delivered to a declared destination, once
                continue
            row = {"kind": "move_incomplete" if dests else "unaccounted_removal",
                   "path": rel, "line": rec["line"], "id": rec["id"], "text": rec["text"]}
            if dests:
                row["destinations"] = dests
            if near_budget[0] > 0:
                near_budget[0] -= 1
                hit = near_for(rel, dests).best(words(rec["res"]))
                if hit:
                    label, path, view = hit
                    row.update({"near_match": label, "near_path": path, "near_line": view["line"],
                                "near_text": view["text"], "near_id": f"{path}#L{view['line']}:{_digest(view['norm'])}"})
            pending = [row]
            anc = anchors(rec)
            if anc:
                if tree is None:
                    tree = PostTree([resolve_links(post[rel] or "", rel)] + [resolve_links(post[d], d) for d in dests])
                if not any(tree.survives(kind, value) for kind, value in anc):
                    pending.append({
                        "kind": "anchor_loss", "path": rel, "line": rec["line"], "id": rec["id"],
                        "text": rec["text"], "anchors": [value for _, value in anc],
                    })
            entry = justify.get(rec["id"])
            if entry:
                entry["used"] = True
                ok, detail, credited = True, "", None
                if entry["form"] == "duplicate-of":
                    ok, detail = _verify_duplicate(root, rec, entry)
                    credited = cites(entry, dests) if ok else None
                elif entry["form"] == "restated-at":
                    cited, detail = _verify_restated(root, rec, entry)
                    ok = cited is not None
                    if ok:
                        credited = cites(entry, dests)
                        attested.append({
                            "id": rec["id"], "path": rel, "line": rec["line"], "text": rec["text"],
                            "citation": f"{entry['cite_path']}:{entry['cite_line']}", "cited_text": cited["text"],
                            "why": entry["why"],
                        })
                elif entry["form"] == "corrected":
                    cands = [(rel, v) for v in new_src_units(rel)]
                    for d in dests:
                        cands += [(d, v) for v in new_dest_units(d)]
                    ok, detail, where = _verify_corrected(rel, rec, entry, cands, claimed)
                    credited = where if ok and where != rel else None
                if not ok:
                    errors.append({
                        "kind": "justification_unverified", "path": rel, "line": rec["line"],
                        "id": rec["id"], "text": rec["text"], "reason": entry["reason"], "detail": detail,
                    })
                    continue
                if credited:
                    credit.add((rel, credited))       # a justified unit that points into DEST counts as DEST's delivery
                justified.append({
                    "id": rec["id"], "path": rel, "line": rec["line"], "text": rec["text"],
                    "reason": entry["reason"], "cleared": [r["kind"] for r in pending],
                })
                continue
            for r in pending:
                if r["kind"] == "anchor_loss" and anchor_mode == "report":
                    reports_anchor.append(r)
                else:
                    errors.append(r)

    # Each declared move must deliver something new from its source; destinations are never pooled.
    for src, dest in dict.fromkeys(moves + wholes):
        has_units = any(not rec["heading"] for rec in records.get(src, ()))
        if post[dest] is not None and has_units and (src, dest) not in credit:
            errors.append({
                "kind": "move_incomplete", "path": src, "dest": dest,
                "detail": f"{dest} gained no unit of {src} (content it already held does not count)",
            })

    errors.sort(key=lambda e: ERROR_ORDER.index(e["kind"]))
    by_kind = {}
    for e in errors:
        by_kind[e["kind"]] = by_kind.get(e["kind"], 0) + 1
    reports = {
        "sizes": sizes,
        "justified": justified,
        "attested": attested,
        "unused_justifications": [
            {"id": e["unit"], "reason": e["reason"], "text": by_id[e["unit"]]["text"]}
            for e in justify.values() if not e["used"]
        ],
    }
    if anchor_mode == "report":
        reports["anchor_loss"] = reports_anchor
    summary = {
        "errors": len(errors), "by_kind": by_kind, "files": len(files),
        "anchor_loss_mode": anchor_mode, "justified": len(justified), "attested": len(attested),
        "modified": 0,                                # no similarity acceptance; key kept for v2 summary readers
        "anchor_loss_reported": len(reports_anchor),
        "pre_lines": sum(s["pre_lines"] for s in sizes.values()),
        "post_lines": sum(s["post_lines"] for s in sizes.values()),
        "pre_tokens": sum(s["pre_tokens"] for s in sizes.values()),
        "post_tokens": sum(s["post_tokens"] for s in sizes.values()),
    }
    return {"errors": errors, "reports": reports, "summary": summary}


# --------------------------------------------------------------------- output

def _clip(text: str, n: int = 160) -> str:
    return text if len(text) <= n else text[: n - 3] + "..."


def _section(title: str, rows, fmt) -> list:
    if not rows:
        return []
    out = [f"{title} ({len(rows)})"]
    out += [f"  {fmt(r)}" for r in rows[:CAP]]
    if len(rows) > CAP:
        out.append(f"  ... {len(rows) - CAP} more")
    return out


def _near_suffix(e: dict) -> str:
    if not e.get("near_match"):
        return ""
    return f"\n      near ({e['near_match']}, never accepted): {e['near_path']}:{e['near_line']} {_clip(e['near_text'], 100)}"


_HUMAN = {
    "dangling_pointer": lambda e: f"{e['path']}:{e['line']}  {e['target']}",
    "destination_missing": lambda e: f"{e['path']}  {e['detail']}",
    "target_deleted": lambda e: f"{e['path']}  {e['detail']}",
    "target_missed": lambda e: f"{e['path']}  {e['metric']} {e['actual']} > limit {e['limit']}",
    "pointer_missing": lambda e: f"{e['path']}  {e['detail']}",
    "move_incomplete": lambda e: (
        f"{e['id']}  -> {', '.join(e['destinations'])}  {_clip(e['text'], 120)}"
        + _near_suffix(e)
        if "id" in e else f"{e['path']}  {e['detail']}"
    ),
    "unaccounted_removal": lambda e: f"{e['id']}  {_clip(e['text'], 120)}" + _near_suffix(e),
    "anchor_loss": lambda e: f"{e['id']}  {_clip(e['text'])}",
    "justification_unverified": lambda e: f"{e['id']}  [{e['reason']}] {e['detail']}",
}


def render_human(result: dict) -> str:
    s = result["summary"]
    lines = [f"check_content_loss: {s['errors']} error(s) in {s['files']} snapshotted path(s)"]
    by = {}
    for e in result["errors"]:
        by.setdefault(e["kind"], []).append(e)
    for kind in ERROR_ORDER:
        lines += _section(f"ERROR {kind}", by.get(kind, []), _HUMAN[kind])
    rep = result["reports"]
    lines += _section("REPORT anchor_loss", rep.get("anchor_loss", []),
                      lambda e: f"{e['id']}  {_clip(e['text'])}")
    lines += _section("REPORT justified", rep["justified"],
                      lambda e: f"{e['id']}  [{e['reason']}] {_clip(e['text'], 100)}")
    lines += _section("REPORT attested (operator attestation: a paraphrase lives at the citation; not mechanically verified)",
                      rep["attested"],
                      lambda e: f"{e['id']}  -> {e['citation']} [{e['why']}]  {_clip(e['text'], 80)}  ~  {_clip(e['cited_text'], 80)}")
    lines += _section("REPORT unused_justifications", rep["unused_justifications"],
                      lambda e: f"{e['id']}  [{e['reason']}]")
    rows = sorted(rep["sizes"].items())
    lines += _section(
        "REPORT sizes (effective lines / non-blank / approx tokens / chars, pre -> post)", rows,
        lambda r: (f"{r[0]}  lines {r[1]['pre_lines']}->{r[1]['post_lines']}"
                   f"  nonblank {r[1]['pre_nonblank']}->{r[1]['post_nonblank']}"
                   f"  tokens {r[1]['pre_tokens']}->{r[1]['post_tokens']}"
                   f"  chars {r[1]['pre_chars']}->{r[1]['post_chars']}"),
    )
    lines.append(
        f"TOTAL lines {s['pre_lines']}->{s['post_lines']}  tokens {s['pre_tokens']}->{s['post_tokens']}"
    )
    return "\n".join(lines)


def cmd_check(args) -> int:
    root = _root(args.root)
    set_root(root)
    snap = canonicalize_snapshot(root, _load_snapshot(args.snapshot))
    known = {rec["id"] for rel, e in snap["files"].items() if not e.get("absent") for rec in unit_records(rel, e["content"])}
    justify = _load_justify(args.justify, root, known)
    result = run_check(root, snap, justify, args.anchor_loss)
    if args.json:
        print(json.dumps(result, indent=1))
    else:
        print(render_human(result))
    return 1 if result["errors"] else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Measure content lost, pointers broken, moves undelivered and size targets missed by a remediation phase.",
    )
    sub = parser.add_subparsers(dest="verb", required=True)

    snap = sub.add_parser("snapshot", help="record the pre-image of the named paths and the declared moves and targets")
    snap.add_argument("--root", required=True, help="project root; PATHs are relative to it")
    snap.add_argument("--out", required=True, help="snapshot JSON file to write")
    snap.add_argument("--move", action="append", default=[], metavar="SRC=DEST",
                      help="content of SRC is moved to DEST, and SRC points at DEST (repeatable)")
    snap.add_argument("--whole-file-move", action="append", default=[], metavar="SRC=DEST",
                      help="SRC may be deleted; every unit of it must then be in DEST (repeatable)")
    snap.add_argument("--target", action="append", default=[], metavar="PATH=lines:N|tokens:N|chars:N",
                      help="post-run size limit for PATH (repeatable, one per metric per path)")
    snap.add_argument("paths", nargs="*", metavar="PATH", help="files the remediation may edit")
    snap.set_defaults(func=cmd_snapshot)

    chk = sub.add_parser("check", help="compare the snapshot with the current tree")
    chk.add_argument("--root", required=True)
    chk.add_argument("--snapshot", required=True, help="snapshot JSON written by `snapshot`")
    chk.add_argument("--justify", help='JSON list of {"unit": id, "reason": "falsified: ..."|"default: ..."|"duplicate-of path:line"}')
    chk.add_argument("--anchor-loss", choices=("error", "report"), default="error",
                     help="treat anchor_loss as an ERROR (default) or only report it")
    chk.add_argument("--json", action="store_true", help="print one JSON object")
    chk.set_defaults(func=cmd_check)
    return parser


def main(argv=None) -> int:
    # Documents carry characters a legacy console cannot encode; escape, never crash.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(errors="backslashreplace")
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
