"""Worktrees of a source clone that git-kit never recorded.

Run: uv run --extra dev pytest tests/git-kit/test_worktree_unrecorded.py -q.
Triggers: a raw `git worktree add`, a Claude app `.claude/worktrees/` directory or another tool
created a worktree with no record; the maintenance pass must record and park it.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from test_worktree_lifecycle import git, holder, lifecycle  # noqa: F401


def raw(obj, name: str, *, agent: bool = False, age: float = 7200) -> Path:
    """A worktree made by plain Git, old enough to leave its start-up grace."""
    path = obj.repo / ".claude/worktrees" / name if agent else obj.namespace / name
    path.parent.mkdir(parents=True, exist_ok=True)
    git(obj.repo, "worktree", "add", "-b", name, str(path), "origin/main")
    stamp = time.time() - age
    os.utime(path / ".git", (stamp, stamp))
    return path


def records_at(obj, path: Path) -> list[dict]:
    return [r for r in [*obj.read_records(), *obj.read_archive()] if r["path"] == str(path)]


def test_maintenance_parks_unrecorded_worktrees_and_keeps_their_files(lifecycle) -> None:
    obj = lifecycle
    obj.maintain()
    dirty = raw(obj, "raw-dirty")
    agent = raw(obj, "raw-agent", agent=True)
    (dirty / "unfinished").write_text("keep", encoding="utf-8")
    (agent / "unfinished").write_text("keep", encoding="utf-8")

    result = obj.maintain()
    assert {row["path"] for row in result["unrecorded"]["adopted"]} == {str(dirty), str(agent)}
    for path in (dirty, agent):
        record, = records_at(obj, path)
        assert record["state"] == "parked" and record["holder"] is None
        assert any("uncommitted" in blocker for blocker in record["safety"]["blockers"])
        assert (path / "unfinished").read_text(encoding="utf-8") == "keep"
    assert obj.maintain()["unrecorded"]["adopted"] == []  # Idempotent: one record each.
    assert len(records_at(obj, dirty)) == 1 and (dirty / "unfinished").exists()


def test_clean_unrecorded_worktree_leaves_by_the_normal_safety_proof(lifecycle) -> None:
    obj = lifecycle
    obj.maintain()
    clean = raw(obj, "raw-clean")
    obj.maintain()
    record, = records_at(obj, clean)
    assert record["state"] == "removed" and not clean.exists()
    assert record["migration"]["unrecorded"] is True and "raw-clean" not in git(obj.repo, "worktree", "list")


def test_young_unrecorded_worktree_is_left_for_a_later_pass(lifecycle) -> None:
    obj = lifecycle
    obj.maintain()
    young = raw(obj, "raw-young", age=5)
    result = obj.maintain()
    assert result["unrecorded"]["deferred"] == [str(young)] and not records_at(obj, young) and young.exists()


def test_recorded_worktree_is_not_adopted_again(lifecycle) -> None:
    obj = lifecycle
    obj.maintain()
    taken = obj.take("holder-agent", "s", process=holder())
    result = obj.maintain()
    assert taken["path"] not in {row["path"] for row in result["unrecorded"]["adopted"]}
    assert len(records_at(obj, Path(taken["path"]))) == 1
