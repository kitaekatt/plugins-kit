"""Deliver an agent-side policy render instruction and remember successful delivery."""

from __future__ import annotations

import json
import os
import re
import shlex
from contextlib import ExitStack
from pathlib import Path
from typing import Callable

from . import datadir, oslock, sessions

NOTICE = "If this context already holds an orchestrate render for"
REFRESH_NOTICE = "Refresh the orchestrate render with:"
SELF_ENV = "ORCHESTRATE_SELF"
_RENDERER = "skills/orchestrate/scripts/orchestration_guidance.py"
_LOCK_TIMEOUT_S = 0.25


def model_alias(value: object) -> str | None:
    """Use the same key for a conventional Claude model ID and its registry alias."""
    if not isinstance(value, str) or not value.strip():
        return None
    model = value.strip()
    match = re.fullmatch(r"claude-(opus|sonnet|haiku|fable)-[0-9][\w.-]*(?:\[1m\])?", model)
    return match[1] if match else model


def render_notice(project_root: Path, self_ref: str | None, *, refresh: bool = False) -> str:
    project = project_root.as_posix()
    reuse = f"{NOTICE} {project} and {self_ref or 'your model alias'}, reuse it"
    step = "Follow `awesome-kit:orchestrate`, step 2."
    if not self_ref:
        action = "Render" if refresh else f"{reuse}. Otherwise render"
        return f"{action} inline for {project} with your model alias. {step}"
    command = (
        'orchestrate_venv="${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}/plugins-kit/awesome-kit/.venv"; '
        'for orchestrate_python in "$orchestrate_venv/Scripts/python.exe" "$orchestrate_venv/bin/python" '
        '"$orchestrate_venv/bin/python3"; do [ ! -x "$orchestrate_python" ] || break; done; '
        f'"$orchestrate_python" "${{AWESOME_KIT_ROOT:?run bootstrap run}}/{_RENDERER}" '
        f'--self {shlex.quote(self_ref)} --project-root {shlex.quote(project)}'
    )
    instruction = REFRESH_NOTICE if refresh else f"{reuse}; otherwise run:"
    return f"{instruction} `{command}`. {step}"


def _load_marker(path: Path) -> tuple[int, dict[str, list[str]]]:
    try:
        marker = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 0, {}
    if not isinstance(marker, dict) or type(marker.get("generation")) is not int:
        raise ValueError(f"invalid policy notice marker: {path}")
    delivered = marker.get("delivered")
    if not isinstance(delivered, dict) or any(
        not isinstance(aliases, list) or not all(isinstance(alias, str) for alias in aliases)
        for aliases in delivered.values()
    ):
        raise ValueError(f"invalid policy notice marker: {path}")
    return marker["generation"], delivered


def _save_marker(path: Path, generation: int, delivered: dict[str, list[str]]) -> None:
    sessions._atomic_write(path, json.dumps({"generation": generation, "delivered": delivered}) + "\n")


def deliver_notice(
    emit: Callable[[str | None], None],
    *,
    project_root: Path,
    session_id: str | None,
    self_ref: str | None,
    report_error: Callable[[str], None],
    data_dir: Path | None = None,
    new_context: bool = False,
    refresh: bool = False,
    has_work: bool = True,
) -> None:
    """Emit one message and record its deliveries under a short per-session lock."""
    def fallback_notice() -> str | None:
        return render_notice(project_root, self_ref, refresh=refresh) if has_work else None

    if not session_id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", session_id) or (
        not self_ref and not new_context
    ):
        emit(fallback_notice())
        return

    project_key = os.path.normcase(os.path.realpath(project_root))
    with ExitStack() as stack:
        try:
            base = datadir.resolve_data_dir() if data_dir is None else data_dir
            path = base / "policy-notices" / f"context-{session_id}.json"
            if not has_work and not path.exists():
                return
            stack.enter_context(oslock.FileLock(path.with_suffix(".lock"), _LOCK_TIMEOUT_S))
            generation, delivered = _load_marker(path)
            targets: dict[str, list[str]] = {}
            if new_context:
                # The hook's launch directory can differ from every project
                # where this session received a notice.
                targets = {
                    project: [self_ref] if self_ref else list(dict.fromkeys(aliases))
                    for project, aliases in delivered.items() if aliases
                }
                generation += 1
                delivered.clear()
                _save_marker(path, generation, delivered)
            aliases = delivered.get(project_key, [])
            if refresh and self_ref and self_ref in aliases:
                aliases.remove(self_ref)
                _save_marker(path, generation, delivered)
        except (OSError, ValueError, datadir.DataDirError) as exc:
            report_error(f"orchestrate policy notice state unavailable: {exc}")
            emit(fallback_notice())
            return

        if has_work and self_ref and self_ref not in aliases:
            targets.setdefault(project_key, [self_ref])
        notices = [
            render_notice(Path(project), alias, refresh=refresh)
            for project, model_aliases in targets.items()
            for alias in model_aliases
        ]
        emit("\n".join(notices) or (fallback_notice() if not self_ref else None))
        if targets:
            for project, model_aliases in targets.items():
                delivered.setdefault(project, []).extend(model_aliases)
            try:
                _save_marker(path, generation, delivered)
            except OSError as exc:
                report_error(f"orchestrate policy notice delivery could not be recorded: {exc}")
