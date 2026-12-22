"""Tests for git-kit scripts/prepare_review.py.

Named *_git.py (not test_prepare_review.py) because hyphenated test dirs
(git-kit, p4-kit) are not importable packages despite their __init__.py, so
pytest loads their test modules under top-level names -- a file matching
tests/p4-kit/test_prepare_review.py's basename collides when the full suite
runs in one process.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

import git_kit_prepare_review as pr


def _concat_diff_from_chunks(bundle: dict) -> str:
    """Read all chunk files for a bundle and concatenate."""
    bundle_dir = Path(bundle["bundle_dir"])
    return "".join(
        (bundle_dir / entry["path"]).read_text(encoding="utf-8")
        for entry in bundle["diff_chunks"]
    )


# Captured from real `git diff --cached` output with core.quotepath at its
# default (true): a spaced path comes through unquoted, a non-ASCII path
# comes C-quoted with octal escapes. The trailing tab on the spaced `+++`
# line is git's own output, not an accident.
SPACED_AND_QUOTED_DIFF = (
    "diff --git a/has space.txt b/has space.txt\n"
    "new file mode 100644\n"
    "index 0000000..971280a\n"
    "--- /dev/null\n"
    "+++ b/has space.txt\t\n"
    "@@ -0,0 +1 @@\n"
    "+spaced content\n"
    "diff --git a/plain.txt b/plain.txt\n"
    "new file mode 100644\n"
    "index 0000000..b9bca01\n"
    "--- /dev/null\n"
    "+++ b/plain.txt\n"
    "@@ -0,0 +1 @@\n"
    "+plain\n"
    'diff --git "a/r\\303\\251sum\\303\\251.txt" "b/r\\303\\251sum\\303\\251.txt"\n'
    "new file mode 100644\n"
    "index 0000000..87f1863\n"
    "--- /dev/null\n"
    '+++ "b/r\\303\\251sum\\303\\251.txt"\n'
    "@@ -0,0 +1 @@\n"
    "+caf\u00e9 line\n"
)


# ---------------------------------------------------------------------------
# run_git -- subprocess invocation
# ---------------------------------------------------------------------------


class TestRunGit:
    def test_forces_utf8_decoding(self):
        """Non-Latin-1 file content (CJK, emoji) in diffs would abort the
        subprocess reader on Windows under cp1252; encoding must be pinned."""
        captured: dict = {}

        def fake_run(cmd, **kwargs):
            captured.update(kwargs)
            return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

        with patch.object(subprocess, "run", side_effect=fake_run):
            pr.run_git(["status"])

        assert captured.get("encoding") == "utf-8"
        assert captured.get("errors") == "replace"
        assert captured.get("capture_output") is True

    def test_coalesces_none_output_to_empty_strings(self):
        fake = subprocess.CompletedProcess(["git"], 0, stdout=None, stderr=None)
        with patch.object(subprocess, "run", return_value=fake):
            rc, out, err = pr.run_git(["status"])
        assert rc == 0
        assert out == ""
        assert err == ""

    def test_passes_cwd_when_given(self, tmp_path):
        captured: dict = {}

        def fake_run(cmd, **kwargs):
            captured.update(kwargs)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with patch.object(subprocess, "run", side_effect=fake_run):
            pr.run_git(["status"], cwd=tmp_path)
        assert captured.get("cwd") == str(tmp_path)

    def test_timeout_reads_gitkit_vcs_timeout_s_env_var(self, monkeypatch):
        monkeypatch.setenv("GITKIT_VCS_TIMEOUT_S", "5")
        captured: dict = {}

        def fake_run(cmd, **kwargs):
            captured.update(kwargs)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with patch.object(subprocess, "run", side_effect=fake_run):
            pr.run_git(["status"])

        assert captured.get("timeout") == 5.0

    def test_timeout_falls_back_to_the_default_when_env_var_is_garbage(
        self, monkeypatch
    ):
        monkeypatch.setenv("GITKIT_VCS_TIMEOUT_S", "not-a-number")
        captured: dict = {}

        def fake_run(cmd, **kwargs):
            captured.update(kwargs)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with patch.object(subprocess, "run", side_effect=fake_run):
            pr.run_git(["status"])

        assert captured.get("timeout") == 60.0

    def test_timeout_falls_back_to_the_default_when_env_var_is_unset(
        self, monkeypatch
    ):
        monkeypatch.delenv("GITKIT_VCS_TIMEOUT_S", raising=False)
        captured: dict = {}

        def fake_run(cmd, **kwargs):
            captured.update(kwargs)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with patch.object(subprocess, "run", side_effect=fake_run):
            pr.run_git(["status"])

        assert captured.get("timeout") == 60.0


class TestBootstrapDependencyDiagnostics:
    @staticmethod
    def _run_prepare(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-S", str(Path(pr.__file__))],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_absent_bootstrap_reports_install_remedy(self, tmp_path):
        env = dict(os.environ)
        env["_BOOTSTRAP_GUARD_SKIP_REEXEC"] = "1"
        env["PYTHONPATH"] = str(tmp_path)

        completed = self._run_prepare(env)

        assert completed.stderr == (
            "[git-kit] the 'plugins-kit:bootstrap' plugin has not provisioned "
            "git-kit's code review (missing: bootstrap_lib). Install/enable the "
            "bootstrap plugin and start a new session so it can build this "
            "plugin's dependencies, then retry.\n"
        )

    def test_manifest_requires_bootstrap_covers_every_call_shape(self):
        """The floor covers prepare_review.py's 0.113.0 shared-API contract
        and the skill's guarded BOOTSTRAP_PYTHON launcher (the interpreter
        contract's MIN_VERSION, 0.120.0), whichever is newer."""
        from bootstrap_lib.interpreter_env import MIN_VERSION

        manifest = json.loads(
            Path("plugins/git-kit/bootstrap.json").read_text(encoding="utf-8")
        )

        def version(text):
            return tuple(int(part) for part in text.split("."))

        floor = manifest["requires_bootstrap"]
        assert version(floor) >= version(max("0.113.0", MIN_VERSION, key=version))
        bootstrap_plugin = json.loads(
            Path("plugins/bootstrap/.claude-plugin/plugin.json").read_text(encoding="utf-8")
        )
        assert version(floor) <= version(bootstrap_plugin["version"])
        assert version(floor) >= version("0.113.0")

    @pytest.mark.parametrize(("error", "bootstrap_failure"), [
        ("ModuleNotFoundError(\"No module named 'markdown_it'\", name='markdown_it')", False),
        ("ImportError('broken third-party package', name='yaml')", False),
        ("ImportError('unclassified import failure')", False),
        ("ImportError('missing shared symbol', name='bootstrap_lib.code_review.pipeline')", True),
    ])
    def test_import_failure_diagnostics(
        self, tmp_path: Path, error: str, bootstrap_failure: bool,
    ) -> None:
        package = tmp_path / "bootstrap_lib" / "code_review"
        package.mkdir(parents=True)
        (package.parent / "__init__.py").write_text("", encoding="utf-8")
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "pipeline.py").write_text(f"raise {error}\n", encoding="utf-8")
        env = dict(os.environ, _BOOTSTRAP_GUARD_SKIP_REEXEC="1", PYTHONPATH=str(tmp_path))

        completed = self._run_prepare(env)

        assert completed.returncode != 0
        assert ("Traceback" in completed.stderr) is not bootstrap_failure
        assert ("stale for" in completed.stderr) is bootstrap_failure
        assert ("claude plugin update" in completed.stderr) is bootstrap_failure

    def test_bootstrap_without_run_vcs_timeout_reports_update_remedy(self, tmp_path):
        bootstrap_package = tmp_path / "bootstrap_lib"
        code_review_package = bootstrap_package / "code_review"
        code_review_package.mkdir(parents=True)
        (bootstrap_package / "__init__.py").write_text("", encoding="utf-8")
        (code_review_package / "__init__.py").write_text("", encoding="utf-8")
        (bootstrap_package / "path_repair.py").write_text(
            "def repair_path() -> None:\n"
            "    return None\n",
            encoding="utf-8",
        )
        (code_review_package / "ledger.py").write_text("", encoding="utf-8")
        (code_review_package / "pipeline.py").write_text(
            "assemble_bundle = emit_bundle = matches_claim = None\n"
            "preimage_relpath = split_sections = None\n"
            "def run_vcs(executable: str, args: list[str], cwd: object = None) "
            "-> tuple[int, str, str]:\n"
            "    return 0, '', ''\n",
            encoding="utf-8",
        )
        env = dict(os.environ)
        env["_BOOTSTRAP_GUARD_SKIP_REEXEC"] = "1"
        env["PYTHONPATH"] = str(tmp_path)

        completed = self._run_prepare(env)

        assert completed.stderr == (
            "[git-kit] the installed 'plugins-kit:bootstrap' plugin is too old "
            "or stale for git-kit's code review (requires bootstrap >= 0.182.0; "
            "missing: bootstrap_lib.code_review.pipeline.run_vcs(timeout=...), "
            "bootstrap_lib.code_review.mechanical_repository, "
            "bootstrap_lib.code_review.pipeline.assemble_bundle(mechanical_contract=..., description=...), "
            "bootstrap_lib.code_review.kit_scripts, "
            "bootstrap_lib.code_review.chunking.LANE_CHUNK_BYTES). "
            "Run `claude plugin update bootstrap@plugins-kit`. Then start a new "
            "session and retry.\n"
        )

    def test_bootstrap_without_kit_scripts_reports_update_remedy(self, tmp_path):
        """A bootstrap that has every older frontier API but predates the shared
        kit_scripts helpers is refused as too old, not crashed on."""
        package = tmp_path / "bootstrap_lib" / "code_review"
        package.mkdir(parents=True)
        (package.parent / "__init__.py").write_text("", encoding="utf-8")
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "ledger.py").write_text("", encoding="utf-8")
        (package / "mechanical_repository.py").write_text("", encoding="utf-8")
        (package / "pipeline.py").write_text(
            "def run_vcs(executable, args, cwd=None, timeout=None):\n"
            "    return 0, '', ''\n"
            "def assemble_bundle(mechanical_contract=None):\n"
            "    return {}\n",
            encoding="utf-8",
        )
        env = dict(os.environ, _BOOTSTRAP_GUARD_SKIP_REEXEC="1", PYTHONPATH=str(tmp_path))

        completed = self._run_prepare(env)

        assert completed.returncode != 0
        assert "Traceback" not in completed.stderr
        assert "[git-kit] the installed 'plugins-kit:bootstrap' plugin is too old" in completed.stderr
        assert "bootstrap_lib.code_review.kit_scripts" in completed.stderr

    def test_bootstrap_without_lane_briefs_reports_update_remedy(self, tmp_path):
        """A bootstrap whose assemble_bundle predates lane briefs (and the
        lane-readable chunk size shipped with them) is refused as too old
        rather than crashing on the description keyword."""
        package = tmp_path / "bootstrap_lib" / "code_review"
        package.mkdir(parents=True)
        (package.parent / "__init__.py").write_text("", encoding="utf-8")
        (package / "__init__.py").write_text("", encoding="utf-8")
        for module in ("ledger.py", "mechanical_repository.py", "kit_scripts.py"):
            (package / module).write_text("", encoding="utf-8")
        (package / "pipeline.py").write_text(
            "def run_vcs(executable, args, cwd=None, timeout=None):\n"
            "    return 0, '', ''\n"
            "def assemble_bundle(mechanical_contract=None):\n"
            "    return {}\n",
            encoding="utf-8",
        )
        env = dict(os.environ, _BOOTSTRAP_GUARD_SKIP_REEXEC="1", PYTHONPATH=str(tmp_path))

        completed = self._run_prepare(env)

        assert completed.returncode != 0
        assert "Traceback" not in completed.stderr
        assert "requires bootstrap >= 0.182.0" in completed.stderr
        assert "assemble_bundle(mechanical_contract=..., description=...)" in completed.stderr

# ---------------------------------------------------------------------------
# detect_default_range -- G2: auto-detect on main/master without upstream
# ---------------------------------------------------------------------------


class TestDetectDefaultRangeFallback:
    def test_on_main_without_upstream_falls_back_to_origin_main(self, git_repo):
        """G2: on branch `main` with origin/main and no @{upstream}, auto-detect
        must pick origin/main..HEAD (the unpushed commits), not error out.

        The old `fb.endswith(branch)` skip dropped "origin/main" because
        "origin/main".endswith("main") is True.
        """
        git_repo.commit_file("a.txt", "base\n", "base")
        git_repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        git_repo.commit_file("a.txt", "unpushed\n", "unpushed work")

        range_spec, reason = pr.detect_default_range()

        assert range_spec == "origin/main..HEAD"
        assert "origin/main" in reason

    def test_on_master_without_upstream_falls_back_to_origin_master(self, git_repo):
        git_repo.commit_file("a.txt", "base\n", "base")
        git_repo.git("branch", "-m", "master")
        git_repo.git("update-ref", "refs/remotes/origin/master", "HEAD")
        git_repo.commit_file("a.txt", "unpushed\n", "unpushed work")

        range_spec, _ = pr.detect_default_range()

        assert range_spec == "origin/master..HEAD"

    def test_on_main_with_no_remote_ref_raises(self, git_repo):
        """Local `main` is the current branch (a no-op diff) and no other
        fallback exists -- auto-detect must error with the explicit-range hint."""
        git_repo.commit_file("a.txt", "base\n", "base")
        with pytest.raises(ValueError, match="explicit range"):
            pr.detect_default_range()

    def test_feature_branch_falls_back_to_origin_main(self, git_repo):
        git_repo.commit_file("a.txt", "base\n", "base")
        git_repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        git_repo.git("checkout", "-qb", "feature")
        git_repo.commit_file("a.txt", "feature work\n", "feature work")

        range_spec, _ = pr.detect_default_range()

        assert range_spec == "origin/main..HEAD"

    def test_upstream_preferred_over_fallbacks(self, git_repo):
        git_repo.commit_file("a.txt", "base\n", "base")
        # @{upstream} only resolves when the remote itself is configured,
        # not just the remote-tracking ref.
        git_repo.git("remote", "add", "origin", "https://example.invalid/repo.git")
        git_repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        git_repo.git("branch", "--set-upstream-to=origin/main", "main")
        git_repo.commit_file("a.txt", "unpushed\n", "unpushed work")

        range_spec, reason = pr.detect_default_range()

        assert range_spec == "refs/remotes/origin/main..HEAD"
        assert "upstream" in reason

    def test_detached_head_falls_back_to_origin_main(self, git_repo):
        git_repo.commit_file("a.txt", "base\n", "base")
        git_repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        git_repo.commit_file("a.txt", "more\n", "more")
        git_repo.git("checkout", "-q", "--detach", "HEAD")

        range_spec, reason = pr.detect_default_range()

        assert range_spec == "origin/main..HEAD"
        assert "detached" in reason.lower()

    def test_detached_head_without_fallback_raises(self, git_repo):
        git_repo.commit_file("a.txt", "base\n", "base")
        # Rename the branch away so no main/master ref exists at all.
        git_repo.git("branch", "-m", "topic")
        git_repo.git("checkout", "-q", "--detach", "HEAD")

        with pytest.raises(ValueError, match="detached"):
            pr.detect_default_range()

    def test_rebase_in_progress_detected(self, git_repo):
        git_repo.commit_file("a.txt", "base\n", "base")
        # A rebase-merge dir inside .git is the detection signal.
        (git_repo.path / ".git" / "rebase-merge").mkdir()

        range_spec, reason = pr.detect_default_range()

        assert range_spec == "__rebase_in_progress__"
        assert "rebase" in reason.lower()

    def test_merge_takes_priority_over_rebase(self, git_repo):
        git_repo.commit_file("a.txt", "base\n", "base")
        (git_repo.path / ".git" / "MERGE_HEAD").write_text("0" * 40 + "\n")
        (git_repo.path / ".git" / "rebase-apply").mkdir()

        range_spec, _ = pr.detect_default_range()

        assert range_spec == "__merge_in_progress__"

    def test_outside_a_repo_raises(self, tmp_path, monkeypatch):
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
        outside = tmp_path / "not-a-repo"
        outside.mkdir()
        monkeypatch.chdir(outside)

        with pytest.raises(ValueError, match="not inside a git repository"):
            pr.detect_default_range()


# ---------------------------------------------------------------------------
# Merge-in-progress review -- G1: flagship path must produce reviewable chunks
# ---------------------------------------------------------------------------


class TestMergeInProgressReview:
    def _make_resolved_merge(self, git_repo, extra_feature_file=False):
        """Drive a real repo into a mid-merge state with the conflict
        resolved and staged (MERGE_HEAD still present)."""
        git_repo.commit_file("f.txt", "line1\n", "base")
        git_repo.git("checkout", "-qb", "feature")
        git_repo.commit_file("f.txt", "feature-change\n", "feat")
        if extra_feature_file:
            git_repo.commit_file("featonly.txt", "feat new\n", "feat only")
        git_repo.git("checkout", "-q", "main")
        git_repo.commit_file("f.txt", "main-change\n", "main change")
        merge = git_repo.git("merge", "feature", check=False)
        assert merge.returncode != 0, "expected a conflict"
        (git_repo.path / "f.txt").write_text("resolved-content\n", encoding="utf-8")
        git_repo.git("add", "f.txt")
        assert (git_repo.path / ".git" / "MERGE_HEAD").exists()

    def test_detects_merge_sentinel(self, git_repo):
        self._make_resolved_merge(git_repo)
        range_spec, reason = pr.detect_default_range()
        assert range_spec == "__merge_in_progress__"
        assert "merge" in reason.lower()

    def test_all_conflicted_merge_produces_reviewable_chunks(self, git_repo, tmp_path):
        """G1: every changed file is a resolved conflict. With `git diff --cc`
        all output was combined-diff headers the splitter didn't parse, so
        the bundle carried zero chunks and the review was a confident no-op."""
        self._make_resolved_merge(git_repo)

        bundle = pr.build_bundle("__merge_in_progress__", tmp_path / "bundle")

        assert bundle["diff_chunks"], "mid-merge review produced zero diff chunks"
        diff = _concat_diff_from_chunks(bundle)
        assert "+resolved-content" in diff
        by_path = {f["path"]: f for f in bundle["changed_files"]}
        assert by_path["f.txt"]["chunk_index"] is not None

    def test_mixed_merge_includes_resolution_and_incoming_file(self, git_repo, tmp_path):
        """G1: a merge bringing a clean new file plus a resolved conflict must
        show BOTH in the chunks -- not just the clean file."""
        self._make_resolved_merge(git_repo, extra_feature_file=True)

        bundle = pr.build_bundle("__merge_in_progress__", tmp_path / "bundle")

        diff = _concat_diff_from_chunks(bundle)
        assert "+feat new" in diff
        assert "+resolved-content" in diff
        by_path = {f["path"]: f for f in bundle["changed_files"]}
        assert by_path["f.txt"]["chunk_index"] is not None
        assert by_path["featonly.txt"]["chunk_index"] is not None


# ---------------------------------------------------------------------------
# split_git_diff_sections -- G3: spaced and C-quoted non-ASCII paths
# ---------------------------------------------------------------------------


class TestSplitGitDiffSectionsQuoting:
    def test_spaced_and_quoted_paths_split_into_own_sections(self):
        """G3: an unquoted spaced path and a C-quoted non-ASCII path must each
        get their own section with the raw (unquoted) path as identifier --
        not fold into the previous section / preamble."""
        preamble, sections = pr.split_git_diff_sections(SPACED_AND_QUOTED_DIFF)

        assert preamble == ""
        assert [s["path"] for s in sections] == [
            "has space.txt",
            "plain.txt",
            "r\u00e9sum\u00e9.txt",
        ]
        assert "+spaced content" in sections[0]["body"]
        assert "+plain" in sections[1]["body"]
        assert "+caf\u00e9 line" in sections[2]["body"]


# ---------------------------------------------------------------------------
# fetch_changed_files -- G3: raw paths via -z
# ---------------------------------------------------------------------------


class TestFetchChangedFilesQuoting:
    def test_spaced_and_non_ascii_paths_returned_raw(self, git_repo):
        """G3: `--name-status` without -z C-quotes non-ASCII paths; the parsed
        path must be the raw filename, not the quoted escape string."""
        git_repo.commit_file("base.txt", "a\n", "base")
        (git_repo.path / "has space.txt").write_text("spaced content\n", encoding="utf-8")
        (git_repo.path / "r\u00e9sum\u00e9.txt").write_text("caf\u00e9 line\n", encoding="utf-8")
        git_repo.git("add", ".")

        files = pr.fetch_changed_files("__staged__")

        assert ("A", "has space.txt") in files
        assert ("A", "r\u00e9sum\u00e9.txt") in files


# ---------------------------------------------------------------------------
# _unquote_c_path / _parse_git_header_path -- header parsing units
# ---------------------------------------------------------------------------


class TestUnquoteCPath:
    def test_unquoted_passthrough(self):
        assert pr._unquote_c_path("plain/path.txt") == "plain/path.txt"

    def test_octal_utf8_bytes(self):
        assert pr._unquote_c_path('"r\\303\\251sum\\303\\251.txt"') == "r\u00e9sum\u00e9.txt"

    def test_escaped_quote_and_backslash(self):
        assert pr._unquote_c_path('"a\\"b.txt"') == 'a"b.txt'
        assert pr._unquote_c_path('"a\\\\b.txt"') == "a\\b.txt"

    def test_tab_escape(self):
        assert pr._unquote_c_path('"a\\tb.txt"') == "a\tb.txt"


class TestParseGitHeaderPath:
    def test_plain_header(self):
        assert pr._parse_git_header_path("diff --git a/src/foo.py b/src/foo.py") == "src/foo.py"

    def test_spaced_header(self):
        line = "diff --git a/has space.txt b/has space.txt"
        assert pr._parse_git_header_path(line) == "has space.txt"

    def test_quoted_both_sides(self):
        line = 'diff --git "a/r\\303\\251sum\\303\\251.txt" "b/r\\303\\251sum\\303\\251.txt"'
        assert pr._parse_git_header_path(line) == "r\u00e9sum\u00e9.txt"

    def test_quoted_b_side_only(self):
        line = 'diff --git a/old.txt "b/caf\\303\\251.txt"'
        assert pr._parse_git_header_path(line) == "caf\u00e9.txt"

    def test_quoted_a_side_unquoted_b_side(self):
        line = 'diff --git "a/caf\\303\\251.txt" b/renamed.txt'
        assert pr._parse_git_header_path(line) == "renamed.txt"

    def test_unquoted_spaced_rename_uses_last_split(self):
        # Captured from real `git mv "has space.txt" "renamed space.txt"`.
        line = "diff --git a/has space.txt b/renamed space.txt"
        assert pr._parse_git_header_path(line) == "renamed space.txt"

    def test_rename_b_side_is_identifier(self):
        line = "diff --git a/old_name.py b/new_name.py"
        assert pr._parse_git_header_path(line) == "new_name.py"

    def test_non_header_lines_return_none(self):
        assert pr._parse_git_header_path("+diff --git a/x b/x") is None
        assert pr._parse_git_header_path("index 0000000..b9bca01") is None
        assert pr._parse_git_header_path("diff --cc f.txt") is None
        assert pr._parse_git_header_path("") is None


# ---------------------------------------------------------------------------
# split_git_diff_sections -- structure
# ---------------------------------------------------------------------------


class TestSplitGitDiffSections:
    TWO_FILE_DIFF = (
        "diff --git a/src/a.py b/src/a.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/src/a.py\n"
        "+++ b/src/a.py\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\n"
        "diff --git a/src/b.py b/src/b.py\n"
        "index 3333333..4444444 100644\n"
        "--- a/src/b.py\n"
        "+++ b/src/b.py\n"
        "@@ -5 +5 @@\n"
        "-foo\n"
        "+bar\n"
    )

    def test_splits_by_file_header(self):
        preamble, sections = pr.split_git_diff_sections(self.TWO_FILE_DIFF)
        assert preamble == ""
        assert len(sections) == 2
        assert sections[0]["path"] == "src/a.py"
        assert sections[0]["header"].startswith("diff --git a/src/a.py")
        assert "-old\n" in sections[0]["body"]
        assert sections[1]["path"] == "src/b.py"
        assert "+bar\n" in sections[1]["body"]

    def test_preamble_before_first_header(self):
        diff = "some preamble text\n" + self.TWO_FILE_DIFF
        preamble, sections = pr.split_git_diff_sections(diff)
        assert preamble == "some preamble text\n"
        assert len(sections) == 2

    def test_added_line_resembling_header_stays_in_body(self):
        diff = (
            "diff --git a/doc.md b/doc.md\n"
            "@@ -1 +1,2 @@\n"
            " context\n"
            "+diff --git a/fake b/fake\n"
        )
        _, sections = pr.split_git_diff_sections(diff)
        assert len(sections) == 1
        assert "+diff --git a/fake b/fake\n" in sections[0]["body"]

    def test_empty_input(self):
        preamble, sections = pr.split_git_diff_sections("")
        assert preamble == ""
        assert sections == []

    def test_combined_diff_headers_are_preamble_by_contract(self):
        """Captured `git diff --cc HEAD` output. The splitter deliberately
        does NOT parse combined-diff headers -- merge mode fetches a plain
        diff instead (see fetch_diff), and any combined text that reaches
        the chunker anyway is surfaced via its preamble-only-chunk guard
        rather than silently dropped."""
        combined = (
            "diff --cc f.txt\n"
            "index a29bdeb,e8a99e0..0000000\n"
            "--- a/f.txt\n"
            "+++ b/f.txt\n"
            "@@@ -1,1 -1,1 +1,5 @@@\n"
            "- line1\n"
            "++<<<<<<< HEAD\n"
            "+ main-change\n"
            "++=======\n"
            "++feature-change\n"
            "++>>>>>>> feature\n"
        )
        preamble, sections = pr.split_git_diff_sections(combined)
        assert sections == []
        assert preamble == combined


# ---------------------------------------------------------------------------
# _git_diff_to_sections -- adapter feeding bootstrap_lib's chunker
# ---------------------------------------------------------------------------


class TestGitDiffToSections:
    def test_passes_preamble_and_path_as_identifier(self):
        diff = "preamble line\n" + TestSplitGitDiffSections.TWO_FILE_DIFF
        preamble, sections = pr._git_diff_to_sections(diff)
        assert preamble == "preamble line\n"
        assert len(sections) == 2
        assert sections[0]["identifier"] == "src/a.py"
        assert sections[0]["text"].startswith("diff --git a/src/a.py")
        assert "-old\n" in sections[0]["text"]
        assert sections[1]["identifier"] == "src/b.py"


# ---------------------------------------------------------------------------
# fetch_diff -- sentinel command routing
# ---------------------------------------------------------------------------


class TestFetchDiff:
    @pytest.mark.parametrize(
        "range_spec,expected_tail",
        [
            ("__working_tree__", ["HEAD"]),
            ("__staged__", ["--cached"]),
            # G1: merge mode must use a plain diff, not `--cc`.
            ("__merge_in_progress__", ["HEAD"]),
            ("__rebase_in_progress__", ["HEAD"]),
            ("origin/main..HEAD", ["origin/main..HEAD"]),
        ],
    )
    def test_command_per_mode(self, range_spec, expected_tail):
        """Every invocation is pinned with -c diff.noprefix=false and
        --no-ext-diff (item 1), ahead of the per-mode tail asserted here."""
        with patch.object(pr, "run_git", return_value=(0, "out", "")) as mock:
            out = pr.fetch_diff(range_spec)
        assert out == "out"
        cmd = mock.call_args[0][0]
        assert cmd[:3] == ["-c", "diff.noprefix=false", "diff"]
        assert cmd[3] == "--no-ext-diff"
        assert cmd[4:] == expected_tail

    def test_failure_raises_value_error(self):
        with patch.object(pr, "run_git", return_value=(128, "", "fatal: bad ref")):
            with pytest.raises(ValueError, match="git diff failed"):
                pr.fetch_diff("nope..HEAD")


# ---------------------------------------------------------------------------
# fetch_changed_files -- statuses and renames
# ---------------------------------------------------------------------------


class TestFetchChangedFiles:
    def test_add_modify_delete_statuses(self, git_repo):
        git_repo.commit_file("keep.txt", "one\n", "base")
        git_repo.commit_file("gone.txt", "bye\n", "add gone")
        base = git_repo.git("rev-parse", "HEAD").stdout.strip()
        git_repo.commit_file("keep.txt", "two\n", "modify keep")
        (git_repo.path / "gone.txt").unlink()
        git_repo.git("add", "-A")
        git_repo.git("commit", "-qm", "delete gone")
        (git_repo.path / "new.txt").write_text("hi\n", encoding="utf-8")
        git_repo.git("add", "new.txt")
        git_repo.git("commit", "-qm", "add new")

        files = pr.fetch_changed_files(f"{base}..HEAD")

        assert ("M", "keep.txt") in files
        assert ("D", "gone.txt") in files
        assert ("A", "new.txt") in files

    def test_rename_reports_post_rename_path(self, git_repo):
        git_repo.commit_file("old_name.txt", "stable content here\n", "base")
        git_repo.git("mv", "old_name.txt", "new_name.txt")

        files = pr.fetch_changed_files("__staged__")

        assert files == [("R", "new_name.txt")]

    def test_non_ascii_rename_reports_raw_post_rename_path(self, git_repo):
        """G3 companion: a rename whose paths are C-quoted in non-z output."""
        git_repo.commit_file("plain.txt", "stable content here\n", "base")
        git_repo.git("mv", "plain.txt", "r\u00e9sum\u00e9.txt")

        files = pr.fetch_changed_files("__staged__")

        assert files == [("R", "r\u00e9sum\u00e9.txt")]

    def test_git_failure_returns_empty(self):
        with patch.object(pr, "run_git", return_value=(128, "", "fatal")):
            assert pr.fetch_changed_files("bad..range") == []

    def test_no_changes_returns_empty(self, git_repo):
        git_repo.commit_file("a.txt", "x\n", "base")
        assert pr.fetch_changed_files("__staged__") == []


# ---------------------------------------------------------------------------
# fetch_description
# ---------------------------------------------------------------------------


class TestFetchDescription:
    @pytest.mark.parametrize(
        "range_spec,expected",
        [
            ("__working_tree__", "(uncommitted working-tree changes)"),
            ("__staged__", "(staged-but-uncommitted changes)"),
            ("__merge_in_progress__", "(in-progress merge)"),
            ("__rebase_in_progress__", "(in-progress rebase)"),
        ],
    )
    def test_sentinel_markers(self, range_spec, expected):
        assert pr.fetch_description(range_spec) == expected

    def test_joins_commit_subjects(self, git_repo):
        git_repo.commit_file("a.txt", "1\n", "base")
        base = git_repo.git("rev-parse", "HEAD").stdout.strip()
        git_repo.commit_file("a.txt", "2\n", "first change")
        git_repo.commit_file("a.txt", "3\n", "second change")

        desc = pr.fetch_description(f"{base}..HEAD")

        assert "first change" in desc
        assert "second change" in desc
        assert ";" in desc

    def test_more_than_five_subjects_elided(self):
        out = "\n".join(f"subject {i}" for i in range(6)) + "\n"
        with patch.object(pr, "run_git", return_value=(0, out, "")):
            desc = pr.fetch_description("base..HEAD")
        assert "subject 4" in desc
        assert "subject 5" not in desc
        assert "(+1 more)" in desc

    def test_log_failure_returns_empty(self):
        with patch.object(pr, "run_git", return_value=(128, "", "fatal")):
            assert pr.fetch_description("bad..range") == ""


# ---------------------------------------------------------------------------
# parse_range_arg / _safe_dir_name
# ---------------------------------------------------------------------------


class TestParseRangeArg:
    def test_staged_flag(self):
        assert pr.parse_range_arg("--staged") == "__staged__"

    def test_working_flag(self):
        assert pr.parse_range_arg("--working") == "__working_tree__"

    def test_two_dot_range_passthrough(self):
        assert pr.parse_range_arg("main..feature") == "main..feature"

    def test_three_dot_range_passthrough(self):
        assert pr.parse_range_arg("main...feature") == "main...feature"

    def test_bare_ref_becomes_ref_to_head(self):
        assert pr.parse_range_arg("origin/main") == "origin/main..HEAD"


class TestSafeDirName:
    def test_slashes_replaced_with_disambiguating_suffix(self):
        """G13: a sanitizer-altered spec carries a hash suffix of the
        original so distinct specs cannot share a bundle dir."""
        assert pr._safe_dir_name("origin/main..HEAD") == "origin-main..HEAD-7d83249d"

    def test_sentinels_unchanged(self):
        assert pr._safe_dir_name("__staged__") == "__staged__"

    def test_already_safe_spec_gets_no_suffix(self):
        assert pr._safe_dir_name("main..HEAD") == "main..HEAD"

    def test_unsafe_chars_collapsed_and_trimmed(self):
        assert pr._safe_dir_name("@{upstream}..HEAD") == "upstream-..HEAD-0d4922a4"

    def test_colliding_sanitizations_get_distinct_names(self):
        """G13: `feature/x..HEAD` used to sanitize to the same name as the
        literal branch `feature-x..HEAD`."""
        slashed = pr._safe_dir_name("feature/x..HEAD")
        literal = pr._safe_dir_name("feature-x..HEAD")
        assert literal == "feature-x..HEAD"
        assert slashed != literal
        assert slashed.startswith("feature-x..HEAD-")

    def test_deterministic_across_calls(self):
        assert pr._safe_dir_name("feature/x..HEAD") == pr._safe_dir_name(
            "feature/x..HEAD"
        )

    def test_fully_unsafe_spec_reduces_to_hash_only(self):
        name = pr._safe_dir_name("@{}")
        assert name
        assert not name.startswith("-")


# ---------------------------------------------------------------------------
# find_untracked_or_unstaged
# ---------------------------------------------------------------------------


class TestFindUntrackedOrUnstaged:
    def _repo_with_src(self, git_repo):
        src = git_repo.path / "src"
        src.mkdir()
        (src / "tracked.py").write_text("x = 1\n", encoding="utf-8")
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "base")
        return src

    def test_untracked_file_in_touched_dir(self, git_repo):
        src = self._repo_with_src(git_repo)
        (src / "forgot.py").write_text("y = 2\n", encoding="utf-8")

        items = pr.find_untracked_or_unstaged(git_repo.path, [src])

        assert len(items) == 1
        assert items[0]["kind"] == "untracked"
        assert items[0]["path"] == "src/forgot.py"
        assert Path(items[0]["local"]) == (src / "forgot.py").resolve()

    def test_unstaged_modified_and_deleted(self, git_repo):
        src = self._repo_with_src(git_repo)
        (src / "other.py").write_text("z = 3\n", encoding="utf-8")
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "add other")
        (src / "tracked.py").write_text("x = 99\n", encoding="utf-8")
        (src / "other.py").unlink()

        items = pr.find_untracked_or_unstaged(git_repo.path, [src])

        kinds = {i["path"]: i["kind"] for i in items}
        assert kinds["src/tracked.py"] == "unstaged_modified"
        assert kinds["src/other.py"] == "unstaged_deleted"

    def test_staged_uncommitted(self, git_repo):
        src = self._repo_with_src(git_repo)
        (src / "staged.py").write_text("s = 4\n", encoding="utf-8")
        git_repo.git("add", "src/staged.py")

        items = pr.find_untracked_or_unstaged(git_repo.path, [src])

        assert len(items) == 1
        assert items[0]["kind"] == "staged_uncommitted"

    def test_files_outside_touched_dirs_excluded(self, git_repo):
        src = self._repo_with_src(git_repo)
        elsewhere = git_repo.path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "noise.py").write_text("n = 5\n", encoding="utf-8")

        items = pr.find_untracked_or_unstaged(git_repo.path, [src])

        assert items == []

    def test_status_failure_returns_empty(self, git_repo, tmp_path):
        with patch.object(pr, "run_git", return_value=(128, "", "fatal")):
            assert pr.find_untracked_or_unstaged(git_repo.path, [tmp_path]) == []

    def test_nonascii_untracked_file_returns_real_path(self, git_repo):
        """Git C-quotes non-ASCII paths in line-oriented porcelain output
        (`?? "src/caf\\303\\251.txt"`); the literal backslash-escaped string
        is not a real path, so the skill's own remediation (`git add
        <paths>`) would fail with 'pathspec did not match'."""
        src = self._repo_with_src(git_repo)
        fname = "caf\u00e9.txt"
        (src / fname).write_bytes(b"y")

        items = pr.find_untracked_or_unstaged(git_repo.path, [src])

        assert len(items) == 1
        assert items[0]["path"] == f"src/{fname}"
        assert Path(items[0]["local"]) == (src / fname).resolve()
        assert Path(items[0]["local"]).exists()

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="'>' is not a legal character in a Windows file name",
    )
    def test_untracked_file_name_containing_arrow_returns_real_path(self, git_repo):
        """A legal untracked filename containing the literal substring
        ' -> ' must not be mistaken for rename syntax and split."""
        src = self._repo_with_src(git_repo)
        fname = "legal -> name.py"
        (src / fname).write_text("z\n", encoding="utf-8")

        items = pr.find_untracked_or_unstaged(git_repo.path, [src])

        assert len(items) == 1
        assert items[0]["path"] == f"src/{fname}"
        assert Path(items[0]["local"]) == (src / fname).resolve()
        assert Path(items[0]["local"]).exists()


# ---------------------------------------------------------------------------
# build_bundle -- untracked_or_unstaged filtered by review mode
#
# The hygiene scan exists to catch work the author FORGOT, not to re-report
# the change under review as a candidate to fold in. --staged mode reviews
# the index vs HEAD, so a staged file is the review's own subject; --working
# mode reviews the worktree vs HEAD (staged and unstaged together), so both
# a staged file and an unstaged modification are the review's own subject.
# An untracked file is never part of any diff, so it stays reported in every
# mode -- that is the case the scan is FOR.
# ---------------------------------------------------------------------------


class TestUntrackedOrUnstagedFilteredByMode:
    def test_staged_mode_omits_the_staged_file_but_keeps_untracked_sibling(
        self, tmp_path, git_repo
    ):
        src = git_repo.path / "src"
        src.mkdir()
        (src / "tracked.py").write_text("x = 1\n", encoding="utf-8")
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "base")

        # The file under review: staged, not yet committed.
        (src / "tracked.py").write_text("x = 2\n", encoding="utf-8")
        git_repo.git("add", "src/tracked.py")
        # A genuinely forgotten sibling: untracked, not part of the review.
        (src / "forgot.py").write_text("y = 3\n", encoding="utf-8")

        bundle = pr.build_bundle("__staged__", tmp_path / "bundle")

        paths = {i["path"]: i["kind"] for i in bundle["untracked_or_unstaged"]}
        assert "src/tracked.py" not in paths
        assert paths.get("src/forgot.py") == "untracked"

    def test_working_mode_omits_the_modified_file_but_keeps_untracked_sibling(
        self, tmp_path, git_repo
    ):
        src = git_repo.path / "src"
        src.mkdir()
        (src / "tracked.py").write_text("x = 1\n", encoding="utf-8")
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "base")

        # The file under review: an unstaged worktree modification (part of
        # `git diff` vs HEAD, which is what --working reviews).
        (src / "tracked.py").write_text("x = 2\n", encoding="utf-8")
        # A genuinely forgotten sibling: untracked, not part of the review.
        (src / "forgot.py").write_text("y = 3\n", encoding="utf-8")

        bundle = pr.build_bundle("__working_tree__", tmp_path / "bundle")

        paths = {i["path"]: i["kind"] for i in bundle["untracked_or_unstaged"]}
        assert "src/tracked.py" not in paths
        assert paths.get("src/forgot.py") == "untracked"


# ---------------------------------------------------------------------------
# find_merge_conflicts
# ---------------------------------------------------------------------------


class TestFindMergeConflicts:
    def test_unresolved_conflict_reported_once(self, git_repo):
        git_repo.commit_file("f.txt", "line1\n", "base")
        git_repo.git("checkout", "-qb", "feature")
        git_repo.commit_file("f.txt", "feature-change\n", "feat")
        git_repo.git("checkout", "-q", "main")
        git_repo.commit_file("f.txt", "main-change\n", "main change")
        merge = git_repo.git("merge", "feature", check=False)
        assert merge.returncode != 0

        items = pr.find_merge_conflicts(git_repo.path)

        # `git ls-files -u` emits one row per stage; collapsed to one entry.
        assert len(items) == 1
        assert items[0]["path"] == "f.txt"
        assert Path(items[0]["local"]) == (git_repo.path / "f.txt").resolve()

    def test_clean_repo_returns_empty(self, git_repo):
        git_repo.commit_file("f.txt", "x\n", "base")
        assert pr.find_merge_conflicts(git_repo.path) == []


# ---------------------------------------------------------------------------
# build_bundle -- integration
# ---------------------------------------------------------------------------


class TestBuildBundle:
    def test_full_pipeline(self, git_repo, tmp_path):
        (git_repo.path / "CLAUDE.md").write_text("workspace rule\n", encoding="utf-8")
        src = git_repo.path / "src"
        src.mkdir()
        (src / "foo.py").write_text("x = 0\n", encoding="utf-8")
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "base")
        git_repo.git("checkout", "-qb", "feature")
        git_repo.commit_file("src/foo.py", "x = 1\n", "change foo")

        bundle_dir = tmp_path / "bundle"
        bundle = pr.build_bundle("main..HEAD", bundle_dir, auto_reason=None)

        assert bundle["vcs"] == "git"
        assert bundle["range"] == "main..HEAD"
        assert bundle["branch"] == "feature"
        assert bundle["head_sha"]
        assert bundle["description"] == "change foo"
        assert bundle["bundle_dir"] == str(bundle_dir)
        assert "auto_detected_reason" not in bundle
        assert len(bundle["diff_chunks"]) == 1
        diff = _concat_diff_from_chunks(bundle)
        assert "-x = 0" in diff
        assert "+x = 1" in diff
        assert len(bundle["changed_files"]) == 1
        cf = bundle["changed_files"][0]
        assert cf["path"] == "src/foo.py"
        assert cf["status"] == "M"
        assert cf["chunk_index"] == 0
        assert Path(cf["local"]) == (src / "foo.py").resolve()
        assert len(cf["claude_mds"]) == 1
        assert Path(cf["claude_mds"][0]).read_text(encoding="utf-8") == "workspace rule\n"
        assert len(bundle["unique_claude_mds"]) == 1
        assert bundle["untracked_or_unstaged"] == []
        assert bundle["merge_conflicts"] == []
        assert bundle["submit_gates"] == []

    def test_a_5mb_range_yields_only_lane_readable_chunks_that_cover_every_file(
        self, git_repo, tmp_path
    ):
        """A range with about 5 MB of edits and new files must produce chunks
        one reviewer lane can read: every chunk within bootstrap's
        LANE_CHUNK_BYTES and none marked oversized, every changed file in some
        chunk, and every lane brief written. Under the former 1 MB cap the
        same range produced ~1 MB chunks and the review runner launched no
        lanes."""
        from bootstrap_lib.code_review.chunking import LANE_CHUNK_BYTES

        src = git_repo.path / "src"
        src.mkdir()
        edited = [f"src/mod{i}.py" for i in range(30)]
        for rel in edited:
            (git_repo.path / rel).write_text(
                "".join(f"old_{i:05d} = {i}\n" for i in range(3000)), encoding="utf-8"
            )
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "base")
        git_repo.git("checkout", "-qb", "feature")
        for rel in edited:
            (git_repo.path / rel).write_text(
                "".join(f"new_{i:05d} = {i} + 1\n" for i in range(3000)), encoding="utf-8"
            )
        added_lines = 70_000
        (src / "new_module.py").write_text(
            "".join(f"value_{i:06d} = compute({i})  # added line\n" for i in range(added_lines)),
            encoding="utf-8",
        )
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "large change")

        bundle = pr.build_bundle("main..HEAD", tmp_path / "bundle", auto_reason=None)

        chunks = bundle["diff_chunks"]
        assert sum(c["bytes"] for c in chunks) > 5 * 1024 * 1024
        assert all(c["bytes"] <= LANE_CHUNK_BYTES for c in chunks)
        assert not any(c.get("oversized") for c in chunks)
        assert {cf["path"] for cf in bundle["changed_files"]} == {*edited, "src/new_module.py"}
        assert all(cf["chunk_index"] is not None for cf in bundle["changed_files"])
        assert _concat_diff_from_chunks(bundle).count("+value_") == added_lines
        for chunk in chunks:
            for rel in chunk["lane_briefs"].values():
                assert (tmp_path / "bundle" / rel).is_file()

    def test_ledger_fields_and_hit_roundtrip(self, git_repo, tmp_path):
        (git_repo.path / "src").mkdir()
        (git_repo.path / "src" / "foo.py").write_text("x = 0\n", encoding="utf-8")
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "base")
        git_repo.git("checkout", "-qb", "feature")
        git_repo.commit_file("src/foo.py", "x = 1\n", "change foo")

        led = tmp_path / "ledger.json"
        first = pr.build_bundle("main..HEAD", tmp_path / "b1", ledger_path=led)
        # change_id is repo-scoped (item 6): the repo dir name, then the range.
        assert first["change_id"] == f"{pr._repo_dir_name(git_repo.path)}:main..HEAD"
        assert first["ledger_baseline"] and len(first["ledger_baseline"]) >= 7
        assert first["ledger_hits"] == []

        pr.ledger.record_declined(
            led, first["change_id"], first["ledger_baseline"],
            [{"kind": "code_review", "file": "src/foo.py", "reason": "bug",
              "description": "constant assignment never used"}],
        )
        second = pr.build_bundle("main..HEAD", tmp_path / "b2", ledger_path=led)
        assert len(second["ledger_hits"]) == 1
        assert second["ledger_hits"][0]["label"] == "constant assignment never used"

    def test_auto_reason_carried_into_bundle(self, git_repo, tmp_path):
        git_repo.commit_file("a.txt", "base\n", "base")
        git_repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        git_repo.commit_file("a.txt", "unpushed\n", "unpushed work")

        bundle = pr.build_bundle(
            "origin/main..HEAD", tmp_path / "bundle", auto_reason="why not"
        )

        assert bundle["auto_detected_reason"] == "why not"

    def test_untracked_sibling_surfaced(self, git_repo, tmp_path):
        src = git_repo.path / "src"
        src.mkdir()
        (src / "foo.py").write_text("x = 0\n", encoding="utf-8")
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "base")
        git_repo.git("checkout", "-qb", "feature")
        git_repo.commit_file("src/foo.py", "x = 1\n", "change foo")
        (src / "forgot.py").write_text("y = 2\n", encoding="utf-8")

        bundle = pr.build_bundle("main..HEAD", tmp_path / "bundle")

        assert len(bundle["untracked_or_unstaged"]) == 1
        assert bundle["untracked_or_unstaged"][0]["kind"] == "untracked"
        assert bundle["untracked_or_unstaged"][0]["path"] == "src/forgot.py"

    def test_diff_noprefix_config_does_not_empty_the_bundle(self, git_repo, tmp_path):
        """diff.noprefix=true makes `git diff` emit `diff --git d/a.md d/a.md`
        (no a/ b/ prefixes at all), which breaks the " b/" split point
        _parse_git_header_path relies on. Every `diff --git` header must
        still parse, and the diff must still land in a real section instead
        of being swallowed whole into the preamble."""
        git_repo.git("config", "diff.noprefix", "true")
        (git_repo.path / "src").mkdir()
        (git_repo.path / "foo.py").write_text("x = 0\n", encoding="utf-8")
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "base")
        git_repo.git("checkout", "-qb", "feature")
        git_repo.commit_file("foo.py", "x = 1\n", "change foo")

        bundle = pr.build_bundle("main..HEAD", tmp_path / "bundle")

        assert len(bundle["diff_chunks"]) == 1
        assert len(bundle["changed_files"]) == 1
        cf = bundle["changed_files"][0]
        assert cf["path"] == "foo.py"
        assert cf["chunk_index"] is not None
        diff = _concat_diff_from_chunks(bundle)
        assert "-x = 0" in diff
        assert "+x = 1" in diff

    def test_untracked_sibling_surfaced_for_a_claimed_only_diff(self, git_repo, tmp_path):
        """assemble_bundle excludes claimed files from changed_files, so an
        md-only change (claimed via --claim '**/*.md', the normal case
        whenever skills-kit is present) must still derive touched_dirs from
        the claimed file's directory -- not scan nothing."""
        src = git_repo.path / "src"
        src.mkdir()
        (src / "NOTES.md").write_text("base\n", encoding="utf-8")
        git_repo.git("add", ".")
        git_repo.git("commit", "-qm", "base")
        git_repo.git("checkout", "-qb", "feature")
        git_repo.commit_file("src/NOTES.md", "changed\n", "change notes")
        (src / "forgot.py").write_text("y = 2\n", encoding="utf-8")

        bundle = pr.build_bundle(
            "main..HEAD", tmp_path / "bundle", claim_globs=["**/*.md"]
        )

        assert bundle["changed_files"] == []
        assert len(bundle["claimed_files"]) == 1
        assert len(bundle["untracked_or_unstaged"]) == 1
        assert bundle["untracked_or_unstaged"][0]["kind"] == "untracked"
        assert bundle["untracked_or_unstaged"][0]["path"] == "src/forgot.py"

    def test_outside_a_repo_raises(self, tmp_path, monkeypatch):
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
        outside = tmp_path / "not-a-repo"
        outside.mkdir()
        monkeypatch.chdir(outside)

        with pytest.raises(ValueError, match="not inside a git repository"):
            pr.build_bundle("main..HEAD", tmp_path / "bundle")


class TestChangeIdIsRepoScoped:
    def test_declined_finding_does_not_collapse_across_repos(
        self, git_repo, tmp_path, monkeypatch
    ):
        """change_id is scoped to the repository, not just the range spec.

        One ledger file serves every repository, so a bare range spec gives two
        repositories at the same HEAD (a clone, or a second worktree) identical
        change_id AND identical baseline. A finding declined in one would then
        collapse in the other, where the working tree differs."""
        git_repo.commit_file("a.txt", "base\n", "base")
        git_repo.git("checkout", "-qb", "feature")
        git_repo.commit_file("a.txt", "changed\n", "change")

        repo2_path = tmp_path / "repo2"
        subprocess.run(
            ["git", "clone", "-q", str(git_repo.path), str(repo2_path)],
            check=True, capture_output=True, encoding="utf-8",
        )
        # A local clone only checks out the source's checked-out branch
        # (feature); "main" needs its own local ref to resolve the same
        # range spec in repo2.
        subprocess.run(
            ["git", "branch", "main", "origin/main"],
            cwd=repo2_path, check=True, capture_output=True, encoding="utf-8",
        )

        led = tmp_path / "ledger.json"
        first = pr.build_bundle(
            "main..HEAD", tmp_path / "bundle1", ledger_path=led
        )
        pr.ledger.record_declined(
            led, first["change_id"], first["ledger_baseline"],
            [{"kind": "code_review", "file": "a.txt", "reason": "bug",
              "description": "constant assignment never used"}],
        )

        monkeypatch.chdir(repo2_path)
        second = pr.build_bundle(
            "main..HEAD", tmp_path / "bundle2", ledger_path=led
        )

        # Same range spec, same baseline SHA (same clone) -- but a different
        # repo, so the decline in repo1 must not collapse the finding here.
        assert second["ledger_baseline"] == first["ledger_baseline"]
        assert second["change_id"] != first["change_id"]
        assert second["ledger_hits"] == []


# ---------------------------------------------------------------------------
# main -- argv handling
# ---------------------------------------------------------------------------


class TestDataRootRedirect:
    """bootstrap_guard.data_dir is the venv resolution path used by
    reexec_under_plugin_venv, so hand-building DEFAULT_BUNDLE_ROOT /
    LEDGER_PATH from Path.home() ignores the same redirect a test session
    relies on -- see tests/bootstrap/test_plugin_test_session.py::TestDataRootRedirect."""

    @staticmethod
    def _reload_prepare_review():
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "git_kit_prepare_review_reload_test", pr.__file__
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_redirect_moves_the_bundle_root(self, monkeypatch, tmp_path):
        # This import tests data paths under an already-selected test runtime;
        # the redirected guard must still find its interpreter before imports.
        interpreter = tmp_path / "plugins-kit" / "git-kit" / ".venv" / "bin" / "python"
        interpreter.parent.mkdir(parents=True)
        shutil.copy2(sys.executable, interpreter)
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        mod = self._reload_prepare_review()
        assert mod.DEFAULT_BUNDLE_ROOT == tmp_path / "plugins-kit" / "git-kit" / "reviews"

    def test_redirect_moves_the_ledger(self, monkeypatch, tmp_path):
        interpreter = tmp_path / "plugins-kit" / "git-kit" / ".venv" / "bin" / "python"
        interpreter.parent.mkdir(parents=True)
        shutil.copy2(sys.executable, interpreter)
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        mod = self._reload_prepare_review()
        assert mod._ledger_path() == (
            tmp_path / "plugins-kit" / "git-kit" / "reviews" / "ledger.json"
        )

    def test_ledger_path_is_lazy_after_import(self, monkeypatch, tmp_path):
        """An env change AFTER import must still be honoured -- a module-level
        constant computed once at import time would not see it."""
        monkeypatch.delenv("CLAUDE_BOOTSTRAP_DATA_ROOT", raising=False)
        mod = self._reload_prepare_review()
        before = mod._ledger_path()

        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        after = mod._ledger_path()

        assert after == tmp_path / "plugins-kit" / "git-kit" / "reviews" / "ledger.json"
        assert after != before


class TestMain:
    def test_too_many_args_usage_error(self, capsys):
        rc = pr.main(["prepare_review.py", "a..b", "extra"])
        assert rc == 2
        assert "Usage:" in capsys.readouterr().err

    def test_auto_detect_failure_returns_one(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
        outside = tmp_path / "not-a-repo"
        outside.mkdir()
        monkeypatch.chdir(outside)
        monkeypatch.setattr(pr, "DEFAULT_BUNDLE_ROOT", tmp_path / "bundles")

        rc = pr.main(["prepare_review.py"])

        assert rc == 1
        assert "Error:" in capsys.readouterr().err

    def test_explicit_range_writes_bundle_and_prints_json(
        self, git_repo, tmp_path, monkeypatch, capsys
    ):
        git_repo.commit_file("a.txt", "base\n", "base")
        git_repo.git("checkout", "-qb", "feature")
        git_repo.commit_file("a.txt", "changed\n", "change a")
        bundle_root = tmp_path / "bundles"
        monkeypatch.setattr(pr, "DEFAULT_BUNDLE_ROOT", bundle_root)

        rc = pr.main(["prepare_review.py", "main..HEAD"])

        assert rc == 0
        stdout_bundle = json.loads(capsys.readouterr().out)
        assert stdout_bundle["range"] == "main..HEAD"
        bundle_dir = bundle_root / pr._repo_dir_name(git_repo.path) / "main..HEAD"
        assert Path(stdout_bundle["bundle_dir"]) == bundle_dir
        on_disk = json.loads((bundle_dir / "bundle.json").read_text(encoding="utf-8"))
        assert on_disk == stdout_bundle
        chunk = bundle_dir / stdout_bundle["diff_chunks"][0]["path"]
        assert "+changed" in chunk.read_text(encoding="utf-8")

    def test_staged_flag_routes_to_sentinel(self, git_repo, tmp_path, monkeypatch, capsys):
        git_repo.commit_file("a.txt", "base\n", "base")
        (git_repo.path / "a.txt").write_text("staged change\n", encoding="utf-8")
        git_repo.git("add", "a.txt")
        monkeypatch.setattr(pr, "DEFAULT_BUNDLE_ROOT", tmp_path / "bundles")

        rc = pr.main(["prepare_review.py", "--staged"])

        assert rc == 0
        bundle = json.loads(capsys.readouterr().out)
        assert bundle["range"] == "__staged__"
        assert bundle["description"] == "(staged-but-uncommitted changes)"


class TestRepoDirName:
    def test_two_repos_get_distinct_working_tree_bundles(self, tmp_path):
        # The regression: `__working_tree__` is the same range string in every
        # repo, so without a per-repo level the second prepare overwrote the
        # first repo's chunks and pre-images.
        a = tmp_path / "alpha"
        b = tmp_path / "beta"
        a.mkdir()
        b.mkdir()
        assert pr._repo_dir_name(a) != pr._repo_dir_name(b)
        assert pr._repo_dir_name(a) == pr._repo_dir_name(a)  # deterministic

    def test_same_basename_different_path_still_distinct(self, tmp_path):
        a = tmp_path / "one" / "repo"
        b = tmp_path / "two" / "repo"
        a.mkdir(parents=True)
        b.mkdir(parents=True)
        assert pr._repo_dir_name(a).startswith("repo-")
        assert pr._repo_dir_name(a) != pr._repo_dir_name(b)

    def test_outside_a_repo_uses_sentinel(self):
        assert pr._repo_dir_name(None) == "_no-repo"


# ---------------------------------------------------------------------------
# --claim: exclusion + claimed_files + pre-image materialization
# ---------------------------------------------------------------------------


class TestParseArgs:
    def test_positionals_only(self):
        assert pr._parse_args(["main..HEAD"]) == (["main..HEAD"], [], False)

    def test_claim_flag_collects_globs(self):
        pos, claims, _ = pr._parse_args(
            ["main..HEAD", "--claim", "**/CLAUDE.md", "--claim", "**/SKILL.md"]
        )
        assert pos == ["main..HEAD"]
        assert claims == ["**/CLAUDE.md", "**/SKILL.md"]

    def test_claim_equals_form(self):
        assert pr._parse_args(["--claim=**/CLAUDE.md"]) == ([], ["**/CLAUDE.md"], False)

    def test_sentinel_flags_stay_positional(self):
        assert pr._parse_args(["--staged", "--claim", "**/CLAUDE.md"]) == (
            ["--staged"], ["**/CLAUDE.md"], False
        )

    def test_review_machine_emitted_flag(self):
        assert pr._parse_args(["main..HEAD", "--review-machine-emitted"]) == (
            ["main..HEAD"], [], True
        )

    def test_claim_without_value_raises(self):
        with pytest.raises(ValueError):
            pr._parse_args(["main..HEAD", "--claim"])


class TestRangeBase:
    def test_double_dot_takes_left(self):
        assert pr._range_base("origin/main..HEAD") == "origin/main"

    def test_sentinels_use_head(self):
        for s in ("__working_tree__", "__staged__", "__merge_in_progress__", "__rebase_in_progress__"):
            assert pr._range_base(s) == "HEAD"


class TestMaterializePreimageGit:
    def test_edit_yields_base_content(self, git_repo, tmp_path):
        git_repo.commit_file("CLAUDE.md", "base rules\n", "base")
        (git_repo.path / "CLAUDE.md").write_text("changed rules\n", encoding="utf-8")
        git_repo.commit_file("CLAUDE.md", "changed rules\n", "change")

        dest = pr.materialize_preimage("HEAD~1..HEAD", "CLAUDE.md", tmp_path / "b")

        assert dest is not None
        assert Path(dest).read_text(encoding="utf-8") == "base rules\n"

    def test_added_file_yields_none(self, git_repo, tmp_path):
        git_repo.commit_file("seed.txt", "x\n", "seed")
        git_repo.commit_file("CLAUDE.md", "new file\n", "add claude")

        # CLAUDE.md did not exist at HEAD~1 -> no pre-image.
        assert pr.materialize_preimage("HEAD~1..HEAD", "CLAUDE.md", tmp_path / "b") is None


class TestBuildBundleClaims:
    def test_claimed_claude_md_held_back_with_preimage(self, git_repo, tmp_path):
        git_repo.commit_file("CLAUDE.md", "base rules\n", "base claude")
        (git_repo.path / "src").mkdir()
        git_repo.commit_file("src/app.py", "print(1)\n", "base app")
        (git_repo.path / "CLAUDE.md").write_text("new rules\n", encoding="utf-8")
        (git_repo.path / "src" / "app.py").write_text("print(2)\n", encoding="utf-8")
        git_repo.git("add", "-A")
        git_repo.git("commit", "-qm", "edit both")

        bundle = pr.build_bundle(
            "HEAD~1..HEAD", tmp_path / "bundle", claim_globs=["**/CLAUDE.md", "**/SKILL.md"]
        )

        # CLAUDE.md is claimed, app.py stays in the generic review.
        assert bundle["mechanical_contract"] == 2
        assert [f["path"] for f in bundle["changed_files"]] == ["src/app.py"]
        assert len(bundle["claimed_files"]) == 1
        claimed = bundle["claimed_files"][0]
        assert claimed["path"] == "CLAUDE.md"
        assert claimed["status"] == "M"
        assert Path(claimed["pre_image"]).read_text(encoding="utf-8") == "base rules\n"
        assert claimed["claude_mds"]  # nearest-first chain, includes self
        scan = claimed["mechanical_scan"]
        assert scan["schema_version"] == 2
        assert scan["files"][0]["mechanical_contract"] == 2
        assert [record["file"] for record in scan["files"]] == ["CLAUDE.md"]
        assert scan["files"][0]["checks_run"]
        # The claimed file's diff is not in any chunk.
        diff = _concat_diff_from_chunks(bundle)
        assert "app.py" in diff
        assert "new rules" not in diff

    def test_no_claim_flag_leaves_bundle_without_claimed_files(self, git_repo, tmp_path):
        git_repo.commit_file("CLAUDE.md", "base\n", "base")
        git_repo.commit_file("CLAUDE.md", "changed\n", "change")

        bundle = pr.build_bundle("HEAD~1..HEAD", tmp_path / "bundle")

        assert "claimed_files" not in bundle
        assert [f["path"] for f in bundle["changed_files"]] == ["CLAUDE.md"]

    def test_pre_image_materialization_follows_the_check_registry(
        self, git_repo, tmp_path, monkeypatch
    ):
        """A pre-image costs one `git show` PER CHANGED FILE, so an unclaimed
        file gets one only when a registered mechanical check would read the
        post-image. Both directions are pinned: asserting only the current
        answer would pass whichever way the gate was wired."""
        git_repo.commit_file("CLAUDE.md", "base\n", "base")
        git_repo.commit_file("CLAUDE.md", "changed\n", "change")

        monkeypatch.setattr(pr, "requires_pre_image", lambda: False)
        pr.build_bundle("HEAD~1..HEAD", tmp_path / "off")
        assert not (tmp_path / "off" / pr.preimage_relpath("CLAUDE.md")).exists()

        monkeypatch.setattr(pr, "requires_pre_image", lambda: True)
        pr.build_bundle("HEAD~1..HEAD", tmp_path / "on")
        snapshot = tmp_path / "on" / pr.preimage_relpath("CLAUDE.md")
        assert snapshot.read_text(encoding="utf-8") == "base\n"

    def test_main_with_claim_emits_claimed_files(self, git_repo, tmp_path, monkeypatch, capsys):
        git_repo.commit_file("CLAUDE.md", "base\n", "base")
        git_repo.commit_file("CLAUDE.md", "changed\n", "change")
        monkeypatch.setattr(pr, "DEFAULT_BUNDLE_ROOT", tmp_path / "bundles")

        rc = pr.main(["prepare_review.py", "HEAD~1..HEAD", "--claim", "**/CLAUDE.md"])

        assert rc == 0
        bundle = json.loads(capsys.readouterr().out)
        assert [c["path"] for c in bundle["claimed_files"]] == ["CLAUDE.md"]
        assert bundle["changed_files"] == []


class TestBuildBundleGenerated:
    # Assembled rather than written literally: a banner at the start of a line
    # in a tracked file is what this repo's own pre-commit guard refuses.
    BANNER = "# " + "Generated by" + " some-codegen -- edits will be lost"

    def test_generated_file_held_back_from_the_reviewers(self, git_repo, tmp_path):
        git_repo.commit_file("seed.txt", "x\n", "seed")
        (git_repo.path / "src").mkdir()
        git_repo.commit_file("src/app.py", "print(2)\n", "app")
        git_repo.commit_file("stub.py", self.BANNER + "\ndef a(): ...\n", "stub")

        bundle = pr.build_bundle("HEAD~2..HEAD", tmp_path / "bundle")

        assert [f["path"] for f in bundle["changed_files"]] == ["src/app.py"]
        entry = bundle["machine_emitted_files"][0]
        assert entry["path"] == "stub.py"
        assert entry["machine_emitted_axis"] == "content"
        assert entry["machine_emitted_signature"] == "generated-by banner"
        assert entry["size_bytes"] == (git_repo.path / "stub.py").stat().st_size
        diff = _concat_diff_from_chunks(bundle)
        assert "app.py" in diff
        assert "stub.py" not in diff

    def test_unbannered_file_at_a_declared_plugin_path_is_held_back(
        self, git_repo, tmp_path
    ):
        """The motivating case: a generated stub carrying no banner at all.

        Content detection is blind to it; the durable plugin-data path it lives
        under is what says a plugin wrote it.
        """
        git_repo.commit_file("seed.txt", "x\n", "seed")
        (git_repo.path / ".plugin-data" / "a-marketplace" / "a-plugin").mkdir(
            parents=True
        )
        git_repo.commit_file(
            ".plugin-data/a-marketplace/a-plugin/api.py",
            "from __future__ import annotations\nimport sys as _sys\n",
            "stub",
        )

        bundle = pr.build_bundle("HEAD~1..HEAD", tmp_path / "bundle")

        assert bundle["changed_files"] == []
        entry = bundle["machine_emitted_files"][0]
        assert entry["path"] == ".plugin-data/a-marketplace/a-plugin/api.py"
        assert entry["machine_emitted_axis"] == "declared_path"
        assert entry["machine_emitted_signature"] == "declared plugin-data path (durable)"

    def test_hand_written_file_keeps_its_full_review(self, git_repo, tmp_path):
        git_repo.commit_file("seed.txt", "x\n", "seed")
        big = "".join("def f_%d(): return %d\n" % (n, n) for n in range(5000))
        git_repo.commit_file("big.py", big, "big hand-written file")

        bundle = pr.build_bundle("HEAD~1..HEAD", tmp_path / "bundle")

        assert "machine_emitted_files" not in bundle
        assert [f["path"] for f in bundle["changed_files"]] == ["big.py"]

    def test_review_machine_emitted_override(self, git_repo, tmp_path, monkeypatch, capsys):
        git_repo.commit_file("seed.txt", "x\n", "seed")
        git_repo.commit_file("stub.py", self.BANNER + "\ndef a(): ...\n", "stub")
        monkeypatch.setattr(pr, "DEFAULT_BUNDLE_ROOT", tmp_path / "bundles")

        rc = pr.main(["prepare_review.py", "HEAD~1..HEAD", "--review-machine-emitted"])

        assert rc == 0
        bundle = json.loads(capsys.readouterr().out)
        assert "machine_emitted_files" not in bundle
        assert [f["path"] for f in bundle["changed_files"]] == ["stub.py"]
# Seam B immutable snapshot capture
def test_staged_snapshot_writes_one_tree_and_uses_pinned_diff_flags():
    calls = []

    def fake(args, cwd=None):
        del cwd
        calls.append(args)
        if args == ["rev-parse", "HEAD^{commit}"]:
            return 0, "a" * 40 + "\n", ""
        if args == ["write-tree"]:
            return 0, "b" * 40 + "\n", ""
        return 0, "", ""

    with patch.object(pr, "run_git", side_effect=fake):
        capture = pr.capture_git_snapshot("__staged__")

    assert capture.base_oid == "a" * 40
    assert capture.post_label == "b" * 40
    diff_call = calls[-1]
    assert "--binary" in diff_call
    assert "--full-index" in diff_call
    assert "--find-renames" in diff_call
    assert "--find-copies" in diff_call


def test_working_snapshot_retries_one_race_then_accepts_stable_pair():
    outputs = iter(["first", "second", "stable", "stable"])

    def fake(args, cwd=None):
        del cwd
        if args == ["rev-parse", "HEAD^{commit}"]:
            return 0, "a" * 40 + "\n", ""
        return 0, next(outputs), ""

    with patch.object(pr, "run_git", side_effect=fake):
        capture = pr.capture_git_snapshot("__working_tree__")

    assert capture.diff == "stable"
    assert capture.snapshot_seed is not None


# ---------------------------------------------------------------------------
# --snapshot: review a frozen commit through a frozen copy of its tree
# ---------------------------------------------------------------------------


class TestSnapshotMode:
    """`--snapshot` points every reader of the working copy at a materialized
    copy of the snapshot commit. Snapshot commits are built here with plumbing
    (private index + commit-tree), exactly as a freeze would, so these tests do
    not depend on snapshot_review.py."""

    @pytest.fixture(autouse=True)
    def _isolated(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path / "dataroot"))
        self.bundle_root = tmp_path / "bundles"
        monkeypatch.setattr(pr, "DEFAULT_BUNDLE_ROOT", self.bundle_root)

    # -- helpers ----------------------------------------------------------

    @staticmethod
    def _sha(repo, rev):
        return repo.git("rev-parse", rev).stdout.strip()

    def _make_snapshot(self, repo, changes, parent="HEAD", email="t@example.com"):
        """Commit `parent` + `changes` ({path: text | None}) without touching
        the shared index or the worktree; return the commit sha. `email` is the
        author email: `pr._FREEZE_AUTHOR_EMAIL` makes it look like a freeze."""
        index = repo.path.parent / f"plumbing-{abs(hash(tuple(changes.items())))}.index"
        env = {
            **os.environ,
            "GIT_INDEX_FILE": str(index),
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }

        def run(*args, data=None):
            proc = subprocess.run(
                ["git", *args], cwd=repo.path, env=env, input=data,
                capture_output=True, check=True,
            )
            return proc.stdout.decode("utf-8").strip()

        try:
            run("read-tree", parent)
            for path, text in changes.items():
                if text is None:
                    run("update-index", "--force-remove", "--", path)
                else:
                    oid = run("hash-object", "-w", "--stdin", data=text.encode("utf-8"))
                    run("update-index", "--add", "--cacheinfo", f"100644,{oid},{path}")
            tree = run("write-tree")
            return run("commit-tree", tree, "-p", self._sha(repo, parent), "-m", "snapshot")
        finally:
            index.unlink(missing_ok=True)

    def _commit_base(self, repo, files):
        for name, text in files.items():
            target = repo.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        repo.git("add", "-f", "--", *files)
        repo.git("commit", "-qm", "base")

    def _review(self, capsys, *args):
        capsys.readouterr()
        rc = pr.main(["prepare_review.py", *args])
        captured = capsys.readouterr()
        bundle = json.loads(captured.out) if rc == 0 else None
        return rc, bundle, captured.err

    @staticmethod
    def _under(path, root):
        return Path(path).resolve().is_relative_to(Path(root).resolve())

    # -- the five core cases ---------------------------------------------

    def test_live_edit_changes_neither_chunk_nor_frozen_file(self, git_repo, capsys):
        self._commit_base(git_repo, {"src/a.py": "x = 0\n"})
        snap = self._make_snapshot(git_repo, {"src/a.py": "x = 1\n"})
        # The author keeps editing after the freeze.
        (git_repo.path / "src" / "a.py").write_text("x = 999\n", encoding="utf-8")

        rc, bundle, err = self._review(capsys, "--snapshot", snap)

        assert rc == 0, err
        diff = _concat_diff_from_chunks(bundle)
        assert "+x = 1" in diff and "999" not in diff
        frozen = Path(bundle["snapshot"]["review_root"]) / "src" / "a.py"
        assert frozen.read_text(encoding="utf-8") == "x = 1\n"
        # What a reader is TOLD to open (`local`) is the frozen file, not the live one.
        (cf,) = bundle["changed_files"]
        assert Path(cf["local"]).read_text(encoding="utf-8") == "x = 1\n"
        (git_repo.path / "src" / "a.py").write_text("x = 5000\n", encoding="utf-8")
        assert frozen.read_text(encoding="utf-8") == "x = 1\n"
        assert Path(cf["local"]).read_text(encoding="utf-8") == "x = 1\n"

    def test_local_paths_and_project_root_sit_under_review_root(self, git_repo, capsys):
        self._commit_base(git_repo, {"src/a.py": "x = 0\n", "keep.txt": "k\n"})
        base = self._sha(git_repo, "HEAD")
        snap = self._make_snapshot(git_repo, {"src/a.py": "x = 1\n"})
        (git_repo.path / "src" / "forgotten.py").write_text("y = 2\n", encoding="utf-8")
        shared_index = (git_repo.path / ".git" / "index").read_bytes()

        rc, bundle, err = self._review(capsys, "--snapshot", snap)

        assert rc == 0, err
        meta = bundle["snapshot"]
        root = Path(meta["review_root"])
        assert meta == {
            "commit": snap,
            "base": base,
            "tree": self._sha(git_repo, f"{snap}^{{tree}}"),
            "ref": f"refs/git-kit/review/{snap[:12]}",
            "review_root": str(root),
            "live_root": str(git_repo.path.resolve()),
        }
        assert bundle["project_root"] == str(root)
        assert bundle["range"] == f"{base}..{snap}"
        assert [cf["path"] for cf in bundle["changed_files"]] == ["src/a.py"]
        for cf in bundle["changed_files"]:
            assert self._under(cf["local"], root)
            assert Path(cf["local"]) == (root / cf["path"]).resolve()
        # The tree is complete (context files exist), not just the changed paths.
        assert (root / "keep.txt").read_text(encoding="utf-8") == "k\n"
        # Live-tree scans describe the live tree, not the subject.
        assert not (root / "src" / "forgotten.py").exists()
        assert bundle["untracked_or_unstaged"] == []
        assert bundle["merge_conflicts"] == []
        # The shared index is untouched and the private index is gone.
        assert (git_repo.path / ".git" / "index").read_bytes() == shared_index
        assert not (Path(bundle["bundle_dir"]) / "snap.index").exists()
        assert Path(bundle["bundle_dir"]) == (
            self.bundle_root / pr._repo_dir_name(git_repo.path) / f"snap-{snap[:12]}"
        )
        on_disk = json.loads(
            (Path(bundle["bundle_dir"]) / "bundle.json").read_text(encoding="utf-8")
        )
        assert on_disk == bundle

    def test_two_snapshots_get_distinct_dirs_and_neither_clobbers_the_other(
        self, git_repo, capsys
    ):
        self._commit_base(git_repo, {"src/a.py": "x = 0\n"})
        snap1 = self._make_snapshot(git_repo, {"src/a.py": "x = 1\n"})
        snap2 = self._make_snapshot(git_repo, {"src/a.py": "x = 2\n"})

        rc1, first, err1 = self._review(capsys, "--snapshot", snap1)
        rc2, second, err2 = self._review(capsys, "--snapshot", snap2)

        assert rc1 == 0 and rc2 == 0, (err1, err2)
        assert first["bundle_dir"] != second["bundle_dir"]
        assert first["snapshot"]["review_root"] != second["snapshot"]["review_root"]
        assert "+x = 1" in _concat_diff_from_chunks(first)
        assert "+x = 2" not in _concat_diff_from_chunks(first)
        assert "+x = 2" in _concat_diff_from_chunks(second)
        tree1 = Path(first["snapshot"]["review_root"]) / "src" / "a.py"
        tree2 = Path(second["snapshot"]["review_root"]) / "src" / "a.py"
        assert tree1.read_text(encoding="utf-8") == "x = 1\n"
        assert tree2.read_text(encoding="utf-8") == "x = 2\n"

    def test_claude_md_chain_comes_from_the_frozen_tree(self, git_repo, capsys):
        self._commit_base(git_repo, {"CLAUDE.md": "base rule\n", "src/a.py": "x = 0\n"})
        snap = self._make_snapshot(
            git_repo, {"CLAUDE.md": "snapshot rule\n", "src/a.py": "x = 1\n"}
        )
        (git_repo.path / "CLAUDE.md").write_text("live rule\n", encoding="utf-8")

        rc, bundle, err = self._review(capsys, "--snapshot", snap)

        assert rc == 0, err
        root = Path(bundle["snapshot"]["review_root"])
        cf = next(c for c in bundle["changed_files"] if c["path"] == "src/a.py")
        assert [Path(p).resolve() for p in cf["claude_mds"]] == [(root / "CLAUDE.md").resolve()]
        assert Path(cf["claude_mds"][0]).read_text(encoding="utf-8") == "snapshot rule\n"
        assert bundle["unique_claude_mds"]
        for md in bundle["unique_claude_mds"]:
            assert self._under(md, root)

    def test_submit_gate_scan_matches_the_frozen_paths(self, git_repo, capsys):
        gate = "**Submit gate:** Run the src checks.\nApplies to:\n- src/\n"
        self._commit_base(git_repo, {"CLAUDE.md": "no gate\n", "src/a.py": "x = 0\n"})
        snap = self._make_snapshot(git_repo, {"CLAUDE.md": gate, "src/a.py": "x = 1\n"})
        # The live CLAUDE.md carries no gate: only the frozen one can produce it.

        rc, bundle, err = self._review(capsys, "--snapshot", snap)

        assert rc == 0, err
        root = Path(bundle["snapshot"]["review_root"])
        assert len(bundle["submit_gates"]) == 1
        fired = bundle["submit_gates"][0]
        assert fired["summary"] == "Run the src checks"
        assert self._under(fired["source"], root)
        frozen_a = (root / "src" / "a.py").resolve()
        assert [Path(p).resolve() for p in fired["matched_files"]] == [frozen_a]

    # -- --base ------------------------------------------------------------

    def test_base_reviews_only_the_fix_delta(self, git_repo, capsys):
        self._commit_base(git_repo, {"src/a.py": "x = 0\n", "src/b.py": "y = 0\n"})
        head = self._sha(git_repo, "HEAD")
        snap1 = self._make_snapshot(git_repo, {"src/a.py": "x = 1\n"})
        # The second freeze covers every path of the first (and the fix).
        snap2 = self._make_snapshot(
            git_repo, {"src/a.py": "x = 1\n# fixed\n", "src/b.py": "y = 1\n"}
        )

        rc, delta, err = self._review(capsys, "--snapshot", snap2, "--base", snap1)
        assert rc == 0, err
        assert delta["snapshot"]["base"] == snap1
        assert delta["range"] == f"{snap1}..{snap2}"
        diff = _concat_diff_from_chunks(delta)
        assert "+# fixed" in diff and "+y = 1" in diff
        assert "x = 0" not in diff  # the first freeze's change is not re-reviewed

        rc, full, err = self._review(capsys, "--snapshot", snap2)
        assert rc == 0, err
        assert full["snapshot"]["base"] == head  # S^1 by default
        assert "-x = 0" in _concat_diff_from_chunks(full)
        assert full["bundle_dir"] == delta["bundle_dir"]

    def test_head_sha_is_the_reviewed_snapshot_commit_not_the_base(self, git_repo, capsys):
        self._commit_base(git_repo, {"src/a.py": "x = 0\n"})
        snap = self._make_snapshot(git_repo, {"src/a.py": "x = 1\n"})
        rc, bundle, err = self._review(capsys, "--snapshot", snap)
        assert rc == 0, err
        assert bundle["head_sha"] == self._sha(git_repo, snap)[: len(bundle["head_sha"])]
        assert bundle["head_sha"] != self._sha(git_repo, "HEAD")[: len(bundle["head_sha"])]

    # -- declined-findings ledger identity ----------------------------------

    _DECLINED = [{"kind": "code_review", "file": "src/a.py", "reason": "bug",
                  "description": "constant assignment never used"}]

    def test_freeze_marker_matches_what_snapshot_review_writes(self):
        sys.path.insert(0, str(Path(pr.__file__).parent))
        try:
            import snapshot_review
        finally:
            sys.path.pop(0)
        assert snapshot_review._IDENTITY["GIT_AUTHOR_EMAIL"] == pr._FREEZE_AUTHOR_EMAIL

    def test_freeze_snapshots_share_the_working_review_ledger_identity(
        self, git_repo, capsys
    ):
        self._commit_base(git_repo, {"src/a.py": "x = 0\n"})
        (git_repo.path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
        rc, working, err = self._review(capsys, "--working")
        assert rc == 0, err
        assert working["change_id"].endswith(":__working_tree__")

        snap1 = self._make_snapshot(
            git_repo, {"src/a.py": "x = 1\n"}, email=pr._FREEZE_AUTHOR_EMAIL
        )
        snap2 = self._make_snapshot(
            git_repo, {"src/a.py": "x = 2\n"}, email=pr._FREEZE_AUTHOR_EMAIL
        )
        rc, first, err = self._review(capsys, "--snapshot", snap1)
        assert rc == 0, err
        rc, delta, err = self._review(capsys, "--snapshot", snap2, "--base", snap1)
        assert rc == 0, err
        for bundle in (first, delta):
            assert bundle["change_id"] == working["change_id"]
            assert bundle["ledger_baseline"] == working["ledger_baseline"]

        # A decline recorded on the first snapshot collapses on the delta review
        # and on a plain `--working` review at the same HEAD.
        pr.ledger.record_declined(
            pr._ledger_path(), first["change_id"], first["ledger_baseline"], self._DECLINED
        )
        rc, delta, err = self._review(capsys, "--snapshot", snap2, "--base", snap1)
        assert rc == 0, err
        assert [h["label"] for h in delta["ledger_hits"]] == ["constant assignment never used"]
        rc, working, err = self._review(capsys, "--working")
        assert rc == 0, err
        assert len(working["ledger_hits"]) == 1

    def test_a_moved_head_makes_freeze_declines_stale(self, git_repo, capsys):
        self._commit_base(git_repo, {"src/a.py": "x = 0\n"})
        snap1 = self._make_snapshot(
            git_repo, {"src/a.py": "x = 1\n"}, email=pr._FREEZE_AUTHOR_EMAIL
        )
        rc, first, err = self._review(capsys, "--snapshot", snap1)
        assert rc == 0, err
        pr.ledger.record_declined(
            pr._ledger_path(), first["change_id"], first["ledger_baseline"], self._DECLINED
        )
        self._commit_base(git_repo, {"other.txt": "o\n"})  # HEAD moves
        snap2 = self._make_snapshot(
            git_repo, {"src/a.py": "x = 1\n"}, email=pr._FREEZE_AUTHOR_EMAIL
        )
        rc, second, err = self._review(capsys, "--snapshot", snap2)
        assert rc == 0, err
        assert second["change_id"] == first["change_id"]
        assert second["ledger_baseline"] != first["ledger_baseline"]
        assert second["ledger_hits"] == []

    def test_committed_tip_snapshot_shares_the_plain_range_ledger_identity(
        self, git_repo, capsys
    ):
        self._commit_base(git_repo, {"src/a.py": "x = 0\n"})
        git_repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        git_repo.commit_file("src/a.py", "x = 1\n", "change a")

        rc, plain, err = self._review(capsys, "origin/main..HEAD")
        assert rc == 0, err
        rc, snap, err = self._review(
            capsys, "--snapshot", "HEAD", "--base", "origin/main"
        )
        assert rc == 0, err
        assert snap["change_id"] == plain["change_id"]
        assert snap["ledger_baseline"] == plain["ledger_baseline"]
        # The subject is the committed tip, read from a frozen tree.
        assert "+x = 1" in _concat_diff_from_chunks(snap)
        assert self._under(snap["project_root"], snap["snapshot"]["review_root"])

        pr.ledger.record_declined(
            pr._ledger_path(), plain["change_id"], plain["ledger_baseline"], self._DECLINED
        )
        rc, snap, err = self._review(
            capsys, "--snapshot", "HEAD", "--base", "origin/main"
        )
        assert rc == 0, err
        assert len(snap["ledger_hits"]) == 1

    # -- ignored per-developer config -------------------------------------

    def test_ignored_claude_and_local_data_are_copied_but_never_over_tracked(
        self, git_repo, capsys
    ):
        self._commit_base(
            git_repo,
            {
                ".gitignore": ".claude/*.local.yaml\n.local-data/\nbuild/\n",
                "src/a.py": "x = 0\n",
                # Force-added: tracked although a .gitignore rule matches it.
                ".claude/force.local.yaml": "tracked\n",
            },
        )
        snap = self._make_snapshot(git_repo, {"src/a.py": "x = 1\n"})
        live = git_repo.path
        (live / ".claude" / "review.local.yaml").write_text("cfg\n", encoding="utf-8")
        (live / ".local-data").mkdir()
        (live / ".local-data" / ".env").write_text("API_KEY=secret\n", encoding="utf-8")
        (live / "build").mkdir()
        (live / "build" / "out.bin").write_text("junk\n", encoding="utf-8")
        # Untrack force.local.yaml in the live index only, leaving a different,
        # now-ignored file on disk at a path the snapshot tree DOES hold.
        git_repo.git("rm", "-q", "--cached", ".claude/force.local.yaml")
        (live / ".claude" / "force.local.yaml").write_text("live-ignored\n", encoding="utf-8")

        rc, bundle, err = self._review(capsys, "--snapshot", snap)

        assert rc == 0, err
        root = Path(bundle["snapshot"]["review_root"])
        assert (root / ".claude" / "review.local.yaml").read_text(encoding="utf-8") == "cfg\n"
        assert (root / ".local-data" / ".env").read_text(encoding="utf-8") == "API_KEY=secret\n"
        assert (root / ".claude" / "force.local.yaml").read_text(encoding="utf-8") == "tracked\n"
        assert not (root / "build").exists()  # only the two config dirs are copied

    def test_ignored_files_with_long_paths_are_copied_and_the_tree_is_replaceable(
        self, git_repo, capsys
    ):
        self._commit_base(git_repo, {".gitignore": ".local-data/\n", "a.txt": "base\n"})
        snap = self._make_snapshot(git_repo, {"a.txt": "snap\n"})
        live = git_repo.path

        def fs(path):
            return "\\\\?\\" + os.path.abspath(path) if os.name == "nt" else str(path)

        # `near` fits under Windows MAX_PATH (260) live but not in the review
        # tree; `deep` is over it already in the live checkout.
        pad = 250 - len(str(live / ".local-data" / "x" / "f.txt"))
        near = Path(".local-data") / ("n" * max(pad, 1)) / "f.txt"
        deep = Path(".local-data") / ("d" * 100) / ("e" * 100) / ("f" * 100) / "f.txt"
        try:
            for rel in (near, deep):
                os.makedirs(fs((live / rel).parent), exist_ok=True)
                with open(fs(live / rel), "w", encoding="utf-8") as handle:
                    handle.write("cfg\n")
            os.chmod(fs(live / deep), 0o444)

            # The second run has to remove the first run's tree.
            for _ in range(2):
                rc, bundle, err = self._review(capsys, "--snapshot", snap)

                assert rc == 0, err
                root = Path(bundle["snapshot"]["review_root"])
                assert len(str(root / near)) > 260
                for rel in (near, deep):
                    with open(fs(root / rel), encoding="utf-8") as handle:
                        assert handle.read() == "cfg\n"
        finally:
            for base in (live / ".local-data", self.bundle_root):
                if os.path.exists(fs(base)):
                    for parent, _, files in os.walk(fs(base)):
                        for name in files:
                            os.chmod(os.path.join(parent, name), 0o666)
                    shutil.rmtree(fs(base))

    # -- argument handling -------------------------------------------------

    @pytest.mark.parametrize(
        "extra", [["main..HEAD"], ["--staged"], ["--working"], ["main"]]
    )
    def test_snapshot_with_a_range_or_mode_exits_2(self, git_repo, capsys, extra):
        self._commit_base(git_repo, {"a.txt": "base\n"})
        snap = self._make_snapshot(git_repo, {"a.txt": "snap\n"})

        rc, _, err = self._review(capsys, "--snapshot", snap, *extra)

        assert rc == 2
        assert "--snapshot" in err
        assert not self.bundle_root.exists()  # refused before anything was written

    def test_base_without_snapshot_exits_2(self, git_repo, capsys):
        self._commit_base(git_repo, {"a.txt": "base\n"})
        rc, _, err = self._review(capsys, "--base", "HEAD")
        assert rc == 2
        assert "--base requires --snapshot" in err

    def test_snapshot_without_a_value_exits_2(self, git_repo, capsys):
        rc, _, err = self._review(capsys, "--snapshot")
        assert rc == 2
        assert "--snapshot requires" in err

    def test_unresolvable_snapshot_fails_loudly(self, git_repo, capsys):
        self._commit_base(git_repo, {"a.txt": "base\n"})
        rc, _, err = self._review(capsys, "--snapshot", "no-such-commit")
        assert rc == 1
        assert "could not resolve snapshot" in err

    def test_root_commit_without_base_fails_loudly(self, git_repo, capsys):
        self._commit_base(git_repo, {"a.txt": "base\n"})
        rc, _, err = self._review(capsys, "--snapshot", "HEAD")
        assert rc == 1
        assert "has no parent commit" in err
