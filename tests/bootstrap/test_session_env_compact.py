"""Tests for bootstrap_lib/session_env_compact.py and its UserPromptSubmit wiring.

Claude Code joins every ``sessionstart-hook-N.sh`` in a session's session-env
directory into the set-up it runs before EACH Bash command. On Windows it
refuses every command once that set-up passes about 7.7 KB ("the set-up that
it runs before each command takes up nearly all that the shell on Windows
accepts"). A hook that appends to its ``$CLAUDE_ENV_FILE`` on every
SessionStart (each startup, resume, compact or clear) grows its file without
bound; observed 2026-12-03 with the openai-codex plugin, whose block appeared
16 times in one long session.

The compactor bounds that growth: for a file made only of plain literal
assignments, it keeps the last assignment of each name.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from bootstrap_lib import session_env_compact as sec

REPO_ROOT = Path(__file__).resolve().parents[2]
DISPLAY_HOOK = (
    REPO_ROOT / "plugins" / "bootstrap" / "hooks" / "userpromptsubmit" / "bootstrap-display.sh"
)

SID = "abbfca56-1b1b-4db9-8648-d9e6ae97f1b2"

CODEX_BLOCK = (
    f"export CODEX_COMPANION_SESSION_ID='{SID}'\n"
    "export CODEX_COMPANION_TRANSCRIPT_PATH='C:\\Users\\u\\.claude\\projects\\p\\t.jsonl'\n"
    "export CLAUDE_PLUGIN_DATA='C:/Users/u/.claude/plugins/data/codex-openai-codex'\n"
)


def _bootstrap_block(version: str) -> str:
    return (
        "export BOOTSTRAP_PYTHON=C:/Users/u/.local/share/python-standalone/python/python.exe\n"
        "export BOOTSTRAP_PROJECT_PYTHON=D:/proj/.venv/Scripts/python.exe\n"
        f"export BOOTSTRAP_ROOT='C:\\Users\\u\\.claude\\plugins\\cache\\plugins-kit\\bootstrap\\{version}'\n"
        f"export GIT_KIT_ROOT='C:\\Users\\u\\.claude\\plugins\\cache\\plugins-kit\\git-kit\\{version}'\n"
    )


def _find_bash() -> str | None:
    candidates = []
    if os.name == "nt":
        candidates.extend([
            r"C:\Program Files\Git\usr\bin\bash.exe",
            r"C:\Program Files\Git\bin\bash.exe",
        ])
    found = shutil.which("bash")
    if found:
        candidates.append(found)
    for c in candidates:
        if c and Path(c).exists() and "WindowsApps" not in c and "System32" not in c:
            return c
    return None


BASH = _find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="bash not available on this platform")


def _sourced_env(files: list[Path]) -> dict[str, str]:
    """The exported environment after sourcing ``files`` in order, as Claude Code does."""
    script = "".join(f". '{f.as_posix()}'\n" for f in files) + "env -0\n"
    out = subprocess.run(
        [BASH, "--noprofile", "--norc", "-c", script],
        capture_output=True, check=True, env={"PATH": os.environ.get("PATH", "")},
    ).stdout.decode("utf-8")
    env = {}
    for item in out.split("\0"):
        if "=" in item:
            k, v = item.split("=", 1)
            env[k] = v
    for noise in ("PWD", "SHLVL", "_", "OLDPWD"):
        env.pop(noise, None)
    return env


class TestCompactText:
    def test_repeated_block_collapses_to_one(self) -> None:
        assert sec.compact_text(CODEX_BLOCK * 16) == CODEX_BLOCK

    def test_last_value_of_a_name_wins(self) -> None:
        text = _bootstrap_block("0.175.0") + _bootstrap_block("0.178.0")
        assert sec.compact_text(text) == _bootstrap_block("0.178.0")

    def test_already_compact_text_is_unchanged(self) -> None:
        assert sec.compact_text(CODEX_BLOCK) is None

    def test_a_reference_to_another_variable_leaves_the_file_alone(self) -> None:
        text = "export A=1\nexport B=\"$A/x\"\nexport A=1\n"
        assert sec.compact_text(text) is None

    def test_a_command_leaves_the_file_alone(self) -> None:
        text = "export A=1\nsource ~/.something\nexport A=1\n"
        assert sec.compact_text(text) is None

    def test_mixed_export_and_plain_assignment_leaves_the_file_alone(self) -> None:
        # `export A=1; A=2` leaves A exported; keeping only `A=2` would not.
        assert sec.compact_text("export A=1\nA=2\nexport A=1\n") is None

    def test_comments_and_blank_lines_are_dropped_only_when_compacting(self) -> None:
        text = "# set by a hook\nexport A=1\n\nexport A=2\n"
        assert sec.compact_text(text) == "export A=2\n"


class TestCompactDir:
    def test_only_sessionstart_and_setup_files_are_touched(self, tmp_path: Path) -> None:
        for name in ("sessionstart-hook-2.sh", "setup-hook-0.sh", "cwdchanged-hook-0.sh", "notes.sh"):
            (tmp_path / name).write_text(CODEX_BLOCK * 3, encoding="utf-8")
        changed = sec.compact_dir(tmp_path)
        assert sorted(changed) == ["sessionstart-hook-2.sh", "setup-hook-0.sh"]
        assert (tmp_path / "cwdchanged-hook-0.sh").read_text(encoding="utf-8") == CODEX_BLOCK * 3
        assert (tmp_path / "notes.sh").read_text(encoding="utf-8") == CODEX_BLOCK * 3

    def test_size_stays_bounded_over_many_sessionstarts(self, tmp_path: Path) -> None:
        """Each SessionStart appends a codex block and rewrites bootstrap's block
        (sometimes with new plugin versions); a prompt then runs the compactor."""
        codex = tmp_path / "sessionstart-hook-2.sh"
        boot = tmp_path / "sessionstart-hook-3.sh"
        sizes = []
        for n in range(40):
            with codex.open("a", encoding="utf-8", newline="\n") as f:
                f.write(CODEX_BLOCK)
            boot.write_text(_bootstrap_block(f"0.{170 + n // 10}.0"), encoding="utf-8")
            sec.compact_dir(tmp_path)
            sizes.append(sum(p.stat().st_size for p in tmp_path.iterdir()))
        assert max(sizes) == sizes[0]
        names = [line.split("=", 1)[0] for line in codex.read_text(encoding="utf-8").splitlines()]
        assert len(names) == len(set(names)) == 3

    def test_no_temporary_file_is_left_behind(self, tmp_path: Path) -> None:
        (tmp_path / "sessionstart-hook-2.sh").write_text(CODEX_BLOCK * 4, encoding="utf-8")
        sec.compact_dir(tmp_path)
        assert [p.name for p in tmp_path.iterdir()] == ["sessionstart-hook-2.sh"]

    def test_missing_directory_is_not_an_error(self, tmp_path: Path) -> None:
        assert sec.compact_dir(tmp_path / "absent") == []

    @needs_bash
    def test_sourced_environment_is_identical_after_compaction(self, tmp_path: Path) -> None:
        codex = tmp_path / "sessionstart-hook-2.sh"
        boot = tmp_path / "sessionstart-hook-3.sh"
        codex.write_text(CODEX_BLOCK * 16, encoding="utf-8")
        boot.write_text(_bootstrap_block("0.177.0") + _bootstrap_block("0.178.0"), encoding="utf-8")
        before = _sourced_env([codex, boot])
        sec.compact_dir(tmp_path)
        after = _sourced_env([codex, boot])
        assert after == before
        assert after["BOOTSTRAP_PYTHON"].endswith("/python-standalone/python/python.exe")
        assert after["BOOTSTRAP_PROJECT_PYTHON"] == "D:/proj/.venv/Scripts/python.exe"
        assert after["BOOTSTRAP_ROOT"].endswith("\\bootstrap\\0.178.0")


@needs_bash
class TestUserPromptSubmitWiring:
    """bootstrap-display.sh compacts THIS session's env directory on each prompt.

    The hook runs from a scaffolded plugin root holding only the hook, the
    marketplace-name helper and the compactor: with no harvest.py and no
    session-bootstrap.sh beside it, the hook cannot start a real pass. HOME is
    the real one so the hook finds bootstrap's standalone interpreter; every
    path it writes (data root, config dir) is under tmp_path.
    """

    def _run_hook(self, tmp_path: Path, config_dir: Path, sid: str = SID) -> None:
        plugin_root = tmp_path / "mkt" / "bootstrap" / "0.0.0"
        ups_dir = plugin_root / "hooks" / "userpromptsubmit"
        ups_dir.mkdir(parents=True)
        (plugin_root / "bootstrap_lib").mkdir()
        hook = ups_dir / "bootstrap-display.sh"
        shutil.copyfile(DISPLAY_HOOK, hook)
        shutil.copyfile(DISPLAY_HOOK.parent.parent / "marketplace-name.sh",
                        plugin_root / "hooks" / "marketplace-name.sh")
        shutil.copyfile(Path(sec.__file__), plugin_root / "bootstrap_lib" / "session_env_compact.py")
        env = dict(os.environ)
        env.update({
            "CLAUDE_CONFIG_DIR": str(config_dir),
            "CLAUDE_BOOTSTRAP_DATA_ROOT": str(tmp_path / "data"),
        })
        for var in ("BOOTSTRAP_NO_PASS", "CLAUDE_PLUGIN_TEST"):
            env.pop(var, None)
        payload = json.dumps({"session_id": sid, "hook_event_name": "UserPromptSubmit", "prompt": "hi"})
        subprocess.run([BASH, str(hook)], input=payload.encode(), env=env,
                       capture_output=True, timeout=60, check=True)

    def _wait_until(self, predicate, timeout: float = 60.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.1)
        return predicate()

    def test_prompt_compacts_this_sessions_files(self, tmp_path: Path) -> None:
        config_dir = tmp_path / "config"
        env_dir = config_dir / "session-env" / SID
        env_dir.mkdir(parents=True)
        target = env_dir / "sessionstart-hook-2.sh"
        target.write_text(CODEX_BLOCK * 16, encoding="utf-8")
        self._run_hook(tmp_path, config_dir)
        assert self._wait_until(lambda: target.read_text(encoding="utf-8") == CODEX_BLOCK)

    def test_other_sessions_are_left_alone(self, tmp_path: Path) -> None:
        config_dir = tmp_path / "config"
        mine = config_dir / "session-env" / SID / "sessionstart-hook-2.sh"
        other = config_dir / "session-env" / "other-session" / "sessionstart-hook-2.sh"
        for f in (mine, other):
            f.parent.mkdir(parents=True)
            f.write_text(CODEX_BLOCK * 5, encoding="utf-8")
        self._run_hook(tmp_path, config_dir)
        assert self._wait_until(lambda: mine.read_text(encoding="utf-8") == CODEX_BLOCK)
        assert other.read_text(encoding="utf-8") == CODEX_BLOCK * 5
