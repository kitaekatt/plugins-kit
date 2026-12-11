"""Increment 1 contracts. Run: uv run --extra dev pytest tests/git-kit/test_worktree_lifecycle.py -q.

Triggers: concurrent takes, interrupted operations, upstream/setup changes,
delivery, retirement, maintenance requests, configuration and disk pressure.
All repositories, process paths and both home variables are temporary.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import worktrees as wt

if TYPE_CHECKING:
    from worktree_lifecycle import Lifecycle


def git(path: Path, *args: str) -> str:
    return wt.git(path, *args)


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def lifecycle(tmp_path, monkeypatch, git_repo):
    import worktree_lifecycle as lc
    import worktree_safety as safety

    # Host Claude sessions must not own test claims or influence their death.
    # CLI ancestry integration uses real test-owned subprocesses separately.
    parent_pid = os.getppid()
    real_info = safety.process_info
    monkeypatch.setattr(safety, "process_info", lambda pid:
        {"ppid": 0, "executable": "pytest-harness", "command": "pytest-harness"}
        if pid == parent_pid else real_info(pid))

    home = tmp_path / "home"
    home.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude"))
    monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(home / "plugin-data"))
    # CLI tests opt out of re-exec, but the redirected-root guard first requires
    # an interpreter candidate. Keep that candidate inside the isolated home.
    interpreter = home / "plugin-data/plugins-kit/git-kit/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("test-only candidate; _BOOTSTRAP_GUARD_SKIP_REEXEC=1", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parents[2] / "plugins/bootstrap"))
    git_repo.commit_file(".gitignore", "output/\ndeps-output/\nlocal.secret\n.claude/bootstrap.local.json\n")
    git_repo.commit_file("lock.txt", "one")
    remote = tmp_path / "remote.git"
    git(git_repo.path, "init", "--bare", "-b", "main", str(remote))
    git(git_repo.path, "remote", "add", "origin", str(remote))
    git(git_repo.path, "push", "-u", "origin", "main")
    cache = home / ".claude/plugins/cache/plugins-kit/git-kit/0.58.0"
    write_json(cache / ".claude-plugin/plugin.json", {"name": "git-kit", "version": "0.58.0"})
    write_json(home / ".claude/plugins/installed_plugins.json", {"version": 2, "plugins": {
        "git-kit@plugins-kit": [{"scope": "user", "installPath": str(cache)}]}})
    write_json(home / ".claude/settings.json", {"enabledPlugins": {"git-kit@plugins-kit": True}})
    step = "from pathlib import Path; p=Path('output'); p.mkdir(exist_ok=True); (p/'cwd').write_text(str(Path.cwd()))"
    config = {"enabled": True, "pool": {"size": 1, "setup": [
        {"id": "deps", "argv": [sys.executable, "-c", "from pathlib import Path; p=Path('deps-output'); p.mkdir(exist_ok=True); (p/'value').write_text(Path('lock.txt').read_text())"], "recreate": ["deps-output"]},
        {"id": "paths", "argv": [sys.executable, "-c", step], "recreate": ["output"], "path_bound": True},
        {"id": "other", "argv": [sys.executable, "-c", "pass"]}],
        "rerun_files": {"lock.txt": ["deps"]}}}
    write_json(git_repo.path / ".claude/bootstrap.json", {"git_kit": {"worktrees": config}})
    git(git_repo.path, "add", ".claude/bootstrap.json")
    git(git_repo.path, "commit", "-qm", "configure")
    git(git_repo.path, "push", "origin", "main")
    calls = []
    real_request = lc.Lifecycle.request_maintenance
    monkeypatch.setattr(lc.Lifecycle, "request_maintenance", lambda self: calls.append(self.repo) or {"outcome": "requested"})
    # The capacity belongs to this temporary filesystem, not the host's free disk.
    monkeypatch.setattr(lc.Lifecycle, "disk", lambda self: {"free_percent": 80, "floor_percent": self.settings.disk_floor_percent})
    # The creation hook measures the real disk; tests that exercise the floor set their own.
    write_json(home / ".claude/bootstrap.json", {"git_kit": {"worktrees": {"disk_floor_percent": 0}}})
    obj = lc.Lifecycle(git_repo.path)
    obj.requests = calls
    obj.real_request = real_request.__get__(obj)
    return obj


def deliver(obj, config: dict | None = None, *, remote: str = "origin", branch: str = "main") -> None:
    """Lifecycle settings come from the upstream ref: apply, commit and push them."""
    if config is not None:
        obj.configure(config)
    git(obj.repo, "add", "-A", ".claude")
    git(obj.repo, "commit", "-qm", "deliver settings")
    git(obj.repo, "push", remote, f"HEAD:{branch}")


def holder() -> dict:
    import worktree_safety as safety
    return safety.process_identity(os.getpid())


def test_configure_and_install_gates(lifecycle, monkeypatch):
    import worktree_lifecycle as lc
    from worktree_config import validate_config

    obj = lifecycle
    settings_file = obj.repo / ".claude/bootstrap.json"
    settings_file.unlink()
    deliver(obj)
    with pytest.raises(ValueError, match="configure"):
        lc.Lifecycle(obj.repo).take("agent", "session", process=holder())
    before = set(obj.repo.rglob("*"))
    proposal = lc.Lifecycle(obj.repo).configure()
    assert proposal["proposal"]["pool"]["size"] == 2
    assert proposal["proposal"]["pool"]["upstream"] == "origin/main"
    assert set(obj.repo.rglob("*")) == before
    bad = {"enabled": True, "pool": {"setup": [{"id": "x", "argv": ["true"]}], "rerun_files": {"missing": ["x"]}}}
    with pytest.raises(ValueError, match="tracked"):
        lc.Lifecycle(obj.repo).configure(bad)
    for patch, match in [({"rerun_files": {"lock.txt": ["missing"]}}, "step"),
                         ({"setup": [{"id": "x", "argv": ["true"]}, {"id": "x", "argv": ["true"]}]}, "unique")]:
        with pytest.raises(ValueError, match=match):
            validate_config({"enabled": True, "pool": {"setup": [{"id": "x", "argv": ["true"]}], **patch}}, obj.repo)
    config = obj.settings.raw
    lc.Lifecycle(obj.repo).configure(config)
    assert json.loads(settings_file.read_text())["git_kit"]["worktrees"] == config
    write_json(Path.home() / ".claude/settings.json", {"enabledPlugins": {"git-kit@plugins-kit": False}})
    with pytest.raises(ValueError, match="user"):
        lc.Lifecycle(obj.repo).maintain()
    assert not obj.namespace.exists()


def test_configured_upstream_controls_spares_freshness_and_safety(lifecycle):
    """Trigger: fork integration differs from HEAD. Run this file with pytest."""
    import worktree_lifecycle as lc

    obj = lifecycle
    git(obj.repo, "remote", "add", "upstream", obj.url)
    git(obj.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    git(obj.repo, "checkout", "-b", "develop")
    config = obj.settings.raw
    config["pool"]["upstream"] = "upstream/develop"
    obj.configure(config)
    git(obj.repo, "add", ".claude/bootstrap.json")
    git(obj.repo, "commit", "-qm", "approve develop")
    git(obj.repo, "push", "upstream", "develop")
    obj = lc.Lifecycle(obj.repo)
    obj.maintain()
    record = obj.read_records()[0]
    path = Path(record["path"])
    assert git(path, "rev-parse", "HEAD") == git(obj.repo, "rev-parse", "develop")
    evidence = obj.safety(record)
    assert evidence["safe"] and evidence["upstream_ref"] == "refs/remotes/upstream/develop"
    (path / "only-on-default").write_text("not delivered to develop")
    git(path, "add", "only-on-default")
    git(path, "commit", "-qm", "default only")
    git(path, "push", "origin", "HEAD:main")
    assert not obj.safety(record)["safe"]
    git(path, "push", "upstream", "HEAD:develop")
    assert obj.fresh() == ("refs/remotes/upstream/develop", git(path, "rev-parse", "HEAD"))
    assert obj.safety(record)["safe"]


@pytest.mark.parametrize("upstream", ["missing/develop", "origin", "origin/", "/main", "origin/../main", "origin/a..b"])
def test_invalid_pool_upstream_is_rejected(lifecycle, upstream):
    """Trigger: approved upstream is malformed or unknown. Run this file with pytest."""
    from worktree_config import validate_config

    config = lifecycle.settings.raw
    config["pool"]["upstream"] = upstream
    match = "remote.*not configured" if upstream.startswith("missing/") else "remote/branch"
    with pytest.raises(ValueError, match=match):
        validate_config(config, lifecycle.repo)


def test_claim_races_and_crash_recovery(lifecycle, monkeypatch):
    import worktree_migration as migration
    monkeypatch.setattr(migration, "claude_processes", lambda: [])
    obj = lifecycle
    obj.maintain()
    def take(index):
        try:
            return obj.take(f"a{index}", "race-session", process=holder())
        except ValueError as exc:
            return str(exc)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(take, range(6)))
    wins = [r for r in results if isinstance(r, dict)]
    assert len(wins) == 1, results
    record = obj.read_records()[0]
    assert Path(record["path"]).name == record["holder"]["agent"]
    assert record["holder"]["claim"] == wins[0]["claim"]
    assert record["setup"]["final_path_result"]["passed"]
    assert record["setup"]["final_path_result"]["path"] == record["path"]
    # A reused agent ID stays an error and names the live holder, so the
    # caller can tell which session owns it and pick a unique ID.
    with pytest.raises(ValueError, match="already holds a claim") as refused:
        obj.take(record["holder"]["agent"], "other-session", process=holder())
    message = str(refused.value)
    assert "race-session" in message and record["path"] in message
    assert record["holder"]["claim"] in message
    assert "unique" in message and "--agent" in message
    # Kill-shaped journal: durable reservation written, rename already happened,
    # registration and final setup did not complete. Never return it to ready.
    record["holder"].update(pid=99999999, start="gone", executable="claude", command="claude")
    (Path(record["path"]) / "unfinished").write_text("preserve")
    record["operation"] = {"name": "take", "phase": "rename", "previous": "ready", "at": "test",
                           "from": record["path"], "to": record["path"]}
    obj.save(record)
    obj.maintain()
    recovered = obj.get(record["id"])
    assert recovered["state"] == "parked" and recovered["holder"] is None
    assert recovered["error"] and Path(recovered["path"]).exists()
    assert git(Path(recovered["path"]), "rev-parse", "--show-toplevel") == recovered["path"]


def test_ready_take_reruns_changed_inputs_while_fast_forwarding(lifecycle: Lifecycle) -> None:
    """Trigger: upstream lock changes after preparation. Run this file with pytest."""
    obj = lifecycle
    obj.maintain()
    spare = obj.read_records()[0]
    (obj.repo / "lock.txt").write_text("two")
    git(obj.repo, "add", "lock.txt")
    git(obj.repo, "commit", "-qm", "lock changes")
    git(obj.repo, "push", "origin", "main")
    result = obj.take("mapped", "s", process=holder())
    record = obj.get(result["id"])
    assert (Path(result["path"]) / "deps-output/value").read_text() == "two"
    assert git(Path(result["path"]), "rev-parse", "HEAD") == git(obj.repo, "rev-parse", "origin/main")
    assert record["setup"]["inputs"]["lock.txt"] == git(obj.repo, "rev-parse", "HEAD:lock.txt")
    assert record["setup"]["inputs"]["lock.txt"] != spare["setup"]["inputs"]["lock.txt"]
    # Rewritten upstream must not reset an acquired spare backwards.
    obj.maintain()
    git(obj.repo, "push", "origin", "HEAD~1:main", "--force")
    with pytest.raises(ValueError, match="fast-forward"):
        obj.take("diverged", "s", process=holder())
    failed = next(r for r in obj.read_records() if Path(r["path"]).name == "diverged")
    assert failed["holder"] and failed["error"]


def test_ready_take_rebuilds_path_bound_output_at_claim_path(lifecycle: Lifecycle) -> None:
    """Trigger: a prepared path-bound output is relocated. Run this file with pytest."""
    obj = lifecycle
    obj.maintain()
    spare = obj.read_records()[0]
    assert (Path(spare["path"]) / "output/cwd").read_text() == spare["path"]
    result = obj.take("relocated", "s", process=holder())
    assert result["path"] != spare["path"]
    assert (Path(result["path"]) / "output/cwd").read_text() == result["path"]
    assert obj.get(result["id"])["setup"]["final_path_result"]["path"] == result["path"]


def test_full_partial_failed_release(lifecycle, monkeypatch):
    obj = lifecycle
    obj.maintain()
    result = obj.take("delivery", "s", process=holder())
    path = Path(result["path"])
    with pytest.raises(ValueError, match="claim"):
        obj.release("wrong")
    (path / "work").write_text("first")
    git(path, "add", "work")
    git(path, "commit", "-qm", "first")
    first = git(path, "rev-parse", "HEAD")
    (path / "work").write_text("second")
    git(path, "commit", "-qam", "second")
    git(path, "push", "origin", f"{first}:main")
    with pytest.raises(ValueError, match="upstream|commits"):
        obj.release(result["claim"])
    assert obj.get(result["id"])["holder"]["claim"] == result["claim"]
    git(path, "push", "origin", "HEAD:main")
    # Release from inside the claimed worktree: its own process never blocks.
    monkeypatch.chdir(path)
    assert obj.release(result["claim"])["state"] == "released"
    monkeypatch.chdir(obj.repo)
    assert obj.get(result["id"])["holder"] is None
    assert obj.release(result["claim"])["state"] == "released"  # idempotent


@pytest.mark.parametrize("blocker", ["dirty", "untracked", "feature_remote", "holder", "live", "uncertain", "unique_ignored", "main", "locked"])
def test_retirement_safety_matrix(lifecycle, monkeypatch, blocker):
    import worktree_safety as safety
    obj = lifecycle
    obj.maintain()
    record = obj.read_records()[0]
    path = Path(record["path"])
    if blocker == "dirty":
        (path / "lock.txt").write_text("dirty")
    elif blocker == "untracked":
        (path / "new").write_text("untracked")
    elif blocker == "feature_remote":
        (path / "work").write_text("unique")
        git(path, "add", "work")
        git(path, "commit", "-qm", "feature only")
        git(path, "push", "origin", "HEAD:refs/heads/feature")
    elif blocker == "holder":
        record["holder"] = {"agent": "x"}
    elif blocker == "live":
        record["processes"] = [holder()]
    elif blocker == "uncertain":
        record["processes"] = [{"pid": os.getpid()}]
    elif blocker == "unique_ignored":
        (path / "local.secret").write_text("only copy")
    elif blocker == "main":
        record["path"] = str(obj.repo)
    elif blocker == "locked":
        git(obj.repo, "worktree", "lock", str(path))
    obj.save(record)
    if blocker == "main":
        with pytest.raises(ValueError, match="namespace|main"):
            obj.safety(record)
        assert obj.repo.exists()
        return
    evidence = obj.safety(record)
    assert not evidence["safe"] and evidence["blockers"], evidence
    assert path.exists()
    # PID reuse proves the old process is gone; a missing start identity is uncertain.
    assert safety.process_state({**holder(), "start": "different"}) == "dead"


def test_ignored_link_outside_the_worktree_is_not_unique_data(lifecycle, tmp_path):
    """An ignored link whose target is outside the worktree holds no unique data."""
    import worktree_safety as safety
    obj = lifecycle
    obj.maintain()
    record = obj.read_records()[0]
    path = Path(record["path"])
    external = tmp_path / "external-tasks"
    external.mkdir()
    (external / "task.md").write_text("only copy")
    (path / "local.secret").symlink_to(external, target_is_directory=True)
    evidence = obj.safety(record)
    assert evidence["safe"], evidence["blockers"]
    assert "local.secret" in evidence["reproducible"] and not evidence["unique_ignored"]
    # The removal path unlinks the link and never follows it into the target.
    safety.remove_outputs(path, evidence["reproducible"])
    git(obj.repo, "worktree", "remove", str(path))
    assert not path.exists()
    assert (external / "task.md").read_text() == "only copy"


def test_ignored_link_inside_the_worktree_stays_unique_data(lifecycle):
    obj = lifecycle
    obj.maintain()
    record = obj.read_records()[0]
    path = Path(record["path"])
    (path / "inner").mkdir()
    (path / "inner" / "data").write_text("only copy")
    (path / "inner.link").symlink_to(path / "inner", target_is_directory=True)
    exclude = Path(git(path, "rev-parse", "--git-common-dir"))
    exclude = (exclude if exclude.is_absolute() else path / exclude) / "info" / "exclude"
    exclude.parent.mkdir(exist_ok=True)
    exclude.write_text("inner.link\ninner/\n", encoding="utf-8")
    evidence = obj.safety(record)
    assert not evidence["safe"]
    assert "inner.link" in evidence["unique_ignored"]


def test_single_flight_recycle_refill(lifecycle, monkeypatch):
    from worktree_pool import _file_lock
    obj = lifecycle
    obj.initialize()
    with _file_lock(obj.state / "maintenance.lock", blocking=False):
        assert obj.maintain()["outcome"] == "already active"
    obj.maintain()
    result = obj.take("recycle", "s", process=holder())
    obj.release(result["claim"])
    obj.maintain()
    recycled = obj.get(result["id"])
    assert recycled["state"] == "ready"
    assert (Path(recycled["path"]) / "output/cwd").read_text() == recycled["path"]
    assert len([r for r in obj.read_records() if r["state"] == "ready"]) == 1
    assert git(obj.repo, "show-ref", "--verify", f"refs/heads/{result['branch']}")
    clone = obj.repo.parent / "clone"
    git(obj.repo, "clone", "-b", "main", str(obj.repo.parent / "remote.git"), str(clone))
    import worktree_lifecycle as lc
    assert lc.Lifecycle(clone).namespace == obj.namespace
    assert lc.Lifecycle(clone).maintain()["built"] == []


def test_disk_floor_only_blocks_build(lifecycle, monkeypatch):
    import worktree_lifecycle as lc
    obj = lifecycle
    obj.maintain()
    write_json(Path.home() / ".claude/bootstrap.json", {"git_kit": {"worktrees": {"disk_floor_percent": 25}}})
    write_json(obj.repo / ".claude/bootstrap.local.json", {"git_kit": {"worktrees": {"disk_floor_percent": 99}}})
    obj = lc.Lifecycle(obj.repo)
    assert obj.settings.disk_floor_percent == 25
    monkeypatch.setattr(lc.Lifecycle, "disk", lambda self: {"free_percent": 25, "floor_percent": 25})
    result = obj.take("lowdisk", "s", process=holder())
    blocked = obj.maintain()
    assert blocked["disk"]["blocked"] and blocked["built"] == []
    obj.release(result["claim"])
    assert obj.maintain()["recycled"] == [result["id"]]


def test_disk_floor_refuses_take_without_ready_tree(lifecycle, monkeypatch):
    import time
    import worktree_lifecycle as lc
    obj = lifecycle
    monkeypatch.setattr(lc.Lifecycle, "disk", lambda self: {"free_percent": 2.5, "floor_percent": 10})
    started = time.monotonic()
    # Below the floor nothing will be built, so take refuses at once instead of waiting.
    # The message keeps READY_POOL_EMPTY, so the CLI still exits 4.
    with pytest.raises(ValueError, match=r"DISK_BELOW_FLOOR: free 2.5% <= floor 10%.*reap-aged --min-hours 72.*report.*READY_POOL_EMPTY"):
        obj.take("lowdisk", "s", process=holder(), wait_seconds=30)
    assert time.monotonic() - started < 10
    assert obj.read_records() == []


def test_disk_floor_refuses_build_that_raced_past_refill_check(lifecycle, monkeypatch):
    import worktree_lifecycle as lc
    obj = lifecycle
    readings = iter([80])
    # The refill check sees room; the disk fills before git worktree add starts.
    monkeypatch.setattr(lc.Lifecycle, "disk", lambda self: {"free_percent": next(readings, 2.5), "floor_percent": 10})
    result = obj.maintain()
    assert result["built"] == []
    assert any("DISK_BELOW_FLOOR: free 2.5% <= floor 10%" in f["reason"] for f in result["failures"]), result
    listed = subprocess.run(["git", "-C", str(obj.repo), "worktree", "list", "--porcelain"],
                            check=True, capture_output=True, text=True).stdout
    assert listed.count("worktree ") == 1, listed


@pytest.mark.parametrize("path", ["./research", "a/./b", "a//b", "research/", "re*", "/research", "../x"])
def test_sparse_exclude_refuses_paths_its_pattern_would_not_match(git_repo, path: str):
    from worktree_config import validate_config
    raw = {"pool": {"setup": [{"id": "s", "argv": ["x"]}], "sparse_exclude": [path]}}
    with pytest.raises(ValueError, match="sparse_exclude|relative"):
        validate_config(raw, git_repo.path)


def test_sparse_exclude_keeps_paths_out_of_new_worktrees_only(lifecycle):
    obj = lifecycle
    (obj.repo / "research").mkdir()
    (obj.repo / "research/big.txt").write_text("large", encoding="utf-8")
    (obj.repo / "researcher.txt").write_text("kept", encoding="utf-8")
    config = {**obj.settings.raw, "pool": {**obj.settings.raw["pool"], "sparse_exclude": ["research"]}}
    git(obj.repo, "add", "research", "researcher.txt")
    deliver(obj, config)
    result = obj.take("sparse", "s", process=holder(), wait_seconds=60) if obj.maintain()["built"] else None
    assert result is not None
    tree = Path(result["path"])
    assert not (tree / "research").exists()
    assert (tree / "researcher.txt").read_text(encoding="utf-8") == "kept"
    assert "S research/big.txt" in git(tree, "ls-files", "-t").splitlines()
    assert git(tree, "status", "--porcelain=v1", "--untracked-files=all") == ""
    # A commit of everything keeps the excluded files in the tree, so a merge never deletes them.
    (tree / "lock.txt").write_text("changed", encoding="utf-8")
    git(tree, "add", "-A")
    git(tree, "commit", "-qm", "change in sparse tree")
    assert "research/big.txt" in git(tree, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
    # The main checkout stays full.
    assert (obj.repo / "research/big.txt").read_text(encoding="utf-8") == "large"
    assert "S research/big.txt" not in git(obj.repo, "ls-files", "-t").splitlines()


def test_all_operations_request_maintenance(lifecycle):
    obj = lifecycle
    obj.status()
    assert len(obj.requests) == 1
    obj.configure()
    assert len(obj.requests) == 2
    with pytest.raises(ValueError, match="EMPTY"):
        obj.take("empty", "s", process=holder())
    assert len(obj.requests) == 3
    with pytest.raises(ValueError, match="claim"):
        obj.release("missing")
    assert len(obj.requests) == 4


def test_release_never_persists_cleared_holder_before_proof(lifecycle, monkeypatch):
    obj = lifecycle
    obj.maintain()
    result = obj.take("transaction", "s", process=holder())
    saved = obj.save
    observed = []
    def observe(record):
        if record["operation"]["name"] == "release":
            observed.append((record["state"], record["holder"]))
        saved(record)
    monkeypatch.setattr(obj, "save", observe)
    obj.release(result["claim"])
    assert all(owner or state == "released" for state, owner in observed)


def test_legacy_namespace_and_cli_gates(lifecycle):
    obj = lifecycle
    (obj.namespace / "ready/spare-legacy").mkdir(parents=True)
    with pytest.raises(ValueError, match="Legacy.*migration"):
        obj.maintain()
    script = Path(wt.__file__)
    proc = subprocess.run([sys.executable, str(script), "take", "--agent", "a", "--session", "s", "--repo", str(obj.repo)],
                          capture_output=True, text=True)
    assert proc.returncode != 0 and "migration" in proc.stderr
    assert (obj.namespace / "ready/spare-legacy").exists()


def test_replayed_release_cannot_end_another_claim(lifecycle):
    obj = lifecycle
    obj.maintain()
    first = obj.take("first", "s", process=holder())
    obj.release(first["claim"])
    obj.maintain()
    second = obj.take("second", "s", process=holder())
    with pytest.raises(ValueError, match="claim"):
        obj.release(first["claim"])
    assert obj.get(second["id"])["holder"]["claim"] == second["claim"]


@pytest.mark.parametrize("args", [["new", "raw", "--no-setup"], ["take", "old-task"], ["remove", "unused"]])
def test_old_commands_cannot_bypass_lifecycle(lifecycle, args):
    obj = lifecycle
    proc = subprocess.run([sys.executable, str(Path(wt.__file__)), *args], cwd=obj.repo,
                          capture_output=True, text=True)
    assert proc.returncode != 0
    assert "configure" in proc.stderr or "claim" in proc.stderr or "--agent" in proc.stderr
    assert len(wt.records(obj.repo)) == 1


def test_interrupted_build_before_add_does_not_poison_refill(lifecycle):
    obj = lifecycle
    obj.initialize()
    record = obj.new_record()
    assert record["operation"]["phase"] == "reserved"
    record["worker"] = {"pid": 99999999, "start": "gone"}
    obj.save(record)
    obj.maintain()
    assert obj.get(record["id"])["state"] == "removed"
    assert len([r for r in obj.read_records() if r["state"] == "ready"]) == 1


@pytest.mark.parametrize("folder", ["ready", ".staging"])
def test_parent_symlinks_cannot_relocate_outside_namespace(lifecycle, tmp_path, folder):
    obj = lifecycle
    obj.initialize()
    outside = tmp_path / "outside"
    outside.mkdir()
    (obj.namespace / folder).symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink|namespace"):
        obj.maintain()
    assert list(outside.iterdir()) == []


def test_status_observes_plain_commits_and_dirty_files(lifecycle):
    obj = lifecycle
    obj.maintain()
    result = obj.take("status", "s", process=holder())
    path = Path(result["path"])
    (path / "work").write_text("commit")
    git(path, "add", "work")
    git(path, "commit", "-qm", "plain git commit")
    record = obj.status()["records"][0]
    assert record["observed"]["head"] == git(path, "rev-parse", "HEAD") != result["head"]
    (path / "work").write_text("dirty")
    assert obj.status()["records"][0]["observed"]["dirty"]


def test_status_reports_a_broken_registration_and_lists_the_rest(lifecycle, capsys):
    """Trigger: a worktree whose Git admin directory is gone (git: "not a git repository: (null)")."""
    import shutil
    from worktree_cli import main

    obj = lifecycle
    obj.maintain()
    broken = obj.take("broken", "s", process=holder())
    obj.maintain()
    healthy = obj.take("healthy", "s", process=holder())
    admin = Path(git(Path(broken["path"]), "rev-parse", "--path-format=absolute", "--git-dir"))
    shutil.rmtree(admin)

    assert main(["--repo", str(obj.repo), "status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    rows = {r["id"]: r for r in status["records"]}
    assert rows[healthy["id"]]["observed"]["head"] == healthy["head"]
    assert broken["id"] in rows
    failures = [f for f in status["failures"] if f.get("id") == broken["id"]]
    assert len(failures) == 1
    assert failures[0]["path"] == broken["path"]
    assert "not a git repository" in failures[0]["reason"]


@pytest.mark.parametrize("cheap_blocker", ["commit", "dirty"])
def test_cheap_git_blocker_skips_the_output_and_process_scans(lifecycle, monkeypatch, cheap_blocker):
    """Trigger: many parked worktrees with local work. Their recheck stays cheap and its evidence small."""
    import worktree_safety as safety

    obj = lifecycle
    obj.maintain()
    record = obj.read_records()[0]
    path = Path(record["path"])
    (path / "work").write_text("local")
    if cheap_blocker == "commit":
        git(path, "add", "work")
        git(path, "commit", "-qm", "local work")
    record["state"] = "parked"
    obj.save(record)

    def expensive(*args, **kwargs):
        raise AssertionError("expensive scan ran although a Git blocker already decides")
    monkeypatch.setattr(safety, "outputs", expensive)
    monkeypatch.setattr(safety, "path_processes", expensive)
    evidence = obj.safety(record)
    assert evidence["safe"] is False
    expected = "commits outside fresh upstream" if cheap_blocker == "commit" else "uncommitted files (including untracked)"
    assert expected in evidence["blockers"]
    assert evidence["reproducible"] == [] and evidence["unique_ignored"] == []


def canonical_digest(values: list) -> str:
    """The documented digest: sha256 of the sorted canonical JSON items joined by newlines."""
    import hashlib
    items = sorted(json.dumps(value, sort_keys=True, separators=(",", ":")) for value in values)
    return hashlib.sha256("\n".join(items).encode()).hexdigest()


def longest_list(value) -> int:
    if isinstance(value, dict):
        return max([0, *(longest_list(item) for item in value.values())])
    if isinstance(value, list):
        return max([len(value), *(longest_list(item) for item in value)])
    return 0


def test_status_summarizes_large_safety_and_discard_evidence(lifecycle):
    """Trigger: thousands of ignored files. Records store a bounded sample with a digest; status stays small."""
    obj = lifecycle
    obj.maintain()
    record = obj.read_records()[0]
    path = Path(record["path"])
    (path / "output").mkdir(exist_ok=True)
    for index in range(4000):
        (path / f"output/reproducible-file-{index:05}.txt").write_text("x")
    with (obj.repo / ".git/info/exclude").open("a", encoding="utf-8") as stream:
        stream.write("scratch/\n")
    (path / "scratch").mkdir()
    for index in range(400):
        (path / f"scratch/unique-ignored-file-{index:05}.txt").write_text("only copy")
    record["state"] = "parked"
    obj.save(record)
    evidence = obj.safety(record)
    # The operation that computed the evidence keeps every path in memory.
    # Setup steps also leave output/cwd and deps-output/value.
    full = {key: list(evidence[key]) for key in ("reproducible", "unique_ignored")}
    assert len(full["reproducible"]) == 4002 and len(full["unique_ignored"]) == 400
    proposal = obj.discard(record["id"])["proposal"]
    stored = obj.get(record["id"])
    for key, values in full.items():
        assert stored["safety"][key] == {"count": len(values), "sample": sorted(values)[:20],
                                         "sha256": canonical_digest(values)}
    assert stored["discard"]["proposal"] == proposal
    assert proposal["lost_work"]["files"]["count"] == 400 and len(proposal["lost_work"]["files"]["sample"]) == 20
    assert proposal["lost_work"]["reproducible"]["sha256"] == canonical_digest(full["reproducible"])
    assert longest_list(stored) <= 20
    unique_blockers = [b for b in stored["safety"]["blockers"] if b.startswith("unique ignored data must be preserved: ")]
    assert len(unique_blockers) == 1 and "400" in unique_blockers[0] and canonical_digest(full["unique_ignored"]) in unique_blockers[0]
    assert Path(obj.state / "records" / f"{record['id']}.json").stat().st_size < 30_000

    status = obj.status()
    assert len(json.dumps(status, indent=2)) < 20_000
    row = next(r for r in status["records"] if r["id"] == record["id"])
    assert row["path"] == record["path"] and row["repo"] == record["repo"] and row["holder"] is None
    assert Path(row["record_file"]) == obj.state / "records" / f"{record['id']}.json"
    assert row["safety"]["safe"] is False
    assert row["safety"]["reproducible_count"] == 4002 and row["safety"]["unique_ignored_count"] == 400
    assert "reproducible" not in row["safety"] and "unique_ignored" not in row["safety"]
    unique = [b for b in row["safety"]["blockers"] if b.startswith("unique ignored data must be preserved: ")]
    assert len(unique) == 1 and "scratch/unique-ignored-file-00000.txt" in unique[0] and len(unique[0]) < 700
    lost = row["discard"]["proposal"]["lost_work"]
    assert row["discard"]["outcome"] == "proposed" and row["discard"]["proposal"]["fingerprint"]
    assert lost["files_count"] == 400 and lost["ignored_count"] == 400 and lost["reproducible_count"] == 4002
    assert len(json.dumps(obj.parked(), indent=2)) < 20_000


def test_get_reads_only_its_own_record(lifecycle):
    """Trigger: get parsed every record, so one lookup cost the whole store."""
    obj = lifecycle
    obj.maintain()
    record = obj.read_records()[0]
    (obj.state / "records" / f"w-{'f' * 32}.json").write_text("{ unreadable", encoding="utf-8")
    assert obj.get(record["id"]) == record
    for unknown in (f"w-{'0' * 32}", "../namespace"):
        with pytest.raises(ValueError, match="Unknown"):
            obj.get(unknown)


def test_terminal_records_leave_the_live_set_and_stay_found(lifecycle):
    """Trigger: hundreds of removed records slowed every live read. Removal archives
    the record; get, maintenance's report and a repeated release still find it."""
    obj = lifecycle
    config = obj.settings.raw
    config["pool"]["size"] = 2
    deliver(obj, config)
    obj.maintain()
    taken = obj.take("archived", "s", process=holder())
    assert obj.release(taken["claim"])["state"] == "released"
    config["pool"]["size"] = 1
    deliver(obj, config)
    assert taken["id"] in obj.maintain()["removed"]
    assert not obj.record_file(taken["id"]).exists()
    assert (obj.state / "archive" / f"{taken['id']}.json").is_file()
    assert taken["id"] not in {r["id"] for r in obj.read_records()}
    assert taken["id"] not in {r["id"] for r in obj.status()["records"]}
    assert obj.get(taken["id"])["state"] == "removed"
    again = obj.release(taken["claim"])
    assert (again["id"], again["state"]) == (taken["id"], "removed")


def test_maintenance_reads_live_records_once_per_phase(lifecycle, monkeypatch):
    """Trigger: maintenance re-read every record for each eligible record while holding claim.lock."""
    import copy
    import worktree_lifecycle as lc
    obj = lifecycle
    obj.maintain()
    spare = obj.read_records()[0]
    calls = []
    real = lc.Lifecycle.read_records
    monkeypatch.setattr(lc.Lifecycle, "read_records", lambda self: calls.append(1) or real(self))
    monkeypatch.setattr(lc.Lifecycle, "safety", lambda self, record, **kwargs:
                        {"safe": False, "at": 0, "blockers": ["test: kept unsafe"]})

    def maintain_with(count: int) -> int:
        for index in range(count):
            path = obj.namespace / f"failed-{index}"
            if not path.exists():
                git(obj.repo, "worktree", "add", "--detach", str(path), "origin/main")
            obj.save({**copy.deepcopy(spare), "id": f"w-{index:032x}", "path": str(path),
                      "state": "failed", "worker": None})
        calls.clear()
        obj.maintain()
        assert all(obj.get(f"w-{index:032x}")["state"] == "failed" for index in range(count))
        return len(calls)

    assert maintain_with(1) == maintain_with(4)


def test_new_settings_survive_real_bootstrap_script_phase(lifecycle, tmp_path, monkeypatch):
    from bootstrap_lib.engine import _run_script_phase
    import git_kit_bootstrap as gb
    monkeypatch.setattr(gb, "_resolve_gh", lambda: None)
    import shutil
    from bootstrap_lib import tool_paths
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "gh" else which(name))
    monkeypatch.setattr(tool_paths, "resolve", lambda *_: None)
    actions = []
    failures = _run_script_phase({"path": "scripts/bootstrap.py"}, str(Path(wt.__file__).parents[1]),
                                str(tmp_path / "data"), {}, actions, [], plugin_name="git-kit", project_dir=str(lifecycle.repo))
    assert not failures
    assert any("worktrees" in action for action in actions)


def test_claim_races_across_cli_processes(lifecycle):
    obj = lifecycle
    obj.maintain()
    write_json(Path.home() / ".claude/bootstrap.json", {"git_kit": {"worktrees": {"disk_floor_percent": 100}}})
    processes = [subprocess.Popen([sys.executable, str(Path(wt.__file__)), "take", "--agent", f"cli{i}",
        "--session", "s", "--holder-pid", str(os.getpid()), "--repo", str(obj.repo)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(6)]
    results = [(p, *p.communicate(timeout=40)) for p in processes]
    winners = [json.loads(out) for p, out, err in results if p.returncode == 0]
    assert len(winners) == 1, [(p.returncode, err) for p, out, err in results]
    assert sum(p.returncode == 4 for p, out, err in results) == 5
    assert obj.get(winners[0]["id"])["holder"]["claim"] == winners[0]["claim"]


def test_background_maintenance_and_launcher_failure(lifecycle, monkeypatch):
    obj = lifecycle
    write_json(Path.home() / ".claude/bootstrap.json", {"git_kit": {"worktrees": {"disk_floor_percent": 0}}})
    result = obj.real_request()
    assert result["outcome"] == "started", result
    # Native wait on the accepted child, not a timer or a retry.
    pid, code = os.waitpid(result["pid"], 0)
    assert code == 0, Path(result["log"]).read_text()
    assert json.loads((obj.state / "maintenance.json").read_text())["outcome"] == "complete"
    assert len([r for r in obj.read_records() if r["state"] == "ready"]) == 1
    import worktree_lifecycle as lc
    def refuse(*args, **kwargs):
        raise OSError("test launcher unavailable")
    monkeypatch.setattr(lc.subprocess, "Popen", refuse)
    result = obj.real_request()
    assert result["outcome"] == "failed" and "launcher unavailable" in result["reason"]
    assert "launcher unavailable" in (obj.state / "launcher-error.json").read_text()


def test_maintenance_launches_the_installed_git_kit(lifecycle):
    """A session started on an older git-kit still launches the installed version's maintenance."""
    obj = lifecycle
    registry = json.loads((Path.home() / ".claude/plugins/installed_plugins.json").read_text())
    installed = Path(registry["plugins"]["git-kit@plugins-kit"][0]["installPath"])
    marker = obj.state.parent / "installed-ran"
    script = installed / "scripts/worktrees.py"
    script.parent.mkdir(parents=True)
    script.write_text(f"import pathlib, sys; pathlib.Path({str(marker)!r}).write_text(' '.join(sys.argv[1:]))\n")
    result = obj.real_request()
    assert result["outcome"] == "started", result
    pid, code = os.waitpid(result["pid"], 0)
    assert code == 0, Path(result["log"]).read_text()
    assert marker.read_text() == f"maintenance --repo {obj.repo}"


def test_ready_take_does_not_run_unrelated_changed_setup(lifecycle: Lifecycle) -> None:
    import worktree_lifecycle as lc
    obj = lifecycle
    obj.maintain()
    config = json.loads(json.dumps(obj.settings.raw))
    config["pool"]["setup"][2]["argv"] = [sys.executable, "-c", "import sys; print('setup failed'); sys.exit(7)"]
    write_json(obj.repo / ".claude/bootstrap.json", {"git_kit": {"worktrees": config}})
    deliver(obj)
    obj = lc.Lifecycle(obj.repo)
    result = obj.take("prepared", "s", process=holder())
    record = obj.read_records()[0]
    assert record["holder"]["claim"] == result["claim"] and record["error"] is None
    assert "setup failed" not in (obj.state / "logs" / f"{record['id']}.log").read_text()


@pytest.mark.parametrize("step_index,step_id", [(0, "deps"), (1, "paths")])
def test_ready_take_setup_failure_retains_claim_and_names_step(lifecycle: Lifecycle, step_index: int, step_id: str) -> None:
    """Trigger: a required take step fails. Run this file with pytest."""
    import worktree_lifecycle as lc

    obj = lifecycle
    obj.maintain()
    config = json.loads(json.dumps(obj.settings.raw))
    config["pool"]["setup"][step_index]["argv"] = [sys.executable, "-c", "raise SystemExit(7)"]
    write_json(obj.repo / ".claude/bootstrap.json", {"git_kit": {"worktrees": config}})
    (obj.repo / "lock.txt").write_text("two")
    git(obj.repo, "commit", "-qam", "change lock and setup")
    git(obj.repo, "push", "origin", "main")
    obj = lc.Lifecycle(obj.repo)
    with pytest.raises(ValueError, match=f"setup:{step_id}"):
        obj.take("failed", "s", process=holder())
    record = obj.read_records()[0]
    assert record["holder"]["agent"] == "failed" and record["state"] == "taken"
    assert record["worker"] is None and record["error"]["step"] == f"setup:{step_id}"
    assert Path(record["path"]).is_dir() and Path(record["error"]["log"]).is_file()


def test_reconcile_rename_uses_journal_before_missing_path(lifecycle, monkeypatch):
    import worktree_migration as migration
    monkeypatch.setattr(migration, "claude_processes", lambda: [])
    obj = lifecycle
    obj.maintain()
    record = obj.read_records()[0]
    before = Path(record["path"])
    after = obj.namespace / "crashed"
    record["holder"] = {"agent": "crashed", "session": "s", "claim": "c-crashed", "pid": 99999999, "start": "gone", "executable": "claude"}
    record["worker"] = {"pid": 99999999, "start": "gone"}
    record["operation"] = {"name": "take", "phase": "rename", "from": str(before), "to": str(after)}
    os.rename(before, after)
    git(after, "worktree", "repair")
    (after / "unfinished").write_text("preserve")
    obj.save(record)  # old path in record; actual Git registration is already repaired
    obj.maintain()
    recovered = obj.get(record["id"])
    assert recovered["path"] == str(after) and recovered["state"] == "parked"
    assert (after / "unfinished").read_text() == "preserve"


def test_reserved_claim_is_never_counted_as_available(lifecycle):
    obj = lifecycle
    obj.maintain()
    record = obj.read_records()[0]
    record["holder"] = {"agent": "reserved", "session": "s", "claim": "c-reserved", **holder()}
    record["worker"] = {"pid": 99999999, "start": "gone"}
    record["operation"] = {"name": "take", "phase": "reserved"}
    obj.save(record)
    obj.maintain()
    assert obj.get(record["id"])["state"] == "taken"
    assert len([r for r in obj.read_records() if r["state"] == "ready" and not r["holder"]]) == 1


def test_release_by_agent_name(lifecycle):
    """A session that kept only the worktree name can release it without a status scan."""
    obj = lifecycle
    obj.maintain()
    taken = obj.take("named-task", "s", process=holder())
    command = [sys.executable, str(Path(wt.__file__)), "release", "--agent", "named-task", "--repo", str(obj.repo)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert obj.get(taken["id"])["holder"] is None
    unknown = subprocess.run(command, capture_output=True, text=True, timeout=120)
    assert unknown.returncode != 0 and "named-task" in unknown.stderr


def test_release_respects_active_builder(lifecycle):
    obj = lifecycle
    obj.maintain()
    result = obj.take("builder", "s", process=holder())
    record = obj.get(result["id"])
    record["worker"] = holder()
    record["operation"] = {"name": "take", "phase": "setup:paths"}
    obj.save(record)
    with pytest.raises(ValueError, match="builder|worker"):
        obj.release(result["claim"])
    assert obj.get(result["id"])["holder"]["claim"] == result["claim"]


@pytest.mark.parametrize("use", ["cwd", "runtime", "open-file"])
def test_unrecorded_process_blocks_retirement(lifecycle, use):
    obj = lifecycle
    obj.maintain()
    record = obj.read_records()[0]
    path = Path(record["path"])
    # The open-file holder names the path only in its environment, so only open-file evidence can find it.
    hold = "import os, time; f = open(os.environ['HELD'] + '/lock.txt'); print('ready', flush=True); time.sleep(60)"
    script = hold if use == "open-file" else "import time; print('ready', flush=True); time.sleep(60)"
    argv = [sys.executable, "-u", "-c", script] + ([] if use == "open-file" else [str(path)])
    child = subprocess.Popen(argv, cwd=path if use == "cwd" else obj.repo, stdout=subprocess.PIPE, text=True,
        env={**os.environ, "HELD": str(path)})
    try:
        assert child.stdout.readline().strip() == "ready"
        evidence = obj.safety(record)
        assert not evidence["safe"] and any("process" in b or "runtime" in b for b in evidence["blockers"])
    finally:
        child.terminate()
        child.wait(timeout=10)


def test_explicit_disabled_settings_do_not_mutate(lifecycle):
    import worktree_lifecycle as lc
    obj = lifecycle
    write_json(obj.repo / ".claude/bootstrap.json", {"git_kit": {"worktrees": {"enabled": False}}})
    deliver(obj)
    disabled = lc.Lifecycle(obj.repo)
    assert disabled.status()["enabled"] is False
    with pytest.raises(ValueError, match="disabled"):
        disabled.maintain()
    assert not obj.namespace.exists()


def test_linux_runtime_arguments_block_retirement(tmp_path, monkeypatch):
    import worktree_safety as safety
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    process = tmp_path / "proc/1234"
    (process / "fd").mkdir(parents=True)
    (process / "cwd").symlink_to(tmp_path, target_is_directory=True)
    (process / "exe").symlink_to(Path(sys.executable).resolve())
    (process / "cmdline").write_bytes(b"node\0" + str(candidate / "server.js").encode() + b"\0")
    path_class = Path
    monkeypatch.setattr(safety, "Path", lambda value: tmp_path / "proc" if value == "/proc" else path_class(value))
    monkeypatch.setattr(safety.sys, "platform", "linux")
    monkeypatch.setattr(safety.os, "getuid", lambda: process.stat().st_uid, raising=False)
    assert any("runtime" in blocker for blocker in safety.path_processes(candidate))
    # Release callers (release_callers) are excluded; nothing else is.
    assert safety.path_processes(candidate, exclude={1234}) == []


@pytest.mark.parametrize("case", ["outside", "no_remote", "ambiguous_remote", "unconfigured", "disabled", "disabled_invalid"])
def test_quiet_hook_ignores_repositories_without_lifecycle(lifecycle, tmp_path, capsys, case):
    from worktree_cli import main

    repo = lifecycle.repo
    if case == "outside":
        repo = tmp_path
    elif case == "no_remote":
        git(repo, "remote", "remove", "origin")
    elif case == "ambiguous_remote":
        git(repo, "remote", "rename", "origin", "first")
        git(repo, "remote", "add", "second", "https://example.test/other.git")
    elif case == "unconfigured":
        (repo / ".claude/bootstrap.json").unlink()
    else:
        config = {"enabled": False}
        if case == "disabled_invalid":
            config["pool"] = "invalid"
            write_json(Path.home() / ".claude/bootstrap.json", {"git_kit": {"worktrees": {"disk_floor_percent": "invalid"}}})
        write_json(repo / ".claude/bootstrap.json", {"git_kit": {"worktrees": config}})
    assert main(["--repo", str(repo), "pool", "refill", "--background", "--quiet-if-off"]) == 0
    assert capsys.readouterr() == ("", "")
    assert not lifecycle.requests


@pytest.mark.parametrize("invalid", [False, True])
def test_quiet_hook_checks_enabled_repositories(lifecycle, capsys, invalid):
    from worktree_cli import main

    if invalid:
        write_json(lifecycle.repo / ".claude/bootstrap.json", {"git_kit": {"worktrees": {"enabled": True, "pool": "invalid"}}})
    code = main(["pool", "refill", "--repo", str(lifecycle.repo), "--background", "--quiet-if-off"])
    out, err = capsys.readouterr()
    if invalid:
        assert code == 2 and "git-kit worktrees:" in err and not out
    else:
        assert code == 0 and json.loads(out)["outcome"] == "requested" and not err


@pytest.mark.parametrize("same_owner", [False, True])
def test_linux_inaccessible_fds_only_block_same_uid(tmp_path, monkeypatch, same_owner):
    from types import SimpleNamespace
    import worktree_safety as safety

    process = tmp_path / "proc/1234"
    (process / "fd").mkdir(parents=True)
    (process / "cmdline").write_bytes(b"other-process\0")
    original_iterdir, original_stat = Path.iterdir, Path.stat

    def iterdir(path):
        if path == process / "fd":
            raise PermissionError("fd access denied")
        return original_iterdir(path)

    def stat(path, *args, **kwargs):
        if path == process:
            return SimpleNamespace(st_uid=1000 if same_owner else 2000)
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "iterdir", iterdir)
    monkeypatch.setattr(Path, "stat", stat)
    monkeypatch.setattr(safety, "Path", lambda value: tmp_path / "proc" if value == "/proc" else Path(value))
    monkeypatch.setattr(safety.sys, "platform", "linux")
    monkeypatch.setattr(safety.os, "getuid", lambda: 1000, raising=False)
    blockers = safety.path_processes(tmp_path / "candidate")
    if same_owner:
        assert len(blockers) == 1 and "uncertain process 1234" in blockers[0]
    else:
        assert blockers == []


@pytest.mark.parametrize("layer", ["user", "user-local", "project", "project-local"])
def test_lifecycle_root_uses_base_layered_settings(lifecycle, layer):
    import worktree_lifecycle as lc

    obj = lifecycle
    directory = Path.home() / ".claude" if layer.startswith("user") else obj.repo / ".claude"
    target = directory / ("bootstrap.local.json" if layer.endswith("local") else "bootstrap.json")
    payload = json.loads(target.read_text()) if target.exists() else {}
    payload.setdefault("git_kit", {}).setdefault("worktrees", {})["root"] = "~/custom-worktrees"
    write_json(target, payload)
    configured = lc.Lifecycle(obj.repo)
    assert configured.namespace == Path.home() / "custom-worktrees/remote"
    configured.maintain()
    assert Path(configured.read_records()[0]["path"]).is_relative_to(configured.namespace)


def test_configure_apply_uses_approved_root_immediately(lifecycle):
    obj = lifecycle
    config = {**obj.settings.raw, "root": "~/approved-worktrees"}
    obj.configure(config)
    assert obj.namespace == Path.home() / "approved-worktrees/remote"
    obj.maintain()
    assert Path(obj.read_records()[0]["path"]).is_relative_to(obj.namespace)


@pytest.mark.parametrize("redirect", [False, True])
def test_lifecycle_state_uses_plugin_data_home(lifecycle, tmp_path, monkeypatch, redirect):
    import worktree_lifecycle as lc

    base = Path.home() / ".claude/plugins/data"
    if redirect:
        base = tmp_path / "redirected-data"
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(base))
    else:
        monkeypatch.delenv("CLAUDE_BOOTSTRAP_DATA_ROOT", raising=False)
    obj = lc.Lifecycle(lifecycle.repo)
    assert obj.state == base / "plugins-kit/git-kit/worktrees/remote"
    obj.maintain()
    assert (obj.state / "namespace.json").is_file()
    record = obj.read_records()[0]
    assert (obj.state / "records" / f"{record['id']}.json").is_file()
    assert (obj.state / "logs" / f"{record['id']}.log").is_file()
    assert (obj.state / "claim.lock").is_file()
    assert not (obj.namespace / ".state").exists()
    clone = obj.repo.parent / "other-clone"
    git(obj.repo, "clone", "-b", "main", str(obj.repo.parent / "remote.git"), str(clone))
    assert lc.Lifecycle(clone).state == obj.state


@pytest.mark.parametrize("missing", ["absent", "old_module", "old_symbol"])
def test_install_inventory_import_failure_is_diagnosed(lifecycle, capsys, monkeypatch, missing):
    import builtins
    from types import ModuleType
    from worktree_config import require_install

    real_import = builtins.__import__

    def importing(name, *args, **kwargs):
        if name == "bootstrap_lib.marketplace_lifecycle":
            if missing == "old_symbol":
                module = ModuleType(name)
                module.InventoryError = RuntimeError
                return module
            exc = ModuleNotFoundError("test missing inventory")
            exc.name = "bootstrap_lib" if missing == "absent" else name
            raise exc
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", importing)
    with pytest.raises(SystemExit) as error:
        require_install(lifecycle.repo)
    assert error.value.code == 3
    out, err = capsys.readouterr()
    assert not out and "Traceback" not in err
    if missing == "absent":
        assert "not provisioned" in err and "too old" not in err
    else:
        assert "too old" in err and "plugin_installs" in err and "claude plugin update bootstrap@plugins-kit" in err


def test_proposal_covers_each_tracked_npm_lockfile(lifecycle):
    obj = lifecycle
    lockfiles = ["package-lock.json", "tools/package-lock.json", "apps/client/package-lock.json", "apps-client/package-lock.json"]
    for name in lockfiles:
        path = obj.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
        git(obj.repo, "add", name)
    git(obj.repo, "commit", "-qm", "npm lockfiles")
    (obj.repo / "relay").mkdir()
    (obj.repo / "relay/package-lock.json").write_text("{}")  # Untracked files cannot become rerun inputs.
    proposal = obj.configure()["proposal"]
    setup = {step["id"]: step for step in proposal["pool"]["setup"]}
    reruns = proposal["pool"]["rerun_files"]
    assert set(reruns) == set(lockfiles)
    assert len(setup) == len(lockfiles) + 1
    for name in lockfiles:
        assert len(reruns[name]) == 1
        step = setup[reruns[name][0]]
        prefix = Path(name).parent.as_posix()
        assert step["argv"] == ["npm", "ci", *(["--prefix", prefix] if prefix != "." else [])]
        assert step["recreate"] == [(Path(name).parent / "node_modules").as_posix()]
    from worktree_config import validate_config
    validate_config(proposal, obj.repo)


@pytest.mark.parametrize("scope", ["user", "project", "absent"])
def test_lifecycle_user_install_scenarios(lifecycle, scope):
    from worktree_config import require_install

    registry = Path.home() / ".claude/plugins/installed_plugins.json"
    payload = json.loads(registry.read_text())
    if scope == "absent":
        payload["plugins"] = {}
        write_json(Path.home() / ".claude/settings.json", {})
    elif scope == "project":
        record = payload["plugins"]["git-kit@plugins-kit"][0]
        record.update(scope="project", projectPath=str(lifecycle.repo))
        write_json(Path.home() / ".claude/settings.json", {})
        write_json(lifecycle.repo / ".claude/settings.json", {"enabledPlugins": {"git-kit@plugins-kit": True}})
    write_json(registry, payload)
    if scope == "user":
        require_install(lifecycle.repo)
    else:
        with pytest.raises(ValueError, match="install git-kit at user level"):
            require_install(lifecycle.repo)


def test_a_build_that_failed_in_ready_is_recycled_in_place(lifecycle, monkeypatch):
    """Trigger: path-bound setup failed after the build moved to ready/ (A-CharacterAdapter, 2026-12-01).

    Revert relocate's same-path return -> the next maintenance raises "Claim destination already exists" (red).
    """
    import worktree_lifecycle as lc

    obj = lifecycle
    real_setup = lc.Lifecycle.setup
    calls = []

    def failing_second_setup(self, record, selected, config):
        calls.append(record["id"])
        if len(calls) == 2:  # the path-bound pass, after the move to ready/
            raise ValueError("bootstrap: Operation not permitted")
        return real_setup(self, record, selected, config)

    monkeypatch.setattr(lc.Lifecycle, "setup", failing_second_setup)
    first = obj.maintain()
    [record] = obj.read_records()
    assert record["state"] == "failed" and Path(record["path"]).parent.name == "ready"
    assert first["failures"] and first["built"] == []
    monkeypatch.setattr(lc.Lifecycle, "setup", real_setup)

    second = obj.maintain()

    assert obj.get(record["id"])["state"] == "ready"
    assert second["recycled"] == [record["id"]] and not second.get("failures")


def test_a_failing_build_environment_never_stops_maintenance_or_grows_the_pool(lifecycle, monkeypatch):
    """Revert the per-record catch in maintain -> maintain raises and nothing else runs (red)."""
    import worktree_lifecycle as lc

    obj = lifecycle

    def always_fails(self, record, selected, config):
        raise ValueError("bootstrap: Operation not permitted")

    monkeypatch.setattr(lc.Lifecycle, "setup", always_fails)
    for _ in range(3):
        result = obj.maintain()
        assert result["outcome"] == "failed" and result["failures"]
    assert len(obj.read_records()) <= obj.settings.config.pool.size


def parked_with_dead_holder(obj, monkeypatch, agent: str) -> dict:
    """A claimed worktree with work, whose holder session ended: it is parked, files preserved (the reported route)."""
    import worktree_safety as safety

    obj.maintain()
    taken = obj.take(agent, "s", process=holder())
    path = Path(taken["path"])
    (path / "work").write_text("committed, never on the upstream")  # keeps it parked, as the reported ones were
    git(path, "add", "work")
    git(path, "commit", "-qm", "work")
    with monkeypatch.context() as patch:
        patch.setattr(safety, "holder_state", lambda identity: "dead")
        obj.maintain()
    assert obj.get(taken["id"])["state"] == "parked"
    return taken


def test_a_parked_worktree_removed_outside_the_lifecycle_is_retired_and_deletes_nothing(lifecycle, monkeypatch):
    """Trigger: a raw git worktree remove of a parked worktree (A-CharacterAdapter, 2026-12-01).

    Revert the generalized absent check in worktree_retirement.evidence -> the record stays parked with
    "removal failed: ... cannot change to" (red).
    """
    obj = lifecycle
    taken = parked_with_dead_holder(obj, monkeypatch, "raw-removed")
    git(obj.repo, "worktree", "remove", taken["path"])

    obj.maintain()

    record = obj.get(taken["id"])
    assert record["state"] == "removed", record
    assert record["safety"]["reason"] == "directory and Git registration already removed outside the lifecycle"


def test_a_missing_directory_git_still_registers_names_the_prune(lifecycle, monkeypatch):
    import shutil

    obj = lifecycle
    taken = parked_with_dead_holder(obj, monkeypatch, "rm-rf")
    shutil.rmtree(taken["path"])

    obj.maintain()

    record = obj.get(taken["id"])
    assert record["state"] == "parked"
    assert any("Git still registers it" in b and "worktree prune" in b for b in record["safety"]["blockers"]), record
    git(obj.repo, "worktree", "prune")
    obj.maintain()
    assert obj.get(taken["id"])["state"] == "removed"


def test_a_push_branch_named_in_delivery_refs_proves_delivery(lifecycle):
    """Trigger: a session pushes to its project branch (Afterplay: origin/christina) before upstream.

    Revert the delivery_refs filter in worktree_safety.inspect -> release refuses the pushed work (red).
    Revert delivery_refs from worktrees.resolve_settings' known keys -> the fresh Lifecycle raises (red).
    """
    import worktree_lifecycle as lc

    obj = lifecycle
    obj.maintain()
    taken = obj.take("push-branch", "s", process=holder())
    path = Path(taken["path"])
    (path / "work").write_text("pushed to the project branch")
    git(path, "add", "work")
    git(path, "commit", "-qm", "work")
    git(path, "push", "origin", "HEAD:refs/heads/christina")
    (path / "more").write_text("never pushed")
    git(path, "add", "more")
    git(path, "commit", "-qm", "more")
    write_json(Path.home() / ".claude/bootstrap.local.json",
               {"git_kit": {"worktrees": {"delivery_refs": {obj.namespace.name: ["origin/christina"]}}}})
    obj = lc.Lifecycle(obj.repo)  # as each CLI call does: settings are read with the user entry present

    with pytest.raises(ValueError, match="commits outside fresh upstream"):
        obj.release(taken["claim"])  # the last commit is on no named ref

    git(path, "push", "origin", "HEAD:refs/heads/christina")
    assert obj.release(taken["claim"])["state"] == "released"


def test_delivery_refs_are_off_by_default_and_validated(lifecycle):
    from worktree_config import check_delivery_ref

    obj = lifecycle
    assert obj.delivery_refs() == []
    assert check_delivery_ref("origin/*") == "origin/*"
    for bad in ("origin", "/main", "or*gin/x", "origin/../main", "origin/a b"):
        with pytest.raises(ValueError, match="remote/branch"):
            check_delivery_ref(bad)
    config = obj.settings.raw
    config["pool"]["delivery_refs"] = ["origin/*"]
    deliver(obj, config)
    import worktree_lifecycle as lc
    assert lc.Lifecycle(obj.repo).delivery_refs() == ["origin/*"]


def test_a_build_that_times_out_in_worktree_add_leaves_no_partial_tree(lifecycle, monkeypatch):
    """Trigger: jade-star and lark-bough (Afterplay, 2026-12-08 and 2026-12-10). `git worktree add` timed out
    under load; the tree stayed on disk, locked "initializing" with an empty index, and nothing removed it.

    Revert the partial-tree removal in prepare -> the tree and its registration stay (red).
    """
    import worktree_lifecycle as lc

    obj = lifecycle
    real_git = lc.wt.git

    def add_then_time_out(repo, *args, env=None, **kwargs):
        output = real_git(repo, *args, env=env)
        if args[:2] == ("worktree", "add"):
            raise subprocess.TimeoutExpired(["git", *args], 120)
        return output

    monkeypatch.setattr(lc.wt, "git", add_then_time_out)
    result = obj.maintain()
    monkeypatch.setattr(lc.wt, "git", real_git)

    assert result["failures"]
    [record] = [*obj.read_records(), *obj.read_archive()]  # a removed record is archived (#57)
    assert record["state"] == "removed" and record["error"]["step"] == "git worktree add"
    assert not Path(record["path"]).exists()
    assert str(Path(record["path"]).resolve()) not in git(obj.repo, "worktree", "list", "--porcelain")
    assert obj.maintain()["built"]  # the pool refills on the next run


def test_each_build_uses_the_upstream_current_when_it_starts(lifecycle, monkeypatch):
    """Trigger: jade-star (Afterplay, 2026-12-10 16:39) was built from 19730b, the upstream of about 15:30,
    so it missed sparse_exclude pushed at 15:45. One maintenance run reused its first fetch for every build.

    Revert the per-build fetch in prepare -> the build uses the first commit (red).
    """
    obj = lifecycle
    obj.initialize()
    obj._operation_upstreams = {}  # one long operation, as a refill run is
    first = obj.clone_upstream(obj.source()).commit  # its first fetch, before the push
    clone = obj.repo.parent / "pusher"
    git(obj.repo.parent, "clone", "-q", str(obj.repo.parent / "remote.git"), str(clone))
    (clone / "new.txt").write_text("new", encoding="utf-8")
    git(clone, "add", "new.txt")
    git(clone, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "new")
    git(clone, "push", "-q", "origin", "HEAD:main")
    pushed = git(clone, "rev-parse", "HEAD")

    obj.maintain()

    [record] = obj.read_records()
    assert first != pushed and record["head"] == pushed


def test_reconcile_removes_a_partial_tree_left_by_an_earlier_failed_build(lifecycle, monkeypatch):
    """Trigger: jade-star (Afterplay, 2026-12-08). A build made before the partial-tree removal left its tree
    locked "initializing"; the failed record had no holder and no worker, and nothing reaped it.

    Revert the failed-build sweep in reconcile -> the tree and its registration stay (red).
    """
    import worktree_lifecycle as lc

    obj = lifecycle
    real_git = lc.wt.git

    def add_then_time_out(repo, *args, env=None, **kwargs):
        output = real_git(repo, *args, env=env)
        if args[:2] == ("worktree", "add"):
            raise subprocess.TimeoutExpired(["git", *args], 120)
        return output

    monkeypatch.setattr(lc.wt, "git", add_then_time_out)
    monkeypatch.setattr(lc.Lifecycle, "remove_partial_build", lambda self, record: False)  # an older version
    obj.maintain()
    monkeypatch.undo()
    [record] = obj.read_records()
    assert record["state"] == "failed" and Path(record["path"]).exists()

    obj.reconcile()

    [record] = [*obj.read_records(), *obj.read_archive()]  # a removed record is archived (#57)
    assert record["state"] == "removed"
    assert not Path(record["path"]).exists()
    assert str(Path(record["path"]).resolve()) not in git(obj.repo, "worktree", "list", "--porcelain")
