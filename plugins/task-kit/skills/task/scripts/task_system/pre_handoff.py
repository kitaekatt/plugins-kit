"""Run the optional portable-work check before Task Kit releases a session."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import resolve, session_publish
from .pre_close import PreCloseError, git_kit_argv, read_task_kit_config


@dataclass(frozen=True)
class HandoffProof:
    remote_ref: str | None
    sha: str | None


def _check_portable_remote(root: Path, ref: str) -> None:
    remote, separator, branch = ref.partition("/")
    if not remote or not separator or not branch:
        raise PreCloseError("pre-handoff: use a configured Git remote and branch")
    problem = session_publish.network_remote_problem(root, remote, "continuation branch")
    if problem is not None:
        raise PreCloseError(f"pre-handoff: {problem}")


def check_pre_handoff(root: Path, ref: str, proof: HandoffProof) -> None:
    operation = "pre-handoff"
    config = read_task_kit_config(root, operation)
    if "pre_handoff" not in config:
        if proof.remote_ref is not None or proof.sha is not None:
            raise PreCloseError("pre-handoff: set task_kit.pre_handoff to 'git-kit' to use the Git Kit options")
        return
    if config["pre_handoff"] != "git-kit":
        raise PreCloseError("pre-handoff: task_kit.pre_handoff must be 'git-kit'")
    if not proof.remote_ref or not proof.sha:
        raise PreCloseError("pre-handoff: supply --handoff-ref and --handoff-sha for the published continuation")
    _check_portable_remote(root, proof.remote_ref)
    task = resolve.resolve_ref(ref, root)
    if task.location != resolve.LOCATION_DEV_TASKS:
        raise PreCloseError(f"pre-handoff: {task.canonical} is local. Move it to dev/tasks and publish it first.")
    unpublished = session_publish.unpublished_task_reason(task.folder(root))
    if unpublished is not None:
        raise PreCloseError(f"pre-handoff: {task.canonical}: {unpublished}")
    argv = [*git_kit_argv(root, operation), "finish", "--task", task.canonical, "--handoff-ref", proof.remote_ref,
            "--handoff-sha", proof.sha, "--repo", str(root)]
    try:
        result = subprocess.run(argv, cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding="utf-8", timeout=120, check=False)
    except (OSError, UnicodeDecodeError, subprocess.SubprocessError) as exc:
        raise PreCloseError(f"pre-handoff: cannot finish work for {task.canonical}: {exc}") from exc
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f"Git Kit exited {result.returncode}"
        raise PreCloseError(f"pre-handoff: {task.canonical} is blocked: {detail}")
    try:
        response = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise PreCloseError(f"pre-handoff: Git Kit did not confirm closeout for {task.canonical}: {exc}") from exc
    if not isinstance(response, dict) or response.get("outcome") != "complete":
        raise PreCloseError(f"pre-handoff: Git Kit did not complete closeout for {task.canonical}: {result.stdout.strip()}")
