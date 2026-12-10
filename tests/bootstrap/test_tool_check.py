"""Tests for bootstrap lib/tool_check.py."""

import os
import shlex
import stat
import sys
import time
from unittest.mock import patch

import pytest

import bootstrap_lib.subprocess_run as subprocess_run
import bootstrap_lib.tool_check as tool_check
from bootstrap_lib.tool_check import check_tool, run_install


@pytest.fixture
def path_tool(tmp_path, monkeypatch):
    """Put a real executable named ``fake_path_tool`` on PATH and return its name.

    A system interpreter name such as python3 is not on every host's PATH
    (Windows ships only a Store stub), so tests of PATH resolution supply
    their own tool.
    """
    bin_dir = tmp_path / "pathbin"
    bin_dir.mkdir()
    if sys.platform == "win32":
        (bin_dir / "fake_path_tool.cmd").write_text("@echo off\r\n", encoding="ascii")
    else:
        tool = bin_dir / "fake_path_tool"
        tool.write_text("#!/bin/sh\nexit 0\n", encoding="ascii")
        tool.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    return "fake_path_tool"


class TestCheckTool:
    def test_installed_tool_passes(self, path_tool):
        result = check_tool(path_tool)
        assert result.passed is True
        assert result.subject == path_tool
        assert "found at" in result.message

    def test_missing_tool_fails(self):
        result = check_tool("nonexistent_xyz_tool_abc")
        assert result.passed is False
        assert result.subject == "nonexistent_xyz_tool_abc"
        assert result.install_cmd is None

    def test_missing_tool_includes_install_cmd(self):
        install_cmds = {"macos": "brew install fake", "ubuntu": "apt install fake"}
        result = check_tool("nonexistent_xyz", install_cmds=install_cmds, current_os="macos")
        assert result.passed is False
        assert result.install_cmd == "brew install fake"

    def test_missing_tool_no_install_for_unknown_os(self):
        install_cmds = {"macos": "brew install fake"}
        result = check_tool("nonexistent_xyz", install_cmds=install_cmds, current_os="freebsd")
        assert result.passed is False
        assert result.install_cmd is None


class TestInstallPath:
    """Tests for the install_path parameter of check_tool."""

    def test_found_in_install_path(self, tmp_path):
        """Tool binary found in install_path passes."""
        tool_name = "mytool"
        tool_file = tmp_path / tool_name
        tool_file.write_text("#!/bin/sh\necho hi")
        tool_file.chmod(tool_file.stat().st_mode | stat.S_IEXEC)

        result = check_tool(tool_name, install_path=str(tmp_path))
        assert result.passed is True
        assert str(tmp_path) in result.message

    def test_found_exe_in_install_path(self, tmp_path):
        """On Windows/MSYSTEM, tool.exe found in install_path passes."""
        tool_name = "mytool"
        exe_file = tmp_path / (tool_name + ".exe")
        exe_file.write_text("fake exe")

        # This test relies on the platform check in check_tool;
        # on non-Windows the .exe candidate is skipped, so place the bare name too
        bare_file = tmp_path / tool_name
        bare_file.write_text("fake binary")

        result = check_tool(tool_name, install_path=str(tmp_path))
        assert result.passed is True

    def test_install_path_missing_dir(self, tmp_path):
        """install_path pointing to nonexistent dir falls through to which."""
        result = check_tool("nonexistent_xyz_tool", install_path=str(tmp_path / "nope"))
        assert result.passed is False

    def test_install_path_empty_dir(self, tmp_path):
        """install_path exists but tool binary not in it falls through."""
        result = check_tool("nonexistent_xyz_tool", install_path=str(tmp_path))
        assert result.passed is False

    def test_install_path_with_tilde(self, tmp_path, monkeypatch):
        """Tilde in install_path is expanded."""
        tool_name = "tildetool"
        tool_file = tmp_path / tool_name
        tool_file.write_text("#!/bin/sh\necho hi")
        tool_file.chmod(tool_file.stat().st_mode | stat.S_IEXEC)

        monkeypatch.setenv("HOME", str(tmp_path))
        # Also set USERPROFILE for Windows expanduser
        monkeypatch.setenv("USERPROFILE", str(tmp_path))

        result = check_tool(tool_name, install_path="~")
        assert result.passed is True

    def test_which_fallback_when_install_path_misses(self, path_tool):
        """Even with install_path set, falls back to which for system tools."""
        result = check_tool(path_tool, install_path="/nonexistent/path")
        assert result.passed is True
        assert "found at" in result.message


class TestInstallPathList:
    """installPath may be a list of candidate directories; first hit wins."""

    def test_first_candidate_hits(self, tmp_path):
        d1 = tmp_path / "a"
        d1.mkdir()
        tool = d1 / "mytool"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
        result = check_tool("mytool", install_path=[str(d1), str(tmp_path / "b")])
        assert result.passed is True
        assert str(d1) in result.message

    def test_second_candidate_hits(self, tmp_path):
        d1 = tmp_path / "a"
        d1.mkdir()
        d2 = tmp_path / "b"
        d2.mkdir()
        tool = d2 / "mytool"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
        result = check_tool("mytool", install_path=[str(d1), str(d2)])
        assert result.passed is True
        assert str(d2) in result.message

    def test_no_candidate_hits_falls_through(self, tmp_path):
        result = check_tool(
            "nonexistent_xyz_tool",
            install_path=[str(tmp_path / "a"), str(tmp_path / "b")],
        )
        assert result.passed is False

    def test_env_var_expansion(self, tmp_path, monkeypatch):
        d = tmp_path / "progs"
        d.mkdir()
        tool = d / "mytool"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
        monkeypatch.setenv("MYPROGS", str(d))
        result = check_tool("mytool", install_path="$MYPROGS")
        assert result.passed is True


class TestCheckCommand:
    """A `check` command resolves a tool when its exit code is 0."""

    def test_check_cmd_pass(self):
        result = check_tool("whatever_name", check_cmd="exit 0")
        assert result.passed is True
        assert result.on_path is True  # no concrete dir to link

    def test_check_cmd_fail_falls_through_to_which(self):
        # check fails, name not on PATH -> overall fail
        result = check_tool("nonexistent_xyz_tool", check_cmd="exit 1")
        assert result.passed is False

    def test_install_path_takes_priority_over_check(self, tmp_path):
        tool = tmp_path / "mytool"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
        # install_path hits first; check_cmd (would fail) never runs
        result = check_tool("mytool", install_path=str(tmp_path), check_cmd="exit 1")
        assert result.passed is True


class TestOnPath:
    """on_path reports whether the resolved tool is reachable by bare name."""

    def test_which_resolution_is_on_path(self, path_tool):
        result = check_tool(path_tool)
        assert result.passed is True
        assert result.on_path is True

    def test_install_path_off_path_reports_false(self, tmp_path, monkeypatch):
        # A tool found only via install_path in a dir NOT on PATH -> on_path False
        monkeypatch.setenv("PATH", os.pathsep.join(["/usr/bin", "/bin"]))
        tool = tmp_path / "offpathtool"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
        result = check_tool("offpathtool", install_path=str(tmp_path))
        assert result.passed is True
        assert result.on_path is False

    def test_install_path_on_path_reports_true(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PATH", str(tmp_path))
        tool = tmp_path / "onpathtool"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
        result = check_tool("onpathtool", install_path=str(tmp_path))
        assert result.passed is True
        assert result.on_path is True

    def test_case_differing_path_entry_uses_shared_normalizer(self, monkeypatch):
        monkeypatch.setattr(
            tool_check, "normalize_path_for_compare", lambda path: path.casefold(),
            raising=False,
        )
        monkeypatch.setenv("PATH", "/Opt/Tool")

        assert tool_check._dir_on_path("/opt/tool") is True


class TestRunInstall:
    def test_interrupted_install_cleans_up_and_propagates_interrupt(self):
        with (
            patch.object(subprocess_run.subprocess, "Popen") as popen,
            patch.object(subprocess_run, "kill_process_tree") as cleanup,
        ):
            proc = popen.return_value
            proc.wait.side_effect = KeyboardInterrupt
            with pytest.raises(KeyboardInterrupt):
                run_install("echo installer")
        cleanup.assert_called_once_with(proc)

    @pytest.mark.skipif(sys.platform == "win32", reason="requires POSIX process groups")
    def test_timeout_stops_the_installer_child(self, tmp_path):
        import fcntl

        marker = tmp_path / "child-pid"
        lock_path = tmp_path / "child-lock"
        script = """\
import fcntl
import os
import sys
import time
from pathlib import Path

with open(sys.argv[1], "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    Path(sys.argv[2]).write_text(str(os.getpid()))
    time.sleep(20)
"""
        argv = [sys.executable, "-c", script, str(lock_path), str(marker)]
        command = f"{shlex.join(argv)} & wait"

        ok, output = run_install(command, timeout=1)
        pid = int(marker.read_text())
        try:
            assert not ok
            assert "timed out after 1s" in output
            deadline = time.monotonic() + 1
            with lock_path.open("r+") as lock:
                while True:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            pytest.fail("installer child still holds its file lock")
                        time.sleep(0.01)
        finally:
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass

    def test_run_install_closes_stdin_and_bounds_timeout(self, monkeypatch):
        seen = {}

        def fake_run(argv, **kwargs):
            seen["argv"] = argv
            seen.update(kwargs)
            return 0, "stdout", "stderr"

        monkeypatch.setattr(tool_check, "run_captured", fake_run, raising=False)

        ok, output = run_install("echo ok", timeout=47)

        assert ok is True
        assert output == "stdoutstderr"
        assert seen["stdin_devnull"] is True
        assert seen["timeout"] == 47

    def test_success(self):
        ok, output = run_install("echo ok")
        assert ok is True

    def test_failure(self):
        ok, output = run_install("false")
        assert ok is False

    def test_output_captured(self):
        ok, output = run_install("echo hello")
        assert ok is True
        assert "hello" in output


class TestResolveBashWindows:
    """resolve_bash() on Windows never returns WSL's launcher.

    Driven through _windows_bash() with every environment input injected, so
    these run on any OS.
    """

    WINDIR = r"C:\Windows"
    GIT_USR = r"C:\Program Files\Git\usr\bin"
    GIT_WRAPPER = r"C:\Program Files\Git\bin\bash.exe"
    WSL = r"C:\Windows\System32\bash.exe"

    @staticmethod
    def _which_in(present):
        """A which(name, path=...) that finds bash.exe in the listed dirs."""
        import ntpath

        def which(name, path=None):
            for d in (path or "").split(";"):
                if d in present:
                    return ntpath.join(d, "bash.exe")
            return None
        return which

    def _resolve(self, found, path_env, git_exe=None, present=(), files=()):
        return tool_check._windows_bash(
            found, path_env, self.WINDIR, git_exe,
            which=self._which_in(present), isfile=lambda p: p in files)

    def test_a_git_bash_found_first_is_kept(self):
        found = self.GIT_USR + r"\bash.exe"
        assert self._resolve(found, "") == found

    def test_system32_first_falls_through_to_git_bash_on_path(self):
        path_env = r"C:\Windows\System32;" + self.GIT_USR
        assert self._resolve(self.WSL, path_env, present=(self.GIT_USR,)) \
            == self.GIT_USR + r"\bash.exe"

    def test_windows_dir_compares_without_case(self):
        wsl_upper = r"C:\WINDOWS\system32\bash.exe"
        path_env = r"C:\WINDOWS\system32;" + self.GIT_USR
        assert self._resolve(wsl_upper, path_env, present=(self.GIT_USR,)) \
            == self.GIT_USR + r"\bash.exe"

    def test_windowsapps_alias_is_skipped(self):
        alias = r"C:\Users\dev\AppData\Local\Microsoft\WindowsApps\bash.exe"
        assert self._resolve(alias, r"C:\Users\dev\AppData\Local\Microsoft\WindowsApps") is None

    def test_powershell_path_uses_the_git_wrapper_beside_git(self):
        # PowerShell's PATH has Git\cmd, not Git\usr\bin: the only bash on it is WSL's.
        path_env = r"C:\Windows\System32;C:\Program Files\Git\cmd"
        got = self._resolve(self.WSL, path_env,
                            git_exe=r"C:\Program Files\Git\cmd\git.exe",
                            files=(self.GIT_WRAPPER,))
        assert got == self.GIT_WRAPPER

    def test_mingw64_git_also_finds_the_wrapper(self):
        got = self._resolve(None, "",
                            git_exe=r"C:\Program Files\Git\mingw64\bin\git.exe",
                            files=(self.GIT_WRAPPER,))
        assert got == self.GIT_WRAPPER

    def test_only_wsl_available_resolves_to_none(self):
        assert self._resolve(self.WSL, r"C:\Windows\System32") is None


class TestCheckCommandFailureDetail:
    def test_failed_check_message_carries_stderr_tail(self):
        result = check_tool("nonexistent_xyz_tool_abc",
                            check_cmd="echo 'boom-distinct line' >&2; exit 1")
        assert not result.passed
        assert result.message.startswith("check command failed")
        assert "boom-distinct line" in result.message

    def test_failed_check_without_output_keeps_plain_message(self):
        result = check_tool("nonexistent_xyz_tool_abc", check_cmd="exit 1")
        assert result.message == "check command failed"
