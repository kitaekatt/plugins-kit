"""User discard contracts. Run: uv run --extra dev pytest tests/git-kit/test_worktree_discard.py -q.

Triggers: explicit loss approval, stale proposals, holders, processes, ambiguous targets, sparse trees.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from test_worktree_lifecycle import git, holder, lifecycle
from test_worktree_recovery import park


def approve(proposal: dict) -> dict:
    return {**proposal, "user_direction": {"actor": "user", "id": proposal["id"],
            "text": "Discard the identified unfinished work in this worktree"}}


def test_discard_requires_targeted_user_direction(lifecycle) -> None:
    obj = lifecycle
    record = park(obj)
    path = Path(record["path"])
    (path / "local.secret").write_text("unique ignored loss", encoding="utf-8")
    proposal = obj.discard(record["id"])["proposal"]
    assert path.exists() and obj.get(record["id"])["state"] == "parked"
    assert "unfinished" in proposal["lost_work"]["untracked"]
    assert "local.secret" in proposal["lost_work"]["ignored"]
    with pytest.raises(ValueError, match="user direction"):
        obj.discard(record["id"], approved=proposal, force=True)
    for direction in ({"actor": "agent", "id": record["id"], "text": "discard"},
                      {"actor": "user", "id": "different", "text": "discard"},
                      {"actor": "user", "id": record["id"], "text": ""}):
        with pytest.raises(ValueError, match="user direction"):
            obj.discard(record["id"], approved={**proposal, "user_direction": direction})
        assert (path / "unfinished").exists()
    result = obj.discard(record["id"], approved=approve(proposal))
    assert result["state"] == "removed" and not path.exists()
    saved = obj.get(record["id"])["discard"]
    assert saved["outcome"] == "removed" and saved["user_direction"]["actor"] == "user"
    assert saved["proposal"]["lost_work"] == proposal["lost_work"]


@pytest.mark.parametrize("blocked", ["holder", "live", "uncertain", "ambiguous", "changed", "symlink"])
def test_discard_preserves_blocked_targets(lifecycle, blocked: str) -> None:
    obj = lifecycle
    record = park(obj)
    path = Path(record["path"])
    proposal = obj.discard(record["id"])["proposal"]
    if blocked == "holder":
        record["holder"] = {"agent": "owner", "session": "s", "claim": "c", **holder()}
        obj.save(record)
    elif blocked in {"live", "uncertain"}:
        record["processes"] = [holder() if blocked == "live" else {"pid": 1}]
        obj.save(record)
    elif blocked == "ambiguous":
        duplicate = copy.deepcopy(record)
        duplicate["id"] = "w-" + "a" * 32
        obj.save(duplicate)
    elif blocked == "changed":
        # Same filename and size: content, not just status, binds the proposal.
        (path / "unfinished").write_text("WORK to recover", encoding="utf-8")
    else:
        moved = path.with_name("outside")
        path.rename(moved)
        path.symlink_to(moved, target_is_directory=True)
    with pytest.raises(ValueError, match="holder|process|[Aa]mbiguous|changed|symlink"):
        obj.discard(record["id"], approved=approve(proposal), force=True)
    assert (path / "unfinished").exists()
    assert obj.get(record["id"])["state"] == "parked"


def test_discard_preserves_changed_index(lifecycle) -> None:
    obj = lifecycle
    record = park(obj)
    path = Path(record["path"])
    original = (path / "lock.txt").read_text()
    (path / "lock.txt").write_text("first staged version", encoding="utf-8")
    git(path, "add", "lock.txt")
    (path / "lock.txt").write_text(original, encoding="utf-8")
    proposal = obj.discard(record["id"])["proposal"]
    (path / "lock.txt").write_text("second staged version", encoding="utf-8")
    git(path, "add", "lock.txt")
    (path / "lock.txt").write_text(original, encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        obj.discard(record["id"], approved=approve(proposal))
    assert git(path, "show", ":lock.txt") == "second staged version"


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_discard_refuses_hidden_tracked_work(lifecycle, flag: str) -> None:
    obj = lifecycle
    record = park(obj)
    path = Path(record["path"])
    git(path, "update-index", flag, "lock.txt")
    (path / "lock.txt").write_text("hidden unique work", encoding="utf-8")
    with pytest.raises(ValueError, match="[Aa]mbiguous"):
        obj.discard(record["id"])
    assert (path / "lock.txt").read_text() == "hidden unique work"


def sparse_parked(obj) -> tuple[dict, Path]:
    """A parked tree made sparse by hand, as pool.sparse_exclude builds and older trees were converted."""
    record = park(obj)
    path = Path(record["path"])
    (path / "research").mkdir()
    (path / "research/big.txt").write_text("large", encoding="utf-8")
    git(path, "add", "research")
    git(path, "commit", "-qm", "research")
    git(path, "sparse-checkout", "set", "--no-cone", "/*", "!/research")  # the pool form
    assert not (path / "research").exists()
    assert "S research/big.txt" in git(path, "ls-files", "-t").splitlines()
    return record, path


def test_discard_accepts_skip_worktree_that_its_sparse_patterns_exclude(lifecycle) -> None:
    """Trigger: every pool tree built with sparse_exclude carries skip-worktree bits on the excluded paths."""
    obj = lifecycle
    record, path = sparse_parked(obj)
    proposal = obj.discard(record["id"])["proposal"]
    assert "unfinished" in proposal["lost_work"]["untracked"]
    result = obj.discard(record["id"], approved=approve(proposal))
    assert result["state"] == "removed" and not path.exists()


def test_discard_refuses_skip_worktree_the_sparse_patterns_include(lifecycle) -> None:
    """Trigger: a skip-worktree bit on an included path is not a sparse exclusion, even when the file is absent."""
    obj = lifecycle
    record, path = sparse_parked(obj)
    git(path, "update-index", "--skip-worktree", "lock.txt")
    (path / "lock.txt").unlink()
    with pytest.raises(ValueError, match="sparse patterns include"):
        obj.discard(record["id"])
    assert obj.get(record["id"])["state"] == "parked"


@pytest.mark.parametrize("hidden", ["included-skip", "assume-unchanged", "excluded-on-disk"])
def test_discard_refuses_hidden_work_in_a_sparse_tree(lifecycle, hidden: str) -> None:
    obj = lifecycle
    record, path = sparse_parked(obj)
    # Git keeps a skip-worktree bit on a present file only with this setting; then status cannot see the change.
    git(path, "config", "sparse.expectFilesOutsideOfPatterns", "true")
    if hidden == "included-skip":
        git(path, "update-index", "--skip-worktree", "lock.txt")
        target = path / "lock.txt"
    elif hidden == "assume-unchanged":
        git(path, "update-index", "--assume-unchanged", "lock.txt")
        target = path / "lock.txt"
    else:
        (path / "research").mkdir()
        target = path / "research/big.txt"
    target.write_text("hidden unique work", encoding="utf-8")
    with pytest.raises(ValueError, match="[Aa]mbiguous"):
        obj.discard(record["id"])
    assert target.read_text(encoding="utf-8") == "hidden unique work"
    assert obj.get(record["id"])["state"] == "parked"


def test_discard_lists_an_excluded_file_restored_on_disk(lifecycle) -> None:
    """By default Git clears the skip-worktree bit of a present file, so the change is visible work."""
    obj = lifecycle
    record, path = sparse_parked(obj)
    (path / "research").mkdir()
    (path / "research/big.txt").write_text("restored work", encoding="utf-8")
    proposal = obj.discard(record["id"])["proposal"]
    assert "research/big.txt" in proposal["lost_work"]["tracked_status"]


def test_discard_records_outcome_after_remove_crash(lifecycle) -> None:
    obj = lifecycle
    record = park(obj)
    proposal = obj.discard(record["id"])["proposal"]
    record = obj.get(record["id"])
    direction = approve(proposal)["user_direction"]
    record["discard"].update(user_direction=direction, outcome="applying")
    obj.transition(record, "discard", "remove")
    git(obj.repo, "worktree", "remove", "--force", record["path"])
    obj.maintain()
    removed = obj.get(record["id"])
    assert removed["state"] == "removed"
    assert removed["discard"]["outcome"] == "removed"
    assert removed["discard"]["user_direction"] == direction


def test_large_discard_proposal_round_trips_and_binds_every_file(lifecycle) -> None:
    """Trigger: a stored proposal keeps a sample of a long list; the fingerprint still covers every file."""
    import json

    obj = lifecycle
    record = park(obj)
    path = Path(record["path"])
    for index in range(30):
        (path / f"loose-{index:02}.txt").write_text("loss", encoding="utf-8")
    proposal = obj.discard(record["id"])["proposal"]
    untracked = proposal["lost_work"]["untracked"]
    assert untracked["count"] == 31 and "loose-29.txt" not in untracked["sample"]
    assert obj.get(record["id"])["discard"]["proposal"] == proposal
    # A file outside the stored sample still changes the inventory.
    (path / "loose-29.txt").write_text("LOSS", encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        obj.discard(record["id"], approved=approve(proposal))
    assert (path / "loose-29.txt").read_text() == "LOSS"
    proposal = obj.discard(record["id"])["proposal"]
    # The approval arrives as a JSON file.
    result = obj.discard(record["id"], approved=json.loads(json.dumps(approve(proposal))))
    assert result["state"] == "removed" and not path.exists()
