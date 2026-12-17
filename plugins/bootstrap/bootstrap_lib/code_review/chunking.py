"""Diff-section chunking. VCS-neutral: operates on a generic section list.

A code-review skill hands each reviewer lane ONE chunk of the diff, so a chunk
must be something one lane can read and reason over. LANE_CHUNK_BYTES below is
that size and states its basis. Both p4-kit and git-kit produce per-file diff
sections via their own VCS adapter, then hand the list here.

Sections are packed whole where they fit. Within that constraint we balance
chunk sizes (K = ceil(total / max), target = total / K) and prefer to close
chunks at "natural" boundaries -- parent directory transitions by default, or
whatever the caller's group_by callable says. A section larger than the cap is
split into numbered parts at hunk boundaries, and a hunk larger than the cap is
split at line boundaries into sub-hunks with recomputed `@@` headers, so every
part is still a valid unified diff with correct line numbers. Only a single
diff line longer than the cap cannot be split; its chunk is marked `oversized`
so the review reports it as not reviewed instead of handing it to a lane.
"""

import math
import re
import shutil
import sys
from pathlib import Path
from typing import Callable, Optional, TypedDict


# ---------------------------------------------------------------------------
# What one reviewer lane can read.
# ---------------------------------------------------------------------------
# The Read tool returns at most 25,000 tokens a call and refuses a whole file
# over 256 KB unless the caller passes offset/limit (observed: a 1,000 KB diff
# was refused with "exceeds maximum allowed size (256KB)"); an earlier 1 MB cap
# produced exactly those chunks, and a review runner then launched no lanes.
# A chunk is sized to THREE Read pages, 75,000 tokens: under 40% of the
# smallest reviewer window shipped in the review profiles (haiku, 200k), which
# leaves the rest for the lane's instructions, the CLAUDE.md files it reads and
# the surrounding source reviewer_c opens. Diff text is counted at a
# pessimistic 3.0 characters per token (llm_kit's review_lane uses the same
# figure for its context-window guard), and Read prefixes every line with its
# number: about 7 characters on the 42-byte mean diff line measured on CL
# 186141, allowed for here as a quarter. 25,000 * 3 * 3.0 / 1.25 = 180,000,
# which also stays under the 256 KB refusal, so a lane that reads without
# offset gets a page rather than an error.
READ_PAGE_TOKENS = 25_000
LANE_CHUNK_READ_PAGES = 3
DIFF_CHARS_PER_TOKEN = 3.0
READ_LINE_PREFIX_ALLOWANCE = 1.25
LANE_CHUNK_BYTES = int(
    READ_PAGE_TOKENS * LANE_CHUNK_READ_PAGES * DIFF_CHARS_PER_TOKEN
    / READ_LINE_PREFIX_ALLOWANCE
)

_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")


class DiffSection(TypedDict):
    """One file's diff: an opaque identifier (depot path, git path) and
    the full text of the section (header + hunks)."""
    identifier: str
    text: str


def _nbytes(text: str) -> int:
    return len(text.encode("utf-8"))


def _section_parent(identifier: str) -> str:
    """Default group key: everything before the last '/'.

    Works for both `//depot/foo/bar.cpp` (p4) and `src/foo/bar.py` (git).
    `idx > 0` (not `> 1`): a single-character top-level dir (`a/file.py`,
    idx == 1) must still group as "a"; idx <= 0 means no parent (no slash,
    or only a leading slash), so the identifier is its own group.
    """
    idx = identifier.rfind("/")
    return identifier[:idx] if idx > 0 else identifier


def _split_header_and_hunks(text: str) -> tuple[str, list[str]]:
    """Split a section into the text before its first hunk and its hunks.

    A hunk body line always starts with ' ', '+', '-' or '\\', so a line
    matching the `@@` header pattern starts a new hunk.
    """
    header: list[str] = []
    hunks: list[list[str]] = []
    for line in text.splitlines(keepends=True):
        if line.startswith("@@ ") and _HUNK_HEADER.match(line.rstrip("\r\n")):
            hunks.append([line])
        elif hunks:
            hunks[-1].append(line)
        else:
            header.append(line)
    return "".join(header), ["".join(h) for h in hunks]


def _range(start: int, count: int) -> str:
    # Unified diff names the line BEFORE an empty range.
    if count == 0 and start > 0:
        start -= 1
    return f"{start},{count}"


def _split_hunk(hunk: str, budget: int) -> list[str]:
    """Split one hunk at line boundaries into sub-hunks of at most `budget`
    bytes each (a single line longer than that becomes its own sub-hunk).

    Each sub-hunk gets a header recomputed from the lines it carries, so the
    line numbers a reviewer reads stay correct.
    """
    lines = hunk.splitlines(keepends=True)
    m = _HUNK_HEADER.match(lines[0].rstrip("\r\n"))
    if m is None:
        return [hunk]
    old_next, new_next, tail = int(m[1]), int(m[3]), m[5]
    if int(m[2] or 1) == 0:
        old_next += 1
    if int(m[4] or 1) == 0:
        new_next += 1
    # A pure add or pure delete keeps 0 as the empty side's start.
    old_empty = int(m[2] or 1) == 0 and int(m[1]) == 0
    new_empty = int(m[4] or 1) == 0 and int(m[3]) == 0

    pieces: list[str] = []
    body: list[str] = []
    body_bytes = 0
    old_count = new_count = 0
    old_start, new_start = old_next, new_next

    def flush() -> None:
        nonlocal body, body_bytes, old_count, new_count, old_start, new_start
        old = "0,0" if old_empty else _range(old_start, old_count)
        new = "0,0" if new_empty else _range(new_start, new_count)
        pieces.append(f"@@ -{old} +{new} @@{tail}\n" + "".join(body))
        old_start += old_count
        new_start += new_count
        body, body_bytes, old_count, new_count = [], 0, 0, 0

    header_allowance = len(f"@@ -{old_next},{len(lines)} +{new_next},{len(lines)} @@{tail}\n") + 8
    for line in lines[1:]:
        size = _nbytes(line)
        counted = line[:1] in (" ", "+", "-")
        if counted and body and body_bytes + size + header_allowance > budget:
            flush()
        body.append(line)
        body_bytes += size
        if line[:1] in (" ", "-"):
            old_count += 1
        if line[:1] in (" ", "+"):
            new_count += 1
    if body:
        flush()
    return pieces


def _split_section(section: DiffSection, max_bytes: int) -> list[dict]:
    """Return a section whole when it fits, else its parts.

    Each part is `{"identifier", "text", "part", "of"}`; its text repeats the
    section's header and carries whole hunks, or sub-hunks of a hunk too large
    for the cap.
    """
    text = section["text"]
    if _nbytes(text) <= max_bytes:
        return [dict(section)]
    header, hunks = _split_header_and_hunks(text)
    if not hunks:
        return [dict(section)]
    budget = max(1, max_bytes - _nbytes(header))
    pieces: list[str] = []
    for hunk in hunks:
        if _nbytes(hunk) <= budget:
            pieces.append(hunk)
        else:
            pieces.extend(_split_hunk(hunk, budget))
    parts: list[str] = []
    current = ""
    for piece in pieces:
        if current and _nbytes(current) + _nbytes(piece) > budget:
            parts.append(current)
            current = ""
        current += piece
    if current:
        parts.append(current)
    if len(parts) == 1:
        return [dict(section)]
    return [
        {
            "identifier": section["identifier"],
            "text": header + part,
            "part": i + 1,
            "of": len(parts),
        }
        for i, part in enumerate(parts)
    ]


def partition_sections_into_chunks(
    sections: list[DiffSection],
    max_bytes: int,
    preamble: str = "",
    group_by: Optional[Callable[[str], str]] = None,
) -> list[dict]:
    """Partition diff sections into balanced chunks at natural boundaries.

    Each chunk contains one or more sections (or section parts) concatenated.
    `group_by(identifier)` returns the "natural boundary" key (default: parent
    dir by rfind('/')).

    Sizing: K = ceil(total_bytes / max_bytes), target = total_bytes / K.
    The walk closes the current chunk when bytes >= target AND the next
    section's group key differs from the current chunk's last group, OR
    when adding the next section would exceed max_bytes (hard cap). A
    section larger than max_bytes is first split into parts (see
    _split_section), each of which goes through the same walk.

    Returns [{"text": str, "files": [identifier...], "bytes": int}, ...].
    The `files` field carries identifiers in the order they appear in the
    chunk; callers stitch a chunk-index back onto their per-file records. A
    chunk holding parts of a split file also carries
    `"parts": [{"file", "part", "of"}]`, and a chunk that is still larger than
    max_bytes (one diff line longer than the cap) carries `"oversized": True`.
    """
    if not sections:
        return []
    if group_by is None:
        group_by = _section_parent

    pieces = [p for s in sections for p in _split_section(s, max_bytes)]
    piece_bytes = [_nbytes(p["text"]) for p in pieces]
    preamble_bytes = _nbytes(preamble)
    total = sum(piece_bytes) + preamble_bytes
    k = max(1, math.ceil(total / max_bytes))
    target = total / k if k > 0 else total

    chunks: list[dict] = []
    cur_text = preamble or ""
    cur_files: list[str] = []
    cur_parts: list[dict] = []
    cur_bytes = preamble_bytes
    cur_last_group: Optional[str] = None

    def close() -> None:
        chunk = {"text": cur_text, "files": cur_files, "bytes": cur_bytes}
        if cur_parts:
            chunk["parts"] = cur_parts
        if cur_bytes > max_bytes and cur_files:
            chunk["oversized"] = True
        chunks.append(chunk)

    for piece, pb in zip(pieces, piece_bytes):
        sec_group = group_by(piece["identifier"])
        would_be = cur_bytes + pb
        if cur_text and would_be > max_bytes and not cur_files:
            if cur_bytes > max_bytes:
                print(
                    "error: diff preamble exceeds max chunk size; emitting oversized preamble",
                    file=sys.stderr,
                )
            chunks.append(
                {"text": cur_text, "files": [], "bytes": cur_bytes}
            )
            cur_text = ""
            cur_bytes = 0
        if cur_files:
            hard_cap = would_be > max_bytes
            balanced = cur_bytes >= target and sec_group != cur_last_group
            if hard_cap or balanced:
                close()
                cur_text = ""
                cur_files = []
                cur_parts = []
                cur_bytes = 0
                cur_last_group = None

        cur_text += piece["text"]
        cur_files.append(piece["identifier"])
        if "part" in piece:
            cur_parts.append(
                {"file": piece["identifier"], "part": piece["part"], "of": piece["of"]}
            )
        cur_bytes += pb
        cur_last_group = sec_group

    if cur_files or cur_text:
        close()
    return chunks


def write_chunks(chunks: list[dict], bundle_dir: Path) -> list[dict]:
    """Write chunks to <bundle_dir>/chunks/ and return the JSON index.

    Stale chunks from a prior run on the same CL/ref are removed first so
    a re-run can't leave orphan chunk files behind when the new run
    produces fewer chunks.

    Each index entry: {"index": int, "path": "chunks/chunk-NNN.diff",
    "files": [identifier...], "bytes": int}, plus "parts" and "oversized"
    when the chunk carries them. `path` is relative to `bundle_dir`.
    """
    chunks_dir = bundle_dir / "chunks"
    if chunks_dir.exists():
        shutil.rmtree(chunks_dir)
    chunks_dir.mkdir(parents=True)

    index: list[dict] = []
    for i, c in enumerate(chunks):
        rel = f"chunks/chunk-{i:03d}.diff"
        (bundle_dir / rel).write_text(c["text"], encoding="utf-8")
        entry = {"index": i, "path": rel, "files": list(c["files"]), "bytes": c["bytes"]}
        if c.get("parts"):
            entry["parts"] = [dict(p) for p in c["parts"]]
        if c.get("oversized"):
            entry["oversized"] = True
        index.append(entry)
    return index
