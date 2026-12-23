"""Run: uv run --extra dev pytest tests/git-kit/test_worktree_windows.py -q.

Trigger: a change to worktree_windows, worktree_safety.path_processes or
descendant_processes, or to the handling of linked ignored folders.
Real processes, folders and junctions: a double would hide what NTFS reports.
Every path is a fixture.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

import worktree_safety as safety

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows directory use and junctions")

WAIT = "print('ready', flush=True); import sys; sys.stdin.read()"


@contextmanager
def running(code: str, *, cwd: Path):
    """A child that runs ``code``, reports ready, then waits until its stdin closes.

    The base interpreter: a venv python.exe starts a second process.
    """
    child = subprocess.Popen([sys._base_executable, "-c", f"{code}\n{WAIT}"], cwd=cwd, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert child.stdout.readline().strip() == "ready"
        yield child
    finally:
        child.stdin.close()
        child.wait(timeout=30)
        child.stdout.close()


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    path = tmp_path / "worktree"
    (path / "deep/er").mkdir(parents=True)
    (path / "deep/er/file.txt").write_text("x")
    (path / "top.txt").write_text("x")
    return path


def test_unused_directory_has_no_blockers_and_stays_unchanged(tree: Path) -> None:
    before = sorted((str(p), p.stat().st_ino) for p in tree.rglob("*"))
    assert safety.path_processes(tree) == []
    assert sorted((str(p), p.stat().st_ino) for p in tree.rglob("*")) == before


@pytest.mark.parametrize("use", ["root-cwd", "nested-cwd", "open-file", "delete-sharing-file", "loaded-module"])
def test_each_kind_of_use_names_the_process(tree: Path, tmp_path: Path, use: str) -> None:
    code, cwd = "pass", tmp_path
    if use == "root-cwd":
        cwd = tree
    elif use == "nested-cwd":
        cwd = tree / "deep/er"
    elif use == "loaded-module":
        module = shutil.copy(Path(sys.base_prefix) / "DLLs/sqlite3.dll", tree / "deep/native.node")
        code = f"import ctypes, os; ctypes.WinDLL(os.path.join({str(tmp_path)!r}, 'worktree', 'deep', 'native.node'))"
        assert Path(module).is_file()
    else:
        # Node, Rust and Git open files with FILE_SHARE_DELETE; Python's open() does not share deletion.
        share = 7 if use == "delete-sharing-file" else 3
        code = ("import ctypes, os; k = ctypes.WinDLL('kernel32'); k.CreateFileW.restype = ctypes.c_void_p; "
                f"h = k.CreateFileW(os.path.join({str(tmp_path)!r}, 'worktree', 'deep', 'er', 'file.txt'), "
                f"0x80000000, {share}, None, 3, 0, None); assert h != ctypes.c_void_p(-1).value")
    with running(code, cwd=cwd) as child:
        blockers = safety.path_processes(tree)
        assert any(f"live process {child.pid}:" in blocker for blocker in blockers), blockers
        assert not any("uncertain" in blocker for blocker in blockers)
        assert safety.path_processes(tree, exclude={child.pid}) == []
        assert safety.path_processes(tree, pids={child.pid})
        assert safety.path_processes(tree, pids={os.getpid()}) == []
    assert safety.path_processes(tree) == []


def test_command_line_that_names_the_directory_blocks(tree: Path, tmp_path: Path) -> None:
    """A server started with the path as an argument uses it, in either slash style and any case."""
    with running(f"pass  # {str(tree).replace(os.sep, '/').upper()}/server.js", cwd=tmp_path) as child:
        assert any(f"live process runtime {child.pid}:" in blocker for blocker in safety.path_processes(tree))


def test_similarly_named_sibling_is_not_use(tree: Path) -> None:
    sibling = tree.with_name("worktree-2")
    sibling.mkdir()
    with running("pass", cwd=sibling):
        assert safety.path_processes(tree) == []


def test_unreadable_evidence_is_uncertain(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import worktree_windows

    def refused(*_args):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(worktree_windows, "tree_in_use", refused)
    assert any(blocker.startswith("uncertain process evidence") for blocker in safety.path_processes(tree))


def test_descendants_include_grandchildren_and_skip_a_reused_parent_pid(tmp_path: Path, monkeypatch) -> None:
    import worktree_processes as procs

    nested = ("import subprocess, sys; p = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], "
              "stdin=subprocess.PIPE); print(p.pid, flush=True)")
    child = subprocess.Popen([sys.executable, "-c", f"{nested}\nsys.stdin.read()"], cwd=tmp_path, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        grandchild = int(child.stdout.readline())
        found = {row["pid"] for row in safety.descendant_processes({os.getpid()})}
        assert {child.pid, grandchild} <= found
        # Windows keeps a dead parent's pid in ppid: a process older than its "parent" is not its child.
        rows = [{"pid": os.getpid(), "ppid": child.pid, "executable": "python.exe", "command": ""}]
        monkeypatch.setattr(procs, "table", lambda: rows)
        assert safety.descendant_processes({child.pid}) == []
    finally:
        child.stdin.close()
        child.wait(timeout=30)
        child.stdout.close()


def junction(target: Path, link: Path) -> None:
    import _winapi

    link.parent.mkdir(parents=True, exist_ok=True)
    _winapi.CreateJunction(str(target), str(link))


@pytest.mark.parametrize("pattern", ["dev/tasks/", "dev/"])
def test_ignored_junction_to_outside_is_removed_and_its_target_kept(git_repo, tmp_path: Path, pattern: str) -> None:
    """Git lists the files behind a junction as if they were in the worktree."""
    git_repo.commit_file(".gitignore", f"{pattern}\n")
    outside = tmp_path / "shared-tasks"
    (outside / "task").mkdir(parents=True)
    (outside / "task/plan.md").write_text("shared")
    link = git_repo.path / "dev/tasks"
    junction(outside, link)

    reproducible, unique = safety.outputs(git_repo.path, [])
    assert (reproducible, unique) == (["dev/tasks"], [])
    safety.remove_outputs(git_repo.path, reproducible)

    assert not os.path.lexists(link)
    assert (outside / "task/plan.md").read_text() == "shared"


def test_rebuildable_folder_with_workspace_junction_is_removed(git_repo) -> None:
    """npm links workspace packages into node_modules with junctions on Windows."""
    git_repo.commit_file(".gitignore", "node_modules/\n")
    (git_repo.path / "packages/pkg").mkdir(parents=True)
    git_repo.commit_file("packages/pkg/source.js", "tracked source\n")
    (git_repo.path / "node_modules/dep").mkdir(parents=True)
    (git_repo.path / "node_modules/dep/index.js").write_text("x")
    junction(git_repo.path / "packages/pkg", git_repo.path / "node_modules/@scope/pkg")

    reproducible, unique = safety.outputs(git_repo.path, [], ["node_modules/"])
    assert not unique
    safety.remove_outputs(git_repo.path, reproducible)

    assert not (git_repo.path / "node_modules").exists()
    assert (git_repo.path / "packages/pkg/source.js").read_text() == "tracked source\n"


def test_ignored_junction_to_inside_stays_unique(git_repo) -> None:
    git_repo.commit_file(".gitignore", "inner/\ninner-link/\n")
    (git_repo.path / "inner").mkdir()
    (git_repo.path / "inner/keep").write_text("unique")
    junction(git_repo.path / "inner", git_repo.path / "inner-link")

    reproducible, unique = safety.outputs(git_repo.path, [])
    assert not reproducible and set(unique) == {"inner/keep", "inner-link"}
