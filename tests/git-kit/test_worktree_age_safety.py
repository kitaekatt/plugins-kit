"""Age retirement must honor preservation locks and ordinary Git safety."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import worktree_age as age
import worktree_lifecycle as lifecycle
import worktrees as wt


@pytest.fixture
def aged_checkout(git_repo, tmp_path):
    git_repo.commit_file("tracked.txt", "committed\n")
    git_repo.commit_file(".gitignore", "private.txt\n")
    path = tmp_path / "checkout"
    git_repo.git("worktree", "add", "--detach", str(path), "HEAD")
    admin = Path(wt.git(path, "rev-parse", "--absolute-git-dir"))
    entry = next(row for row in wt.records(git_repo.path) if Path(row["worktree"]) == path)
    obj = SimpleNamespace(state=tmp_path / "state")
    return obj, git_repo.path, entry, admin, age.checkout_created_at(admin), [], []


def test_locked_checkout_retains_ignored_data_without_side_effects(aged_checkout, monkeypatch):
    obj, source, entry, admin, *_ = aged_checkout
    path = Path(entry["worktree"])
    (path / "private.txt").write_text("keep local data")
    wt.git(source, "worktree", "lock", "--reason", "unfinished", str(path))
    # The registration snapshot predates the lock; the on-disk lock must win.
    with pytest.raises(ValueError, match="locked"):
        age._retire(*aged_checkout)
    assert (path / "private.txt").read_text() == "keep local data"
    assert not obj.state.exists()
    assert not wt.git(source, "for-each-ref", "refs/git-kit/recovery")


def test_locked_snapshot_refuses_even_if_lock_disappears(aged_checkout):
    aged_checkout[2]["locked"] = "unfinished"
    with pytest.raises(ValueError, match="locked"):
        age._retire(*aged_checkout)
    assert Path(aged_checkout[2]["worktree"]).exists()


@pytest.mark.parametrize("kind", ["tracked", "untracked"])
def test_dirty_checkout_is_not_force_removed(aged_checkout, kind):
    path = Path(aged_checkout[2]["worktree"])
    file = path / ("tracked.txt" if kind == "tracked" else "untracked.txt")
    file.write_text("unfinished work")
    with pytest.raises(subprocess.CalledProcessError):
        age._retire(*aged_checkout)
    assert file.read_text() == "unfinished work"


def test_lock_created_while_writing_receipt_blocks_removal(aged_checkout, monkeypatch):
    obj, source, entry, *_ = aged_checkout
    path = Path(entry["worktree"])
    write = lifecycle.atomic_json

    def lock_then_write(receipt, value):
        if value["state"] == "removing":
            wt.git(source, "worktree", "lock", str(path))
        write(receipt, value)

    monkeypatch.setattr(lifecycle, "atomic_json", lock_then_write)
    with pytest.raises(ValueError, match="locked"):
        age._retire(*aged_checkout)
    assert path.exists()


def test_git_refuses_lock_race_after_final_check(aged_checkout, monkeypatch):
    _, source, entry, *_ = aged_checkout
    path = Path(entry["worktree"])
    git = wt.git

    def lock_before_remove(repo, *args):
        if args[:2] == ("worktree", "remove"):
            git(source, "worktree", "lock", str(path))
        return git(repo, *args)

    monkeypatch.setattr(wt, "git", lock_before_remove)
    with pytest.raises(subprocess.CalledProcessError):
        age._retire(*aged_checkout)
    assert path.exists()


def test_clean_unlocked_checkout_can_still_retire(aged_checkout):
    result = age._retire(*aged_checkout)
    assert result["state"] == "removed"
    assert not Path(aged_checkout[2]["worktree"]).exists()
