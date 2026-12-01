"""Copy-on-write setup outputs. Run: uv run --extra dev pytest tests/git-kit/test_worktree_copy_on_write.py -q.

Trigger: a pool spare is prepared while the source clone already holds a step's
outputs for the same inputs. Real repositories and real clones; the clone tests
skip on a host whose temporary directory has no copy-on-write filesystem.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import worktree_cow as cow
from test_worktree_lifecycle import deliver, git, lifecycle  # noqa: F401  (fixture)


def source_outputs(obj, value: str = "from-source") -> Path:
    """Give the source clone the deps step's output, newer than its input."""
    output = obj.repo / "deps-output"
    output.mkdir(exist_ok=True)
    (output / "value").write_text(value, encoding="utf-8")
    (output / "nested").mkdir(exist_ok=True)
    (output / "nested" / "file").write_text("nested", encoding="utf-8")
    return output


def spare(obj) -> tuple[dict, Path]:
    obj.maintain()
    record = next(r for r in obj.read_records() if r["state"] == "ready")
    return record, Path(record["path"])


def require_cow(tmp_path: Path) -> None:
    probe = tmp_path / "cow-probe-source"
    probe.write_text("probe", encoding="utf-8")
    reason = cow.unavailable(probe, tmp_path)
    if reason is not None:
        pytest.skip(reason)


def test_matching_inputs_clone_outputs_without_running_the_step(lifecycle, tmp_path):
    require_cow(tmp_path)
    obj = lifecycle
    source_outputs(obj)
    record, path = spare(obj)
    # The step would write lock.txt's content ("one"); the clone carries the source's.
    assert (path / "deps-output/value").read_text() == "from-source"
    assert (path / "deps-output/nested/file").read_text() == "nested"
    assert record["state"] == "ready"
    steps = record["setup"]["steps"]
    assert steps["deps"]["method"] == "clone" and steps["deps"]["reason"] is None
    # Path-bound and output-free steps always run.
    assert steps["paths"]["method"] == "run" and steps["other"]["method"] == "run"
    assert (path / "output/cwd").read_text() == str(path)
    assert record["setup"]["inputs"]["lock.txt"] == git(obj.repo, "rev-parse", "HEAD:lock.txt")


def test_cloned_outputs_are_independent_of_the_source(lifecycle, tmp_path):
    require_cow(tmp_path)
    obj = lifecycle
    source = source_outputs(obj)
    _, path = spare(obj)
    (path / "deps-output/value").write_text("changed in worktree", encoding="utf-8")
    (path / "deps-output/nested/file").unlink()
    assert (source / "value").read_text() == "from-source"
    assert (source / "nested/file").read_text() == "nested"
    assert os.stat(source / "value").st_ino != os.stat(path / "deps-output/value").st_ino


@pytest.mark.parametrize("change", ["input differs", "source output older", "source lacks output"])
def test_unproven_source_outputs_run_the_step(lifecycle, tmp_path, change):
    require_cow(tmp_path)
    obj = lifecycle
    source = source_outputs(obj)
    lock = obj.repo / "lock.txt"
    if change == "input differs":
        lock.write_text("edited in source", encoding="utf-8")
    elif change == "source output older":
        newer = source.stat().st_mtime + 60
        os.utime(lock, (newer, newer))
    else:
        shutil.rmtree(source)
    record, path = spare(obj)
    assert (path / "deps-output/value").read_text() == "one"
    assert record["setup"]["steps"]["deps"]["method"] == "run"
    assert record["setup"]["steps"]["deps"]["reason"]


def test_switch_off_runs_the_step(lifecycle):
    obj = lifecycle
    config = obj.settings.raw
    config["pool"]["copy_on_write"] = False
    deliver(obj, config)
    source_outputs(obj)
    record, path = spare(obj)
    assert (path / "deps-output/value").read_text() == "one"
    assert record["setup"]["steps"]["deps"] == {**record["setup"]["steps"]["deps"],
                                                "method": "run", "reason": "pool.copy_on_write is false"}


def test_platform_without_copy_on_write_runs_the_step(lifecycle, monkeypatch):
    obj = lifecycle
    monkeypatch.setattr(cow, "PLATFORM", "win32")
    source_outputs(obj)
    record, path = spare(obj)
    assert (path / "deps-output/value").read_text() == "one"
    assert "win32" in record["setup"]["steps"]["deps"]["reason"]


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("hdiutil"), reason="needs macOS hdiutil")
def test_probe_reports_a_filesystem_without_clones(tmp_path):
    """A FAT volume cannot hold a clone of an APFS file: the probe says so up front."""
    require_cow(tmp_path)
    image, mount = tmp_path / "fat.dmg", tmp_path / "fat"
    mount.mkdir()
    subprocess.run(["hdiutil", "create", "-size", "8m", "-fs", "MS-DOS", "-volname", "GKCOW", "-layout", "NONE",
                    "-quiet", str(image)], check=True)
    subprocess.run(["hdiutil", "attach", str(image), "-nobrowse", "-mountpoint", str(mount), "-quiet"], check=True)
    try:
        probe = tmp_path / "input"
        probe.write_text("probe", encoding="utf-8")
        reason = cow.unavailable(probe, mount)
        assert reason is not None and "unavailable" in reason
        assert list(mount.glob(".git-kit-cow-probe-*")) == []
    finally:
        subprocess.run(["hdiutil", "detach", str(mount), "-quiet"], check=True)


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions without root")
def test_failed_clone_on_a_supported_filesystem_fails_loudly(lifecycle, tmp_path):
    require_cow(tmp_path)
    obj = lifecycle
    source = source_outputs(obj)
    unreadable = source / "nested" / "file"
    unreadable.chmod(0)
    try:
        result = obj.maintain()
        assert result["outcome"] == "failed"
        assert any("prepare" in failure["reason"] for failure in result["failures"])
    finally:
        unreadable.chmod(0o644)
    failed = next(r for r in obj.read_records() if r["state"] == "failed")
    assert failed["error"]["step"] == "setup:deps"
