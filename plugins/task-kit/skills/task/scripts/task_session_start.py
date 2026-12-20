"""task_session_start.py -- the SessionStart hook entry (matchers ``startup``, ``resume``, ``clear`` and ``compact``).

``hooks/sessionstart/session-start.sh`` pipes the hook input (JSON) to this script after its fast path
saw a session file in the project that the event can affect. The input's ``source`` selects the work. The
registrations are read from the git-tracked ``.sessions/<host>.yaml`` files of the project the session runs in:
``$CLAUDE_PROJECT_DIR`` when set, else the input's ``cwd``. A session that registered tasks in a different
project than that one is not refreshed or released (its registration is then corrected at its next
``/task work`` there).

* ``resume`` -- the session id is kept and the process is new: ``sessions.refresh`` gives every record of this
  machine carrying that id the new process stamp and the transcript path in the async hook. The separate
  synchronous context-only hook reports held tasks and the policy notice before work resumes.
* ``clear`` -- the session id changes and the process stays, but the cleared conversation no longer works the
  tasks: ``sessions.release_after_clear`` removes every record of the calling process (compaction, which keeps
  the session id, keeps the registration) and the old session id's statusline pointers are removed with them.
* ``compact`` -- the session id and the process stay, so the registration is kept as it is. The synchronous
  hook prints SessionStart context naming held task folders and restores policy notices from the session marker.
* ``startup`` prints task context if this session already has registrations; normally a fresh session has none
  until ``/task work`` registers it.
* anything else (``fork``) does nothing: a fork has a fresh id and registers through ``/task work``.

Changed session files are then published, one publication per repository, through ``session_publish``.

The hook never fails the session: :func:`main` returns 0 on every path. The publication hooks run
asynchronously. The synchronous hooks use stdout for context. Failures (errors, notes and incomplete
publications) are appended to ``<data dir>/sessions/session-start-hook.log``
(stderr when the data directory cannot be resolved). That file is a diagnostic of failures only, never a record of registrations or of successful runs. The library is
imported inside :func:`run`, after the venv re-exec in :func:`main`, as ``task.py`` orders it.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping

LOG_NAME = "session-start-hook.log"
SOURCE_RESUME = "resume"
SOURCE_CLEAR = "clear"
SOURCE_COMPACT = "compact"
SOURCE_STARTUP = "startup"
PROJECT_DIR_ENV = "CLAUDE_PROJECT_DIR"
_COMPLETE = ("published", "nothing-pending", "disabled")  # session_publish statuses that need no diagnostic


class HookInputError(ValueError):
    """The hook input is not the JSON object this hook needs."""


def parse_input(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HookInputError(f"the hook input is not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise HookInputError("the hook input is not a JSON object")
    return data


def log_line(data_dir: Path | None, text: str) -> None:
    """Append one timestamped line to the hook log; to stderr when there is no data directory."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"{stamp} session-start: {text}"
    if data_dir is not None:
        try:
            path = Path(data_dir) / "sessions" / LOG_NAME
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            return
        except OSError as exc:
            line += f" (the log {data_dir} is unwritable: {exc})"
    print(line, file=sys.stderr)


def publish_changed(changed, machine, data_dir: Path | None, log: Callable[[str], None]) -> None:
    """Publish the repositories whose session files changed: once per repository, durable roots only.

    Only an outcome that needs a diagnostic is logged (a refusal, or a publication that did not complete)."""
    from task_system import session_publish

    seen: set[Path] = set()
    for file in changed:
        root = Path(file).parent.parent  # <task root>/.sessions/<host>.yaml
        flight = session_publish.preflight(root, machine=machine)
        if not flight.ok:
            log(f"not published for {root}: {flight.reason}")
            continue
        if flight.kind != session_publish.KIND_DURABLE or flight.repo_root is None:
            continue  # a tmp root is machine-local: nothing to publish
        if flight.repo_root in seen:
            continue
        seen.add(flight.repo_root)
        result = session_publish.publish(flight.repo_root, machine, data_dir=data_dir)
        if result.status not in _COMPLETE:
            log(f"{flight.repo_root}: {result.status}: {result.message}")


def held_folders(project_root: Path, machine, session_id: str) -> list[str]:
    """The task folders this machine's records (its own file) hold for ``session_id`` on open tasks; never writes."""
    from task_system import sessions

    project_root = Path(project_root)
    result = []
    for view in sessions.read_project(project_root, machine):
        for record in view.records:
            if not record.owned or record.session_id != session_id or record.dropped_on_next_write:
                continue
            # Session registration stores the physical root. Hook notices must
            # use the project-visible path (commonly dev/tasks -> a private repo).
            logical = next(
                (project_root / location for location in sessions.resolve.KNOWN_ROOTS
                 if (project_root / location).is_dir()
                 and (project_root / location).resolve() == Path(record.root).resolve()),
                None,
            )
            result.append(str((logical or Path(record.root)) / record.task))
    return result


def session_context(folders: list[str], source: str, notice: str | None) -> str:
    """Return one SessionStart message with held task folders and policy notices."""
    lines = []
    if folders:
        text = f"task-kit: this session is registered as working {', '.join(folders)}. Do not register again."
        if source != SOURCE_STARTUP:
            text += " Re-read each task folder's CLAUDE.md and plan.md before you continue its work."
        lines.append(text)
    if notice:
        lines.append(notice)
    return json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(lines)}})


def run(raw: str, env: Mapping[str, str] | None = None, *, data_dir: Path | None = None, machine=None,
        identity=None, publish: Callable[..., None] | None = None, log: Callable[[str], None] | None = None,
        project_root: Path | None = None, emit: Callable[[str], None] | None = None,
        context_only: bool = False) -> str:
    """Do the work for one hook input and return a one-line outcome. Raises on any failure (see :func:`main`).

    ``data_dir``, ``machine``, ``identity``, ``publish``, ``log``, ``project_root`` and ``emit`` (where the
    session context goes: stdout) default to the real ones (the project is ``$CLAUDE_PROJECT_DIR``, else the
    input's ``cwd``); tests inject them.
    """
    from task_system import datadir, harness, machine as machine_module, orchestrate_policy, sessions, statusline_pointer

    env = os.environ if env is None else env
    data = parse_input(raw)
    source = data.get("source")
    if source not in (SOURCE_RESUME, SOURCE_CLEAR, SOURCE_COMPACT, SOURCE_STARTUP):
        return f"ignored source {source!r}"
    if harness.in_dashboard_run(env):
        return "ignored: this is a dashboard run"
    session_id = data.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        raise HookInputError("the hook input carries no session_id")
    if project_root is None:
        project = env.get(PROJECT_DIR_ENV) or data.get("cwd")
        if not isinstance(project, str) or not project:
            raise HookInputError(f"the hook input carries no cwd and {PROJECT_DIR_ENV} is not set")
        project_root = Path(project)
    if machine is None:
        machine = machine_module.current()
    if data_dir is None:
        data_dir = datadir.resolve_data_dir()
    if log is None:
        def log(text: str) -> None:
            log_line(data_dir, text)
    if source in (SOURCE_COMPACT, SOURCE_STARTUP) or (source == SOURCE_RESUME and context_only):
        folders = held_folders(project_root, machine, session_id)

        def emit_context(notice: str | None) -> None:
            if folders or notice:
                output = session_context(folders, source, notice)
                if emit is None:
                    print(output, flush=True)
                else:
                    emit(output)

        orchestrate_policy.deliver_notice(
            emit_context,
            project_root=project_root,
            session_id=session_id,
            self_ref=orchestrate_policy.model_alias(data.get("model")),
            report_error=log,
            data_dir=data_dir,
            new_context=True,
            has_work=bool(folders),
        )
        return f"{source} {session_id[:8]}: holds {len(folders)}"
    if identity is None:
        identity = harness.resolve_identity({**env, harness.SESSION_ID_ENV: session_id})
    transcript = data.get("transcript_path")
    recorded = sessions.to_home_relative(transcript) if isinstance(transcript, str) and transcript else None
    if source == SOURCE_RESUME:
        result = sessions.refresh(identity, machine, recorded, project_root=project_root, data_dir=data_dir)
        outcome = f"resume {session_id[:8]}: refreshed {len(result.refreshed)}, dropped {len(result.dropped)}"
    else:
        result = sessions.release_after_clear(identity, machine, project_root=project_root, data_dir=data_dir)
        for gone in result.released:
            statusline_pointer.remove(data_dir, gone.session_id, gone.root / gone.task)
        outcome = (f"clear {session_id[:8]}: released {len(result.released)} from "
                   f"{', '.join(i[:8] for i in result.previous_ids) or 'no previous session'}")
    for note in result.notes:
        log(f"note: {note}")
    if result.changed_files:
        (publish or publish_changed)(result.changed_files, machine, data_dir, log)
    return outcome


def main(*, context_only: bool = False) -> int:
    """Re-exec under the task-kit venv, run, and exit 0 whatever happens (the hook never fails the session)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    data_dir = None
    try:
        from bootstrap_guard import reexec_under_plugin_venv

        reexec_under_plugin_venv("task-kit")
        from task_system import datadir

        data_dir = datadir.resolve_data_dir()
        run(sys.stdin.read(), data_dir=data_dir, context_only=context_only)
    except SystemExit as exc:
        if exc.code not in (0, None):
            log_line(data_dir, f"stopped with exit code {exc.code}")
    except BaseException:  # noqa: BLE001 -- the hook must not fail the session; the traceback is the log
        log_line(data_dir, "failed:\n" + traceback.format_exc().rstrip())
    return 0


if __name__ == "__main__":
    sys.exit(main(context_only=sys.argv[1:] == ["--context-only"]))
