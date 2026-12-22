#!/usr/bin/env python3
"""Bootstrap engine — processes bootstrap manifests and emits hook responses.

Usage:
    python3 -m bootstrap_lib.engine --plugin-root /path/to/bootstrap --data-dir /path/to/data

    Or via console script entry point:
    bootstrap-engine --plugin-root /path/to/bootstrap --data-dir /path/to/data

Exit behavior:
    Emits hook JSON to stdout with systemMessage showing new log entries.
    On failure, additionalContext includes remediation instructions for the agent.
    Silent exit (no stdout) when there are no new log entries to display.
"""

import argparse
import json
import os
import re
import stat
import sys
import tempfile
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

# Single shared atomic-write implementation (mkstemp + os.replace next to the
# destination). engine.py used to carry its own fixed-name `path + ".tmp"`
# copy, which collided across concurrent sessions — see atomic_write.py.
from .atomic_write import write_atomic as _write_atomic

# User-facing message text: numbering for collated lines, fits-or-skip label
# selection instead of truncation. See messages.py / engine-collated-messages.md.
from .messages import item_label as _item_label, numbered as _numbered
from .records import reprefix as _reprefix
from .marketplace_name import marketplace_name_for


def main():
    """Entry point: acquire the single-instance lock, then run the engine
    pass with crash containment.

    The shell hook stamps the per-project cooldown BEFORE launching the
    engine and (in background mode) only surfaces what the engine writes to
    bootstrap_display.pending. Without containment, an unhandled exception
    means: traceback lost to engine_output.log, no pending file (silent
    failure for the user), and a stamped cooldown that throttles every
    re-run for the rest of the window. Contain it: write a crash .pending so
    the next prompt surfaces the failure, clear the cooldown so the next
    SessionStart retries, then re-raise behavior via exit code 1 with the
    traceback on stderr (still captured by engine_output.log).

    Locking (proc_lock.engine_lock) wraps the whole pass: rapid session
    start/exit/restart can fire several independent launchers (session-
    bootstrap.sh, the harvest, the SessionStart-missed rescue) within the
    same few seconds, each of which stands down a RE-launch of itself but not
    a genuinely concurrent OTHER process. When the lock can't be acquired,
    another engine instance is already running a pass (for this project or a
    different one -- the lock is engine-wide, not per-project, because a
    concurrent pass from ANY project races the same shared-lib sync this bug
    was filed against) -- stand down without running _main(), but roll back
    this launch's already-consumed per-project cooldown stamp (see
    _stand_down_lock_contended) so the project that lost the race gets a
    genuine retry instead of silently waiting out the cooldown window. The
    elevation flow's own child-engine relaunch (_spawn_recheck_pass)
    sidesteps this entirely by releasing the lock early via
    proc_lock.release_lock() before spawning its child.

    Version-aware arbitration: an engine that CARRIES the update (its own
    version > the global engine_ran_version stamp) does not stand down on the
    first contended attempt. session-bootstrap.sh's _provision step runs
    before the lock, so a harvest-launched NEW engine can reach the lock
    seconds after a resident OLD engine already took it -- yielding there
    hands the pass to the older binary. Such an engine retries for
    _LOCK_RETRY_SECONDS instead; engines that are not newer keep the
    immediate stand-down.
    """
    data_dir, project_dir, plugin_root, console, background, run_kind = _peek_lock_args()
    if not data_dir:
        # --data-dir is a required arg; _main()'s own parser will reject a
        # genuinely missing one with the standard argparse error.
        _run_with_containment((data_dir, project_dir, plugin_root, console,
                               background, run_kind))
        return

    from .proc_lock import engine_lock
    with engine_lock(data_dir) as acquired:
        if acquired:
            _run_with_containment((data_dir, project_dir, plugin_root, console,
                                   background, run_kind))
            return

    if run_kind == "always":
        # An always run is opportunistic and repeats next session, so a
        # contended lock is not an event: exit silently. Emphatically do NOT
        # take _stand_down_lock_contended's path -- it rolls back the cooldown
        # stamp, and an always run never consumed one (the shell skips the
        # stamp write on that path), so "rolling it back" would clear a stamp
        # some OTHER launch legitimately owns and force a full pass.
        return

    if run_kind == "project":
        # A project-only run (`bootstrap run --project-only`) consumed no
        # cooldown stamp and carries no update forward (it never stamps
        # engine_ran_version), so it neither rolls back a guard nor takes the
        # version-aware retry. It still reports the stand-down and exits 2.
        _stand_down_lock_contended(data_dir, project_dir, plugin_root,
                                   console=console, background=background,
                                   rollback=False)
        if _exit_status_requested():
            sys.exit(2)
        return

    if _carries_update(data_dir, plugin_root):
        with _retry_engine_lock(data_dir) as acquired:
            if acquired:
                _run_with_containment((data_dir, project_dir, plugin_root, console,
                                       background, run_kind))
                return

    _stand_down_lock_contended(data_dir, project_dir, plugin_root,
                               console=console, background=background)
    if _exit_status_requested():
        # `bootstrap run` needs "no pass ran" to be distinguishable from a
        # clean pass; the hooks never pass --exit-status and keep exit 0.
        sys.exit(2)


def _exit_status_requested() -> bool:
    """Lenient pre-parse of --exit-status (see _main_pass's parser).

    Kept out of _peek_lock_args so the lock-args tuple the crash handlers
    unpack keeps its shape.
    """
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--exit-status", dest="exit_status", action="store_true")
    args, _ = parser.parse_known_args()
    return bool(args.exit_status)


# Bounds for the version-aware retry in main(). Module constants, not inlined
# literals, so tests can shrink them without sleeping for real.
_LOCK_RETRY_SECONDS = 10.0
_LOCK_RETRY_INTERVAL = 0.5


def _retry_engine_lock(data_dir):
    """Re-attempt proc_lock's NON-BLOCKING acquisition on an interval until
    _LOCK_RETRY_SECONDS elapses, yielding True on the attempt that wins.

    Deliberately a loop over ``engine_lock`` rather than a blocking mode
    inside proc_lock: proc_lock's contract (one non-blocking attempt, caller
    decides how to stand down) is what every other launcher depends on, and
    the release-on-exit ownership check stays proc_lock's.
    """
    import time
    from contextlib import contextmanager

    from .proc_lock import engine_lock

    @contextmanager
    def _loop():
        deadline = time.monotonic() + _LOCK_RETRY_SECONDS
        while True:
            with engine_lock(data_dir) as acquired:
                if acquired:
                    yield True
                    return
            if time.monotonic() >= deadline:
                break
            time.sleep(_LOCK_RETRY_INTERVAL)
        yield False

    return _loop()


def _plugin_root_version(plugin_root) -> str:
    """This process's own bootstrap version, read from its plugin root's
    plugin.json. Empty string when unavailable -- callers treat that as
    "not newer" so an unreadable manifest can never escalate behavior."""
    if not plugin_root:
        return ""
    path = os.path.join(plugin_root, ".claude-plugin", "plugin.json")
    try:
        with open(path, "r") as f:
            return json.load(f).get("version", "") or ""
    except (OSError, ValueError):
        return ""


def _carries_update(data_dir, plugin_root) -> bool:
    """True when THIS engine is strictly newer than the last engine to
    complete a pass -- i.e. it is the one carrying an update forward."""
    own = _plugin_root_version(plugin_root)
    if not own:
        return False
    try:
        from .stamps import global_stamp
        ran = global_stamp(data_dir, "engine_ran_version").read()
    except Exception:
        return False
    return _parse_semver(own) > _parse_semver(ran or "0")


def _peek_lock_args() -> tuple:
    """Lenient pre-parse of the few args needed before the full argparse runs:
    --data-dir/--project-dir/--plugin-root so the lock can be acquired (and, on
    stand-down, this launch's guards rolled back and its own version reported),
    plus --console/--background so a stand-down can REPORT itself on whichever
    channel the caller is listening to."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--project-dir", default=None)
    parser.add_argument("--plugin-root", default=None)
    parser.add_argument("--console", action="store_true")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--run-kind", dest="run_kind", default="full")
    args, _ = parser.parse_known_args()
    return (args.data_dir or "", args.project_dir or "", args.plugin_root or "",
            args.console, args.background, args.run_kind or "full")


def _stand_down_lock_contended(data_dir, project_dir, plugin_root="",
                               console=False, background=False, rollback=True):
    """Another engine instance already holds the lock -- this pass never ran.
    Roll back the ONE guard that is unambiguously OURS: the per-project
    cooldown stamp session-bootstrap.sh writes BEFORE launching the engine.
    Left alone, the project this launch was for would get no bootstrap pass
    until that cooldown naturally expires.

    Also RE-ARMS the harvest when this process carries an update it never got
    to apply (own version > engine_ran_version). The earlier reasoning for
    leaving harvest_launched_version alone -- "ANY completed pass stamps
    engine_ran_version, so the marker self-clears" -- is false when the
    completing pass is an OLDER engine: it stamps a version still behind the
    installed one, so should_harvest stays true while the per-installed-
    version marker keeps the harvest permanently disarmed. That is a wedge no
    later session recovers from. Clearing the marker is safe now that the
    stamp is MONOTONIC (an older engine can no longer regress it): if a NEWER
    engine holds the lock, it completes and stamps >= our own version, making
    should_harvest false -- so a cleared marker cannot produce a duplicate
    spawn storm.

    Still deliberately does NOT touch the import-retry / registry-relaunch
    markers: those belong to whichever launch trigger fired, which may not be
    THIS launch, and neither is version-keyed, so neither can wedge the way
    the harvest marker did.

    ``rollback=False`` (a project-only run) skips both: that run wrote no
    cooldown stamp, and it cannot carry an update because it never stamps
    engine_ran_version. The stand-down is still logged and reported.

    Logged so a stand-down is visible in bootstrap.log rather than silently
    invisible (the "every remediation-like action logs its outcome" rule this
    repo's CLAUDE.md holds tooling to). Best-effort; never raises -- a failure
    here just costs one retry cycle, never a crash.
    """
    if rollback:
        try:
            _clear_project_cooldown(data_dir, project_dir)
        except Exception:
            pass
    own_version = _plugin_root_version(plugin_root)
    rearmed = False
    try:
        if rollback and _carries_update(data_dir, plugin_root):
            from .stamps import global_stamp
            global_stamp(data_dir, "harvest_launched_version").clear()
            rearmed = True
    except Exception:
        pass
    holder = _lock_holder_pid(data_dir)
    who = f"engine {own_version}" if own_version else "engine"
    where = f" (pid {holder})" if holder else ""
    headline = f"stand-down: {who} yielded to running engine pass{where}"
    if rollback:
        entry = (
            f"{headline}; this project's cooldown was cleared for a retry on the "
            "next opportunity"
        )
    else:
        entry = f"{headline}; project-only run, no guard rolled back"
    if rearmed:
        entry += "; harvest re-armed (this engine carries an update)"
    try:
        from .log import write_log_block
        write_log_block(data_dir, "bootstrap lock", [entry])
    except Exception:
        pass

    # Also report on whatever channel the CALLER is listening to. The log
    # alone is not enough: a stand-down exits 0 having done nothing, which
    # from outside is indistinguishable from a clean pass. An agent driving
    # `--console --fix-all` sees empty output plus exit 0, reads it as
    # success, and either reports a fix that never ran or starts debugging
    # the wrong layer entirely (observed live, 0.66.2 -- three no-op fix-all
    # invocations in a row were each diagnosed as a different bug). The
    # caller only needs the headline: "stand-down" already means no work
    # happened. The retry/cooldown detail stays in the log entry above.
    try:
        if console:
            print(f"--- bootstrap lock: {headline} ---")
        else:
            if (not background or
                    not os.path.exists(os.path.join(
                        data_dir, "bootstrap_display.pending"))):
                emit_success_response(
                    f"--- bootstrap lock: {headline} ---",
                    label="bootstrap",
                    output_file=(os.path.join(
                        data_dir, "bootstrap_display.pending")
                        if background else None),
                )
    except Exception:
        pass


def _lock_holder_pid(data_dir):
    """PID recorded in the single-instance lock file, or None. Best-effort
    diagnostics only -- the holder may exit between this read and the log."""
    try:
        from .proc_lock import LOCK_FILENAME, _read_lock_pid
        return _read_lock_pid(os.path.join(data_dir, LOCK_FILENAME))
    except Exception:
        return None


def _run_with_containment(lock_args: tuple) -> None:
    try:
        try:
            _main()
        finally:
            # The pass's $CLAUDE_ENV_FILE block is written here, once, however
            # the pass ends -- a phase that raises must not cost the session the
            # exports the phases before it already earned. See session_env for
            # why the block is never appended to per variable.
            try:
                from .session_env import flush as _flush_session_env
                _flush_session_env()
            except Exception:
                pass  # never let the env block mask a real failure
    except (SystemExit, KeyboardInterrupt):
        raise
    except Exception as exc:
        import traceback
        tb = traceback.format_exc()
        try:
            if (_is_transient_import_crash(exc) and
                    _defer_transient_retry(tb, exc, lock_args)):
                # Partial-download race: stay SILENT and retry, never report.
                pass
            else:
                _emit_engine_crash(tb, lock_args)
        except Exception:
            pass  # crash reporting must never mask the original traceback
        sys.stderr.write(tb)
        sys.exit(1)


# First-party packages the engine (and its shared libs) import. A partial plugin
# cache download can land some of a package's modules before others, so the
# SessionStart hook may import one of these and hit a submodule that has not been
# written YET -- a ModuleNotFoundError that self-heals once the download finishes.
_FIRST_PARTY_LIBS = ("bootstrap_lib", "skills_kit_lib")
_MAX_TRANSIENT_IMPORT_RETRIES = 3
_IMPORT_RETRY_STATE_FILENAME = "import_retry_state.json"


def _is_transient_import_crash(exc) -> bool:
    """True for a ModuleNotFoundError/ImportError on a first-party package whose
    submodule has not landed yet -- the signature of a SessionStart hook racing a
    mid-flight plugin cache download. Such a crash self-heals on the next pass, so
    it is handled silently (see _defer_transient_retry) rather than surfaced.

    Scoped to first-party packages on purpose: a genuinely missing THIRD-party
    dependency (a real config gap) is NOT transient and keeps the loud crash path.
    """
    if not isinstance(exc, ImportError):
        return False
    name = getattr(exc, "name", None) or ""
    return any(name == lib or name.startswith(lib + ".") for lib in _FIRST_PARTY_LIBS)


def _import_retry_state_path(data_dir: str) -> str:
    return os.path.join(data_dir, _IMPORT_RETRY_STATE_FILENAME)


def _record_transient_import_crash(data_dir: str, plugin_root: str,
                                   import_name: str) -> int:
    version = _plugin_root_version(plugin_root) or "unknown"
    state_path = _import_retry_state_path(data_dir)
    state = {}
    try:
        with open(state_path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, dict):
                state = loaded
    except (OSError, ValueError, TypeError):
        pass
    count = 1
    if (state.get("version") == version and
            state.get("import") == import_name):
        count = int(state.get("count", 0)) + 1
    _write_atomic(state_path, json.dumps({
        "version": version,
        "import": import_name,
        "count": count,
    }))
    return count


def _clear_transient_import_state(data_dir: str) -> None:
    try:
        os.remove(_import_retry_state_path(data_dir))
    except (FileNotFoundError, OSError):
        pass


def _defer_transient_retry(tb: str, exc: ImportError, lock_args: tuple) -> bool:
    """Handle a transient first-party import crash (partial-download race).

    Stay SILENT -- write NO user-facing message; a ModuleNotFoundError traceback
    only confuses, and it self-heals. Instead: mark a retry pending and clear the
    cooldown so the next SessionStart re-runs. The UserPromptSubmit harvest
    (bootstrap_lib/harvest.py) relaunches within the SAME session off the pending
    marker, so the user rarely has to do anything. The traceback still reaches
    engine_output.log via main()'s stderr write, so the evidence is not lost. A
    completed pass clears the markers (engine._main). No-op in --console mode and
    when --data-dir is unavailable (nowhere to write), matching _emit_engine_crash.

    Returns True when the crash has been HANDLED here -- silently deferred for
    a retry, or escalated as a loud contained failure once the retry budget is
    spent -- so the caller must not report it again; False when the caller
    must report it as an ordinary crash.
    """
    data_dir, project_dir, plugin_root, console, _background, run_kind = lock_args
    if console or not data_dir:
        return True
    import_name = getattr(exc, "name", None) or "unknown import"
    if run_kind == "always":
        _write_always_crash_log(data_dir, tb)
        return True
    count = _record_transient_import_crash(data_dir, plugin_root, import_name)
    if count > _MAX_TRANSIENT_IMPORT_RETRIES:
        # No longer a partial-download race -- the same first-party import has
        # failed identically _MAX_TRANSIENT_IMPORT_RETRIES times in a row with
        # no cache progress between attempts. Stop hiding it: surface it the
        # same way an ordinary crash is surfaced, naming the import so the
        # pending/log evidence says what is actually missing.
        loud_tb = (
            f"{import_name} failed to import after "
            f"{_MAX_TRANSIENT_IMPORT_RETRIES} identical retries; giving up on "
            f"the silent partial-download retry.\n{tb}"
        )
        _emit_engine_crash(loud_tb, lock_args)
        # Handled: the loud crash above IS the report. Returning True keeps the
        # caller from emitting a second crash for the same traceback.
        return True
    # Deliberately silent to the user -- but not to the record. This path
    # swallows a real traceback on purpose (it self-heals), which meant a
    # recurring, non-self-healing failure wearing this signature would look
    # like nothing had happened at all.
    try:
        from .records import PassRecorder
        r = PassRecorder(data_dir, mode="hook", autoflush=False)
        r.record("crash", tb, sev="quiet", transient=True)
        r.flush()
    except Exception:
        pass
    from .stamps import global_stamp
    global_stamp(data_dir, "import_retry_pending").write("1")
    # Void the in-flight guard: THIS attempt crashed, so the harvest may relaunch
    # once more. (Set by harvest on launch, cleared here on crash -> at most one
    # retry pass in flight at a time, retrying until the download completes.)
    global_stamp(data_dir, "import_retry_launched").clear()
    _clear_project_cooldown(data_dir, project_dir)
    return True


def _write_always_crash_log(data_dir: str, tb: str) -> None:
    first_line = tb.strip().splitlines()[-1] if tb.strip() else "unknown error"
    try:
        from .log import write_log_block
        write_log_block(data_dir, "bootstrap always",
                        [f"always lane crashed: {first_line}"])
    except Exception:
        pass


def _write_pending_if_absent(path: str, content: str) -> bool:
    """Write pending evidence without replacing an unconsumed result."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".pending.", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        try:
            os.link(temporary, path)
        except FileExistsError:
            return False
        return True
    finally:
        try:
            os.remove(temporary)
        except OSError:
            pass


def _emit_engine_crash(tb: str, lock_args: tuple) -> None:
    """Write a crash .pending + clear the cooldown after an engine crash.

    Receives the lenient argv tuple collected before the engine lock. No-op in
    --console mode (console writes no files and the user sees the traceback
    directly) and when --data-dir is unavailable (nowhere to write).
    """
    data_dir, project_dir, _plugin_root, console, _background, run_kind = lock_args
    if not data_dir:
        return
    if run_kind == "always":
        if not console:
            _write_always_crash_log(data_dir, tb)
        return

    # Record the traceback before the console early-return. A crashed pass is
    # the one whose evidence matters most, and until now its only home was
    # engine_output.log -- which the next launch (often seconds later)
    # truncated. Console crashes were recorded nowhere at all.
    try:
        from .records import PassRecorder
        crash_recorder = PassRecorder(
            data_dir, mode="console" if console else "hook",
            autoflush=False)
        crash_recorder.record("crash", tb, sev="fail")
        crash_recorder.flush()
    except Exception:
        pass

    if console:
        return

    first_line = tb.strip().splitlines()[-1] if tb.strip() else "unknown error"
    response = {
        "continue": True,
        "suppressOutput": False,
        "systemMessage": (
            f"bootstrap -> engine crashed: {first_line}. "
            "Bootstrap did not complete; it will retry on the next session start."
        ),
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": (
                "bootstrap -> the bootstrap engine crashed with an unhandled "
                "exception before completing its pass. Tell the user bootstrap "
                "failed, and offer to investigate. Traceback:\n" + tb
            ),
        },
    }
    pending = os.path.join(data_dir, "bootstrap_display.pending")
    _write_pending_if_absent(pending, json.dumps(response))
    # Roll back the shell hook's optimistic cooldown stamp so the next
    # SessionStart re-runs instead of silently throttling on a crashed pass.
    _clear_project_cooldown(data_dir, project_dir)


def _append_detail(entries, text, detail=None, display=None):
    """Append a log entry, carrying structured detail into the record when the
    list is a RecordingList (and degrading to a plain append when it is not).

    The detail never reaches the log line or either message surface -- it exists
    so the record can hold what the line had to leave out.
    """
    if display is None and detail is None:
        entries.append(text)
        return
    rich = getattr(entries, "append_rich", None)
    if rich is not None:
        rich(text, display=display, detail=detail)
        return
    # A PLAIN list -- which is the common case, not the exception: the manifest
    # phases build a local list and the caller extends a RecordingList with it
    # afterwards. Attaching both to the entry itself is what carries them
    # across that hand-off; appending the bare text here silently dropped the
    # detail on every manifest-phase path.
    from .records import Entry
    entries.append(Entry(text, short=display, detail=detail))


def _record_failures(recorder, failures):
    """Record each failure dict verbatim. Tolerates a missing recorder."""
    if recorder is None:
        return
    for f in failures or ():
        recorder.record("failure", f.get("message") or f.get("type") or "failure",
                        sev="fail", plugin=f.get("plugin"), failure=f)


def _record_emit(recorder, channel, response):
    """Record a rendered hook payload. Tolerates a missing recorder.

    This is what makes shortening the user-facing surface free: the exact text
    each audience received is on disk, so a collated line may be as terse as the
    UX wants without the message becoming the only copy.
    """
    if recorder is not None:
        recorder.record_emit(channel, response)


def _record_entries(recorder, sev, entries, section=None, plugin=None):
    """Record entries produced by a helper that returns plain lists.

    Most entries reach the record through a RecordingList, which is why no call
    site had to change. A few helpers build and return their own lists; those
    would otherwise be the one silent gap, so their callers record explicitly.
    """
    if not recorder or not entries:
        return
    for entry in entries:
        recorder.record_entry(sev, entry, section=section, plugin=plugin)


class _NullRecorder:
    """Stand-in when the recorder cannot be built. Absorbs every call.

    The record is valuable but never load-bearing: bootstrap's job is to
    provision the machine, and no observability failure may cost a pass.
    """

    enabled = False

    def record(self, *a, **kw):
        pass

    record_entry = record_emit = flush = record


def _new_recorder(data_dir, start_time, args):
    """Build the pass recorder, or a no-op stand-in. Never raises."""
    try:
        from .records import PassRecorder
        mode = "console" if getattr(args, "console", False) else (
            "background" if getattr(args, "background", False) else "hook")
        return PassRecorder(data_dir, start_time=start_time, mode=mode)
    except Exception:
        return _NullRecorder()


def _main():
    """One engine pass. The pass-level marketplace state (_marketplace_pass)
    is reset on entry AND exit, so an in-process caller (the tests) never
    carries one pass's settled marketplaces into another."""
    _reset_marketplace_pass()
    try:
        _main_pass()
    finally:
        _reset_marketplace_pass()


def _main_pass():
    """One engine pass, as a fixed sequence of phases sharing a _PassState.

    The step numbers in the phase functions' comments are the ones the
    bootstrap references use (engine-internals.md). Order is load-bearing
    throughout; each phase's comment says why it sits where it does.
    """
    start_time = datetime.now(timezone.utc)
    args = _parse_pass_args()
    st = _pass_prelude(args, start_time)
    if st is None:
        return
    if getattr(args, "run_kind", "full") == "always":
        _pass_always_lane(st)
        return
    if getattr(args, "run_kind", "full") == "project":
        _pass_project_lane(st)
        return
    _pass_open_record(st)
    _pass_identity(st)
    _pass_version_change(st)
    _pass_self_setup(st)
    _pass_registry_repair(st)
    _pass_snapshot_installed(st)
    _pass_load_layered(st)
    _pass_tiers_and_uninstalls(st)
    _pass_discovery_inputs(st)
    _pass_marketplace_barrier(st)
    _pass_interpreter_env(st)
    _pass_layered_manifest(st)
    _pass_project_venv(st)
    _pass_project_npm_and_links(st)
    _pass_env_json(st)
    # Add bootstrap's own section to display
    st.display_sections.append(
        (st.bootstrap_label, list(st.boot_action), list(st.boot_ok)))
    _pass_plugins(st)
    _pass_self_register(st)
    _pass_env_records(st)
    _pass_shared_libs(st)
    _pass_notices(st)
    _pass_codex_hook(st)
    shell_content = _pass_write_logs(st)
    display_lines = _pass_display_lines(st.display_sections)
    if _pass_elevation(st):
        return
    # Record every failure dict VERBATIM, before any of it is rendered, and
    # before the console branch returns. A failure carries far more than its
    # display line -- agent_msg, user_msg, install_state, the elevation
    # descriptor, the remediation command -- and every rendered surface keeps
    # only a projection. Items the elevation aggregate speaks for are suppressed
    # from BOTH message surfaces entirely (_visible_failures), so without this
    # they would exist nowhere on disk.
    _record_failures(st.recorder, st.all_failures)
    if args.console:
        _pass_console_report(st, display_lines)
        return
    _pass_emit(st, shell_content, display_lines)
    _pass_complete(st)


class _PassState:
    """The values one engine pass threads from phase to phase.

    A plain attribute bag, built by _pass_prelude and filled in phase order;
    it exists so the phase functions share one pass without a parameter list
    per phase. Nothing outlives the pass.
    """


def _parse_pass_args():
    parser = argparse.ArgumentParser(description="Bootstrap engine")
    parser.add_argument("--plugin-root", required=True, help="Path to bootstrap plugin root")
    parser.add_argument("--data-dir", required=True, help="Path to bootstrap data directory")
    parser.add_argument("--hook-start-epoch", type=int, default=0, help="(unused, kept for backward compat)")
    parser.add_argument("--project-dir", default=None, help="Project root directory (for layered bootstrap.json)")
    parser.add_argument("--verbose", action="store_true", help="Write ok/cached entries to the log file (never shown in hook output)")
    parser.add_argument("--console", action="store_true", help="Plain text output, no JSON/log writes")
    parser.add_argument("--background", action="store_true",
        help="Write display output to bootstrap_display.json instead of stdout")
    parser.add_argument("--run-kind", dest="run_kind", default="full",
                        choices=("full", "always", "project"),
                        help="full: the ordinary pass. always: only env_checks entries "
                             "declaring cadence 'always', run silently, writing no stamps. "
                             "project: only the project manifest layers and project venv "
                             "(`bootstrap run --project-only`); requires --console.")
    parser.add_argument("--fix-all", dest="fix_all", action="store_true",
        help="Interactive remediation run triggered by the user typing "
             "'fix-all'. This is user consent for elevation: on Windows the "
             "engine launches the generated elevation script itself (UAC "
             "prompt), waits for it, then re-runs the checks. NEVER passed by "
             "the SessionStart hook.")
    parser.add_argument("--project-key", dest="project_key", default=None,
        help="Key naming this project's interpreter record (the hook's "
             "_PROJECT_KEY). When absent it is the sha1 of --project-dir. "
             "'_global_' reads and writes no record (`bootstrap run`).")
    parser.add_argument("--recheck", dest="recheck", action="store_true",
        help="Internal: the re-check pass a --fix-all run spawns after the fix "
             "runner completes (_spawn_recheck_pass). With --console it still "
             "rewrites the fix queue (no launch, no fix-all item) and writes "
             "this origin's env stamp, so queue and stamp stay consistent; a "
             "plain --console pass writes neither.")
    parser.add_argument("--exit-status", dest="exit_status", action="store_true",
        help="Exit 1 when the pass reports failures and 2 when it stands "
             "down on a held lock. For terminal callers (`bootstrap run`); "
             "the SessionStart and Codex hooks never pass it, so their exit "
             "status is unchanged.")
    args = parser.parse_args()
    if args.run_kind == "project":
        # The project kind is defined only as a console pass, which writes no
        # log, pending display file, fix queue or lifecycle stamp. Refused
        # rather than run as a hook pass whose outputs it does not define.
        if not args.console:
            parser.error("--run-kind project requires --console")
        if args.fix_all:
            parser.error("--run-kind project does not support --fix-all")

    # --console implies --verbose
    if args.console:
        args.verbose = True
    return args


def _pass_prelude(args, start_time):
    """PATH repair, interpreter export, config load and OS detection.

    Returns the pass state, or None when the platform is unsupported (the
    pass has then already emitted its notice, and exited 1 under
    --exit-status).
    """
    st = _PassState()
    st.args = args
    st.start_time = start_time
    st.plugin_root = plugin_root = args.plugin_root
    st.data_dir = data_dir = args.data_dir

    # Imported here, in this order, before any phase runs: an ImportError
    # from any of them is a transient partial-download race that the
    # containment path (_run_with_containment) must see before the pass acts.
    from .config import load_config
    from .log import write_log_block  # noqa: F401
    from .path_repair import repair_path
    from .tool_check import check_tool  # noqa: F401
    from .path_check import check_path_entry  # noqa: F401
    from .platform_detect import detect_os, UnsupportedPlatformError
    from .plugin_resolve import list_enabled_plugins  # noqa: F401
    from .venv_check import check_venv  # noqa: F401
    from .git_dep_check import check_git_dep  # noqa: F401

    # Repair PATH before any subprocess fan-out. On Windows, a bloated
    # launching-shell PATH can trip cmd.exe's variable-size limit during
    # venv activation and leave this Python with a stripped PATH that
    # fails tool_check / git_dep_check / etc.
    st.path_repair_result = repair_path()

    # Export BOOTSTRAP_PYTHON (and clear any inherited BOOTSTRAP_PROJECT_PYTHON)
    # before any branch can spawn a manifest command -- the always lane below
    # included. Process-scoped only: see interpreter_env. The ok entry is
    # appended once bootstrap_ok_entries exists, like path_repair_result's.
    from . import interpreter_env
    st.engine_python = interpreter_env.begin_pass()

    # The pass-start project default (interface-v3 section 3): the normative
    # rule WITH the per-project record, so the always lane below -- which never
    # reads a manifest -- still sees the manifest-aware value (or the opt-out)
    # a full pass recorded. The key is the hook's; a launch without
    # --project-key (a harvest relaunch, a console run) hashes --project-dir
    # verbatim.
    st.project_key = args.project_key or (
        interpreter_env.project_key(args.project_dir) if args.project_dir else None)
    st.project_python_entry = None
    if args.project_dir:
        pp_value, pp_source = interpreter_env.export_project_default(
            args.project_dir,
            record_dir=os.path.join(data_dir, interpreter_env.RECORD_SUBDIR),
            key=st.project_key,
        )
        st.project_python_entry = _project_python_entry(pp_value, pp_source)

    # Step 1: Load/migrate config
    defaults_dir = os.path.join(plugin_root, "defaults")
    st.config = load_config(data_dir, defaults_dir)

    # Fail fast on an unsupported platform (non-Ubuntu Linux) BEFORE any tool
    # or manifest processing: silently running Ubuntu/apt commands on a foreign
    # distro is exactly what the ratified change forbids. This is a genuine
    # fail-fast (failure policy), not a per-item fix-all failure -- the platform
    # is unsupported as a fact, so there is nothing to auto-fix.
    try:
        st.current_os = detect_os()
    except UnsupportedPlatformError as e:
        _emit_unsupported_platform(str(e), data_dir, args)
        if getattr(args, "exit_status", False):
            sys.exit(1)
        return None
    return st


def _pass_always_lane(st):
    """The throttled always-lane: env_checks entries with cadence 'always'.

    It branches out before self-setup, the layered manifests, the env gate,
    and the per-plugin loop. It is not a cut-down pass; it is a different,
    tiny one -- see _run_always_pass for the state it must not touch and why.
    Placed after config load and OS detection because both are needed to
    evaluate an entry at all, and before everything else because none of it
    may run.
    """
    from .log import write_log_block
    args = st.args
    # Containment is LOCAL and deliberate. _main runs inside
    # _run_with_containment, whose handlers (_emit_engine_crash,
    # _defer_transient_retry) clear the per-project cooldown and write
    # bootstrap_display.pending. The always lane never consumed a cooldown
    # stamp -- the shell skips that write on this path -- so letting a
    # crash reach them would clear a stamp another launch owns, and, since
    # this lane runs nearly every session, a persistently crashing entry
    # would force a full pass every session forever. Swallow here, record
    # in the log, and let the next full pass surface the entry properly.
    entries = []
    if args.verbose and st.project_python_entry:
        entries.append(st.project_python_entry)
    try:
        failures, actions = _run_always_pass(
            args.project_dir, st.current_os, st.data_dir, st.plugin_root,
        )
        # Log ACTIONS as well as failures. An always entry that remediates
        # is doing real work -- cloning, pulling, committing, pushing --
        # and an unlogged mutation is exactly what the repo's
        # "Anti-pattern: silent bootstrap operations" rule forbids. Silent
        # to the USER is the design; silent in the log is a defect.
        entries.extend(actions)
        entries.extend(
            f"env_check {f.get('name', '?')}: {f.get('message', 'FAILED')}"
            for f in failures)
    except Exception as e:
        import traceback
        entries.append(f"always lane crashed: {type(e).__name__}: {e}")
        traceback.print_exc()
    if args.console:
        for line in entries:
            print(line)
    elif entries:
        # Log only. This block is the always lane's ONLY output surface --
        # it never writes bootstrap_display.pending, so nothing here can
        # reach the user this session; the next full pass reports it.
        write_log_block(st.data_dir, "bootstrap always", entries)


#: Layers a project-only pass reads: the project's tracked bootstrap.json and
#: its gitignored local variant. Every user layer (~/.claude/bootstrap.json,
#: ~/.claude/bootstrap.local.json, the legacy data-dir file) is left out.
_PROJECT_LAYER_KINDS = frozenset(("project", "project_local"))

#: Layered-manifest keys a project-only pass does not apply: marketplace
#: refresh and plugin installs/updates/uninstalls are the full pass's job.
_PROJECT_LANE_SKIPPED_KEYS = ("marketplaces", "plugins")


def _pass_project_lane(st):
    """The project run kind (`bootstrap run --project-only`).

    Applies only the project manifest layers and the project venv, so a fresh
    checkout (a databench worktree, say) is ready without the full pass's
    marketplace refresh, plugin updates and plugin manifests. Console only
    (_parse_pass_args refuses anything else), so it writes no bootstrap.log,
    pending display file or fix queue; and it reaches none of the stamp
    writers -- no last_version (_pass_version_change), no engine_ran_version
    or import-retry/plugin-snapshot stamps (_pass_complete), no env gate
    stamp (_pass_env_json), no cooldown (the shell hook writes that, and a
    stand-down of this kind does not roll it back; see main()). The engine
    lock is taken in main() exactly as for a full pass.

    Kept, in the full pass's order: the pass record, bootstrap's identity
    (for the label), the bootstrap venv on sys.path (no provisioning), the
    project layers with their project_git_pull, the project interpreter
    default, the layered manifest's phases minus marketplaces/plugins, the
    project venv and its interpreter export, project_npm, agent_skills_link,
    project links, and Step 4c2's project-venv shared-lib links.
    """
    st.layer_kinds = _PROJECT_LAYER_KINDS
    _pass_open_record(st)
    _pass_identity(st)
    st.bootstrap_label = f"{st.bootstrap_label} project-only"
    # sys.path only: self-setup's provisioning is the full pass's.
    _activate_bootstrap_venv(st.data_dir)
    _pass_load_layered(st)
    _pass_project_scope_manifest(st)
    _pass_project_interpreter_env(st)
    _pass_layered_manifest(st)
    _pass_project_venv(st)
    _pass_project_npm_and_links(st)
    st.display_sections.append(
        (st.bootstrap_label, list(st.boot_action), list(st.boot_ok)))
    _pass_project_shared_libs(st)
    for notice in st.project_pull_notices:
        _pass_notice(st, notice)
    display_lines = _pass_display_lines(st.display_sections)
    _record_failures(st.recorder, st.all_failures)
    _pass_console_report(st, display_lines)


def _pass_project_scope_manifest(st):
    """Drop the layered keys a project-only pass does not apply, saying so."""
    manifest = st.layered_manifest
    if not manifest:
        return
    for key in _PROJECT_LANE_SKIPPED_KEYS:
        if manifest.pop(key, None):
            st.boot_ok.append(
                f"project-only: `{key}` in the project layer skipped "
                "(a full `bootstrap run` applies it)")


def _pass_project_interpreter_env(st):
    """Step 3c-python, project half only: the manifest-aware project default.

    BOOTSTRAP_PYTHON persistence and the shell hook are machine-wide settings
    read from user layers, so they are the full pass's (_pass_interpreter_env).
    """
    st.project_python_source = None
    if not st.args.project_dir:
        return
    _user_layers, project_layers = _interpreter_env_layers(
        st.args.project_dir, st.profile_state)
    _pp_value, st.project_python_source = _export_project_default_for_pass(
        st.args.project_dir, st.layered_manifest, st.project_key,
        st.boot_ok, st.boot_quiet, user_layers=(), project_layers=project_layers)


def _pass_project_shared_libs(st):
    """Step 4c2 alone: link the project venv's declared shared libs.

    The convergence sweep and revocation (Steps 4c, 4c1) act on plugin venvs
    and are skipped; the libraries linked here were published by the plugins
    on an earlier full pass.
    """
    actions, quiets, oks = _pass_link_project_shared_libs(st)
    link_summary = st.shared_lib_links.summary()
    if link_summary:
        actions = actions + [link_summary]
    _pass_shared_libs_report(st, actions, quiets, oks)


def _pass_open_record(st):
    """Open the pass record and the entry lists every later phase appends to."""
    args = st.args
    # Re-arm the apt backend's once-per-pass `apt-get update` guard so the first
    # direct apt install of THIS pass refreshes package lists (see apt.py).
    from .apt import reset_apt_pass_state
    reset_apt_pass_state()
    st.log_success = st.config.get("log_success_checks", False) or args.verbose

    # The pass record. Complete by construction and independent of every
    # display filter below: `log_success` and the collated-line width decide
    # what is SHOWN, never what is KEPT. Console mode records too -- it writes
    # no log and no stamps, but an append-only record touches neither, and a
    # console pass against a wedged machine is exactly the state worth having
    # evidence of. See records.py.
    from .records import entry_list as _entry_list
    st.recorder = recorder = _new_recorder(st.data_dir, st.start_time, args)
    detail = {"os": st.current_os, "project_dir": args.project_dir,
              "plugin_root": st.plugin_root,
              "log_success": st.log_success,
              "fix_all": bool(getattr(args, "fix_all", False))}
    run_kind = getattr(args, "run_kind", "full")
    if run_kind != "full":
        detail["run_kind"] = run_kind
    recorder.record("meta", "engine pass started", detail=detail)

    st.all_failures = []
    # Bootstrap's own entries (self-bootstrap + user) -- written to bootstrap's log.
    # RecordingLists: every append lands in the pass record, including the many
    # sites that hold one of these lists and append to it directly rather than
    # going through a ctx method.
    st.boot_action = _entry_list(recorder, "action")
    st.boot_ok = _entry_list(recorder, "ok")
    # Log-only entries (always logged, never displayed) -- see _ManifestContext.quiet
    st.boot_quiet = _entry_list(recorder, "quiet")
    # Display sections: list of (header, action_entries, ok_entries)
    st.display_sections = []
    # Pass-level shared-lib publish/link collector: both emission sites (each
    # plugin's manifest phase and the Step 4c sweep) record successes here and
    # Step 4c renders ONE aggregated display line for the whole pass.
    st.shared_lib_links = _SharedLibLinkLog()
    # Deferred log blocks, written at Step 6 (see _pass_write_logs).
    st.deferred_plugin_logs = []

    _pass_path_repair_entry(st.path_repair_result, st.boot_ok)
    # Verbose-only: names the interpreter every manifest command of this pass
    # sees, so an author reading bootstrap.log finds the variable.
    from . import interpreter_env
    st.boot_ok.append(
        f"python: {interpreter_env.ENGINE_VAR}={st.engine_python}")
    if st.project_python_entry:
        st.boot_ok.append(st.project_python_entry)


def _pass_path_repair_entry(path_repair_result, ok_entries):
    if not path_repair_result.changed:
        return
    details = []
    if path_repair_result.deduped:
        details.append(f"deduped {path_repair_result.deduped}")
    if path_repair_result.restored:
        details.append(f"restored {path_repair_result.restored} from registry")
    # Logged as ok (verbose-only): PATH bloat returns next session, so this
    # is a transient cleanup, not a persistent remediation worth surfacing.
    ok_entries.append(
        f"PATH repaired: {path_repair_result.before_entries} -> "
        f"{path_repair_result.after_entries} entries "
        f"({', '.join(details)})"
    )


def _pass_identity(st):
    """Locate the plugins dir and name this bootstrap: marketplace, name, version."""
    plugin_root = st.plugin_root
    # Detect plugins directory (where installed_plugins.json lives)
    # Dev layout: ~/Dev/<marketplace>/plugins/bootstrap -> one up
    # Cache layout: ~/.claude/plugins/cache/<marketplace>/bootstrap/<ver> -> walk up to ~/.claude/plugins/
    st.plugins_dir = _find_plugins_dir(plugin_root)
    # Marketplace name: `name` in <checkout>/.claude-plugin/marketplace.json for a
    # dev layout, else the basename two levels up (the cache layout:
    # cache/plugins-kit/bootstrap/0.5.0 -> plugins-kit). A manifest that exists
    # but yields no name raises here and surfaces through the crash path.
    st.marketplace_name = marketplace_name = marketplace_name_for(plugin_root)
    plugin_json_path = os.path.join(plugin_root, ".claude-plugin", "plugin.json")
    boot_plugin_name = "bootstrap"
    version = ""
    try:
        with open(plugin_json_path, "r") as f:
            pj = json.load(f)
            boot_plugin_name = pj.get("name", "bootstrap")
            version = pj.get("version", "")
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    st.boot_plugin_name = boot_plugin_name
    st.version = version
    version_suffix = f"@{version}" if version else ""
    st.bootstrap_label = f"{marketplace_name}:{boot_plugin_name}{version_suffix}" if marketplace_name else f"{boot_plugin_name}{version_suffix}"


def _pass_version_change(st):
    """Step 2b: version change detection against the last_version stamp.

    The last_version stamp is the engine's GLOBAL stamp (in data_dir) -- routed
    through the stamps module's single atomic-write + safe-read convention.
    See bootstrap_lib/stamps.py.
    """
    from .stamps import global_stamp
    version = st.version
    action_entries = []
    ok_entries = []
    if version:
        last_version_stamp = global_stamp(st.data_dir, "last_version")
        last_version = last_version_stamp.read()
        if last_version:
            # Compared by semver, not string equality: only a genuine UPGRADE
            # is an action. The reverse direction (an older binary running
            # after a newer one) is normal -- a dev tree, or a resident older
            # session -- and reporting it as "updated: 0.62.0 -> 0.61.0" reads
            # as a downgrade that never happened.
            if _parse_semver(version) > _parse_semver(last_version):
                action_entries.append(f"updated: {last_version} -> {version}")
            elif _parse_semver(version) < _parse_semver(last_version):
                ok_entries.append(
                    f"engine {version} ran (a newer {last_version} ran "
                    "previously -- dev tree or older resident session)"
                )
        else:
            action_entries.append(f"installed: {version}")
        # --console returns before the engine_ran_version stamp, so a console
        # run that advanced last_version would leave the two stamps
        # inconsistent and manufacture a phantom transition on the next real
        # pass. Console debug runs write no state; this is that contract.
        if not st.args.console:
            last_version_stamp.write(version)
    st.boot_action.extend(action_entries)
    st.boot_ok.extend(ok_entries)


def _pass_self_setup(st):
    """Step 3: self-setup (tools, PATH, venv from config.self_setup) -- every session.

    Then Step 3b: activate bootstrap venv site-packages so PyYAML is available.
    """
    self_setup = st.config.get("self_setup", {})
    action_entries = []
    ok_entries = []
    failures = _process_self_setup(
        self_setup, st.current_os, st.data_dir, st.plugin_root,
        action_entries, ok_entries, plugin_name=st.boot_plugin_name,
        quiet_entries=st.boot_quiet,
    )
    st.boot_action.extend(action_entries)
    st.boot_ok.extend(ok_entries)

    if failures:
        st.all_failures.extend(failures)

    _activate_bootstrap_venv(st.data_dir)


def _pass_registry_repair(st):
    """Step 3b2: repair malformed registry records.

    "chimera" (a user-scope record carrying projectPath) and "orphan project"
    (a project-scope record naming no project), both duplicated alongside
    well-formed records. Once per pass and BEFORE any plugins phase (layered
    Step 3c and the per-plugin Step 4 both run _phase_plugins), so version
    checks and updates read a clean registry. Silent no-op on a healthy
    registry.
    """
    from .registry_repair import (
        apply_repair,
        describe_repair,
        describe_unrepairable,
        find_unrepairable,
        load_registry,
    )
    _registry_path = os.path.join(st.plugins_dir, "installed_plugins.json")
    _repair_result = apply_repair(_registry_path)
    if getattr(_repair_result, "error", ""):
        st.boot_action.append(
            f"registry: repair failed - {_repair_result.error}"
        )
    elif _repair_result:
        st.boot_action.append(describe_repair(_repair_result))
    else:
        st.boot_ok.append("registry: no malformed records")

    # Refs the healthy-survivor guard refused to touch. Read post-repair so the
    # report reflects the registry as it now stands. Visible (action entry): a
    # skipped ref is a machine still carrying a defect we chose not to fix.
    _repair_skipped = find_unrepairable(load_registry(_registry_path))
    if _repair_skipped:
        st.boot_action.append(describe_unrepairable(_repair_skipped))


def _pass_snapshot_installed(st):
    """Snapshot installed plugin refs BEFORE any install this pass runs.

    Claude Code loaded plugins at session start, before this hook -- so any
    plugin that ENTERS the registry during this pass (layered manifest,
    per-plugin, or script install) is not active in the running session yet
    (needs /reload-plugins or a restart). The after-snapshot diff (post Step
    4b) drives the Step 4d reload nag. We diff the registry directly rather
    than reusing Step 4b's new_plugins because a layered `plugins:` install
    lands in the registry BEFORE Step 4's scan and is absorbed by Step 4
    (never appearing in new_plugins) -- the gap the cache-kit end-to-end test
    surfaced.
    """
    st.registry_for_diff = os.path.join(st.plugins_dir, "installed_plugins.json")
    # Both snapshots take the same registry-v2-empty cache fallback (the
    # registry can stay {"plugins": {}} forever), or the diff is meaningless.
    _refs_for_diff = _load_enabled_refs(st.args.project_dir)
    st.installed_refs_before = set(
        _read_installed_plugins(st.registry_for_diff, enabled_refs=_refs_for_diff))


def _pass_load_layered(st):
    """Step 3c: load the layered bootstrap manifests (user + project level).

    Includes Step 3c-pull, which can move the project checkout and so forces a
    reload, and the parse-error report for every layer that failed to parse.
    """
    args, data_dir = st.args, st.data_dir
    kinds = getattr(st, "layer_kinds", None)
    # Deprecation: warn if legacy user-bootstrap.json exists
    legacy_path = os.path.join(data_dir, "user-bootstrap.json")
    if os.path.isfile(legacy_path) and (kinds is None or "legacy" in kinds):
        st.boot_action.append(
            "DEPRECATED: user-bootstrap.json found in data dir. "
            "Migrate to ~/.claude/bootstrap.json (still processed this session)."
        )

    st.layered_manifest, st.layered_parse_errors, st.profile_state = (
        _pass_read_layers(st))
    st.project_pull_notices = []
    _pass_project_git_pull(st)
    for pe in st.layered_parse_errors:
        _append_detail(
            st.boot_action,
            f"layered manifest {pe['path']}: PARSE FAILED - {pe['error']}",
            display="layered manifest: PARSE FAILED",
        )
        st.all_failures.append({
            "type": "manifest_parse",
            "path": pe["path"],
            "message": pe["error"],
            "agent_msg": (
                f"The bootstrap manifest at {pe['path']} failed to parse "
                f"({pe['error']}). Open the file, fix the JSON syntax, and "
                "ask the user to type 'fix-all' to re-run bootstrap. Common "
                "causes: missing/extra commas, unquoted keys, trailing commas."
            ),
            "plugin": "bootstrap",
            "persist_across_sessions": True,
        })


def _pass_read_layers(st):
    """The layered manifests this pass reads: every layer, or only
    ``st.layer_kinds`` when the run kind sets it (the project kind)."""
    kinds = getattr(st, "layer_kinds", None)
    if kinds is None:
        return _load_layered_manifests_ex(st.args.project_dir, st.data_dir)
    return _load_layered_manifests_ex(st.args.project_dir, st.data_dir, kinds=kinds)


def _pass_project_git_pull(st):
    """Step 3c-pull: fast-forward the project checkout itself, FIRST.

    So every later phase -- tools, git_config, project_venv, project_npm, a
    project's check/fix entries -- converges on the updated tree in this same
    pass. A moved HEAD may carry a changed .claude/bootstrap.json, so the
    manifest is reloaded. Skipped over a parse error: a broken manifest drives
    nothing.
    """
    args = st.args
    pull_def = (st.layered_manifest or {}).get("project_git_pull")
    if not (args.project_dir and not st.layered_parse_errors and pull_def is not None):
        return
    pull_quiet = []
    pull_action, pull_ok, pull_failures, pull_notice, pull_moved = _process_project_git_pull(
        pull_def, args.project_dir, quiet_entries=pull_quiet)
    _extend_config_entries(st, pull_action, pull_ok, pull_quiet)
    st.all_failures.extend(pull_failures)
    if pull_notice:
        st.project_pull_notices.append(pull_notice)
    if pull_moved:
        st.layered_manifest, st.layered_parse_errors, st.profile_state = (
            _pass_read_layers(st))


def _extend_config_entries(st, actions, oks, quiets):
    """Fold a layered-config helper's plain lists into bootstrap's own lists.

    _reprefix, not an f-string: an f-string produces a plain str and drops
    the entry's authored short label and detail (see records.Entry).
    """
    st.boot_action.extend(_reprefix(e, "config: ") for e in actions)
    st.boot_ok.extend(_reprefix(e, "config: ") for e in oks)
    st.boot_quiet.extend(_reprefix(e, "config: ") for e in quiets)


def _pass_tiers_and_uninstalls(st):
    """Step 3c-tiers, then Step 3c-uninstall."""
    args = st.args
    # Step 3c-tiers: resolve profile plugin tiers against what is installed,
    # BEFORE the layered manifest drives any phase. The rewritten plugins list
    # replaces the authored one (tiered entries carry the install mode the
    # resolver decided), and the removals the user recorded are carried out
    # here. See _process_plugin_tiers.
    tier_action, tier_ok, tier_quiet = [], [], []
    st.layered_manifest, tier_failures = _process_plugin_tiers(
        st.layered_manifest, st.profile_state, args.project_dir,
        tier_action, tier_ok, tier_quiet)
    _extend_config_entries(st, tier_action, tier_ok, tier_quiet)
    st.all_failures.extend(tier_failures)

    # Step 3c-uninstall: plugins[] entries marked `uninstall: true` (written by
    # a profile switch, or by hand). After the tiers, so an entry for a plugin
    # the selected profile still wants installed is seen as the conflict it is.
    un_action, un_ok, un_quiet = [], [], []
    st.layered_manifest, un_failures = _process_plugin_uninstall_entries(
        st.layered_manifest, st.profile_state, args.project_dir,
        un_action, un_ok, un_quiet)
    _extend_config_entries(st, un_action, un_ok, un_quiet)
    st.all_failures.extend(un_failures)


def _pass_discovery_inputs(st):
    """Plugin discovery inputs, shared by Step 3c-mkt and Step 4."""
    args = st.args
    st.registry_path = registry_path = os.path.join(st.plugins_dir, "installed_plugins.json")

    # In dev layout the registry lists all repo plugins, not just enabled ones.
    # Build an enabled_refs filter from settings.json + production registry so only
    # actively-enabled plugins are bootstrapped. Production layout is unaffected
    # (its registry is already authoritative).
    st.home = home = os.environ.get("HOME") or os.path.expanduser("~")
    st.prod_registry = prod_registry = os.path.normpath(
        os.path.join(home, ".claude", "plugins", "installed_plugins.json"))
    is_dev_layout = os.path.normpath(registry_path) != prod_registry
    # A claudx session (CLAUDE_PLUGIN_TEST) is the exception: claude_plugin_test.py
    # already filtered by enablement before writing the synthetic registry (or
    # took everything for --all), so that registry IS the selection and the real
    # settings must not narrow it (dev-only plugins are enabled nowhere).
    is_claudx_session = is_dev_layout and bool(os.environ.get("CLAUDE_PLUGIN_TEST"))
    st.enabled_refs = (
        _load_enabled_refs(args.project_dir)
        if is_dev_layout and not is_claudx_session else None
    )

    # Registry-v2 fallback filter: newer Claude Code keeps installed_plugins.json
    # at {"plugins": {}} for marketplace installs, so cache-derived fallback
    # entries need their own enablement source (settings enabledPlugins). In the
    # dev layout enabled_refs already carries it; otherwise load it here.
    st.fallback_refs = (st.enabled_refs if st.enabled_refs is not None
                        else _load_enabled_refs(args.project_dir))


def _pass_plugin_sort_key(st):
    """Sort: bootstrap plugin first, then same-marketplace plugins, then others."""
    boot_plugin_name, marketplace_name = st.boot_plugin_name, st.marketplace_name

    def _plugin_sort_key(pi):
        if pi.name == boot_plugin_name and pi.marketplace == marketplace_name:
            return (0, pi.name)
        if pi.marketplace == marketplace_name:
            return (1, pi.name)
        return (2, pi.name)
    return _plugin_sort_key


def _pass_list_plugins(st):
    """List the enabled plugins, saving a changed discovery cache."""
    from .plugin_resolve import list_enabled_plugins
    plugins, cache_changed = list_enabled_plugins(
        st.config, st.registry_path, st.plugins_dir, st.enabled_refs,
        fallback_enabled_refs=st.fallback_refs,
    )
    if cache_changed:
        from .config import save_config
        save_config(st.data_dir, st.config)
    plugins.sort(key=_pass_plugin_sort_key(st))
    return plugins


def _pass_marketplace_barrier(st):
    """Step 3c-mkt: marketplace barrier.

    Every marketplaces[] entry -- the layered manifest's and every enabled
    plugin manifest's, bootstrap's own alwaysUpdate entry included -- is
    settled HERE, before the first plugins phase (layered Step 3c, then
    Step 4) compares an installed version with a marketplace clone. Without it
    the layered plugins phase read a clone that Step 4 refreshed only
    afterwards, so a published update applied one pass late. It runs after
    self-setup and registry repair (above), and the manifests keep their Step
    3c/4 order, so a layered pin still wins. See _marketplace_barrier for the
    CLI-missing (fresh install) case.
    """
    barrier_plugins = _pass_list_plugins(st)
    st.all_failures.extend(_marketplace_barrier(
        st.layered_manifest, barrier_plugins, st.current_os, st.data_dir,
        st.plugin_root, st.args.project_dir, st.version, st.boot_action,
        st.boot_ok, st.boot_quiet,
    ))


def _pass_interpreter_env(st):
    """Step 3c-python (interface-v3 section 3).

    BEFORE the layered manifest is processed so its commands see both names:
    (1) the two machine-wide opt-outs, read from USER layers only; (2)
    BOOTSTRAP_PYTHON persistence and the shell hook; (3) a fresh,
    manifest-aware project default (subdir, project_python) that ignores the
    record.
    """
    from . import interpreter_env
    args = st.args
    parse_errors = bool(st.layered_parse_errors)
    ie_user_layers, ie_project_layers = _interpreter_env_layers(
        args.project_dir, st.profile_state)
    ie_persist, ie_shell_hook, ie_notes = interpreter_env.interpreter_env_settings(
        ie_user_layers, parse_errors=parse_errors,
        project_layers=ie_project_layers)
    st.boot_ok.extend(ie_notes)
    ie_action, ie_ok, ie_failures = _process_interpreter_env(
        ie_persist, ie_shell_hook, current_os=st.current_os, data_dir=st.data_dir,
        parse_errors=parse_errors)
    st.boot_action.extend(ie_action)
    st.boot_ok.extend(ie_ok)
    st.all_failures.extend(ie_failures)
    st.project_python_source = None
    if args.project_dir:
        _pp_value, st.project_python_source = _export_project_default_for_pass(
            args.project_dir, st.layered_manifest, st.project_key,
            st.boot_ok, st.boot_quiet,
            user_layers=ie_user_layers, project_layers=ie_project_layers)


def _pass_layered_manifest(st):
    """Step 3c proper: run the merged layered manifest's phases as "config".

    Then Step 3c2: surface the resolved bootstrap profile (errors, warnings,
    an applied chain, and the attended-signal note) into this pass's entries
    and failures -- see _report_profile_state's docstring for why the note is
    folded in HERE rather than computed later at Step 8.
    """
    if st.layered_manifest:
        action_entries = []
        ok_entries = []
        quiet_entries = []
        failures = _process_manifest(
            st.layered_manifest, st.current_os, st.data_dir, st.plugin_root,
            action_entries, ok_entries, plugin_name="config",
            project_dir=st.args.project_dir,
            quiet_entries=quiet_entries, shared_lib_links=st.shared_lib_links,
        )
        # Log-only detail represented by an adjacent display summary.
        # bootstrap_action_entries feeds both the log and bootstrap's display
        # section, so quiet entries ride in the log-only list instead.
        _extend_config_entries(st, action_entries, ok_entries, quiet_entries)
        if failures:
            st.all_failures.extend(failures)

    st.all_failures.extend(_report_profile_state(
        st.profile_state, st.boot_action, st.boot_ok, st.boot_quiet))


def _pass_project_venv(st):
    """Step 3d: project_venv from the layered manifest (needs --project-dir).

    Then Step 3d-record: the project interpreter (or the opt-out) this pass
    settled on is recorded for the hook prelude and the always lane (write
    policy in interpreter_env.write_record). Skipped when a layered manifest
    failed to parse: the broken layer may be the one holding project_python.
    """
    from . import interpreter_env
    args = st.args
    lm = st.layered_manifest
    st.project_venv_def = project_venv_def = lm.get("project_venv") if lm else None
    if project_venv_def and args.project_dir:
        pv_quiet = []
        pv_action, pv_ok, pv_failures = _process_project_venv(
            project_venv_def, args.project_dir, quiet_entries=pv_quiet)
        # A venv this pass has verified replaces the Step 3c default; Step 3e
        # (env_checks) and Step 4 (plugin manifests) see it. A higher-priority
        # Step 3c outcome is kept: an opted-out project exports no project
        # interpreter at all, and an activated VIRTUAL_ENV outranks the venv.
        # A malformed OPTIONAL shared_lib_imports entry is reported (it stays in
        # all_failures below) but does not withhold the interpreter export: the
        # venv itself is valid and only that one library goes unlinked. Every
        # venv-level failure still gates the export exactly as before.
        if not [f for f in pv_failures if f.get("blocks_venv", True)]:
            _pass_export_venv_python(st, project_venv_def, pv_ok)
        _extend_config_entries(st, pv_action, pv_ok, pv_quiet)
        st.all_failures.extend(pv_failures)

    if args.project_dir and st.project_python_source:
        _maintain_project_python_record(
            st.data_dir, st.project_key, os.environ.get(interpreter_env.PROJECT_VAR, ""),
            st.project_python_source, bool(st.layered_parse_errors),
            st.boot_ok, st.boot_quiet)


def _pass_export_venv_python(st, project_venv_def, pv_ok):
    from . import interpreter_env
    if st.project_python_source in _PROJECT_PYTHON_OUTRANKS_VENV:
        pv_ok.append(_kept_over_venv_entry(st.project_python_source))
        return
    project_python = _export_project_python(
        project_venv_def, st.args.project_dir)
    if project_python:
        st.project_python_source = "venv"
        pv_ok.append(
            f"project_venv: exported "
            f"{interpreter_env.PROJECT_VAR}={project_python} (process)")


def _pass_project_npm_and_links(st):
    """Step 3d2 (project_npm), Step 3d3 (agent_skills_link), Step 3d4 (links)."""
    args = st.args
    lm = st.layered_manifest
    # Step 3d2: Process project_npm from layered manifest (needs --project-dir).
    # After project_venv for the same reason project_venv sits where it does:
    # tools/path have already run, so npm (installed by the tools phase on a
    # fresh machine) resolves here even when this session's PATH was inherited
    # without it.
    project_npm_def = lm.get("project_npm") if lm else None
    if project_npm_def and args.project_dir:
        pn_quiet = []
        pn_action, pn_ok, pn_failures = _process_project_npm(
            project_npm_def, args.project_dir, quiet_entries=pn_quiet)
        _extend_config_entries(st, pn_action, pn_ok, pn_quiet)
        st.all_failures.extend(pn_failures)

    # Step 3d3: agent_skills_link -- link <project>/.agents/skills to
    # <project>/.claude/skills for Codex CLI discovery. Runs once per pass,
    # even when the merged layered manifest is empty (the field defaults to
    # enabled), and OUTSIDE _MANIFEST_PHASES -- see
    # _run_agent_skills_link_check's docstring for why.
    asl_value = lm.get("agent_skills_link") if lm else None
    asl_action, asl_ok, asl_failures = _run_agent_skills_link_check(
        args.project_dir, asl_value,
    )
    st.boot_action.extend(asl_action)
    st.boot_ok.extend(asl_ok)
    if asl_failures:
        st.all_failures.extend(asl_failures)

    # Step 3d4: project links -- the project layer's `links` list (path ->
    # target symlinks into ignored paths such as dev/tasks). Reads only
    # <project>/.claude/bootstrap.json; the merged value is passed solely so
    # a `links` declared in another layer is reported as ignored.
    pl_action, pl_ok, pl_failures = _run_project_links_check(
        args.project_dir, lm.get("links") if lm else None,
    )
    st.boot_action.extend(pl_action)
    st.boot_ok.extend(pl_ok)
    if pl_failures:
        st.all_failures.extend(pl_failures)


def _pass_env_json(st):
    """Step 3e: the layered env.json manifest (identity-bearing personalization).

    bootstrap-env-refactor spec 4.4. Placement is load-bearing: immediately
    AFTER the layered bootstrap.json manifest (env_vars -> tools -> fonts ->
    path -> project_venv -> project_npm have all run, so every variable and
    binary a personalization entry references already exists) and BEFORE
    plugin manifests (Step 4). Gated by this origin's record in the
    env_state.json stamp -- see _process_env_pass; a plain --console pass
    reads the gate but writes no stamp, exactly as it writes no queue (Step
    7b). env.json failures never affect the bootstrap.json phases above:
    software still provisions; personalization refuses to guess.
    """
    env_action_entries = []
    env_ok_entries = []
    env_quiet_entries = []
    env_failures = _process_env_pass(
        st.args.project_dir, st.current_os, st.data_dir, st.plugin_root,
        env_action_entries, env_ok_entries, engine_version=st.version,
        quiet_entries=env_quiet_entries,
        project_key=st.project_key,
        write_stamp=_pass_writes_queue_and_stamp(st.args),
    )
    st.boot_action.extend(_reprefix(e, "env: ") for e in env_action_entries)
    st.boot_ok.extend(_reprefix(e, "env: ") for e in env_ok_entries)
    st.boot_quiet.extend(_reprefix(e, "env: ") for e in env_quiet_entries)
    if env_failures:
        st.all_failures.extend(env_failures)


def _pass_ordered_plugins(st):
    plugins = _pass_list_plugins(st)
    return _order_plugins_by_shared_lib_dependencies(
        plugins,
        default_marketplace=st.marketplace_name,
        bootstrap_ref=(st.marketplace_name, st.boot_plugin_name),
    )


def _pass_bootstrap_plugin(st, plugin_info):
    _bootstrap_single_plugin_isolated(
        plugin_info, st.current_os, st.data_dir, st.all_failures,
        st.log_success, st.display_sections, st.deferred_plugin_logs, st.args,
        engine_version=st.version, shared_lib_links=st.shared_lib_links,
        recorder=st.recorder,
    )


def _pass_plugins(st):
    """Step 4: enabled plugins (auto-discovered via bootstrap.json presence).

    Then Step 4b: re-scan for plugins installed during Steps 3c/4 (e.g. a
    layered bootstrap.json declared a plugin to install via `claude plugin
    install`). The discovery inputs (registry_path, enabled_refs,
    fallback_refs, the sort key) are set up before Step 3c-mkt, which reads
    the same plugin set.
    """
    st.enabled_plugins = _pass_ordered_plugins(st)
    processed_plugin_keys = set()

    for plugin_info in st.enabled_plugins:
        processed_plugin_keys.add(_plugin_processed_key(plugin_info))
        _pass_bootstrap_plugin(st, plugin_info)

    phase2_plugins = _pass_ordered_plugins(st)
    st.new_plugins = _phase2_new_plugins(phase2_plugins, processed_plugin_keys)
    for plugin_info in st.new_plugins:
        _pass_bootstrap_plugin(st, plugin_info)


def _pass_self_register_declared(st):
    """Every plugin identity declared anywhere, plus the self-register candidates.

    Returns (candidates, declared_refs, declared_names, layer_refs, layer_names).
    """
    from .self_register import declared_plugin_ids
    sr_declared_refs, sr_declared_names = declared_plugin_ids(st.layered_manifest)
    sr_layer_refs, sr_layer_names = set(), set()
    for _sr_path, sr_kind, sr_data in _collect_manifest_layers(
            st.args.project_dir, st.data_dir)[0]:
        # Only the user-wide layers: the local file is shared by every project,
        # so a project layer removing an entry made it flip between projects.
        # The loader already drops a project-shadowed entry for that pass.
        if sr_kind in ("user", "legacy") and isinstance(sr_data, dict):
            r, n = declared_plugin_ids(sr_data)
            sr_layer_refs |= r
            sr_layer_names |= n
    sr_candidates = []
    for pi in st.enabled_plugins + st.new_plugins:
        pi_manifest_path = os.path.join(pi.install_path, "bootstrap.json")
        if not pi.marketplace or not os.path.isfile(pi_manifest_path):
            continue
        sr_candidates.append(f"{pi.marketplace}:{pi.name}")
        try:
            with open(pi_manifest_path, "r") as f:
                p_refs, p_names = declared_plugin_ids(json.load(f))
            sr_declared_refs |= p_refs
            sr_declared_names |= p_names
        except (json.JSONDecodeError, OSError):
            pass  # parse failure already surfaced by the per-plugin pass
    return sr_candidates, sr_declared_refs, sr_declared_names, sr_layer_refs, sr_layer_names


def _pass_self_register(st):
    """Step 4b2: self-register bootstrap-dependent plugins for auto-update.

    _phase_plugins only manages DECLARED plugins[] entries; everything else
    fell back to Claude Code's own autoUpdate, which reads the marketplace
    clone BEFORE this pass refreshes it -- one restart behind every publish.
    Any processed plugin that ships a bootstrap.json but has no plugins[]
    entry anywhere (merged layers or another plugin's manifest) is appended to
    ~/.claude/bootstrap.local.json with install: "manual" (update-only: an
    uninstalled plugin stays uninstalled; uninstalling is the only opt-out,
    and a deleted entry is re-added next pass). Entries take effect from the
    NEXT pass -- the plugin was just provisioned this one, so nothing is stale
    in the gap. Rationale + write-target choice: bootstrap_lib/self_register.py
    module docstring.
    """
    from .self_register import ensure_self_registration
    # A redirected test session (CLAUDE_BOOTSTRAP_DATA_ROOT, set by claudx)
    # skips this step. The local manifest is read from the REAL $HOME, which
    # the redirect does not move, so writing it would leak the session's
    # working-copy plugin set into the machine's config; writing under the
    # redirected root instead would be inert, because no layer is read there.
    # Self-registration exists to keep INSTALLED plugins updated, which is a
    # machine effect a claudx session does not test.
    sr_redirected = bool(os.environ.get("CLAUDE_BOOTSTRAP_DATA_ROOT"))
    (sr_candidates, sr_declared_refs, sr_declared_names,
     sr_layer_refs, sr_layer_names) = _pass_self_register_declared(st)
    if sr_redirected:
        sr_actions, sr_oks = [], [
            "self-register: skipped (CLAUDE_BOOTSTRAP_DATA_ROOT is set; a "
            "redirected session never writes ~/.claude/bootstrap.local.json)"]
    else:
        sr_actions, sr_oks = ensure_self_registration(
            os.path.join(st.home, ".claude", "bootstrap.local.json"),
            sr_candidates, sr_declared_refs, sr_declared_names,
            layer_declared_refs=sr_layer_refs,
            layer_declared_names=sr_layer_names,
        )
    # Built by ensure_self_registration as plain lists, so they carry no
    # RecordingList; record them explicitly rather than let the one code path
    # that bypasses the list-level hook go unrecorded.
    _record_entries(st.recorder, "action", sr_actions, section="self-register")
    _record_entries(st.recorder, "ok", sr_oks, section="self-register")
    if sr_actions or sr_oks:
        sr_label = f"{st.bootstrap_label} self-register"
        st.display_sections.append((sr_label, sr_actions, sr_oks))
        sr_log = sr_actions + (sr_oks if st.log_success else [])
        if sr_log and not st.args.console:
            # Deferred to Step 6 (like plugin logs, the Step 4c sweep, and the
            # Step 4d notice): writing now would leak the block back through
            # Step 5's shell_content read, so every self-register line would be
            # emitted twice -- once from its display section, once verbatim from
            # the log.
            st.deferred_plugin_logs.append((st.data_dir, sr_label, sr_log))


def _pass_env_records(st):
    """Step 4b3: record the env names a gate-skipped session would otherwise never see.

    Derived from the same plugin list and the same bootstrap.json gate as the
    per-plugin <PLUGIN>_ROOT export above, so the record carries exactly what
    this pass exported -- see _maintain_env_records. Placed after Step 4b (so
    a plugin installed mid-pass is in it) and before Step 5/6 (so its entries
    reach bootstrap.log, which Step 6 writes). bootstrap_quiet_entries /
    bootstrap_ok_entries are RecordingLists, so the appends land in the pass
    record without an explicit _record_entries; bootstrap's display section
    was already snapshotted above, which is correct here -- a record rewrite
    is log-only, never a display item.
    """
    _maintain_env_records(
        st.data_dir, st.enabled_plugins + st.new_plugins,
        st.boot_ok, st.boot_quiet,
    )


def _pass_shared_libs(st):
    """Step 4c: shared-lib convergence sweep, Step 4c1 revocation, Step 4c2 project links.

    Every owner has now published (Steps 4 + 4b), so re-link all consumers in
    one go -- a consumer processed before its owner no longer waits for the
    next session. Silent in steady state (already-linked consumers report
    "cached" -> verbose-only); only a genuinely converged or failed link
    surfaces. See _shared_lib_convergence_sweep.
    """
    all_plugins = st.enabled_plugins + st.new_plugins
    sweep_actions, sweep_quiets, sweep_oks, sweep_failures = _shared_lib_convergence_sweep(
        all_plugins, st.data_dir, st.shared_lib_links, engine_version=st.version,
    )
    if sweep_failures:
        st.all_failures.extend(sweep_failures)
    # Step 4c1: revoke standalone-interpreter links whose recorded owner no
    # longer publishes the library. After the sweep so every owner manifest
    # has been through its own pass; see _revoke_standalone_links.
    rv_actions, rv_oks, rv_failures = _revoke_standalone_links(
        all_plugins, st.data_dir, engine_version=st.version)
    sweep_actions = sweep_actions + rv_actions
    sweep_oks = sweep_oks + rv_oks
    st.all_failures.extend(rv_failures)
    # Step 4c2: link the declared project_venv shared libs. Deliberately HERE,
    # after the sweep (every owner has published), and NOT inline at Step 3d,
    # which runs before any owner publishes and would soft-skip on a first pass.
    pl_actions, pl_quiets, pl_oks = _pass_link_project_shared_libs(st)
    sweep_actions = sweep_actions + pl_actions
    sweep_quiets = sweep_quiets + pl_quiets
    sweep_oks = sweep_oks + pl_oks
    # ONE aggregated display line for every shared-lib success in the pass, from
    # BOTH emission sites (per-plugin manifest phase + this sweep), deduped and
    # grouped by lib -- the per-plugin lines are log-only (see _SharedLibLinkLog).
    # Failures are untouched: they stay in sweep_actions, per-plugin and loud.
    link_summary = st.shared_lib_links.summary()
    if link_summary:
        sweep_actions = sweep_actions + [link_summary]
    _pass_shared_libs_report(st, sweep_actions, sweep_quiets, sweep_oks)


def _pass_link_project_shared_libs(st):
    """Step 4c2: link the project_venv's declared shared libs into the project venv.

    Returns (actions, quiets, oks); failures go to st.all_failures.
    """
    if not (st.project_venv_def and st.args.project_dir):
        return [], [], []
    pl_actions, pl_quiets, pl_oks, pl_failures = _link_project_shared_libs(
        st.project_venv_def, st.args.project_dir, st.data_dir, st.shared_lib_links)
    st.all_failures.extend(pl_failures)
    return pl_actions, pl_quiets, pl_oks


def _pass_shared_libs_report(st, sweep_actions, sweep_quiets, sweep_oks):
    _record_entries(st.recorder, "action", sweep_actions, section="shared-libs")
    _record_entries(st.recorder, "quiet", sweep_quiets, section="shared-libs")
    _record_entries(st.recorder, "ok", sweep_oks, section="shared-libs")
    if not (sweep_actions or sweep_quiets or sweep_oks):
        return
    sweep_label = f"{st.bootstrap_label} shared-libs"
    st.display_sections.append((sweep_label, sweep_actions, sweep_oks))
    sweep_log = sweep_actions + sweep_quiets + (sweep_oks if st.log_success else [])
    if sweep_log and not st.args.console:
        # Deferred to Step 6 (like plugin logs and the Step 4d notice):
        # writing now would leak the block back through Step 5's
        # shell_content read, so the block would ALSO be emitted verbatim
        # into the display -- duplicating the aggregate line and dragging
        # the log-only quiet entries (with their .pth paths) onto it.
        st.deferred_plugin_logs.append((st.data_dir, sweep_label, sweep_log))


def _pass_notice(st, text):
    """One informational notice section, deferred to Step 6 outside console mode.

    Deferred (like plugin logs): writing now would leak the block back through
    Step 5's shell_content read and the notice would appear twice in the
    emitted display.
    """
    label = f"{st.bootstrap_label} notice"
    st.display_sections.append((label, [text], []))
    if not st.args.console:
        st.deferred_plugin_logs.append((st.data_dir, label, [text]))


def _pass_notices(st):
    """Step 4d: reload/restart advisory, then the project_git_pull notices.

    Any plugin that ENTERED the registry during this pass -- a layered
    `plugins:` install (Step 3c), a per-plugin install, or a script install
    (Step 4b) -- is not yet loaded by Claude Code (it loaded plugins at
    session start, before this hook installed them). We detect them by
    diffing the registry (before Step 3c vs now), NOT Step 4b's new_plugins,
    which misses layered installs absorbed by Step 4. A plugin merely updated
    at session start was already loaded by the restart that updated it, so it
    is not noticed. These are informational display lines, NOT action-required
    items: whether and when to restart is the user's call, so the notice rides
    in the normal display output with no relay directive telling Claude to
    surface it. Toggle off via config "notify_reload_needed".
    """
    if st.config.get("notify_reload_needed", True):
        # Same cache fallback as the "before" snapshot at Step 3b, so a plugin
        # installed mid-pass on a registry-v2-empty machine still surfaces.
        newly_installed = _resolve_newly_installed(
            st.installed_refs_before,
            _read_installed_plugins(st.registry_for_diff, enabled_refs=st.fallback_refs),
        )
        notices = [a for a in (
            _reload_advice(newly_installed),
            # Bootstrap self-staleness: a newer bootstrap is cached but this session
            # loaded the old one. /reload-plugins won't re-fire its SessionStart pass.
            # Unlike the reload nag above, this is a single-point registry lookup
            # (no before/after snapshot), so the registry-v2-empty cache fallback
            # is safe to wire in directly.
            _bootstrap_stale_advice(st.version, st.boot_plugin_name, st.marketplace_name,
                                    st.prod_registry, data_dir=st.data_dir,
                                    enabled_refs=st.fallback_refs),
        ) if a]
        for advice in notices:
            _pass_notice(st, advice)

    # The project_git_pull outcome (Step 3c-pull) rides the same notice channel:
    # informational, no relay directive, kept on every display path. Not gated
    # by notify_reload_needed -- the user opted into the pull, and a blocked
    # update they never hear about is the silent failure the feature exists to
    # prevent.
    for notice in st.project_pull_notices:
        _pass_notice(st, notice)


def _pass_codex_hook(st):
    """Step 4e: a clean Claude bootstrap pass arms the USER-level Codex adapter.

    The SessionStart adapter lives in $CODEX_HOME/hooks.json, and bootstrap's
    legacy entries are stripped from <project>/.codex/hooks.json. Nothing is
    ever created under the project or the session cwd. The hook invokes the
    stable `bootstrap` executable rather than pinning a versioned plugin-cache
    path. Do not install it after an incomplete pass.
    """
    args = st.args
    codex_hook_actions, codex_hook_oks, codex_hook_failures = (
        _run_codex_hook_setup(
            args.project_dir,
            console=args.console,
            existing_failures=st.all_failures,
        )
    )
    st.all_failures.extend(codex_hook_failures)

    if not (codex_hook_actions or codex_hook_oks):
        return
    _record_entries(st.recorder, "action", codex_hook_actions, section="codex-hook")
    _record_entries(st.recorder, "ok", codex_hook_oks, section="codex-hook")
    codex_hook_label = f"{st.bootstrap_label} codex-hook"
    st.display_sections.append((codex_hook_label, codex_hook_actions, codex_hook_oks))
    codex_hook_log = codex_hook_actions + (
        codex_hook_oks if st.log_success else [])
    if codex_hook_log and not args.console:
        st.deferred_plugin_logs.append((st.data_dir, codex_hook_label, codex_hook_log))


def _pass_write_logs(st):
    """Step 5 (read the shell's log entries) then Step 6 (write the engine's).

    Returns the shell content read back from bootstrap.log ("" in console mode).
    """
    from .log import write_log_block
    args, data_dir, start_time = st.args, st.data_dir, st.start_time
    # Step 5: Read shell log entries BEFORE writing any engine entries to the log.
    # Plugin log writes are deferred to step 6 to avoid the bootstrap plugin's
    # ok_entries leaking back through shell_content (its data_dir == engine data_dir).
    if not args.console:
        shell_content = _read_new_log_entries(data_dir, start_time=start_time)
    else:
        shell_content = ""  # Console mode: shell already printed its entries

    # Step 6: Write log entries (bootstrap + plugins) -- after reading shell entries
    # Skip in console mode -- no file writes.
    #
    # ok_entries remain gated on log_success. That gate still does real work
    # here -- the log IS read back (_read_new_log_entries), so an ok entry
    # written now would reappear in the next pass's display -- but it is no
    # longer a RETENTION decision: every ok entry lands in the pass record
    # regardless (records.py). Turning it on or off changes what is easy to
    # read in bootstrap.log, never what is kept.
    bootstrap_log_entries = st.boot_action + st.boot_quiet + (st.boot_ok if st.log_success else [])
    if bootstrap_log_entries and not args.console:
        write_log_block(data_dir, st.bootstrap_label, bootstrap_log_entries, start_time=start_time)
    for plugin_data_dir, plugin_label, plugin_log_entries in st.deferred_plugin_logs:
        if plugin_log_entries and not args.console:
            write_log_block(plugin_data_dir, plugin_label, plugin_log_entries, start_time=start_time)
    return shell_content


def _pass_display_lines(display_sections):
    """Step 7: build display from sections -- actions only, never ok entries.

    ok entries are written to the log file (gated by log_success) for
    debugging via `tail bootstrap.log`, but never surface in the user-facing
    hook output.
    """
    display_lines = []
    for header, actions, _oks in display_sections:
        if not actions:
            continue
        # Width-limited like every other collated surface. An entry that would
        # overflow renders its AUTHORED short label (Entry.short, set via
        # _append_detail(display=...)) or a whole clause derived at a separator
        # -- never a mid-word cut. The full diagnostic stays in bootstrap.log
        # and the pass record.
        display_lines.append(f"--- {header}: {_numbered(actions)} ---")
    return display_lines


def _pass_elevation(st):
    """Step 7b: elevation queue -> ONE per-OS remediation script.

    Returns True when the pass is done: a --fix-all run launched the fix
    runner, which completed and spawned a re-check pass that has emitted its
    own results.

    Harvest every `elevation` descriptor deferred during this pass (apt
    packages, elevated commands, a missing-brew installer signal), regenerate
    queue.json when the queue is non-empty, and DELETE a stale queue when it
    is empty (the ops succeeded, so the item clears). When a queue was
    written, append ONE aggregated fix-all item naming what it covers; the
    per-item needs_elevation failures are suppressed by the message layer,
    which the aggregate speaks for. See bootstrap_lib/fix_queue.py and
    analysis-dividing-line.md section 4.3.

    On a --fix-all run (the user TYPED 'fix-all' -- explicit consent for
    elevation) the step additionally LAUNCHES the fix runner, waits for it,
    and on success spawns a re-check pass so the deferred items clear in the
    same fix-all cycle. SessionStart/background passes never launch. Plain
    --console debug runs (no --fix-all) skip the step entirely, preserving
    their "no file writes" contract -- and, for the same reason, write no env
    stamp, so a console pass can never close the env gate without updating
    the queue. The console re-check pass a fix-all spawns (--recheck) is the
    exception: it rewrites the queue (no launch, no fix-all item) AND stamps,
    so the fixed items clear in the same fix-all cycle.
    """
    args = st.args
    if not args.console or args.fix_all:
        if _elevation_step(st.all_failures, st.current_os, st.data_dir, args,
                           st.plugin_root, st.bootstrap_label):
            # The runner completed; a re-check pass was spawned and has emitted
            # its own results -- this pass is done. Record first: the re-check
            # records the POST-fix state, so without this the pre-fix failures
            # that motivated the run would exist nowhere.
            _record_failures(st.recorder, st.all_failures)
            return True
    elif getattr(args, "recheck", False):
        _elevation_step(st.all_failures, st.current_os, st.data_dir, args,
                        st.plugin_root, st.bootstrap_label, rewrite_only=True)
    return False


def _pass_console_report(st, display_lines):
    """Console mode: plain text to stdout, no JSON; exit 1 under --exit-status."""
    all_failures = st.all_failures
    for line in display_lines:
        print(line)
    # A console pass never prompts (Step 8's profile directive is for a
    # session); it names the command that does the choosing instead.
    if st.profile_state.status in ("unselected", "unknown"):
        print("profile: none selected -- run 'bootstrap profile'")
    if all_failures:
        print(f"\n{st.bootstrap_label} -> {len(all_failures)} failure(s):")
        for f in all_failures:
            print(f"  - [{f['type']}] {f.get('name') or ''}")
            # The message is where the actionable detail lives -- for the
            # elevation_script item on a fix-all run it carries the launch
            # OUTCOME (UAC declined / runner exit code / timed out), which
            # this summary used to drop entirely: a failed fix-all printed
            # nothing but the item's own name, leaving the conversation
            # blind to WHY (observed live, 0.49.0).
            detail = f.get("message") or f.get("user_msg") or ""
            for line in detail.splitlines():
                print(f"      {line}")
            if output := f.get("install_output"):
                from .records import redact
                limit = 2000
                diagnostic = redact(output)
                for line in diagnostic[:limit].splitlines():
                    printable = "".join(c for c in line if c.isprintable() or c == "\t")
                    print(f"      {printable}")
                if len(diagnostic) > limit:
                    print("      [more installer output in bootstrap_events.jsonl]")
    # Console writes no log and no stamps -- that is its contract, and it is
    # why a console pass used to leave no trace of what it changed. An
    # append-only record breaks neither rule, and a console pass against a
    # wedged machine is exactly the state worth having evidence of.
    st.recorder.record("emit", "\n".join(display_lines), channel="console")
    if getattr(st.args, "exit_status", False) and all_failures:
        sys.exit(1)


def _pass_emit(st, shell_content, display_lines):
    """Step 8: emit results (shell entries + section entries), threading the profile prompt."""
    parts = []
    if shell_content:
        # The shell hook's own log block, read back from bootstrap.log. Recorded
        # here so the record covers the whole pass, not just its Python half.
        st.recorder.record("shell", shell_content)
        parts.append(shell_content)
    parts.extend(display_lines)
    display_content = "\n".join(parts)

    # Update the log display marker
    _update_display_marker(st.data_dir)

    _emit_pass_results(
        all_failures=st.all_failures, current_os=st.current_os,
        display_content=display_content, bootstrap_label=st.bootstrap_label,
        data_dir=st.data_dir, args=st.args, recorder=st.recorder,
        profile_state=st.profile_state, plugin_root=st.plugin_root,
        pass_started_at=st.start_time.timestamp(),
    )


def _pass_complete(st):
    """Completion bookkeeping of a non-console pass that reached its emit."""
    from .stamps import global_stamp
    data_dir, version = st.data_dir, st.version
    # Clean up stale persistent alert file when no persistent failures remain.
    # This is what makes the alert disappear once the user fixes the underlying
    # issue and the engine confirms the fix on a subsequent run. Recomputed
    # (rather than returned from _emit_pass_results) because it is a pure
    # function of all_failures/data_dir with no side effect of its own.
    persistent_alert_path = os.path.join(data_dir, "bootstrap_alert.json")
    has_persistent = any(f.get("persist_across_sessions") for f in st.all_failures)
    if not has_persistent:
        try:
            os.remove(persistent_alert_path)
        except FileNotFoundError:
            pass
        except OSError:
            pass

    # Stamp the engine version that just COMPLETED a pass (global stamp). This is
    # the single-session update protocol's loop guard: the UserPromptSubmit
    # harvest (bootstrap_lib/harvest.py) only launches a newer engine when the
    # installed bootstrap version > engine_ran_version, and the harvested engine
    # writes its OWN version here on completion -- so it can never re-trigger
    # itself. Reached on both clean and check-failure passes (the engine still
    # EXECUTED); only a crash (handled in main()) skips it, and console mode
    # returns earlier so manual --console debug runs never stamp. See
    # references/plugin-reload-lifecycle.md "Single-session update protocol".
    #
    # MONOTONIC by semver: an OLDER engine completing a pass must never regress
    # the stamp. Under rapid restarts a resident 0.61.0 engine can win the lock
    # while the harvest-launched 0.62.0 stands down; an unconditional write
    # there re-opened the update as un-run forever. An unreadable/garbage stored
    # value parses as (0,0,0); ties still rewrite (idempotent).
    if version:
        ran_stamp = global_stamp(data_dir, "engine_ran_version")
        if _parse_semver(version) >= _parse_semver(ran_stamp.read() or "0"):
            ran_stamp.write(version)

    # A pass COMPLETED, so any transient partial-download import race has resolved.
    # Clear the retry markers so the UserPromptSubmit harvest stops relaunching
    # (set by _defer_transient_retry / harvest.run_harvest on a crash+relaunch).
    global_stamp(data_dir, "import_retry_pending").clear()
    global_stamp(data_dir, "import_retry_launched").clear()
    _clear_transient_import_state(data_dir)

    # Absorb the installed/enabled plugin-set snapshot this pass just provisioned
    # (bootstrap_lib/plugins_snapshot.py). The UserPromptSubmit mid-session
    # install relaunch (harvest.run_registry_relaunch) compares live state
    # against this stamp, so writing it at COMPLETION (a) seeds the mechanism on
    # the first pass after it ships and (b) keeps bootstrap-authored registry
    # writes during the pass from self-triggering a relaunch -- the same
    # rationale as _restamp_project_cooldown above. Best-effort by design.
    try:
        from .plugins_snapshot import stamp_plugins_state
        stamp_plugins_state(data_dir)
    except Exception:
        pass


def _pass_writes_queue_and_stamp(args) -> bool:
    """Whether this pass may write the fix queue and its env stamp.

    Every non-console pass does, as does a --fix-all run and the re-check pass
    it spawns. A plain --console pass (`bootstrap run`, a debug run) writes
    neither -- the console "no file writes" contract -- so the two can never
    disagree about whether an elevated check is still failing.
    """
    return (not args.console or bool(getattr(args, "fix_all", False))
            or bool(getattr(args, "recheck", False)))


def _elevation_step(all_failures, current_os, data_dir, args, plugin_root,
                    label="bootstrap", rewrite_only=False):
    """Step 7b: deferred-op queue -> queue.json (+ interactive launch on fix-all).

    Harvests the pass's elevation descriptors, writes/clears queue.json and its
    run-it-yourself shim, and appends the aggregated elevation_script failure
    when a queue exists.

    On a --fix-all run (interactive, user-consented) with a non-empty queue,
    the engine LAUNCHES the fix runner itself and waits (bounded) for it:

    - Windows: `Start-Process -Verb RunAs -Wait` on the engine's interpreter --
      the UAC prompt is a direct consequence of the user's typed 'fix-all'. On
      success a re-check pass is spawned (the engine re-runs WITHOUT --fix-all,
      so it can never loop the prompt) and this function returns True: the
      caller must return without emitting, the re-check pass owns the output.
      On decline/failure/timeout the aggregated item falls back to the shim
      instruction, prefixed with the launch outcome.
    - Unix: no launch is attempted (launch_fix_runner returns None) -- the
      fix-all run has no TTY for a sudo or secret prompt, so the shim
      instruction stands.

    SessionStart/background passes never pass --fix-all, so their behavior is
    exactly the pre-launch behavior: write the queue, surface the item.

    ``rewrite_only`` (the console re-check pass): write/clear the queue and
    stop -- no launch and no aggregated item.

    The rewrite drops other origins' queued env.json fixes whose entry is no
    longer declared, or changed, in that origin's manifest
    (queue_records.split_stale); each drop, and each unreadable env.json
    layer met while judging, is logged.

    Returns True when a re-check pass was spawned (caller stops), else False.
    """
    from .fix_queue import (
        queue_from_failures, write_or_clear_queue, fix_queue_failure,
        launch_fix_runner, has_actionable, load_queue_tasks,
    )
    origin = getattr(args, "project_dir", None) or ""
    tasks = queue_from_failures(all_failures, current_os, origin=origin)
    report = []
    try:
        path = write_or_clear_queue(tasks, data_dir, current_os, origin=origin,
                                    report=report)
    except RuntimeError as exc:
        # render_queue raises when bash can't be resolved at write time and the
        # queue holds command/brew tasks (shell strings the runner needs bash
        # for). A background SessionStart hook must DEGRADE, never crash: an
        # uncaught exception here kills the whole pass's output, so every OTHER
        # failure's remediation is lost with it. So: don't append the aggregate
        # (its absence lets _visible_failures surface the per-task needs_elevation
        # failures raw, with their own agent_msg/manual commands -- designed-for
        # degradation), and surface the bash-missing explanation itself via a
        # generic failure the emit_failure_response fallback branch renders (its
        # text already carries the actionable "Install Git for Windows..." fix).
        all_failures.append({
            "type": "fix_queue_write",
            "plugin": "bootstrap",
            "message": str(exc),
            "agent_msg": str(exc),
            "user_msg": str(exc),
            "persist_across_sessions": True,
        })
        return False
    if report:
        if args.console:
            for line in report:
                print(f"{label} fix queue: {line}")
        else:
            from .log import write_log_block
            write_log_block(data_dir, f"{label} fix queue", report)
    if not path or rewrite_only:
        return False

    if not has_actionable(tasks):
        # Everything queued is opportunistic housekeeping (e.g. the dead-PATH
        # prune): worth fixing, not worth an admin nag of its own. The queue
        # and shim stay on disk, so the work rides along the next time a real
        # deferral needs the runner (or the user runs the shim by hand) -- but
        # nothing is surfaced: no aggregate, no fix-all launch, and the covered
        # failures are dropped so they cannot surface as raw per-item nags.
        all_failures[:] = [f for f in all_failures if not _opportunistic(f)]
        return False

    # The file may carry another project's deferrals too; the runner executes
    # the whole file, so budget and disclose the merged queue, not this pass's.
    queued = load_queue_tasks(path) or tasks

    launch_detail = None
    launch_failed = False
    if getattr(args, "fix_all", False):
        result = launch_fix_runner(path, current_os, tasks=queued)
        if result is not None:
            if result.succeeded:
                note = (f"{label} -> fix runner completed successfully "
                        f"({result.detail}); running re-check pass")
                if args.console:
                    print(note)
                else:
                    from .log import write_log_block
                    write_log_block(data_dir, f"{label} elevation", [note])
                if _spawn_recheck_pass(args, plugin_root):
                    return True
                all_failures.append({
                    "type": "recheck",
                    "name": "elevation re-check",
                    "message": "bootstrap re-check did not complete",
                    "agent_msg": "bootstrap re-check did not complete",
                    "user_msg": "bootstrap re-check did not complete",
                })
                return False
            launch_detail = result.detail
            launch_failed = not result.launched

    item = fix_queue_failure(queued, current_os, data_dir,
                             launch_detail=launch_detail,
                             launch_failed=launch_failed)
    if current_os == "windows" and not getattr(args, "fix_all", False):
        # Name the consented invocation for Claude: on 'fix-all' it re-runs the
        # engine with --fix-all, and the engine launches the runner itself (so
        # the UAC prompt is a consequence of the user's request, not a surprise).
        hook = os.path.join(plugin_root, "hooks", "sessionstart",
                            "session-bootstrap.sh")
        item["fix_all_cmd"] = f'bash "{hook}" --console --fix-all'
        item["agent_msg"] += (
            f" The fix-all invocation is: `{item['fix_all_cmd']}`."
        )
    all_failures.append(item)
    return False


def _spawn_recheck_pass(args, plugin_root) -> bool:
    """Re-run the engine (same mode, WITHOUT --fix-all) after a successful
    elevated launch, so the elevated items re-check and clear in the same
    fix-all cycle.

    Dropping --fix-all is the loop guard: even if the re-check still finds a
    non-empty elevation queue (script "succeeded" but a check still fails),
    the child writes the script and surfaces the manual item -- it never
    launches or prompts again. Console output is inherited (Claude sees the
    re-check results); background mode writes a fresh
    bootstrap_display.pending. The child also owns the end-of-pass
    bookkeeping (cooldown clear/restamp, engine_ran_version stamp).

    Releases proc_lock's single-instance lock BEFORE spawning: the child is a
    full second bootstrap_engine.py process with the SAME --data-dir, and
    this (parent) process is still inside its own engine_lock() while it
    waits on subprocess.run -- without releasing first, the child would see
    our still-alive PID as the lock holder and stand down without doing its
    re-check. Safe because this pass has no more work after the child exits
    (the caller returns immediately).
    """
    from .proc_lock import release_lock
    release_lock(args.data_dir)

    import subprocess
    cmd = [
        sys.executable,
        os.path.join(plugin_root, "engine", "bootstrap_engine.py"),
        "--plugin-root", plugin_root,
        "--data-dir", args.data_dir,
    ]
    if args.project_dir:
        cmd += ["--project-dir", args.project_dir]
    if getattr(args, "project_key", None):
        # Same origin key as this pass, so the child reads and writes the same
        # env-stamp record (a hashed --project-dir would differ from an
        # explicit key such as `_global_`).
        cmd += ["--project-key", args.project_key]
    if args.verbose:
        cmd += ["--verbose"]
    if args.console:
        cmd += ["--console"]
    if args.background:
        cmd += ["--background"]
    # Marks the child as the re-check: a console child still rewrites the
    # queue and stamps its origin (see _pass_writes_queue_and_stamp).
    cmd += ["--recheck"]
    result = subprocess.run(cmd)
    if result.returncode == 0:
        return True

    note = (
        f"bootstrap re-check did not complete (child exit code "
        f"{result.returncode})"
    )
    try:
        from .log import write_log_block
        write_log_block(args.data_dir, "bootstrap elevation", [note])
    except Exception:
        pass
    if args.console:
        print(note)
    else:
        emit_success_response(
            note,
            label="bootstrap",
            output_file=(os.path.join(args.data_dir, "bootstrap_display.pending")
                         if args.background else None),
        )
    return False


def _plugin_processed_key(plugin_info):
    """Identity key for the Phase-1/Phase-2 "already processed" set.

    Keyed by (ref, version, install_path) rather than ref alone: a plugin
    that Phase 1 processed at v1 and that Phase 1 itself (or a layered
    ``plugins:`` install) then updated to v2 in the registry must be
    reprocessed in Phase 2's rescan -- otherwise the completion stamps
    (cooldown, engine_ran_version) acknowledge the NEW registry state while
    the plugin's own dependencies/shared libs stay stale until the next
    cooldown expiry notices the drift.
    """
    ref = f"{plugin_info.marketplace}:{plugin_info.name}" if plugin_info.marketplace else plugin_info.name
    return (ref, plugin_info.version, plugin_info.install_path)


def _order_plugins_by_shared_lib_dependencies(
    plugins, default_marketplace="", bootstrap_ref=None,
):
    """Return a stable owner-before-consumer order for plugin provisioning.

    ``plugins`` arrives in the established bootstrap-first, marketplace, name
    order. A depth-first stable topological sort moves each shared-library
    owner immediately ahead of the first consumer that needs it while keeping
    that established order everywhere dependencies do not constrain it.

    Manifest parse and shape errors remain the per-plugin pass's responsibility;
    only valid ``shared_libs`` / ``shared_lib_imports`` declarations contribute
    dependency edges here. A cycle is a pass-level ordering defect and raises
    instead of provisioning either side against stale shared-library state.
    """
    plugins = list(plugins)
    if len(plugins) < 2:
        return plugins

    manifests = []
    owners = {}
    marketplaces = []
    for index, plugin_info in enumerate(plugins):
        marketplace = plugin_info.marketplace or default_marketplace
        marketplaces.append(marketplace)
        manifest_path = os.path.join(plugin_info.install_path, "bootstrap.json")
        try:
            with open(manifest_path, "r") as f:
                manifest = json.load(f)
        except (OSError, ValueError):
            manifest = None
        manifests.append(manifest)
        if not isinstance(manifest, dict):
            continue
        definitions = manifest.get("shared_libs", [])
        if not isinstance(definitions, list):
            continue
        for definition in definitions:
            if not isinstance(definition, dict):
                continue
            name = definition.get("name")
            if isinstance(name, str) and name:
                owners.setdefault((marketplace, name), []).append(index)

    prerequisites = [[] for _plugin in plugins]
    dependency_names = {}
    for consumer, manifest in enumerate(manifests):
        if not isinstance(manifest, dict):
            continue
        imports = manifest.get("shared_lib_imports", [])
        if not isinstance(imports, list):
            continue
        seen = set()
        for name in imports:
            if not isinstance(name, str) or not name:
                continue
            for owner in owners.get((marketplaces[consumer], name), []):
                if owner == consumer or owner in seen:
                    continue
                seen.add(owner)
                prerequisites[consumer].append(owner)
                dependency_names.setdefault((consumer, owner), []).append(name)

    def _label(index):
        plugin_info = plugins[index]
        marketplace = marketplaces[index]
        return f"{marketplace}:{plugin_info.name}" if marketplace else plugin_info.name

    state = [0] * len(plugins)
    stack = []
    result = []

    def _visit(index):
        if state[index] == 2:
            return
        if state[index] == 1:
            cycle_start = stack.index(index)
            cycle = stack[cycle_start:] + [index]
            raise RuntimeError(
                "shared-library dependency cycle (consumer -> owner): "
                + " -> ".join(_label(item) for item in cycle)
            )
        state[index] = 1
        stack.append(index)
        for owner in prerequisites[index]:
            _visit(owner)
        stack.pop()
        state[index] = 2
        result.append(index)

    for index in range(len(plugins)):
        _visit(index)

    if bootstrap_ref is not None:
        bootstrap_indexes = [
            index for index, plugin_info in enumerate(plugins)
            if (marketplaces[index], plugin_info.name) == bootstrap_ref
        ]
        if bootstrap_indexes and result[0] != bootstrap_indexes[0]:
            bootstrap_index = bootstrap_indexes[0]
            owner_index = prerequisites[bootstrap_index][0]
            names = ", ".join(dependency_names[(bootstrap_index, owner_index)])
            raise RuntimeError(
                "shared-library dependency order cannot preserve bootstrap-first: "
                f"{_label(bootstrap_index)} imports {names} owned by "
                f"{_label(owner_index)}"
            )

    return [plugins[index] for index in result]


def _phase2_new_plugins(phase2_plugins, processed_keys):
    """Phase-2 rescan results not already processed in Phase 1, keyed by
    ``_plugin_processed_key`` -- see that function's docstring for why version
    and install_path are part of the identity, not just the ref."""
    return [pi for pi in phase2_plugins if _plugin_processed_key(pi) not in processed_keys]


def _bootstrap_single_plugin_isolated(
    plugin_info, current_os, data_dir, all_failures,
    log_success, display_sections, deferred_plugin_logs, args,
    engine_version="", shared_lib_links=None, recorder=None,
):
    """Wrap ``_bootstrap_single_plugin`` so one plugin's crash never loses the
    pass.

    Before this wrapper, only a JSON parse error inside ``_bootstrap_single_plugin``
    was caught -- a plain file at ``<data>/<mkt>/<plugin>`` (``NotADirectoryError``
    from the ``os.makedirs`` call), a ``PermissionError``, or any exception raised
    by a phase handler propagated out of the Step 4 / Step 4b loop and crashed the
    whole pass: every already-processed plugin's log block, the display, the
    elevation queue, and the ``engine_ran_version`` stamp were lost, and the crash
    handler cleared the cooldown so the same crash repeated every session.

    On an exception, this records a ``<plugin label>: FAILED - <type>: <message>``
    action entry in the CRASHING plugin's own log block and display section (so
    it is both logged and shown), appends a failure to the pass record, and lets
    the caller continue with the next plugin.
    """
    try:
        _bootstrap_single_plugin(
            plugin_info, current_os, data_dir, all_failures,
            log_success, display_sections, deferred_plugin_logs, args,
            engine_version=engine_version, shared_lib_links=shared_lib_links,
            recorder=recorder,
        )
    except Exception as e:
        detail = f"{type(e).__name__}: {e}"
        plugin_label = f"{plugin_info.name}@{plugin_info.version}" if plugin_info.version else plugin_info.name
        entry = f"{plugin_label}: FAILED - {detail}"
        plugin_data_dir = _plugin_data_dir(data_dir, plugin_info)
        deferred_plugin_logs.append((plugin_data_dir, plugin_label, [entry]))
        plugin_display_header = (
            f"{plugin_info.marketplace}:{plugin_info.name}@{plugin_info.version}"
            if plugin_info.marketplace else plugin_label
        )
        display_sections.append((plugin_display_header, [entry], []))
        all_failures.append({
            "type": "plugin_crash",
            "name": plugin_info.name,
            "plugin": plugin_info.name,
            "message": detail,
            "agent_msg": (
                f"Bootstrap for plugin {plugin_info.name} crashed with {detail}. "
                "Its setup was skipped for this pass; other plugins were still "
                "processed."
            ),
        })


def _plugin_data_dir(data_dir, plugin_info):
    """Per-plugin data dir keyed by the plugin's OWN marketplace, not the engine's.

    ``data_dir`` is the engine's own data dir (``<root>/data/<engine-mkt>/bootstrap``),
    so its grandparent is the shared data root. Earlier code keyed by
    ``<root>/data/<engine-mkt>/<plugin-name>`` -- the ENGINE's marketplace plus the
    bare plugin name. That collides when two marketplaces ship same-named plugins
    (e.g. a fork alongside upstream both having ``bootstrap`` / ``p4-kit``): each
    engine iterates ALL installed plugins and writes the foreign-marketplace plugin
    into its own tree, so the per-plugin data dir AND the derived ``_shared_libs``
    sync target last-writer-win between the two copies. Keying by
    ``plugin_info.marketplace`` (already distinct per marketplace) namespaces them
    apart. Falls back to the engine's marketplace for plugins with no recorded
    marketplace (e.g. ``--plugin-dir`` installs). No-op for single-marketplace
    setups, where a plugin's own marketplace equals the engine's.
    """
    data_root = os.path.dirname(os.path.dirname(data_dir))
    engine_mkt = os.path.basename(os.path.dirname(data_dir))
    mkt = getattr(plugin_info, "marketplace", "") or engine_mkt
    return os.path.join(data_root, mkt, plugin_info.name)


def _plugin_log_label(plugin_info, plugin_data_dir, data_dir, engine_version=""):
    """``<name>@<version>`` for a plugin's own log section.

    Disambiguated for bootstrap ITSELF (the one plugin whose data dir IS the
    engine data dir): its per-plugin label carries the REGISTRY version while
    bootstrap's other log sections carry the RUNNING binary's version, so one
    pass could emit two "bootstrap@X" headers with different X and no way to
    tell which was which. When the two differ, name both.
    """
    if not plugin_info.version:
        return plugin_info.name
    label = f"{plugin_info.name}@{plugin_info.version}"
    is_self = (
        os.path.normcase(os.path.normpath(plugin_data_dir))
        == os.path.normcase(os.path.normpath(data_dir))
    )
    if is_self and engine_version and engine_version != plugin_info.version:
        return f"{label} (engine {engine_version})"
    return label


def _plugin_headers(plugin_info, plugin_data_dir, data_dir, engine_version=""):
    """``(log_label, display_header)`` for a plugin's own log block and display
    section -- the ONE construction shared by every site in
    ``_bootstrap_single_plugin`` that builds this pair: the manifest-parse
    failure early return, the manifest-shape failure early return, the
    requires_bootstrap gate early return, and the normal processing path. Two
    of those early-return paths used to build the label inline instead of
    calling ``_plugin_log_label``, so bootstrap's own section on those paths
    lost the ``(engine <running>)`` disambiguation that path applies.
    """
    log_label = _plugin_log_label(plugin_info, plugin_data_dir, data_dir, engine_version)
    display_header = (
        f"{plugin_info.marketplace}:{plugin_info.name}@{plugin_info.version}"
        if plugin_info.marketplace else log_label
    )
    return log_label, display_header


def _requires_bootstrap_unmet(plugin_manifest, engine_version):
    """The manifest's ``requires_bootstrap`` constraint when this engine does NOT
    satisfy it, else ``None``.

    The single gate shared by ``_bootstrap_single_plugin`` (which skips the
    manifest entirely) and ``_shared_lib_convergence_sweep`` (which used to
    re-link a gated plugin's ``shared_lib_imports`` with no gate at all --
    honoring a manifest the per-plugin pass had just refused).
    """
    required_bootstrap = plugin_manifest.get("requires_bootstrap")
    if required_bootstrap and engine_version and not _version_satisfies(engine_version, required_bootstrap):
        return required_bootstrap
    return None


def _bootstrap_single_plugin(
    plugin_info, current_os, data_dir, all_failures,
    log_success, display_sections, deferred_plugin_logs, args,
    engine_version="", shared_lib_links=None, recorder=None,
):
    """Process a single plugin's bootstrap.json manifest.

    Extracted from the Step 4 loop body to allow reuse in Step 4b (Phase 2 re-scan).
    Mutates the shared containers in place (same pattern as the original inline code).

    `shared_lib_links` is the pass-level _SharedLibLinkLog; shared-lib publish/link
    successes are recorded there (one aggregated display line in Step 4c) instead
    of producing a per-plugin display entry each.

    `engine_version` is the running bootstrap plugin's version; a manifest can
    declare ``requires_bootstrap`` to be skipped (with an "update bootstrap" note)
    when this engine is too old to process it.
    """
    plugin_manifest_path = os.path.join(plugin_info.install_path, "bootstrap.json")
    if not os.path.isfile(plugin_manifest_path):
        return

    # Export <PLUGIN>_ROOT so consumers OUTSIDE this plugin can invoke the
    # scripts it ships. A plugin's install path is version-stamped, so without
    # this a cross-plugin caller must either glob the cache for a version dir or
    # rely on a PATH shim -- and PATH is the worse answer here: it would need one
    # entry per plugin per version, and every upgrade would strand the old one.
    # Never written to an rc file or the registry for the same reason -- a
    # shell bootstrap does not run in cannot re-verify the path. The pass does
    # RECORD it under the data dir (Step 4b3, _maintain_env_records) so a
    # gate-skipped session gets the name too, with the prelude's existence
    # check standing in for this pass's verification.
    from .env_var_check import (
        export_env_var, plugin_root_env_var_name, refuse_cache_root,
    )
    from .session_env import forget as _forget_session_env
    root_name = plugin_root_env_var_name(plugin_info.name)
    if refuse_cache_root(root_name, plugin_info.install_path):
        # claudx: never export a cache path, and drop a line an earlier writer
        # (a previous pass, the SessionStart prelude) already left in the env file.
        _forget_session_env(root_name)
    else:
        export_env_var(root_name, plugin_info.install_path)

    # Per-plugin data dir and cache -- keyed by the plugin's OWN marketplace so a
    # fork installed alongside upstream doesn't collide on same-named plugins.
    plugin_data_dir = _plugin_data_dir(data_dir, plugin_info)
    os.makedirs(plugin_data_dir, exist_ok=True)

    # One malformed plugin manifest must not kill the pass for every other
    # plugin — emit a manifest_parse failure (same pattern as the layered
    # manifests in _load_layered_manifests) and move on.
    try:
        with open(plugin_manifest_path, "r") as f:
            plugin_manifest = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        kind = "JSON parse error" if isinstance(e, json.JSONDecodeError) else "read error"
        error = f"{kind}: {e}"
        all_failures.append({
            "type": "manifest_parse",
            "path": plugin_manifest_path,
            "message": error,
            "agent_msg": (
                f"The bootstrap manifest at {plugin_manifest_path} failed to "
                f"parse ({error}). Open the file, fix the JSON syntax, and "
                "ask the user to type 'fix-all' to re-run bootstrap. Common "
                "causes: missing/extra commas, unquoted keys, trailing commas."
            ),
            "plugin": plugin_info.name,
            "persist_across_sessions": True,
        })
        entry = f"bootstrap.json: PARSE FAILED - {error}"
        plugin_label, plugin_display_header = _plugin_headers(
            plugin_info, plugin_data_dir, data_dir, engine_version)
        deferred_plugin_logs.append((plugin_data_dir, plugin_label, [entry]))
        display_sections.append((plugin_display_header, [entry], []))
        return

    # A syntactically valid bootstrap.json can still decode to a non-mapping
    # (a bare `[]` or `null` at the top level) -- `.get()` on that raises
    # AttributeError deep in the manifest phases. Treat it as the same
    # manifest_parse failure the JSON-syntax path above produces, with a
    # shape-specific message.
    if not isinstance(plugin_manifest, dict):
        error = f"manifest is not a JSON object (top level is {type(plugin_manifest).__name__})"
        all_failures.append({
            "type": "manifest_parse",
            "path": plugin_manifest_path,
            "message": error,
            "agent_msg": (
                f"The bootstrap manifest at {plugin_manifest_path} does not decode "
                f"to a JSON object ({error}). Open the file, fix its top-level shape "
                "(it must be a JSON object, not an array or null), and ask the user "
                "to type 'fix-all' to re-run bootstrap."
            ),
            "plugin": plugin_info.name,
            "persist_across_sessions": True,
        })
        entry = f"bootstrap.json: PARSE FAILED - {error}"
        plugin_label, plugin_display_header = _plugin_headers(
            plugin_info, plugin_data_dir, data_dir, engine_version)
        deferred_plugin_logs.append((plugin_data_dir, plugin_label, [entry]))
        display_sections.append((plugin_display_header, [entry], []))
        return

    # Forward-compat guard: a manifest can declare the minimum bootstrap-engine
    # version it needs (e.g. it uses a `scoop:` fulfillment older engines can't
    # process). If THIS engine is too old, skip the manifest entirely and tell the
    # user to update bootstrap -- rather than misprocessing fields we don't grok.
    required_bootstrap = _requires_bootstrap_unmet(plugin_manifest, engine_version)
    if required_bootstrap:
        # This gate is recomputed fresh every pass (no cache), against
        # whichever engine_version is actually running. In the common case a
        # newer bootstrap has already been published and installed, and the
        # single-session harvest (bootstrap_lib/harvest.py, run from the
        # UserPromptSubmit hook) launches it automatically on this session's
        # next prompt -- see the bootstrap skill's update_lifecycle fact. The
        # message below states that path AND the fallback for when it is NOT
        # en route (no satisfying version published yet, or nothing fetching
        # it) -- this call site has no cheap way to tell which case applies
        # (it would need to read the plugin registry for bootstrap's own
        # installed version, which is not part of this function's state), so
        # the classification stays ask_reason="action" rather than being
        # downgraded on a guess.
        msg = (f"skipped: requires bootstrap >= {required_bootstrap}, but bootstrap "
               f"{engine_version} is running -- if a satisfying bootstrap update is "
               f"already installed, the single-session harvest applies it on this "
               f"session's next prompt; otherwise update the bootstrap plugin")
        plugin_label, plugin_display_header = _plugin_headers(
            plugin_info, plugin_data_dir, data_dir, engine_version)
        deferred_plugin_logs.append((plugin_data_dir, plugin_label, [msg]))
        display_sections.append((plugin_display_header, [msg], []))
        all_failures.append({
            "type": "bootstrap_outdated",
            "name": plugin_info.name,
            "plugin": plugin_info.name,
            "message": msg,
            "agent_msg": (
                f"Plugin {plugin_info.name} requires the plugins-kit:bootstrap plugin to be "
                f">= {required_bootstrap}, but {engine_version} is installed, so its setup was "
                f"skipped this pass. In the common case no restart is needed: if a bootstrap "
                f"version satisfying the floor has already been published and installed, the "
                f"single-session harvest (the UserPromptSubmit hook) launches it automatically "
                f"on this session's next prompt, and this plugin converges within that same "
                f"session -- continue working and re-run bootstrap afterward to confirm. If the "
                f"floor is still unmet after that, no version satisfying it is available yet or "
                f"nothing is fetching it: update bootstrap (restart Claude / the IDE so a "
                f"fetched SessionStart engine loads, or run `/plugin update`), then re-run."
            ),
            "persist_across_sessions": True,
        })
        return

    # Per-plugin entry lists (written to plugin's own log, and -- via the
    # RecordingList -- to the pass record, tagged with this plugin).
    from .records import entry_list as _entry_list
    plugin_action_entries = _entry_list(recorder, "action", plugin=plugin_info.name)
    plugin_ok_entries = _entry_list(recorder, "ok", plugin=plugin_info.name)

    # Version change detection. Skipped for bootstrap itself: its plugin_data_dir
    # IS the engine data_dir, and Step 2b already wrote last_version there with
    # the RUNNING engine's version. When a dev tree runs against a cached
    # registry the two versions differ, and writing the registry version here
    # produced a flip-flopping "updated: X -> Y" entry every pass (B14).
    if plugin_info.version and (
        os.path.normcase(os.path.normpath(plugin_data_dir))
        != os.path.normcase(os.path.normpath(data_dir))
    ):
        # Per-plugin last_version stamp — same stamps-module convention as the
        # engine's own (Step 2b), just scoped to this plugin's data dir.
        from .stamps import plugin_stamp
        last_version_stamp = plugin_stamp(plugin_data_dir, "last_version")
        last_version = last_version_stamp.read()
        if last_version and last_version != plugin_info.version:
            plugin_action_entries.append(f"updated: {last_version} -> {plugin_info.version}")
        elif not last_version:
            plugin_action_entries.append(f"installed: {plugin_info.version}")
        last_version_stamp.write(plugin_info.version)

    # Project config phase (per-CWD discovery, before config phase)
    # project_detected: True when project found or no project_config section (non-gated plugin)
    project_detected = True
    project_config_section = plugin_manifest.get("project_config")
    if project_config_section:
        project_config_failures = []
        project_detected = _process_project_config(
            project_config_section, plugin_data_dir, plugin_info.install_path,
            plugin_action_entries, ok_entries=plugin_ok_entries, plugin_name=plugin_info.name,
            failures=project_config_failures,
        )
        if project_config_failures:
            all_failures.extend(project_config_failures)

    # Config phase
    config_section = plugin_manifest.get("config")
    if config_section:
        config_failures = _process_config(
            config_section, plugin_data_dir, plugin_info.install_path,
            plugin_action_entries, ok_entries=plugin_ok_entries, plugin_name=plugin_info.name,
            project_detected=project_detected,
        )
        if config_failures:
            all_failures.extend(config_failures)

    action_entries = []
    ok_entries = []
    # Recorded directly: unlike action/ok below, quiet entries are never
    # extended into a RecordingList -- they go straight to the plugin log.
    quiet_entries = _entry_list(recorder, "quiet", plugin=plugin_info.name)
    failures = _process_manifest(
        plugin_manifest, current_os, plugin_data_dir, plugin_info.install_path,
        action_entries, ok_entries, plugin_name=plugin_info.name,
        project_dir=getattr(args, 'project_dir', None),
        project_detected=project_detected,
        quiet_entries=quiet_entries, shared_lib_links=shared_lib_links,
        marketplace=plugin_info.marketplace,
    )
    plugin_action_entries.extend(action_entries)
    plugin_ok_entries.extend(ok_entries)

    if failures:
        all_failures.extend(failures)

    # Collect plugin log info (deferred — written after reading shell entries)
    plugin_label, plugin_display_header = _plugin_headers(
        plugin_info, plugin_data_dir, data_dir, engine_version)
    # quiet_entries are logged unconditionally (they ARE remediations) but stay
    # out of the display section below -- Step 4c speaks for them in aggregate.
    plugin_log_entries = plugin_action_entries + quiet_entries + (plugin_ok_entries if log_success else [])
    deferred_plugin_logs.append((plugin_data_dir, plugin_label, plugin_log_entries))

    # Add plugin section to display
    display_sections.append((plugin_display_header, list(plugin_action_entries), list(plugin_ok_entries)))


class _SharedLibLinkLog:
    """Pass-level collector for shared-lib publish/link SUCCESSES.

    Shared-lib links fire for every plugin that imports a shared lib, from two
    emission sites (each plugin's manifest phase and the Step 4c convergence
    sweep). Reported per-plugin, that is one long display line per plugin, each
    repeating the lib name and a .pth path -- verbose and unimportant. The
    events are collected here instead and rendered as ONE line for the pass:

        shared-libs: linked bootstrap_lib (bootstrap, git-kit), p4kit_vcs (p4-kit)

    Paths stay in the per-plugin log entries (debugging substrate); they never
    reach the display. FAILURES never come here -- they stay per-plugin, loud,
    and keep populating the fix-all failure list.
    """

    def __init__(self):
        self._linked = {}   # lib name -> [plugin short name, ...], first-seen order
        self._synced = []   # lib names published by their owner this pass
        self._seen = set()  # (lib, plugin) pairs, so both emission sites dedupe

    def record(self, status, lib, plugin):
        """Record one successful ``published`` (owner sync) or ``linked`` event."""
        if status == "published":
            if lib not in self._synced:
                self._synced.append(lib)
            return
        key = (lib, plugin)
        if key in self._seen:
            return
        self._seen.add(key)
        self._linked.setdefault(lib, []).append(plugin)

    def summary(self):
        """The one aggregated display entry, or "" when nothing happened."""
        parts = []
        if self._synced:
            parts.append("synced " + ", ".join(self._synced))
        if self._linked:
            parts.append("linked " + ", ".join(
                f"{lib} ({', '.join(plugins)})" for lib, plugins in self._linked.items()
            ))
        return "; ".join(parts)


def _shared_lib_convergence_sweep(plugins, data_dir, link_log=None, engine_version=""):
    """Re-link every consumer's ``shared_lib_imports`` after all owners published.

    Consumer links (writing ``<lib>.pth`` into a plugin's own venv) happen inline
    during that plugin's manifest processing. The Step 4 / 4b dependency order
    normally places enabled owners first. An owner can still enter the registry
    after its consumer was processed, making the inline link soft-skip with "not
    yet published; will retry next session".

    By the time the full plugin loop (Step 4 + the 4b re-scan) has finished, every
    owner has published, so one idempotent re-link sweep converges the pass: a
    consumer-before-owner link that skipped inline now succeeds in the SAME
    session. ``link_shared_lib`` returns "cached" when the .pth is already correct,
    so consumers that linked fine inline are cheap no-ops here (no duplicate
    action entries -- "cached"/"skipped" go to ok_entries, which are verbose-only).

    Successful links are recorded on ``link_log`` (a _SharedLibLinkLog, shared
    with the per-plugin manifest phase so a lib+plugin pair reported by both
    sites appears once) and their per-plugin entry goes to ``quiets`` -- logged
    with its .pth path, but displayed only via the aggregated summary line.

    ``engine_version`` applies the SAME ``requires_bootstrap`` gate
    ``_bootstrap_single_plugin`` applies to the per-plugin pass: a manifest that
    pass skipped as too-new-for-this-engine is skipped here too, rather than
    this sweep re-linking its ``shared_lib_imports`` on its behalf. One
    "skipped" entry per gated plugin lands in ``oks`` (verbose-only, same
    convention as a cached/skipped per-lib entry) -- no link is attempted.

    Returns ``(actions, quiets, oks, failures)`` for the caller to log + display.
    """
    from .shared_lib import link_shared_lib
    from .venv_check import _find_python

    actions, quiets, oks, failures = [], [], [], []
    seen = set()
    for plugin_info in plugins:
        manifest_path = os.path.join(plugin_info.install_path, "bootstrap.json")
        if not os.path.isfile(manifest_path):
            continue
        try:
            with open(manifest_path, "r") as f:
                manifest = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(manifest, dict):
            continue
        required_bootstrap = _requires_bootstrap_unmet(manifest, engine_version)
        if required_bootstrap:
            oks.append(
                f"{plugin_info.name}: shared-lib sweep skipped: requires bootstrap "
                f">= {required_bootstrap}, but {engine_version} is running"
            )
            continue
        imports = manifest.get("shared_lib_imports", [])
        if not imports:
            continue
        # Key by the plugin's own marketplace (see _plugin_data_dir): the consumer
        # must link against the _shared_libs its owner synced into the SAME
        # marketplace tree, so shared_root is per-plugin, not per-engine.
        plugin_data_dir = _plugin_data_dir(data_dir, plugin_info)
        shared_root = os.path.join(os.path.dirname(plugin_data_dir), "_shared_libs")
        plugin_venv_python = _find_python(os.path.join(plugin_data_dir, ".venv"))
        for lib_name in imports:
            # Include marketplace in the dedup key: same-named plugins from two
            # marketplaces link into their own trees and must not skip each other.
            key = (getattr(plugin_info, "marketplace", ""), plugin_info.name, lib_name)
            if key in seen:
                continue
            seen.add(key)
            result = link_shared_lib(lib_name, plugin_venv_python, shared_root)
            entry = f"{plugin_info.name}: shared-lib {result.name}: {result.message}"
            if result.status == "linked":
                quiets.append(entry)
                if link_log is not None:
                    link_log.record(result.status, result.name, plugin_info.name)
            elif result.status == "failed":
                actions.append(f"{plugin_info.name}: shared-lib {result.name}: FAILED - {result.message}")
                failures.append({
                    "type": "shared_lib",
                    "name": result.name,
                    "message": result.message,
                    "plugin": plugin_info.name,
                })
            else:  # cached / skipped -> verbose-only
                oks.append(entry)
    return actions, quiets, oks, failures


def _link_project_shared_libs(venv_def, project_dir, data_dir, link_log=None):
    """Step 4c2: link ``project_venv.shared_lib_imports`` into the project venv.

    Runs after the convergence sweep so every owner has published; the owner's
    marketplace is found with ``resolve_project_shared_root`` because a project
    has none of its own. Routing, one entry per declared library:
    linked -> quiet + the shared aggregate line; cached / skipped -> ok;
    failed / ambiguous -> action entry plus a ``shared_lib`` failure attributed
    to ``config``. An existing ``sitecustomize.py`` in the venv is reported.

    Returns ``(actions, quiets, oks, failures)``.
    """
    from .shared_lib import link_shared_lib, purelib_of, resolve_project_shared_root
    from .venv_check import _find_python

    actions, quiets, oks, failures = [], [], [], []
    entries, _bad = _normalize_project_shared_lib_imports(venv_def)
    if not entries:
        return actions, quiets, oks, failures
    try:
        target_dir, failure = _resolve_project_subdir(
            project_dir, venv_def.get("subdir"), "project_venv")
    except (OSError, TypeError, ValueError):
        target_dir, failure = None, True
    if failure or not os.path.isfile(os.path.join(target_dir, "pyproject.toml")):
        oks.append("config: shared-libs: skipped - no project venv to link into")
        return actions, quiets, oks, failures
    python = _find_python(os.path.join(target_dir, ".venv"))
    data_root = os.path.dirname(os.path.dirname(data_dir))
    site = purelib_of(python) if python and os.path.exists(python) else None
    if site and os.path.isfile(os.path.join(site, "sitecustomize.py")):
        actions.append(
            f"config: shared-libs: {os.path.join(site, 'sitecustomize.py')} exists in "
            f"the project venv; a <lib>.pth link plus that file prepends the same "
            f"generation twice (harmless, but neither can be shown to be the one "
            f"working) -- remove the file once the link is in place")
    for entry in entries:
        name = entry["name"]
        res = resolve_project_shared_root(data_root, name, entry["marketplace"])
        label = f"config: shared-lib {name}"
        if res.status == "ambiguous":
            actions.append(f"{label}: FAILED - {res.message}")
            failures.append({"type": "shared_lib", "name": name,
                             "message": res.message, "plugin": "config"})
            continue
        if res.status == "absent":
            oks.append(f"{label}: {res.message}")
            continue
        if res.status == "misqualified":
            # Visible but not a failure: the declared marketplace is wrong, and
            # waiting for it to publish would never help.
            actions.append(f"{label}: {res.message}")
            continue
        result = link_shared_lib(name, python, res.root)
        text = f"{label}: {result.message}"
        if result.status == "linked":
            quiets.append(text)
            if link_log is not None:
                link_log.record("linked", name, "project")
        elif result.status == "failed":
            actions.append(f"{label}: FAILED - {result.message}")
            failures.append({"type": "shared_lib", "name": name,
                             "message": result.message, "plugin": "config"})
        else:  # cached / skipped
            oks.append(text)
        if result.status in ("linked", "cached") and site:
            shadow = _project_venv_own_copy(site, name)
            if shadow:
                actions.append(
                    f"{label}: the project venv already holds its own {shadow}; "
                    f"the shared copy is prepended and is the one that imports -- "
                    f"remove {name} from shared_lib_imports if the project's own "
                    f"copy is wanted")
    return actions, quiets, oks, failures


def _project_venv_own_copy(site, name):
    """Describe a copy of library ``name`` installed in purelib ``site``, or "".

    Observable facts only (a declared-but-uninstalled dependency shadows
    nothing): a ``<name>/`` package or ``<name>.py`` module, and a
    ``<name>-<version>.dist-info`` directory for the version. Never modifies
    the venv.
    """
    try:
        listing = os.listdir(site)
    except OSError:
        return ""
    norm = re.sub(r"[-_.]+", "_", name).lower()
    present = (os.path.isdir(os.path.join(site, name))
               or os.path.isfile(os.path.join(site, name + ".py")))
    version = ""
    for entry in sorted(listing):
        stem, ext = os.path.splitext(entry)
        if ext != ".dist-info" or "-" not in stem:
            continue
        # The version is what follows the LAST hyphen (PEP 427 escapes
        # hyphens in the version, but legacy dirs hyphenate the name).
        dist, ver = stem.rsplit("-", 1)
        if re.sub(r"[-_.]+", "_", dist).lower() == norm:
            version, present = ver, True
            break
    if not present:
        return ""
    return f"{name} {version}" if version else name


def _plugin_ships_sessionstart_hook(install_path):
    """True if the plugin registers a ``SessionStart`` hook (in ``hooks/hooks.json``
    or via a ``hooks`` key in ``.claude-plugin/plugin.json``).

    SessionStart is the one hook kind ``/reload-plugins`` cannot make live in the
    running session: it reloads the registration but does not re-FIRE SessionStart
    (that only runs on a fresh session). Other hook kinds (UserPromptSubmit,
    PreToolUse, ...) go live after ``/reload-plugins`` on their next event, and a
    hook's script content is read fresh from disk every run -- so only a
    SessionStart hook forces a restart. See references/plugin-reload-lifecycle.md.
    """
    candidates = (
        os.path.join(install_path, "hooks", "hooks.json"),
        os.path.join(install_path, ".claude-plugin", "plugin.json"),
    )
    for path in candidates:
        try:
            with open(path) as f:
                hooks = json.load(f).get("hooks") or {}
        except (OSError, ValueError):
            continue
        if isinstance(hooks, dict) and hooks.get("SessionStart"):
            return True
    return False


def _read_installed_plugins(registry_path, enabled_refs=None):
    """``{ref: installPath}`` for every installed plugin in the registry file
    (keys like ``cache-kit@plugins-kit``). Empty dict on any read/parse error (a
    missing registry just yields no nag rather than crashing the pass).

    Reads ``installPath`` straight from the registry -- NOT from the processed
    plugin lists -- so a plugin with no ``bootstrap.json`` (e.g. cache-kit, which
    ``list_enabled_plugins`` never returns) is still resolvable for the reload nag.
    Registry entries may be a dict or a list of per-scope dicts; take the first
    ``installPath`` found.

    ``enabled_refs``, when given, adds the same cache-derived fallback
    ``list_enabled_plugins`` uses (``plugin_resolve.discover_cache_plugins``):
    on a registry-v2-empty machine (``installed_plugins.json`` permanently
    ``{"plugins": {}}`` for marketplace installs -- see the ``registry_v2_empty``
    insight) the registry alone can never show a plugin entering or leaving, so
    the Step 4d before/after diff would never notice anything. Registry entries
    always take precedence; the fallback only fills refs the registry omits.
    """
    out = {}
    try:
        with open(registry_path) as f:
            plugins = json.load(f).get("plugins", {})
    except (OSError, ValueError):
        plugins = {}
    for ref, entry in plugins.items():
        ip = None
        if isinstance(entry, dict):
            ip = entry.get("installPath")
        elif isinstance(entry, list):
            for e in entry:
                if isinstance(e, dict) and e.get("installPath"):
                    ip = e["installPath"]
                    break
        out[ref] = ip
    if enabled_refs:
        from .plugin_resolve import discover_cache_plugins
        plugins_root = os.path.dirname(os.path.abspath(registry_path))
        for ref, entries in discover_cache_plugins(plugins_root, enabled_refs).items():
            if out.get(ref):
                continue
            out[ref] = entries[0].get("installPath") if entries else None
    return out


def _resolve_newly_installed(before_refs, after_map):
    """Plugins that ENTERED the registry this pass (keys in ``after_map`` not in
    ``before_refs``) -> a name-sorted list of lightweight ``PluginInfo`` built from
    the registry (name / marketplace / installPath), for the Step 4d reload nag.

    install_path comes from the registry so even no-``bootstrap.json`` plugins
    resolve; it is what ``_plugin_ships_sessionstart_hook`` inspects.
    """
    from .plugin_resolve import PluginInfo
    result = []
    for ref in sorted(set(after_map) - set(before_refs)):
        ip = after_map.get(ref)
        if not ip:
            continue
        name, _, marketplace = ref.partition("@")
        result.append(PluginInfo(name=name, install_path=ip, version="", marketplace=marketplace))
    return result


def _reload_advice(newly_installed):
    """User-facing reload/restart notice (informational, not action-required) for
    plugins that ENTERED the registry during this pass, or None when there is
    nothing to advise.

    Claude Code loads plugins at session start -- before this SessionStart hook ran
    and installed these -- so they are not active yet. This is the one case
    bootstrap can PROVE the running session is missing plugin code. A plugin merely
    *updated* at session start was already loaded by the restart that updated it
    (and Parts 1+2 provision its deps in that same pass), so it is deliberately NOT
    nagged here -- that would be noise on every publish.

    Restart vs reload is the MEASURED rule (references/plugin-reload-lifecycle.md),
    not the "hooks always need a restart" folklore: ``/reload-plugins`` reloads
    registrations and skills/commands in-session, so it suffices unless the new
    plugin registers a ``SessionStart`` hook -- only a fresh session re-fires that.
    """
    if not newly_installed:
        return None
    names = ", ".join(sorted(pi.name for pi in newly_installed))
    needs_restart = any(_plugin_ships_sessionstart_hook(pi.install_path) for pi in newly_installed)
    if needs_restart:
        return (
            f"bootstrap installed new plugin(s): {names}. "
            f"They will load next time you restart Claude (or your IDE)."
        )
    return (
        f"bootstrap installed new plugin(s): {names}. "
        f"Run /reload-plugins to start using them."
    )


def _bootstrap_stale_advice(running_version, plugin_name, marketplace_name, registry_path,
                            data_dir="", enabled_refs=None):
    """Restart notice (informational, not action-required) when the registry
    records a NEWER bootstrap than the one running this session, else None.

    Suppressed once provisioning has CONVERGED: when the global
    engine_ran_version stamp is already >= the registry version, the new
    engine has completed a pass (via the harvest or an earlier restart) and a
    restart would only reload plugin CODE. Without this, every subsequent
    old-binary session in the same window re-fired the same nag against an
    update that had already landed.

    autoUpdate caches the new bootstrap and rewrites ``installed_plugins.json`` at
    session start, but the session already loaded the OLD hook -- and
    ``/reload-plugins`` won't re-fire bootstrap's ``SessionStart`` pass, so only a
    fresh session actually runs the new bootstrap. Claude Code's generic update
    notice says "/reload-plugins", which is insufficient here; this nag tells the
    user the truth. The comparison direction (registry > running) self-guards the
    common dev case (a dev tree running AHEAD of the cache never nags). See
    references/plugin-reload-lifecycle.md.

    ``enabled_refs``, when given, falls back to the cache-derived discovery
    ``list_enabled_plugins`` already uses when the registry has no record for
    ``cli_ref`` at all (registry-v2-empty machines never record a version here,
    so without this the nag can never fire there even when a newer bootstrap
    is genuinely cached).
    """
    if not running_version or not plugin_name or not marketplace_name:
        return None
    cli_ref = f"{plugin_name}@{marketplace_name}"
    try:
        with open(registry_path) as f:
            installs = json.load(f).get("plugins", {}).get(cli_ref, [])
    except (OSError, ValueError):
        installs = None
    from .plugin_resolve import pick_registry_record
    rec = pick_registry_record(installs) if installs is not None else None
    if rec is None and enabled_refs:
        from .plugin_resolve import discover_cache_plugins
        plugins_root = os.path.dirname(os.path.abspath(registry_path))
        fallback_entries = discover_cache_plugins(plugins_root, enabled_refs).get(cli_ref)
        if fallback_entries:
            rec = pick_registry_record(fallback_entries)
    registry_version = rec.get("version", "") if rec is not None else ""
    if not registry_version:
        return None
    from .marketplace_lifecycle import _version_greater
    if not _version_greater(registry_version, running_version):
        return None
    if data_dir:
        from .stamps import global_stamp
        ran_version = global_stamp(data_dir, "engine_ran_version").read()
        if ran_version and _parse_semver(ran_version) >= _parse_semver(registry_version):
            return None
    return (
        f"bootstrap was updated to {registry_version}; "
        f"it will load next time you restart Claude (or your IDE)."
    )


def _load_enabled_refs(project_dir=None):
    """Build the set of enabled plugin refs from Claude Code settings + production registry.

    Thin delegate to plugin_resolve.load_enabled_refs, which is the single
    implementation of the settings precedence walk. The engine wants the
    registry unioned in (include_registry=True, the default): a machine whose
    enablement is recorded only in installed_plugins.json must still provision.
    Callers deciding what to LOAD want include_registry=False instead -- see
    that function's docstring.

    Returns:
        Set of normalized refs (plugin@marketplace), or None if no sources exist
        (falls back to no filter to preserve the original behavior).
    """
    from .plugin_resolve import load_enabled_refs

    return load_enabled_refs(project_dir=project_dir)


def _load_layered_manifests(project_dir, data_dir=None):
    """Load and merge bootstrap manifests from user and project layers.

    Thin wrapper over :func:`_load_layered_manifests_ex`, kept so existing
    callers (and their tests) that only need the effective manifest and its
    parse errors -- not the profile selection state -- stay unchanged.

    Priority (highest wins):
        4. <project>/.claude/bootstrap.local.json
        3. <project>/.claude/bootstrap.json
        2. ~/.claude/bootstrap.local.json
        1. ~/.claude/bootstrap.json
        0. <data_dir>/user-bootstrap.json  (legacy, lowest priority)

    Returns (merged_manifest, parse_errors) where parse_errors is a list of
    {"path": <path>, "error": <message>} dicts for any layer that failed to load.
    Layers that fail to parse are skipped (the merge continues with the rest).
    """
    manifest, parse_errors, _profile_state = _load_layered_manifests_ex(project_dir, data_dir)
    return manifest, parse_errors


def _read_manifest_layer(path, parse_errors):
    """Parse one manifest layer file already known to exist.

    Returns the parsed dict, or ``None`` with a ``parse_errors`` entry
    appended when the file is unreadable, is not valid JSON, or does not
    decode to a JSON object -- the three failure shapes bootstrap has always
    distinguished for a layered manifest.
    """
    try:
        with open(path, "r") as f:
            layer = json.load(f)
    except json.JSONDecodeError as e:
        parse_errors.append({"path": path, "error": f"JSON parse error: {e}"})
        return None
    except OSError as e:
        parse_errors.append({"path": path, "error": f"read error: {e}"})
        return None
    if not isinstance(layer, dict):
        # Syntactically valid JSON that decodes to a non-mapping (a bare
        # `[]` or `null`) -- same failure family as a parse error, since
        # merge_manifests(dict, non-dict) would misbehave the same way
        # `.get()` on a non-mapping manifest does in _bootstrap_single_plugin.
        parse_errors.append({
            "path": path,
            "error": f"manifest is not a JSON object (top level is {type(layer).__name__})",
        })
        return None
    return layer


def _load_layered_manifests_ex(project_dir, data_dir=None, kinds=None):
    """Load, merge, and apply the selected bootstrap profile over the layers.

    Builds the same candidate layers ``_load_layered_manifests`` has always
    used, but keeps each layer's PATH and KIND (rather than merging them
    itself) so ``bootstrap_lib.profiles.resolve_layers`` can find and
    validate a ``profile`` selection. A layer that EXISTS but fails to parse
    is passed to ``resolve_layers`` as ``None`` -- profiles.py's rule 5 uses
    that to mark the profile state ``invalid`` when the unparseable layer
    could have held the selection -- while still producing the same
    ``parse_errors`` entry a plain load has always reported. A layer that
    does not exist at all is left out of the list entirely, matching the
    original skip-if-absent behavior.

    Returns ``(effective_manifest, parse_errors, ProfileState)``. ``profiles``
    and ``profile`` are stripped from ``effective_manifest`` in every
    ``ProfileState`` status (see ``resolve_layers``).

    ``kinds`` (a set of ``profiles.LAYER_KINDS`` names) restricts the read to
    those layers; the project run kind passes ``_PROJECT_LAYER_KINDS``.
    """
    from . import profiles as _profiles

    if kinds is None:
        layers, parse_errors, home = _collect_manifest_layers(project_dir, data_dir)
    else:
        layers, parse_errors, home = _collect_manifest_layers(
            project_dir, data_dir, kinds=kinds)

    effective, profile_state = _profiles.resolve_layers(
        layers,
        project_dir=str(project_dir) if project_dir else None,
        home=home,
    )
    return effective, parse_errors, profile_state


def _collect_manifest_layers(project_dir, data_dir=None, kinds=None):
    """Read the candidate manifest layers, lowest priority first.

    Returns ``(layers, parse_errors, home)`` where ``layers`` is a list of
    ``(path, kind, manifest)`` (``manifest`` is ``None`` for a layer that
    exists but failed to parse). A self-registered entry in the
    ``user_local`` layer that another layer declares is dropped here
    (``self_register.drop_shadowed_self_registrations``): merge-by-ref would
    otherwise let it override that declaration. Step 4b2 removes it from the
    file and logs the removal.

    ``kinds``, when given, reads only the layers of those kinds; the others
    are not opened, so their parse errors are not reported either.
    """
    from .self_register import drop_shadowed_self_registrations

    # HOME is preferred, USERPROFILE is the Windows fallback.
    home = os.environ.get("HOME") or os.path.expanduser("~")
    claude_home = os.path.join(home, ".claude")

    layers = []
    parse_errors = []

    def _add_layer(path, kind):
        if kinds is not None and kind not in kinds:
            return
        if not os.path.isfile(path):
            return
        layers.append((path, kind, _read_manifest_layer(path, parse_errors)))

    # Legacy user-bootstrap.json (lowest priority -- deprecated).
    if data_dir:
        _add_layer(os.path.join(data_dir, "user-bootstrap.json"), "legacy")

    _add_layer(os.path.join(claude_home, "bootstrap.json"), "user")
    _add_layer(os.path.join(claude_home, "bootstrap.local.json"), "user_local")

    if project_dir:
        project_claude = os.path.join(str(project_dir), ".claude")
        _add_layer(os.path.join(project_claude, "bootstrap.json"), "project")
        _add_layer(os.path.join(project_claude, "bootstrap.local.json"), "project_local")

    others = [data for _p, kind, data in layers if kind != "user_local"]
    layers = [
        (path, kind,
         drop_shadowed_self_registrations(data, others)
         if kind == "user_local" else data)
        for path, kind, data in layers
    ]
    return layers, parse_errors, home


def _profile_prompt_directive(profile_state, marker_dir, run_cmd, env=None):
    """The additionalContext text for a profile prompt this pass may emit.

    "" when there is nothing to ask (profiles.should_prompt is the single
    gate: a promptable status, an attended session with a session id, and no
    guard marker -- see its docstring for the full rule). A pure query: the
    caller still owns calling profiles.mark_prompted once a response
    carrying this text is actually emitted, never before. A project whose
    tracked manifest sets ``profile_prompt: false`` never gets a directive
    (``should_prompt`` reads the switch from ``profile_state``).
    """
    from . import profiles as _profiles
    if env is None:
        env = os.environ
    if not _profiles.should_prompt(profile_state, env, marker_dir):
        return ""
    return _profiles.prompt_directive(profile_state, run_cmd)


def _profile_attended_note(profile_state, env):
    """Text for a quiet log entry when an older Claude Code sent no attended
    signal at all during an otherwise promptable profile status, or None.

    Scoped to PROMPTABLE_STATUSES: a project with no profiles (or one already
    resolved) never would have prompted regardless of the attended signal, so
    noting the signal's absence there would be noise on every session rather
    than an explanation for a skipped prompt.
    """
    from . import profiles as _profiles
    if not profile_state.profile_prompt:
        # The project runs its own setup: no built-in prompt was ever going to
        # be emitted, so there is no skipped prompt for the note to explain.
        return None
    if profile_state.status not in _profiles.PROMPTABLE_STATUSES:
        return None
    if not _profiles.attended_signal_missing(env):
        return None
    return (
        "profile: CLAUDE_CODE_SESSION_ATTENDED was not set at all (older "
        "Claude Code) -- the profile prompt was skipped this pass"
    )


def _report_profile_state(profile_state, action_entries, ok_entries,
                          quiet_entries, env=None):
    """Turn a resolved ProfileState into log entries plus this pass's
    profile-related failures.

    ``profile_state.errors`` covers a bad ``profiles`` declaration (a bad
    name, an unknown/self/cyclic ``extends``) -- NOT a JSON parse error, which
    the caller's own parse_errors loop already reports as a manifest_parse
    failure; reporting both here would be the same defect twice. Deliberately
    WITHOUT ``persist_across_sessions`` (F12: an alert file bypasses both skip
    gates and would force a full pass every session fleet-wide until a
    hand-authored manifest is fixed). ``profile_state.warnings`` become
    visible action entries. An applied chain gets one ok entry (verbose-only,
    like every other ok entry).

    The attended-signal note (see ``_profile_attended_note``) is appended to
    ``quiet_entries`` HERE, at the same call site as the rest of the profile
    state, rather than later at Step 8. ``bootstrap.log`` is built from
    ``bootstrap_quiet_entries`` at Step 6 and the display sections at Step 7 --
    both run before Step 8 -- so an append that late is recorded into the pass
    record (a RecordingList mirrors every append regardless of timing) but
    never reaches the log block a maintainer actually reads.

    Returns the list of failure dicts for the caller to extend
    ``all_failures`` with.
    """
    failures = []
    for perr in profile_state.errors:
        _append_detail(
            action_entries, f"profile: {perr}",
            display="profile: invalid declaration",
        )
        failures.append({
            "type": "profile_invalid",
            "message": perr,
            "agent_msg": (
                f"A declared bootstrap profile is invalid: {perr}. Fix the "
                "'profiles' object in the bootstrap.json (or "
                "bootstrap.local.json) that declares it, then ask the user "
                "to type 'fix-all' to re-run bootstrap."
            ),
            "plugin": "bootstrap",
        })
    for pwarn in profile_state.warnings:
        _append_detail(
            action_entries, f"profile: {pwarn}",
            display="profile: selection ignored",
        )
    if profile_state.status == "selected":
        _append_detail(
            ok_entries,
            "profile: applied '%s' (chain: %s)" % (
                profile_state.selected, " -> ".join(profile_state.chain)),
            display="profile: applied",
        )
    attended_note = _profile_attended_note(profile_state, os.environ if env is None else env)
    if attended_note:
        _append_detail(
            quiet_entries, attended_note,
            display="profile: attended signal missing",
        )
    return failures


#: Marker the tier step sets on a plugins[] entry whose install the resolver
#: ordered. _phase_plugins then installs it even though the registry holds a
#: record somewhere (another project's local install, a dormant project
#: record): the resolver already asked "is it installed HERE" and the answer
#: was no. Engine-internal; never authored.
_TIER_INSTALL_KEY = "_tier_install"


def _cli_ref_of(plugin_ref):
    """``marketplace:plugin`` -> ``plugin@marketplace`` for CLI-facing text."""
    if ":" not in plugin_ref:
        return plugin_ref
    mkt, name = plugin_ref.split(":", 1)
    return f"{name}@{mkt}"


def _short_plugin_name(plugin_ref):
    """The plugin half of a ref, for display labels that must stay short."""
    return plugin_ref.split(":", 1)[1] if ":" in plugin_ref else plugin_ref


def _plugin_tier_failure(ref, message, agent_msg):
    """A fix-all failure dict for one tiered plugin.

    Type ``plugin`` with an authored ``agent_msg``: the generic ``plugin``
    line ("Install plugin ...") would misdescribe an uninstall or an unreadable
    inventory. No ``persist_across_sessions``: a failure already clears the
    project cooldown, so the next session re-runs and recomputes it.
    """
    return {
        "type": "plugin",
        "ref": ref,
        "name": ref,
        "message": message,
        "agent_msg": agent_msg,
        "plugin": _LAYERED_MANIFEST_NAME,
    }


def _manual_entry(entry):
    """A copy of a tiered entry that is only ever kept up to date."""
    out = dict(entry)
    out["install"] = "manual"
    out.pop(_TIER_INSTALL_KEY, None)
    return out


def _with_plugins(manifest, plugins, replacements):
    """``manifest`` with ``plugins[i]`` replaced for every ``i`` in ``replacements``.

    Returns a new manifest dict (the input is not mutated).
    """
    rewritten = list(plugins)
    for index, entry in replacements.items():
        rewritten[index] = entry
    out = dict(manifest)
    out["plugins"] = rewritten
    return out


def _plugin_tier_inventory(refs, project_dir, include_dormant=False,
                           fold_project_case=False):
    """``({ref: [Install]}, {ref: error text})`` for every ref.

    One ref's unreadable inventory (``InventoryError``) is recorded against
    that ref and does not stop the others; nothing else is caught.

    Dormant records (registered, enabled in no settings file of their scope) are
    left out by default: a tier asks about plugins that load. ``uninstall: true``
    entries pass ``include_dormant`` because they remove registry records, and
    ``fold_project_case`` so that on win32 a local record spelled with different
    letter case (a second project key for Claude Code) is removed too.
    """
    from .marketplace_lifecycle import InventoryError, plugin_installs

    installs, errors = {}, {}
    for ref in refs:
        try:
            installs[ref] = list(plugin_installs(
                ref, project_dir, include_dormant=include_dormant,
                fold_project_case=fold_project_case))
        except InventoryError as exc:
            errors[ref] = str(exc)
    return installs, errors


def _process_plugin_tiers(manifest, profile_state, project_dir,
                          action_entries, ok_entries, quiet_entries):
    """Resolve the layered manifest's plugin tiers and carry out recorded removals.

    Returns ``(manifest, failures)``: the manifest with every tiered
    ``plugins[]`` entry replaced by the resolver's rewrite (untiered and
    malformed entries are never touched), plus this step's fix-all failures.

    Rules (see ``plugin_tiers`` for the resolver itself):

    - Tiers act only under a SELECTED profile. In every other status (and
      whenever the profile declaration is invalid) tiered entries are forced to
      ``install: manual``: kept up to date, never installed, never removed.
    - The inventory is read per tiered ref. An ``InventoryError`` for a ref is a
      failure for that plugin and the plugin is left ``manual``: an unreadable
      inventory is never taken to mean "not installed", which would install on
      a guess.
    - A resolver error (a malformed tier entry or answer) is one failure and
      every tiered entry is forced ``manual``.
    - A recorded answer is acted on without asking. Removals the resolver
      orders run here; a failed removal is a failure and recurs next pass while
      the inventory still shows the plugin. Removals it cannot perform (a
      project-scope install, an unconfirmed user-scope install) are action
      lines every pass, never ok entries, and this step never writes the
      tracked ``.claude/settings.json``.
    """
    from . import plugin_tiers as _tiers
    from . import profiles as _profiles

    plugins = manifest.get("plugins") if manifest else None
    if not isinstance(plugins, list):
        return manifest, []
    tiered = [i for i, e in enumerate(plugins) if isinstance(e, dict) and "tier" in e]
    if not tiered:
        return manifest, []

    def _all_manual():
        return _with_plugins(
            manifest, plugins, {i: _manual_entry(plugins[i]) for i in tiered})

    if profile_state.status == "invalid":
        # The declaration errors are already reported by _report_profile_state;
        # a second failure for the same defect would only be noise.
        quiet_entries.append(
            "plugin tiers: profile declaration invalid - tiered plugins kept manual")
        return _all_manual(), []

    active = profile_state.status == "selected"
    failures = []
    resolver_index = list(tiered)        # positions handed to the resolver
    replacements = {}
    installs_by_ref = {}

    if active:
        refs = []
        for i in tiered:
            ref = plugins[i].get("ref")
            if isinstance(ref, str) and ref.strip() and ref.strip() not in refs:
                refs.append(ref.strip())
        installs_by_ref, inventory_errors = _plugin_tier_inventory(refs, project_dir)
        for i in tiered:
            ref = plugins[i].get("ref")
            ref = ref.strip() if isinstance(ref, str) else ref
            error = inventory_errors.get(ref)
            if error is None:
                continue
            resolver_index.remove(i)
            replacements[i] = _manual_entry(plugins[i])
            message = f"plugin {ref}: installed state unreadable - {error}"
            _append_detail(
                action_entries, message,
                display=f"plugin {_short_plugin_name(ref)}: state unreadable")
            failures.append(_plugin_tier_failure(
                ref, message,
                f"Bootstrap could not read the installed state of plugin {ref} "
                f"({error}), so it neither installs nor removes it. Repair the "
                "file named in the error, then ask the user to type 'fix-all' "
                "to re-run bootstrap."))
        if profile_state.answers_stale:
            quiet_entries.append(
                "plugin tiers: recorded plugin answers belong to a different "
                "profile and are ignored")

    inventory = [
        {"ref": ref, "scope": inst.scope,
         "project_path": inst.project_path or None,
         "installed": not inst.dormant}
        for ref, found in installs_by_ref.items() for inst in found
    ]
    try:
        resolution = _tiers.resolve_plugin_tiers(
            [plugins[i] for i in resolver_index],
            _profiles.answers_by_ref(profile_state),
            inventory,
            profile_active=active,
        )
    except _tiers.PluginTierError as exc:
        message = f"plugin tiers: {exc}"
        _append_detail(action_entries, message, display="plugin tiers: invalid entry")
        failures.append(_plugin_tier_failure(
            "plugin tiers", message,
            f"A tiered plugins[] entry or recorded answer is malformed ({exc}). "
            "Fix it in the bootstrap.json (or bootstrap.local.json) that holds "
            "it, then ask the user to type 'fix-all' to re-run bootstrap. No "
            "tiered plugin was installed or removed this pass."))
        return _all_manual(), failures

    for index, entry in zip(resolver_index, resolution.plugins):
        rewritten = dict(entry)
        if rewritten.get("install") == "auto":
            rewritten[_TIER_INSTALL_KEY] = True
        replacements[index] = rewritten

    if resolution.questions:
        quiet_entries.append(
            "plugin tiers: %d plugin question(s) unanswered (%s) - run the "
            "profile setup to answer" % (
                len(resolution.questions),
                ", ".join(q.ref for q in resolution.questions)))

    failures.extend(_run_plugin_uninstalls(
        resolution, installs_by_ref, project_dir, action_entries, quiet_entries))

    for item in resolution.unsatisfied:
        # Never ok: the plugin is still installed and bootstrap did not remove
        # it, so it stays visible until the inventory agrees.
        _append_detail(
            action_entries,
            f"plugin {item.ref}: still installed - {item.reason}",
            display=f"plugin {_short_plugin_name(item.ref)}: still installed")

    return _with_plugins(manifest, plugins, replacements), failures


_TIER_UNINSTALL_WHY = "recorded answer: not wanted"
_TIER_UNINSTALL_CAUSE = (
    "The project's tracked .claude/bootstrap.json declares {ref} as tier "
    "not_recommended, and the want:false entry that triggers the removal "
    "lives in plugin_choices in .claude/bootstrap.local.json (per-user, not "
    "version controlled).")
_ENTRY_UNINSTALL_WHY = "uninstall: true"
_ENTRY_UNINSTALL_CAUSE = (
    "A plugins[] entry with uninstall: true for {ref} triggers the removal; "
    "it lives in a layered bootstrap.json (a profile switch writes it to "
    ".claude/bootstrap.local.json).")


def _run_plugin_uninstalls(resolution, installs_by_ref, project_dir,
                           action_entries, quiet_entries, *,
                           why=_TIER_UNINSTALL_WHY,
                           cause=_TIER_UNINSTALL_CAUSE):
    """Uninstall what the resolver ordered removed; return the failures.

    One ``uninstall_installs`` call per (ref, scope): it runs one command per
    distinct mutation, so a chimera plus a normal user record, or two local
    records for this project, are a single command. Project-scope installs
    never reach it (the resolver lists them unsatisfied); if one ever did,
    ``uninstall_installs`` raises ``ValueError`` and the pass fails loudly.
    ``why`` is the parenthesised reason on the success line and ``cause``
    names, in the failure's agent message, what ordered the removal.
    """
    from .marketplace_lifecycle import resolve_claude_cli, uninstall_installs

    orders = []
    for order in resolution.uninstalls:
        if (order.ref, order.scope) not in [(o.ref, o.scope) for o in orders]:
            orders.append(order)
    if not orders:
        return []
    if not resolve_claude_cli():
        # Same stand-down as _phase_plugins: the `claude` tool entry owns the
        # actionable report. The plugins stay installed, so the order recurs.
        _append_detail(
            action_entries,
            f"plugins: {len(orders)} uninstall(s) pending - claude CLI "
            "unavailable (see the `claude` tool entry)",
            display="plugins: uninstalls pending")
        return []

    failures = []
    for order in orders:
        targets = [i for i in installs_by_ref.get(order.ref, ())
                   if i.scope == order.scope]
        if not targets:
            # The order was derived from this very inventory; an empty target
            # list would report an uninstall that ran nothing.
            raise RuntimeError(
                f"plugin tiers: uninstall ordered for {order.ref} at "
                f"{order.scope} scope but the inventory holds no such install")
        results = uninstall_installs(order.ref, targets, project_dir)
        bad = [r for r in results if not r.passed]
        if not bad:
            _append_detail(
                action_entries,
                f"plugin {order.ref}: uninstalled at {order.scope} scope "
                f"({why})",
                display=f"plugin {_short_plugin_name(order.ref)}: uninstalled")
            continue
        for result in bad:
            if result.detail:
                quiet_entries.append(
                    f"plugin {order.ref}: uninstall failed, full CLI output:"
                    f"\n{result.detail}")
            message = (f"plugin {order.ref}: uninstall at {order.scope} scope "
                       f"failed - {result.message}")
            _append_detail(
                action_entries, message,
                display=f"plugin {_short_plugin_name(order.ref)}: uninstall failed")
            failures.append(_plugin_tier_failure(
                order.ref, message,
                f"`claude plugin uninstall {_cli_ref_of(order.ref)} --scope "
                f"{order.scope}` failed ({result.message}). "
                f"{cause.format(ref=order.ref)} Show the user the error; "
                "run the command from the project root only if they agree, then "
                "ask them to type 'fix-all' to re-run bootstrap."))
    return failures


def _process_plugin_uninstall_entries(manifest, profile_state, project_dir,
                                      action_entries, ok_entries, quiet_entries):
    """Carry out the layered manifest's ``uninstall: true`` plugin entries.

    Returns ``(manifest, failures)``. Runs AFTER :func:`_process_plugin_tiers`
    (layers merge ``plugins[]`` by ``ref``, so a profile's tiered entry and a
    local ``uninstall`` entry for one plugin arrive here as a single entry) and
    does not depend on a profile being selected: a profile switch writes these
    entries precisely so that they outlive the profile that is gone.

    - The plugin's LOCAL-scope install for this project is uninstalled, a
      dormant record (registered, enabled nowhere) included; on win32 so is a
      local record whose projectPath differs only in letter case, run from the
      record's own spelling. No registry record for this project means
      satisfied: one verbose ok line, no failure, no fix-all.
    - A user- or project-scope record (dormant or not) is never touched; it is
      a one-line notice every pass until the inventory agrees.
    - A plugin the rest of the manifest wants installed is a conflict: nothing
      is uninstalled and a warning names the conflict (see
      ``plugin_tiers.resolve_uninstall_entries``).
    - Every entry the step acts on or is satisfied by is rewritten
      ``install: manual`` so the plugin phase cannot install it (an entry that
      omits ``install`` defaults to ``auto``). A malformed entry is a failure
      and every ``uninstall`` entry is forced ``manual``; an unreadable
      inventory is a failure for that plugin and its entry is forced ``manual``.
    - Never writes the tracked ``.claude/settings.json`` or any project-scope
      state, and never records satisfaction: each pass recomputes it.
    """
    from . import plugin_tiers as _tiers
    from . import profiles as _profiles

    plugins = manifest.get("plugins") if manifest else None
    if not isinstance(plugins, list):
        return manifest, []
    marked = [i for i, e in enumerate(plugins)
              if isinstance(e, dict) and e.get(_tiers.UNINSTALL_KEY) is not None
              and e.get(_tiers.UNINSTALL_KEY) is not False]
    if not marked:
        return manifest, []

    def _all_manual():
        return _with_plugins(
            manifest, plugins, {i: _manual_entry(plugins[i]) for i in marked})

    failures = []
    refs = []
    for i in marked:
        ref = plugins[i].get("ref")
        if isinstance(ref, str) and ref.strip() and ref.strip() not in refs:
            refs.append(ref.strip())
    installs_by_ref, inventory_errors = _plugin_tier_inventory(
        refs, project_dir, include_dormant=True, fold_project_case=True)

    resolver_index = list(marked)
    replacements = {}
    for i in marked:
        ref = plugins[i].get("ref")
        ref = ref.strip() if isinstance(ref, str) else ref
        error = inventory_errors.get(ref)
        if error is None:
            continue
        resolver_index.remove(i)
        replacements[i] = _manual_entry(plugins[i])
        message = f"plugin {ref}: installed state unreadable - {error}"
        _append_detail(
            action_entries, message,
            display=f"plugin {_short_plugin_name(ref)}: state unreadable")
        failures.append(_plugin_tier_failure(
            ref, message,
            f"Bootstrap could not read the installed state of plugin {ref} "
            f"({error}), so it does not carry out the uninstall: true entry for "
            "it. Repair the file named in the error, then ask the user to type "
            "'fix-all' to re-run bootstrap."))

    inventory = [
        {"ref": ref, "scope": inst.scope,
         "project_path": inst.project_path or None,
         "installed": not inst.dormant}
        for ref, found in installs_by_ref.items() for inst in found
    ]
    try:
        resolution = _tiers.resolve_uninstall_entries(
            [plugins[i] for i in resolver_index],
            _profiles.answers_by_ref(profile_state),
            inventory,
            profile_active=profile_state.status == "selected",
        )
    except _tiers.PluginTierError as exc:
        message = f"plugin uninstall entries: {exc}"
        _append_detail(action_entries, message,
                       display="plugin uninstall: invalid entry")
        failures.append(_plugin_tier_failure(
            "plugin uninstall entries", message,
            f"A plugins[] entry with uninstall is malformed ({exc}). Fix it in "
            "the bootstrap.json (or bootstrap.local.json) that holds it, then "
            "ask the user to type 'fix-all' to re-run bootstrap. No plugin was "
            "uninstalled this pass."))
        return _all_manual(), failures

    for index, entry in zip(resolver_index, resolution.plugins):
        replacements[index] = entry

    for item in resolution.conflicts:
        _append_detail(
            action_entries,
            f"plugin {item.ref}: uninstall: true conflicts with the rest of "
            f"the manifest - {item.reason}. Remove the uninstall entry from "
            "your bootstrap.local.json, or stop wanting the plugin",
            display=f"plugin {_short_plugin_name(item.ref)}: uninstall conflict")
    for item in resolution.satisfied:
        ok_entries.append(f"plugin {item.ref}: uninstall: true satisfied "
                          "(no registry record for this project)")
    for item in resolution.notices:
        _append_detail(
            action_entries,
            f"plugin {item.ref}: uninstall: true cannot remove its "
            f"{item.scope}-scope install - {item.reason}",
            display=f"plugin {_short_plugin_name(item.ref)}: still installed")

    failures.extend(_run_plugin_uninstalls(
        resolution, installs_by_ref, project_dir, action_entries, quiet_entries,
        why=_ENTRY_UNINSTALL_WHY, cause=_ENTRY_UNINSTALL_CAUSE))
    return _with_plugins(manifest, plugins, replacements), failures


def _retire_superseded_pending(data_dir, pass_started_at):
    """Delete pending display verdicts written before this clean pass started.

    A pending file waits until some session's next prompt relays it. When a
    later full pass finds nothing wrong, an older verdict still on disk would
    be relayed as if it were current -- users were prompted about problems
    they had already fixed. A clean pass writes nothing on its own, so it must
    remove what it supersedes.

    Only files older than this pass's start are removed: a verdict written
    while this pass ran came from a concurrent pass and is left alone. The file
    is claimed by rename before its mtime is read, so a producer replacing the
    pending path in between keeps its fresh file (the same claim pattern as
    display_relay.py). The bootstrap data dir is machine-wide, so a clean pass
    in one project can retire another project's failure; that failure cleared
    its own project's cooldown, so the next session there re-runs and reports
    it again.
    """
    from .display_relay import PENDING_NAMES
    retired = []
    for name in PENDING_NAMES:
        pending = os.path.join(data_dir, name)
        claimed = os.path.join(data_dir, f".{name}.retire.{os.getpid()}")
        try:
            os.replace(pending, claimed)
        except FileNotFoundError:
            continue
        written_at = os.path.getmtime(claimed)
        if written_at < pass_started_at:
            os.remove(claimed)
            retired.append(
                f"display: retired superseded {name} written "
                f"{datetime.fromtimestamp(written_at, timezone.utc):%Y-%m-%dT%H:%M:%SZ}"
                " -- this pass found nothing to report")
        elif os.path.exists(pending):
            # A newer producer wrote again after the claim; its file wins.
            os.remove(claimed)
        else:
            os.replace(claimed, pending)
    if retired:
        from .log import write_log_block
        write_log_block(data_dir, "bootstrap", retired)


def _emit_pass_results(*, all_failures, current_os, display_content,
                       bootstrap_label, data_dir, args, recorder,
                       profile_state, plugin_root, pass_started_at=None):
    """Step 8: emit this pass's result, threading the profile prompt through.

    A clean background pass also retires any unconsumed pending verdict an
    EARLIER pass wrote (see ``_retire_superseded_pending``), so a problem that
    has since been fixed is not reported on the next prompt.

    Computes the profile-prompt directive once (see
    ``_profile_prompt_directive``) so every branch below -- failure, success,
    or an otherwise silent pass -- can carry it, then calls
    ``profiles.mark_prompted`` exactly once, and only AFTER the response
    carrying it was actually emitted: marking first and crashing before
    emitting would lose the prompt for the rest of the guard window with no
    response having carried it. The directive never reaches
    ``persistent_output_file`` -- see ``emit_failure_response``'s docstring.
    """
    output_file = os.path.join(data_dir, "bootstrap_display.pending") if args.background else None
    persistent_alert_path = os.path.join(data_dir, "bootstrap_alert.json")
    has_persistent = any(f.get("persist_across_sessions") for f in all_failures)
    persistent_output_file = persistent_alert_path if (args.background and has_persistent) else None

    profile_marker_dir = os.path.join(data_dir, "profile_prompts")
    profile_run_cmd = os.path.join(plugin_root, "scripts", "bootstrap.sh")
    extra_context = _profile_prompt_directive(
        profile_state, profile_marker_dir, profile_run_cmd)

    if all_failures:
        emit_failure_response(
            all_failures, current_os, display_content,
            label=bootstrap_label, output_file=output_file,
            persistent_output_file=persistent_output_file,
            recorder=recorder,
            extra_context=extra_context,
        )
        # Clear this project's cooldown stamp so the next SessionStart re-runs
        # bootstrap instead of silently throttling. The shell hook stamps the
        # cooldown optimistically before invoking the engine; on failure we
        # roll that back so out-of-band fixes (user runs winget themselves,
        # restarts their IDE, edits config) are picked up on the next session
        # rather than waiting out the throttle window.
        _clear_project_cooldown(data_dir, args.project_dir)
    else:
        if output_file and pass_started_at is not None:
            _retire_superseded_pending(data_dir, pass_started_at)
        if display_content:
            emit_success_response(
                display_content, label=bootstrap_label, output_file=output_file,
                recorder=recorder,
                extra_context=extra_context,
            )
        elif extra_context:
            # An otherwise silent pass still carries a profile prompt: emit a
            # success-shaped response with the directive as additionalContext
            # only (see emit_success_response) rather than staying silent and
            # losing the prompt for this session.
            emit_success_response(
                "", label=bootstrap_label, output_file=output_file,
                recorder=recorder,
                extra_context=extra_context,
            )
        # else: nothing to show -- silent exit (no file written in background mode)

        # Re-stamp the cooldown after a clean pass. Bootstrap itself may have
        # rewritten installed_plugins.json during the pass (plugin installs,
        # ensure_registry_scope); the shell's registry-mtime bypass compares
        # those files against the stamp written BEFORE the engine ran, so
        # bootstrap-authored writes would re-arm a full pass on EVERY session.
        # Refreshing the stamp keeps it newer than our own writes while leaving
        # the bypass armed for genuine Claude-Code-authored registry changes
        # (which land after this pass finishes).
        _restamp_project_cooldown(data_dir, args.project_dir)

    if extra_context:
        from . import profiles as _profiles
        _profiles.mark_prompted(os.environ, profile_marker_dir)


def _activate_bootstrap_venv(data_dir):
    """Add bootstrap venv site-packages to sys.path so PyYAML is importable."""
    import glob as globmod
    venv_path = os.path.join(data_dir, ".venv")
    # Look for site-packages in both Unix and Windows layouts
    patterns = [
        os.path.join(venv_path, "lib", "python*", "site-packages"),
        os.path.join(venv_path, "Lib", "site-packages"),
    ]
    for pattern in patterns:
        matches = globmod.glob(pattern)
        for sp in matches:
            if sp not in sys.path:
                sys.path.insert(0, sp)


def _join_names(items):
    """Names only, for a display line whose detail belongs in the log.

    ``_join_items`` embeds each item's detail, and a tool's detail routinely
    carries the shim path or the install command it ran (rule 5, and well past
    ITEM_MAX once two tools install in one pass). The log line keeps the whole
    thing; the collated line names the tools.
    """
    return ", ".join(name for name, _detail in items)


def _join_items(items):
    """Format items as 'name [detail], name [detail]' or 'name, name'.

    items: list of (name, detail) tuples. Empty detail -> bare name.
    """
    parts = []
    for name, detail in items:
        if detail:
            parts.append(f"{name} [{detail}]")
        else:
            parts.append(name)
    return ", ".join(parts)


def _link_tool_dir_to_path(result, prefix, action_entries):
    """When a tool resolved on disk but its dir isn't on PATH, own the chain.

    Per dependency-philosophy.md principle 4 (find-or-download, never tell the
    user to "restart your IDE to pick up PATH"), the engine persists the tool's
    directory to PATH itself: shell RC files + Windows User PATH (registry), and
    the live process PATH so subsequent phases this run can find it. Idempotent.

    A tool that is present-on-disk but absent-from-PATH is, for any consumer that
    invokes it by bare name, effectively not installed. This is the missing
    linkage between `tools[]` and `path_entries[]`: a resolved tool pulls its own
    directory onto PATH instead of relying on a separate, hand-authored
    path_entries entry that may or may not exist.

    No-op when the tool resolved with no concrete path (e.g. via a `check`
    command) or is already on PATH.
    """
    if result.on_path or not result.path:
        return
    tool_dir = os.path.dirname(result.path)
    if not tool_dir:
        return
    from .path_check import add_path_to_shell_config, normalize_path_for_compare
    ok, msg = add_path_to_shell_config(tool_dir)
    # The live process PATH prepend happens on both outcomes, independent of
    # persistence success, so later phases this run still find the tool.
    current_path = os.environ.get("PATH", "")
    norm = [normalize_path_for_compare(d) for d in current_path.split(os.pathsep)]
    if normalize_path_for_compare(tool_dir) not in norm:
        os.environ["PATH"] = tool_dir + os.pathsep + current_path
    if not ok:
        _append_detail(
            action_entries,
            f"{prefix}{result.subject}: FAILED - could not persist PATH "
            f"for {tool_dir} ({msg})",
            display=f"{prefix}{result.subject}: FAILED - could not persist PATH",
        )
    else:
        _append_detail(
            action_entries,
            f"{prefix}{result.subject}: on disk but not on PATH -- added {tool_dir} ({msg})",
            display=f"{prefix}{result.subject}: added to PATH",
        )


class _StrategyOutcome:
    """Result contract shared by every install-strategy function.

    terminal=True  -> the dispatcher stops and returns ``failure`` (None on
                      success, or a failure dict).
    terminal=False -> the dispatcher falls through to the next strategy.
    """

    __slots__ = ("terminal", "failure")

    def __init__(self, terminal, failure=None):
        self.terminal = terminal
        self.failure = failure


class _ToolEntryCtx:
    """Shared state threaded through the install-strategy dispatch table.

    Bundles the tool entry's parsed fields with the mutable accumulators
    (action_entries / ok_entries / tools_installed) so each strategy takes a
    single argument. ``result`` is the initial check_tool() outcome, populated
    by the resolve strategy and reused by the install-command strategy (which
    reports on ``result.subject`` / ``result.install_cmd`` / ``result.message``).
    """

    __slots__ = ("tool_def", "name", "install", "install_cmds", "skip", "scoop_pkg",
                 "brew_spec", "apt_pkg", "elevated", "tool_install_path", "check_cmd",
                 "download_def", "requires", "machine_resolver", "current_os",
                 "prefix", "action_entries", "ok_entries", "tools_installed",
                 "plugin_name", "result")

    def __init__(self, tool_def, current_os, prefix, action_entries,
                 ok_entries, tools_installed, plugin_name,
                 machine_resolver=None):
        self.tool_def = tool_def
        self.name = tool_def["name"]
        # tool_def is already canonicalized by _normalize_tool_entry: every
        # install value is an object ({"command"..}, {"scoop"..}, ...) and scoop
        # lives under install.<os> (never download). Derive the two shapes the
        # strategies consume:
        #   install_cmds -- os -> bare command string (what check_tool/run_install
        #                   want; "manual" sentinel flows through unchanged).
        #   scoop_pkg    -- the scoop package for this host, or None.
        self.install = tool_def.get("install", {})
        self.install_cmds = {k: v["command"] for k, v in self.install.items()
                             if isinstance(v, dict) and "command" in v}
        os_spec = self.install.get(current_os)
        #   skip -- "not applicable on this OS" (canonical {"skip": true}, from
        #   the "skip" string sentinel). Consumed by the skip strategy, which
        #   short-circuits the entry before resolve.
        self.skip = bool(os_spec.get("skip")) if isinstance(os_spec, dict) else False
        self.scoop_pkg = os_spec.get("scoop") if isinstance(os_spec, dict) else None
        #   brew_spec -- the canonical brew fulfillment for this host, or None.
        #   {"brew": "name"} shorthand -> {"formula": "name"}; the object forms
        #   {"brew": {"cask": ...}} / {"brew": {"formula": ..., "tap": ...}} pass
        #   through. Only the current-OS install value is consulted (brew is
        #   macOS-only), mirroring scoop_pkg.
        self.brew_spec = self._parse_brew(os_spec)
        #   apt_pkg -- the apt package name for this host, or None. Canonical
        #   apt form is a bare string ({"apt": "net-tools"}); apt is Ubuntu-only,
        #   so only the current-OS install value is consulted (mirrors scoop_pkg).
        self.apt_pkg = os_spec.get("apt") if isinstance(os_spec, dict) else None
        #   elevated -- does THIS host's install need privileges? Read with a
        #   False default: an author-written object may omit the field (audit
        #   note N2), and a bare-string install normalizes to
        #   {"command": s, "elevated": False}. Consumed by the install-command
        #   strategy and, on Windows, by the scoop strategy (a manifest with
        #   admin-gated pre_install, e.g. extras/tailscale, declares
        #   {"scoop": ..., "elevated": true}); brew/apt carry their own
        #   elevation model.
        self.elevated = bool(os_spec.get("elevated", False)) if isinstance(os_spec, dict) else False
        self.tool_install_path = tool_def.get("installPath")
        self.check_cmd = tool_def.get("check")
        self.download_def = _resolve_download_def(tool_def.get("download", {}), current_os)
        #   requires -- optional machine-property targeting, e.g.
        #   {"requires": {"dev": true}}: declare a tool once fleet-wide and
        #   have it fall out on machines whose env.json `machines` entry does
        #   not satisfy the mapping (a machine PROPERTY, never a hostname
        #   list). Consumed by the requires strategy, which short-circuits
        #   the entry before resolve -- exactly like the skip sentinel.
        #   machine_resolver -- the phase-shared lazy identity lookup
        #   (env_manifest.MachineRequiresResolver); None when the caller did
        #   not wire one (self-setup), in which case the requires strategy
        #   builds its own over the user layers.
        self.requires = tool_def.get("requires")
        self.machine_resolver = machine_resolver
        self.current_os = current_os
        self.prefix = prefix
        self.action_entries = action_entries
        self.ok_entries = ok_entries
        self.tools_installed = tools_installed
        self.plugin_name = plugin_name
        self.result = None

    @staticmethod
    def _parse_brew(os_spec):
        """Canonicalize the brew fulfillment on this host's install value.

        Accepts the shorthand string ({"brew": "direnv"} -> {"formula":
        "direnv"}) and the object forms ({"brew": {"cask": ...}} /
        {"brew": {"formula": ..., "tap": ...}}). Returns a dict with
        formula|cask (+ optional tap), or None when no brew fulfillment is
        declared for this host.
        """
        if not isinstance(os_spec, dict):
            return None
        brew = os_spec.get("brew")
        if brew is None:
            return None
        if isinstance(brew, str):
            return {"formula": brew}
        if isinstance(brew, dict):
            return dict(brew)
        return None


def _tool_check(ctx):
    """check_tool() with the entry's parsed args — the initial resolve and
    every post-install re-check funnel through here (identical arguments)."""
    from .tool_check import check_tool
    return check_tool(ctx.name, ctx.install_cmds, ctx.current_os,
                      install_path=ctx.tool_install_path, check_cmd=ctx.check_cmd)


def _privileges_available(current_os):
    """Module-level indirection over fix_queue.privileges_available so the
    install-command strategy's defer-vs-run decision is monkeypatchable in tests
    without touching the probes themselves."""
    from .fix_queue import privileges_available
    return privileges_available(current_os)


def _strategy_skip(ctx):
    """Precedence 0: the "skip" sentinel -- this tool is not applicable on this
    OS (design-os-not-applicable.md ruling). The entry short-circuits BEFORE
    resolve: no check subprocess, no install, no PATH work, no failure dict --
    just one verbose-only ok line. Per-OS: only the current OS's install value
    is consulted, so other OSes' fulfillments are untouched. Omitting an OS key
    is NOT skip -- omission keeps its "must already resolve, else a
    no_install_cmd FAILED item" semantics."""
    if not ctx.skip:
        return _StrategyOutcome(False)
    ctx.ok_entries.append(
        f"{ctx.prefix}{ctx.name}: skipped - not applicable on {ctx.current_os}"
    )
    return _StrategyOutcome(True, None)


def _strategy_requires(ctx):
    """Precedence 0b: machine-property targeting via `requires`. A tools[]
    entry may declare {"requires": {"dev": true, ...}}: it applies iff EVERY
    (attribute, expected) pair is satisfied by the current machine's entry in
    the env.json `machines` registry (env_manifest.requires_satisfied) -- so
    a fleet-wide manifest can exclude a tool from a machine by PROPERTY,
    never by hostname list. An unsatisfied entry short-circuits exactly like
    the skip sentinel: before resolve, no check subprocess, no install, no
    failure dict -- one verbose-only ok line. No `requires` key -> falls
    through untouched (the overwhelmingly common case).

    Ordering is load-bearing twice over:
    - AFTER _strategy_skip: skip is decided from the entry alone (no I/O),
      so an entry the current OS already opted out of never triggers an
      env.json read.
    - Identity resolves LAZILY and independently of the env pass: the tools
      phases (Steps 3/3c) run before _process_env_pass (Step 3e), and the
      env_state.json stamp gates that PASS, not identity -- so this strategy
      does its own lookup via the memoized MachineRequiresResolver. A
      manifest with no `requires` anywhere never reads env.json at all,
      keeping fresh/standalone machines (and projects without env.json)
      byte-for-byte unchanged.

    A `requires` on a machine that cannot be identified is a hard failure
    (Environment Awareness doctrine: unknown machines are a hard error, no
    fallbacks, no guessing) -- installing a targeted tool on an unvetted
    machine is exactly what the field exists to prevent."""
    requires = ctx.requires
    if not requires:
        return _StrategyOutcome(False)
    from .env_manifest import MachineRequiresResolver, requires_satisfied
    if not isinstance(requires, dict):
        # Shape validation before any identity work: a scalar/list here is a
        # manifest bug, and guessing at it would silently mis-target installs.
        msg = (f"'requires' must be an object mapping machine attribute -> "
               f"expected value, got {type(requires).__name__} {requires!r}")
        ctx.action_entries.append(f"{ctx.prefix}{ctx.name}: INVALID 'requires' - {msg}")
        return _StrategyOutcome(True, {
            "type": "tool", "name": ctx.name, "message": msg,
            "install_state": "requires_invalid", "install_cmd": None,
            "agent_msg": (
                f"Tool '{ctx.name}' declares an invalid 'requires' field: "
                f"{msg}. Fix the bootstrap.json entry (e.g. "
                f"\"requires\": {{\"dev\": true}})."
            ),
            "plugin": ctx.plugin_name,
            "persist_across_sessions": True,
        })
    resolver = ctx.machine_resolver or MachineRequiresResolver(None)
    machine_key, machine, err = resolver.resolve()
    if err:
        req = json.dumps(requires, sort_keys=True)
        msg = f"cannot evaluate requires {req}: {err}"
        ctx.action_entries.append(f"{ctx.prefix}{ctx.name}: FAILED - {msg}")
        return _StrategyOutcome(True, {
            "type": "tool", "name": ctx.name, "message": msg,
            "install_state": "requires_unresolved", "install_cmd": None,
            "agent_msg": (
                f"Tool '{ctx.name}' declares machine requirements {req}, but "
                f"the current machine could not be resolved: {err}. Add this "
                f"machine (with the attributes that describe it) to the "
                f"'machines' registry in ~/.claude/env.json, then re-run "
                f"bootstrap. No fallbacks: a targeted tool never installs on "
                f"an unidentified machine."
            ),
            "plugin": ctx.plugin_name,
            "persist_across_sessions": True,
        })
    if requires_satisfied(requires, machine):
        return _StrategyOutcome(False)
    req = json.dumps(requires, sort_keys=True)
    ctx.ok_entries.append(
        f"{ctx.prefix}{ctx.name}: skipped - machine '{machine_key}' does not "
        f"satisfy requires {req}"
    )
    return _StrategyOutcome(True, None)


def _record_resolved(ctx, recheck, verb):
    """Common recheck-passed tail, shared by every strategy that ends in a
    resolved tool: record the path, link its dir onto PATH (idempotent -- a
    no-op when already on PATH), and append the outcome line.

    Before this helper only 3 of 6 success paths (resolve, apt, install
    command) called _link_tool_dir_to_path; scoop, brew, and url_download
    recorded a tool as installed without linking its directory, so a tool
    that resolved via an installPath candidate stayed unreachable by bare
    name. Centralizing the tail closes that gap everywhere at once.

    ``verb`` is the detail text for the outcome line:
      - None -> the resolve-only "ok - <message>" line (ok_entries).
      - a string -> a tools_installed detail, e.g. "installed `pkg` via scoop".

    Always terminal (_StrategyOutcome(True, None)).
    """
    from . import tool_paths
    if recheck.path:
        # data_dir=None -> the canonical bootstrap data dir; tool paths are
        # recorded centrally regardless of which plugin's pass found them.
        tool_paths.record(None, recheck.subject, recheck.path)
    _link_tool_dir_to_path(recheck, ctx.prefix, ctx.action_entries)
    if verb is None:
        ctx.ok_entries.append(f"{ctx.prefix}{recheck.subject}: ok - {recheck.message}")
    else:
        ctx.tools_installed.append((recheck.subject, verb))
    return _StrategyOutcome(True, None)


def _strategy_resolve(ctx):
    """Precedence 1: already resolvable via installPath candidates / `check`
    cmd / which. On success record the path, link its dir onto PATH (owning
    the chain; no user "restart" instruction — philosophy P4), and finish."""
    result = _tool_check(ctx)
    ctx.result = result
    if result.passed:
        return _record_resolved(ctx, result, None)
    return _StrategyOutcome(False)


def _strategy_scoop(ctx):
    """Precedence 2: Scoop fulfillment (Windows userspace package manager). A
    `scoop` value under install.<os> means "install via Scoop" rather than a
    url/sha download. Normalization (_normalize_tool_entry) moves the legacy
    `download.<os-arch>.scoop` spelling into this canonical install location, so
    the strategy reads ctx.scoop_pkg regardless of which spelling the manifest
    used. Scoop is provisioned LAZILY -- the first such tool installs it. See
    bootstrap_lib/scoop.py. Terminal whenever it applies. (An older engine that
    predates this branch falls through to the install command, degrading to the
    legacy path.)

    Elevation-aware: a scoop fulfillment declaring ``elevated: true`` (an
    admin-gated scoop manifest, e.g. extras/tailscale) is NEVER attempted
    without privileges -- it defers into the elevation queue exactly like an
    elevated opaque command, after ensure_scoop (scoop itself always installs
    unelevated)."""
    from . import tool_paths
    pkg = ctx.scoop_pkg
    if not pkg:
        return _StrategyOutcome(False)
    from .scoop import ensure_scoop, scoop_install
    from .path_repair import repair_path
    es = ensure_scoop()
    if not es.ok:
        ctx.action_entries.append(f"{ctx.prefix}{ctx.name}: scoop unavailable - {es.message}")
        return _StrategyOutcome(True, {"type": "tool", "name": ctx.name, "message": es.message,
                "install_state": "scoop_failed", "install_cmd": None,
                "plugin": ctx.plugin_name})
    if es.message != "already installed":
        ctx.action_entries.append(f"{ctx.prefix}scoop: {es.message}")
    if ctx.elevated and not _privileges_available(ctx.current_os):
        # {"scoop": ..., "elevated": true} + missing privileges: DEFER, never
        # attempt (a background hook must not trigger UAC, and an admin-gated
        # scoop manifest fails unelevated anyway -- pre_install `is_admin`
        # gates error out while leaving a broken ~/scoop/apps install behind).
        # Queued for the remediation .bat via the standard {method: "command"}
        # descriptor; the command wraps scoop in powershell because the .bat
        # runs the queue through bash under elevated cmd (see
        # scoop.elevated_install_command). Mirrors _strategy_install_command's
        # deferral. ensure_scoop ran ABOVE on purpose: scoop itself installs
        # unelevated (and must not be installed as admin), so the deferred
        # elevated install finds a working scoop.
        from .scoop import elevated_install_command
        manual_cmd = elevated_install_command(pkg)
        ctx.action_entries.append(
            f"{ctx.prefix}{ctx.name}: needs elevation - scoop package {pkg} "
            f"requires admin rights; deferred to the remediation script"
        )
        return _StrategyOutcome(True, {
            "type": "tool", "name": ctx.name,
            "message": f"scoop package {pkg} requires elevation to install",
            "install_state": "needs_elevation",
            # No runnable-by-us command: only the user can elevate. install_cmd
            # None keeps the item off the fix-all path (manual-attention only).
            "install_cmd": None,
            # cost: a package install fetches over the network, so it sorts
            # behind the local config fixes. Declared, not derived: these
            # descriptors carry no timeout for fix_queue.cost_of to read.
            "elevation": {"method": "command", "command": manual_cmd,
                          "os": ctx.current_os, "id": f"tool:{ctx.name}",
                          "label": f"Install {ctx.name}", "cost": "slow"},
            "agent_msg": (
                f"Installing {ctx.name} (scoop package {pkg}) needs "
                f"administrator rights, which a background hook must not "
                f"request; bootstrap deferred it into the fix queue."
            ),
            "plugin": ctx.plugin_name,
            "persist_across_sessions": True,
        })
    si = scoop_install(pkg, tool_name=ctx.name)
    # Scoop adds ~/scoop/shims to the user PATH on install; reflect that into
    # this already-running process so the re-check can resolve the binary.
    repair_path()
    recheck = _tool_check(ctx)
    if recheck.passed:
        return _record_resolved(ctx, recheck, f"installed `{pkg}` via scoop")
    if si.ok and si.path:
        # Resolvable on disk but not yet by bare name; record the shim path.
        tool_paths.record(None, ctx.name, si.path)
        ctx.tools_installed.append((ctx.name, f"installed `{pkg}` via scoop ({si.path})"))
        return _StrategyOutcome(True, None)
    ctx.action_entries.append(f"{ctx.prefix}{ctx.name}: scoop install failed - {si.message}")
    return _StrategyOutcome(True, {"type": "tool", "name": ctx.name, "message": si.message,
            "install_state": "scoop_failed", "install_cmd": None,
            "plugin": ctx.plugin_name})


def _strategy_brew(ctx):
    """Precedence 2b: brew fulfillment (macOS package manager). A `brew` value
    under install.<os> means "install via Homebrew" rather than a url/sha
    download or an opaque command. Terminal whenever it applies.

    Homebrew is NEVER auto-installed (ensure_brew is detect-only): a missing
    brew is a descriptive per-item failure, mirroring how scoop surfaces an
    unavailable manager. Only applies on macOS, where the canonical brew object
    is present at install.macos (ctx.brew_spec); on other hosts brew_spec is
    None and this falls through. Mirrors _strategy_scoop's shape."""
    spec = ctx.brew_spec
    if not spec:
        return _StrategyOutcome(False)
    label = spec.get("cask") or spec.get("formula") or ctx.name
    from .brew import (ensure_brew, brew_install, cask_root_requirement,
                       is_sudo_tty_failure)
    from .path_repair import repair_path
    eb = ensure_brew()
    if not eb.ok:
        ctx.action_entries.append(f"{ctx.prefix}{ctx.name}: brew unavailable - {eb.message}")
        # brew is missing while a brew-backed entry is pending: signal the
        # elevation queue to lead the macOS remediation script with the Homebrew
        # installer (strategy section 6). The official installer is interactive
        # and may sudo, so the engine never runs it -- one user-run step, then
        # brew entries install unattended next session. (This branch is
        # macOS-only: brew_spec is None off macOS.) The brew_failed item itself
        # re-checks and clears next session once brew exists.
        return _StrategyOutcome(True, {"type": "tool", "name": ctx.name, "message": eb.message,
                "install_state": "brew_failed", "install_cmd": None,
                "elevation": {"method": "brew_installer", "os": "macos"},
                "plugin": ctx.plugin_name})
    cask = spec.get("cask")
    if cask:
        # AHEAD of the attempt: a cask whose payload is a signed .pkg (or a
        # sudo installer script) is installed by Homebrew with `sudo
        # /usr/sbin/installer`. This hook has no TTY, so that attempt is
        # GUARANTEED to fail -- after a full download -- and dumps brew's whole
        # transcript into the failure message. Ask brew first and route the
        # cask to the elevation queue, where the user has a console.
        # cask_root_requirement fails open: an unknown cask installs inline
        # exactly as before, and the sudo/TTY signature below is the backstop.
        info = cask_root_requirement(cask)
        if info.needs_root:
            message = f"`{cask}` needs your password to install"
            ctx.action_entries.append(
                f"{ctx.prefix}{ctx.name}: {message} - queued for `bootstrap-fix`")
            return _StrategyOutcome(True, {
                "type": "tool", "name": ctx.name, "message": message,
                "install_state": "brew_failed", "install_cmd": None,
                "elevation": {"method": "brew_cask", "os": "macos",
                              "cask": cask, "reason": info.reason,
                              "caveats": info.caveats},
                "plugin": ctx.plugin_name})

    bi = brew_install(formula=spec.get("formula"), cask=cask, tap=spec.get("tap"))
    # brew links formulae into its prefix bin (already on PATH); reflect any
    # PATH change into this running process so the re-check can resolve it.
    repair_path()
    recheck = _tool_check(ctx)
    if recheck.passed:
        return _record_resolved(ctx, recheck, f"installed `{label}` via brew")
    if bi.ok and cask:
        # CASK ONLY: brew reported success but the tool doesn't resolve by our
        # check -- a GUI cask may have no CLI binary and no `check` command, so
        # there is nothing on PATH for the re-check to see. Trust brew's success
        # for casks alone. A FORMULA whose re-check fails (keg-only, broken
        # PATH) falls through to the brew_failed failure dict below -- the
        # re-check stays authoritative for anything that should resolve
        # (strategy section 8; mirrors scoop, which only trusts an actual shim).
        ctx.tools_installed.append((ctx.name, f"installed `{label}` via brew"))
        return _StrategyOutcome(True, None)
    if cask and is_sudo_tty_failure(bi.message):
        # AFTER the fact: the root requirement was not predictable from the
        # cask's artifacts, but sudo said plainly why it died. Suppress brew's
        # transcript -- it is download progress and a licence notice, not a
        # diagnosis -- and route the cask to the queue like the ahead-of-time
        # case. The env phase re-runs each session, so this converges too.
        message = f"`{cask}` needs your password to install"
        ctx.action_entries.append(
            f"{ctx.prefix}{ctx.name}: {message} - queued for `bootstrap-fix`")
        return _StrategyOutcome(True, {
            "type": "tool", "name": ctx.name, "message": message,
            "install_state": "brew_failed", "install_cmd": None,
            "elevation": {"method": "brew_cask", "os": "macos",
                          "cask": cask,
                          "reason": "Homebrew invoked `sudo` during the "
                                    "install and there was no terminal to "
                                    "read your password from",
                          "caveats": ""},
            "plugin": ctx.plugin_name})
    ctx.action_entries.append(f"{ctx.prefix}{ctx.name}: brew install failed - {bi.message}")
    return _StrategyOutcome(True, {"type": "tool", "name": ctx.name, "message": bi.message,
            "install_state": "brew_failed", "install_cmd": None,
            "plugin": ctx.plugin_name})


def _strategy_apt(ctx):
    """Precedence 2c: apt fulfillment (Ubuntu system package manager). An `apt`
    value under install.<os> means "install via apt-get" rather than a url/sha
    download or an opaque command. Terminal whenever it applies. Mirrors
    _strategy_scoop / _strategy_brew, and like them runs BEFORE url download
    (manager-over-download); apt/scoop/brew are mutually exclusive by OS (each
    reads only its own host's install value), so on Ubuntu ctx.apt_pkg is set and
    scoop_pkg/brew_spec are None.

    Elevation-aware (elevation policy, section 5): apt always needs root. When
    passwordless sudo is unavailable and we are not root, apt_install NEVER
    attempts the operation and reports needs_elevation; this strategy converts
    that into a persistent `needs_elevation` manual-attention failure carrying an
    `elevation` descriptor so a later step can accumulate every deferred op into
    ONE remediation script. Accumulation is NOT done here.

    Unlike brew's cask leniency, there is NO trust-despite-failed-recheck for
    apt: apt packages install real binaries/services, so the post-install
    re-check stays authoritative -- a package apt claims to have installed but
    that still does not resolve is an apt_failed failure."""
    pkg = ctx.apt_pkg
    if not pkg:
        return _StrategyOutcome(False)
    from .apt import apt_install
    from .path_repair import repair_path
    ai = apt_install(pkg)
    if ai.needs_elevation:
        manual_cmd = f"sudo apt-get install -y {pkg}"
        # rule5-exempt: the apt command IS the payload -- the user retypes it
        ctx.action_entries.append(
            f"{ctx.prefix}{ctx.name}: needs elevation - passwordless sudo "
            f"unavailable; run: {manual_cmd}"
        )
        return _StrategyOutcome(True, {
            "type": "tool", "name": ctx.name,
            "message": ai.message,
            "install_state": "needs_elevation",
            # No runnable-by-us command: only the user can elevate. install_cmd
            # None keeps the item off the fix-all path (manual-attention only).
            "install_cmd": None,
            # Structured elevation descriptor for the (later) elevation queue:
            # method identifies the backend, package is what `apt-get install`
            # needs, os disambiguates when the queue emits per-OS scripts.
            "elevation": {"method": "apt", "package": pkg, "os": ctx.current_os},
            "agent_msg": (
                f"Installing {ctx.name} needs root, but passwordless sudo is not "
                f"available on this machine (sudo -n failed) and bootstrap is not "
                f"running as root. Run `{manual_cmd}`, then type 'fix-all' (or "
                f"re-run bootstrap) to confirm it resolved."
            ),
            "plugin": ctx.plugin_name,
            "persist_across_sessions": True,
        })
    # apt installs into system dirs already on PATH; repair_path for parity with
    # the other managers so any late PATH change is visible to the re-check.
    repair_path()
    recheck = _tool_check(ctx)
    if recheck.passed:
        return _record_resolved(ctx, recheck, f"installed `{pkg}` via apt")
    # Re-check failed: either the install errored, or the backend reported the
    # package present (apt install, or the dpkg already-installed guard) but the
    # tool still does not resolve (wrong check/binary name -- a manifest bug).
    # ai.message names the actual reporter, so the wording stays accurate for both.
    msg = ai.message if not ai.ok else (
        f"{ai.message}, but it still does not resolve "
        f"(check the entry's `check`/binary name)"
    )
    ctx.action_entries.append(f"{ctx.prefix}{ctx.name}: apt install failed - {msg}")
    return _StrategyOutcome(True, {"type": "tool", "name": ctx.name, "message": msg,
            "install_state": "apt_failed", "install_cmd": None,
            "plugin": ctx.plugin_name})


def _strategy_url_download(ctx):
    """Precedence 3: prefer downloading our own copy to ~/.local/bin over
    shelling out to a system package manager. See tool-resolution-redesign.md.
    On failure this logs and FALLS THROUGH to the install command (legacy
    fall-through preserved)."""
    download_def = ctx.download_def
    if not (download_def and download_def.get("url") and download_def.get("sha256")):
        return _StrategyOutcome(False)
    from .downloader import download_and_install
    dl = download_and_install(
        ctx.name,
        download_def["url"],
        download_def["sha256"],
        binary_name=download_def.get("binary_name"),
        archive_path=download_def.get("archive_path"),
        archive_type=download_def.get("archive_type"),
    )
    if dl.ok:
        from .path_repair import repair_path
        repair_path()
        recheck = _tool_check(ctx)
        if recheck.passed:
            return _record_resolved(ctx, recheck, f"downloaded to {dl.path}")
        message = f"download completed, but re-check failed: {recheck.message}"
        ctx.action_entries.append(f"{ctx.prefix}{ctx.name}: download failed - {message}")
        return _StrategyOutcome(True, {
            "type": "tool", "name": ctx.name, "message": message,
            "install_state": "download_failed", "install_cmd": None,
            "plugin": ctx.plugin_name,
        })
    ctx.action_entries.append(f"{ctx.prefix}{ctx.name}: download failed - {dl.message}")
    # Fall through to legacy install fallback.
    return _StrategyOutcome(False)


def _strategy_install_command(ctx):
    """Precedence 4 (final fallback): run the OS install command and re-check
    regardless of exit code, or handle the "manual" sentinel.

    The "manual" sentinel (dependency-philosophy.md) means there is no
    unattended installer for this OS: bootstrap verifies the tool resolves on
    PATH but never tries to install it. Treat it as a manual-attention item --
    do NOT execute "manual" as a shell command (it just fails with
    "command not found", surfacing a bogus install_failed every session).

    Always terminal: returns None on a successful re-check or the failure dict
    otherwise."""
    result = ctx.result
    install_state = "no_install_cmd"
    install_output = ""
    if result.install_cmd == "manual":
        install_state = "manual_install"
    elif result.install_cmd and ctx.elevated and not _privileges_available(ctx.current_os):
        # Elevated command + missing privileges: DEFER, never attempt (a
        # background hook must not sudo / trigger UAC). The op is queued for the
        # per-OS remediation script via this descriptor, and surfaced as a
        # persistent needs_elevation item -- mirroring _strategy_apt. When
        # privileges ARE available (or the command is not elevated -- N2/N3) this
        # branch is skipped and the command runs directly, unchanged.
        manual_cmd = result.install_cmd
        # rule5-exempt: the install command IS the payload -- the user retypes it
        ctx.action_entries.append(
            f"{ctx.prefix}{result.subject}: needs elevation - run: {manual_cmd}"
        )
        return _StrategyOutcome(True, {
            "type": "tool", "name": result.subject,
            "message": f"{result.subject} install requires elevation: {manual_cmd}",
            "install_state": "needs_elevation",
            "install_cmd": None,
            # cost: an OS install command downloads -- see the scoop strategy.
            "elevation": {"method": "command", "command": manual_cmd,
                          "os": ctx.current_os, "id": f"tool:{result.subject}",
                          "label": f"Install {result.subject}", "cost": "slow"},
            "agent_msg": (
                f"Installing {result.subject} needs elevated privileges, which a "
                f"background hook must not request; bootstrap deferred it into "
                f"the fix queue."
            ),
            "plugin": ctx.plugin_name,
            "persist_across_sessions": True,
        })
    elif result.install_cmd:
        from .tool_check import INSTALL_TIMEOUT_SECONDS, run_install
        from .path_repair import repair_path
        install_spec = ctx.install[ctx.current_os]
        if "timeout" in install_spec:
            timeout = install_spec["timeout"]
            if type(timeout) is not int or not 1 <= timeout <= INSTALL_TIMEOUT_SECONDS:
                message = (f"install.{ctx.current_os}.timeout must be a whole number of seconds "
                           f"from 1 to {INSTALL_TIMEOUT_SECONDS}")
                ctx.action_entries.append(f"{ctx.prefix}{result.subject}: FAILED - {message}")
                return _StrategyOutcome(True, {
                    "type": "tool", "name": result.subject, "message": message,
                    "install_cmd": None, "plugin": ctx.plugin_name,
                })
            ok, install_output = run_install(result.install_cmd, timeout=timeout)
        else:
            ok, install_output = run_install(result.install_cmd)
        # Re-check regardless of the installer's exit code: a non-zero exit can
        # mean "already installed / no upgrade available" (winget 43), which is
        # success from our standpoint. repair_path() first so a registry PATH
        # update from the installer is visible to this already-running process.
        repair_path()
        recheck = _tool_check(ctx)
        if recheck.passed:
            verb = "via" if ok else "already present after"
            return _record_resolved(ctx, recheck, f"{verb} `{result.install_cmd}`")
        # Re-check failed: distinguish "installer ran but we still can't find it"
        # from "installer itself errored".
        # When the entry has its own `check`, that check ran in the re-check and
        # still fails: that is not a PATH problem, so it gets its own state (its
        # advice must not tell anyone to look for the binary).
        if ok and ctx.check_cmd:
            install_state = "check_failed_after_install"
        else:
            install_state = "installed_but_path_stale" if ok else "install_failed"

    # Keep the full diagnostic in the event record and let the terminal
    # summary show an excerpt. Hook display lines stay short.
    install_detail = ({"install_cmd": result.install_cmd,
                       "install_output": install_output}
                      if install_output else None)
    # A python-not-found install carries the interpreter hint on the log line
    # and in the failure message (python_hint_for_output; empty otherwise).
    failure_message = _with_python_hint(result.message, install_output)
    if install_state in ("installed_but_path_stale", "check_failed_after_install"):
        failure_message = _with_python_hint(f"install succeeded, but {recheck.message}", install_output)
        if install_state == "check_failed_after_install":
            # The entry's own check ran in the re-check and still fails: say so
            # and show why. PATH / installPath advice would be wrong here.
            from .tool_check import CHECK_FAILED_MESSAGE
            check_detail = recheck.message.removeprefix(CHECK_FAILED_MESSAGE)
            installed_line = (f"{ctx.prefix}{result.subject}: install succeeded but its check "
                              f"command still fails{check_detail}")
        else:
            installed_line = (f"{ctx.prefix}{result.subject}: install succeeded but binary not findable afterward "
                              f"(add an installPath hint, or a download recipe to fetch our own copy)")
        _append_detail(
            ctx.action_entries,
            _with_python_hint(installed_line, install_output),
            detail=install_detail,
        )
    elif install_state == "install_failed":
        failure_message = _with_python_hint("install command failed", install_output)
        _append_detail(
            ctx.action_entries,
            _with_python_hint(
                f"{ctx.prefix}{result.subject}: install command failed - `{result.install_cmd}`",
                install_output),
            detail=install_detail,
        )
    elif install_state == "manual_install":
        # Say what we OBSERVED (could not resolve it), never what we inferred
        # (that it is absent). A private copy the resolver cannot see is not an
        # absent tool: the Claude Code VS Code extension ships a bundled `claude`
        # and deliberately keeps it off PATH, so asserting "not installed" told a
        # user staring at a running Claude to go install Claude -- advice that was
        # both false and useless. The distinction costs one word and is the
        # difference between a report and a fabrication.
        _append_detail(
            ctx.action_entries,
            f"{ctx.prefix}{result.subject}: could not be resolved -- manual install required "
            f"(no unattended installer for this OS); install it and ensure it's on PATH",
            display=f"{result.subject}: manual install needed",
        )
    else:
        ctx.action_entries.append(f"{ctx.prefix}{result.subject}: FAILED - {result.message}")

    return _StrategyOutcome(True, {
        "type": "tool",
        "name": result.subject,
        "message": failure_message,
        "install_state": install_state,
        # manual_install carries no runnable command — null it so the item is
        # classified manual-attention (not fix-all eligible) downstream.
        # check_failed_after_install likewise: the install ran, rerunning it is not the fix.
        "install_cmd": (None if install_state in ("manual_install", "check_failed_after_install")
                        else result.install_cmd),
        "plugin": ctx.plugin_name,
        **({"install_output": install_output} if install_output else {}),
    })


# Ordered install-strategy dispatch table. Precedence is significant: skip
# (not-applicable-on-this-OS sentinel, beats everything incl. resolve and a
# same-OS download) -> resolve/link -> scoop (Windows) -> brew (macOS) -> apt
# (Ubuntu) -> url download (download.url+sha256) -> install command (re-check
# regardless of exit code, + manual sentinel). scoop, brew, and apt are mutually
# exclusive by OS (each reads only its own host's install value) and all run
# BEFORE url download, matching the per-OS method ladder ("scoop > download",
# "brew > download", "apt > download"); the pre-existing strategies keep their
# relative order (resolve -> scoop -> url -> install), with brew then apt
# inserted next to scoop. Each function takes the shared _ToolEntryCtx and
# returns a _StrategyOutcome; the dispatcher returns the first terminal
# outcome's ``failure``. install_command is always terminal, so the loop always
# resolves.
_INSTALL_STRATEGIES = (
    _strategy_skip,
    _strategy_requires,
    _strategy_resolve,
    _strategy_scoop,
    _strategy_brew,
    _strategy_apt,
    _strategy_url_download,
    _strategy_install_command,
)


def _normalize_tool_entry(tool_def, current_os):
    """Canonicalize legacy tool-entry spellings IN MEMORY (never on disk).

    The single manifest-normalization choke point: every tool entry -- from the
    layered user/project manifest, a per-plugin manifest, or engine self-setup --
    flows through _process_tool_entry, which calls this first, so downstream
    strategies (_ToolEntryCtx and the _INSTALL_STRATEGIES table) consume ONE
    canonical form. Legacy spellings stay backwards-READABLE; the input dict is
    NOT mutated (manifests may be shared / re-processed), and nothing is written
    back to the JSON files on disk.

    Normalizations, per analysis-dividing-line.md section 4 (4.2/4.5):

      1. install.<os> string -> {"command": <s>, "elevated": false} (the opaque
         command object). The "manual" sentinel is preserved as
         {"command": "manual", "elevated": false}; downstream still keys on the
         command string == "manual", so its manual-attention semantics are intact.
         The "skip" sentinel (not applicable on this OS) canonicalizes to
         {"skip": true} instead -- the skip strategy short-circuits the entry
         for that OS (design-os-not-applicable.md ruling). `elevated` is carried
         but not yet acted on (the elevation queue is a later step); any other
         bare string is exactly {"command": s, "elevated": false}.

         install itself may ALSO be a bare string rather than a per-OS dict --
         one command for every OS, the shape manifest_lint.py's
         isinstance(install, str) branch already documents and lints. The only
         downstream reader of `install` is _ToolEntryCtx, and it only ever
         consults install.get(current_os) (scoop_pkg/brew_spec/apt_pkg/elevated
         all key off the SAME os_spec); a top-level string is therefore
         canonicalized under `current_os` alone, through the identical
         skip-before-generic rule above.

      2. download.<os[-arch]>.scoop (the legacy, deprecated-but-read spelling) ->
         install.<os>.scoop (the canonical structured location). Only the entry
         _resolve_download_def would pick for THIS host is promoted, so per-arch
         behavior is unchanged. Scoop takes precedence over any command already
         at install.<os> -- this matches the dispatch order (the scoop strategy
         runs before the install-command strategy), which is load-bearing for
         entries that declare both (e.g. p4-kit: install.windows "manual" +
         download.scoop -> scoop wins).

    Returns a shallow-cloned tool_def with canonical `install` / `download`.
    """
    if not isinstance(tool_def, dict):
        return tool_def

    # 1. string install values -> opaque command objects (all OS keys, so the
    #    canonical shape is uniform regardless of which host runs). The "skip"
    #    sentinel ("not applicable on this OS") is special-cased BEFORE the
    #    generic string->command rule: it canonicalizes to {"skip": true},
    #    never to {"command": "skip"} (design-os-not-applicable.md ruling).
    install = {}
    raw_install = tool_def.get("install", {})
    if isinstance(raw_install, str):
        # Bare-string install: no per-OS dict was declared at all, so there is
        # no set of os_key/val pairs to walk -- apply the same skip-before-
        # generic rule once, keyed to THIS host (the only key any downstream
        # reader consults; see the docstring note above).
        if raw_install == "skip":
            install[current_os] = {"skip": True}
        else:
            install[current_os] = {"command": raw_install, "elevated": False}
    else:
        for os_key, val in raw_install.items():
            if val == "skip":
                install[os_key] = {"skip": True}
            elif isinstance(val, str):
                install[os_key] = {"command": val, "elevated": False}
            else:
                install[os_key] = val

    new_tool = dict(tool_def)

    # 2. legacy download.scoop -> canonical install.<os>.scoop (host-resolved).
    download = tool_def.get("download", {})
    resolved_dl = _resolve_download_def(download, current_os)
    existing_os_install = install.get(current_os)
    if (isinstance(resolved_dl, dict) and resolved_dl.get("scoop")
            and not (isinstance(existing_os_install, dict)
                     and existing_os_install.get("skip"))):
        # scoop precedence over any command spelled at install.<os> -- but the
        # skip sentinel (checked above) beats everything, including a same-OS
        # download (design-os-not-applicable.md). Merge rather than replace
        # wholesale, so a sibling "elevated" flag on the download side (e.g.
        # {"scoop": "bucket/pkg", "elevated": true} for an admin-gated Scoop
        # manifest) survives the promotion.
        scoop_val = {"scoop": resolved_dl["scoop"]}
        if resolved_dl.get("elevated"):
            scoop_val["elevated"] = True
        install[current_os] = scoop_val
        # Strip scoop out of the download block so canonical form owns it and no
        # downstream code reads scoop from `download` again.
        new_download = {}
        for k, v in download.items():
            if isinstance(v, dict) and "scoop" in v:
                v = {kk: vv for kk, vv in v.items() if kk != "scoop"}
            new_download[k] = v
        new_tool["download"] = new_download

    new_tool["install"] = install
    return new_tool


def _process_tool_entry(tool_def, current_os, data_dir, prefix, action_entries,
                        ok_entries, tools_installed, plugin_name,
                        machine_resolver=None):
    """Resolve one tool entry: check -> link-to-PATH -> download -> install.

    Shared by _process_self_setup and _process_manifest. Mutates
    action_entries / ok_entries / tools_installed in place. Returns a failure
    dict, or None on success.

    Dispatches the ordered _INSTALL_STRATEGIES table; each strategy shares the
    (_ToolEntryCtx) -> _StrategyOutcome contract. Precedence and behavior are
    identical to the former inline branches:
      - resolve: check_tool() via installPath candidates / `check` cmd / which;
        if resolved, record the path and link its dir onto PATH (philosophy P4).
      - scoop / brew / url download / install command run in order on a miss. After
        ANY install attempt the tool is re-checked regardless of the
    installer's exit code -- installers exit non-zero for "already installed
        / no upgrade" (winget 43), so the re-check, not the exit code, decides
        presence. A failed url download falls through to the install command.

    ``data_dir`` is accepted for call-site symmetry; tool paths are recorded
    against the canonical bootstrap data dir (record(None, ...)).

    ``machine_resolver`` is the phase-shared lazy identity lookup for the
    `requires` strategy (env_manifest.MachineRequiresResolver); callers that
    never see `requires` entries may omit it (the strategy then builds its
    own over the user env.json layers).
    """
    if not isinstance(tool_def, dict):
        # A layered manifest's "tools": ["uv"] shape (a bare name, not an
        # object) must be a per-item failure, never an exception that aborts
        # the whole pass -- every other list section guards shape first.
        action_entries.append(
            f"{prefix}tool entry: FAILED - malformed entry (expected an "
            f"object with a 'name', got {tool_def!r})"
        )
        return {
            "type": "tool",
            "name": None,
            "message": f"malformed tool entry: {tool_def!r}",
            "install_state": "malformed_entry",
            "install_cmd": None,
            "plugin": plugin_name,
        }
    tool_def = _normalize_tool_entry(tool_def, current_os)
    ctx = _ToolEntryCtx(tool_def, current_os, prefix, action_entries,
                        ok_entries, tools_installed, plugin_name,
                        machine_resolver=machine_resolver)
    for strategy in _INSTALL_STRATEGIES:
        outcome = strategy(ctx)
        if outcome.terminal:
            return outcome.failure
    return None


def _process_path_entries(path_entries, prefix, action_entries, ok_entries):
    """Check/remediate PATH entries (consolidate adds into one line).

    Shared by _process_self_setup and the manifest path_entries phase
    (previously two near-identical copies). Also prepends each entry to the
    current process PATH so subsequent phases this run can find tools there.
    Comparison uses normcase+normpath — on Windows, case-differing spellings
    of an already-present entry must not re-prepend every phase (B16).
    """
    from .path_check import (
        add_path_to_shell_config,
        check_path_entry,
        check_path_entry_persistence,
        normalize_path_for_compare,
    )

    def _prepend_live(expanded):
        current_path = os.environ.get("PATH", "")
        norm = [normalize_path_for_compare(d) for d in current_path.split(os.pathsep)]
        if normalize_path_for_compare(expanded) not in norm:
            os.environ["PATH"] = expanded + os.pathsep + current_path

    paths_added = []
    for path_entry in path_entries:
        expanded = os.path.expanduser(path_entry)
        live_result = check_path_entry(path_entry)
        persistence_result = check_path_entry_persistence(path_entry)
        persistence_was_present = persistence_result.passed
        remediation_message = persistence_result.message
        if not persistence_result.passed:
            ok, remediation_message = add_path_to_shell_config(path_entry)
            if ok:
                persistence_result = check_path_entry_persistence(path_entry)
                ok = persistence_result.passed
                if not ok:
                    remediation_message = persistence_result.message
            if not ok:
                _prepend_live(expanded)
                action_entries.append(
                    f"{prefix}PATH {live_result.subject}: FAILED - "
                    f"{remediation_message}"
                )
                continue

        # Live-process PATH prepend happens regardless of the writer's
        # outcome, so subsequent phases this run can still find things there.
        _prepend_live(expanded)
        live_recheck = check_path_entry(path_entry)
        if not live_recheck.passed:
            action_entries.append(
                f"{prefix}PATH {live_result.subject}: FAILED - persisted but "
                f"still not resolving ({live_recheck.message})"
            )
        elif live_result.passed and persistence_was_present:
            ok_entries.append(
                f"{prefix}PATH {live_result.subject}: ok - "
                f"{live_result.message}; {persistence_result.message}"
            )
        else:
            paths_added.append((live_result.subject, remediation_message))

    if paths_added:
        action_entries.append(f"{prefix}PATH added: {_join_items(paths_added)}")


def _process_venv_def(venv_def, data_dir, plugin_root, prefix, label, action_entries,
                      ok_entries, failures, plugin_name, failure_type="venv",
                      failure_plugin=None, always_sync=False, extras=(),
                      quiet_entries=None, released_ledger=None, sync_timeout=None):
    """Run the shared ensure_venv flow and route its outcome to the entry lists.

    One wrapper for all three venv call sites (self-setup, manifest, project
    venv); `label` is the log-entry noun ("venv" / "project_venv"). Detailed
    sync commands and diagnostics are quiet entries. A successful remediation
    emits one short action summary, and a failure emits one short display label.

    `released_ledger` is the path of the marketplace's data/package-targets.json;
    only the per-plugin manifest venv passes it (see `_released_ledger_path`).

    `sync_timeout` is the `uv sync` timeout in seconds; None keeps
    ensure_venv's default (UV_SYNC_TIMEOUT_SECONDS). Only project_venv passes
    one, because a project's first sync can download several GB of wheels.
    """
    from .venv_check import ensure_venv

    sync_kwargs = {} if sync_timeout is None else {"sync_timeout": sync_timeout}
    result, venv_entries = ensure_venv(
        plugin_root, os.path.join(data_dir, ".venv"),
        extras=extras,
        check_imports=venv_def.get("check_imports", []),
        always_sync=always_sync,
        released_ledger=released_ledger,
        **sync_kwargs,
    )
    quiet_entries = [] if quiet_entries is None else quiet_entries
    summary = None
    for entry in venv_entries:
        if entry in ("created", "re-synced"):
            summary = entry
        else:
            quiet_entries.append(f"{prefix}{label}: {entry}")
    if result.passed:
        if venv_entries:
            summary = summary or "re-synced"
            _append_detail(
                action_entries,
                f"{prefix}{label}: {summary}",
                display=f"{prefix}{label}: {summary}",
            )
        ok_entries.append(f"{prefix}{label}: ok - {result.message}")
    else:
        _append_detail(
            action_entries,
            f"{prefix}{label}: FAILED - {result.message}",
            display=f"{prefix}{label}: " + getattr(result, "display", "FAILED"),
        )
        failures.append({
            "type": failure_type,
            "message": result.message,
            "remediation_cmd": result.remediation_cmd,
            "plugin": failure_plugin or plugin_name,
        })
    return result


def _process_dead_path_entries(data_dir, prefix, ok_entries):
    """Detect dead Windows User PATH entries; defer their removal to fix-all.

    DETECT ONLY. Deleting PATH entries is destructive with no undo, so it never
    happens as a side effect of a background SessionStart hook -- it goes in the
    fix queue, where the user consents to it (and can read the exact entries in
    queue.json first). This is the one queued operation that needs no privilege;
    it is queued for consent, not for elevation.

    OPPORTUNISTIC: pruning is housekeeping, not a blocker, so the descriptor is
    flagged `opportunistic` -- it rides the fix queue whenever something that
    genuinely needs the runner is also queued, but a queue containing only this
    task surfaces no nag at all (see _elevation_step). The finding still logs
    every session and the queue/shim stay on disk for a user who wants to run
    the prune by hand.

    Silent when clean (an ok entry), a persistent failure when not: the item
    must survive a declined fix-all, so it re-offers (when something actionable
    is alongside it) next session instead of being detected once and forgotten.
    The scan itself is cached on a PATH hash -- see bootstrap_lib.path_prune
    for why caching the RESULT rather than "already reported" is what makes
    that work.

    Returns a failure dict, or None when there is nothing to prune.
    """
    from .path_prune import scan, stamp_path

    dead = scan(data_dir)
    if dead is None:
        # No verdict: nothing to read (not Windows, or the registry is
        # off-limits). Say nothing rather than report a check that never ran as
        # a check that passed.
        return None
    if not dead:
        ok_entries.append(f"{prefix}User PATH: no dead entries")
        return None

    count = len(dead)
    noun = "entry" if count == 1 else "entries"
    ok_entries.append(
        f"{prefix}User PATH: {count} dead {noun} (queued opportunistically; "
        f"prunes when a real fix needs the runner)"
    )
    return {
        "type": "path_prune",
        "name": "dead-path-entries",
        "message": (
            f"Windows User PATH has {count} dead {noun} (directories that no "
            f"longer exist)"
        ),
        "elevation": {
            "method": "path_prune",
            "os": "windows",
            "id": "path_prune",
            "label": f"Remove {count} dead PATH {noun}",
            "entries": dead,
            "backup": os.path.join(os.path.dirname(stamp_path(data_dir)),
                                   "path_backup.txt"),
            "opportunistic": True,
        },
        "agent_msg": (
            f"The Windows User PATH has {count} dead {noun} pointing at "
            f"directories that no longer exist. Bootstrap deferred the removal "
            f"into the fix queue rather than doing it unasked -- deleting PATH "
            f"entries is destructive. The exact entries are listed in the "
            f"queue file."
        ),
        "plugin": "bootstrap",
        "persist_across_sessions": True,
    }


def _process_self_setup(self_setup, current_os, data_dir, plugin_root, action_entries,
                        ok_entries, plugin_name="bootstrap", quiet_entries=None):
    """Process engine self-setup: tools, path_entries, venv.

    Only these 3 phases — the minimum needed to make the engine runnable.
    Always runs `uv sync` to keep the venv current (~100ms no-op when up to date).
    Returns list of failures.
    """
    failures = []
    p = "[bootstrap-setup] "

    # Check tools (consolidate installs into one line; failures stay per-line)
    tools_installed = []
    for tool_def in self_setup.get("tools", []):
        failure = _process_tool_entry(
            tool_def, current_os, data_dir, p,
            action_entries, ok_entries, tools_installed, plugin_name=plugin_name,
        )
        if failure:
            failures.append(failure)

    if tools_installed:
        _append_detail(
            action_entries,
            f"{p}tools installed: {_join_items(tools_installed)}",
            display=f"{p}tools installed: {_join_names(tools_installed)}",
        )

    # Check path entries (consolidate adds into one line)
    _process_path_entries(self_setup.get("path_entries", []), p, action_entries, ok_entries)

    # Dead User PATH entries (Windows). AFTER the adds above: those can add an
    # entry whose directory does not exist yet, and scanning first would report
    # it as dead in the same breath that bootstrap created it.
    prune_failure = _process_dead_path_entries(data_dir, p, ok_entries)
    if prune_failure:
        failures.append(prune_failure)

    # Check for Python stubs shadowing the standalone python (Windows-only check)
    stub_def = self_setup.get("python_stub_check")
    if stub_def:
        from .python_stub_check import check_python_stub, write_fix_script
        good_python_dir = stub_def.get("good_python_dir", "~/.local/share/python-standalone/python")
        stub_markers = stub_def.get("stub_markers", ["WindowsApps"])
        script_output_dir = stub_def.get("script_output_dir", "~/Desktop")

        stub_result = check_python_stub(good_python_dir, stub_markers)
        if stub_result.passed:
            ok_entries.append(f"{p}python stub: ok - {stub_result.message}")
        else:
            ok_write, write_msg, script_path = write_fix_script(good_python_dir, script_output_dir)
            if ok_write:
                # User-visible action entry (also written into the bootstrap log)
                _append_detail(
                    action_entries,
                    f"{p}python stub: detected {stub_result.bad_python}; "
                    f"wrote fix script to {script_path}",
                    display=f"{p}python stub: fix script written",
                )
                # Focused user-facing and Claude-facing messages.
                user_msg = (
                    "Claude needs your help! Run the fix_python_path script that is on "
                    "your desktop as administrator to make python accessible to Claude."
                )
                agent_msg = (
                    "A Microsoft Store Python stub is shadowing the standalone Python "
                    "that plugins-kit installed, blocking Claude's access to a working "
                    f"python.exe. Detected stub at: {stub_result.bad_python}. A fix script "
                    f"has been written to the user's desktop at {script_path}. The user "
                    "must double-click it (it self-elevates via UAC) or right-click and "
                    "choose 'Run as administrator'. The script prepends the standalone "
                    "Python directory to the System PATH and then deletes itself. After "
                    "the user runs it successfully, they need to start a new Claude Code "
                    "session for the new System PATH to take effect. If the user asks for "
                    "help, walk them through these steps. Do NOT attempt to run the script "
                    "yourself — it requires interactive UAC consent."
                )
                failures.append({
                    "type": "python_stub",
                    "name": "python_stub",
                    "user_msg": user_msg,
                    "agent_msg": agent_msg,
                    "message": user_msg,  # legacy field for general consumers
                    "bad_python": stub_result.bad_python,
                    "script_path": script_path,
                    "plugin": "bootstrap",
                    "persist_across_sessions": True,
                })
            else:
                _append_detail(
                    action_entries,
                    f"{p}python stub: detected {stub_result.bad_python}, "
                    f"could not write fix script: {write_msg}",
                    display=f"{p}python stub: fix script FAILED",
                )
                user_msg = (
                    "Claude needs your help! A bad python is shadowing the standalone "
                    f"python plugins-kit installed, and the fix script could not be "
                    f"written automatically. Manually prepend {stub_result.good_python_dir} "
                    "to your System PATH."
                )
                agent_msg = (
                    f"A Microsoft Store Python stub at {stub_result.bad_python} is shadowing "
                    f"the standalone Python, and the fix script could not be written: "
                    f"{write_msg}. The user must manually prepend "
                    f"{stub_result.good_python_dir} to their System PATH (Windows Settings -> "
                    "Edit the system environment variables -> Environment Variables -> System "
                    "variables -> Path -> New -> move to top), then start a new Claude Code "
                    "session."
                )
                failures.append({
                    "type": "python_stub",
                    "name": "python_stub",
                    "user_msg": user_msg,
                    "agent_msg": agent_msg,
                    "message": user_msg,
                    "bad_python": stub_result.bad_python,
                    "script_path": None,
                    "plugin": "bootstrap",
                    "persist_across_sessions": True,
                })

    # Check venv — always run uv sync to keep deps current (~100ms no-op when up to date)
    venv_def = self_setup.get("venv")
    if venv_def:
        _process_venv_def(
            venv_def, data_dir, plugin_root, p, "venv",
            action_entries, ok_entries, failures,
            plugin_name=plugin_name, failure_plugin="bootstrap", always_sync=True,
            extras=venv_def.get("extras", []),
            quiet_entries=quiet_entries,
        )

    return failures


def _resolve_project_subdir(project_dir, subdir, label):
    """Resolve an optional project-relative subdir with REALPATH containment.

    Shared by _process_project_venv and _process_project_npm: ``subdir``
    becomes both the uv-sync/npm working directory and the .venv/node_modules
    parent. An absolute subdir, or one that resolves outside project_dir, is
    a descriptive per-item failure (fail fast; no fallback to the root).

    Uses realpath rather than abspath. A lexical (abspath-only) check is
    fooled by a symlink INSIDE the project that points somewhere else: the
    subdir is lexically contained, passes an abspath check, and uv/npm then
    write into the symlink's target -- outside the project entirely.

    Returns (target_dir, None) on success, or (project_dir, failure_dict) on
    a rejected subdir. ``label`` becomes the failure's "type" (e.g.
    "project_venv" / "project_npm") so each caller's failure shape is
    unchanged.
    """
    if not subdir:
        return project_dir, None
    root = os.path.realpath(project_dir)
    resolved = os.path.realpath(os.path.join(root, subdir))
    if os.path.isabs(subdir) or not (
        resolved == root or resolved.startswith(root + os.sep)
    ):
        msg = (
            f"subdir {subdir!r} must be a relative path inside the project "
            f"(it resolves to {resolved}, outside {root})"
        )
        return project_dir, {
            "type": label,
            "message": msg,
            "remediation_cmd": None,
            "plugin": "config",
        }
    return resolved, None


def _normalize_project_shared_lib_imports(venv_def):
    """Validate and normalize ``project_venv.shared_lib_imports``.

    Accepts a list whose items are each a non-empty library name string or a
    ``{"name": <str>, "marketplace": <str, optional>}`` object (no other keys).
    Returns ``(entries, failures)``: ``entries`` is a list of
    ``{"name", "marketplace"}`` dicts (``marketplace`` None when unqualified),
    deduplicated by ``(name, marketplace)`` in first-seen order; a qualified
    entry supersedes an unqualified entry of the same name. Every
    malformed item adds one descriptive failure (attributed to ``config``,
    type ``project_venv``); valid items are still returned.
    """
    raw = venv_def.get("shared_lib_imports") if isinstance(venv_def, dict) else None
    if raw is None:
        return [], []

    def _fail(msg):
        return {
            "type": "project_venv",
            "message": f"shared_lib_imports {msg}",
            "remediation_cmd": None,
            "plugin": "config",
            # Reported, but the venv is still usable: see Step 3d.
            "blocks_venv": False,
        }

    if not isinstance(raw, list):
        return [], [_fail(
            f"must be a list of library names or {{name, marketplace}} "
            f"objects, got {type(raw).__name__}")]

    entries, failures, seen = [], [], set()
    for i, item in enumerate(raw):
        name = marketplace = None
        problem = None
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict):
            extra = sorted(set(item) - {"name", "marketplace"})
            name = item.get("name")
            marketplace = item.get("marketplace")
            if extra:
                problem = f"has unknown key(s) {extra}"
            elif not isinstance(name, str):
                problem = "needs a string 'name'"
            elif marketplace is not None and (
                    not isinstance(marketplace, str) or not marketplace.strip()):
                problem = "'marketplace' must be a non-empty string when present"
        else:
            problem = (f"must be a string or a {{name, marketplace}} object, "
                       f"got {type(item).__name__}")
        if problem is None and not name.strip():
            problem = "has an empty library name"
        elif problem is None and not name.isidentifier():
            # A library name is the IMPORT name of a top-level Python package:
            # the resolver joins it into <data_root>/<mkt>/_shared_libs/<name>/<name>
            # and link_shared_lib writes <purelib>/<name>.pth and runs
            # `import <name>`. A name that is not an identifier (a path such as
            # "../x", a dotted "pkg.sub", a hyphenated name) could never have
            # been importable, so refusing it rejects nothing that could have
            # worked -- and it keeps the name out of every path join. Do not
            # loosen this to "non-empty".
            problem = (f"has library name {name!r}, which is not a valid Python "
                       f"identifier (a library name is the import name of a "
                       f"top-level package; dotted and path-like names are not "
                       f"accepted)")
        if problem:
            failures.append(_fail(f"entry [{i}] {item!r} {problem}"))
            continue
        key = (name, marketplace)
        if key not in seen:
            seen.add(key)
            entries.append({"name": name, "marketplace": marketplace})
    # A qualified entry supersedes its bare twin: resolving the bare one could
    # report "ambiguous" for a library the qualified entry already links.
    qualified = {e["name"] for e in entries if e["marketplace"] is not None}
    entries = [e for e in entries
               if e["marketplace"] is not None or e["name"] not in qualified]
    return entries, failures


def _process_project_venv(venv_def, project_dir, quiet_entries=None):
    """Process project_venv: ensure the project's own .venv is ready.

    Unlike the plugin venv (which lives in data_dir), this targets the
    project's own pyproject.toml. By default that is the project root
    (<project_dir>/pyproject.toml -> <project_dir>/.venv); an optional
    'subdir' names a project-relative subdirectory that becomes BOTH the
    uv-sync project target and the .venv parent
    (<project_dir>/<subdir>/pyproject.toml -> <project_dir>/<subdir>/.venv)
    -- for layouts like env-config's python/ package dir. A subdir that is
    absolute or resolves outside project_dir is a descriptive failure (fail
    fast; no fallback to the root).

    Args:
        venv_def: Dict with optional 'subdir' (str), 'extras' (list), and
            'check_imports' (list).
        project_dir: Absolute path to the project root.

    Returns:
        (action_entries, ok_entries, failures) tuple.
    """
    action_entries = []
    ok_entries = []
    failures = []

    # A malformed shared_lib_imports is reported whether or not the venv
    # syncs: the declaration is wrong regardless of the project's state.
    _entries, import_failures = _normalize_project_shared_lib_imports(venv_def)
    for failure in import_failures:
        _append_detail(
            action_entries,
            f"project_venv: FAILED - {failure['message']}",
            display="project_venv: FAILED - bad shared_lib_imports",
        )
        failures.append(failure)

    target_dir, failure = _resolve_project_subdir(
        project_dir, venv_def.get("subdir"), "project_venv")
    if failure:
        _append_detail(
            action_entries,
            f"project_venv: FAILED - {failure['message']}",
            display="project_venv: FAILED - bad subdir",
        )
        failures.append(failure)
        return action_entries, ok_entries, failures

    # A project_venv declared in ~/.claude/bootstrap.json (fleet-wide) applies
    # to every project this runs in, Python or not. Mirror project_npm's
    # ok-skip when package.json is absent (manifest-reference.md promises the
    # same layering rules for both): no pyproject.toml means no Python
    # project here, so `uv sync` never runs and no FAILED item is registered.
    if not os.path.isfile(os.path.join(target_dir, "pyproject.toml")):
        ok_entries.append("project_venv: ok - no pyproject.toml (not a Python project)")
        return action_entries, ok_entries, failures

    # A link the layered manifests no longer declare is revoked BEFORE the venv
    # check (a stale link can shadow what the sync installs). Skipped when the
    # declaration is malformed: the names it meant to keep are then unknown.
    _revoke_venv_links(
        os.path.join(target_dir, ".venv"),
        None if import_failures else {e["name"] for e in _entries},
        "project_venv: ", action_entries, ok_entries, failures, "config",
    )

    # Lazy, like the other venv_check imports (see the containment note in run).
    from .venv_check import PROJECT_VENV_SYNC_TIMEOUT_SECONDS

    # target_dir serves as both data_dir (.venv location) and plugin_root
    # (pyproject.toml location).
    _process_venv_def(
        venv_def, target_dir, target_dir, "", "project_venv",
        action_entries, ok_entries, failures,
        plugin_name="config", failure_type="project_venv", failure_plugin="config",
        extras=venv_def.get("extras", []),
        quiet_entries=quiet_entries,
        sync_timeout=PROJECT_VENV_SYNC_TIMEOUT_SECONDS,
    )

    return action_entries, ok_entries, failures


def _export_project_python(venv_def, project_dir):
    """Export BOOTSTRAP_PROJECT_PYTHON after a project_venv step without failures.

    Resolves the same target _process_project_venv used (``subdir`` with
    realpath containment) and exports ``<target>/.venv``'s interpreter into
    this process only (interpreter_env.export_project_python). The caller
    invokes this only when that step reported no failures. It returns None,
    exporting nothing, when the target cannot be resolved or has no
    pyproject.toml (the step skipped it, so any .venv there was not verified
    this pass), or when no venv interpreter exists. The caller logs the
    returned value.
    """
    from .interpreter_env import export_project_python
    if not isinstance(venv_def, dict) or not project_dir:
        return None
    try:
        target_dir, failure = _resolve_project_subdir(
            project_dir, venv_def.get("subdir"), "project_venv")
    except (OSError, TypeError, ValueError):
        return None
    if failure:
        return None
    if not os.path.isfile(os.path.join(target_dir, "pyproject.toml")):
        return None
    return export_project_python(os.path.join(target_dir, ".venv"))


#: Step 3c sources a verified Step 3d venv must not replace (normative rule
#: steps 1 and 2 rank above step 4).
_PROJECT_PYTHON_OUTRANKS_VENV = ("opt_out", "virtual_env")


def _project_python_entry(value, source, suffix=""):
    """The verbose log line naming the project interpreter outcome."""
    from .interpreter_env import PROJECT_VAR
    label = f"{source}{suffix}"
    if value is None:
        return (f"python: {PROJECT_VAR} not exported ({label}: the project "
                "declares project_python false)")
    return f"python: {PROJECT_VAR}={value} ({label})"


def _kept_over_venv_entry(source):
    """The project_venv ok line when Step 3c's outcome outranks the venv."""
    from .interpreter_env import OPT_OUT, PROJECT_VAR
    if source == OPT_OUT:
        return (f"project_venv: {PROJECT_VAR} not exported (the project "
                "declares project_python false)")
    return (f"project_venv: {PROJECT_VAR} kept at {os.environ.get(PROJECT_VAR)} "
            f"({source} outranks the project venv)")


def _project_venv_subdir(project_dir, manifest):
    """The declared ``project_venv.subdir`` when it passes containment, else None.

    A rejected subdir is reported by the project_venv step itself; the
    project default then resolves from the project root.
    """
    venv_def = manifest.get("project_venv") if isinstance(manifest, dict) else None
    if not isinstance(venv_def, dict):
        return None
    subdir = venv_def.get("subdir")
    if not subdir or not isinstance(subdir, str):
        return None
    try:
        _target, failure = _resolve_project_subdir(project_dir, subdir, "project_venv")
    except (OSError, TypeError, ValueError):
        return None
    return None if failure else subdir


def _project_python_opt_out(user_layers, project_layers, notes):
    """Whether the PROJECT layers opt out (``"project_python": false``).

    Only ``<project>/.claude/bootstrap.json`` and its local variant (plus the
    profile bodies they declare) can opt a project out; the key in a user layer
    (``~/.claude/...``) is ignored with one log line appended to ``notes``, as
    is any value other than ``false`` in a project layer. The terminal resolver
    (shell/project-python.sh) applies the same boundary by never reading an
    opt-out at the home directory.
    """
    from . import interpreter_env
    note = interpreter_env.project_python_note(project_layers)
    if note:
        notes.append(note)
    if any(isinstance(layer, dict) and interpreter_env.OPT_OUT_KEY in layer
           for layer in user_layers or ()):
        notes.append(
            f"python: {interpreter_env.OPT_OUT_KEY} in a user manifest is ignored "
            f"-- it opts one project out; set it in <project>/.claude/bootstrap.json")
    return interpreter_env.project_python_opted_out(project_layers)


def _export_project_default_for_pass(project_dir, layered_manifest, project_key,
                                     ok_entries, quiet_entries,
                                     user_layers=(), project_layers=()):
    """Step 3c: export the manifest-aware project default; return (value, source).

    Fresh resolution (no record read). ``"project_python": false`` in a
    PROJECT layer opts the project out (value None, the name removed from the
    process and the session block); see ``_project_python_opt_out``.
    ``layered_manifest`` (merged) supplies ``project_venv.subdir`` only.
    """
    from . import interpreter_env
    manifest = layered_manifest or {}
    opted_out = _project_python_opt_out(user_layers, project_layers, quiet_entries)
    value, source = interpreter_env.export_project_default(
        project_dir,
        subdir=_project_venv_subdir(project_dir, manifest),
        opted_out=opted_out,
        record_dir=None,
        key=project_key,
    )
    ok_entries.append(_project_python_entry(value, source, ", manifest-aware"))
    return value, source


def _maintain_project_python_record(data_dir, key, value, source, parse_errors,
                                    ok_entries, quiet_entries):
    """Write or remove ``<data_dir>/project_python/<key>`` per the write policy.

    ``venv`` -> the interpreter path; ``opt_out`` -> the opt-out marker;
    ``engine`` -> remove a stale record; ``virtual_env`` -> leave the record
    alone. Changes are quiet entries (always logged, never displayed); a
    steady state is a verbose ok entry.
    """
    from . import interpreter_env
    label = f"python: project record {key}"
    if not key or key == interpreter_env.GLOBAL_KEY:
        ok_entries.append(f"{label}: not kept (no per-project key)")
        return
    if parse_errors:
        ok_entries.append(f"{label}: left unchanged (a layered manifest failed to parse)")
        return
    if source in interpreter_env.RECORD_SOURCES:
        opt_out = source == interpreter_env.OPT_OUT
        shown = interpreter_env.RECORD_OPT_OUT if opt_out else value
        unchanged = (interpreter_env.record_opted_out(data_dir, key) if opt_out
                     else interpreter_env.read_record(data_dir, key) == value)
        if interpreter_env.write_record(data_dir, key, value, source):
            if unchanged:
                ok_entries.append(f"{label}: ok - {shown} ({source})")
            else:
                quiet_entries.append(f"{label}: recorded {shown} ({source})")
        else:
            quiet_entries.append(f"{label}: write FAILED for {shown} ({source})")
    elif source == "engine":
        if interpreter_env.remove_record(data_dir, key):
            quiet_entries.append(f"{label}: removed (project resolves to the engine interpreter)")
        else:
            ok_entries.append(f"{label}: none (project resolves to the engine interpreter)")
    else:
        ok_entries.append(f"{label}: left unchanged ({source} is not recorded)")


def _maintain_env_records(data_dir, plugins, ok_entries, quiet_entries):
    """Rewrite the pre-gate plugin-root env record.

    Both skip gates in session-bootstrap.sh short-circuit this engine, so the
    names a pass exports through ``session_env`` are missing from most
    sessions. This record is what the hook's pre-gate prelude re-emits
    instead; see the "pre-gate env record" comment in env_var_check.py for the
    format and for why bash does not resolve any of this itself.

    Write policy follows ``_maintain_project_python_record``: a change is a
    quiet entry (always logged, never displayed), a steady state is a verbose
    ok entry, a failed write is a quiet entry. The whole file is rewritten
    every pass -- that, plus the prelude's existence check, is the entire
    staleness story: a plugin that left the registry loses its line here, and
    a path deleted between passes is skipped there.
    """
    from .env_var_check import (
        plugin_root_env_var_name, plugin_roots_record_path, read_env_record,
        refuse_cache_root, write_env_record,
    )

    roots = OrderedDict()
    for plugin_info in plugins:
        # The same gate the below-gate export sits behind: a plugin with no
        # bootstrap.json returns from _bootstrap_single_plugin BEFORE the
        # export, so recording it would advertise a root no pass ever looked
        # at. Keeps the record equal to what the pass itself exported.
        if not os.path.isfile(os.path.join(plugin_info.install_path, "bootstrap.json")):
            continue
        root_name = plugin_root_env_var_name(plugin_info.name)
        if refuse_cache_root(root_name, plugin_info.install_path):
            continue  # claudx: the record is re-emitted by the prelude; keep it clean
        roots[root_name] = plugin_info.install_path

    record_path = plugin_roots_record_path(data_dir)
    before = read_env_record(record_path)
    wrote, kept = write_env_record(record_path, roots)
    # No path in any entry: a quiet entry is log-only, but the display
    # tests treat "no absolute paths in entries" as the house rule.
    if not wrote:
        quiet_entries.append("plugin roots: pre-gate record write FAILED")
    elif before == kept:
        ok_entries.append(f"plugin roots: pre-gate record ok - {len(kept)} names")
    else:
        quiet_entries.append(f"plugin roots: pre-gate record now holds {len(kept)} names")

    # Bootstrap 0.141.x wrote this record, but the hook no longer reads it.
    # Remove it so an upgrade does not leave misleading state behind.
    stale_tool_record = os.path.join(data_dir, "tool_bins")
    if os.path.exists(stale_tool_record):
        try:
            os.unlink(stale_tool_record)
        except OSError:
            quiet_entries.append("tool-bin record cleanup FAILED")
        else:
            quiet_entries.append("tool-bin record removed")
    else:
        ok_entries.append("tool-bin record absent")


def _interpreter_env_layers(project_dir, profile_state):
    """``(user_layers, project_layers)`` for ``interpreter_env_settings``.

    Each list holds the layer files' parsed objects (lowest priority first)
    followed by the bodies of the selected profile chain as declared in THOSE
    files, so a profile body in a project layer never counts as a user
    setting. Unreadable layers are skipped: the loader already reported them,
    and its parse-error signal makes the caller skip the whole step.
    """
    from .profiles import _profile_body
    home = os.environ.get("HOME") or os.path.expanduser("~")
    chain = ()
    if getattr(profile_state, "status", None) == "selected":
        chain = tuple(getattr(profile_state, "chain", ()) or ())

    def _layers(paths):
        raw = []
        for path in paths:
            if os.path.isfile(path):
                layer = _read_manifest_layer(path, [])
                if isinstance(layer, dict):
                    raw.append(layer)
        bodies = []
        for name in chain:
            for layer in raw:
                declared = layer.get("profiles")
                body = declared.get(name) if isinstance(declared, dict) else None
                if isinstance(body, dict):
                    bodies.append(_profile_body(body))
        return raw + bodies

    claude_home = os.path.join(home, ".claude")
    user = _layers([os.path.join(claude_home, "bootstrap.json"),
                    os.path.join(claude_home, "bootstrap.local.json")])
    project = []
    if project_dir:
        project_claude = os.path.join(str(project_dir), ".claude")
        # A session in the home directory has no project layer: its
        # .claude/bootstrap.json IS the user layer.
        if not _same_dir(project_claude, claude_home):
            project = _layers([os.path.join(project_claude, "bootstrap.json"),
                               os.path.join(project_claude, "bootstrap.local.json")])
    return user, project


def _same_dir(a, b):
    """Whether two directory spellings name the same place (realpath, case on Windows)."""
    try:
        return (os.path.normcase(os.path.realpath(a))
                == os.path.normcase(os.path.realpath(b)))
    except (OSError, ValueError):
        return False


def _process_interpreter_env(persist, shell_hook, *, current_os, data_dir,
                             parse_errors=False):
    """Persist BOOTSTRAP_PYTHON machine-wide and converge the shell hook.

    Returns ``(action_entries, ok_entries, failures)``. Skipped entirely (one
    verbose entry) under the test-isolation signal
    (``interpreter_env.ISOLATION_ENV``), in a redirected test session
    (``CLAUDE_BOOTSTRAP_DATA_ROOT``), or when a layered manifest failed to
    parse (an unreadable layer may hold an opt-out).

    ``persist``: the persisted VALUE is the deterministic standalone path
    (``interpreter_env.standalone_python``), never ``sys.executable``, and only
    when that file is executable; it goes through the env_vars helpers
    (export, check, set, re-check). The first successful set displays the
    discoverability line; the steady state is a verbose ok entry.
    ``persist=False`` removes a persisted value (``unset_env_var``) once.
    ``shell_hook`` is passed to ``shell_hook.ensure`` as ``enabled``.
    """
    from . import interpreter_env as ie
    from .env_var_check import (
        check_env_var, export_env_var, is_env_var_persisted, set_env_var,
        unset_env_var,
    )
    from .path_check import _home

    action_entries = []
    ok_entries = []
    failures = []
    name = ie.ENGINE_VAR

    if os.environ.get(ie.ISOLATION_ENV):
        reason = f"{ie.ISOLATION_ENV} is set"
    elif os.environ.get("CLAUDE_BOOTSTRAP_DATA_ROOT"):
        reason = "CLAUDE_BOOTSTRAP_DATA_ROOT is set"
    elif parse_errors:
        reason = "a layered manifest failed to parse"
    else:
        reason = None
    if reason:
        ok_entries.append(
            f"python: {name} persistence and shell hook skipped ({reason})")
        return action_entries, ok_entries, failures

    home = _home()
    owned = ie.is_bootstrap_owned(sys.executable, home)
    ok_entries.append(
        f"python: engine runs under {ie.shell_path(sys.executable)} ("
        + ("the bootstrap-owned interpreter" if owned
           else "not the bootstrap-owned interpreter") + ")")

    value = ie.standalone_python(home)
    if persist:
        if not (os.path.isfile(value) and os.access(value, os.X_OK)):
            ok_entries.append(
                f"python: {name} not persisted -- {value} is not an executable file")
        else:
            export_env_var(name, value)
            result = check_env_var(name, value, current_os)
            if result.passed:
                ok_entries.append(f"python: {name} ok - {result.message}")
            else:
                set_ok, msg = set_env_var(name, value, current_os)
                recheck = check_env_var(name, value, current_os)
                if set_ok and recheck.passed:
                    _append_detail(
                        action_entries,
                        f"python: {name} and {ie.PROJECT_VAR} are exported -- "
                        f"invoke Python through them, never bare python/python3 "
                        f"(/bootstrap fact {ie.FACT_ID})",
                        detail={"persisted": msg, "value": value},
                    )
                else:
                    detail = msg if not set_ok else (
                        f"set reported '{msg}' but re-check failed: {recheck.message}")
                    _append_detail(
                        action_entries, f"python: {name} persist FAILED - {detail}",
                        display=f"python: {name} persist FAILED",
                    )
                    failures.append({
                        "type": "env_var",
                        "name": name,
                        "message": f"{name}: {detail}",
                        "plugin": "bootstrap",
                    })
    elif is_env_var_persisted(name, current_os):
        unset_ok, msg = unset_env_var(name, current_os)
        if unset_ok:
            action_entries.append(
                f"python: {name} no longer persisted "
                f"({ie.LAYERED_KEY}.persist is false) - {msg}")
        else:
            _append_detail(
                action_entries, f"python: {name} unpersist FAILED - {msg}",
                display=f"python: {name} unpersist FAILED",
            )
            failures.append({
                "type": "env_var",
                "name": name,
                "message": f"{name}: {msg}",
                "plugin": "bootstrap",
            })
    else:
        ok_entries.append(
            f"python: {name} not persisted ({ie.LAYERED_KEY}.persist is false)")

    from . import shell_hook as _shell_hook
    try:
        sh_action, sh_ok, sh_failures = _shell_hook.ensure(
            data_dir, current_os, enabled=shell_hook, home=home, documents=None)
    except Exception as exc:
        _append_detail(
            action_entries,
            f"python: shell hook FAILED - {type(exc).__name__}: {exc}",
            display="python: shell hook FAILED",
        )
    else:
        action_entries.extend(sh_action)
        ok_entries.extend(sh_ok)
        failures.extend(sh_failures)
    return action_entries, ok_entries, failures


def _process_project_npm(npm_def, project_dir, quiet_entries=None):
    """Process project_npm: ensure the project's own node_modules is ready.

    The Node sibling of _process_project_venv. By default the target is the
    project root (<project_dir>/package.json -> <project_dir>/node_modules); an
    optional 'subdir' names a project-relative subdirectory that becomes the
    npm working directory instead, for repos whose Node package is not at the
    root. Subdir validation is identical to project_venv's: absolute, or
    resolving outside project_dir, is a descriptive failure (fail fast; no
    fallback to the root).

    Guards inside npm_check SKIP rather than fail (no package.json, another
    package manager owns the tree, npm not installed) -- those are logged as
    ok, since a project that does not use npm is not a broken project.

    Args:
        npm_def: Dict with optional 'subdir' (str) and 'ignore_scripts' (bool).
        project_dir: Absolute path to the project root.

    Returns:
        (action_entries, ok_entries, failures) tuple.
    """
    from .npm_check import ensure_node_modules

    action_entries = []
    ok_entries = []
    failures = []
    quiet_entries = [] if quiet_entries is None else quiet_entries

    # No remediation_cmd: a malformed manifest is not something a command can
    # fix, so this routes to ASK rather than AUTO (see _auto_fixable_now) --
    # _resolve_project_subdir's failure dict already carries remediation_cmd:
    # None for exactly that reason.
    target_dir, failure = _resolve_project_subdir(
        project_dir, npm_def.get("subdir"), "project_npm")
    if failure:
        _append_detail(
            action_entries,
            f"project_npm: FAILED - {failure['message']}",
            display="project_npm: FAILED - bad subdir",
        )
        failures.append(failure)
        return action_entries, ok_entries, failures

    result, npm_entries = ensure_node_modules(
        target_dir, ignore_scripts=bool(npm_def.get("ignore_scripts", False)),
        # The walk-up boundary for the competing-package-manager guard. Without
        # it a `subdir` pointed at a workspace package in a pnpm/yarn monorepo
        # would never see the root lockfile, and npm would write a competing
        # package-lock.json into a tree pnpm/yarn owns.
        root=project_dir,
    )
    # Same split as _process_venv_def: the raw entries carry the npm argv and
    # the project path, which are log material. The display gets one short
    # summary, and `bootstrap.log` keeps every line.
    summary = None
    for entry in npm_entries:
        if entry in ("created", "re-synced"):
            summary = entry
        else:
            quiet_entries.append(f"project_npm: {entry}")
    if result.passed:
        if npm_entries:
            _append_detail(
                action_entries,
                f"project_npm: {summary or 'installed'}",
                display=f"project_npm: {summary or 'installed'}",
            )
        ok_entries.append(f"project_npm: ok - {result.message}")
    else:
        _append_detail(
            action_entries,
            f"project_npm: FAILED - {result.message}",
            display="project_npm: FAILED",
        )
        failures.append({
            "type": "project_npm",
            "message": result.message,
            "remediation_cmd": result.remediation_cmd,
            "plugin": "config",
        })

    return action_entries, ok_entries, failures


def _process_project_git_pull(pull_def, project_dir, quiet_entries=None):
    """Process project_git_pull from a layered manifest: fast-forward the project
    checkout when that cannot conflict (bootstrap_lib/project_git_pull.py).

    Returns (action_entries, ok_entries, failures, notice, moved). ``notice`` is
    the one line the user sees for an update or a blocked update -- rendered as
    a "<label> notice" section by the caller, never a failure dict, because a
    blocked update is information, not something bootstrap can remediate. Only
    a malformed declaration is a failure. ``moved`` means HEAD changed, so the
    caller must reload anything it read from the old tree.
    """
    from . import project_git_pull
    from .records import Entry

    action_entries, ok_entries, failures = [], [], []
    if quiet_entries is None:
        quiet_entries = []
    config, error = project_git_pull.parse_config(pull_def)
    if error:
        _append_detail(
            action_entries,
            f"project_git_pull: FAILED - invalid declaration: {error}",
            display="project_git_pull: FAILED",
        )
        failures.append({
            "type": "project_git_pull",
            "message": f"project_git_pull {error}",
            "agent_msg": (
                f"The project_git_pull declaration in a bootstrap.json layer is "
                f"invalid: it {error}. Fix the declaration; bootstrap does not "
                f"update the project checkout until it is valid."
            ),
            "plugin": "config",
        })
        return action_entries, ok_entries, failures, None, False
    if not config.enabled:
        ok_entries.append("project_git_pull: skipped - disabled")
        return action_entries, ok_entries, failures, None, False

    result = project_git_pull.pull_project(project_dir, config)
    # Every outcome is logged, with its full diagnostics; the notice (when
    # there is one) is the whole display. Authored as the entry's short label
    # so the width limit never cuts the classification off the line.
    quiet_entries.append(result.log_line)
    if result.detail:
        quiet_entries.append(f"project_git_pull: detail - {result.detail}")
    notice = result.notice
    return (action_entries, ok_entries, failures,
            Entry(notice, short=notice) if notice else None, result.moved)


def _process_config(config_section, plugin_data_dir, plugin_root, action_entries, ok_entries=None, plugin_name="", project_detected=True):
    """Process the config section of a plugin manifest.

    Runs outside the cache gate — config can change between sessions.
    Returns list of failures (missing config fields).

    When project_detected is False, still copies defaults and runs autodetect,
    but skips required_fields validation (no project = no config failures).
    """
    from .config_check import config_init, config_validate, run_autodetect, load_yaml_config, save_yaml_config
    from .config_resolve import ConfigError

    ok = ok_entries if ok_entries is not None else action_entries

    config_file = config_section["file"]
    defaults_source = config_section.get("defaults_source")

    # 1. Config init: copy defaults if config doesn't exist
    if defaults_source:
        config_path = config_init(plugin_data_dir, plugin_root, defaults_source, config_file)
    else:
        config_path = os.path.join(plugin_data_dir, config_file)

    if not os.path.isfile(config_path):
        return []

    # 2. Load config
    try:
        config = load_yaml_config(config_path)
    except ConfigError as exc:
        _append_detail(
            action_entries,
            f"config: FAILED to load {config_path} - {exc}",
            display="config: FAILED to load",
        )
        return []

    required_fields = _normalize_required_fields(config_section.get("required_fields", {}))

    # 3. Autodetect (optional): always run when declared
    autodetect_spec = config_section.get("autodetect")
    if autodetect_spec:
        try:
            changed, ad_actions, ad_ok = run_autodetect(plugin_root, autodetect_spec, config, config_path)
            action_entries.extend(ad_actions)
            ok.extend(ad_ok)
            if changed:
                save_yaml_config(config_path, config)
                if not ad_actions:
                    action_entries.append("config autodetect updated values")
        except Exception as e:
            # Autodetect errors are non-fatal, but never silent: every check
            # logs its outcome (B8).
            action_entries.append(f"config autodetect FAILED - {e}")

    # 4. Validate required fields (apply defaults, collect missing)
    # Skip validation when no project detected — required fields are project-scoped
    if not project_detected:
        ok.append("config: skipped required_fields (no project detected)")
        return []

    config, missing = config_validate(config, required_fields, config_path)

    # Write back if defaults were applied
    if any(f.get("default") is not None for f in required_fields.values()):
        # Re-check if any defaults were actually applied (config may have changed)
        try:
            current_on_disk = load_yaml_config(config_path)
        except ConfigError as exc:
            _append_detail(
                action_entries,
                f"config: FAILED to load {config_path} - {exc}",
                display="config: FAILED to load",
            )
            return []
        if config != current_on_disk:
            save_yaml_config(config_path, config)

    if not missing:
        ok.append("config ok")
        return []

    # 5. Fix-all: aggregate missing fields into failure directives
    failures = []
    for m in missing:
        failures.append({
            "type": "config",
            "field": m["field"],
            "user_msg": m["user_msg"],
            "agent_msg": m["agent_msg"],
            "plugin": plugin_name,
        })

    return failures


def _normalize_required_fields(required_fields):
    """Normalize required_fields to dict form.

    Accepts either:
    - list of field names (strings) — legacy flat form, each becomes {}
    - dict keyed by field name, values are {user_msg, agent_msg, default?} — dict form

    Returns a dict mapping field name -> field spec (dict).
    """
    if isinstance(required_fields, dict):
        return {
            name: (spec if isinstance(spec, dict) else {})
            for name, spec in required_fields.items()
        }
    # Treat as iterable of names (list/tuple)
    return {name: {} for name in required_fields}


def _legacy_remove(path):
    """Delete a file, clearing the read-only bit if the OS rejects the first try.

    Windows surfaces P4-tracked files as read-only on disk, so a plain os.remove
    raises PermissionError. Cleanup is intentional in the migration flow, so
    relax the mode and retry once. Any second failure propagates.
    """
    try:
        os.remove(path)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)
        os.remove(path)


def _legacy_replace(src, dst):
    """Move src to dst, clearing read-only on either side if Windows balks.

    os.replace fails if the destination is read-only (Windows) or if the source
    can't be unlinked. Make both writable on PermissionError, then retry once.
    """
    try:
        os.replace(src, dst)
    except PermissionError:
        for p in (src, dst):
            if os.path.isfile(p):
                os.chmod(p, stat.S_IWRITE)
        os.replace(src, dst)


def _rmdir_if_empty(path):
    """Best-effort: remove a directory only if it is now empty. Never raises.

    Used after a legacy-file migration to leave nothing behind -- if the old
    file was the sole occupant of its directory, drop the empty directory too.
    A non-empty dir (siblings still present), a missing dir, or a permission
    error all simply leave the directory in place.
    """
    try:
        os.rmdir(path)
    except OSError:
        pass


def _process_project_config(project_config_section, plugin_data_dir, plugin_root, action_entries, ok_entries=None, plugin_name="", failures=None):
    """Process the project_config section of a plugin manifest.

    Discovers or reads per-project config (in CWD), syncs values to the data-dir config.

    ``required_fields`` accepts either a flat list of field names (legacy) or a dict
    keyed by field name with values ``{user_msg, agent_msg, default?}``. In dict form:
    - A declared ``default`` is applied when the field is missing from both the file
      and autodetect output (defaults never override already-populated values).
    - Fields that remain missing after autodetect + defaults are emitted as fix-all
      failure entries on the optional ``failures`` list.

    Returns True if a project was detected (config exists or autodetect succeeded),
    False if no project was found (autodetect returned None / no file / no autodetect).
    """
    from .config_check import load_yaml_config, save_yaml_config, run_project_autodetect
    from .config_resolve import ConfigError

    config_file = project_config_section["file"]
    required_fields_spec = _normalize_required_fields(
        project_config_section.get("required_fields", [])
    )
    required_field_names = list(required_fields_spec.keys())
    autodetect_spec = project_config_section.get("autodetect")
    legacy_file = project_config_section.get("legacy_file")

    project_config_path = os.path.join(os.getcwd(), config_file)

    # Legacy migration: when the manifest declares a legacy_file, reconcile the
    # old and new paths so downstream logic can run against the new path as if
    # it had always been there. Four cases:
    #   1. only legacy exists           -> move legacy to new path
    #   2. both exist, legacy <= new    -> delete legacy (new is fresher/equal)
    #   3. both exist, legacy >  new    -> move legacy to new (overwrite stale)
    #   4. only new exists, or neither  -> no-op (downstream handles creation)
    # Cases 2/3 cover sessions that ran before legacy_file was honored: the
    # engine had already created a new file from defaults/autodetect, leaving
    # the legacy file orphaned alongside it. mtime decides which copy wins.
    # Wrapped in try/except so a hostile filesystem state (file locked, ACL
    # blocked, etc.) downgrades to a warning instead of killing the whole
    # bootstrap run.
    if legacy_file:
        legacy_path = os.path.join(os.getcwd(), legacy_file)
        try:
            legacy_exists = os.path.isfile(legacy_path)
            new_exists = os.path.isfile(project_config_path)
            migrated = False
            if legacy_exists and not new_exists:
                os.makedirs(os.path.dirname(project_config_path), exist_ok=True)
                _legacy_replace(legacy_path, project_config_path)
                migrated = True
                _append_detail(
                    action_entries,
                    f"project config: migrated {legacy_path} -> {project_config_path}",
                    display="project config: migrated from the legacy path",
                )
            elif legacy_exists and new_exists:
                if os.path.getmtime(legacy_path) <= os.path.getmtime(project_config_path):
                    _legacy_remove(legacy_path)
                    migrated = True
                    _append_detail(
                        action_entries,
                        f"project config: removed stale legacy {legacy_path} (new path {project_config_path} is fresher)",
                        display="project config: removed a stale legacy copy",
                    )
                else:
                    _legacy_replace(legacy_path, project_config_path)
                    migrated = True
                    _append_detail(
                        action_entries,
                        f"project config: migrated {legacy_path} -> {project_config_path} (overwrote stale new path)",
                        display="project config: migrated from the legacy path",
                    )
            # Clean up after the migration: if the legacy file was the only thing
            # in its directory, drop the now-empty directory too.
            if migrated:
                _rmdir_if_empty(os.path.dirname(legacy_path))
        except OSError as e:
            # Most common cause on Windows: the legacy file is read-only because
            # source control (e.g. Perforce) hasn't checked it out for delete.
            # Surface as a warning and let the user resolve manually rather than
            # dying mid-bootstrap.
            _append_detail(
                action_entries,
                f"project config: WARNING failed to reconcile {legacy_path} -> {project_config_path}: {e}",
                display="project config: WARNING legacy reconcile failed",
            )

    file_changed = False  # Track whether project_data was modified from disk state

    if os.path.isfile(project_config_path):
        # File exists — load it and check required fields
        try:
            project_data = load_yaml_config(project_config_path)
        except ConfigError as exc:
            _append_detail(
                action_entries,
                f"project config: FAILED to load {project_config_path} - {exc}",
                display=(f"project config: FAILED to load "
                         f"{os.path.basename(project_config_path)}"),
            )
            return False
        missing_fields = [f for f in required_field_names if not project_data.get(f)]

        if missing_fields and autodetect_spec:
            # Some fields missing — try autodetect to fill gaps
            detected = run_project_autodetect(plugin_root, autodetect_spec, errors=action_entries)
            if detected is not None:
                for field in missing_fields:
                    if detected.get(field):
                        project_data[field] = detected[field]
                        file_changed = True
                if file_changed:
                    save_yaml_config(project_config_path, project_data)
                    _append_detail(
                        action_entries,
                        f"project config: updated {project_config_path}",
                        display=f"project config: updated {os.path.basename(project_config_path)}",
                    )
                else:
                    if ok_entries is not None:
                        ok_entries.append(f"project config: ok - {project_config_path}")
            else:
                # Autodetect returned None — no active project in CWD
                # Stale config file exists but no project is present
                if ok_entries is not None:
                    ok_entries.append("project config: no project detected (stale config)")
                return False
        else:
            if ok_entries is not None:
                ok_entries.append(f"project config: ok - {project_config_path}")
    else:
        # File doesn't exist — try autodetect
        if autodetect_spec:
            detected = run_project_autodetect(plugin_root, autodetect_spec, errors=action_entries)
            if detected is not None:
                os.makedirs(os.path.dirname(project_config_path), exist_ok=True)
                project_data = dict(detected)
                # Apply defaults for any declared field still missing from detected
                defaults_applied = _apply_project_defaults(project_data, required_fields_spec)
                save_yaml_config(project_config_path, project_data)
                if defaults_applied:
                    _append_detail(
                        action_entries,
                        f"project config: created {project_config_path} (with defaults: {', '.join(defaults_applied)})",
                        display=f"project config: created {os.path.basename(project_config_path)}",
                    )
                else:
                    _append_detail(
                        action_entries,
                        f"project config: created {project_config_path}",
                        display=f"project config: created {os.path.basename(project_config_path)}",
                    )
                file_changed = True
            else:
                if ok_entries is not None:
                    ok_entries.append("project config: no project detected")
                return False  # Nothing detected — downstream phases should skip project-scoped work
        else:
            if ok_entries is not None:
                ok_entries.append("project config: no project detected")
            return False  # No file, no autodetect — nothing to do

    # Apply declared defaults for any required field still missing after autodetect.
    # Defaults never override already-populated values.
    defaults_applied_now = _apply_project_defaults(project_data, required_fields_spec)
    if defaults_applied_now:
        save_yaml_config(project_config_path, project_data)
        _append_detail(
            action_entries,
            f"project config: applied defaults [{', '.join(defaults_applied_now)}] to {project_config_path}",
            display=(f"project config: applied defaults to "
                     f"{os.path.basename(project_config_path)}"),
        )
        file_changed = True

    # Collect fix-all failures for any field that is still missing and has no default.
    # Only applies in dict form (string-list form defines no user/agent messages).
    if failures is not None:
        for field_name, field_spec in required_fields_spec.items():
            if project_data.get(field_name):
                continue
            if field_spec.get("default") is not None:
                continue  # default already applied above
            if not field_spec:
        # String-list form carries no messages -- skip fix-all emission
                continue
            agent_msg = field_spec.get(
                "agent_msg", f"Set {field_name} in {project_config_path}"
            ).replace("{config_path}", project_config_path)
            failures.append({
                "type": "project_config",
                "field": field_name,
                "user_msg": field_spec.get("user_msg", field_name),
                "agent_msg": agent_msg,
                "plugin": plugin_name,
            })

    # Sync discovered values to data-dir config
    data_config_path = os.path.join(plugin_data_dir, "config.yaml")
    if os.path.isfile(data_config_path):
        try:
            data_config = load_yaml_config(data_config_path)
        except ConfigError as exc:
            _append_detail(
                action_entries,
                f"project config: FAILED to load {data_config_path} - {exc}",
                display=(f"project config: FAILED to load "
                         f"{os.path.basename(data_config_path)}"),
            )
            return True
    else:
        data_config = {}

    changed = False
    for field in required_field_names:
        val = project_data.get(field, "")
        if val and val != data_config.get(field, ""):
            data_config[field] = val
            changed = True

    if changed:
        save_yaml_config(data_config_path, data_config)

    return True


def _apply_project_defaults(project_data, required_fields_spec):
    """Apply declared defaults for any required field not already set in project_data.

    Mutates ``project_data`` in place. Returns the list of field names that received
    a default (empty if none).
    """
    applied = []
    for field_name, field_spec in required_fields_spec.items():
        if project_data.get(field_name):
            continue
        default = field_spec.get("default")
        if default is None:
            continue
        project_data[field_name] = default
        applied.append(field_name)
    return applied


class _ManifestContext:
    """Shared state for the manifest phase handlers (B12).

    Wraps the two entry lists with routing helpers that make the
    "every check must log its outcome" contract structural:

    - ``ok(msg)``     -> ok_entries (verbose-only)
    - ``action(msg)`` -> action_entries (always shown)
    - ``quiet(msg)``  -> quiet_entries: ALWAYS logged (like an action, never
      gated on log_success) but never displayed. Use for detail represented by
      an adjacent action/failure summary, including aggregated shared-lib
      events and venv sync mechanics.
    - ``fail(msg, **failure)`` -> action entry AND fix-all failure dict in a
      single call, so a registered failure can never be invisible to the user.

    ``config`` / ``variables`` load lazily on first use; phases before
    ini_settings don't need them.
    """

    _UNSET = object()

    def __init__(self, manifest, current_os, data_dir, plugin_root,
                 action_entries, ok_entries, plugin_name, project_dir,
                 project_detected, quiet_entries=None, shared_lib_links=None,
                 marketplace=""):
        self.manifest = manifest
        self.current_os = current_os
        self.data_dir = data_dir
        self.plugin_root = plugin_root
        self.action_entries = action_entries
        self.ok_entries = ok_entries
        self.quiet_entries = [] if quiet_entries is None else quiet_entries
        self.shared_lib_links = shared_lib_links
        self.plugin_name = plugin_name
        self.project_dir = project_dir
        self.marketplace = marketplace or os.path.basename(os.path.dirname(data_dir))
        self.project_detected = project_detected
        self.failures = []
        # Marketplaces this manifest declared that are NOT usable after the
        # marketplaces phase ran -- the add failed AND no prior clone exists to
        # install from. The plugins phase stands down on entries whose ref names
        # one, so a single unreachable marketplace produces one actionable
        # failure instead of one per plugin it owns.
        self.unusable_marketplaces = set()
        self._config = self._UNSET
        self._variables = None

    @property
    def config(self):
        if self._config is self._UNSET:
            self._config = _load_plugin_config(
                self.data_dir,
                self.action_entries,
                project_dir=self.project_dir,
                marketplace=self.marketplace,
                plugin_name=self.plugin_name,
            )
        return self._config

    @property
    def variables(self):
        if self._variables is None:
            from .config_resolve import ConfigError
            from .var_resolve import build_variables
            try:
                self._variables = build_variables(
                    self.plugin_root,
                    self.data_dir,
                    self.config,
                    project_root=self.project_dir,
                    marketplace=self.marketplace,
                    plugin=self.plugin_name,
                )
            except ConfigError as exc:
                # Report loudly, then continue without the durable path. A bad
                # override must not expand to nothing silently, and must not
                # take the whole pass down either.
                message = (
                    "plugin_data_dir is misconfigured (%s) - durable project "
                    "data cannot be resolved, so any manifest entry using the "
                    "durable-path variable will not resolve. Fix "
                    "plugin_data_dir in the project's config.yaml: it must be "
                    "a path relative to the project root." % exc
                )
                self.fail(message, message=message)
                self._variables = build_variables(
                    self.plugin_root, self.data_dir, self.config,
                )
        return self._variables

    def ok(self, message):
        self.ok_entries.append(message)

    def action(self, message, display=None, detail=None):
        """Append an action entry.

        `message` is the COMPLETE diagnostic -- write it at whatever length it
        needs, since the log and the pass record keep it whole. `display` is an
        optional short label for the collated display line, needed only when the
        message has no natural short form (no " - " clause to drop); `detail`
        carries structured context that belongs in the record but on no message
        surface. See messages.py and records.py.
        """
        _append_detail(self.action_entries, message,
                       display=display, detail=detail)

    def quiet(self, message):
        """Log-only remediation entry: written to the log unconditionally, never
        displayed. Use only when an adjacent display entry summarizes it."""
        self.quiet_entries.append(message)

    def fail(self, entry, display=None, detail=None, **failure):
        """Append `entry` as an action line AND register `failure` for fix-all.

        (`entry` deliberately doesn't collide with the failure-dict `message`
        kwarg most callers pass.) `display`/`detail` behave as in `action`.
        """
        self.action(entry, display=display, detail=detail)
        failure.setdefault("plugin", self.plugin_name)
        self.failures.append(failure)


def _entry_label(name):
    """Failure-dict label for a possibly-missing entry name.

    Invalid manifest entries may lack a usable name; a stable "(unnamed)"
    placeholder beats str(None)'s misleading "None".
    """
    if name is None or (isinstance(name, str) and not name):
        return "(unnamed)"
    return str(name)


def _phase_env_vars(ctx):
    """env_vars: persist + live-export environment variables.

    Runs FIRST in the phase table (order is load-bearing): install commands
    in any later phase of the same pass may reference these variables (e.g.
    an install command invoking ``$DEVROOT/...``). Each entry is
    ``{"name", "value"}``; ``~`` in the value expands to the user's home at
    apply time so committed manifests stay identity-free. The variable is
    exported into the live process + $CLAUDE_ENV_FILE every pass, and
    persisted (shell rc in-place update on Unix, User registry on Windows)
    when not already in the wanted state. The post-set re-check is
    authoritative.

    PATH is never an env_vars concern (spec directive 3): a PATH entry (any
    case) is rejected as a hard failure before any export or write -- PATH
    edits belong exclusively to ``path_entries`` + tool->PATH linkage, and
    an env_vars PATH entry would clobber the composed value they manage.
    """
    from .env_var_check import (
        check_env_var, export_env_var, is_valid_env_var_name, set_env_var,
    )

    vars_set = []
    for var_def in ctx.manifest.get("env_vars", []):
        name = var_def.get("name")
        value = var_def.get("value")
        if not isinstance(name, str) or not name or not isinstance(value, str):
            # Name the entry by its KEYS, never by its repr. An env_vars entry
            # is frequently an API key, and `{var_def!r}` dumps the value
            # alongside it -- into the log, the message surfaces, and now a
            # durable record. The keys identify the offending entry just as
            # well for an authoring error, which is all this failure is.
            ctx.fail(
                f"env_var: INVALID entry {sorted(var_def)!r} - needs string 'name' and 'value'",
                type="env_var",
                name=_entry_label(name),
                message=f"invalid env_vars entry {sorted(var_def)!r}: needs string 'name' and 'value'",
            )
            continue
        if not is_valid_env_var_name(name):
            ctx.fail(
                f"env_var {name}: FAILED - name is not a valid shell identifier",
                type="env_var",
                name=name,
                message=f"{name}: name is not a valid shell identifier",
            )
            continue
        if name.upper() == "PATH":
            ctx.fail(
                f"env_var {name}: REFUSED - PATH is managed by bootstrap path_entries, never env_vars",
                type="env_var",
                name=name,
                message=(
                    f"{name}: PATH is never an env_vars concern. PATH edits "
                    f"belong exclusively to bootstrap 'path_entries' (and "
                    f"the automatic tool->PATH linkage); remove this "
                    f"env_vars entry."
                ),
            )
            continue
        expanded = os.path.expanduser(value)
        exported = export_env_var(name, expanded)
        if exported:
            ctx.ok(f"env_var {name}: exported to CLAUDE_ENV_FILE")

        result = check_env_var(name, expanded, ctx.current_os)
        if result.passed:
            ctx.ok(f"env_var {name}: ok - {result.message}")
            continue
        set_ok, msg = set_env_var(name, expanded, ctx.current_os)
        recheck = check_env_var(name, expanded, ctx.current_os)
        if set_ok and recheck.passed:
            vars_set.append((name, msg))
        else:
            detail = msg if not set_ok else f"set reported '{msg}' but re-check failed: {recheck.message}"
            ctx.fail(
                f"env_var {name}: FAILED - {detail}",
                type="env_var",
                name=name,
                message=f"{name}: {detail}",
            )

    if vars_set:
        ctx.action(f"env vars set: {_join_items(vars_set)}")


def _phase_tools(ctx):
    """tools: resolve -> link-to-PATH -> download -> install.

    Consolidates successful installs into one line; failures stay per-line.
    """
    from .env_manifest import MachineRequiresResolver

    # One phase-shared identity lookup for `requires` entries. Construction
    # does no I/O; env.json is read (once, memoized) only if some entry in
    # this manifest actually declares `requires` -- a manifest without one
    # never resolves identity at all.
    machine_resolver = MachineRequiresResolver(ctx.project_dir)
    tools_installed = []
    for tool_def in ctx.manifest.get("tools", []):
        failure = _process_tool_entry(
            tool_def, ctx.current_os, ctx.data_dir, "",
            ctx.action_entries, ctx.ok_entries, tools_installed,
            plugin_name=ctx.plugin_name, machine_resolver=machine_resolver,
        )
        if failure:
            ctx.failures.append(failure)

    if tools_installed:
        ctx.action(
            f"tools installed: {_join_items(tools_installed)}",
            display=f"tools installed: {_join_names(tools_installed)}",
        )


def _phase_fonts(ctx):
    """fonts: download + per-user install when missing.

    Fonts are OS-agnostic, so the `download` block is normally flat
    ({url, sha256}); a per-OS nesting is still honored for the rare case it's
    needed. Install is unprivileged on every platform, so it runs silently
    here; a missing font is cosmetic (glyphs fall back to ASCII/emoji), so a
    failed download logs an action line and retries next session rather than
    blocking.
    """
    from .font_check import check_font, install_font

    fonts_installed = []
    for font_def in ctx.manifest.get("fonts", []):
        # `fonts` is a layered-mergeable section (user/project bootstrap.json),
        # so a hand-authored entry could omit `name`. Skip it with a logged
        # action rather than letting a KeyError abort the whole bootstrap run.
        name = font_def.get("name") if isinstance(font_def, dict) else None
        if not name:
            ctx.action("font: skipped malformed entry (missing 'name')")
            continue
        match = font_def.get("match") or name
        res = check_font(match)
        if res.passed:
            ctx.ok(f"font {name}: ok - {res.message}")
            continue

        dl_def = font_def.get("download", {})
        if isinstance(dl_def, dict) and "url" not in dl_def:
            dl_def = _resolve_download_def(dl_def, ctx.current_os) or {}
        if not (isinstance(dl_def, dict) and dl_def.get("url") and dl_def.get("sha256")):
            ctx.action(
                f"font {name}: not installed and no download declared for {ctx.current_os}",
                display=f"font {name}: no download declared",
            )
            continue

        inst = install_font(dl_def["url"], dl_def["sha256"], archive_type=dl_def.get("archive_type"))
        if inst.ok:
            recheck = check_font(match)
            if recheck.passed:
                fonts_installed.append((name, f"{len(inst.files)} files"))
            else:
                message = f"installed {len(inst.files)} files, but re-check failed: {recheck.message}"
                ctx.fail(
                    f"font {name}: FAILED - {message}",
                    type="font", name=name, message=message,
                )
        else:
            ctx.fail(
                f"font {name}: install failed - {inst.message}",
                type="font", name=name, message=inst.message,
            )

    if fonts_installed:
        ctx.action(f"fonts installed: {_join_items(fonts_installed)}")


def _phase_path_entries(ctx):
    """path_entries: persistent PATH remediation (shared with self-setup)."""
    _process_path_entries(
        ctx.manifest.get("path_entries", []), "",
        ctx.action_entries, ctx.ok_entries,
    )


def _released_ledger_path(marketplace, plugin_root):
    """Path of the released-package ledger a plugin's venv is held to, or None.

    The ledger is ``data/package-targets.json`` in the plugin's own marketplace
    clone (the location Claude Code records in known_marketplaces.json, else
    ``~/.claude/plugins/marketplaces/<marketplace>``). The clone is refreshed
    before any plugin check in a pass, so a release published since the last
    pass is visible in the same pass. Under ``CLAUDE_BOOTSTRAP_DATA_ROOT`` (a
    claudx session) the plugin runs from a working tree, and the ledger is that
    tree's ``data/package-targets.json`` -- the installed clone would describe
    releases, not the code under test. The path need not exist: a marketplace
    with no ledger registers no package (``venv_check.load_released_ledger``).
    """
    if os.environ.get("CLAUDE_BOOTSTRAP_DATA_ROOT"):
        return os.path.normpath(
            os.path.join(plugin_root, "..", "..", "data", "package-targets.json"))
    from .marketplace_lifecycle import marketplace_install_location
    clone = marketplace_install_location(marketplace) if marketplace else ""
    if not clone and marketplace:
        clone = os.path.join(
            os.path.expanduser("~"), ".claude", "plugins", "marketplaces", marketplace)
    return os.path.join(clone, "data", "package-targets.json") if clone else None


def _phase_venv(ctx):
    """venv: the shared check -> uv sync -> re-check flow (ensure_venv).

    A plugin venv is held to the released-package ledger (U6); the layered
    manifest's venv has no marketplace of its own and is not.
    """
    ledger = (
        None if ctx.plugin_name == _LAYERED_MANIFEST_NAME
        else _released_ledger_path(ctx.marketplace, ctx.plugin_root)
    )
    _process_venv_def(
        ctx.manifest["venv"], ctx.data_dir, ctx.plugin_root, "", "venv",
        ctx.action_entries, ctx.ok_entries, ctx.failures,
        plugin_name=ctx.plugin_name,
        extras=ctx.manifest["venv"].get("extras", []),
        quiet_entries=ctx.quiet_entries,
        released_ledger=ledger,
    )


def _phase_git_deps(ctx):
    """git_deps: delegate convergence and log its authoritative result."""
    from .git_dep_check import ensure_git_dep

    for dep_def in ctx.manifest.get("git_deps", []):
        result, entries = ensure_git_dep(dep_def, ctx.data_dir)
        for entry in entries:
            ctx.action(f"git {result.subject}: {entry}")
        if result.passed:
            ctx.ok(f"git {result.subject}: ok - {result.message}")
        else:
            ctx.fail(
                f"git {result.subject}: FAILED - {result.message}",
                type="git_dep",
                name=result.subject,
                message=result.message,
                remediation_cmd=result.remediation_cmd,
            )


def _phase_git_config(ctx):
    """git_config: converge project-local Git configuration entries."""
    from pathlib import Path

    from .git_config_check import check_git_config, write_git_config

    if not ctx.project_dir:
        ctx.ok("git_config: skipped (no project directory)")
        return

    project_dir = Path(ctx.project_dir)
    for entry in ctx.manifest.get("git_config", []):
        key = entry.get("key") if isinstance(entry, dict) else None
        value = entry.get("value") if isinstance(entry, dict) else None
        if not isinstance(key, str) or not key or not isinstance(value, str) or not value:
            ctx.fail(
                f"git config: INVALID entry {entry!r}",
                type="git_config",
                message="entries need non-empty string 'key' and 'value'",
            )
            continue

        result = check_git_config(project_dir, key, value)
        if result.passed:
            ctx.ok(f"git config {key}: ok")
            continue
        result = write_git_config(project_dir, key, value)
        if result.passed:
            ctx.action(f"git config {key}: set to {value}")
        else:
            ctx.fail(
                f"git config {key}: FAILED - {result.message}",
                type="git_config",
                key=key,
                message=result.message,
            )


_AGENT_SKILLS_FAILURE_KWARGS = {
    "type": "agent_skills_link",
    "persist_across_sessions": True,
    "ask_reason": "action",
}


def _run_codex_hook_setup(project_dir, *, console=False, existing_failures=()):
    """Install the user Codex adapter and remove the legacy project adapter.

    The returned lists follow the engine's normal ``(actions, oks, failures)``
    convention. The cleanup runs for every project pass, while installation
    remains gated by the existing Codex-detected, clean, non-console pass.
    """
    from . import codex_hook

    if project_dir:
        codex_hook.strip_project_codex_hook(project_dir)

    if not project_dir or console or existing_failures:
        return [], [], []

    # Use the bootstrap plugin's single Codex detector.  A project should not
    # acquire a Codex-only hook merely because Claude bootstrap happened to run;
    # installing Codex later causes the next normal pass to converge it.
    from . import codex_detection
    if not codex_detection.detect_codex().available:
        return [], [], []

    try:
        from .codex_hook import CodexHookError, ensure_user_codex_hook
        result = ensure_user_codex_hook()
    except CodexHookError as exc:
        detail = "cannot install user Codex hook: %s" % exc
        return (
            ["codex user hook: FAILED - %s" % exc],
            [],
            [{
                "type": "codex_hook",
                "plugin": "bootstrap",
                "message": detail,
                "agent_msg": (
                    "%s. Bootstrap will retry after the user Codex hook "
                    "path is writable and its JSON is valid." % detail
                ),
                "persist_across_sessions": True,
                "ask_reason": "action",
            }],
        )

    if result.changed:
        return ["codex hook: installed %s; Codex needs /hooks review" % result.path], [], []
    return [], ["codex hook: already current %s" % result.path], []


def _run_agent_skills_link_check(project_dir, agent_skills_link_value):
    """agent_skills_link: link <project>/.agents/skills -> .claude/skills for
    Codex, once per pass. Deliberately NOT dispatched via _MANIFEST_PHASES
    (that table's dispatch is truthy-gated at _process_manifest, so a
    boolean opt-out whose meaningful value is `false` cannot be an ordinary
    phase entry -- see agent_skills_check.py's module docstring and D1-D8 in
    the design). Returns (action_entries, ok_entries, failures).

    All decision logic and filesystem/VCS work lives in
    bootstrap_lib.agent_skills_check; this function owns every user-facing
    message and routes outcomes through _ManifestContext.ok/action/fail so
    the "one outcome per check" contract is structural here too.

    Takes only (project_dir, agent_skills_link_value): the check needs no
    manifest config or variables, so the _ManifestContext below is built with
    an empty manifest ({}) whose config/variables never load -- current_os,
    data_dir, and plugin_root were formerly-accepted params that only ever
    filled that context and were never read back by anything in this
    function or _resolve_agent_skills_fix.
    """
    from .agent_skills_check import (
        check_project_agent_skills_link, create_agent_skills_link,
    )

    ctx = _ManifestContext(
        {}, None, None, None,
        [], [], "bootstrap", project_dir, True,
        marketplace="bootstrap",
    )

    if not project_dir:
        # D8: project_dir is optional (args.project_dir at engine.py); never
        # build a path from None. Mirrors _phase_git_config's no-project skip.
        ctx.ok("agent skills link: skipped (no project directory)")
        return ctx.action_entries, ctx.ok_entries, ctx.failures

    root_label = "project:%s" % os.path.abspath(project_dir)

    def _fail(message, detail_message):
        ctx.fail(
            "agent skills link (%s): failed; %s" % (root_label, message),
            message=detail_message,
            **_AGENT_SKILLS_FAILURE_KWARGS,
        )

    outcome = check_project_agent_skills_link(project_dir, agent_skills_link_value)
    status = outcome.status

    if status == "existing":
        ctx.ok(
            "agent skills link (%s): skipped; .agents/skills already exists; "
            "delete it to rebuild" % root_label
        )
    elif status == "lstat_error":
        _fail("cannot stat .agents/skills: %s" % outcome.detail, outcome.detail)
    elif status == "not_directory":
        _fail("root is not a directory", "root is not a directory")
    elif status == "not_worktree":
        ctx.ok(
            "agent skills link (%s): skipped; no repository root marker" % root_label
        )
    elif status == "not_toplevel":
        ctx.ok(
            "agent skills link (%s): skipped; not the repository root (%s)"
            % (root_label, outcome.toplevel)
        )
    elif status == "root_check_error":
        _fail("cannot determine repository root: %s" % outcome.detail, outcome.detail)
    elif status == "invalid_option":
        _fail("agent_skills_link must be a boolean", "agent_skills_link must be a boolean")
    elif status == "opt_out":
        ctx.ok("agent skills link (%s): skipped; agent_skills_link is false" % root_label)
    elif status == "codex_unavailable":
        ctx.ok(
            "agent skills link (%s): skipped; Codex CLI unavailable: %s"
            % (root_label, outcome.detail)
        )
    elif status == "source_missing":
        ctx.ok(
            "agent skills link (%s): skipped; .claude/skills is not a directory"
            % root_label
        )
    elif status == "source_empty":
        ctx.ok("agent skills link (%s): skipped; .claude/skills is empty" % root_label)
    elif status == "source_read_error":
        _fail("cannot read .claude/skills: %s" % outcome.detail, outcome.detail)
    elif status == "fixable":
        fix = create_agent_skills_link(project_dir)
        _resolve_agent_skills_fix(ctx, root_label, project_dir,
                                   agent_skills_link_value, fix)
    else:  # pragma: no cover - defensive; every status above is exhaustive
        _fail("unrecognized check status %r" % status, "unrecognized check status %r" % status)

    return ctx.action_entries, ctx.ok_entries, ctx.failures


def _resolve_agent_skills_fix(ctx, root_label, project_dir,
                               agent_skills_link_value, fix):
    """Report the fixer's outcome, running the authoritative re-check
    (design step 12) before allowing a success to be reported as `action`."""
    from .agent_skills_check import SOURCE_DISPLAY, check_project_agent_skills_link

    def _fail(message, detail_message):
        ctx.fail(
            "agent skills link (%s): failed; %s" % (root_label, message),
            message=detail_message,
            **_AGENT_SKILLS_FAILURE_KWARGS,
        )

    if fix.status == "race_existing":
        ctx.ok(
            "agent skills link (%s): skipped; .agents/skills already exists; "
            "delete it to rebuild" % root_label
        )
        return
    if fix.status == "mkdir_failed":
        _fail("could not create .agents: %s" % fix.detail, fix.detail)
        return
    if fix.status == "vcs_failed":
        _fail("VCS exclusion failed: %s" % fix.detail, fix.detail)
        return
    if fix.status == "vcs_failed_cleanup_failed":
        _fail(
            "VCS exclusion failed: %s; cleanup failed: %s; delete .agents "
            "before retrying" % (fix.detail, fix.cleanup_detail),
            fix.detail,
        )
        return
    if fix.status == "link_failed":
        _fail(
            "link creation failed: %s; VCS exclusion remains for retry" % fix.detail,
            fix.detail,
        )
        return
    if fix.status == "link_failed_cleanup_failed":
        _fail(
            "link creation failed: %s; cleanup failed: %s; delete .agents "
            "before retrying" % (fix.detail, fix.cleanup_detail),
            fix.detail,
        )
        return
    if fix.status == "verify_error":
        _fail("cannot verify .agents after creation: %s" % fix.detail, fix.detail)
        return
    if fix.status != "created":  # pragma: no cover - defensive
        _fail("unrecognized fix status %r" % fix.status, "unrecognized fix status %r" % fix.status)
        return

    # Design step 12: the authoritative re-check. Its first operation is
    # lstat(".agents"), which the .agents we just created will satisfy
    # immediately -- so this call is cheap, not a second full check.
    recheck = check_project_agent_skills_link(project_dir, agent_skills_link_value)
    if recheck.status == "lstat_error":
        _fail("cannot verify .agents after creation: %s" % recheck.detail, recheck.detail)
        return
    if recheck.status != "existing":
        _fail(".agents/skills is absent after creation",
              ".agents/skills is absent after creation")
        return

    ctx.action(
        "agent skills link (%s): created .agents/skills -> %s using %s; %s"
        % (root_label, SOURCE_DISPLAY, fix.mechanism, fix.vcs_result)
    )


_PROJECT_LINKS_FAILURE_KWARGS = {
    "type": "project_links",
    "persist_across_sessions": True,
    "ask_reason": "action",
}


def _run_project_links_check(project_dir, merged_links_value):
    """links: make each declared project path a link to its target, once per pass.

    Provenance: declarations come ONLY from <project>/.claude/bootstrap.json
    (bootstrap_lib.project_links_check.read_project_links). ``merged_links_value``
    is the merged layered manifest's ``links`` and is used only to notice a
    value that did not come from that file (user layer, .local layers), which
    is reported as ignored. Deliberately NOT in _MANIFEST_PHASES: that table
    dispatches the merged manifest, which cannot say which layer a value came
    from. Returns (action_entries, ok_entries, failures); every declaration
    yields exactly one entry.
    """
    from .project_links_check import (
        check_project_link, create_project_link, read_project_links,
    )

    ctx = _ManifestContext(
        {}, None, None, None,
        [], [], "bootstrap", project_dir, True,
        marketplace="bootstrap",
    )
    if not project_dir:
        ctx.ok("project links: skipped (no project directory)")
        return ctx.action_entries, ctx.ok_entries, ctx.failures

    label = "project:%s" % os.path.abspath(project_dir)
    declared = read_project_links(project_dir)

    if merged_links_value is not None and merged_links_value != declared.links_value:
        ctx.action(
            "project links (%s): ignored `links` declared outside "
            "<project>/.claude/bootstrap.json; only that tracked file may "
            "declare links" % label
        )

    if declared.status == "absent":
        ctx.ok("project links (%s): none declared; no project manifest" % label)
        return ctx.action_entries, ctx.ok_entries, ctx.failures
    if declared.status == "unreadable":
        ctx.ok("project links (%s): skipped; project manifest unreadable (%s)"
               % (label, declared.detail))
        return ctx.action_entries, ctx.ok_entries, ctx.failures
    if declared.status == "no_links":
        ctx.ok("project links (%s): none declared" % label)
        return ctx.action_entries, ctx.ok_entries, ctx.failures

    def _fail(path, message):
        ctx.fail(
            "project links (%s): %s: failed; %s" % (label, path, message),
            message=message, **_PROJECT_LINKS_FAILURE_KWARGS,
        )

    if not declared.declarations and not declared.invalid:
        ctx.ok("project links (%s): none declared; links list is empty" % label)

    for bad in declared.invalid:
        _fail(bad.path, "invalid declaration; %s" % bad.detail)

    for decl in declared.declarations:
        outcome = check_project_link(project_dir, decl)
        status = outcome.status
        if status == "ok_same":
            ctx.ok("project links (%s): %s -> %s: already linked"
                   % (label, decl.path, decl.target))
        elif status == "fixable":
            fix = create_project_link(project_dir, decl)
            if not fix.ok:
                _fail(decl.path, "could not create link (%s)%s" % (
                    fix.status, "; " + fix.detail if fix.detail else ""))
                continue
            recheck = check_project_link(project_dir, decl)
            if recheck.status != "ok_same":
                _fail(decl.path, "link not in place after creation (%s: %s)"
                      % (recheck.status, recheck.detail))
                continue
            ctx.action("project links (%s): created %s -> %s using %s"
                       % (label, decl.path, decl.target, fix.mechanism))
        elif status == "invalid":
            _fail(decl.path, "invalid; %s" % outcome.detail)
        else:   # wrong_target, not_link, target_missing, not_ignored
            _fail(decl.path, "%s; %s" % (status, outcome.detail))

    return ctx.action_entries, ctx.ok_entries, ctx.failures


def _phase_sync_to_data(ctx):
    """sync_to_data: copy plugin source dirs to the stable data dir.

    Rule: successful outcomes -> ok_entries (verbose-only); failures/actions ->
    action_entries (always shown).
    """
    import shutil

    for sync_def in ctx.manifest.get("sync_to_data", []):
        if not isinstance(sync_def, dict) or "src" not in sync_def or "dst" not in sync_def:
            ctx.fail(
                f"sync_to_data: FAILED - malformed entry (requires 'src' and 'dst'): {sync_def!r}",
                type="sync_to_data", message="malformed sync_to_data entry (requires 'src' and 'dst')",
            )
            continue
        src_rel = sync_def["src"]
        dst_rel = sync_def["dst"]
        src = os.path.join(ctx.plugin_root, src_rel)
        dst = os.path.join(ctx.data_dir, dst_rel)
        if not os.path.isdir(src):
            ctx.fail(
                f"sync {src_rel} -> {dst_rel}: FAILED - source not found",
                type="sync_to_data",
                src=src_rel,
                dst=dst_rel,
                message=f"source directory not found: {src}",
            )
            continue
        try:
            os.makedirs(dst, exist_ok=True)
            shutil.copytree(src, dst, dirs_exist_ok=True)
            _ensure_shell_scripts_executable(dst)
        except OSError as e:
            ctx.fail(
                f"sync {src_rel} -> {dst_rel}: FAILED - {e}",
                type="sync_to_data", src=src_rel, dst=dst_rel, message=str(e),
            )
            continue
        ctx.ok(f"sync {src_rel} -> {dst_rel}: ok")


def _ensure_shell_scripts_executable(root):
    """Grant exec on synced *.sh files wherever read is granted.

    Marketplace clones can lose the exec bit (mode committed as 100644,
    core.fileMode=false, Windows checkouts), and copytree preserves the
    stripped mode — leaving e.g. a synced statusline.sh that the harness
    cannot execute (EACCES, silent blank statusline).
    """
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            if not name.endswith(".sh"):
                continue
            path = os.path.join(dirpath, name)
            mode = os.stat(path).st_mode
            os.chmod(path, mode | ((mode & 0o444) >> 2))


# Marketplaces for which a `pin` was declared by a manifest processed earlier
# in THIS engine run. The layered user manifest (the recommended pin home) is
# processed in Step 3c, BEFORE plugin bootstrap.json files in Step 4 — without
# this guard, a plugin manifest's unpinned entry for the same marketplace
# (e.g. bootstrap's own plugins-kit entry) would unpin/update it right after
# the layered pin was applied. One engine process == one run, so no reset is
# needed outside tests.
_pinned_marketplaces_this_run = set()

# Pass-level marketplace state written by the Step 3c-mkt barrier:
#   settled  -- marketplace names the barrier already processed this pass; a
#               later marketplaces phase (layered Step 3c, Step 4) reports them
#               as settled instead of fetching or failing a second time.
#   unusable -- names the barrier could not add and that have no clone; every
#               later plugins phase stands down on installs from them, whichever
#               manifest declared the plugins.
# Reset by _main on entry and exit.
_marketplace_pass = {"settled": set(), "unusable": set()}


def _reset_marketplace_pass():
    _marketplace_pass["settled"].clear()
    _marketplace_pass["unusable"].clear()


def _marketplace_barrier(layered_manifest, plugin_infos, current_os, data_dir,
                         plugin_root, project_dir, engine_version,
                         action_entries, ok_entries, quiet_entries):
    """Step 3c-mkt: settle every declared marketplace before any plugin check.

    Runs _phase_marketplaces over the layered manifest, then over each enabled
    plugin's bootstrap.json in Step 4 order, so pin precedence is exactly the
    in-order behaviour. A manifest that fails to parse, is not an object, or
    whose ``requires_bootstrap`` this engine does not meet is skipped here; its
    own Step 4 processing reports it. Entries land in bootstrap's own section,
    prefixed ``config:`` or ``<plugin>:``. Returns the failures.

    Without a resolvable ``claude`` CLI the barrier does nothing: on a fresh
    extension-only machine the CLI arrives through bootstrap's own ``tools``
    phase in Step 4, and each manifest's in-order marketplaces phase then runs
    exactly as before (tools before marketplaces).
    """
    from .marketplace_lifecycle import resolve_claude_cli

    if not resolve_claude_cli():
        return []

    sources = []
    if layered_manifest and layered_manifest.get("marketplaces"):
        sources.append((_LAYERED_MANIFEST_NAME, layered_manifest, data_dir,
                        plugin_root, ""))
    for pi in plugin_infos:
        path = os.path.join(pi.install_path, "bootstrap.json")
        try:
            with open(path, "r") as f:
                manifest = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(manifest, dict) or not manifest.get("marketplaces"):
            continue
        if _requires_bootstrap_unmet(manifest, engine_version):
            continue
        sources.append((pi.name, manifest, _plugin_data_dir(data_dir, pi),
                        pi.install_path, pi.marketplace))

    failures = []
    for name, manifest, ctx_data_dir, ctx_root, marketplace in sources:
        actions, oks, quiets = [], [], []
        ctx = _ManifestContext(
            manifest, current_os, ctx_data_dir, ctx_root, actions, oks, name,
            project_dir, True, quiet_entries=quiets, marketplace=marketplace,
        )
        ctx.marketplace_barrier = True
        _phase_marketplaces(ctx)
        prefix = f"{name}: "
        action_entries.extend(_reprefix(e, prefix) for e in actions)
        ok_entries.extend(_reprefix(e, prefix) for e in oks)
        quiet_entries.extend(_reprefix(e, prefix) for e in quiets)
        failures.extend(ctx.failures)
        _marketplace_pass["unusable"].update(ctx.unusable_marketplaces)
        _marketplace_pass["settled"].update(
            m.get("name") for m in manifest.get("marketplaces", []) if m.get("name"))
    return failures


def _report_marketplace_add_failure(ctx, mkt_name, source_url, add_result,
                                    auth_help=""):
    """Report ONE failed `marketplace add`, and mark the marketplace unusable.

    Three things the plain ctx.fail() at this site used to get wrong:

    * The raw CLI output (a multi-line git/SSH blob) went into the failure
      `message`, which is collated onto ONE display line -- so a single failure
      could blow up the whole message. It now goes to the log via ctx.quiet()
      and to the pass record via `detail`, and the message carries a classified
      one-clause cause.
    * Nothing told the user what to DO. An SSH `publickey` denial is durable:
      without a way out it re-reports every session forever. `user_msg` names
      both exits and `agent_msg` asks Claude to find out which one the user
      wants.
    * The plugins phase went on to attempt every plugin from the marketplace we
      had just failed to add. Recording the name here is what lets it stand
      down (see the matching block in _phase_plugins).

    Marking is conditional on the marketplace being genuinely absent: an add can
    fail while a clone from an earlier session is still on disk and still able
    to serve installs, and suppressing those plugins would hide work that would
    have succeeded.
    """
    from .marketplace_lifecycle import access_hint, check_marketplace_exists

    hint = access_hint(add_result, auth_help)
    hint_note = f" {hint}" if hint else ""
    if not check_marketplace_exists(mkt_name).passed:
        ctx.unusable_marketplaces.add(mkt_name)
    if add_result.detail:
        ctx.quiet(
            f"marketplace {mkt_name}: add failed, full CLI output:\n{add_result.detail}"
        )
    source_note = f" ({source_url})" if source_url else ""
    ctx.fail(
        f"marketplace {mkt_name}: {add_result.message}{hint_note}",
        display=f"marketplace {mkt_name}: add failed{hint_note}",
        detail=add_result.detail or None,
        type="marketplace", name=mkt_name,
        message=f"{add_result.message}{hint_note}",
        user_msg=(
            f"marketplace {mkt_name}: {add_result.message}. Either fix access to "
            f"the repository, or set \"enabled\": false on that marketplaces[] "
            f"entry to stop retrying it every session.{hint_note}"
        ),
        agent_msg=(
            f"Marketplace {mkt_name}{source_note} could not be added: "
            f"{add_result.message}. The engine already attempted the add in this "
            f"pass, so do not retry it. The full CLI output is in the plugin's "
            f"bootstrap.log. Ask the user which they want: fix access to the "
            f"repository, or stop the retry by setting \"enabled\": false on the "
            f"{mkt_name} entry in the bootstrap.json layer that declares it "
            f"(see skills/bootstrap/references/manifest-reference.md, "
            f"marketplaces[]).{hint_note}"
        ),
    )


def _retry_over_https(ctx, mkt_def, mkt_name, result, retry):
    """Opt-in `https_fallback`: retry a marketplace CLI call once over HTTPS.

    ``result`` is the failed LifecycleResult of an add or refresh; ``retry`` is
    a zero-argument callable repeating that call. Returns the result to act on:
    the retry's result when the fallback applied, else ``result`` unchanged.
    Nothing is touched unless the entry sets `https_fallback`, its source is a
    GitHub SSH address, and the failure is the SSH auth cause.
    """
    from .marketplace_lifecycle import (
        enable_https_fallback, github_ssh_source, is_ssh_auth_failure,
    )

    if not mkt_def.get("https_fallback"):
        return result
    source = mkt_def.get("source", "")
    parsed = github_ssh_source(source)
    if parsed is None:
        ctx.quiet(
            f"marketplace {mkt_name}: https_fallback ignored, source is not a "
            f"GitHub SSH address")
        return result
    if not is_ssh_auth_failure(result):
        return result
    ok, owner, note = enable_https_fallback(source)
    if not ok:
        ctx.quiet(f"marketplace {mkt_name}: https_fallback not applied: {note}")
        return result
    retried = retry()
    if retried.passed:
        ctx.action(
            f"marketplace {mkt_name}: SSH unavailable; using HTTPS with the gh "
            f"login for github.com/{owner}/",
            display=f"marketplace {mkt_name}: HTTPS fallback")
    else:
        ctx.quiet(
            f"marketplace {mkt_name}: retry over HTTPS failed: {retried.message}")
    return retried


def _phase_marketplaces(ctx):
    """marketplaces: register + pin/unpin + (alwaysUpdate) refresh.

    Runs before json_entries — marketplaces must be cloned before we merge
    fields like autoUpdate into known_marketplaces.json.

    Pin semantics: a `pin` (git committish) snapshots the entire marketplace
    clone — it freezes FUTURE drift but never downgrades plugins already past
    the snapshot. `pin` takes precedence over `alwaysUpdate`. A pin-only entry
    (no `source`) works when the marketplace is already registered — the
    common case for a pin declared in a layered user manifest. When `pin` is
    absent but the marker file records one, the pin is released (branch
    restored + marketplace updated).
    """
    from .marketplace_lifecycle import (
        access_hint,
        check_marketplace_exists, check_marketplace_current,
        add_marketplace, remove_marketplace, update_marketplace,
        apply_marketplace_pin, release_marketplace_pin, remove_marketplace_pin_marker,
        load_pin_markers,
        resolve_claude_cli,
    )

    # Precondition: every operation below shells out to the `claude` CLI, so
    # without it there is nothing to attempt. Stand down in one line rather
    # than letting each entry fail separately -- and report it with action(),
    # NOT fail(): the tools phase has already surfaced the real, actionable
    # problem, so adding per-entry failures here would only pad the fix-all
    # list with items that cannot succeed.
    if not resolve_claude_cli():
        entries = ctx.manifest.get("marketplaces", [])
        # Pin intent is CLI-INDEPENDENT state and must survive the stand-down.
        # resolve_claude_cli() is un-memoized precisely because the answer can
        # flip mid-pass (the tools phase installs the CLI and PATH-links it in
        # process), so a LATER manifest's phase can run the loop this one
        # skipped. If this stand-down dropped the pin record, that later
        # manifest's unpinned entry would take the load_pin_markers() branch
        # and silently release a pin the user declared here -- the exact
        # cross-manifest failure _pinned_marketplaces_this_run exists to
        # prevent. Record it before returning, mirroring the unconditional
        # "record pin intent even if applying fails below" in the loop.
        for mkt_def in entries:
            if mkt_def.get("pin") and mkt_def.get("name"):
                _pinned_marketplaces_this_run.add(mkt_def["name"])
        skipped = len(entries)
        ctx.action(
            f"marketplaces: skipped {skipped} "
            f"{'entry' if skipped == 1 else 'entries'} - claude CLI unavailable "
            f"(see the `claude` tool entry)"
        )
        return

    barrier = getattr(ctx, "marketplace_barrier", False)
    for mkt_def in ctx.manifest.get("marketplaces", []):
        mkt_name = mkt_def.get("name", "")
        source_url = mkt_def.get("source", "")
        pin = mkt_def.get("pin", "")
        if not mkt_name:
            continue

        if not barrier and mkt_name in _marketplace_pass["settled"]:
            # Step 3c-mkt already processed every declaration of this
            # marketplace, in this same manifest order; repeating it would
            # fetch twice and report any failure twice.
            ctx.ok(f"marketplace {mkt_name}: settled earlier this pass")
            continue

        # remove / enabled:false -- deregister the marketplace (and its plugins)
        # via `claude plugin marketplace remove`. Takes precedence over every
        # other field (pin/source/alwaysUpdate are meaningless for a marketplace
        # we are tearing down). Idempotent: an already-absent marketplace is a
        # quiet ok, so the directive can sit in a checked-in layer forever
        # without erroring once the removal has happened.
        if mkt_def.get("remove") or mkt_def.get("enabled") is False:
            if not check_marketplace_exists(mkt_name).passed:
                marker_result = remove_marketplace_pin_marker(mkt_name)
                if marker_result.passed:
                    ctx.ok(f"marketplace {mkt_name}: already removed")
                else:
                    ctx.fail(
                        f"marketplace {mkt_name}: {marker_result.message}",
                        display=f"marketplace {mkt_name}: remove cleanup failed",
                        type="marketplace", name=mkt_name,
                        message=marker_result.message,
                    )
                continue
            rm_result = remove_marketplace(mkt_name)
            if rm_result.passed:
                marker_result = remove_marketplace_pin_marker(mkt_name)
                if marker_result.passed:
                    ctx.action(f"marketplace {mkt_name}: removed")
                else:
                    ctx.fail(
                        f"marketplace {mkt_name}: removed; {marker_result.message}",
                        display=f"marketplace {mkt_name}: remove cleanup failed",
                        type="marketplace", name=mkt_name,
                        message=marker_result.message,
                    )
            else:
                ctx.fail(
                    f"marketplace {mkt_name}: {rm_result.message}",
                    display=f"marketplace {mkt_name}: remove failed",
                    detail=rm_result.detail or None,
                    type="marketplace", name=mkt_name, message=rm_result.message,
                )
            continue

        if pin:
            # Record pin intent even if applying fails below — a later
            # manifest's unpinned entry must never unpin a declared pin.
            _pinned_marketplaces_this_run.add(mkt_name)

            mkt_result = check_marketplace_exists(mkt_name)
            if not mkt_result.passed:
                if not source_url:
                    ctx.fail(
                        f"marketplace {mkt_name}: pin '{pin}' declared but the marketplace is not registered and no source is declared to add it",
                        display=f"marketplace {mkt_name}: pin unresolvable",
                        type="marketplace", name=mkt_name,
                        message="pin declared for an unregistered marketplace with no source",
                    )
                    continue
                add_result = add_marketplace(source_url, mkt_name)
                if not add_result.passed:
                    add_result = _retry_over_https(
                        ctx, mkt_def, mkt_name, add_result,
                        lambda: add_marketplace(source_url, mkt_name))
                if add_result.passed:
                    # rule5-exempt: a marketplace URL, not a filesystem path
                    ctx.action(f"marketplace {mkt_name}: added ({source_url})")
                else:
                    _report_marketplace_add_failure(
                        ctx, mkt_name, source_url, add_result,
                        auth_help=mkt_def.get("auth_help", ""))
                    continue

            if mkt_def.get("alwaysUpdate"):
                # pin takes precedence: skip the stale-check/update path.
                ctx.action(
                    f"marketplace {mkt_name}: alwaysUpdate ignored while pinned",
                    display=f"marketplace {mkt_name}: pinned",
                )

            pin_result = apply_marketplace_pin(mkt_name, pin)
            if pin_result.passed:
                if pin_result.status == "pinned":
                    ctx.action(f"marketplace {mkt_name}: pinned at {pin_result.sha[:8]}")
                else:
                    ctx.ok(f"marketplace {mkt_name}: pinned at {pin_result.sha[:8]}")
            else:
                ctx.fail(
                    f"marketplace {mkt_name}: pin failed - {pin_result.message}",
                    type="marketplace", name=mkt_name, message=pin_result.message,
                )
            continue

        if mkt_name in _pinned_marketplaces_this_run:
            # A pin for this marketplace was declared by an earlier manifest
            # this run; this unpinned entry must not unpin it or update past it.
            ctx.ok(f"marketplace {mkt_name}: pinned earlier this run (skipping update checks)")
            continue

        if mkt_name in load_pin_markers():
            # Pin was removed from the manifest but the marker remains: release
            # it (restore default branch + recorded autoUpdate), then run the
            # normal update path so the clone catches up with its remote.
            rel = release_marketplace_pin(mkt_name)
            if rel.passed:
                upd = update_marketplace(mkt_name)
                if not upd.passed:
                    upd = _retry_over_https(
                        ctx, mkt_def, mkt_name, upd,
                        lambda: update_marketplace(mkt_name))
                if upd.passed:
                    ctx.action(f"marketplace {mkt_name}: unpinned, {rel.message} + updated")
                else:
                    ctx.fail(
                        f"marketplace {mkt_name}: unpinned, {rel.message}; {upd.message}",
                        display=f"marketplace {mkt_name}: update failed",
                        type="marketplace", name=mkt_name, message=upd.message,
                    )
            else:
                ctx.fail(
                    f"marketplace {mkt_name}: unpin failed - {rel.message}",
                    type="marketplace", name=mkt_name, message=rel.message,
                )
            continue

        if not source_url:
            continue

        mkt_result = check_marketplace_exists(mkt_name)
        if mkt_result.passed:
            # Check if alwaysUpdate is set — if so, check for updates
            if mkt_def.get("alwaysUpdate"):
                current_result = check_marketplace_current(mkt_name)
                if current_result.passed:
                    ctx.ok(f"marketplace {mkt_name}: up to date")
                else:
                    upd_result = update_marketplace(mkt_name)
                    if not upd_result.passed:
                        upd_result = _retry_over_https(
                            ctx, mkt_def, mkt_name, upd_result,
                            lambda: update_marketplace(mkt_name))
                    if upd_result.passed:
                        # Marketplace refresh is the *mechanism* by which plugin
                        # updates happen; the plugin updates themselves are the
                        # user-visible outcome. Demote to verbose-only.
                        ctx.ok(f"marketplace {mkt_name}: updated (alwaysUpdate)")
                    else:
                        upd_hint = access_hint(
                            upd_result, mkt_def.get("auth_help", ""))
                        upd_note = f" {upd_hint}" if upd_hint else ""
                        ctx.fail(
                            f"marketplace {mkt_name}: {upd_result.message}{upd_note}",
                            display=f"marketplace {mkt_name}: update failed{upd_note}",
                            detail=upd_result.detail or None,
                            type="marketplace", name=mkt_name,
                            message=f"{upd_result.message}{upd_note}",
                        )
            else:
                ctx.ok(f"marketplace {mkt_name}: ok")
        else:
            # Auto-add marketplace via CLI
            add_result = add_marketplace(source_url, mkt_name)
            if not add_result.passed:
                add_result = _retry_over_https(
                    ctx, mkt_def, mkt_name, add_result,
                    lambda: add_marketplace(source_url, mkt_name))
            if add_result.passed:
                # rule5-exempt: a marketplace URL, not a filesystem path
                ctx.action(f"marketplace {mkt_name}: added ({source_url})")
            else:
                _report_marketplace_add_failure(
                    ctx, mkt_name, source_url, add_result,
                    auth_help=mkt_def.get("auth_help", ""))


def _phase_plugins(ctx):
    """plugins: install / scope / enable / update declared plugin refs.

    Successful actions accumulate per (marketplace, verb) and are emitted as
    consolidated lines after the loop: "<mkt>: updated <name> [old -> new], ...".
    Failures and one-off warnings stay per-line to preserve detail.
    """
    from .marketplace_lifecycle import (
        LifecycleResult, check_plugin_installed, install_plugin,
        enable_plugin_in_claude, disable_plugin_at_scope,
        check_plugin_enabled_at_scope,
        enable_plugin_at_scope,
        check_plugin_version, check_plugin_min_version,
        update_plugin, ensure_registry_scope,
        pinned_marketplace_sha,
        resolve_claude_cli,
    )

    # See the matching gate in _phase_marketplaces: resolve once, stand down in
    # one line, and add no failures -- the `claude` tool entry owns the
    # actionable report.
    if not resolve_claude_cli():
        skipped = len(ctx.manifest.get("plugins", []))
        ctx.action(
            f"plugins: skipped {skipped} "
            f"{'entry' if skipped == 1 else 'entries'} - claude CLI unavailable "
            f"(see the `claude` tool entry)"
        )
        return

    entries = ctx.manifest.get("plugins", [])
    # Second stand-down, same rationale as the CLI gate above but per
    # marketplace: a plugin cannot be INSTALLED from a marketplace that could
    # not be added and is not on disk, and every such attempt fails
    # identically. One line names the cause and points at the entry that owns
    # it, instead of N failures that all restate a fault the marketplace entry
    # already reported. action(), not fail() -- the marketplace failure is the
    # actionable item.
    #
    # Scope is the INSTALL, not the entry. Everything else the loop does for a
    # declared plugin -- disabling it, fixing its scope, enabling it at one --
    # is local settings work that succeeds whether or not the marketplace is
    # reachable. Dropping those entries wholesale meant an `enabled: false`
    # entry silently never got disabled while the line reported only a skip.
    #
    # getattr: a phase must tolerate a context stub that predates this
    # attribute (tests build minimal recording contexts).
    unusable = (set(getattr(ctx, "unusable_marketplaces", None) or ())
                | _marketplace_pass["unusable"])
    # The key is the marketplace HALF of the ref, an exact name match (refs are
    # "<marketplace>:<plugin>"), not a prefix test. It can miss when the
    # manifest's `name` differs from the name the CLI registers; that degrades
    # to the previous per-entry behaviour rather than to a wrong skip. A
    # marketplace the Step 3c-mkt barrier found unusable is known pass-wide
    # (_marketplace_pass), whichever manifest declared the plugins.
    installs_skipped = {}       # mkt -> [ref]

    plugins_installed = {}      # mkt -> [(name, detail)]
    plugins_updated = {}        # mkt -> [(name, detail)]
    plugins_enabled = {}        # mkt -> [(name, detail)]
    plugins_disabled = {}       # mkt -> [(name, detail)]

    def _bucket(d, plugin_ref, detail):
        mkt, name = (plugin_ref.split(":", 1) if ":" in plugin_ref else ("", plugin_ref))
        d.setdefault(mkt, []).append((name, detail))

    for plugin_def in entries:
        plugin_ref = plugin_def.get("ref", "")
        enabled = plugin_def.get("enabled", True)
        desired_scope = plugin_def.get("scope", "user")
        min_version = plugin_def.get("min_version", "")
        install_mode = plugin_def.get("install", "auto")
        if not plugin_ref:
            continue
        if install_mode not in ("auto", "manual"):
            ctx.action(f"plugin {plugin_ref}: unknown install mode '{install_mode}' (expected 'auto' or 'manual'); treating as 'auto'")
            install_mode = "auto"

        # Compute CLI ref for logging (marketplace:plugin -> plugin@marketplace)
        cli_ref = f"{plugin_ref.split(':', 1)[1]}@{plugin_ref.split(':', 1)[0]}" if ":" in plugin_ref else plugin_ref

        # Check if plugin is installed (global registry, handles both ref formats)
        install_result = check_plugin_installed(plugin_ref)
        if plugin_def.get(_TIER_INSTALL_KEY) and install_result.passed:
            # The tier resolver asked "is it installed for THIS project" and the
            # answer was no; the registry's record belongs to another project's
            # local install or is dormant. Install here rather than trusting it.
            install_result = LifecycleResult(
                passed=False, ref=plugin_ref,
                message="not installed for this project")
        if not install_result.passed:
            if install_mode == "manual":
                # User is expected to install via `claude plugin install ...`;
                # we only manage updates once they do. Don't surface a failure.
                if plugin_def.get("uninstall") is True:
                    ctx.ok(f"plugin {plugin_ref}: not installed (uninstall: true)")
                    continue
                ctx.ok(f"plugin {plugin_ref}: not installed (install: manual; run `claude plugin install {cli_ref}` to enable)")
                continue
            if not enabled:
                # An entry declared enabled: false is never installed. It is
                # only ever disabled when it already exists (the branch below).
                ctx.ok(f"plugin {plugin_ref}: not installed (enabled: false; not installing)")
                continue
            _mkt = plugin_ref.split(":", 1)[0] if ":" in plugin_ref else ""
            if _mkt and _mkt in unusable:
                # The marketplace this plugin lives in could not be added and is
                # not on disk. Do not attempt the install: it is a CLI spawn and
                # a network round-trip against a host that already refused us,
                # and its failure would only restate the marketplace entry's.
                installs_skipped.setdefault(_mkt, []).append(plugin_ref)
                continue
            # Auto-install via CLI
            inst = install_plugin(plugin_ref, scope=desired_scope, project_dir=ctx.project_dir)
            if inst.passed:
                _bucket(plugins_installed, plugin_ref, f"at {desired_scope} scope")
            else:
                if inst.detail:
                    ctx.quiet(
                        f"plugin {plugin_ref}: install failed, full CLI output:"
                        f"\n{inst.detail}"
                    )
                ctx.fail(
                    f"plugin {plugin_ref}: {inst.message}",
                    display=f"plugin {plugin_ref}: install failed",
                    detail=inst.detail or None,
                    type="plugin", ref=plugin_ref, message=inst.message,
                )
                continue

        # Ensure plugin is enabled at desired scope (reads settings file directly,
        # not installed_plugins.json which can have stale scope metadata). Skip
        # for install: manual -- the user owns scope and enable state; we just
        # manage version updates.
        if install_result.passed and install_mode != "manual" and enabled:
            scope_check = check_plugin_enabled_at_scope(plugin_ref, desired_scope, ctx.project_dir)
            if not scope_check.passed:
                # Keep the scope-mismatch note as its own line so the user sees
                # *why* the enable happened; consolidate the action.
                ctx.action(f"plugin {plugin_ref}: {scope_check.message}")
                # The plugin IS installed -- only this scope's enabledPlugins
                # entry is missing -- so write that entry directly instead of
                # re-running `claude plugin install --scope`. The CLI is the
                # wrong tool twice over here: it short-circuits with "already
                # installed" (writing nothing, so the check fails again next
                # session, forever, while reporting success), and when it does
                # write it reserialises the whole settings file, reordering
                # keys in what is frequently a shared, source-controlled file.
                enable_result = enable_plugin_at_scope(plugin_ref, desired_scope, ctx.project_dir)
                if enable_result.passed:
                    _bucket(plugins_enabled, plugin_ref, f"at {desired_scope} scope")
                else:
                    ctx.fail(
                        f"plugin {plugin_ref}: could not enable at {desired_scope} scope - {enable_result.message}",
                        display=f"plugin {plugin_ref}: enable failed",
                        type="plugin", ref=plugin_ref,
                        message=f"enable at {desired_scope} scope failed: {enable_result.message}",
                    )
                    continue

            # Sync installed_plugins.json scope to match desired scope.
            # CLI commands (update, uninstall) read scope from this file and
            # fail if it's stale. Fix the data before running those commands.
            # An add is a remediation, a refusal is a defect left unrepaired,
            # and an unreadable registry is a failed check -- all three are
            # always-visible action entries, never verbose-only ok entries.
            #
            # Not for local scope: a local install is recorded WITH its
            # projectPath, which ensure_registry_scope never touches, so the
            # only records it could rewrite are pathless ones -- another
            # scope's -- and stamping "local" on those manufactures the orphan
            # shape registry_repair deletes.
            if desired_scope != "local":
                _scope_sync = ensure_registry_scope(plugin_ref, desired_scope)
                if _scope_sync.added or _scope_sync.refused or not _scope_sync.passed:
                    ctx.action(f"plugin {plugin_ref}: {_scope_sync.message}")

        if install_mode == "manual":
            # Manual-install plugins: only manage version updates. Skip
            # enable/disable side effects so the user's choices are respected.
            if install_result.passed:
                ver_result = check_plugin_version(plugin_ref)
                if not ver_result.up_to_date:
                    upd_result = update_plugin(plugin_ref, scope=desired_scope, project_dir=ctx.project_dir)
                    if upd_result.passed:
                        _bucket(plugins_updated, plugin_ref, f"{ver_result.installed_version} -> {ver_result.latest_version}, manual")
                    else:
                        ctx.action(f"plugin {plugin_ref}: {upd_result.message} ({ver_result.message})",
                                   display=f"plugin {plugin_ref}: update failed",
                                   detail=upd_result.detail or None)
                else:
                    ctx.ok(f"plugin {plugin_ref}: up to date (install: manual)")
        elif enabled:
            mkt_for_ref = plugin_ref.split(":", 1)[0] if ":" in plugin_ref else ""

            # Check if version is up to date (only for already-installed plugins)
            if install_result.passed:
                ver_result = check_plugin_version(plugin_ref)
                if not ver_result.up_to_date:
                    upd_result = update_plugin(plugin_ref, scope=desired_scope, project_dir=ctx.project_dir)
                    if upd_result.passed:
                        _bucket(plugins_updated, plugin_ref, f"{ver_result.installed_version} -> {ver_result.latest_version}")
                    else:
                        ctx.action(f"plugin {plugin_ref}: {upd_result.message} ({ver_result.message})",
                                   display=f"plugin {plugin_ref}: update failed",
                                   detail=upd_result.detail or None)
                else:
                    # up_to_date with a known, *different* marketplace version
                    # means installed is AHEAD (the check never downgrades).
                    # When the marketplace is pinned, surface that as a notice
                    # — expected after pinning to an older snapshot. getattr:
                    # some tests stub check_plugin_version with up_to_date only.
                    _installed = getattr(ver_result, "installed_version", "")
                    _latest = getattr(ver_result, "latest_version", "")
                    if _installed and _latest and _installed != _latest:
                        pin_sha = pinned_marketplace_sha(mkt_for_ref) if mkt_for_ref else ""
                        if pin_sha:
                            ctx.ok(
                                f"plugin {plugin_ref}: installed {_installed} is ahead of the "
                                f"pinned marketplace latest {_latest} (pinned at {pin_sha}); not downgrading"
                            )

            # Check min_version constraint (auto-update, then fail if still unsatisfied)
            if install_result.passed and min_version:
                min_result = check_plugin_min_version(plugin_ref, min_version)
                if not min_result.up_to_date:
                    # While the marketplace is pinned, its marketplace.json caps
                    # available versions at the snapshot — an unsatisfied
                    # min_version cannot be fixed by updating.
                    pin_sha = pinned_marketplace_sha(mkt_for_ref) if mkt_for_ref else ""
                    pin_note = (
                        f"; marketplace {mkt_for_ref} is pinned at {pin_sha}, so the constraint "
                        "cannot be satisfied while pinned - drop the pin to update"
                    ) if pin_sha else ""
                    upd_result = update_plugin(plugin_ref, scope=desired_scope, project_dir=ctx.project_dir)
                    if upd_result.passed:
                        recheck = check_plugin_min_version(plugin_ref, min_version)
                        if recheck.up_to_date:
                            _bucket(plugins_updated, plugin_ref, f"{min_result.installed_version} -> {recheck.installed_version}, satisfies >= {min_version}")
                        else:
                            ctx.fail(
                                f"plugin {plugin_ref}: installed {recheck.installed_version} < required {min_version}, update failed to satisfy constraint{pin_note}",
                                display=f"plugin {plugin_ref}: min_version unmet",
                                type="plugin", ref=plugin_ref,
                                message=f"min_version {min_version} not satisfied (installed {recheck.installed_version}){pin_note}",
                            )
                    else:
                        ctx.fail(
                            f"plugin {plugin_ref}: installed {min_result.installed_version} < required {min_version}, {upd_result.message}{pin_note}",
                            display=f"plugin {plugin_ref}: min_version unmet",
                            type="plugin", ref=plugin_ref,
                            message=f"min_version {min_version} not satisfied: {upd_result.message}{pin_note}",
                        )

            # Check enabled state at desired scope
            enabled_result = check_plugin_enabled_at_scope(plugin_ref, desired_scope, ctx.project_dir)
            if enabled_result.passed:
                ctx.ok(f"plugin {plugin_ref}: ok")
            else:
                en_result = enable_plugin_in_claude(plugin_ref)
                if en_result.passed:
                    _bucket(plugins_enabled, plugin_ref, f"at {desired_scope} scope")
                else:
                    ctx.fail(
                        f"plugin {plugin_ref}: {en_result.message}",
                        display=f"plugin {plugin_ref}: enable failed",
                        detail=en_result.detail or None,
                        type="plugin", ref=plugin_ref, message=en_result.message,
                    )
        else:
            # Only disable if currently enabled (check before acting)
            enabled_result = check_plugin_enabled_at_scope(
                plugin_ref, desired_scope, ctx.project_dir
            )
            if not enabled_result.passed:
                ctx.ok(f"plugin {plugin_ref}: already disabled")
            else:
                dis_result = disable_plugin_at_scope(
                    plugin_ref, desired_scope, ctx.project_dir
                )
                if dis_result.passed:
                    _bucket(plugins_disabled, plugin_ref, "")
                else:
                    ctx.fail(
                        f"plugin {plugin_ref}: {dis_result.message}",
                        display=f"plugin {plugin_ref}: disable failed",
                        detail=dis_result.detail or None,
                        type="plugin", ref=plugin_ref, message=dis_result.message,
                    )

    # One line per unreachable marketplace, naming the entry that owns the
    # actionable failure. Always visible (action, not ok): work was declined.
    for _mkt, _refs in installs_skipped.items():
        ctx.action(
            f"plugins: skipped {len(_refs)} "
            f"{'install' if len(_refs) == 1 else 'installs'} - marketplace "
            f"{_mkt} unavailable (see the marketplace {_mkt} entry)",
            display=f"plugins: skipped (marketplace {_mkt})",
            detail=f"skipped refs: {', '.join(_refs)}",
        )

    # Flush plugin-action accumulators as consolidated per-marketplace lines.
    def _emit_plugin_verb(verb, buckets):
        for mkt, items in buckets.items():
            if not items:
                continue
            if mkt:
                ctx.action(f"{mkt}: {verb} {_join_items(items)}")
            else:
                ctx.action(f"{verb}: {_join_items(items)}")
    _emit_plugin_verb("installed", plugins_installed)
    _emit_plugin_verb("updated", plugins_updated)
    _emit_plugin_verb("enabled", plugins_enabled)
    _emit_plugin_verb("disabled", plugins_disabled)


def _phase_ini_settings(ctx):
    """ini_settings: project-scoped — skipped when no project detected."""
    from .ini_check import check_ini_setting, write_ini_setting
    from .var_resolve import resolve_vars

    if not ctx.project_detected:
        ctx.ok("ini_settings: skipped (no project detected)")
        return

    for ini_def in ctx.manifest.get("ini_settings", []):
        if not isinstance(ini_def, dict) or "file" not in ini_def or "section" not in ini_def:
            ctx.fail(
                f"ini_settings: FAILED - malformed entry (requires 'file' and 'section'): {ini_def!r}",
                type="ini_settings", message="malformed ini_settings entry (requires 'file' and 'section')",
            )
            continue
        ini_file = resolve_vars(ini_def["file"], ctx.variables)
        if ini_file is None:
            ctx.ok(f"ini {ini_def['file']}: skipped (unresolved vars)")
            continue
        ini_file = os.path.expanduser(ini_file)

        section = ini_def["section"]
        # Ensure section has brackets for check/write
        section_header = section if section.startswith("[") else f"[{section}]"

        for key, expected in ini_def.get("settings", {}).items():
            result = check_ini_setting(ini_file, section_header, key, expected)
            if result.passed:
                ctx.ok(f"ini {key}: ok")
            else:
                try:
                    write_ini_setting(ini_file, section_header, key, expected)
                    recheck = check_ini_setting(ini_file, section_header, key, expected)
                    if recheck.passed:
                        ctx.action(f"ini {key}: set to {expected}")
                    else:
                        message = f"write reported success, but re-check failed: {recheck.message}"
                        ctx.fail(
                            f"ini {key}: FAILED - {message}",
                            type="ini", file=ini_file, key=key, message=message,
                        )
                except OSError as e:
                    ctx.fail(
                        f"ini {key}: FAILED - {e}",
                        type="ini", file=ini_file, key=key, message=str(e),
                    )


def _phase_json_entries(ctx):
    """json_entries: merge reference entries into target JSON files.

    Runs after marketplaces — so known_marketplaces.json has valid entries.
    """
    from .json_check import check_json_entries, merge_json_entries
    from .var_resolve import resolve_vars

    for json_def in ctx.manifest.get("json_entries", []):
        ref_path = resolve_vars(json_def.get("reference", ""), ctx.variables)
        target_path = resolve_vars(json_def.get("target", ""), ctx.variables)
        if ref_path is None or target_path is None:
            ctx.ok("json: skipped (unresolved vars)")
            continue

        # Resolve reference relative to plugin root if not absolute
        if not os.path.isabs(ref_path):
            ref_path = os.path.join(ctx.plugin_root, ref_path)
        # Expand ~ in target path
        target_path = os.path.expanduser(target_path)

        merge_fields = json_def.get("merge_fields", [])
        preserve_fields = json_def.get("preserve_fields", [])

        result = check_json_entries(ref_path, target_path, merge_fields, preserve_fields)
        if result.passed:
            ctx.ok(f"json {os.path.basename(target_path)}: ok")
        else:
            merge_result = merge_json_entries(ref_path, target_path, merge_fields, preserve_fields)
            if not merge_result.passed:
                ctx.fail(
                    f"json {os.path.basename(target_path)}: FAILED - {merge_result.message}",
                    type="json", target=target_path, message=merge_result.message,
                )
                continue
            recheck = check_json_entries(ref_path, target_path, merge_fields, preserve_fields)
            if recheck.passed:
                ctx.action(f"json {os.path.basename(target_path)}: merged")
            else:
                message = f"write reported success, but re-check failed: {recheck.message}"
                ctx.fail(
                    f"json {os.path.basename(target_path)}: FAILED - {message}",
                    type="json", target=target_path, message=message,
                )


def _phase_pypi_packages(ctx):
    """pypi_packages: download + extract (consolidate installs; failures per-line)."""
    from .pypi_check import check_pypi_package, download_and_extract
    from .var_resolve import resolve_vars

    pypi_installed = []
    for pypi_def in ctx.manifest.get("pypi_packages", []):
        if not isinstance(pypi_def, dict) or "extract_to" not in pypi_def or "package" not in pypi_def:
            ctx.fail(
                f"pypi_packages: FAILED - malformed entry (requires 'package' and 'extract_to'): {pypi_def!r}",
                type="pypi_packages", message="malformed pypi_packages entry (requires 'package' and 'extract_to')",
            )
            continue
        extract_to = resolve_vars(pypi_def["extract_to"], ctx.variables)
        if extract_to is None:
            ctx.ok(f"pypi {pypi_def['package']}: skipped (unresolved vars)")
            continue

        result = check_pypi_package(pypi_def["package"], extract_to)
        if result.passed:
            ctx.ok(f"pypi {result.package}: ok")
        else:
            extract_pattern = pypi_def.get("extract_pattern")
            result = download_and_extract(pypi_def["package"], extract_to, extract_pattern)
            if result.passed:
                pypi_installed.append((result.package, result.message))
            else:
                ctx.fail(
                    f"pypi {result.package}: FAILED - {result.message}",
                    type="pypi", package=pypi_def["package"], message=result.message,
                )

    if pypi_installed:
        ctx.action(f"pypi: {_join_items(pypi_installed)}")


def _declared_library_names(raw):
    """The set of library names in a ``shared_lib_imports`` value, or None.

    Accepts a missing value (nothing declared) and a list of name strings (the
    only form a plugin manifest supports; the project venv's object form has
    its own normalizer). Anything else is a malformed declaration whose names
    cannot be known, so the caller must revoke nothing on it (None).
    """
    if raw is None:
        return set()
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        return None
    return set(raw)


def _revoke_venv_links(venv_dir, declared, prefix, action_entries, ok_entries,
                       failures, plugin):
    """Revoke the bootstrap-written ``.pth`` links ``declared`` no longer names.

    Shared by the plugin-venv and project-venv paths; ``prefix`` leads each
    entry ("" for a plugin, "project_venv: " for the project). Each removal is an action
    entry (displayed, and logged to the owner's bootstrap.log); a removal that
    fails is a ``shared_lib`` failure. ``declared`` None means the declaration
    was malformed: nothing is revoked, and the skip is logged.
    """
    from .shared_lib import revoke_undeclared_links, venv_site_packages

    if declared is None:
        ok_entries.append(
            f"{prefix}shared-lib revocation skipped (shared_lib_imports is malformed)")
        return
    site = venv_site_packages(venv_dir)
    if site is None:
        return
    for result in revoke_undeclared_links(site, declared):
        if result.status == "revoked":
            action_entries.append(f"{prefix}shared-lib {result.name}: {result.message}")
        else:
            action_entries.append(
                f"{prefix}shared-lib {result.name}: FAILED - {result.message}")
            failures.append({
                "type": "shared_lib", "name": result.name,
                "message": result.message, "plugin": plugin,
            })


def _phase_revoke_shared_lib_links(ctx):
    """Revoke this plugin's venv links its manifest no longer declares.

    Runs before every other phase, so before the venv check: a stale link can
    shadow a newly installed package of the same name and fail the check
    itself. Unconditional (not keyed on a manifest key) because the case it
    exists for is a manifest that STOPPED declaring ``shared_lib_imports``.
    """
    _revoke_venv_links(
        os.path.join(ctx.data_dir, ".venv"),
        _declared_library_names(ctx.manifest.get("shared_lib_imports")),
        "", ctx.action_entries, ctx.ok_entries, ctx.failures,
        ctx.plugin_name,
    )


def _revoke_standalone_links(plugins, data_dir, engine_version=""):
    """Revoke standalone-interpreter links whose recorded owner stopped publishing.

    A link in the machine-wide standalone interpreter is revoked only when ALL
    hold: bootstrap wrote it (exact ``pth_line`` format); the tree it names
    carries an ``.owner`` record; that owner plugin is installed, passes the
    ``requires_bootstrap`` gate and its manifest parses; and its ``shared_libs``
    no longer names the library. Every other case keeps the link (an owner
    that is gone, gated or unreadable proves nothing). The published tree under
    ``_shared_libs`` is never touched. A pass redirected by
    ``CLAUDE_BOOTSTRAP_DATA_ROOT`` skips this, as it skips the broadcast.

    Returns ``(actions, oks, failures)``.
    """
    from .shared_lib import (
        iter_bootstrap_links, read_owner_record, revoke_link,
        standalone_site_packages,
    )

    actions, oks, failures = [], [], []
    if os.environ.get("CLAUDE_BOOTSTRAP_DATA_ROOT"):
        return actions, oks, failures
    site = standalone_site_packages()
    links = list(iter_bootstrap_links(site)) if site else []
    if not links:
        return actions, oks, failures

    engine_mkt = os.path.basename(os.path.dirname(data_dir))
    published = {}   # (marketplace, plugin) -> names it publishes, None = unknown
    for plugin_info in plugins:
        key = (getattr(plugin_info, "marketplace", "") or engine_mkt, plugin_info.name)
        try:
            with open(os.path.join(plugin_info.install_path, "bootstrap.json"), "r") as f:
                manifest = json.load(f)
        except (OSError, ValueError):
            manifest = None
        if not isinstance(manifest, dict) or _requires_bootstrap_unmet(manifest, engine_version):
            published[key] = None
            continue
        names = set()
        for lib_def in manifest.get("shared_libs", []) or []:
            if isinstance(lib_def, dict) and isinstance(lib_def.get("name"), str):
                names.add(lib_def["name"])
        published[key] = names

    for link in links:
        label = f"shared-lib {link.name}"
        record = read_owner_record(link.entry_dir)
        if record is None:
            oks.append(f"{label}: standalone link kept (no owner record at {link.entry_dir})")
            continue
        key = (record["marketplace"], record["plugin"])
        names = published.get(key)
        if names is None:
            oks.append(
                f"{label}: standalone link kept (owner {key[1]} is not installed "
                f"or its manifest cannot be trusted this pass)")
            continue
        if link.name in names:
            continue
        result = revoke_link(link)
        if result.status == "revoked":
            actions.append(
                f"{label}: {result.message} (owner {key[1]} no longer publishes it)")
        else:
            actions.append(f"{label}: FAILED - {result.message}")
            failures.append({
                "type": "shared_lib", "name": link.name,
                "message": result.message, "plugin": key[1],
            })
    return actions, oks, failures


def _phase_shared_libs(ctx):
    """shared_libs / shared_lib_imports: owner publish + consumer link.

    Rule: cached/skipped -> ok_entries (verbose-only); published/linked ->
    quiet_entries (logged with the .pth path, but NOT displayed per-plugin --
    Step 4c renders one aggregated line for the whole pass, see
    _SharedLibLinkLog); failed -> action_entries + failures. Runs after the venv
    handler so a consumer's own .venv already exists as the .pth target.
    """
    from .shared_lib import sync_shared_lib, link_shared_lib, find_standalone_python
    from .venv_check import venv_python

    shared_root = os.path.join(os.path.dirname(ctx.data_dir), "_shared_libs")

    def _log_shared(result):
        if result.status in ("cached", "skipped"):
            ctx.ok(f"shared-lib {result.name}: {result.message}")
        elif result.status in ("published", "linked"):
            ctx.quiet(f"shared-lib {result.name}: {result.message}")
            if ctx.shared_lib_links is not None:
                ctx.shared_lib_links.record(result.status, result.name, ctx.plugin_name)
        else:  # failed
            ctx.fail(
                f"shared-lib {result.name}: FAILED - {result.message}",
                type="shared_lib", name=result.name, message=result.message,
            )

    # The owner broadcast writes a .pth into the MACHINE-WIDE standalone
    # interpreter. CLAUDE_BOOTSTRAP_DATA_ROOT redirects `shared_root` but NOT
    # that interpreter, so a redirected run would point a durable machine-wide
    # file at a data root the caller may delete -- and, until the next ordinary
    # pass, serve that root's copy of the library to every standalone consumer.
    # Skip it, matching the gate _process_interpreter_env already applies to
    # machine-wide persistence. The consumer phase below is unaffected: it
    # links into venvs that live inside the redirected root.
    broadcast_skipped = (
        "CLAUDE_BOOTSTRAP_DATA_ROOT is set"
        if os.environ.get("CLAUDE_BOOTSTRAP_DATA_ROOT")
        else None
    )

    # Owner phase: publish source, then broadcast to the standalone Python.
    owner_venv_python = venv_python(os.path.join(ctx.data_dir, ".venv"))
    for lib_def in ctx.manifest.get("shared_libs", []):
        lib_name = lib_def.get("name", "")
        lib_src = lib_def.get("src", ".")
        if not lib_name:
            continue
        sync_result = sync_shared_lib(
            lib_name,
            lib_src,
            ctx.plugin_root,
            shared_root,
            verify_python=owner_venv_python,
            owner_marketplace=os.path.basename(os.path.dirname(ctx.data_dir)),
            owner_plugin=ctx.plugin_name,
        )
        if sync_result.status == "published" and owner_venv_python is None:
            sync_result = sync_result._replace(
                message=f"{sync_result.message} (unverified: owner has no venv)"
            )
        _log_shared(sync_result)
        if sync_result.status != "failed":
            if broadcast_skipped:
                ctx.ok(
                    f"shared-lib {lib_name}: standalone broadcast skipped "
                    f"({broadcast_skipped})"
                )
            else:
                _log_shared(
                    link_shared_lib(lib_name, find_standalone_python(), shared_root)
                )

    # Consumer phase: link into this plugin's own venv.
    shared_lib_imports = ctx.manifest.get("shared_lib_imports", [])
    if shared_lib_imports:
        plugin_venv_python = venv_python(os.path.join(ctx.data_dir, ".venv"))
        for lib_name in shared_lib_imports:
            _log_shared(link_shared_lib(lib_name, plugin_venv_python, shared_root))


def _phase_script(ctx):
    """script: run the plugin's custom bootstrap module in-process."""
    script_failures = _run_script_phase(
        ctx.manifest["script"], ctx.plugin_root, ctx.data_dir, ctx.config,
        ctx.action_entries, ctx.ok_entries,
        prefix="", plugin_name=ctx.plugin_name, project_dir=ctx.project_dir,
    )
    ctx.failures.extend(script_failures)


# The manifest phase table (B12): each phase runs when any of its manifest
# keys is present (truthy). ORDER IS LOAD-BEARING:
#   - env_vars first: the variables are live-exported into the engine
#     process, so install commands in every later phase of the same pass
#     can reference them (e.g. $DEVROOT/...).
#   - tools before venv: uv may be installed by the tools phase.
#   - venv before shared_libs: a consumer link targets this plugin's .venv.
#   - marketplaces before json_entries: the marketplace must be cloned before
#     fields like autoUpdate are merged into known_marketplaces.json.
#   - plugins before ini/json: installs rewrite the plugin registry first.
#   - script last: it may build on everything the manifest set up.
_MANIFEST_PHASES = (
    (("env_vars",), _phase_env_vars),
    (("tools",), _phase_tools),
    (("fonts",), _phase_fonts),
    (("path_entries",), _phase_path_entries),
    (("venv",), _phase_venv),
    (("git_deps",), _phase_git_deps),
    (("git_config",), _phase_git_config),
    (("sync_to_data",), _phase_sync_to_data),
    (("marketplaces",), _phase_marketplaces),
    (("plugins",), _phase_plugins),
    (("ini_settings",), _phase_ini_settings),
    (("json_entries",), _phase_json_entries),
    (("pypi_packages",), _phase_pypi_packages),
    (("shared_libs", "shared_lib_imports"), _phase_shared_libs),
    (("script",), _phase_script),
)


#: ``plugin_name`` of the layered (user/project) manifest in _process_manifest.
_LAYERED_MANIFEST_NAME = "config"


def _lint_manifest_python(ctx):
    """Report bare-Python manifest commands, severity by boundary.

    A shipped plugin manifest is written for machines its author never sees,
    so a hit is a displayed action entry (never a failure). A layered manifest
    (``plugin_name == "config"``) is the user's own machine: the hit is a
    log-only quiet entry, and only a command that actually fails carries the
    hint (``_with_python_hint``). See manifest_lint.
    """
    from .manifest_lint import lint_manifest_hits
    layered = ctx.plugin_name == _LAYERED_MANIFEST_NAME
    source = "layered manifest" if layered else f"{ctx.plugin_name} bootstrap.json"
    for hit in lint_manifest_hits(ctx.manifest, source=source):
        if layered:
            ctx.quiet(hit.message)
        else:
            ctx.action(hit.message, display=hit.display)


def _with_python_hint(text, output):
    """``text`` plus the interpreter hint when ``output`` shows python missing."""
    from .manifest_lint import python_hint_for_output
    hint = python_hint_for_output(output or "")
    return f"{text}; {hint}" if hint else text


def _process_manifest(manifest, current_os, data_dir, plugin_root, action_entries, ok_entries, plugin_name="bootstrap", project_dir=None, project_detected=True, quiet_entries=None, shared_lib_links=None, marketplace=""):
    """Process a single plugin's bootstrap manifest. Returns list of failures.

    Dispatches to one handler per manifest key via _MANIFEST_PHASES. Entries
    are split into three lists:
    - action_entries: actions performed, failures, conditions not met (always displayed)
    - ok_entries: checks that passed (never displayed; written to log file when log_success is true)
    - quiet_entries: remediation detail represented by an adjacent display
      summary (always logged, never displayed). Optional; when omitted the
      entries are dropped.

    `shared_lib_links` is the pass-level _SharedLibLinkLog that collects
    shared-lib publish/link successes for Step 4c's single aggregated line.

    When project_detected is False, project-scoped primitives (ini_settings) are skipped.
    """
    ctx = _ManifestContext(
        manifest, current_os, data_dir, plugin_root,
        action_entries, ok_entries, plugin_name, project_dir, project_detected,
        quiet_entries=quiet_entries, shared_lib_links=shared_lib_links,
        marketplace=marketplace,
    )
    _lint_manifest_python(ctx)
    if plugin_name != _LAYERED_MANIFEST_NAME:
        # Before every phase, the venv check included. The layered manifest is
        # skipped: its project_venv is revoked by _process_project_venv, which
        # knows the project's venv path and merged declaration.
        _phase_revoke_shared_lib_links(ctx)
    for keys, handler in _MANIFEST_PHASES:
        if any(manifest.get(k) for k in keys):
            handler(ctx)
    return ctx.failures


class _EnvManifestContext(_ManifestContext):
    """_ManifestContext plus machine identity, for the env.json phase.

    env.json entries may be keyed by hostname as well as OS (spec 4.2):
    ``machine_key`` is the machines-registry key the current hostname
    resolved to (exact match, else the domain-stripped short form),
    ``machine`` that key's registry entry, ``machines`` the whole registry.
    ``machine_key``/``machine`` are set by _validate_env_machines once the
    registry validates; feature handlers (the _ENV_PHASES table) only run
    after that. ``entry_applies`` applies the generic per-entry
    ``os``/``hosts`` filters (intersection semantics).
    """

    def __init__(self, manifest, current_os, data_dir, plugin_root,
                 action_entries, ok_entries, project_dir,
                 hostname, machines, cadence_filter=None, quiet_entries=None):
        super().__init__(
            manifest, current_os, data_dir, plugin_root,
            action_entries, ok_entries, "env", project_dir, True,
            quiet_entries=quiet_entries,
        )
        self.hostname = hostname
        self.machines = machines
        self.machine_key = None
        self.machine = None
        # None on a full pass with the env gate OPEN: every applicable entry
        # runs, whatever its cadence, so an always-entry keeps the ordinary
        # reporting path. "always" on the throttled lane AND on a full pass
        # whose env gate is CLOSED (see _process_env_pass): only entries
        # declaring that cadence run. Between those three cases an
        # always-entry runs on every session, which is the guarantee.
        self.cadence_filter = cadence_filter

    def entry_applies(self, entry):
        from .env_manifest import entry_applies
        return entry_applies(entry, self.current_os, self.machine_key)


def _env_section_entries(ctx, section, failure_type):
    """The section's entry list, or None after one descriptive failure.

    Every env.json feature section is an array of entry objects; anything
    else is a manifest error surfaced per-section (not a crash, not a
    guess). ``failure_type`` is the section's per-entry failure type
    (``env_symlink``, ``env_check``, ...) -- section-shape errors carry the
    same type as the entries they gate, one name per section.
    """
    value = ctx.manifest.get(section)
    if isinstance(value, list):
        return value
    ctx.fail(
        f"{section}: INVALID section - expected an array of entries, got {type(value).__name__}",
        type=failure_type,
        name=section,
        message=f"env.json '{section}' must be an array of entries, got {type(value).__name__}",
        persist_across_sessions=True,
    )
    return None


def _env_report_fix(ctx, phase, failure_type, name, fix_ok, fix_msg,
                     recheck_ok, recheck_message, *,
                     message_label=None, action_text=None):
    """The shared fix -> authoritative re-check reporting tail used by every
    declarative env phase (symlinks, shell_rc, macos_defaults,
    macos_hotkeys, login_items): each phase runs its own check -> fix ->
    re-check, then ends here to turn the outcome into an ok/fail record.

    On success (``fix_ok`` and ``recheck_ok``): ``ctx.action(f"{phase}
    {name}: {action_text or fix_msg}")``. ``action_text`` overrides the
    literal fix message when a phase needs a different success line
    (macos_hotkeys' per-entry "applied - <label>" rather than the batch
    fix's own message).

    On failure: the shared detail is the fix's own message when the fix
    itself failed, else "fix reported '<fix_msg>' but re-check failed:
    <recheck_message>" -- then a persistent failure is recorded with
    ``message=f"{message_label or name}: {detail}"``. ``message_label``
    overrides the message's leading label when it must differ from the
    failure record's ``name`` (macos_hotkeys keys its record by numeric id
    but writes the human-facing message with the entry's description).

    Returns True when ``ctx.action`` fired (fix succeeded and the
    re-check passed), else False.
    """
    if fix_ok and recheck_ok:
        ctx.action(f"{phase} {name}: {action_text if action_text is not None else fix_msg}")
        return True
    detail = fix_msg if not fix_ok else (
        f"fix reported '{fix_msg}' but re-check failed: {recheck_message}"
    )
    label = name if message_label is None else message_label
    ctx.fail(
        f"{phase} {name}: FAILED - {detail}",
        type=failure_type, name=name, message=f"{label}: {detail}",
        persist_across_sessions=True,
    )
    return False


def _entry_sha256(entry):
    """Fingerprint of a declared env.json entry, for its queued fix."""
    from .queue_records import entry_sha256
    return entry_sha256(entry)


def _env_phase_symlinks(ctx):
    """symlinks: ensure target is a symlink pointing at source (spec 4.3).

    env-config ConfigLinkManager semantics translated to the engine's
    check -> fix -> authoritative re-check idiom: a real file at target is
    preserved as a timestamped backup when the entry sets backup: true; a
    directory at target is never replaced; a missing source is a
    descriptive failure (personalization refuses to guess).
    """
    from .env_features import check_symlink, expand_env_path, fix_symlink

    entries = _env_section_entries(ctx, "symlinks", "env_symlink")
    if entries is None:
        return
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else None
        source = entry.get("source") if isinstance(entry, dict) else None
        target = entry.get("target") if isinstance(entry, dict) else None
        if not (isinstance(name, str) and name and isinstance(source, str)
                and source and isinstance(target, str) and target):
            ctx.fail(
                f"symlink: INVALID entry {entry!r} - needs string 'name', 'source' and 'target'",
                type="env_symlink",
                name=_entry_label(name),
                message=f"invalid symlinks entry {entry!r}: needs string 'name', 'source' and 'target'",
                persist_across_sessions=True,
            )
            continue
        if not ctx.entry_applies(entry):
            ctx.ok(f"symlink {name}: skipped (os/hosts filter)")
            continue
        try:
            src = expand_env_path(source)
            tgt = expand_env_path(target)
        except ValueError as e:
            ctx.fail(
                f"symlink {name}: FAILED - {e}",
                type="env_symlink", name=name, message=f"{name}: {e}",
                persist_across_sessions=True,
            )
            continue

        result = check_symlink(src, tgt)
        if result.passed:
            ctx.ok(f"symlink {name}: ok - {result.message}")
            continue
        fix = fix_symlink(src, tgt, backup=bool(entry.get("backup", False)))
        if fix.needs_elevation:
            # WinError 1314: unelevated symlink creation on Windows needs
            # Developer Mode or admin rights. Defer into the elevation queue
            # via the standard {method: "command"} descriptor (the same
            # route as an elevated env_check fix): the remediation .bat runs
            # the queue through Git Bash elevated, where
            # MSYS=winsymlinks:nativestrict makes `ln -s` create a REAL
            # Windows symlink (default MSYS ln copies instead). -sfn replaces
            # a stale/dangling link left by an earlier attempt. A
            # pre-existing regular file at target was moved aside before
            # os.symlink raised and restored by fix_symlink itself, so it is
            # back in place when the queued command runs -- and `ln -sfn`
            # would force-replace it with no backup. The queued command
            # therefore moves a REAL file (never a link) aside to a
            # timestamped .backup_<ts> sibling first, whatever `backup` says:
            # the in-pass path can delete its aside copy after a successful
            # link, but nothing runs after the elevated command to do so, so
            # the copy is kept and named in the deferral message.
            backup_name = f"{tgt}.backup_{datetime.now():%Y%m%d_%H%M%S}"
            manual_cmd = (
                f"if [ -f '{tgt}' ] && [ ! -L '{tgt}' ]; then "
                f"mv -f '{tgt}' '{backup_name}'; fi; "
                f"MSYS=winsymlinks:nativestrict ln -sfn '{src}' '{tgt}'"
            )
            ctx.fail(
                f"symlink {name}: needs elevation - deferred; creating "
                f"{tgt} -> {src} requires Developer Mode or admin rights "
                f"on Windows",
                display=f"symlink {name}: needs elevation",
                type="env_symlink", name=name,
                message=(
                    f"{name}: creating symlink {tgt} -> {src} requires "
                    f"elevation (WinError 1314)"
                ),
                elevation={
                    "method": "command", "command": manual_cmd,
                    "os": ctx.current_os, "id": f"symlink:{name}",
                    # Lets a later rewrite, and the runner, refuse this fix
                    # once the entry is deleted or changed (queue_records).
                    "entry_sha256": _entry_sha256(entry),
                    # The label stands alone in the runner's plan and in the
                    # session message's item list, so it names the entry rather
                    # than restating the WinError. `description` is taken only
                    # when it is short enough to collate; the name-derived
                    # fallback is guaranteed to be (see messages.item_label).
                    "label": _item_label(
                        entry.get("label"), entry.get("description"),
                        f"Link {name}",
                    ),
                },
                agent_msg=(
                    f"The symlink '{name}' ({tgt} -> {src}) needs elevation on "
                    f"Windows (WinError 1314); bootstrap deferred it into the "
                    f"fix queue. Enabling Windows Developer Mode (Settings > "
                    f"System > For developers) would let bootstrap create it "
                    f"unelevated instead."
                ),
                persist_across_sessions=True,
            )
            continue
        recheck = check_symlink(src, tgt)
        _env_report_fix(
            ctx, "symlink", "env_symlink", name,
            fix.ok, fix.message, recheck.passed, recheck.message,
        )


def _env_phase_shell_rc(ctx):
    """shell_rc: rc-file assertions, two modes (spec 3.1 feature 2).

    ensure (`content`): the SHELL_NAME-rendered block is present in every
    existing rc file among ~/.bashrc and ~/.zshrc; a fresh machine gets the
    platform-default rc created. forbid (`forbid`): the regex must not
    match any rc line; the fix comments matching lines out. Exactly one
    mode per entry. Authoring rule (spec directive 3): shell_rc never
    carries PATH lines -- PATH belongs exclusively to bootstrap.
    """
    import re as _re
    from .env_features import (
        check_shell_ensure, check_shell_forbid,
        fix_shell_ensure, fix_shell_forbid,
    )

    entries = _env_section_entries(ctx, "shell_rc", "env_shell_rc")
    if entries is None:
        return
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else None
        content = entry.get("content") if isinstance(entry, dict) else None
        forbid = entry.get("forbid") if isinstance(entry, dict) else None
        has_content = isinstance(content, str) and bool(content.strip())
        has_forbid = isinstance(forbid, str) and bool(forbid)
        if not (isinstance(name, str) and name) or has_content == has_forbid:
            ctx.fail(
                f"shell_rc: INVALID entry {entry!r} - needs string 'name' and exactly one of 'content'/'forbid'",
                type="env_shell_rc",
                name=_entry_label(name),
                message=f"invalid shell_rc entry {entry!r}: needs string 'name' and exactly one of 'content' (ensure) or 'forbid' (pattern)",
                persist_across_sessions=True,
            )
            continue
        if not ctx.entry_applies(entry):
            ctx.ok(f"shell_rc {name}: skipped (os/hosts filter)")
            continue

        if has_forbid:
            try:
                _re.compile(forbid)
            except _re.error as e:
                ctx.fail(
                    f"shell_rc {name}: INVALID forbid pattern - {e}",
                    type="env_shell_rc", name=name,
                    message=f"{name}: invalid forbid regex {forbid!r}: {e}",
                    persist_across_sessions=True,
                )
                continue
            result = check_shell_forbid(name, forbid)
            if result.passed:
                ctx.ok(f"shell_rc {name}: ok - {result.message}")
                continue
            fix_ok, msg = fix_shell_forbid(forbid)
            recheck = check_shell_forbid(name, forbid)
        else:
            result = check_shell_ensure(name, content)
            if result.passed:
                ctx.ok(f"shell_rc {name}: ok - {result.message}")
                continue
            fix_ok, msg = fix_shell_ensure(content, ctx.current_os)
            recheck = check_shell_ensure(name, content)

        _env_report_fix(
            ctx, "shell_rc", "env_shell_rc", name,
            fix_ok, msg, recheck.passed, recheck.message,
        )


def _env_phase_macos_defaults(ctx):
    """macos_defaults: `defaults read`/`write` assertions (spec 3.1 feature 3).

    macOS-only: on any other OS the whole section no-ops with a verbose
    skip line (entries may also carry os filters, but the mechanism itself
    only exists on macOS). After any successful fix the standard
    preference-cache flush runs once for the pass.
    """
    if ctx.current_os != "macos":
        ctx.ok("macos_defaults: skipped (not macOS)")
        return
    from .env_features import (
        check_macos_default, defaults_expected_string,
        fix_macos_default, flush_macos_defaults_cache,
    )

    entries = _env_section_entries(ctx, "macos_defaults", "env_macos_default")
    if entries is None:
        return
    fixed_any = False
    for entry in entries:
        domain = entry.get("domain") if isinstance(entry, dict) else None
        key = entry.get("key") if isinstance(entry, dict) else None
        value = entry.get("value") if isinstance(entry, dict) else None
        label = (f"{domain}.{key}"
                 if isinstance(domain, str) and isinstance(key, str)
                 else "(unnamed)")
        if not (isinstance(domain, str) and domain and isinstance(key, str)
                and key) or defaults_expected_string(value) is None:
            ctx.fail(
                f"macos_default: INVALID entry {entry!r} - needs string 'domain'/'key' and bool/int/string 'value'",
                type="env_macos_default",
                name=label,
                message=f"invalid macos_defaults entry {entry!r}: needs string 'domain'/'key' and bool/int/string 'value'",
                persist_across_sessions=True,
            )
            continue
        if not ctx.entry_applies(entry):
            ctx.ok(f"macos_default {label}: skipped (os/hosts filter)")
            continue

        result = check_macos_default(domain, key, value)
        if result.passed:
            ctx.ok(f"macos_default {label}: ok - {result.message}")
            continue
        fix_ok, msg = fix_macos_default(domain, key, value)
        recheck = check_macos_default(domain, key, value)
        if _env_report_fix(
            ctx, "macos_default", "env_macos_default", label,
            fix_ok, msg, recheck.passed, recheck.message,
        ):
            fixed_any = True
    if fixed_any:
        flush_macos_defaults_cache()
        ctx.ok("macos_defaults: preference cache flushed")


def _env_phase_macos_hotkeys(ctx):
    """macos_hotkeys: symbolic-hotkey remaps (spec 3.1 feature 4). macOS-only.

    Check via one side-effect-free plist export compare; fix via ONE
    export -> mutate -> import round-trip for the whole failing batch plus
    the cache flush / process restarts (env-config
    apply_macos_keyboard_shortcuts), then a fresh export re-checks each
    fixed entry (the re-check is authoritative). An id absent from the
    plist is repaired like a mismatch -- macOS records only hotkeys changed
    from factory, so "missing" is the NORMAL state on a fresh machine, and
    the fix creates the slot (see apply_symbolic_hotkeys).
    """
    if ctx.current_os != "macos":
        ctx.ok("macos_hotkeys: skipped (not macOS)")
        return
    from .env_features import (
        apply_symbolic_hotkeys, hotkey_state, read_symbolic_hotkeys,
    )

    entries = _env_section_entries(ctx, "macos_hotkeys", "env_macos_hotkey")
    if entries is None:
        return
    applicable = []
    for entry in entries:
        hid = entry.get("id") if isinstance(entry, dict) else None
        params = entry.get("parameters") if isinstance(entry, dict) else None
        valid = (
            isinstance(hid, int) and not isinstance(hid, bool)
            and isinstance(params, list) and params
            and all(isinstance(p, int) and not isinstance(p, bool) for p in params)
        )
        if not valid:
            ctx.fail(
                f"macos_hotkey: INVALID entry {entry!r} - needs int 'id' and int-list 'parameters'",
                type="env_macos_hotkey",
                name=_entry_label(hid),
                message=f"invalid macos_hotkeys entry {entry!r}: needs int 'id' and a non-empty int list 'parameters'",
                persist_across_sessions=True,
            )
            continue
        if not ctx.entry_applies(entry):
            ctx.ok(f"macos_hotkey {hid}: skipped (os/hosts filter)")
            continue
        applicable.append(entry)
    if not applicable:
        return

    data, err = read_symbolic_hotkeys()
    if data is None:
        ctx.fail(
            f"macos_hotkeys: FAILED - {err}",
            type="env_macos_hotkey", name="macos_hotkeys", message=err,
            persist_across_sessions=True,
        )
        return

    def _label(entry):
        return entry.get("description") or f"id {entry['id']}"

    failing = []
    for entry in applicable:
        status, detail = hotkey_state(
            data, entry["id"], entry["parameters"], entry.get("enabled", True))
        if status == "ok":
            ctx.ok(f"macos_hotkey {entry['id']}: ok - {_label(entry)}")
        else:
            # "missing" and "mismatch" alike: the fix creates or edits the
            # slot, and the authoritative re-check below decides.
            failing.append(entry)
    if not failing:
        return

    fix_ok, msg = apply_symbolic_hotkeys(data, failing)
    redata, rerr = read_symbolic_hotkeys()
    for entry in failing:
        if redata is None:
            re_ok, detail = False, rerr
        else:
            status, detail = hotkey_state(
                redata, entry["id"], entry["parameters"],
                entry.get("enabled", True))
            re_ok = status == "ok"
        _env_report_fix(
            ctx, "macos_hotkey", "env_macos_hotkey", str(entry["id"]),
            fix_ok, msg, re_ok, detail,
            message_label=_label(entry),
            action_text=f"applied - {_label(entry)}",
        )


def _env_phase_login_items(ctx):
    """login_items: macOS login-item autostart via System Events (spec 3.1).

    macOS-only. The declared app must exist on disk: a missing app is a
    persistent failure (NOT env-config's warning-skip -- under the env
    gate a silent skip would stamp the pass clean and never converge once
    the app appears; a failure keeps the phase re-running until green,
    which is the gate's convergence loop working as designed).
    """
    if ctx.current_os != "macos":
        ctx.ok("login_items: skipped (not macOS)")
        return
    from .env_features import (
        add_login_item, check_login_item, expand_env_path, list_login_items,
    )

    entries = _env_section_entries(ctx, "login_items", "env_login_item")
    if entries is None:
        return
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else None
        path = entry.get("path") if isinstance(entry, dict) else None
        if not (isinstance(name, str) and name and isinstance(path, str) and path):
            ctx.fail(
                f"login_item: INVALID entry {entry!r} - needs string 'name' and 'path'",
                type="env_login_item",
                name=_entry_label(name),
                message=f"invalid login_items entry {entry!r}: needs string 'name' and 'path'",
                persist_across_sessions=True,
            )
            continue
        if not ctx.entry_applies(entry):
            ctx.ok(f"login_item {name}: skipped (os/hosts filter)")
            continue
        try:
            app_path = expand_env_path(path)
        except ValueError as e:
            ctx.fail(
                f"login_item {name}: FAILED - {e}",
                type="env_login_item", name=name, message=f"{name}: {e}",
                persist_across_sessions=True,
            )
            continue
        if not os.path.exists(app_path):
            ctx.fail(
                f"login_item {name}: FAILED - app not found at {app_path}",
                display=f"login_item {name}: app not found",
                type="env_login_item", name=name,
                message=(
                    f"{name}: app not found at {app_path}. Install the app "
                    f"(bootstrap tools run earlier in the same pass); the "
                    f"env phase re-runs until this converges."
                ),
                persist_across_sessions=True,
            )
            continue

        # `path` lets check_login_item accept either the entry's declared
        # `name` or the app bundle's basename -- macOS names a login item
        # from the bundle, not the manifest, so a mismatch (entry "Docker
        # Desktop" for Docker.app, which System Events reports as "Docker")
        # must already pass here, or the fix below re-adds a duplicate every
        # session it runs (the check fails by name, the fix succeeds under
        # the bundle's own name, and a name-only re-check never sees it).
        result = check_login_item(name, path=app_path)
        if result.passed:
            ctx.ok(f"login_item {name}: ok - {result.message}")
            continue
        fix_ok, msg = add_login_item(app_path, bool(entry.get("hidden", False)))
        recheck = check_login_item(name, path=app_path)
        recheck_message = recheck.message
        if fix_ok and not recheck.passed:
            # The fix ran but neither the declared name nor the bundle
            # basename matches what macOS now reports -- genuinely unusual,
            # so name it rather than leaving the reader to guess.
            items, _err = list_login_items()
            recheck_message = (
                f"{recheck.message} (the item may have been registered "
                f"under a name other than '{name}' or the app bundle's "
                f"basename; current login items: {', '.join(items) if items else 'none'})"
            )
        _env_report_fix(
            ctx, "login_item", "env_login_item", name,
            fix_ok, msg, recheck.passed, recheck_message,
        )


def _env_check_user_text(name, text):
    """The user-facing phrasing of a contract script's own output.

    Contract scripts conventionally prefix their output with their own name
    ("repo-sync: ..."), and the engine composes its failure `message` as
    "<name>: <detail>" -- so the name landed TWICE on the line the user reads
    ("repo-sync: repo-sync: still not in sync: ..."). The agent line and the
    bootstrap.log entry both keep the name, so the user's copy can drop it
    entirely: the script's own message is what says what is wrong, and it is
    expected to be self-describing.

    Falls back to the original text when stripping would leave nothing.
    """
    prefix = f"{name}: "
    out = str(text or "").lstrip()
    while out.startswith(prefix):
        out = out[len(prefix):].lstrip()
    return out or str(text or "").strip()


def _env_phase_env_checks(ctx):
    """env_checks: the generic check/fix contract (spec section 5).

    One mechanism covers every non-declarative item: each entry names a
    `check` command (unprivileged, side-effect free -- the gate is an
    optimization, never a semantic guarantee) and an optional `fix`, both
    opaque shell strings run through the engine's bash shim with a
    per-entry `timeout` (default 600s per command). No engine-side path
    joining -- the deliberate resolution contrast with the plugin-rooted
    `script` phase; contract scripts are invoked via ~-anchored commands.

    Dispatch per applicable entry:

    1. check: exit 0 = configured (verbose ok line, done).
    2. failing + no fix = a persistent manual-attention item (name +
       description + last output line).
    3. `elevated: true` without privileges: NEVER attempted -- deferred
       into the elevation queue via the standard `{method: "command"}`
       descriptor, so the fix lands in the per-OS remediation script the
       pass already writes; the failed stamp keeps the gate open so the
       next session's re-check picks up out-of-band completion.
    4. otherwise run fix (exit code advisory), then RE-RUN check: the
       re-check is authoritative, with NO trust exceptions. Still failing
       = a persistent failure whose message is the fix's last non-empty
       stdout/stderr line (descriptive errors are the script's job).

    A check that cannot complete at all (timeout / no shell) is its own
    persistent failure and the fix is NOT attempted: state is unknown, and
    a check that hangs or cannot run is a contract-script defect to
    surface, not a "not configured" to converge on.
    """
    from .env_features import ENV_CHECK_DEFAULT_TIMEOUT, run_env_command
    from .manifest_lint import lint_manifest_hits
    from .path_repair import repair_path

    entries = _env_section_entries(ctx, "env_checks", "env_check")
    if entries is None:
        return
    for entry in entries:
        if ctx.cadence_filter is not None and (
                not isinstance(entry, dict)
                or entry.get("cadence") != ctx.cadence_filter):
            continue
        name = entry.get("name") if isinstance(entry, dict) else None
        check = entry.get("check") if isinstance(entry, dict) else None
        fix = entry.get("fix") if isinstance(entry, dict) else None
        if not (isinstance(name, str) and name and isinstance(check, str)
                and check and (fix is None or (isinstance(fix, str) and fix))):
            ctx.fail(
                f"env_check: INVALID entry {entry!r} - needs string 'name' and 'check' (plus optional string 'fix')",
                type="env_check",
                name=_entry_label(name),
                message=f"invalid env_checks entry {entry!r}: needs string 'name' and 'check', plus an optional string 'fix'",
                persist_across_sessions=True,
            )
            continue
        timeout = entry.get("timeout", ENV_CHECK_DEFAULT_TIMEOUT)
        if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0:
            ctx.fail(
                f"env_check {name}: INVALID timeout {timeout!r} - must be a positive integer (seconds)",
                type="env_check", name=name,
                message=f"{name}: invalid timeout {timeout!r}: must be a positive integer number of seconds",
                persist_across_sessions=True,
            )
            continue
        cost = entry.get("cost")
        if cost is not None and cost not in ("quick", "slow"):
            ctx.fail(
                f"env_check {name}: INVALID cost {cost!r} - must be 'quick' or 'slow'",
                type="env_check", name=name,
                message=f"{name}: invalid cost {cost!r}: must be 'quick' or 'slow'",
                persist_across_sessions=True,
            )
            continue
        # `cadence` is read by exactly one downstream line (the
        # cadence_filter match above), so a typo silently removed the entry
        # from every always lane -- validate it here like cost/timeout.
        cadence = entry.get("cadence")
        if cadence is not None and cadence != "always":
            ctx.fail(
                f"env_check {name}: INVALID cadence {cadence!r} - the only "
                f"accepted value is 'always' (or omit the field)",
                type="env_check", name=name,
                message=(
                    f"{name}: invalid cadence {cadence!r}: the only "
                    f"accepted value is 'always' (or omit the field)"
                ),
                persist_across_sessions=True,
            )
            continue
        # Optional agent-facing protocol text. When present, a runtime-state
        # failure of this check surfaces it (combined with the failure detail)
        # as the failure's agent_msg, so the instructions ride in the hook's
        # message TO the agent rather than only the user-facing log. Used to
        # tell Claude how to investigate/offer a fix for a specific check (e.g.
        # repo-sync). Manifest-validation failures above deliberately do NOT
        # carry it -- those are authoring bugs, not runtime state.
        instructions = entry.get("agent_instructions")
        if instructions is not None and not (isinstance(instructions, str) and instructions):
            ctx.fail(
                f"env_check {name}: INVALID agent_instructions - must be a non-empty string",
                display=f"env_check {name}: invalid entry",
                type="env_check", name=name,
                message=f"{name}: invalid agent_instructions: must be a non-empty string",
                persist_across_sessions=True,
            )
            continue

        def _with_instructions(detail):
            """Combine a failure detail line with this entry's agent_instructions
            (None when the entry declares none, so callers pass agent_msg=None and
            emit_failure_response's fallback keeps using `message` unchanged)."""
            return f"{detail}\n{instructions}" if instructions else None

        if not ctx.entry_applies(entry):
            ctx.ok(f"env_check {name}: skipped (os/hosts filter)")
            continue

        # env.json is the user's own machine: a bare-Python command is a
        # log-only note; only a fix that fails that way carries the hint.
        for hit in lint_manifest_hits({"env_checks": [entry]}, source="env.json"):
            ctx.quiet(hit.message)

        rc, detail = run_env_command(check, timeout)
        if rc == 0:
            ctx.ok(f"env_check {name}: ok")
            continue
        if rc is None:
            ctx.fail(
                f"env_check {name}: CHECK could not run - {detail}",
                type="env_check", name=name,
                message=(
                    f"{name}: check could not run ({detail}). Checks must "
                    f"be cheap and side-effect free; fix the check command "
                    f"or raise the entry's 'timeout'."
                ),
                agent_msg=_with_instructions(
                    f"{name}: check could not run ({detail})."
                ),
                persist_across_sessions=True,
            )
            continue

        if fix is None:
            # Check-only entry: manual-attention item (spec step 2). The
            # description is the entry's user-facing instruction; detail is
            # the check's last output line.
            description = entry.get("description")
            parts = [p for p in (
                description if isinstance(description, str) else None,
                detail,
            ) if p]
            ctx.fail(
                f"env_check {name}: needs manual attention - {'; '.join(parts)}",
                type="env_check", name=name,
                message=f"{name}: {'; '.join(parts)}",
                user_msg=_env_check_user_text(name, '; '.join(parts)),
                agent_msg=_with_instructions(f"{name}: {'; '.join(parts)}"),
                persist_across_sessions=True,
            )
            continue

        if bool(entry.get("elevated", False)) and not _privileges_available(ctx.current_os):
            ctx.fail(
                f"env_check {name}: needs elevation - deferred; run: {fix}",
                type="env_check", name=name,
                message=f"{name}: fix requires elevation: {fix}",
                elevation={
                    "method": "command", "command": fix,
                    "os": ctx.current_os, "id": f"env_check:{name}",
                    # Lets a later rewrite, and the runner, refuse this fix
                    # once the entry is deleted or changed -- a changed
                    # `check` with an unchanged `fix` included (queue_records).
                    "entry_sha256": _entry_sha256(entry),
                    # `description` is the entry's own human phrasing, but it
                    # doubles as prose documentation and is often far too long
                    # to collate; the name is the honest fallback (better a
                    # terse slug than a sentence cut off mid-clause). The full
                    # description still reaches the user via `message` below.
                    "label": _item_label(
                        entry.get("label"), entry.get("description"), name,
                    ),
                    # The entry already declares how long its fix may take; the
                    # engine bounds its fix-all wait by the queue's declarations
                    # rather than one blanket number.
                    "timeout": timeout,
                    # Optional, and usually absent: fix_queue.cost_of falls back
                    # to reading the timeout above, which already separates a
                    # 3600s toolkit download from a default-timeout config fix.
                    # Declare it only when that inference is wrong.
                    **({"cost": cost} if cost else {}),
                    # Author-declared piggyback-only housekeeping: the fix rides
                    # the queue but never generates an admin nag on its own.
                    **({"opportunistic": True}
                       if entry.get("opportunistic") else {}),
                },
                agent_msg=(
                    f"The env check '{name}' is not configured and its fix "
                    f"needs elevated privileges, which a background "
                    f"SessionStart hook must not request; bootstrap deferred "
                    f"it into the fix queue."
                ),
                persist_across_sessions=True,
            )
            continue

        _fix_rc, fix_detail = run_env_command(fix, timeout)
        # A fix may install a tool and update the REGISTRY PATH, which this
        # already-running process cannot see: its os.environ predates the fix,
        # and run_env_command hands that same environ to the check's shell. The
        # re-check would then hunt for a binary that is installed but invisible
        # and report a spurious FAILED for a fix that worked (cuda-toolkit --
        # `command -v nvcc` after `winget install Nvidia.CUDA` -- is the live
        # example). Merge the registry PATH back in first, exactly as
        # _strategy_install_command does before ITS re-check.
        repair_path()
        # The fix's exit code is advisory; the re-check is authoritative
        # (task rule: env_checks has NO trust exceptions).
        re_rc, _re_detail = run_env_command(check, timeout)
        if re_rc == 0:
            ctx.action(
                f"env_check {name}: fixed - {fix_detail}",
                display=f"env_check {name}: fixed",
            )
        else:
            fix_detail = _with_python_hint(fix_detail, fix_detail)
            ctx.fail(
                f"env_check {name}: FAILED - {fix_detail}",
                type="env_check", name=name,
                message=f"{name}: {fix_detail}",
                user_msg=_env_check_user_text(name, fix_detail),
                agent_msg=_with_instructions(f"{name}: {fix_detail}"),
                persist_across_sessions=True,
            )


# The env.json phase table (spec 4.4). Section order is load-bearing:
# `machines` validation runs first (in _process_env_pass, before dispatch),
# then symlinks -> shell_rc -> macos_defaults -> macos_hotkeys ->
# login_items -> env_checks (array order within each; a contract script's
# internal ordering is its own business), mirroring _MANIFEST_PHASES.
# Until a section has a handler here it is reported as an ignored unknown
# key (forward compatibility, spec 4.5).
_ENV_PHASES = (
    (("symlinks",), _env_phase_symlinks),
    (("shell_rc",), _env_phase_shell_rc),
    (("macos_defaults",), _env_phase_macos_defaults),
    (("macos_hotkeys",), _env_phase_macos_hotkeys),
    (("login_items",), _env_phase_login_items),
    (("env_checks",), _env_phase_env_checks),
)


def _validate_env_machines(ctx, merged, hostname, current_os):
    """The machines-registry gatekeeping (spec 4.2).

    Returns True when entry processing may proceed. Every violation is a
    hard error: one descriptive persistent failure item, no fallbacks --
    personalization refuses to guess. On success, sets ``ctx.machine_key``
    and ``ctx.machine``.
    """
    from .env_manifest import resolve_machine, validate_entry_filters

    machines = merged.get("machines")
    if not isinstance(machines, dict) or not machines:
        ctx.fail(
            "machines registry MISSING - required in any env.json that declares entries",
            type="env_manifest",
            name="machines",
            message=(
                "env.json has no 'machines' registry. Declare every known "
                "machine in ~/.claude/env.json, e.g. "
                '{"machines": {"<hostname>": {"os": "macos|ubuntu|windows"}}}.'
            ),
            agent_msg=(
                "The merged env.json declares entries but no 'machines' "
                "registry, which is required (env.json entries are keyed by "
                "machine identity). Add a 'machines' object to "
                "~/.claude/env.json mapping each hostname to at least "
                '{"os": "macos|ubuntu|windows"}, then ask the user to type '
                "'fix-all' to re-run bootstrap."
            ),
            persist_across_sessions=True,
        )
        return False

    known = ", ".join(sorted(machines))

    # Entry-filter validation (list shape + hosts typo protection) is
    # registry-level -- run it before host resolution so a filter error
    # surfaces even on a machine that is itself unregistered on a later pass.
    filter_errors = validate_entry_filters(merged, machines)
    for err in filter_errors:
        ctx.fail(
            f"entry filter INVALID - {err}",
            type="env_manifest",
            name="entry_filter",
            message=err,
            agent_msg=(
                f"env.json entry-filter validation failed: {err} Fix the "
                "manifest, then ask the user to type 'fix-all' to re-run "
                "bootstrap."
            ),
            persist_across_sessions=True,
        )
    if filter_errors:
        return False

    machine_key = resolve_machine(machines, hostname)
    if machine_key is None:
        ctx.fail(
            f"UNKNOWN MACHINE '{hostname}' - not in the env.json machines registry",
            type="env_manifest",
            name="machines",
            message=(
                f"Unknown machine '{hostname}'. Known machines: {known}. "
                f"Either the registry is missing this machine, or the "
                f"hostname itself is wrong (an OS reinstall resets it) -- "
                f"check which before changing either."
            ),
            agent_msg=(
                # TWO causes, and the engine cannot tell them apart. Naming
                # only the first one was a real defect: after an OS reinstall
                # resets a hostname, "add it to the registry" writes a
                # reinstall artifact into the FLEET registry permanently, and
                # the reader has no signal that the other repair exists. State
                # both and let the human decide which side is wrong.
                f"This machine's hostname '{hostname}' is not declared in "
                f"the env.json machines registry (known machines: {known}). "
                f"env.json personalization refuses to run on an unknown "
                f"machine -- no fallbacks. There are TWO possible causes and "
                f"bootstrap cannot distinguish them, so do NOT pick one "
                f"silently: either (1) this is a genuinely new machine and "
                f"the registry is incomplete -- add the hostname to "
                f"~/.claude/env.json under 'machines' (value at minimum "
                f'{{"os": "macos|ubuntu|windows"}}); or (2) the HOSTNAME is '
                f"the error -- an OS reinstall or a rename left this machine "
                f"answering to the wrong name, and the fix is to restore the "
                f"hostname, NOT to add it to the registry (doing so records "
                f"the reinstall artifact in the fleet registry permanently). "
                f"Ask the user which it is, then apply that repair and ask "
                f"them to type 'fix-all' to re-run bootstrap. bootstrap.json "
                f"provisioning is unaffected."
            ),
            persist_across_sessions=True,
        )
        return False

    declared_os = machines[machine_key].get("os")
    if declared_os != current_os:
        detail = (
            f"declares os '{declared_os}'" if declared_os
            else "declares no 'os'"
        )
        ctx.fail(
            f"OS MISMATCH for machine '{machine_key}' - {detail}, "
            f"but this host detected as '{current_os}'",
            type="env_manifest",
            name="machines",
            message=(
                f"Machine '{machine_key}' {detail} in the env.json machines "
                f"registry, but this host detected as '{current_os}'. "
                f"Likely a hostname collision (e.g. dual-boot installs "
                f"sharing a hostname) or a registry typo -- fix the registry "
                f"before any personalization runs."
            ),
            agent_msg=(
                f"env.json machine '{machine_key}' {detail}, but "
                f"detect_os() reports '{current_os}'. This usually means a "
                f"hostname collision across dual-boot installs or a wrong "
                f"'os' value in ~/.claude/env.json. Fix the machines "
                f"registry, then ask the user to type 'fix-all' to re-run "
                f"bootstrap."
            ),
            persist_across_sessions=True,
        )
        return False

    ctx.machine_key = machine_key
    ctx.machine = machines[machine_key]
    ctx.ok(
        f"machine '{machine_key}' identified (hostname {hostname}, os {current_os})"
    )
    return True


def _process_env_pass(project_dir, current_os, data_dir, plugin_root,
                      action_entries, ok_entries, engine_version="",
                      hostname=None, quiet_entries=None, project_key=None,
                      write_stamp=True):
    """Step 3e: process the layered env.json manifest, gated by env_state.json.

    The gate record is this ORIGIN's: ``project_key`` (the pass's key; when
    None, the sha1 of ``project_dir``, or ``_global_`` without one) selects it,
    so one project's clean pass cannot close the gate of another project whose
    elevated check still fails -- the closed gate would hide that failure and
    the queue rewrite would drop its fix. ``write_stamp`` False (a plain
    --console pass) reads the gate but records nothing.

    Returns the list of failure dicts (empty when green, skipped, or when no
    env.json exists anywhere). The gate (spec 4.4): the phase runs only when
    there is no stamp (first run or explicit reset via
    scripts/env-reset-cooldown.sh), the merged-manifest hash changed, the
    last result was not clean, the engine version changed, or the stamp is
    older than the periodic re-check TTL (ENV_STATE_MAX_AGE_SECONDS);
    otherwise it logs one verbose line and is skipped entirely. A parse
    error in any layer forces the pass to run and stamps it failed, so it
    re-runs every session until fixed.
    """
    from .env_manifest import (
        GLOBAL_ENV_KEY, canonical_manifest_hash, current_hostname,
        env_gate_reason, env_state_age, load_layered_env_manifests,
        read_env_state, write_env_state,
    )
    from .interpreter_env import project_key as _hash_project_dir

    if project_key is None:
        project_key = (_hash_project_dir(project_dir) if project_dir
                       else GLOBAL_ENV_KEY)

    merged, parse_errors = load_layered_env_manifests(project_dir)
    if not merged and not parse_errors:
        return []  # env.json not in use anywhere -- nothing to gate or stamp

    manifest_hash = canonical_manifest_hash(merged)
    if parse_errors:
        reason = "manifest parse error"
    else:
        reason = env_gate_reason(
            read_env_state(data_dir, project_key), manifest_hash,
            engine_version,
            stamp_age=env_state_age(data_dir, project_key))
    if reason is None:
        ok_entries.append("up to date (merged manifest unchanged, last pass clean)")
        # The gate is closed for the manifest as a whole -- but `cadence: always`
        # entries are exempt by definition. Without this, an always-entry runs on
        # NEITHER lane in the one session per cooldown window that takes the full
        # path: the shell picks RUN_KIND=full (so the always lane never starts)
        # and this early return skips env_checks entirely. That periodic hole is
        # the whole guarantee the cadence exists to make, so run them here too --
        # silently, and WITHOUT restamping env_state.json, which still describes
        # the last time the FULL manifest converged.
        #
        # "Silently" means never displayed (this path writes no
        # bootstrap_display.pending, mirroring the throttled always lane), but
        # NOT silently in the log: a cadence:always fix that mutates (clone,
        # pull, commit) or fails must still leave a trace, or the repo's
        # "Anti-pattern: silent bootstrap operations" rule is violated on this
        # path alone. Mirror the throttled lane's own choice at the run_kind
        # == "always" branch (this module, ~L677-700): collect actions +
        # failures into one log block via write_log_block. No cooldown stamp,
        # env_state, or display-pending write from here.
        _closed_gate_failures, _closed_gate_actions, _closed_gate_ok = \
            _run_always_entries_only(
                merged, current_os, data_dir, plugin_root, project_dir, hostname)
        _closed_gate_entries = list(_closed_gate_actions)
        _closed_gate_entries.extend(
            f"env_check {f.get('name', '?')}: {f.get('message', 'FAILED')}"
            for f in _closed_gate_failures)
        if _closed_gate_entries:
            from .log import write_log_block
            write_log_block(data_dir, "bootstrap always", _closed_gate_entries)
        return []
    ok_entries.append(f"running ({reason})")

    if hostname is None:
        hostname = current_hostname()
    ctx = _EnvManifestContext(
        merged, current_os, data_dir, plugin_root,
        action_entries, ok_entries, project_dir,
        hostname, merged.get("machines") or {},
        quiet_entries=quiet_entries,
    )

    for pe in parse_errors:
        ctx.fail(
            f"manifest {pe['path']}: PARSE FAILED - {pe['error']}",
            display="manifest: PARSE FAILED",
            type="manifest_parse",
            path=pe["path"],
            message=pe["error"],
            agent_msg=(
                f"The env manifest at {pe['path']} failed to parse "
                f"({pe['error']}). Open the file, fix the JSON syntax, and "
                "ask the user to type 'fix-all' to re-run bootstrap. Common "
                "causes: missing/extra commas, unquoted keys, trailing commas."
            ),
            persist_across_sessions=True,
        )

    if merged and _validate_env_machines(ctx, merged, hostname, current_os):
        handled = {"machines"}
        for keys, handler in _ENV_PHASES:
            handled.update(keys)
            if any(merged.get(k) for k in keys):
                handler(ctx)
        # Forward compatibility (spec 4.5): unknown keys are ignored with a
        # verbose log line, never an error -- an engine too old to know a
        # section skips it; the engine-version gate re-runs the phase once
        # an upgrade teaches the engine the section.
        for section in sorted(merged):
            if section not in handled:
                ctx.ok(f"section '{section}' ignored (not supported by this engine)")

    result = "failed" if ctx.failures else "clean"
    if write_stamp:
        write_env_state(data_dir, manifest_hash, engine_version, result,
                        project_key)
    else:
        ok_entries.append(f"env stamp not written (console pass; result "
                          f"{result})")
    return ctx.failures


def _run_always_entries_only(merged, current_os, data_dir, plugin_root,
                             project_dir, hostname=None):
    """Run only the `cadence: always` env_checks entries of an already-loaded
    manifest. Shared by the always lane and by the full pass's closed-gate
    path, so the two can never disagree about what "always" means.

    Returns (failures, action_entries, ok_entries). Writes no stamp of any
    kind -- the caller decides what, if anything, to record.
    """
    from .env_manifest import current_hostname

    if not merged or not merged.get("env_checks"):
        return [], [], []
    action_entries = []
    ok_entries = []
    ctx = _EnvManifestContext(
        merged, current_os, data_dir, plugin_root,
        action_entries, ok_entries, project_dir,
        hostname or current_hostname(), merged.get("machines") or {},
        cadence_filter="always",
    )
    if not _validate_env_machines(ctx, merged, ctx.hostname, current_os):
        # Unknown machine: the full pass reports that loudly on its own path.
        # Here it only means host filters cannot be evaluated, so run nothing.
        return ctx.failures, action_entries, ok_entries
    _env_phase_env_checks(ctx)
    return ctx.failures, action_entries, ok_entries


def _run_always_pass(project_dir, current_os, data_dir, plugin_root,
                     engine_version=""):
    """The throttled lane: run ONLY env_checks entries declaring
    `cadence: always`, then exit having changed no engine state.

    This exists because the per-project cooldown (60 min) and the env gate
    (24 h TTL) are both pass-level, so work that must be current EVERY
    session -- a repo pulled to head -- had no way to run without paying the
    whole pass. The lane is deliberately tiny and deliberately silent.

    What it must never do, and why each one matters:

    - No env_state.json read or write. Reading it would let the 24h gate
      suppress the lane (the exact wall this exists to get past); writing it
      would let a partial run mark the FULL env manifest converged, so the
      real pass would skip entries this lane never looked at.
    - No cooldown stamp, engine_ran_version, plugins_state_hash, alert file,
      or bootstrap_display.pending. Each is a completion signal for a full
      pass; advancing one here would report work that did not happen, and
      several of them are read as "something changed, re-run" triggers --
      writing them every session is precisely the self-triggering shape the
      change-gating discipline elsewhere in this file exists to prevent.
    - No user-visible output. Outcomes are logged, never displayed. A
      failure here is not silently dropped: the entry is still an ordinary
      env_checks entry, so the next full pass runs it through the normal
      reporting path.

    Returns (failures, action_entries) for the log block only.
    """
    from .env_manifest import (
        current_hostname, load_layered_env_manifests,
    )

    merged, parse_errors = load_layered_env_manifests(project_dir)
    if not merged:
        # A parse error is a real problem, but it is the FULL pass's to
        # report -- this lane has no display channel and must not grow one.
        return [], []
    failures, action_entries, _ok = _run_always_entries_only(
        merged, current_os, data_dir, plugin_root, project_dir)
    return failures, action_entries


def _load_plugin_config(data_dir, action_entries=None, *, project_dir=None,
                        marketplace="", plugin_name=""):
    """Load standard user and project plugin config layers.

    Load failures are reported through ``action_entries`` rather than
    silently degrading to an empty config.
    """
    from pathlib import Path

    config_paths = [Path(data_dir) / "config.yaml"]
    if project_dir and marketplace and plugin_name:
        config_paths.append(
            Path(project_dir) / ".local-data" / marketplace / plugin_name / "config.yaml"
        )
    try:
        from .config_resolve import resolve_config
        config = resolve_config(config_paths)
    except Exception as e:
        if action_entries is not None:
            joined_paths = ", ".join(str(path) for path in config_paths)
            _append_detail(
                action_entries,
                f"config load FAILED - {joined_paths}: {e}",
                display="config load FAILED",
            )
        return {}

    if project_dir and marketplace and plugin_name and "plugin_data_dir" in config:
        from .config_resolve import ConfigError, resolve_plugin_data_dir
        try:
            resolve_plugin_data_dir(
                project_dir,
                marketplace=marketplace,
                plugin=plugin_name,
                config=config,
            )
        except ConfigError as e:
            if action_entries is not None:
                action_entries.append(f"config load FAILED - plugin_data_dir: {e}")
    return config


def _find_plugins_dir(plugin_root):
    """Find the directory containing installed_plugins.json by walking up from plugin_root.

    Works for all layouts:
    - Dev: ~/Dev/<marketplace>/plugins/bootstrap → finds at ../installed_plugins.json
    - Cache: ~/.claude/plugins/cache/<mkt>/bootstrap/<ver> → finds at ~/.claude/plugins/installed_plugins.json
    - Plugin-dir override: plugin_root is the dev tree but the registry lives at
      ~/.claude/plugins/ (potentially on a different drive). The walk-up can't
      reach it, so we fall back to the canonical prod location.

    Falls back to os.path.dirname(plugin_root) only as a last resort.
    """
    d = os.path.dirname(plugin_root)
    for _ in range(10):  # safety limit
        candidate = os.path.join(d, "installed_plugins.json")
        if os.path.isfile(candidate):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    # Walk-up didn't find it. Try the canonical prod location -- handles the
    # plugin-dir-override case where plugin_root is the dev tree on a different
    # drive than ~/.claude/plugins/.
    home = os.environ.get("HOME") or os.path.expanduser("~")
    prod_dir = os.path.join(home, ".claude", "plugins")
    if os.path.isfile(os.path.join(prod_dir, "installed_plugins.json")):
        return prod_dir
    # Final fallback: immediate parent (original behavior)
    return os.path.dirname(plugin_root)



def _run_script_phase(script_def, plugin_root, data_dir, config, action_entries, ok_entries=None, prefix="", plugin_name="", project_dir=None):
    """Run a custom bootstrap script. Returns list of failures."""
    import importlib.util

    if ok_entries is None:
        ok_entries = []
    log_entries = action_entries  # Failures and unconditional messages.
    script_path = os.path.join(plugin_root, script_def["path"])
    entry_point = script_def.get("entry_point", "bootstrap")

    if not os.path.isfile(script_path):
        log_entries.append(f"{prefix}script: skipped ({script_def['path']} not found)")
        return []

    # Build context object for the script
    ctx = _ScriptContext(config, data_dir, plugin_root, log_entries, ok_entries, prefix, plugin_name, project_dir)

    try:
        spec = importlib.util.spec_from_file_location("_bootstrap_script", script_path)
        if spec is None or spec.loader is None:
            log_entries.append(f"{prefix}script: FAILED - could not load {script_def['path']}")
            return []
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        func = getattr(module, entry_point, None)
        if func is None:
            log_entries.append(f"{prefix}script: FAILED - {entry_point}() not found in {script_def['path']}")
            return []

        func(ctx)
        # Persist unconditionally, including the empty case: an empty write is
        # how a requirement that has since been satisfied stops being reported.
        _write_deferred_requirements(data_dir, plugin_name, ctx.deferred)
        return ctx.failures
    except Exception as e:
        log_entries.append(f"{prefix}script: FAILED - {e}")
        # Deliberately no deferred write here -- a script that raised part-way
        # never finished deciding what it needs, so the previous pass's record
        # is better evidence than a truncated one.
        return []


DEFERRED_REQUIREMENTS_FILENAME = "deferred_requirements.json"


def _write_deferred_requirements(data_dir, plugin_name, deferred):
    """Publish a plugin's unmet deferred requirements to its data dir.

    The file is the handoff between the pass that DETECTED the unmet
    precondition and the action that later needs it: the point-of-need code
    reads the prepared statement from here rather than carrying its own
    paraphrase, so there is one authored copy of the ask.

    Rewritten in full on every pass that runs the script, and REMOVED when the
    plugin defers nothing -- that is what makes a requirement disappear once it
    is satisfied, with no separate clear step to forget.
    """
    path = os.path.join(data_dir, DEFERRED_REQUIREMENTS_FILENAME)
    if not deferred:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    payload = {
        "plugin": plugin_name,
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "requirements": deferred,
    }
    try:
        os.makedirs(data_dir, exist_ok=True)
        _write_atomic(path, json.dumps(payload, indent=2) + "\n")
    except OSError:
        # Never let a bookkeeping write break the pass -- the requirement is
        # deferred by definition, so failing to record it costs a prompt at
        # the point of need, not correctness.
        pass


class _ScriptContext:
    """Context object passed to custom bootstrap scripts."""

    def __init__(self, config, data_dir, plugin_root, log_entries, ok_entries, prefix, plugin_name, project_dir=None):
        self.config = dict(config) if config else {}
        self.config_path = os.path.join(data_dir, "config.yaml")
        self.data_dir = data_dir
        self.plugin_root = plugin_root
        # Canonical project root the engine was invoked against (Claude Code's
        # launch CWD). May be None for non-project sessions. Scripts should use
        # this instead of re-deriving from Path.cwd() — never walk up looking
        # for .claude/ since Claude Code itself does not.
        self.project_dir = project_dir
        self.failures = []
        self.deferred = []
        self._log_entries = log_entries
        self._ok_entries = ok_entries
        self._prefix = prefix
        self._plugin_name = plugin_name

    def save_config(self) -> None:
        """Write config back to disk."""
        from .config_check import save_yaml_config
        save_yaml_config(self.config_path, self.config)

    def add_failure(self, failure_type: str, **kwargs) -> None:
        """Register a failure for fix-all aggregation."""
        failure = {"type": failure_type, "plugin": self._plugin_name}
        failure.update(kwargs)
        self.failures.append(failure)

    def add_deferred_requirement(self, name: str, *, user_msg: str, agent_msg: str,
                                 satisfied_by: str = None) -> None:
        """Record an unmet precondition WITHOUT escalating it.

        The counterpart to add_failure, for a requirement only SOME capability
        needs. It produces no fix-all entry, no elevation task, and no
        session-start prompt -- bootstrap does not ask. The action that needs
        the requirement preflights, finds this record in the plugin's
        deferred_requirements.json, and asks the user then, at the one moment
        they have the context to decide.

        Use it whenever a developer who never invokes the capability would not
        notice the precondition was unmet: credentials, paid API access,
        opt-in plugins, hardware-specific tooling. Use add_failure only for a
        precondition the machine genuinely needs regardless of what the session
        goes on to do.

        ``satisfied_by`` names the command or action that resolves it, so the
        point-of-need code can offer the fix without restating it.
        """
        requirement = {"name": name, "plugin": self._plugin_name,
                       "user_msg": user_msg, "agent_msg": agent_msg}
        if satisfied_by:
            requirement["satisfied_by"] = satisfied_by
        self.deferred.append(requirement)

    def log(self, message: str) -> None:
        """Add an action log entry. Always shown to the user."""
        self._log_entries.append(f"{self._prefix}{message}")

    def log_ok(self, message: str) -> None:
        """Add an ok log entry. Hidden from the user; shown only in verbose mode."""
        self._ok_entries.append(f"{self._prefix}{message}")


def _read_new_log_entries(data_dir, start_time=None):
    """Read log entries since the last time we displayed them.

    Reads every display-eligible block, not just the shell's. Blocks written by
    other processes are the point of reading the log back: the shell hook's
    pre-Python block and the `<label> elevation` block from a fix-all re-check
    must surface. Internal `bootstrap always`, `bootstrap harvest`, and
    `bootstrap lock` blocks are explicitly log-only and are skipped here.

    Filtering a block here changes presentation only. `bootstrap.log` retains
    the block, and `bootstrap_events.jsonl` keeps every recorded entry.

    Uses a 'last_displayed_at' file to track the timestamp of the last display.
    Does NOT update the marker — call _update_display_marker() after all entries are written.

    A `start_time` floor (default: now - 120s) bounds the lookback window even
    when the marker is missing or stale. This prevents the engine from dumping
    the entire historical log to the user when the marker is reset (e.g. on
    fresh installs, version downgrades, or after a corrupt-marker recovery).
    Without this bound, the user would see months of stale entries — including
    historical failures already resolved — every time the marker disappears.
    """
    from .log import LOG_FILENAME
    log_file = os.path.join(data_dir, LOG_FILENAME)
    marker_file = os.path.join(data_dir, "last_displayed_at")

    try:
        with open(log_file, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except FileNotFoundError:
        return ""

    # Read last-displayed timestamp
    last_displayed = ""
    try:
        with open(marker_file, "r") as f:
            last_displayed = f.read().strip()
    except FileNotFoundError:
        pass

    # Compute the floor: 120 seconds before start_time covers shell startup
    # plus clock skew without including any pre-session content.
    if start_time is None:
        start_time = datetime.now(timezone.utc)
    floor_dt = start_time - timedelta(seconds=120)
    floor = floor_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    # Effective marker is the LATER of last_displayed and the floor. This means
    # entries older than `start_time - 120s` are never re-displayed, even if the
    # marker is missing or stale.
    effective_marker = max(last_displayed, floor)

    # Filter to blocks strictly after the effective marker.
    # Timestamps are only on header lines (--- label timestamp ---).
    # Untimestamped headers (or content before any header) start excluded —
    # they only get included if a subsequent timestamped header lets them in.
    # Known limitation (B20): timestamps are second-resolution and the
    # comparison is strict, so a block a concurrent session writes within the
    # SAME second as the marker is never displayed. Accepted: the window is
    # one second, the entries still land in bootstrap.log, and an inclusive
    # comparison would re-display every already-shown block instead.
    new_lines = []
    include_block = False
    for line in lines:
        ts = _extract_timestamp(line)
        if ts:
            # This is a header line — decide whether to include this block
            include_block = (
                ts > effective_marker and not _is_log_only_header(line)
            )
        if include_block:
            new_lines.append(line)

    if not new_lines:
        return ""

    return "".join(new_lines).rstrip("\n")


def _resolve_download_def(download_block, current_os):
    """Pick the right download entry for this host.

    Lookup order:
      1. "<os>-<arch>" — e.g. "macos-arm64", "windows-amd64". Allows shipping
         distinct binaries per architecture.
      2. "<os>" — for tools whose binary doesn't vary by arch on this OS.

    Returns the matching entry dict, or None if neither key is present.
    """
    if not isinstance(download_block, dict) or not download_block:
        return None
    from .platform_detect import detect_arch
    arch_key = f"{current_os}-{detect_arch()}"
    if arch_key in download_block:
        return download_block[arch_key]
    return download_block.get(current_os)


def _parse_semver(v):
    """Parse a dotted version into a comparable (major, minor, patch) tuple.

    Tolerant: strips a leading ">=", ignores pre-release/build suffixes, and
    treats non-numeric components as 0. "1.2.3" -> (1,2,3); ">=0.21" -> (0,21,0).
    """
    s = str(v).strip()
    if s.startswith(">="):
        s = s[2:].strip()
    out = []
    for part in s.split(".")[:3]:
        num = ""
        for ch in part:
            if ch.isdigit():
                num += ch
            else:
                break
        out.append(int(num) if num else 0)
    while len(out) < 3:
        out.append(0)
    return tuple(out)


def _version_satisfies(current, required):
    """True if `current` >= the minimum `required` version (both dotted semver).

    `required` may be bare ("0.21.0") or ">=0.21.0" -- both mean "at least".
    No other form (a caret/tilde range, a bare ">") is documented or
    supported. `_parse_semver` only strips a leading ">="; handing it
    anything else scans a non-digit leading character to 0 ("^1.2.0" ->
    (0, 2, 0)), which would let a much older `current` falsely satisfy the
    requirement. Guarded here rather than in `_parse_semver` itself, which
    stays a generic tolerant parser other callers (own-vs-ran version
    comparisons) rely on for plain version strings.
    """
    req = str(required).strip()
    if req and not req.startswith(">=") and not req[0].isdigit():
        return False
    return _parse_semver(current) >= _parse_semver(required)


def _clear_project_cooldown(data_dir, project_dir):
    """Delete this project's cooldown stamp so the next SessionStart re-runs.

    Routed through the stamps module (project scope), which mirrors the path
    construction in hooks/sessionstart/session-bootstrap.sh:
    <data_dir>/cooldowns/last_run_epoch.<sha1(project_dir)>, with the same
    "_global_" fallback when no project_dir is available. bash and Python share
    the path convention, not a function — see stamps.py's bash/Python boundary
    note. Silent on any I/O error (Stamp.clear swallows it) -- a stale stamp at
    worst delays the next re-run by the throttle window; it never blocks
    remediation.
    """
    from .stamps import project_stamp
    project_stamp(data_dir, "last_run_epoch", project_dir).clear()


def _restamp_project_cooldown(data_dir, project_dir):
    """Refresh this project's cooldown stamp at the end of a clean pass.

    Same project-scope stamp as _clear_project_cooldown. Only refreshes an
    EXISTING stamp — creating it is the shell hook's job (so console runs,
    tests, and direct engine invocations never plant cooldowns), and the
    failure path clears it instead. Content matches the shell's format: the
    current epoch as text (the shell reads it for the age check; the
    registry-bypass compares mtimes — and Stamp.write is the explicit touch that
    advances the mtime). Silent on I/O errors — at worst the registry-mtime
    bypass re-arms one extra pass.
    """
    import time
    from .stamps import project_stamp
    stamp = project_stamp(data_dir, "last_run_epoch", project_dir)
    if not stamp.exists():
        return
    try:
        stamp.write(str(int(time.time())))
    except OSError:
        pass


def _update_display_marker(data_dir):
    """Update the display marker to the latest timestamp in the log file."""
    from .log import LOG_FILENAME
    log_file = os.path.join(data_dir, LOG_FILENAME)
    marker_file = os.path.join(data_dir, "last_displayed_at")

    try:
        with open(log_file, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except FileNotFoundError:
        return

    latest_ts = ""
    for line in reversed(lines):
        ts = _extract_timestamp(line)
        if ts:
            latest_ts = ts
            break
    if latest_ts:
        os.makedirs(data_dir, exist_ok=True)
        with open(marker_file, "w") as f:
            f.write(latest_ts)


def _extract_timestamp(line):
    """Extract ISO timestamp from a log header line.

    Format: --- label YYYY-MM-DDTHH:MM:SSZ ---
    Returns the timestamp string or empty string.
    Rejects footer lines (--- label done in X.Xs ---).
    """
    line = line.strip()
    if line.startswith("---") and line.endswith("---"):
        parts = line.split()
        if len(parts) >= 3:
            candidate = parts[-2]
            # Must look like an ISO timestamp (starts with digit, contains T)
            if candidate and candidate[0].isdigit() and "T" in candidate:
                return candidate
    return ""


# Log blocks that are retained for diagnosis but have no user-facing display
# role. They remain available to the agent when emitted as additionalContext.
# Match as a header-label prefix so timestamped log blocks and any inline
# caller-channel form follow the same user-filtering rule.
_LOG_ONLY_BLOCK_PREFIXES = (
    "bootstrap always",
    "bootstrap harvest",
    "bootstrap lock",
)


def _is_log_only_header(line):
    """Whether ``line`` starts a block classified as log-only."""
    stripped = line.strip()
    if not stripped.startswith("--- "):
        return False
    header = stripped[4:]
    return any(header.startswith(prefix)
               for prefix in _LOG_ONLY_BLOCK_PREFIXES)


def _user_visible_log(log_content):
    """Drop log-only blocks from log content bound for the user.

    A block runs from its ``--- ... ---`` header to the next header, so a
    hidden header suppresses its body too. Content before any header is kept
    (it belongs to no block).
    """
    if not log_content:
        return ""
    kept, hiding = [], False
    for line in log_content.splitlines():
        stripped = line.strip()
        if stripped.startswith("--- "):
            hiding = _is_log_only_header(line)
        if not hiding:
            kept.append(line)
    return "\n".join(kept).strip("\n")


_USER_NOTICE_BLOCK_MARKER = " notice"


def _user_notice_blocks(log_content):
    """Just the reload/restart notice blocks from log content, or "".

    Companion to `_user_visible_log`, and it exists because dropping the log
    from the user's half of a collapsed message would otherwise drop these with
    it. Reload and bootstrap-staleness notices are NOT failures -- they ride in
    the display output as ordinary lines under a `<label> notice` header, and
    `additionalContext` deliberately carries no directive telling Claude to
    surface them (whether and when to restart is the user's call -- see
    plugin-reload-lifecycle.md). So the user's copy is the ONLY copy that
    reaches a human, and suppressing the log must not suppress these too.

    Block boundaries follow `_user_visible_log`: a block runs from its
    ``--- ... ---`` header to the next header. Content before any header
    belongs to no block and is therefore never a notice.
    """
    if not log_content:
        return ""
    kept, keeping = [], False
    for line in log_content.splitlines():
        stripped = line.strip()
        if stripped.startswith("--- "):
            header = stripped[4:]
            keeping = _USER_NOTICE_BLOCK_MARKER in header.split(":", 1)[0]
        if keeping:
            kept.append(line)
    return "\n".join(kept).strip("\n")


def _join_user_msg(*parts):
    """Join the non-empty pieces of a systemMessage body with blank lines."""
    return "\n\n".join(p for p in parts if p and p.strip())


def emit_success_response(log_content, label="bootstrap", output_file=None,
                          recorder=None, extra_context=""):
    """Emit hook JSON showing bootstrap log to user and agent.

    Reload/restart notices ride inside ``log_content`` as ordinary display
    lines. Deliberately NO relay directive in additionalContext: whether and
    when to restart after a plugin update is the user's call, and an
    "ACTION REQUIRED -- surface this now" preamble made the session's Claude
    treat a routine update notice as urgent. See plugin-reload-lifecycle.md.

    ``extra_context``, when given, is appended verbatim to
    ``additionalContext`` only -- never to ``systemMessage``. It carries
    content meant for Claude alone (currently the profile-prompt directive),
    so an otherwise silent pass (``log_content == ""``) with a non-empty
    ``extra_context`` still emits: additionalContext carries the directive,
    and no ``systemMessage`` key is added (``_user_visible_log("")`` is
    empty). This function is never called with a persistent_output_file, so
    ``extra_context`` never reaches one.
    """
    if output_file:
        # Background mode: consumed by UserPromptSubmit hook.
        # `systemMessage` is user-facing, `additionalContext` is Claude-facing.
        # Only the user's half is filtered: Claude keeps the log-only diagnostic
        # blocks, and a pass whose ONLY content was log-only shows the user
        # nothing at all rather than an empty header.
        body = f"{label} -> bootstrap complete:\n{log_content}"
        if extra_context:
            body = f"{body}\n\n{extra_context}"
        user_log = _user_visible_log(log_content)
        response = {
            "continue": True,
            "suppressOutput": False,
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": body,
            },
        }
        if user_log:
            response["systemMessage"] = f"{label} -> bootstrap complete:\n{user_log}"
        _write_atomic(output_file, json.dumps(response))
        _record_emit(recorder, "pending", response)
    else:
        # SessionStart hook: supports hookSpecificOutput with hookEventName.
        # Same body as the background branch above (only hookEventName and
        # the transport differ) -- see engine-execution-flow.md's "Non-background
        # output ... has the same channel split and differs only in
        # hookEventName".
        body = f"{label} -> bootstrap complete:\n{log_content}"
        if extra_context:
            body = f"{body}\n\n{extra_context}"
        user_log = _user_visible_log(log_content)
        response = {
            "continue": True,
            "suppressOutput": False,
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": body,
            },
        }
        if user_log:
            response["systemMessage"] = f"{label} -> bootstrap complete:\n{user_log}"
        print(json.dumps(response))
        _record_emit(recorder, "stdout", response)


# Failure types fix-all can deterministically remediate without user input.
# Anything else (config items asking for API keys, python_stub admin
# elevation, parse errors in user-edited files, generic custom failures)
# is manual-only — Claude can guide but can't run a one-shot command.
#
# marketplace/plugin/git_dep are deliberately ABSENT: they cross the network
# and only surface as failures after a failed in-line attempt, so they route to
# ASK (see _CREDENTIAL_NETWORK_TYPES / _ask_reason). json/ini stay here because
# their in-user-scope case is genuinely auto-fixable.
#
# Routing authority is _ask_reason, NOT this set: an out-of-scope json/ini
# failure is still a member here (so _is_auto_fixable reports True) yet _ask_reason
# returns "info" and the ASK partition wins -- the item is surfaced, never
# auto-run. This set governs fix-all *eligibility* for the AUTO path only; it is
# never consulted to override an ASK verdict.
_AUTO_FIXABLE_TYPES = frozenset({
    "path", "venv", "ini", "pypi", "json", "sync_to_data",
})


def _opportunistic(failure):
    """True when the failure's deferred task is piggyback-only housekeeping.

    Such a failure is dropped outright when the whole queue is opportunistic
    (see _elevation_step) -- surfacing it raw would recreate the exact nag the
    flag exists to remove.
    """
    desc = failure.get("elevation")
    return isinstance(desc, dict) and bool(desc.get("opportunistic"))


def _spoken_for(failure):
    """True when the aggregated elevation_script item covers this failure.

    Every failure carrying an `elevation` descriptor contributed a task to the
    fix queue, so the aggregate's offer resolves it.
    """
    return isinstance(failure.get("elevation"), dict)


def _visible_failures(failures):
    """Drop items the elevation aggregate speaks for, keeping the aggregate.

    No-op when no aggregate is present: without one, nothing else would report
    those failures and they would vanish silently.
    """
    if not any(f.get("type") == "elevation_script" for f in failures):
        return failures
    return [f for f in failures if not _spoken_for(f)]


def _collapse_occurred(failures):
    """True when the aggregate exists AND actually speaks for something.

    The predicate for dropping the raw action log from the USER's half of a
    mixed-failure message. `_visible_failures` collapses the failure LIST, but
    the log is built from every action entry the pass emitted, so a pass with
    one root cause and a handful of unrelated stragglers still handed the user
    one line per DEPENDENT. When a collapse happened, the collated per-item
    summary (`_auto_user_msg` / `_ask_user_msg`, both built from the collapsed
    set) is the one-line-per-root-cause surface and the log is the noise it
    exists to replace. Claude's half keeps the log verbatim either way.
    """
    return any(f.get("type") == "elevation_script" for f in failures) and \
        any(_spoken_for(f) for f in failures)


def _is_elevation_only(failures):
    """True when the aggregate is present and every remaining failure IS it.

    The predicate for the focused message. The only call site
    (emit_failure_response) always passes failures already filtered through
    `_visible_failures`, which drops every item the aggregate speaks for --
    so by the time this runs, nothing left is ever `_spoken_for` and the only
    question is whether every remaining item is the aggregate itself.
    """
    has_aggregate = any(f.get("type") == "elevation_script" for f in failures)
    if not has_aggregate:
        return False
    return all(f.get("type") == "elevation_script" for f in failures)


def _is_auto_fixable(failure):
    t = failure.get("type")
    if t == "elevation_script":
        # fix-all launches the fix runner itself -- but only where that launch
        # can actually happen. `fix_all_cmd` is set exactly when it can (Windows,
        # and not already inside a fix-all run), so it doubles as the eligibility
        # signal: on Unix there is no TTY to prompt on, and re-offering fix-all
        # during a fix-all run that just failed would loop the prompt.
        return bool(failure.get("fix_all_cmd"))
    if t == "tool":
        # Tools are fix-all eligible only when we know how to install them
        # AND the install hasn't already run successfully. If install_state
        # is "installed_but_path_stale", rerunning the install just produces
        # "already installed" — fix-all can't help; it's a bootstrap bug.
        # installed_but_path_stale: reinstall just says "already installed".
        # manual_install: there's no unattended installer — only the user can act.
        # needs_elevation: only the user can run sudo — a background hook must not.
        # check_failed_after_install: the entry's own check still fails; a
        # reinstall cannot change that (the agent acts on the check's output).
        if failure.get("install_state") in (
            "installed_but_path_stale", "manual_install", "needs_elevation",
            "check_failed_after_install",
        ):
            return False
        return bool(failure.get("install_cmd"))
    return t in _AUTO_FIXABLE_TYPES


# The two-outcome contract (fleet-management policy). Every surfaced issue is
# exactly ONE of:
#   AUTO -- fix it now, no prompt. This is the DEFAULT, because bootstrap
#           manages a fleet: it will happily INSTALL SOFTWARE and edit manifests
#           unattended, as long as the fix needs none of the three things below.
#   ASK  -- get the user's go-ahead via the AskUserQuestion tool FIRST, because
#           the fix requires one of exactly three things only the user can give:
#             "elevation" -- admin / root / UAC / sudo a background hook cannot
#                            obtain;
#             "action"    -- a physical or out-of-band act only the user can
#                            perform (press a device button, restart the IDE,
#                            install a GUI app with no unattended installer);
#             "info"      -- a value only the user holds (an API key/secret,
#                            which machine in the fleet this is).
# There is no third "guide the user through it / work through it manually"
# outcome. See skills/bootstrap/references/remediation-reference.md
# ("Two outcomes: auto-fix or ask") for the authored criteria and rationale.
_ASK_REASONS = ("elevation", "action", "info")


# Types whose fix crosses the network and can fail on authentication. Each of
# these only becomes a *failure* AFTER the engine already attempted the
# operation in-line (add_marketplace / install_plugin / clone_git_dep) and it
# failed -- so the item reaching remediation is a failed network/auth op, not a
# fresh one. Handing Claude an AUTO "fix now, run the command" for it is doomed
# twice over: retrying what the engine just failed accomplishes nothing, and the
# common failure cause is a credential (SSH key, token) a background hook cannot
# supply. Route to the user instead. (This never touches the happy path -- a
# marketplace/plugin/git op that succeeds in-line produces no failure.)
_CREDENTIAL_NETWORK_TYPES = frozenset({"marketplace", "plugin", "git_dep"})


def _normalize_scope_path(p):
    """Resolve a path the same way on both sides of the scope compare:
    expanduser, then realpath (follows symlinks -- a symlink planted inside
    ~/.claude that points outside must not read as in-scope), then normcase
    (a no-op except on Windows, where it casefolds and normalizes slashes).

    Using expanduser() here -- rather than reading $HOME directly -- is what
    keeps this in sync with the root: on Windows Git Bash, $HOME is msys-style
    ("/c/Users/x") while os.path.expanduser() resolves the native profile via
    USERPROFILE, so building the root from raw $HOME and the target from
    expanduser compared two differently-shaped strings and never matched (see
    fix_runner.py's HOME split note for the same underlying mismatch).
    """
    return os.path.normcase(os.path.realpath(os.path.expanduser(str(p))))


def _user_scope_root():
    """The one tree bootstrap may write to unattended: ~/.claude."""
    return _normalize_scope_path(os.path.join("~", ".claude"))


def _path_in_user_scope(p):
    """True when p resolves inside ~/.claude. Empty/None -> True (nothing to
    guard: the failure names no write target)."""
    if not p:
        return True
    root = _user_scope_root()
    ap = _normalize_scope_path(p)
    return ap == root or ap.startswith(root + os.sep)


def _write_target(failure):
    """The filesystem path an AUTO fix for this failure would write, if it names
    one. json carries `target`, ini carries `file`, sync carries `dst`."""
    return failure.get("target") or failure.get("file") or failure.get("dst")


def _ask_reason(failure):
    """Why this failure must ASK the user first: 'elevation' | 'action' | 'info',
    or None when it is AUTO-fixable (the fleet default).

    An explicit `ask_reason` on the failure wins -- that is how a check
    (`env_check`, a plugin `custom_bootstrap` via `ctx.add_failure`, ...) declares
    it needs the user. Otherwise the reason is derived from signals the engine
    already records, so the common cases need no per-site annotation.
    """
    explicit = failure.get("ask_reason")
    if explicit in _ASK_REASONS:
        return explicit
    t = failure.get("type")
    state = failure.get("install_state")
    # Elevation: admin/UAC/sudo the hook cannot obtain.
    if state == "needs_elevation" or t in ("python_stub", "elevation_script"):
        return "elevation"
    # Action: something only the user can physically do.
    if state == "manual_install" or t == "bootstrap_outdated":
        return "action"
    # Info: a value only the user can supply, or a diagnostic only they can run.
    if state == "installed_but_path_stale" or t in ("config", "project_config"):
        return "info"
    # Network + credential classes: a failed marketplace/plugin/git op needs the
    # user, not a doomed AUTO retry (see _CREDENTIAL_NETWORK_TYPES).
    if t in _CREDENTIAL_NETWORK_TYPES:
        return "info"
    # Scope guard: an AUTO fix may only write inside ~/.claude. A json/ini/
    # sync_to_data remediation the manifest points at a shared or VCS-tracked
    # file must ask first -- editing a shared file unattended is the failure
    # we will not repeat. Every type _write_target knows a target for is
    # covered here, not just json/ini, else a sync_to_data whose dst falls
    # outside ~/.claude would slip through as AUTO. In-user-scope targets
    # stay AUTO.
    if t in ("json", "ini", "sync_to_data") and not _path_in_user_scope(_write_target(failure)):
        return "info"
    # Safety net: AUTO means "fix it now" and hands Claude a run-this directive,
    # so an item bootstrap CANNOT actually auto-fix (no runnable command/edit and
    # not fix-all-eligible) must not be routed there -- it would be told to "run
    # the command shown" with nothing to run. Surface it to the user instead
    # (ASK/info). Phase 2 either gives such an item a real remediation (-> AUTO)
    # or a precise ask reason; until then, asking is the safe default.
    if not _auto_fixable_now(failure):
        return "info"
    return None


def _auto_fixable_now(failure):
    """True when Claude can carry the fix out with NO user input: a fix-all-
    eligible type, or an explicit runnable command on the failure. Distinct from
    `_is_auto_fixable` (fix-all-runnable specifically) -- an AUTO item may also be
    a plain command Claude runs itself or a manifest edit it makes.

    The fallback below must agree with `_is_auto_fixable` on the two shapes it
    already routes ASK: a tool stuck in a blocked install_state (retrying just
    says "already installed", or only the user can run the manual/elevated
    step) still carries its old `install_cmd`, and a credential/network type
    (_CREDENTIAL_NETWORK_TYPES) still carries its `remediation_cmd` -- both
    would otherwise read as "genuinely runnable" here. In practice `_ask_reason`
    already routes both to ASK before ever calling this, so the gap was
    latent; a caller of this function on its own must still get the right
    answer.
    """
    if _is_auto_fixable(failure):
        return True
    t = failure.get("type")
    if t == "tool" and failure.get("install_state") == "check_failed_after_install":
        # No command to run, yet the agent CAN act with no user input: the check's
        # own output names the cause (AUTO, with the agent line saying so).
        return True
    if t == "tool" and failure.get("install_state") in (
        "installed_but_path_stale", "manual_install", "needs_elevation",
    ):
        return False
    if t in _CREDENTIAL_NETWORK_TYPES:
        return False
    return bool(failure.get("install_cmd") or failure.get("remediation_cmd")
                or failure.get("remediation"))


def _needs_user(failure):
    """True when the failure is ASK (needs the user before we touch the machine),
    False when it is AUTO (fix it now)."""
    return _ask_reason(failure) is not None


def _format_indexes(idxs):
    """Render a sorted index list as '#1, #2, #4' for footer copy."""
    return ", ".join(f"#{i}" for i in idxs)


# Suffix appended to an ASK item's user-facing line, naming the constraint the
# user has to satisfy. "info" is deliberately ABSENT: "needs a detail from you"
# restates what the item's own message already says and just made the line
# longer, so an info item is shown bare. elevation/action stay because each
# names a real constraint the message body does not carry.
_ASK_REASON_BLURB = {
    "elevation": "needs admin access",
    "action": "needs you to do something",
}


def _short_label(f, limit=None):
    """A friendly one-line label for a failure's summary line.

    Prefer the plugin/check-authored `user_msg` (that is where a friendly,
    plain-language phrasing like 'hue-kit wants to pair with your Hue bridge'
    lives), then `message`, then name/type.

    `limit` selects the audience. The systemMessage summary puts ONE item per
    LINE, so it passes no limit and gets the full phrasing -- that is where the
    user actually reads what is wrong. A COLLATED caller (the AskUserQuestion
    directive, which flattens every item onto one line) passes
    messages.ITEM_MAX and gets the first candidate that FITS, whole; the long
    ones are skipped rather than cut, so no line ever ends mid-clause. See
    engine-collated-messages.md, "Collated message text".
    """
    def first_line(value):
        return str(value).splitlines()[0] if value else ""

    candidates = (first_line(f.get("user_msg")), first_line(f.get("message")),
                  f.get("name"), f.get("type"), "issue")
    if limit is None:
        return next((str(c) for c in candidates if c and str(c).strip()), "issue")
    return _item_label(*candidates, limit=limit)


def _auto_label_lines(auto):
    """User-facing labels for the AUTO (fix-now) items: list[str].

    Tools get the self-evident "Install <name>"; everything else uses its short
    label. No index refs -- the user never sees the numbered additionalContext.
    """
    lines = []
    for f in auto:
        if f.get("type") == "tool":
            lines.append(f"Install {f.get('name', 'tool')}")
        else:
            lines.append(_short_label(f))
    return lines


def _ask_label_lines(ask, limit=None):
    """User-facing labels for the ASK items: list[(label, reason)].

    `limit` is passed straight through to _short_label -- None for the
    one-item-per-line systemMessage, messages.ITEM_MAX for the collated
    directive.

    The elevation_script aggregate expands into one line per queued task (its
    own `labels` field -- do not recompute), each an elevation reason; every
    other ASK item contributes its short label + its own ask reason.
    """
    lines = []
    for f in ask:
        if f.get("type") == "elevation_script":
            for lbl in f.get("labels") or []:
                lines.append((lbl, "elevation"))
        else:
            lines.append((_short_label(f, limit=limit), _ask_reason(f) or "info"))
    return lines


def _auto_user_msg(auto):
    """systemMessage block for AUTO items: named items + a fixing-now line."""
    body = "\n".join(_auto_label_lines(auto))
    lead = "Bootstrap is fixing these automatically -- no action needed from you."
    return f"{body}\n{lead}" if body else lead


def _ask_user_msg(ask):
    """systemMessage block for ASK items: one named item per line.

    No trailing "Claude will ask before changing anything" line: it was a
    constant, it said the same thing on every ASK message, and the
    AskUserQuestion prompt that follows demonstrates it a beat later anyway.
    An item whose reason has no blurb (info) is shown bare.
    """
    lines = []
    for lbl, reason in _ask_label_lines(ask):
        blurb = _ASK_REASON_BLURB.get(reason)
        lines.append(f"{lbl} ({blurb})" if blurb else lbl)
    return "\n".join(lines)


def _ask_agent_directive(failures, ask_idxs):
    """The additionalContext directive for ASK items: mandate AskUserQuestion.

    Generalizes the compliant elevation-aggregate template (fix_queue.py): state
    the problem once, require a single AskUserQuestion with exactly two options
    ("Do nothing" leading, then "Fix"), act only on "Fix", never re-prompt.
    """
    from .messages import ITEM_MAX
    labels = _ask_label_lines([failures[i - 1] for i in ask_idxs],
                              limit=ITEM_MAX)
    listed = _numbered(lbl for lbl, _ in labels)
    reasons = sorted({reason for _, reason in labels})
    return (
        f"ASK THE USER before touching items {_format_indexes(ask_idxs)} -- they "
        f"need {', '.join(reasons)} (elevation = admin/UAC/sudo a background hook "
        f"cannot obtain; action = something only the user can do, e.g. press a "
        f"device button, restart the IDE, install a GUI app; info = a value only "
        f"the user has, e.g. an API key or which machine this is). Do NOT run "
        f"their fixes yet. A queued 'fix-all' line is easy to miss, so ASK with "
        f"the AskUserQuestion tool -- do not merely mention it. Question: "
        f'"Bootstrap needs your OK to fix: {listed}. Go ahead?" Exactly two '
        f'options, in this order: 1. "Do nothing" (the default -- bootstrap '
        f're-checks next session, nothing is lost); 2. "Fix" (carry out the '
        f'per-item steps above). Act ONLY if the user picks "Fix" (or says so); '
        f'on "Do nothing", say nothing further and do not re-prompt.'
    )


def _auto_agent_directive(auto_idxs):
    """The additionalContext directive for AUTO items: cleared to run now.

    This text lands in a CONSUMER's session through the same channel that
    carries untrusted content, so it must satisfy the agent-directive standards
    (docs/reference/agent-directive-standards.md): every claim true, every
    authority claim naming a file the receiving agent can open, and nothing
    that withholds from the user or bypasses them. Do not reintroduce an
    unbacked "this is policy" assertion or a "do not wait for the user" clause  agent-directive-ok
    -- a directive the reader cannot verify is indistinguishable from injected
    text, and one user has already (correctly) refused this one.

    Precision matters in the scope sentence: the out-of-scope guard is
    json/ini-specific. Shell-rc PATH edits write outside ~/.claude and stay
    AUTO, so an unqualified "nothing outside ~/.claude is auto-fixed" would be
    false. See remediation-reference.md's scope-guard bullet.
    """
    return (
        f"Items {_format_indexes(auto_idxs)} are AUTO under bootstrap's "
        f"documented two-outcome contract: non-elevated installs, venv setup, "
        f"in-user-scope manifest edits, and PATH entries. Fixes needing "
        f"elevation, a physical user action, or a value only the user holds -- "
        f"plus any json/ini edit whose target is outside ~/.claude -- are "
        f"routed to the ASK list instead. Criteria: the bootstrap skill's "
        f"references/remediation-reference.md ('Two outcomes: auto-fix or "
        f"ask'); routing: bootstrap_lib/engine.py (_ask_reason). Run the "
        f"command shown or make the described edit for each, then tell the "
        f"user what you did. If they want to review first, or to stop, do that."
    )


def _emit_unsupported_platform(message, data_dir, args, recorder=None):
    """Surface an unsupported-platform hard error and stop the pass.

    Non-Ubuntu Linux fails fast (detect_os raised UnsupportedPlatformError):
    the platform is unsupported as a fact, so this is NOT a per-item fix-all
    failure -- there is nothing to auto-fix. It surfaces through the same
    channels as normal engine output (a bootstrap_display.pending file in
    background mode, stdout JSON on SessionStart, plain text in console mode)
    so the user sees WHY bootstrap did not run. The pass returns without
    touching tools, manifests, or the cooldown stamp -- the shell hook already
    stamped the per-project cooldown BEFORE launching the engine, so leaving it
    in place means this message re-surfaces at most once per cooldown window
    (not on every session).

    The background write uses _write_pending_if_absent, not _write_atomic:
    an unconsumed bootstrap_display.pending is a verdict the user has not yet
    seen, and this hard-error path must not clobber it -- the same reasoning
    behind the crash sink (_emit_engine_crash) using the same guard.
    """
    label = "bootstrap"
    system_message = f"{label} -> {message}"
    additional_context = (
        f"{label} -> bootstrap did not run: {message} This is not fixable in "
        "place; tell the user this platform is unsupported by bootstrap."
    )
    if args.console:
        print(system_message)
        return
    if args.background:
        response = {
            "continue": True,
            "suppressOutput": False,
            "systemMessage": system_message,
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": additional_context,
            },
        }
        pending = os.path.join(data_dir, "bootstrap_display.pending")
        _write_pending_if_absent(pending, json.dumps(response))
        _record_emit(recorder, "pending", response)
    else:
        response = {
            "continue": True,
            "suppressOutput": False,
            "systemMessage": system_message,
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": additional_context,
            },
        }
        print(json.dumps(response))
        _record_emit(recorder, "stdout", response)


def _emit_focused(failure, label, output_file, persistent_output_file,
                  recorder=None, log_content=None, extra_context=""):
    """Emit ONE failure's own messages as the whole response.

    Used when every failure shares a single remediation, so the numbered list
    and fix-all footer would only bury it.

    Two-outcome contract still holds here: a focused ASK failure must direct
    Claude through AskUserQuestion. The elevation_script aggregate already builds
    that directive itself (fix_queue.py), so it is passed through untouched; any
    other ASK-type focused failure (e.g. python_stub -- UAC elevation) is wrapped
    so its agent-facing text mandates the AskUserQuestion prompt instead of a
    bare 'walk them through it'.

    ``log_content``'s reload/restart notice blocks (see _user_notice_blocks)
    are threaded into the systemMessage for the same reason the general path
    threads them: a pass that both installs a plugin and queues an elevation
    aggregate must not lose the "restart to load it" notice just because it
    took the focused path.

    ``extra_context`` (the profile-prompt directive) is appended to
    ``additionalContext`` AFTER the persistent copy is written, so it never
    reaches ``persistent_output_file`` -- a directive that must be re-asked
    every session must not be baked into the file re-primed across sessions.
    """
    user_msg = failure.get("user_msg", failure.get("message", ""))
    agent_msg = failure.get("agent_msg", failure.get("message", ""))
    if _needs_user(failure) and failure.get("type") != "elevation_script":
        directive = _ask_agent_directive([failure], [1])
        agent_msg = f"{directive}\n\nAfter the user picks \"Fix\", the steps are:\n{agent_msg}"
    system_message = _join_user_msg(
        f"{label}: {user_msg}", _user_notice_blocks(log_content))
    response = {
        "continue": True,
        "suppressOutput": False,
        "systemMessage": system_message,
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit" if output_file else "SessionStart",
            "additionalContext": f"{label} -> {agent_msg}",
        },
    }
    if output_file:
        if persistent_output_file:
            _write_atomic(persistent_output_file, json.dumps(response))
        if extra_context:
            response["hookSpecificOutput"]["additionalContext"] += f"\n\n{extra_context}"
        _write_atomic(output_file, json.dumps(response))
    else:
        if extra_context:
            response["hookSpecificOutput"]["additionalContext"] += f"\n\n{extra_context}"
        print(json.dumps(response))
    _record_emit(recorder, "focused", response)


def emit_failure_response(failures, current_os, log_content, label="bootstrap", output_file=None, persistent_output_file=None, recorder=None, extra_context=""):
    """Emit hook JSON with fix-all directives to stdout or file.

    If persistent_output_file is provided AND any failure is marked
    `persist_across_sessions`, the same JSON is also written to that path so
    subsequent sessions can re-prime bootstrap_display.pending from it.

    ``extra_context`` (the profile-prompt directive) is appended to
    ``additionalContext`` only, and only AFTER any persistent copy is
    written, so it never survives into ``persistent_output_file`` -- see
    ``_emit_focused`` for why that ordering matters.
    """
    agent_lines = [f"{label} -> Setup issues found. Fix in order:\n"]

    # Items the aggregated elevation_script item already speaks for are not
    # listed again: each carries an `elevation` descriptor that IS a task in the
    # queue the aggregate offers to run, and re-stating the elevation rationale
    # once per item is what made this output unreadable. Suppression is
    # conditional on the aggregate actually existing -- if the queue write
    # failed there is nothing speaking for them, so they must surface raw.
    collapsed = _collapse_occurred(failures)
    failures = _visible_failures(failures)

    for i, f in enumerate(failures, 1):
        plugin_tag = f" [{f['plugin']}]" if f.get("plugin", "bootstrap") != "bootstrap" else ""
        if f["type"] == "tool":
            state = f.get("install_state", "no_install_cmd")
            if state == "installed_but_path_stale":
                # Don't prescribe a reinstall — winget will say "already
                # installed" and the user loops. Tell Claude what actually
                # happened so it can decide whether to ask the user to
                # verify with `where.exe` or escalate as a bootstrap bug.
                agent_lines.append(
                    f"{i}. {f['name']}{plugin_tag}: install ran successfully but bootstrap still "
                    f"can't find the binary. Don't re-run the install command — it will say "
                    f"\"already installed.\" Ask the user to run `where.exe {f['name']}` "
                    f"(Windows) or `which {f['name']}` (Unix) and report where the binary "
                    f"actually lives; that location should be added to ~/.local/bin or bootstrap's "
                    f"download fallback."
                )
            elif state == "check_failed_after_install":
                # The entry's own `check` is the authority and it still fails.
                # No PATH advice, no question to the user: the check's output
                # (carried in the message) names what to fix.
                agent_lines.append(
                    f"{i}. {f['name']}{plugin_tag}: {f.get('message', 'its check command still fails')}. "
                    f"Don't re-run the install and don't ask the user where the binary lives. "
                    f"Fix the cause the check output names (for a project entry, the project's "
                    f"own check or what it checks), then re-run bootstrap."
                )
            elif state == "install_failed":
                agent_lines.append(
                    f"{i}. Install of {f['name']} failed{plugin_tag}. "
                    f"Read the captured installer output in bootstrap_events.jsonl before retrying."
                )
            elif state == "manual_install":
                agent_lines.append(
                    f"{i}. Install {f['name']}{plugin_tag} manually — there is no unattended "
                    f"installer for this OS. Install the vendor package and ensure "
                    f"`{f['name']}` is on PATH. If this machine doesn't use it, disable the "
                    f"plugin or override the tool in a layered bootstrap.json."
                )
            elif state == "scoop_failed":
                agent_lines.append(
                    f"{i}. Installing {f['name']}{plugin_tag} via Scoop failed: "
                    f"{f.get('message', 'see log')}. Check network access and that Scoop "
                    f"could be provisioned (~/scoop), then re-run."
                )
            elif state == "brew_failed":
                agent_lines.append(
                    f"{i}. Installing {f['name']}{plugin_tag} via Homebrew failed: "
                    f"{f.get('message', 'see log')}. Ensure Homebrew is installed "
                    f"(https://brew.sh) and the formula/cask name is correct, then re-run."
                )
            elif state == "apt_failed":
                agent_lines.append(
                    f"{i}. Installing {f['name']}{plugin_tag} via apt failed: "
                    f"{f.get('message', 'see log')}. Check the package name and apt "
                    f"sources, then re-run."
                )
            elif state == "needs_elevation":
                # Only the user can elevate; a background hook must not sudo/UAC.
                # Surface the exact manual command (carried in agent_msg).
                agent_lines.append(
                    f"{i}. {f.get('agent_msg') or (f['name'] + ' needs elevation to install')}"
                    f"{plugin_tag}"
                )
            else:
                agent_lines.append(f"{i}. Install {f['name']}{plugin_tag}: `{f['install_cmd'] or 'see documentation'}`")
        elif f["type"] == "path":
            agent_lines.append(f"{i}. Add {f['path']} to PATH{plugin_tag}")
        elif f["type"] == "venv":
            agent_lines.append(f"{i}. Setup venv{plugin_tag}: `{f['remediation_cmd']}`")
        elif f["type"] == "git_dep":
            agent_lines.append(f"{i}. Clone {f['name']}{plugin_tag}: `{f['remediation_cmd']}`")
        elif f["type"] == "config":
            agent_lines.append(f"{i}. {f['agent_msg']}{plugin_tag}")
        elif f["type"] == "project_config":
            agent_lines.append(f"{i}. {f['agent_msg']}{plugin_tag}")
        elif f["type"] == "ini":
            agent_lines.append(f"{i}. Fix INI setting {f['key']} in {f['file']}{plugin_tag}: {f['message']}")
        elif f["type"] == "pypi":
            agent_lines.append(f"{i}. Download {f['package']} from PyPI{plugin_tag}: {f['message']}")
        elif f["type"] == "script":
            agent_lines.append(f"{i}. Script issue{plugin_tag}: {f.get('message', 'see log')}")
        elif f["type"] == "json":
            agent_lines.append(f"{i}. Merge JSON entries into {f['target']}{plugin_tag}: {f['message']}")
        elif f["type"] == "marketplace":
            # An authored agent_msg wins: a failed add is a durable, credential-
            # shaped fault whose remediation is a question for the user, not the
            # "Add marketplace X" retry this generic line implies.
            if f.get("agent_msg"):
                agent_lines.append(f"{i}. {f['agent_msg']}{plugin_tag}")
            else:
                agent_lines.append(f"{i}. Add marketplace {f['name']}{plugin_tag}: {f['message']}")
        elif f["type"] == "plugin":
            if f.get("agent_msg"):
                agent_lines.append(f"{i}. {f['agent_msg']}{plugin_tag}")
            else:
                agent_lines.append(f"{i}. Install plugin {f['ref']}{plugin_tag}: {f['message']}")
        elif f["type"] == "sync_to_data":
            agent_lines.append(f"{i}. Sync {f['src']} -> {f['dst']}{plugin_tag}: {f['message']}")
        elif f["type"] == "python_stub":
            agent_lines.append(f"{i}. python stub fix needed{plugin_tag}: {f.get('agent_msg', f.get('message', 'see log'))}")
        elif f["type"] == "elevation_script":
            # Aggregated remediation: names what the ONE fix queue covers.
            # Fix-all eligible where the engine can actually launch the runner
            # (Windows, outside an existing fix-all run) -- see _is_auto_fixable.
            agent_lines.append(f"{i}. {f.get('agent_msg', f.get('message', 'run the elevation remediation script'))}{plugin_tag}")
        elif f["type"] == "manifest_parse":
            agent_lines.append(f"{i}. {f.get('agent_msg', f.get('message', 'manifest parse error'))}{plugin_tag}")
        else:
            # Generic fallback for custom failure types (e.g. emitted by plugin
            # custom_bootstrap scripts via ctx.add_failure). If the failure
            # provides agent_msg / user_msg / message, surface it directly so
            # the fix-all directive reaches Claude instead of being silently
            # dropped. Without this, any unrecognized type produced no line at
            # all and Claude had no remediation guidance.
            generic = f.get("agent_msg") or f.get("user_msg") or f.get("message") or f"{f['type']}: see log"
            agent_lines.append(f"{i}. {generic}{plugin_tag}")

    # Two outcomes only (the fleet-management contract -- see _ask_reason): each
    # item is either AUTO (fix now, no prompt -- the default, and it covers
    # installing non-elevated software) or ASK (get the user's go-ahead via the
    # AskUserQuestion tool first, because the fix needs elevation, a user action,
    # or info only the user has). There is no third "manual attention" outcome.
    auto, ask, auto_idxs, ask_idxs = [], [], [], []
    for i, f in enumerate(failures, 1):
        if _needs_user(f):
            ask.append(f)
            ask_idxs.append(i)
        else:
            auto.append(f)
            auto_idxs.append(i)

    trailer_parts = []
    if auto_idxs:
        trailer_parts.append(_auto_agent_directive(auto_idxs))
    if ask_idxs:
        trailer_parts.append(_ask_agent_directive(failures, ask_idxs))
    agent_lines.append("\n" + "\n\n".join(trailer_parts))
    agent_msg = "\n".join(agent_lines)

    # User-facing (systemMessage) summary: the AUTO half says what is being fixed
    # for them; the ASK half names what Claude will ask about first.
    user_parts = []
    if auto:
        user_parts.append(_auto_user_msg(auto))
    if ask:
        user_parts.append(_ask_user_msg(ask))
    user_msg = "\n\n".join(user_parts)

    # Focused special-cases: when every failure shares ONE remediation, the
    # numbered list + fix-all boilerplate above is noise. Emit that item's own
    # structured messages instead and drop log_content entirely.
    #
    # python_stub: Python itself is broken, so there is nothing to enumerate.
    # elevation-only: one queue, one offer -- the aggregate already names what
    # it covers, and the per-task items are suppressed above.
    focus = None
    python_stub_failures = [f for f in failures if f["type"] == "python_stub"]
    if python_stub_failures and len(python_stub_failures) == len(failures):
        focus = python_stub_failures[0]
    elif _is_elevation_only(failures):
        focus = next(f for f in failures if f["type"] == "elevation_script")

    if focus is not None:
        _emit_focused(focus, label, output_file, persistent_output_file,
                      recorder=recorder, log_content=log_content,
                      extra_context=extra_context)
        return

    # General path: mixed failures.
    #
    # The user's half of the log is dropped once a collapse has happened. The
    # log carries one line per ITEM -- including every dependent the aggregate
    # already speaks for -- so a pass whose failures collapsed to one root cause
    # plus a few stragglers still handed the reader the uncollapsed list, which
    # is the exact readability problem the aggregate exists to solve. `user_msg`
    # is built from the COLLAPSED set and names one line per root cause, so it
    # is a strict improvement on the log here rather than a reduction. When
    # nothing collapsed the log is the only per-item detail the user has, and it
    # is kept verbatim. Claude's `additionalContext` always keeps the full log.
    # The notice blocks are carried across explicitly. They are not failures
    # and `user_msg` does not contain them, so without this the user loses a
    # "restart to load it" notice on any collapsed pass that also installed a
    # plugin -- suppressing noise would be suppressing a signal, which is the
    # exact defect class this whole change exists to remove.
    user_body = (
        _join_user_msg(f"{label} -> Setup issues found:", user_msg,
                       _user_notice_blocks(log_content),
                       "Full details of this pass are in bootstrap.log.")
        if collapsed else None
    )
    if output_file:
        # Background mode: consumed by UserPromptSubmit hook.
        # `additionalContext` gives Claude the full log + fix directives,
        # `systemMessage` is user-facing only. `user_msg` was selected above
        # based on the auto/manual partition.
        response = {
            "continue": True,
            "suppressOutput": False,
            "systemMessage": user_body or _join_user_msg(
                f"{label} -> Setup issues found. Fix in order:\n"
                f"{_user_visible_log(log_content)}".rstrip(),
                user_msg,
            ),
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": f"{label} -> bootstrap complete:\n{log_content}\n\n{agent_msg}",
            },
        }
        if persistent_output_file:
            _write_atomic(persistent_output_file, json.dumps(response))
        if extra_context:
            response["hookSpecificOutput"]["additionalContext"] += f"\n\n{extra_context}"
        _write_atomic(output_file, json.dumps(response))
    else:
        # SessionStart hook: supports hookSpecificOutput with hookEventName.
        # Same body as the background branch above (only hookEventName and
        # the transport differ) -- additionalContext always carries the
        # complete log alongside the numbered remediation steps (see
        # remediation-reference.md).
        response = {
            "continue": True,
            "suppressOutput": False,
            "systemMessage": user_body or _join_user_msg(
                f"{label} -> Setup issues found. Fix in order:\n"
                f"{_user_visible_log(log_content)}".rstrip(),
                user_msg,
            ),
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": f"{label} -> bootstrap complete:\n{log_content}\n\n{agent_msg}",
            },
        }
        if extra_context:
            response["hookSpecificOutput"]["additionalContext"] += f"\n\n{extra_context}"
        print(json.dumps(response))
    _record_emit(recorder, "pending" if output_file else "stdout", response)


if __name__ == "__main__":
    main()
