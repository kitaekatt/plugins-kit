"""exclude_paths: a config key that keeps matching files out of every audit.

`exclude_paths:` is a top-level key in a skills-kit config layer
(<project>/.claude/skills-kit/config.yaml, or the user layer). Its value is a
list of project-root-relative glob strings. A matching file is no subject in
any lane and no link in a read-reach chain. Run:
uv run --extra dev pytest tests/skills-kit/test_exclude_paths.py -q
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGIN = REPO_ROOT / "plugins" / "skills-kit"
SCRIPTS = PLUGIN / "skills" / "md-domain" / "scripts"
RESOLVE_SCRIPT = PLUGIN / "scripts" / "resolve_standards.py"

if str(PLUGIN) not in sys.path:
    sys.path.insert(0, str(PLUGIN))
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from skills_kit_lib import path_exclude  # noqa: E402
from skills_kit_lib.standards_resolve import StandardsConfigError, resolve  # noqa: E402

_spec = importlib.util.spec_from_file_location("discover_all_exclude_test", SCRIPTS / "discover_all.py")
discover_all = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(discover_all)

import read_reach  # noqa: E402


def _write(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _config(root: Path, data) -> None:
    _write(root / ".claude" / "skills-kit" / "config.yaml", yaml.safe_dump(data))


SKILL_MD = """---
name: alpha
description: Use when testing exclude_paths. Do NOT use for anything else.
skill-type: technique-skill
---

# alpha
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A git project with a kept and an excluded subject for each lane."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    root = tmp_path / "proj"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    _write(root / "CLAUDE.md", "# root\n\n- [Keep](notes/keep.md). Must read.\n"
                               "- [Secret](Docs/Secret/a.md). Must read.\n")
    _write(root / "notes" / "keep.md", "# keep\n")
    _write(root / "Docs" / "Secret" / "a.md", "# a\n\nThen [b](deep/b.md).\n")
    _write(root / "Docs" / "Secret" / "deep" / "b.md", "# b\n")
    _write(root / "Docs" / "Secret" / "CLAUDE.md", "# secret claude\n")
    _write(root / ".claude" / "skills" / "alpha" / "SKILL.md", SKILL_MD)
    _write(root / "Docs" / "Secret" / "skills" / "beta" / "SKILL.md", SKILL_MD.replace("alpha", "beta"))
    return root


def _build(root, **kwargs):
    kwargs.setdefault("user_dir", root.parent / "user-skills")
    kwargs.setdefault("plugins_dir", root.parent / "plugins")
    kwargs.setdefault("config_dir", root.parent / "harness")
    kwargs.setdefault("venv_python_override", sys.executable)
    kwargs.setdefault("project_docs", "all")
    return discover_all.build(root, **kwargs)


def _all_subjects(result) -> set[str]:
    return {
        Path(f["path"]).resolve().relative_to(Path(result["projectRoot"])).as_posix()
        for lane in result["lanes"].values()
        for f in lane["files"]
        if "path" in f
    }


class TestMatcher:
    @pytest.mark.parametrize("pattern, rel, hit", [
        ("Docs/ClaudeDocumentation/**", "Docs/ClaudeDocumentation/a.md", True),
        ("Docs/ClaudeDocumentation/**", "Docs/ClaudeDocumentation/x/y/z.md", True),
        ("Docs/ClaudeDocumentation/**", "Docs/Other/a.md", False),
        ("Docs/ClaudeDocumentation", "Docs/ClaudeDocumentation/x/y.md", True),
        ("**/drafts/*.md", "drafts/a.md", True),
        ("**/drafts/*.md", "a/b/drafts/a.md", True),
        ("**/drafts/*.md", "a/b/drafts/sub/a.md", False),
        ("docs/*.md", "docs/sub/a.md", False),
        ("docs/?.md", "docs/a.md", True),
        ("docs/a.md", "Docs/a.md", False),
    ])
    def test_glob_semantics(self, tmp_path, pattern, rel, hit):
        excluder = path_exclude.PathExcluder([pattern], tmp_path)
        assert excluder.excluded(tmp_path / rel) is hit

    def test_a_path_outside_the_root_is_never_excluded(self, tmp_path):
        excluder = path_exclude.PathExcluder(["**"], tmp_path / "proj")
        assert not excluder.excluded(tmp_path / "elsewhere" / "a.md")


class TestResolve:
    def test_a_project_layer_list_resolves(self, project):
        _config(project, {"exclude_paths": ["Docs/Secret/**"]})
        assert resolve(project).exclude_paths == ["Docs/Secret/**"]

    def test_layers_union_in_order(self, project, tmp_path):
        _write(tmp_path / "config" / "skills-kit" / "config.yaml",
               yaml.safe_dump({"exclude_paths": ["user/**", "shared/**"]}))
        _config(project, {"exclude_paths": ["shared/**", "proj/**"]})
        assert resolve(project).exclude_paths == ["user/**", "shared/**", "proj/**"]

    @pytest.mark.parametrize("value", ["Docs/**", {"a": 1}, ["ok/**", 3], [""], ["/abs/**"]])
    def test_a_malformed_value_raises_naming_the_file(self, project, value):
        _config(project, {"exclude_paths": value})
        with pytest.raises(StandardsConfigError, match="exclude_paths"):
            resolve(project)

    def test_resolve_standards_prints_the_list_and_exits_1_on_a_bad_one(self, project, tmp_path):
        env = {
            **os.environ,
            "CLAUDE_CONFIG_DIR": str(tmp_path / "config"),
            "LLM_KIT_MODEL_OVERRIDES_FILE": str(tmp_path / "config" / "model-overrides.yaml"),
            "PYTHONPATH": str(REPO_ROOT / "plugins" / "bootstrap"),
            "_BOOTSTRAP_GUARD_SKIP_REEXEC": "1",
        }
        cmd = [sys.executable, str(RESOLVE_SCRIPT), "--project-root", str(project)]
        _config(project, {"exclude_paths": ["Docs/Secret/**"]})
        ok = subprocess.run(cmd, capture_output=True, text=True, env=env)
        assert ok.returncode == 0, ok.stderr
        assert json.loads(ok.stdout)["exclude_paths"] == ["Docs/Secret/**"]
        _config(project, {"exclude_paths": [1]})
        bad = subprocess.run(cmd, capture_output=True, text=True, env=env)
        assert bad.returncode == 1
        assert "exclude_paths" in bad.stderr


class TestDiscoverAll:
    def test_without_the_key_the_secret_files_are_subjects(self, project):
        subjects = _all_subjects(_build(project))
        assert {"Docs/Secret/a.md", "Docs/Secret/CLAUDE.md"} <= subjects

    def test_excluded_files_are_no_subject_and_are_reported(self, project):
        _config(project, {"exclude_paths": ["Docs/Secret/**"]})
        result = _build(project)
        subjects = _all_subjects(result)
        assert not any(s.startswith("Docs/Secret/") for s in subjects)
        assert {"CLAUDE.md", "notes/keep.md", ".claude/skills/alpha/SKILL.md"} <= subjects
        excluded = sorted(r["path"] for r in result["skipped"] if r["reason"] == "config-exclude")
        assert excluded == [
            "Docs/Secret/CLAUDE.md",
            "Docs/Secret/a.md",
            "Docs/Secret/deep/b.md",
            "Docs/Secret/skills/beta/SKILL.md",
        ]
        assert result["counts"]["configExcluded"] == 4

    def test_reach_is_not_followed_through_an_excluded_doc(self, project):
        # Only a.md is excluded; b.md is reached only through a.md.
        _config(project, {"exclude_paths": ["Docs/Secret/a.md"]})
        result = _build(project)
        assert "Docs/Secret/deep/b.md" in result["readReach"]["unread"]


class TestReadReach:
    def test_classify_drops_excluded_docs_and_seeds(self, tmp_path):
        seed = _write(tmp_path / "CLAUDE.md", "[a](x/a.md)\n")
        a = _write(tmp_path / "x" / "a.md", "[b](b.md)\n")
        b = _write(tmp_path / "x" / "b.md", "# b\n")
        excluder = path_exclude.PathExcluder(["x/a.md"], tmp_path)
        groups, seeds = read_reach.classify([a, b], [seed], tmp_path, exclude=excluder)
        assert groups == {str(b): read_reach.UNREAD}
        assert seeds == 1
        excluder = path_exclude.PathExcluder(["CLAUDE.md"], tmp_path)
        groups, seeds = read_reach.classify([a, b], [seed], tmp_path, exclude=excluder)
        assert groups == {str(a): read_reach.UNREAD, str(b): read_reach.UNREAD}
        assert seeds == 0


class TestPerLaneScripts:
    def _run(self, script: str, project: Path, tmp_path: Path, *args) -> list[dict]:
        env = {
            **os.environ,
            "CLAUDE_CONFIG_DIR": str(tmp_path / "config"),
            "_BOOTSTRAP_GUARD_SKIP_REEXEC": "1",
        }
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / script), "--json", *args],
            capture_output=True, text=True, env=env, cwd=str(project),
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)

    def test_discover_skill(self, project, tmp_path):
        _config(project, {"exclude_paths": ["Docs/Secret/**"]})
        out = self._run("discover_skill.py", project, tmp_path, "--cwd", str(project))
        paths = [Path(r["path"]).name for r in out if "path" in r]
        assert paths == ["SKILL.md"]
        assert {"skipped_file": "Docs/Secret/skills/beta/SKILL.md", "reason": "config-exclude"} in out

    def test_discover_claude_md(self, project, tmp_path):
        _config(project, {"exclude_paths": ["Docs/Secret/**"]})
        out = self._run("discover_claude_md.py", project, tmp_path, "--cwd", str(project))
        rels = {Path(r["path"]).relative_to(project).as_posix() for r in out if "path" in r}
        assert "Docs/Secret/CLAUDE.md" not in rels
        assert "CLAUDE.md" in rels
        assert {"skipped_file": "Docs/Secret/CLAUDE.md", "reason": "config-exclude"} in out

    def test_discover_project_doc(self, project, tmp_path):
        _config(project, {"exclude_paths": ["Docs/Secret/a.md"]})
        out = self._run("discover_project_doc.py", project, tmp_path, "--root", str(project),
                        "--skip-plugin-cache", "--project-docs", "all")
        rels = {Path(r["path"]).relative_to(project).as_posix(): r for r in out if "path" in r}
        assert "Docs/Secret/a.md" not in rels
        assert rels["Docs/Secret/deep/b.md"]["readReach"] == read_reach.UNREAD
        assert {"skipped_file": "Docs/Secret/a.md", "reason": "config-exclude"} in out

    def test_a_malformed_value_fails_the_script(self, project, tmp_path):
        _config(project, {"exclude_paths": "Docs/**"})
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(tmp_path / "config"),
               "_BOOTSTRAP_GUARD_SKIP_REEXEC": "1"}
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "discover_skill.py"), "--json", "--cwd", str(project)],
            capture_output=True, text=True, env=env,
        )
        assert proc.returncode == 1
        assert "exclude_paths" in proc.stderr
