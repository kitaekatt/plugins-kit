"""Stable pool checks. Run with pytest when managed preparation or claims change."""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock
from typing import TYPE_CHECKING, Any

import pytest

from test_worktree_lifecycle import deliver, git, holder, lifecycle, write_json  # noqa: F401

if TYPE_CHECKING:
    from worktree_config import Pool, Settings, Step
    from worktree_lifecycle import Lifecycle


def stable_pool(obj: Lifecycle, size: int = 1) -> None:
    config = obj.settings.raw
    config["pool"].update(stable_paths=True, size=size, build_workers=size)
    deliver(obj, config)


def test_prepare_and_recycle_spare_at_its_final_path(lifecycle: Lifecycle) -> None:
    stable_pool(lifecycle)
    lifecycle.maintain()
    record = lifecycle.read_records()[0]
    path = Path(record["path"])
    setup = record["setup"]["final_path_result"]
    assert path.parent == lifecycle.namespace
    assert path.name.replace("-", "").isalpha() and len(path.name.split("-")) == 2
    assert setup["path"] == str(path) == (path / "output/cwd").read_text(encoding="utf-8")

    claim = lifecycle.take("first-task", "session", process=holder())
    assert claim["path"] == str(path)
    assert "first-task" in claim["branch"]
    assert claim["setup"]["final_path_result"] == setup
    lifecycle.release(claim["claim"])
    lifecycle.maintain()
    later = lifecycle.take("second-task", "session", process=holder())
    assert later["path"] == str(path)
    assert later["setup"]["final_path_result"] == setup


def test_two_sessions_get_distinct_spares_and_branches(lifecycle: Lifecycle) -> None:
    from worktree_lifecycle import Lifecycle

    stable_pool(lifecycle, size=2)
    lifecycle.maintain()
    before = {row["path"] for row in lifecycle.read_records() if row["state"] == "ready"}

    def claim(agent: str) -> dict[str, Any]:
        return Lifecycle(lifecycle.repo).take(agent, f"session-{agent}", process=holder(), wait_seconds=0)

    with ThreadPoolExecutor(max_workers=2) as executor:
        claims = list(executor.map(claim, ("first-task", "second-task")))
    assert {row["path"] for row in claims} == before
    assert len({row["claim"] for row in claims}) == len({row["branch"] for row in claims}) == 2


def test_first_ready_spare_is_claimable_while_another_setup_waits(
    lifecycle: Lifecycle, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from worktree_cli import main
    from worktree_lifecycle import Lifecycle

    stable_pool(lifecycle, size=2)
    setup = lifecycle.setup
    waiting = Event()
    release_slow = Event()
    lock = Lock()
    slow_path: list[str] = []

    def wait_during_one_build(record: dict[str, Any], selected: list[Step], config: Pool) -> None:
        with lock:
            slow = not slow_path
            if slow:
                slow_path.append(record["path"])
        if slow:
            assert release_slow.wait(10), "test never let the slow build finish"
            raise ValueError("fixture setup failed")
        else:
            assert waiting.wait(10), "test never observed progress while nothing was ready"
        setup(record, selected, config)

    wait_for_spare = Lifecycle.wait_for_spare

    def signal_wait(obj: Lifecycle, deadline: float, progress: Callable[[str], None]) -> bool:
        def observe(message: str) -> None:
            if "waiting for a ready worktree" in message and "running" in message:
                waiting.set()
            progress(message)
        return wait_for_spare(obj, deadline, observe)

    monkeypatch.setattr(lifecycle, "setup", wait_during_one_build)
    monkeypatch.setattr(Lifecycle, "wait_for_spare", signal_wait)
    with ThreadPoolExecutor(max_workers=1) as worker:
        refill = worker.submit(lifecycle.maintain)
        try:
            assert main(["take", "--repo", str(lifecycle.repo), "--agent", "first-task",
                         "--session", "session", "--holder-pid", str(os.getpid())]) == 0
            captured = capsys.readouterr()
            assert "waiting for a ready worktree" in captured.err
            assert not refill.done()
            assert json.loads(captured.out)["path"] != slow_path[0]
        finally:
            release_slow.set()
        result = refill.result()
        assert result["outcome"] == "failed" and "fixture setup failed" in result["failures"][0]["reason"]
        damaged = next(row for row in lifecycle.read_records() if row["path"] == slow_path[0])
        assert damaged["state"] == "failed" and damaged["holder"] is None


def test_changed_input_is_refreshed_before_stable_handoff(lifecycle: Lifecycle) -> None:
    stable_pool(lifecycle)
    lifecycle.maintain()
    record = lifecycle.read_records()[0]
    lock = lifecycle.repo / "lock.txt"
    lock.write_text("two", encoding="utf-8")
    git(lifecycle.repo, "commit", "-qam", "new dependency")
    git(lifecycle.repo, "push", "origin", "main")

    claim = lifecycle.take("task", "session", process=holder())
    path = Path(claim["path"])
    assert claim["path"] == record["path"]
    assert (path / "deps-output/value").read_text(encoding="utf-8") == "two"
    assert claim["setup"]["selected"] == ["deps"]


def replace_setup(config: dict[str, Any], value: str) -> None:
    config["pool"]["setup"][0]["argv"] = [sys.executable, "-c",
        "from pathlib import Path; p=Path('deps-output'); p.mkdir(exist_ok=True); "
        f"(p/'value').write_text({value!r}, encoding='utf-8')"]


def publish_setup(source: Path, config: dict[str, Any], branch: str) -> str:
    write_json(source / ".claude/bootstrap.json", {"git_kit": {"worktrees": config}})
    git(source, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qam", "fresh setup")
    git(source, "push", "origin", f"HEAD:{branch}")
    return git(source, "rev-parse", "HEAD")


@pytest.mark.parametrize("operation", ["take", "maintain"])
def test_remote_only_setup_change_uses_fetched_manifest(lifecycle: Lifecycle, tmp_path: Path, operation: str) -> None:
    stable_pool(lifecycle)
    if operation == "take":
        lifecycle.maintain()
    previous = git(lifecycle.repo, "rev-parse", "origin/main")
    other = tmp_path / "publisher"
    git(lifecycle.repo, "clone", "--branch", "main", lifecycle.url, str(other))
    config = json.loads((other / ".claude/bootstrap.json").read_text(encoding="utf-8"))["git_kit"]["worktrees"]
    replace_setup(config, "setup from fresh upstream")
    config["pool"].update(size=2, build_workers=2)
    commit = publish_setup(other, config, "main")
    assert git(lifecycle.repo, "rev-parse", "origin/main") == previous

    if operation == "take":
        records = [lifecycle.take("task", "session", process=holder(), wait_seconds=0)]
    else:
        assert lifecycle.maintain()["outcome"] == "complete"
        records = lifecycle.read_records()
        assert len(records) == 2 and all(row["state"] == "ready" for row in records)
    for record in records:
        path = Path(record["path"])
        assert git(path, "rev-parse", "HEAD") == commit
        assert (path / "deps-output/value").read_text(encoding="utf-8") == "setup from fresh upstream"


def test_parallel_preparations_use_each_source_settings(
    lifecycle: Lifecycle, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from worktree_lifecycle import Lifecycle

    stable_pool(lifecycle, size=2)
    publisher = tmp_path / "alternate"
    git(lifecycle.repo, "clone", "--branch", "main", lifecycle.url, str(publisher))
    config = json.loads((publisher / ".claude/bootstrap.json").read_text(encoding="utf-8"))["git_kit"]["worktrees"]
    git(publisher, "checkout", "-b", "alternate")
    config["pool"]["upstream"] = "origin/alternate"
    (publisher / "only-on-alternate.txt").write_text("alternate dependency input", encoding="utf-8")
    git(publisher, "add", "only-on-alternate.txt")
    config["pool"]["rerun_files"]["only-on-alternate.txt"] = ["deps"]
    replace_setup(config, "other source setup")
    alternate_commit = publish_setup(publisher, config, "alternate")

    obj = Lifecycle(lifecycle.repo)
    obj.initialize()
    records = []
    for source, revision in ((obj.repo, "origin/main"), (publisher, alternate_commit)):
        record = obj.new_record()
        record["repo"].update(source_clone=str(source), common_dir=str(source / ".git"))
        git(source, "worktree", "add", "--detach", record["path"], revision)
        obj.save(record)
        records.append(record)

    main_fetched, alternate_fetched = Event(), Event()
    original = obj.clone_upstream
    obj._operation_upstreams = {}
    original(obj.repo)

    def ordered_fetch(source: Path) -> Settings:
        if source == publisher:
            assert main_fetched.wait(10)
            result = original(source)
            alternate_fetched.set()
            return result
        result = original(source)
        main_fetched.set()
        assert alternate_fetched.wait(10)
        return result

    monkeypatch.setattr(obj, "clone_upstream", ordered_fetch)
    with ThreadPoolExecutor(max_workers=2) as executor:
        prepared = [executor.submit(obj.prepare, record, recycle=True) for record in records]
        for item in prepared:
            item.result()
    for record, expected in zip(records, ("one", "other source setup")):
        path = Path(record["path"])
        assert (path / "deps-output/value").read_text(encoding="utf-8") == expected
    assert "only-on-alternate.txt" not in records[0]["setup"]["inputs"]
    assert "only-on-alternate.txt" in records[1]["setup"]["inputs"]


def test_recycle_replaces_ignored_symlink_without_touching_its_target(lifecycle: Lifecycle, tmp_path: Path) -> None:
    stable_pool(lifecycle)
    ignore = lifecycle.repo / ".gitignore"
    with ignore.open("a", encoding="utf-8") as stream:
        stream.write("deps-output\n")
    git(lifecycle.repo, "commit", "-qam", "ignore replacement links too")
    git(lifecycle.repo, "push", "origin", "main")
    lifecycle.maintain()
    first = lifecycle.take("first-task", "session", process=holder())
    path = Path(first["path"])
    output = path / "deps-output"
    other = tmp_path / "other-checkout-dependencies"
    other.mkdir()
    (other / "value").write_text("preserve this other checkout", encoding="utf-8")
    shutil.rmtree(output)
    output.symlink_to(other, target_is_directory=True)

    assert lifecycle.release(first["claim"])["state"] == "released"
    assert lifecycle.maintain()["outcome"] == "complete"
    assert lifecycle.take("second-task", "session", process=holder())["path"] == str(path)
    assert not output.is_symlink()
    assert (output / "value").read_text(encoding="utf-8") == "one"
    assert (other / "value").read_text(encoding="utf-8") == "preserve this other checkout"


def test_failed_refresh_leaves_no_claim_on_stable_spare(lifecycle: Lifecycle, monkeypatch: pytest.MonkeyPatch) -> None:
    stable_pool(lifecycle)
    lifecycle.maintain()
    (lifecycle.repo / "lock.txt").write_text("two", encoding="utf-8")
    git(lifecycle.repo, "commit", "-qam", "changed dependency")
    git(lifecycle.repo, "push", "origin", "main")

    def fail_refresh(record: dict[str, Any], selected: list[Step], config: Pool) -> None:
        lifecycle.transition(record, "take", "setup:deps")
        raise ValueError("fixture refresh failed")

    monkeypatch.setattr(lifecycle, "setup", fail_refresh)
    with pytest.raises(ValueError, match="failed before handoff.*fixture refresh failed.*log"):
        lifecycle.take("task", "session", process=holder(), wait_seconds=0)
    [record] = lifecycle.read_records()
    assert record["holder"] is None and record["state"] == "failed"
    assert record["error"]["step"] == "setup:deps"


def test_managed_checkout_hook_can_lock_claims(lifecycle: Lifecycle, monkeypatch: pytest.MonkeyPatch) -> None:
    import worktree_pool

    stable_pool(lifecycle)
    hook = lifecycle.repo / ".git/hooks/post-checkout"
    probe = hook.parent / "check_claim_lock.py"
    probe.write_text(
        "import os, sys\nfrom pathlib import Path\n"
        "sys.path.insert(0, sys.argv[1])\nfrom worktree_pool import _file_lock\n"
        "assert os.environ['GIT_KIT_MANAGES_SETUP'] == '1'\n"
        "with _file_lock(Path(sys.argv[2]), blocking=False) as held:\n"
        "    assert held, 'Git checkout prevented the project hook inspecting claims'\n",
        encoding="utf-8",
    )
    hook.write_text('#!/bin/sh\nexec "$TEST_INTERPRETER" "$TEST_PROBE" "$TEST_SCRIPTS" "$TEST_CLAIM_LOCK"\n',
                    encoding="utf-8")
    hook.chmod(0o755)
    monkeypatch.setenv("TEST_INTERPRETER", sys.executable)
    monkeypatch.setenv("TEST_PROBE", str(probe))
    monkeypatch.setenv("TEST_SCRIPTS", str(Path(worktree_pool.__file__).parent))
    monkeypatch.setenv("TEST_CLAIM_LOCK", str(lifecycle.state / "claim.lock"))

    result = lifecycle.maintain()
    assert result["outcome"] == "complete", result
    assert lifecycle.take("task", "session", process=holder())["id"] == result["built"][0]


def test_stable_take_refusal_does_not_call_the_agent_the_folder(lifecycle: Lifecycle) -> None:
    stable_pool(lifecycle)
    lifecycle.maintain()
    claim = lifecycle.take("first-task", "session", process=holder())
    # The folder is the spare's permanent directory, not the agent ID.
    assert Path(claim["path"]).name != "first-task"
    with pytest.raises(ValueError, match="already holds a claim") as refused:
        lifecycle.take("first-task", "other-session", process=holder())
    message = str(refused.value)
    assert "folder name" not in message
    assert "returned path" in message
    assert "unique" in message and "--agent" in message


def test_take_prints_the_path_on_stderr_and_json_alone_on_stdout(
    lifecycle: Lifecycle, capsys: pytest.CaptureFixture[str],
) -> None:
    from worktree_cli import main

    stable_pool(lifecycle)
    lifecycle.maintain()
    capsys.readouterr()
    assert main(["take", "--repo", str(lifecycle.repo), "--agent", "first-task",
                 "--session", "session", "--holder-pid", str(os.getpid())]) == 0
    captured = capsys.readouterr()
    path = json.loads(captured.out)["path"]
    assert captured.err.rstrip("\n").splitlines()[-1] == f"git-kit worktrees: worktree path: {path}"
