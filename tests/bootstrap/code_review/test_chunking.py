"""Tests for bootstrap_lib.code_review.chunking.

Vendor-neutral: synthetic DiffSection inputs, no p4 or git format
assumptions. The p4 and git adapters are tested separately in their
own plugins.
"""

import re

from bootstrap_lib.code_review.chunking import (
    LANE_CHUNK_BYTES,
    _section_parent,
    partition_sections_into_chunks,
    write_chunks,
)


def _section(identifier: str, body_bytes: int) -> dict:
    """Build a synthetic diff section padded to roughly `body_bytes` bytes.

    Total bytes = header + hunk header + N lines * 10 bytes.
    """
    header = f"<<<file {identifier}>>>\n"
    line = "+xxxxxxxx\n"  # 10 bytes per line
    n = max(1, body_bytes // len(line))
    body = "@@ -0,0 +1,{n} @@\n".format(n=n) + (line * n)
    return {"identifier": identifier, "text": header + body}


class TestSectionParent:
    def test_single_char_top_level_dir(self):
        """G12: `a/file.py` (rfind == 1) must group as "a" -- the old
        `idx > 1` guard returned the whole identifier, so files in a
        one-char top dir each became their own group."""
        assert _section_parent("a/file.py") == "a"

    def test_multi_level_path(self):
        assert _section_parent("src/foo/bar.py") == "src/foo"

    def test_depot_path(self):
        assert _section_parent("//depot/foo/bar.cpp") == "//depot/foo"

    def test_no_slash_is_own_group(self):
        assert _section_parent("file.py") == "file.py"

    def test_leading_slash_only_is_own_group(self):
        assert _section_parent("/file.py") == "/file.py"


class TestPartitionSectionsIntoChunks:
    def test_empty_returns_no_chunks(self):
        assert partition_sections_into_chunks([], max_bytes=1024) == []

    def test_single_small_section_fits_one_chunk(self):
        sections = [_section("//d/a/foo.cpp", 100)]
        chunks = partition_sections_into_chunks(sections, max_bytes=1024 * 1024)
        assert len(chunks) == 1
        assert chunks[0]["files"] == ["//d/a/foo.cpp"]

    def test_balances_when_total_exceeds_max(self):
        """K = ceil(total / max). Two ~600 B sections with max=1000 -> K=2
        chunks of ~600 B each (not 1000 + 200)."""
        sections = [
            _section("//d/a/file1.cpp", 600),
            _section("//d/b/file2.cpp", 600),
        ]
        chunks = partition_sections_into_chunks(sections, max_bytes=1000)
        assert len(chunks) == 2
        assert chunks[0]["files"] == ["//d/a/file1.cpp"]
        assert chunks[1]["files"] == ["//d/b/file2.cpp"]
        assert all(c["bytes"] < 1000 for c in chunks)

    def test_an_oversized_file_is_split_into_parts_under_the_cap(self):
        """A section larger than max_bytes is split into numbered parts, each
        under the cap, instead of landing alone in an oversized chunk that no
        lane can read."""
        sections = [_section("//d/huge.cpp", 2048)]
        chunks = partition_sections_into_chunks(sections, max_bytes=512)
        assert len(chunks) > 1
        assert all(c["bytes"] <= 512 for c in chunks)
        assert all(c["files"] == ["//d/huge.cpp"] for c in chunks)
        assert [c["parts"] for c in chunks] == [
            [{"file": "//d/huge.cpp", "part": i + 1, "of": len(chunks)}]
            for i in range(len(chunks))
        ]
        assert not any(c.get("oversized") for c in chunks)

    def test_prefers_group_boundary_over_balance(self):
        """When the chunk is past target, close at a group transition."""
        sections = [
            _section("//d/dirA/f1.cpp", 300),
            _section("//d/dirA/f2.cpp", 300),
            _section("//d/dirA/f3.cpp", 300),
            _section("//d/dirB/g1.cpp", 300),
            _section("//d/dirB/g2.cpp", 300),
            _section("//d/dirB/g3.cpp", 300),
        ]
        chunks = partition_sections_into_chunks(sections, max_bytes=1500)
        assert len(chunks) == 2
        assert chunks[0]["files"] == [
            "//d/dirA/f1.cpp", "//d/dirA/f2.cpp", "//d/dirA/f3.cpp",
        ]
        assert chunks[1]["files"] == [
            "//d/dirB/g1.cpp", "//d/dirB/g2.cpp", "//d/dirB/g3.cpp",
        ]

    def test_holds_off_close_until_group_transition(self):
        """When target hits mid-group, keep packing until the group ends.

        20 sections in dirA + 10 in dirB, ~131 B each (total ~3930 B).
        max=3000 -> K=2, target=1965. Naive close-at-target would split
        dirA in half. Group-aware logic holds until the dirA -> dirB
        transition, putting all 20 dirA sections in chunk0 (~2620 B,
        still under max).
        """
        sections = [_section(f"//d/dirA/f{i}.cpp", 80) for i in range(20)] + [
            _section(f"//d/dirB/g{i}.cpp", 80) for i in range(10)
        ]
        chunks = partition_sections_into_chunks(sections, max_bytes=3000)
        assert len(chunks) == 2
        assert all("/dirA/" in f for f in chunks[0]["files"])
        assert all("/dirB/" in f for f in chunks[1]["files"])
        assert len(chunks[0]["files"]) == 20
        assert len(chunks[1]["files"]) == 10

    def test_single_char_top_dir_groups_hold_together(self):
        """G12 behavioral companion: same shape as the hold-off test above
        but with one-char top-level dirs (`a/`, `b/`). Under the old
        `idx > 1` guard every section was its own group, so the close
        fired mid-`a/` instead of at the a -> b transition."""
        sections = [_section(f"a/f{i}.cpp", 80) for i in range(20)] + [
            _section(f"b/g{i}.cpp", 80) for i in range(10)
        ]
        chunks = partition_sections_into_chunks(sections, max_bytes=3000)
        assert len(chunks) == 2
        assert all(f.startswith("a/") for f in chunks[0]["files"])
        assert all(f.startswith("b/") for f in chunks[1]["files"])
        assert len(chunks[0]["files"]) == 20
        assert len(chunks[1]["files"]) == 10

    def test_hard_cap_forces_close_even_within_group(self):
        """When the next section would breach max, close even mid-group."""
        sections = [
            _section("//d/dirA/f1.cpp", 700),
            _section("//d/dirA/f2.cpp", 700),
            _section("//d/dirA/f3.cpp", 700),
        ]
        chunks = partition_sections_into_chunks(sections, max_bytes=1000)
        # Each section is 700+ B; two together would breach 1000.
        # So each section gets its own chunk.
        assert len(chunks) == 3
        for c in chunks:
            assert len(c["files"]) == 1

    def test_preamble_attaches_to_first_chunk(self):
        sections = [_section("//d/a.cpp", 100)]
        chunks = partition_sections_into_chunks(
            sections, max_bytes=1024 * 1024, preamble="preamble line\n"
        )
        assert len(chunks) == 1
        assert chunks[0]["text"].startswith("preamble line\n")

    def test_zero_sections_returns_no_chunks_without_warning(self, capsys):
        """Excluded-only input has no reviewable diff and needs no placeholder."""
        preamble = "diff --cc f.txt\nindex a29bdeb,e8a99e0..0000000\n@@@ -1,1 -1,1 +1,1 @@@\n"
        chunks = partition_sections_into_chunks([], max_bytes=1024, preamble=preamble)
        assert chunks == []
        assert capsys.readouterr().err == ""

    def test_preamble_is_checked_against_cap_before_first_section(self, capsys):
        preamble = "p" * 60
        sections = [
            {"identifier": "a.txt", "text": "a" * 60},
            {"identifier": "b.txt", "text": "b" * 60},
        ]
        chunks = partition_sections_into_chunks(
            sections, max_bytes=100, preamble=preamble
        )
        assert all(chunk["bytes"] <= 100 for chunk in chunks)
        assert [chunk["files"] for chunk in chunks] == [[], ["a.txt"], ["b.txt"]]
        assert capsys.readouterr().err == ""

    def test_empty_sections_and_empty_preamble_returns_empty(self):
        """A genuinely empty diff (no sections, no preamble) still yields no
        chunks -- the preamble-only path applies only when there IS text."""
        assert partition_sections_into_chunks([], max_bytes=1024, preamble="") == []

    def test_custom_group_by_callable(self):
        """Caller can override the natural-boundary group key."""
        sections = [
            _section("zone1:fileA", 600),
            _section("zone1:fileB", 600),
            _section("zone2:fileC", 600),
        ]
        # Group by everything before ':'.
        chunks = partition_sections_into_chunks(
            sections, max_bytes=1500, group_by=lambda i: i.split(":")[0]
        )
        # zone1 stays together; zone2 lands in chunk2.
        assert len(chunks) == 2
        assert chunks[0]["files"] == ["zone1:fileA", "zone1:fileB"]
        assert chunks[1]["files"] == ["zone2:fileC"]


_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _hunks_with_counts(text: str) -> list[tuple[int, int, int, int, list[str]]]:
    """Parse every hunk of a diff text into (old_start, old_count, new_start,
    new_count, body lines), with counts defaulting to 1 as in unified diff."""
    out: list[tuple[int, int, int, int, list[str]]] = []
    for line in text.splitlines():
        m = _HUNK.match(line)
        if m:
            out.append((
                int(m[1]), int(m[2] or 1), int(m[3]), int(m[4] or 1), [],
            ))
        elif out and line[:1] in (" ", "+", "-"):
            out[-1][4].append(line)
    return out


def _edit_section(identifier: str, hunks: int, lines_per_hunk: int) -> dict:
    """A multi-hunk edit section shaped like `p4 describe -du` output."""
    text = f"==== {identifier}#3 (text) ====\n\n"
    for h in range(hunks):
        start = 1 + h * (lines_per_hunk + 50)
        text += f"@@ -{start},{lines_per_hunk} +{start},{lines_per_hunk} @@\n"
        for i in range(lines_per_hunk // 2):
            text += f"-old line {h}.{i} of {identifier}\n"
            text += f"+new line {h}.{i} of {identifier}\n"
    return {"identifier": identifier, "text": text}


def _add_section(identifier: str, lines: int) -> dict:
    """A new-file section with one synthesized add hunk, as p4-kit builds it."""
    body = "".join(f"+added line {i:07d} of {identifier}\n" for i in range(lines))
    text = f"==== {identifier}#1 (text) ====\n\n@@ -0,0 +1,{lines} @@\n{body}"
    return {"identifier": identifier, "text": text}


def _changed_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln[:1] in ("+", "-") and not ln.startswith(("+++", "---"))]


class TestLaneReadableChunks:
    """A chunk is sized to what ONE reviewer lane can read (LANE_CHUNK_BYTES).

    Before this rule a large change produced ~1 MB chunks: past the Read
    tool's whole-file refusal and past a 200k-token lane window, so the
    review runner launched no lanes at all.
    """

    def test_the_cap_fits_three_read_pages_and_stays_under_the_read_refusal(self):
        # Read returns at most 25,000 tokens a call and refuses a whole file
        # over 256 KB without offset/limit; diff text is counted at a
        # pessimistic 3 characters per token, plus a quarter for the line
        # numbers Read prefixes to every line.
        assert LANE_CHUNK_BYTES * 1.25 / 3.0 <= 3 * 25_000
        assert LANE_CHUNK_BYTES < 256 * 1024

    def test_an_oversized_hunk_is_split_into_valid_sub_hunks(self):
        section = _add_section("//d/new_module.py", 400)
        chunks = partition_sections_into_chunks([section], max_bytes=4096)
        assert len(chunks) > 1
        assert all(c["bytes"] <= 4096 for c in chunks)
        next_new = 1
        for c in chunks:
            assert c["text"].startswith("==== //d/new_module.py#1 (text) ====\n")
            for old_start, old_count, new_start, new_count, body in _hunks_with_counts(c["text"]):
                assert (old_start, old_count) == (0, 0)
                assert new_start == next_new
                assert new_count == len(body) == sum(1 for b in body if b[0] == "+")
                next_new += new_count
        assert next_new == 401

    def test_a_multi_hunk_file_splits_at_hunk_boundaries(self):
        section = _edit_section("//d/big.cpp", hunks=6, lines_per_hunk=40)
        chunks = partition_sections_into_chunks([section], max_bytes=4096)
        assert len(chunks) > 1
        original = _hunks_with_counts(section["text"])
        split = [h for c in chunks for h in _hunks_with_counts(c["text"])]
        # Whole hunks fit the cap, so none is cut: the parts carry exactly
        # the original hunks, headers included.
        assert [h[:4] for h in split] == [h[:4] for h in original]

    def test_a_5mb_diff_yields_only_lane_readable_chunks_that_cover_every_line(self):
        sections = [
            _edit_section(f"//d/src/dir{i % 7}/file{i}.cpp", hunks=30, lines_per_hunk=60)
            for i in range(30)
        ] + [_add_section("//d/src/generated_like_but_hand_written.py", 45_000)]
        total = sum(len(s["text"].encode("utf-8")) for s in sections)
        assert total > 5 * 1024 * 1024
        chunks = partition_sections_into_chunks(sections, max_bytes=LANE_CHUNK_BYTES)
        assert all(c["bytes"] <= LANE_CHUNK_BYTES for c in chunks)
        assert not any(c.get("oversized") for c in chunks)
        assert sorted(_changed_lines("".join(c["text"] for c in chunks))) == sorted(
            _changed_lines("".join(s["text"] for s in sections))
        )
        assert {f for c in chunks for f in c["files"]} == {s["identifier"] for s in sections}

    def test_a_line_longer_than_the_cap_marks_its_chunk_oversized(self):
        section = {
            "identifier": "//d/min.js",
            "text": "==== //d/min.js#1 (text) ====\n\n@@ -0,0 +1,1 @@\n+" + "x" * 2000 + "\n",
        }
        chunks = partition_sections_into_chunks([section], max_bytes=1024)
        assert len(chunks) == 1
        assert chunks[0]["oversized"] is True
        assert chunks[0]["bytes"] > 1024


class TestWriteChunks:
    def test_writes_files_and_returns_index(self, tmp_path):
        chunks = [
            {"text": "chunk0 text\n", "files": ["//d/a.cpp"], "bytes": 12},
            {"text": "chunk1 text\n", "files": ["//d/b.cpp", "//d/c.cpp"], "bytes": 12},
        ]
        index = write_chunks(chunks, tmp_path)
        assert (tmp_path / "chunks" / "chunk-000.diff").read_text() == "chunk0 text\n"
        assert (tmp_path / "chunks" / "chunk-001.diff").read_text() == "chunk1 text\n"
        assert index == [
            {"index": 0, "path": "chunks/chunk-000.diff", "files": ["//d/a.cpp"], "bytes": 12},
            {"index": 1, "path": "chunks/chunk-001.diff", "files": ["//d/b.cpp", "//d/c.cpp"], "bytes": 12},
        ]

    def test_removes_stale_chunks_from_prior_run(self, tmp_path):
        chunks_dir = tmp_path / "chunks"
        chunks_dir.mkdir()
        (chunks_dir / "chunk-000.diff").write_text("stale 0\n")
        (chunks_dir / "chunk-001.diff").write_text("stale 1\n")
        (chunks_dir / "chunk-099.diff").write_text("stale 99\n")

        new_chunks = [{"text": "fresh\n", "files": ["//d/x.cpp"], "bytes": 6}]
        write_chunks(new_chunks, tmp_path)

        survivors = sorted(p.name for p in chunks_dir.glob("chunk-*.diff"))
        assert survivors == ["chunk-000.diff"]
        assert (chunks_dir / "chunk-000.diff").read_text() == "fresh\n"

    def test_empty_chunks_writes_no_files(self, tmp_path):
        index = write_chunks([], tmp_path)
        assert index == []
        assert (tmp_path / "chunks").is_dir()
        assert list((tmp_path / "chunks").iterdir()) == []
