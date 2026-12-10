"""Verify launchd integration using a disposable home and a fake controller."""

import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

import worktree_schedule as ws
from worktree_pool import _file_lock


@pytest.fixture
def scheduler(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "_launch_agents", lambda: tmp_path / "LaunchAgents")
    monkeypatch.setattr(ws, "_launch_domain", lambda: "gui/501")
    monkeypatch.setattr(ws, "_is_macos", lambda: True)
    monkeypatch.setattr(ws, "home_config", lambda: tmp_path / "claude")
    monkeypatch.setattr(ws, "plugin_venv_python", lambda _: Path(sys.executable))
    repo = tmp_path / "working copy"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    url = "https://example.com/user/application.git"
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", url], check=True)
    fixture = Mock(url=url, state=tmp_path / "state" / "application")
    fixture.source.return_value = repo.resolve()

    jobs = set()
    calls = []

    def launchctl(*args):
        calls.append(args)
        operation = args[0]
        if operation == "print":
            if args[1] not in jobs:
                return subprocess.CompletedProcess(args, 113, "", "Could not find service")
        elif operation == "bootstrap":
            manifest = plistlib.loads(Path(args[2]).read_bytes())
            jobs.add(f"{args[1]}/{manifest['Label']}")
        elif operation == "bootout":
            jobs.remove(args[1])
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(ws, "_launchctl", launchctl)
    return fixture, jobs, calls


def test_install_status_and_remove(scheduler):
    repo, jobs, calls = scheduler
    empty = ws.schedule(repo, "status")
    assert empty["installed"] is False and empty["loaded"] is False
    assert not Path(empty["path"]).parent.exists()
    repo.initialize.assert_not_called()

    job = ws.schedule(repo, "install")
    assert job["installed"] is True and job["loaded"] is True
    assert job["interval_seconds"] == 900
    manifest = plistlib.loads(Path(job["path"]).read_bytes())
    assert manifest["WorkingDirectory"] == str(repo.source())
    assert manifest["RunAtLoad"] is True
    assert manifest["StartCalendarInterval"] == [{"Minute": minute} for minute in (0, 15, 30, 45)]
    assert manifest["StandardOutPath"] == str(repo.state.resolve() / "maintenance.out.log")
    assert ws.schedule(repo, "status")["label"] == job["label"]
    assert ws.schedule(repo, "install")["loaded"] is True
    assert sum(call[0] == "bootstrap" for call in calls) == 1

    removed = ws.schedule(repo, "remove")
    assert removed["installed"] is False and removed["loaded"] is False
    assert not Path(job["path"]).exists() and not jobs


def test_namespace_collision_and_unmanaged_manifest(scheduler):
    repo, _, calls = scheduler
    first = ws.schedule(repo, "status")
    other = Mock(url="https://example.com/other/application.git", state=repo.state)
    assert ws.schedule(other, "status")["label"] != first["label"]
    other.initialize.side_effect = ValueError("namespace collision")
    with pytest.raises(ValueError, match="namespace collision"):
        ws.schedule(other, "install")

    path = Path(first["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps({"Label": first["label"], "ProgramArguments": ["/bin/true"]}))
    with pytest.raises(ValueError, match="managed LaunchAgent"):
        ws.schedule(repo, "remove")
    assert path.exists()
    assert all(call[0] == "print" for call in calls)


def test_dispatcher_reads_current_user_install_each_tick(scheduler, tmp_path):
    repo, _, _ = scheduler
    job = ws.schedule(repo, "install")
    manifest = plistlib.loads(Path(job["path"]).read_bytes())
    argv = manifest["ProgramArguments"]
    registry = Path(argv[3])
    registry.parent.mkdir(parents=True)
    receipt = tmp_path / "receipt"
    for version in ("first", "second"):
        plugin = tmp_path / version
        (plugin / "scripts").mkdir(parents=True)
        (plugin / "scripts" / "worktrees.py").write_text(
            "from pathlib import Path\nimport sys\n"
            f"Path({str(receipt)!r}).write_text({version!r} + ' ' + repr(sys.argv[1:]), encoding='utf-8')\n",
            encoding="utf-8",
        )
        registry.write_text(json.dumps({"plugins": {"git-kit@plugins-kit": [
            {"scope": "project", "installPath": str(tmp_path / "foreign")},
            {"scope": "user", "installPath": str(plugin)},
        ]}}), encoding="utf-8")
        environment = {**os.environ, **manifest["EnvironmentVariables"]}
        subprocess.run(argv, check=True, cwd=manifest["WorkingDirectory"], env=environment)
        assert receipt.read_text(encoding="utf-8") == f"{version} {['maintenance', '--repo', str(repo.source())]}"

    subprocess.run(["git", "-C", str(repo.source()), "remote", "set-url", "origin", "https://example.com/replaced.git"], check=True)
    failure = subprocess.run(argv, cwd=manifest["WorkingDirectory"], env=environment, capture_output=True, text=True)
    assert failure.returncode != 0 and "repository identity changed" in failure.stderr


def test_unsupported_platform_and_interval_are_side_effect_free(scheduler, monkeypatch):
    repo, _, calls = scheduler
    with pytest.raises(ValueError, match="calendar interval"):
        ws.schedule(repo, "install", interval_seconds=901)
    monkeypatch.setattr(ws, "_is_macos", lambda: False)
    with pytest.raises(ValueError, match="macOS"):
        ws.schedule(repo, "install")
    repo.initialize.assert_not_called()
    assert calls == []


def test_failed_install_can_retry_and_removal_waits_out_maintenance(scheduler, monkeypatch):
    repo, jobs, calls = scheduler
    launchctl = ws._launchctl

    def denied_bootstrap(*args):
        if args[0] == "bootstrap":
            return subprocess.CompletedProcess(args, 5, "", "Test permission failure")
        return launchctl(*args)

    monkeypatch.setattr(ws, "_launchctl", denied_bootstrap)
    with pytest.raises(ValueError, match="Test permission failure"):
        ws.schedule(repo, "install", interval_seconds=600)
    status = ws.schedule(repo, "status")
    assert status["installed"] is True and status["loaded"] is False
    assert status["interval_seconds"] == 600

    monkeypatch.setattr(ws, "_launchctl", launchctl)
    assert ws.schedule(repo, "install")["interval_seconds"] == 600
    with _file_lock(repo.state / "maintenance.lock", blocking=True) as held:
        assert held
        with pytest.raises(ValueError, match="Maintenance is running"):
            ws.schedule(repo, "remove")
    assert jobs
    assert all(call[0] != "bootout" for call in calls)
    assert ws.schedule(repo, "remove")["loaded"] is False


def test_install_replaces_an_older_manifest_and_keeps_its_interval(scheduler):
    repo, jobs, calls = scheduler
    job = ws.schedule(repo, "install", interval_seconds=600)
    path = Path(job["path"])
    old = plistlib.loads(path.read_bytes())
    old["ProgramArguments"][2] = old["ProgramArguments"][2].replace('"maintenance", "--repo"', '"maintenance", "--closeouts-only", "--repo"')
    del old["StandardOutPath"]
    path.write_bytes(plistlib.dumps(old))

    with _file_lock(repo.state / "maintenance.lock", blocking=True) as held:
        assert held
        with pytest.raises(ValueError, match="Maintenance is running"):
            ws.schedule(repo, "install")
    assert plistlib.loads(path.read_bytes()) == old and jobs

    again = ws.schedule(repo, "install")
    current = plistlib.loads(path.read_bytes())
    assert again["loaded"] is True and again["interval_seconds"] == 600
    assert "--closeouts-only" not in current["ProgramArguments"][2] and "StandardOutPath" in current
    assert [call[0] for call in calls if call[0] in {"bootstrap", "bootout"}] == ["bootstrap", "bootout", "bootstrap"]
    ws.schedule(repo, "install")
    assert sum(call[0] == "bootstrap" for call in calls) == 2
