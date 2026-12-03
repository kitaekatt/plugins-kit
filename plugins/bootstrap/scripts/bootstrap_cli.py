#!/usr/bin/env python3
"""bootstrap -- the command-line face of the bootstrap engine.

Four verbs. The point of the first two is that a bootstrap pass is a
SINGLE-INSTANCE thing (bootstrap_lib.proc_lock). The fourth,
`bootstrap install-hook`, is an administrator lever that writes the
ensure-bootstrap SessionStart hook into a project (install_bootstrap_hook.py):

    bootstrap        Is a pass running right now? Says so -- and if one IS,
                     stays attached and streams it until it finishes.
                     `--json` is the non-blocking scripting form.
    bootstrap run    Run the full engine pass the hooks run -- marketplace
                     refresh, plugin updates, every installed plugin's
                     manifest, the four user/project layers -- now, in console
                     mode, for the working directory. It is not throttled by
                     the cooldown, so it is the force path. Refuse while
                     another pass is running; attaching could inherit that
                     pass's different project scope.
    bootstrap codex-hook
                     Run a synchronous full pass for a Codex SessionStart hook
                     and return Codex hook JSON with any project remediation.
    bootstrap reset  Clear the cooldown stamp so the NEXT session start runs a
                     real pass. Not a pass itself.
    bootstrap profile
                     Show or change the profile selection. `status --json` is
                     the cheap read a hook calls (it lists the verbs this
                     install has); `choices --for` previews a profile's plugin
                     questions; `apply` records a profile and its answers under
                     the engine lock and runs a pass; `clear --all` resets the
                     project's selection and answers under the same lock.
                     `apply`, `set` and `clear` also write the
                     `uninstall: true` plugin entries that retire the previous
                     profile into the project's bootstrap.local.json.

Why the status probe is not "try to acquire and release": acquiring clears a
stale lock and holds the mutex for an instant, so a mere status check could
make a real launcher stand down. ``proc_lock.lock_holder`` is the read-only
query, applying the identical staleness rules so the two can never disagree.

Why attaching needs a marker file: the pass recorder buffers its events and
writes them at exit (two file writes instead of hundreds), so there is
normally nothing to tail mid-pass. Dropping ``events.watch`` in the data dir
tells the recorder a human is reading and makes it flush as it goes; removing
it on the way out restores the cheap discipline. See records.WATCH_FILENAME.

Stdlib-only, like everything a bootstrap lever can rely on.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

# The tail loop's poll period. Comfortably finer than the recorder's own
# one-second watched-flush floor, so the bound on what a reader waits for is
# the recorder's interval, not this one.
POLL_INTERVAL = 0.25

# Leave a small margin below the generated Codex hook's 300-second limit so a
# stalled engine can still produce a bounded SessionStart response.
CODEX_ENGINE_TIMEOUT_SECONDS = 285
CODEX_SESSION_MARKER_TTL_SECONDS = 24 * 60 * 60

# How often the tail asks whether the pass is still running. Deliberately much
# coarser than POLL_INTERVAL: see the comment at its use in follow().
LOCK_CHECK_INTERVAL = 1.0

# `bootstrap run` waits this long for a running pass to finish before it
# gives up (a worktree take's setup can start during a SessionStart pass).
RUN_WAIT_SECONDS = 30 * 60

# After the lock clears, keep reading for this long. The recorder's atexit
# flush runs AFTER engine_lock's release (the context manager exits first,
# then interpreter shutdown runs atexit), so the final -- and most
# interesting -- records land slightly after the pass stops being "running".
# Leaving without this grace reliably truncates a pass's verdict.
FINAL_GRACE_SECONDS = 3.0

# This file ships at <plugin root>/scripts/, so bootstrap_lib is one level up.
# Putting it on sys.path here rather than in the shim keeps the module
# runnable by any caller (a test, `python scripts/bootstrap_cli.py`) and not
# only through its PATH lever. An IMPORT path derived from __file__, never a
# WRITE path -- every path this module writes comes from data_root() below.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# IMPORTED, not re-spelled. Both filenames are contracts with the recorder at
# the other end of them: the tail reads what it writes, and the watch marker is
# only honored under the exact name records.py stats for. A second literal here
# would keep working right up until one end was renamed.
from bootstrap_lib.records import EVENTS_FILENAME, WATCH_FILENAME  # noqa: E402
from bootstrap_lib import profiles as bootstrap_profiles  # noqa: E402


# --------------------------------------------------------------------------
# Discovery
# --------------------------------------------------------------------------

def data_root() -> str:
    """Mirror session-bootstrap.sh's BOOTSTRAP_DATA_ROOT derivation exactly.

    CLAUDE_BOOTSTRAP_DATA_ROOT redirects everything bootstrap owns to an
    alternate tree for one session (the claude-plugin-test launcher sets it);
    this lever has to target whatever tree the engine was pointed at, or it
    reports on a different machine state than the one being changed.
    """
    override = os.environ.get("CLAUDE_BOOTSTRAP_DATA_ROOT")
    if override:
        return override
    return os.path.join(os.path.expanduser("~"), ".claude", "plugins", "data")


def marketplaces() -> list:
    """Marketplace names that have a bootstrap data dir, newest activity first.

    Like bootstrap-reset-cooldown, this does NOT assume plugins-kit: the lever
    is installed into ~/.local/bin as a copy that cannot derive its own
    marketplace from $0. BOOTSTRAP_MARKETPLACE scopes to one.
    """
    scoped = os.environ.get("BOOTSTRAP_MARKETPLACE")
    if scoped:
        return [scoped]
    root = data_root()
    found = []
    try:
        for name in sorted(os.listdir(root)):
            if os.path.isdir(os.path.join(root, name, "bootstrap")):
                found.append(name)
    except OSError:
        pass
    return found or ["plugins-kit"]


def plugin_data_dir(marketplace: str) -> str:
    return os.path.join(data_root(), marketplace, "bootstrap")


def find_plugin_root(marketplace: str, fallback: str = "") -> str:
    """Locate the bootstrap plugin tree whose wrapper should run the pass.

    Prefers the highest installed CACHE version, because that is the code
    Claude Code actually loads -- running the marketplace clone instead would
    provision with a version the session is not using. The clone is the
    fallback for a machine that has the marketplace but no cached install yet.
    """
    # An explicit BOOTSTRAP_PLUGIN_ROOT outranks discovery. It is the only way
    # to point this command at a tree that is not the installed one -- a dev
    # checkout, a worktree -- and a resolver that quietly preferred the cache
    # would run the installed engine while reporting the requested root's
    # basename, which is worse than not honouring the variable at all.
    override = os.environ.get("BOOTSTRAP_PLUGIN_ROOT")
    if override and _is_plugin_root(override):
        return override

    home = os.path.expanduser("~")
    cache = os.path.join(home, ".claude", "plugins", "cache", marketplace, "bootstrap")
    best = None
    try:
        for name in os.listdir(cache):
            candidate = os.path.join(cache, name)
            if not _is_plugin_root(candidate):
                continue
            key = _version_key(name)
            if best is None or key > best[0]:
                best = (key, candidate)
    except OSError:
        pass
    if best is not None:
        return best[1]
    clone = os.path.join(home, ".claude", "plugins", "marketplaces",
                         marketplace, "plugins", "bootstrap")
    if _is_plugin_root(clone):
        return clone
    return fallback if _is_plugin_root(fallback) else ""


def _is_plugin_root(path: str) -> bool:
    return bool(path) and os.path.isfile(
        os.path.join(path, "hooks", "sessionstart", "session-bootstrap.sh"))


def _version_key(name: str) -> tuple:
    """Numeric sort key for a version directory.

    String order is wrong here in a way that bites: "0.98.1" sorts above
    "0.104.0", which would run a superseded engine.
    """
    parts = []
    for chunk in name.split("."):
        parts.append(int(chunk) if chunk.isdigit() else 0)
    return tuple(parts)


def holder(data_dir: str):
    """proc_lock.lock_holder, importable from an installed plugin tree."""
    from bootstrap_lib.proc_lock import lock_holder
    return lock_holder(data_dir)


# --------------------------------------------------------------------------
# status
# --------------------------------------------------------------------------

def describe(marketplace: str) -> dict:
    info = holder(plugin_data_dir(marketplace))
    if info is None:
        return {"marketplace": marketplace, "running": False}
    return {
        "marketplace": marketplace,
        "running": True,
        "pid": info.get("pid"),
        "elapsed_seconds": round(info.get("age") or 0.0, 1),
    }


def cmd_status(args) -> int:
    """Report, and -- when a pass IS running -- stay attached until it ends.

    The bare command does not merely answer the question and leave: if
    something is running, waiting for it is what the asker almost always
    wanted next, and an answer that scrolls away a second before the pass
    finishes is the least useful moment to stop. So it blocks and streams,
    exactly like `run` does when it finds a pass already in flight.

    `--json` is the exception and stays non-blocking: it is the scripting
    surface, and a machine-readable probe that hangs for the minutes a full
    pass takes is not one.
    """
    reports = [describe(m) for m in marketplaces()]
    if args.json:
        print(json.dumps(reports, indent=2))
        return 0

    for r in reports:
        if not r["running"]:
            print("%s: no bootstrap pass is running" % r["marketplace"])
        elif r["pid"] is None:
            print("%s: a bootstrap pass is starting (claiming the lock); "
                  "waiting for it" % r["marketplace"])
        else:
            print("%s: a bootstrap pass is RUNNING (pid %s, %s elapsed); "
                  "waiting for it"
                  % (r["marketplace"], r["pid"], _duration(r["elapsed_seconds"])))

    # Printed before any blocking follow() below, so it is visible whether or
    # not a pass is running: which interpreter THIS lever runs under, and
    # which interpreter the CURRENT DIRECTORY's project would resolve to.
    print("BOOTSTRAP_PYTHON=%s" % _bootstrap_python_value())
    project_python = _resolve_project_python()[0]
    if project_python is None:
        print("BOOTSTRAP_PROJECT_PYTHON is not set "
              "(this project declares project_python false)")
    else:
        print("BOOTSTRAP_PROJECT_PYTHON=%s" % project_python)

    running = [r for r in reports if r["running"]]
    if len(running) == 1:
        return follow(plugin_data_dir(running[0]["marketplace"]))
    if len(running) > 1:
        # Two passes at once is possible only across marketplaces, each with
        # its own lock. Tailing them interleaved would attribute lines to the
        # wrong engine, so say which and let the caller name one.
        print("\nMore than one marketplace has a pass running; "
              "set BOOTSTRAP_MARKETPLACE=<name> to follow one.")
    # Exit 0 whether or not a pass was running: "is one running" is a question
    # with two correct answers, and a non-zero code for one of them would read
    # as an error to every caller that checks `set -e` or `$?`. Scripts that
    # need the answer machine-readably use --json.
    return 0


def _duration(seconds) -> str:
    seconds = int(seconds or 0)
    if seconds < 60:
        return "%ds" % seconds
    return "%dm%02ds" % (seconds // 60, seconds % 60)


def _bootstrap_python_value() -> str:
    """The interpreter this lever runs under, in the manifest's variable form.

    Mirrors bootstrap_lib.interpreter_env.begin_pass; inlined because this CLI
    is stdlib-only, like every bootstrap lever.
    """
    return sys.executable.replace("\\", "/") if os.name == "nt" else sys.executable


def _resolve_project_python(start_dir=None, env=None):
    """The project interpreter for a working directory: ``(value, source)``.

    IMPORTED, not re-spelled: bootstrap_lib.interpreter_env implements the
    normative rule (``default_project_python``) and its terminal opt-out walk
    (``walk_opted_out``), the same one shell/project-python.sh and
    project-python.ps1 apply. bootstrap_lib is stdlib-only, like this lever.
    A CLI invocation answers from the directory alone: no manifest load and no
    per-project record (the record key is the SessionStart hook's hash of
    Claude's cwd, which a terminal cwd cannot reproduce).

    ``value`` is None, with source ``"opt_out"``, when the nearest decisive
    directory declares ``"project_python": false``; otherwise ``source`` is one
    of "virtual_env", "venv", "engine".
    """
    from bootstrap_lib import interpreter_env

    if start_dir is None:
        start_dir = os.getcwd()
    if env is None:
        env = os.environ
    start_dir = str(start_dir)
    if interpreter_env.walk_opted_out(start_dir, env=env):
        return None, interpreter_env.OPT_OUT
    return interpreter_env.default_project_python(start_dir, record_dir=None, env=env)


def _cli_shell_path(path, windows) -> str:
    """Forward-slash form on Windows; mirrors interpreter_env.shell_path."""
    return path.replace("\\", "/") if windows else path


# --------------------------------------------------------------------------
# python
# --------------------------------------------------------------------------

def cmd_python(args) -> int:
    """Print exactly one path: the project default, or this lever's own.

    No label, unlike `status` -- the contract here is a single line meant to
    be captured directly (``"$(bootstrap python)" script.py``). `--engine`
    swaps to the interpreter this lever itself runs under, the same value
    `status` shows as ``BOOTSTRAP_PYTHON=``.
    """
    if args.engine:
        print(_bootstrap_python_value())
        return 0
    value = _resolve_project_python()[0]
    if value is None:
        # An opted-out project has no project interpreter: an empty line and
        # status 1, as the shell resolver reports it, so "$(bootstrap python)"
        # never runs a guessed interpreter.
        print("")
        return 1
    print(value)
    return 0


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------

def cmd_run(args) -> int:
    marketplace = marketplaces()[0]
    if len(marketplaces()) > 1 and not os.environ.get("BOOTSTRAP_MARKETPLACE"):
        # Running the wrong marketplace's engine would provision the wrong
        # machine state silently, so refuse rather than guess. Status is
        # happy to report on all of them; a pass has to name one.
        sys.stderr.write(
            "bootstrap run: more than one marketplace has a bootstrap data dir "
            "(%s).\nSet BOOTSTRAP_MARKETPLACE=<name> to choose one.\n"
            % ", ".join(marketplaces()))
        return 2

    data_dir = plugin_data_dir(marketplace)
    plugin_root = find_plugin_root(marketplace, args.plugin_root)
    if not plugin_root:
        sys.stderr.write(
            "bootstrap run: no bootstrap plugin tree found for marketplace '%s'.\n"
            "Looked under ~/.claude/plugins/cache/%s/bootstrap and "
            "~/.claude/plugins/marketplaces/%s/plugins/bootstrap.\n"
            % (marketplace, marketplace, marketplace))
        return 2

    # A running pass is waited for, never attached to (its manifest scope may
    # differ) and never run beside (one engine lock per marketplace). An
    # engine exit 2 with another pass holding the lock is a stand-down after
    # losing the lock race, so it waits again under the same deadline. An exit
    # 2 with no holder (a usage error such as a bad forwarded flag) is final.
    deadline = time.monotonic() + RUN_WAIT_SECONDS
    while True:
        if not _wait_for_lock(data_dir, deadline):
            return 2
        code = _launch_pass(plugin_root, data_dir, Path.cwd(), args.forward,
                            project_only=getattr(args, "project_only", False))
        if code != 2 or holder(data_dir) is None:
            return code


def _wait_for_lock(data_dir: str, deadline: float) -> bool:
    """Wait until no pass holds the engine lock; False at the deadline."""
    info = holder(data_dir)
    if info is None:
        return True
    sys.stderr.write(
        "bootstrap run: another pass (pid %s) is running; waiting up to %ds "
        "for it to finish.\n" % (info.get("pid"), RUN_WAIT_SECONDS))
    sys.stderr.flush()
    while info is not None:
        if time.monotonic() >= deadline:
            sys.stderr.write(
                "bootstrap run: the other pass (pid %s) is still running after "
                "%ds; no pass ran.\n" % (info.get("pid"), RUN_WAIT_SECONDS))
            return False
        time.sleep(LOCK_CHECK_INTERVAL)
        info = holder(data_dir)
    return True


# --------------------------------------------------------------------------
# codex-hook
# --------------------------------------------------------------------------

def _hook_response(stdout: str):
    """Decode the engine's final JSON response, if it emitted one."""
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _bootstrap_engine_python() -> str:
    """Use the interpreter exported by bootstrap, with a legacy fallback."""
    return os.environ.get("BOOTSTRAP_PYTHON") or _bootstrap_python_value()


def _codex_session_input() -> dict:
    """Read Codex's JSON without attempting to consume an interactive TTY."""
    try:
        if sys.stdin.isatty():
            return {}
        raw = sys.stdin.read()
    except (OSError, ValueError):
        return {}
    if not raw or not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _claim_codex_session(data_dir: str, session_id) -> bool:
    """Claim a session once; a duplicate hook invocation is a quiet success."""
    if not isinstance(session_id, str) or not session_id:
        return True
    marker_dir = os.path.join(data_dir, "codex-hook-sessions")
    marker = os.path.join(
        marker_dir, hashlib.sha256(session_id.encode("utf-8")).hexdigest() + ".marker"
    )
    try:
        os.makedirs(marker_dir, exist_ok=True)
        now = time.time()
        for entry in os.scandir(marker_dir):
            if not entry.name.endswith(".marker"):
                continue
            try:
                if now - entry.stat().st_mtime > CODEX_SESSION_MARKER_TTL_SECONDS:
                    os.unlink(entry.path)
            except OSError:
                pass
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    except FileExistsError:
        return False
    except OSError:
        # Dedupe is an optimization. Never turn an unavailable data directory
        # into a Codex startup failure.
        return True
    return True


def cmd_codex_hook(args) -> int:
    """Run bootstrap as a synchronous Codex SessionStart hook.

    It launches the same engine entry as ``bootstrap run``; it differs only
    where Codex needs it to: the engine's SessionStart JSON on stdout instead
    of console text, the canonical project root instead of the exact cwd, and
    the project's interpreter record. The hook is a best-effort adapter and always
    returns success after emitting its context so a bootstrap defect cannot
    prevent Codex from opening the project.
    """
    if os.environ.get("BOOTSTRAP_NO_PASS"):
        # Helper-session opt-out; see the gate in session-bootstrap.sh.
        return 0
    from bootstrap_lib import codex_hook

    session_input = _codex_session_input()
    mkts = marketplaces()
    response = None
    context_parts = []
    requested_cwd = session_input.get("cwd")
    project_dir = requested_cwd if isinstance(requested_cwd, str) and os.path.isdir(
        requested_cwd
    ) else os.getcwd()
    project_dir = os.path.realpath(os.path.abspath(project_dir))
    if len(mkts) > 1 and not os.environ.get("BOOTSTRAP_MARKETPLACE"):
        context_parts.append(
            "Bootstrap could not choose a marketplace for this Codex startup. "
            "Set BOOTSTRAP_MARKETPLACE and retry. Available marketplaces: %s."
            % ", ".join(mkts)
        )
    else:
        marketplace = mkts[0]
        data_dir = plugin_data_dir(marketplace)
        if not _claim_codex_session(data_dir, session_input.get("session_id")):
            return 0
        plugin_root = find_plugin_root(marketplace, args.plugin_root)
        if not plugin_root:
            context_parts.append(
                "Bootstrap could not find its installed plugin tree for Codex. "
                "Run Claude once so bootstrap can provision itself, then retry."
            )
        else:
            runner = Path(plugin_root) / "engine" / "bootstrap_engine.py"
            try:
                result = subprocess.run(
                    [
                        _bootstrap_engine_python(), str(runner),
                        "--plugin-root", plugin_root,
                        "--data-dir", data_dir,
                        "--project-dir", str(project_dir),
                        "--project-key", "",
                    ],
                    cwd=str(project_dir), capture_output=True, text=True,
                    timeout=CODEX_ENGINE_TIMEOUT_SECONDS,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                context_parts.append(
                    "Bootstrap could not complete during this Codex startup (%s). "
                    "Run Claude once to repair bootstrap, then retry."
                    % type(exc).__name__
                )
            else:
                response = _hook_response(result.stdout)
                if result.stderr:
                    sys.stderr.write(result.stderr)
                if response is None and result.returncode != 0:
                    context_parts.append(
                        "Bootstrap did not complete during this Codex startup (exit %s). "
                        "Run Claude once to repair bootstrap, then retry."
                        % result.returncode
                    )

    if response is None and context_parts:
        response = _codex_context_response("\n\n".join(context_parts))
    elif response is not None and context_parts:
        response = codex_hook.add_additional_context(
            response, "\n\n".join(context_parts))
    if response is not None:
        print(json.dumps(response))
    return 0


def _codex_context_response(context: str) -> dict:
    return {
        "continue": True,
        "suppressOutput": False,
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": context,
        },
    }


#: The engine's record key for a terminal pass: it reads and writes no
#: per-project interpreter record (interpreter_env.GLOBAL_KEY). The record is
#: keyed by the SessionStart hook's hash of Claude's cwd, which a terminal cwd
#: cannot reproduce; an empty --project-key would still hash the directory.
TERMINAL_PROJECT_KEY = "_global_"

#: Layer files a terminal pass reads for its project, printed before it runs.
_LAYER_FILENAMES = ("bootstrap.json", "bootstrap.local.json")

#: The engine run kind `bootstrap run --project-only` selects.
PROJECT_RUN_KIND = "project"


def _engine_cmd(plugin_root, data_dir, project_dir, forward=(), project_only=False):
    """The engine argv shared by `run` and `profile set`.

    The same entry point the hooks run (engine/bootstrap_engine.py, launched
    as `codex-hook` launches it), in console mode. The differences from a hook
    pass are these flags: --console (terminal output; no log writes or
    lifecycle stamps), --project-key _global_ (no interpreter record) and
    --exit-status (a pass with failures exits 1, a stand-down 2).
    ``project_only`` adds --run-kind project: only the project layers and the
    project venv (engine._pass_project_lane).

    `profile set` passes its OWN resolved `project_dir` here rather than
    `Path.cwd()` -- `cmd_run` converges the working directory unconditionally
    (see the module docstring's F14 note), and a profile selection has to
    converge the project it was written for, not wherever the shell happens
    to be sitting.
    """
    runner = Path(plugin_root) / "engine" / "bootstrap_engine.py"
    return [
        _bootstrap_engine_python(), str(runner),
        "--plugin-root", plugin_root,
        "--data-dir", data_dir,
        "--project-dir", str(project_dir),
        "--project-key", TERMINAL_PROJECT_KEY,
        "--console", "--exit-status",
    ] + (["--run-kind", PROJECT_RUN_KIND] if project_only else []) + list(forward)


def _launch_pass(plugin_root, data_dir, project_dir, forward=(),
                 project_only=False) -> int:
    """Run one engine pass for `project_dir`, stream it, return its exit code.

    stdin is closed: a manifest command or custom script the pass runs must
    not be able to prompt on, or hang waiting for, the caller's terminal.
    """
    print("Bootstrap engine: %s" % plugin_root)
    home = Path(os.environ.get("HOME") or Path.home())
    directories = [home / ".claude", Path(project_dir) / ".claude"]
    if project_only:
        print("Project-only pass: user layers, marketplaces, plugin updates "
              "and plugin manifests are skipped.")
        directories = directories[1:]
    for directory in directories:
        for filename in _LAYER_FILENAMES:
            path = directory / filename
            print("  %s: %s" % (path, "present" if path.is_file() else "absent"))
    sys.stdout.flush()
    code = _stream_until_exit(
        data_dir,
        lambda: subprocess.Popen(
            _engine_cmd(plugin_root, data_dir, project_dir, forward,
                        project_only=project_only),
            stdin=subprocess.DEVNULL))
    if code == 0:
        print("Bootstrap pass completed.")
    elif code == 1:
        print("Bootstrap pass reported failures (exit 1).")
    elif code == 2:
        sys.stderr.write(
            "bootstrap: no pass ran (exit 2) -- another pass held the lock, "
            "or the engine refused its arguments.\n")
    return code


def _stream_until_exit(data_dir: str, launch) -> int:
    """Start the pass via ``launch()``, printing its records as they land.

    The child inherits stdout, so its own verdict still prints; the tail here
    carries the per-check lines that never reach console stdout. `emit`
    records are skipped -- that IS the verdict the child prints, and showing
    it twice is worse than not showing it here at all.

    The marker and the start offset are both established BEFORE the child
    exists: a record written between launching and attaching would otherwise
    fall in front of the offset and never print, and the recorder needs the
    marker in place to flush its very first records rather than its second
    second's worth.
    """
    events = os.path.join(data_dir, EVENTS_FILENAME)
    watch = os.path.join(data_dir, WATCH_FILENAME)
    offset = _size(events)
    with _watching(watch):
        proc = launch()
        while proc.poll() is None:
            offset = _drain(events, offset, verdict=False)
            time.sleep(POLL_INTERVAL)
        # The recorder's atexit flush lands after the process is reaped, so
        # drain past the exit rather than truncating the pass's last records.
        deadline = time.monotonic() + FINAL_GRACE_SECONDS
        while time.monotonic() < deadline:
            offset = _drain(events, offset, verdict=False)
            time.sleep(POLL_INTERVAL)
        _drain(events, offset, verdict=False)
    return proc.returncode


# --------------------------------------------------------------------------
# reset
# --------------------------------------------------------------------------

def cmd_reset(args) -> int:
    """Clear the cooldown, by DELEGATING to bootstrap-reset-cooldown.sh.

    Re-implementing the reset here would be a second answer to "which stamp
    files are a cooldown": the shell lever hashes $PWD exactly as
    session-bootstrap.sh does, sweeps every marketplace data dir, and clears
    the session-id guard alongside the stamp. Two implementations of that
    would agree until one of those three rules moved.

    So this verb exists for discoverability -- a user who has `bootstrap`
    on PATH should not have to know a second command name -- and every flag
    (`--all`, `--status`, `--project`, `--clear-alerts`, `--force`) is passed
    straight through, `--help` included.
    """
    script = find_reset_script(args.plugin_root)
    if not script:
        sys.stderr.write(
            "bootstrap reset: no bootstrap plugin tree found under %s.\n"
            % os.path.join(os.path.expanduser("~"), ".claude", "plugins"))
        return 2
    # `bash <path>`, not a direct exec: a cached or cloned plugin copy can
    # arrive without its mode bits, the same reason `run` spells it this way.
    # Resolved, never a bare name: Windows process creation searches System32
    # before PATH, so a bare `bash` starts WSL's launcher wherever WSL exists.
    from bootstrap_lib.tool_check import resolve_bash
    bash = resolve_bash()
    if not bash:
        sys.stderr.write("bootstrap reset: no bash found to run %s.\n" % script)
        return 127
    return subprocess.call([bash, script] + args.forward)


def find_reset_script(fallback: str = "") -> str:
    """Path to bootstrap-reset-cooldown.sh in whichever plugin tree is found.

    Tries every marketplace rather than marketplaces()[0]: the reset lever
    itself acts on all of them (or on BOOTSTRAP_MARKETPLACE), so the only
    question here is where a COPY of the script lives, and the first tree that
    has one will do.
    """
    for marketplace in marketplaces():
        plugin_root = find_plugin_root(marketplace, fallback)
        if not plugin_root:
            continue
        script = os.path.join(plugin_root, "scripts", "bootstrap-reset-cooldown.sh")
        if os.path.isfile(script):
            return script
    return ""


# --------------------------------------------------------------------------
# follow
# --------------------------------------------------------------------------

def follow(data_dir: str) -> int:
    """Stream the running pass's records until its lock clears.

    Attaches at the CURRENT end of the event file, so what prints is this
    pass's remaining output and not a replay of previous passes.
    """
    events = os.path.join(data_dir, EVENTS_FILENAME)
    watch = os.path.join(data_dir, WATCH_FILENAME)
    offset = _size(events)

    with _watching(watch):
        deadline = None
        next_lock_check = 0.0
        while True:
            offset = _drain(events, offset)
            if deadline is None:
                # Drain often, but check the LOCK rarely. Each check opens the
                # lock file, and on Windows a reader's open can collide with
                # the holder's own release rename (proc_lock retries through
                # it, but not colliding at all is better). Once a second is far
                # finer than anyone notices a pass ending.
                now = time.monotonic()
                if now < next_lock_check:
                    time.sleep(POLL_INTERVAL)
                    continue
                next_lock_check = now + LOCK_CHECK_INTERVAL
                if holder(data_dir) is None:
                    # The lock is gone but the recorder's atexit flush has not
                    # necessarily landed yet; keep draining for the grace
                    # window rather than cutting the verdict off.
                    deadline = time.monotonic() + FINAL_GRACE_SECONDS
            elif time.monotonic() >= deadline:
                _drain(events, offset)
                break
            time.sleep(POLL_INTERVAL)
    print("Bootstrap pass finished.")
    return 0


class _watching:
    """Hold the watch marker for the duration of a tail, whatever happens.

    Removal matters more than creation: leaving the marker behind would make
    every future pass flush per second for a reader who has gone. Covered on
    the normal path, on an exception, and on the Ctrl-C that is the single
    likeliest way a tail ends.
    """

    def __init__(self, path: str):
        self.path = path
        self._previous = {}

    def __enter__(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w") as f:
                f.write("%d\n" % os.getpid())
        except OSError:
            pass  # a tail that cannot flush faster is still a working tail
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                self._previous[sig] = signal.signal(sig, self._on_signal)
            except (OSError, ValueError, AttributeError):
                pass
        return self

    def _on_signal(self, signum, frame):
        self._cleanup()
        raise KeyboardInterrupt

    def __exit__(self, exc_type, exc, tb):
        self._cleanup()
        for sig, previous in self._previous.items():
            try:
                signal.signal(sig, previous)
            except (OSError, ValueError):
                pass
        return False

    def _cleanup(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _drain(path: str, offset: int, verdict: bool = True) -> int:
    """Print records appended since ``offset``; return the new offset.

    A file that SHRANK was rotated mid-tail (records.py keeps one previous
    generation at 2MB); restart from the beginning of the new one rather than
    seeking past its end and going permanently silent.
    """
    size = _size(path)
    if size < offset:
        offset = 0
    if size == offset:
        return offset
    # BINARY, deliberately. In text mode `tell()` returns an opaque cookie
    # and `seek()` accepts nothing else, so byte offsets taken from
    # os.path.getsize would be meaningless there -- and byte offsets are what
    # a tail needs, since the writer appends bytes.
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            chunk = f.read()
    except OSError:
        return offset

    # A partial final line means the writer is mid-append; leave it for the
    # next drain instead of printing half a record.
    raw_lines = chunk.split(b"\n")
    tail = raw_lines.pop()
    consumed = offset + len(chunk) - len(tail)

    for raw in raw_lines:
        line = raw.decode("utf-8", errors="replace").strip()
        if line:
            rendered = _render(line, verdict=verdict)
            if rendered:
                print(rendered)
    sys.stdout.flush()
    return consumed


def _render(line: str, verdict: bool = True):
    """One event line -> one human line, or None to skip it.

    ``verdict=False`` suppresses the pass verdict, for the caller whose child
    process is already printing that same verdict to the same terminal.
    """
    try:
        rec = json.loads(line)
    except ValueError:
        return None
    if rec.get("kind") == "emit":
        # The pass's verdict, as the user would have seen it at a prompt.
        if not verdict:
            return None
        message = rec.get("system_message")
        return "\n%s" % message if message else None
    text = rec.get("text")
    if not text:
        return None
    sev = rec.get("sev") or ""
    section = rec.get("section") or rec.get("plugin") or ""
    stamp = (rec.get("ts") or "")[11:19]
    prefix = " ".join(p for p in (stamp, sev, section) if p)
    return "%s: %s" % (prefix, text) if prefix else text


# --------------------------------------------------------------------------
# profile
# --------------------------------------------------------------------------

class ProfileEngineMissing(RuntimeError):
    """The installed bootstrap engine does not provide profile resolution."""


class ProfileInventoryError(RuntimeError):
    """The installed-plugin registry or a settings file could not be read."""


def _load_profile_state(project_dir):
    """Resolve the four layered manifests plus their profile state.

    Calls ``bootstrap_lib.engine._load_layered_manifests_ex`` directly -- the
    engine's own resolver, so the CLI and a live bootstrap pass can never
    disagree about what is selected. Called with NO ``data_dir``, so the
    deprecated ``<data_dir>/user-bootstrap.json`` legacy layer is left out of
    the profile report. An engine pass (a hook or ``bootstrap run``) still
    merges that layer at lowest priority and reports it as deprecated.

    Raises :class:`ProfileEngineMissing` -- never silently re-derives the
    layer list -- when the installed bootstrap plugin predates this helper.
    """
    try:
        from bootstrap_lib.engine import _load_layered_manifests_ex
    except ImportError as exc:
        raise ProfileEngineMissing(
            "bootstrap profile requires bootstrap_lib.engine."
            "_load_layered_manifests_ex (added in bootstrap 0.118.0); the "
            "installed bootstrap plugin predates it -- update it and retry."
        ) from exc
    return _load_layered_manifests_ex(project_dir)


def _user_local_profile_path():
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, ".claude", "bootstrap.local.json")


def _project_local_profile_path(project_dir):
    return os.path.join(str(project_dir), ".claude", "bootstrap.local.json")


def _profile_context(args):
    """Resolve ``(data_dir, plugin_root, project_dir)`` for a profile command.

    Refuses the same way ``cmd_run`` does when more than one marketplace has a
    bootstrap data dir and none is named: a profile write must not silently
    land beside the wrong marketplace's engine.
    """
    mkts = marketplaces()
    if len(mkts) > 1 and not os.environ.get("BOOTSTRAP_MARKETPLACE"):
        sys.stderr.write(
            "bootstrap profile: more than one marketplace has a bootstrap data dir "
            "(%s).\nSet BOOTSTRAP_MARKETPLACE=<name> to choose one.\n" % ", ".join(mkts))
        return None
    marketplace = mkts[0]
    data_dir = plugin_data_dir(marketplace)
    plugin_root = find_plugin_root(marketplace, args.plugin_root)
    project_dir = Path(args.project_dir) if getattr(args, "project_dir", None) else Path.cwd()
    return data_dir, plugin_root, project_dir


def _profile_state_json(state):
    mode = "switch" if state.selected else "first_run"
    return {
        "status": state.status,
        "selected": state.selected,
        "source": state.source,
        "chain": list(state.chain),
        "available": [
            {"name": info.name, "description": info.description, "extends": list(info.extends)}
            for info in state.available
        ],
        "warnings": list(state.warnings),
        "errors": list(state.errors),
        "write_target": state.write_target,
        # Verbs this CLI really provides, so a project hook can stay silent on
        # an older bootstrap instead of calling a verb that is not there.
        "capabilities": _profile_capabilities(),
        # Overflow (>MAX_PROFILE_OPTIONS profiles): the question then names no
        # profile and offers only TYPED_CHOICE_LABEL, so the agent needs the
        # full listing to print beforehand and a flag telling it to expect the
        # typed-choice shape rather than one-option-per-profile. Both are
        # "" / False under no_profiles, same as `question` being null there.
        "profile_listing": bootstrap_profiles.render_profile_listing(state),
        "needs_typed_choice": bootstrap_profiles.needs_typed_choice(state),
        "question": bootstrap_profiles.build_question(state, mode),
    }


def _print_profile_status(state):
    print("status: %s" % state.status)
    if state.status == "no_profiles":
        print("no profiles are declared in any layered bootstrap.json")
        return
    if state.selected:
        print("selected: %s (from %s)" % (state.selected, state.source or "?"))
    else:
        print("selected: none chosen yet")
    if state.chain:
        print("applied chain: %s" % " -> ".join(state.chain))
    # Rendered through the same helper the agent-facing prompt directive
    # embeds (bootstrap_profiles.render_profile_listing), so this terminal
    # output and that prompt cannot drift into two spellings of the same
    # list. The 2-space indent is added here only for terminal readability --
    # the helper itself returns unindented lines for embedding as-is.
    listing = bootstrap_profiles.render_profile_listing(state)
    if listing:
        print("available profiles:")
        for line in listing.split("\n"):
            print("  %s" % line)
    else:
        print("available profiles: (none declared)")
    for warning in state.warnings:
        print("warning: %s" % warning)
    for error in state.errors:
        print("error: %s" % error)
    print("write target: %s" % state.write_target)


def cmd_profile(args) -> int:
    command = getattr(args, "profile_command", None)
    if command == "set":
        return cmd_profile_set(args)
    if command == "clear":
        if getattr(args, "all", False):
            return cmd_profile_clear_all(args)
        return cmd_profile_clear(args)
    if command == "choices":
        return cmd_profile_choices(args)
    if command == "apply":
        return cmd_profile_apply(args)
    # Bare `profile` and `profile status` are the same cheap read.
    return cmd_profile_status(args)


def cmd_profile_status(args) -> int:
    resolved = _profile_context(args)
    if resolved is None:
        return 2
    _data_dir, _plugin_root, project_dir = resolved
    try:
        _manifest, _parse_errors, state = _load_profile_state(project_dir)
    except ProfileEngineMissing as exc:
        sys.stderr.write("%s\n" % exc)
        return 1

    if args.json:
        print(json.dumps(_profile_state_json(state), indent=2, sort_keys=True))
        return 0

    _print_profile_status(state)
    return 0


_REMOVE_KEY = object()


def _resolve_selection(project_dir, selection=None, kind="project_local"):
    """`(effective_manifest, ProfileState)` for the layers on disk, nothing written.

    With `selection` the `profile` key of the `kind` layer (`project_local` or
    `user_local`) is replaced by it in memory, adding the layer when the file
    does not exist; `selection=None` resolves what is selected now, and
    `selection=_REMOVE_KEY` deletes the `profile` key (plain `clear`). A layer
    that could not be parsed stays unparsed, so its state reads `invalid`.
    """
    layers, _problems = _read_layers(project_dir)
    if selection is not None:
        by_kind = {k: (path, k, data) for path, k, data in layers}
        if kind in by_kind:
            path, _k, data = by_kind[kind]
            if isinstance(data, dict):
                new_data = {k: v for k, v in data.items() if k != "profile"}
                if selection is not _REMOVE_KEY:
                    new_data["profile"] = selection
                by_kind[kind] = (path, kind, new_data)
        elif selection is _REMOVE_KEY:
            pass
        else:
            path = (_project_local_profile_path(project_dir)
                    if kind == "project_local" else _user_local_profile_path())
            by_kind[kind] = (path, kind, {"profile": selection})
        layers = [by_kind[k] for k in bootstrap_profiles.LAYER_KINDS if k in by_kind]
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return bootstrap_profiles.resolve_layers(
        layers, project_dir=str(project_dir), home=home)


def _switch_edit(project_dir, new_selection, kind):
    """The uninstall entries moving to `new_selection` writes and drops.

    `new_selection` is a profile name, `none`, `unset` or `_REMOVE_KEY` (the
    `profile` key is deleted); `kind` is the layer
    that selection is written to. Plugins the old profile required or
    recommended and the new effective manifest does not want installed get an
    `uninstall: true` entry; entries for plugins the new profile requires or
    recommends are dropped (see `profiles.plan_switch_uninstalls`).
    """
    old_effective, old_state = _resolve_selection(project_dir)
    new_effective, new_state = _resolve_selection(project_dir, new_selection, kind)
    return bootstrap_profiles.plan_switch_uninstalls(
        old_state, old_effective, new_state, new_effective)


def _print_uninstall_change(change, path, pass_runs=True):
    """Report the `uninstall: true` entries a profile write added or removed."""
    if not change:
        return
    if change.written:
        print("uninstall entries written to %s: %s"
              % (path, ", ".join(change.written)))
        print("  %s uninstalls them at local scope for this project"
              % ("the converging pass" if pass_runs
                 else "the next bootstrap pass (none runs now)"))
    if change.removed:
        print("uninstall entries removed from %s: %s"
              % (path, ", ".join(change.removed)))


def cmd_profile_set(args) -> int:
    resolved = _profile_context(args)
    if resolved is None:
        return 2
    data_dir, plugin_root, project_dir = resolved

    # Lock check FIRST, before any read used to validate or any write: a pass
    # holding the lock may be about to rewrite the very local file this
    # command would write to (F11), so nothing is written while one is live.
    info = holder(data_dir)
    if info is not None:
        sys.stderr.write(
            "bootstrap profile set: a bootstrap pass is running (pid %s); "
            "nothing was written. Retry after it finishes.\n" % info.get("pid"))
        return 2

    try:
        _manifest, _parse_errors, state = _load_profile_state(project_dir)
    except ProfileEngineMissing as exc:
        sys.stderr.write("bootstrap profile set: %s\n" % exc)
        return 1

    name = args.name
    if name != bootstrap_profiles.NONE_SELECTION:
        declared = {p.name for p in state.available}
        if state.status == "invalid" or name not in declared:
            sys.stderr.write(
                "bootstrap profile set: '%s' is not a declared profile "
                "(available: %s).\n" % (name, ", ".join(sorted(declared)) or "none"))
            return 1

    if args.user:
        target_path = _user_local_profile_path()
    elif args.project:
        target_path = _project_local_profile_path(project_dir)
    else:
        target_path = state.write_target

    project_local = _project_local_profile_path(project_dir)
    in_project = target_path == project_local
    edit = _switch_edit(
        project_dir, name, "project_local" if in_project else "user_local")
    try:
        if in_project:
            change = bootstrap_profiles.write_selection(
                target_path, name, uninstall_edit=edit)
        else:
            # The entries live in the project's own local file; the selection
            # goes to the user-level one. Entries first: until the selection
            # lands the old profile still wants them, so they only warn.
            change = bootstrap_profiles.write_uninstall_entries(project_local, edit)
            bootstrap_profiles.write_selection(target_path, name)
    except bootstrap_profiles.ProfileWriteError as exc:
        sys.stderr.write("bootstrap profile set: %s\n" % exc)
        return 1

    if in_project or change:
        _exclude_from_vcs(project_dir, "set")

    print("profile selection written to %s" % target_path)
    _print_uninstall_change(change, project_local)

    if not plugin_root:
        sys.stderr.write(
            "bootstrap profile set: selection written, but no bootstrap plugin tree "
            "was found to converge it; run 'bootstrap run' manually.\n")
        return 1

    # The same pass `bootstrap run` launches, for an EXPLICIT project_dir, not
    # Path.cwd() -- cmd_run's converge always targets the working directory
    # (F14), which is wrong here when --project-dir named a different project
    # than the shell is sitting in.
    return _launch_pass(plugin_root, data_dir, project_dir)


def cmd_profile_clear(args) -> int:
    resolved = _profile_context(args)
    if resolved is None:
        return 2
    data_dir, _plugin_root, project_dir = resolved

    info = holder(data_dir)
    if info is not None:
        sys.stderr.write(
            "bootstrap profile clear: a bootstrap pass is running (pid %s); "
            "nothing was written. Retry after it finishes.\n" % info.get("pid"))
        return 2

    if args.user:
        target_path = _user_local_profile_path()
    elif args.project:
        target_path = _project_local_profile_path(project_dir)
    else:
        try:
            _manifest, _parse_errors, state = _load_profile_state(project_dir)
        except ProfileEngineMissing as exc:
            sys.stderr.write("bootstrap profile clear: %s\n" % exc)
            return 1
        target_path = state.write_target

    project_local = _project_local_profile_path(project_dir)
    in_project = target_path == project_local
    edit = _switch_edit(
        project_dir, _REMOVE_KEY, "project_local" if in_project else "user_local")
    try:
        if in_project:
            change = bootstrap_profiles.write_selection(
                target_path, None, uninstall_edit=edit)
        else:
            change = bootstrap_profiles.write_uninstall_entries(project_local, edit)
            bootstrap_profiles.write_selection(target_path, None)
    except bootstrap_profiles.ProfileWriteError as exc:
        sys.stderr.write("bootstrap profile clear: %s\n" % exc)
        return 1

    if change and not in_project:
        _exclude_from_vcs(project_dir, "clear")
    print("profile selection removed from %s" % target_path)
    _print_uninstall_change(change, project_local, pass_runs=False)
    print("bootstrap asks again on the next bootstrap pass (a skipped cooldown "
          "may defer that to a later session).")
    return 0


# --------------------------------------------------------------------------
# profile choices / apply / clear --all  (the contract a project's profile
# skill and SessionStart hook call; see skills/bootstrap/references/bootstrap-cli.md)
#
# Exit codes: 0 ok, 1 write or pass failure, 2 a pass is running (nothing
# written) or the marketplace is ambiguous, 3 validation refusal.
# --------------------------------------------------------------------------

EXIT_REFUSED = 3

#: Capability names, in the order they are reported, and the library symbols
#: each one needs. `profile status --json` lists the ones this install has.
_CAPABILITY_NEEDS = (
    ("choices_for", ("bootstrap_lib.plugin_tiers", "resolve_plugin_tiers"),
     ("bootstrap_lib.marketplace_lifecycle", "plugin_installs")),
    ("apply", ("bootstrap_lib.profiles", "write_selection_with_answers"),
     ("bootstrap_lib.proc_lock", "engine_lock")),
    ("clear_all", ("bootstrap_lib.profiles", "clear_selection"),
     ("bootstrap_lib.proc_lock", "engine_lock")),
    ("unset", ("bootstrap_lib.profiles", "UNSET_SELECTION"),
     ("bootstrap_lib.profiles", "clear_selection")),
)


def _profile_capabilities() -> list:
    """The profile verbs this install provides, probed, never assumed.

    Import only: no registry, settings or network access, so `profile status`
    stays the cheap read a hook can run at every session start.
    """
    import importlib
    found = []
    for name, *needs in _CAPABILITY_NEEDS:
        try:
            ok = all(hasattr(importlib.import_module(module), symbol)
                     for module, symbol in needs)
        except ImportError:
            ok = False
        if ok:
            found.append(name)
    return found


class _Refusal(Exception):
    """A request the CLI will not act on (exit 3). `reason` is a stable code."""

    def __init__(self, reason, message, refs=()):
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.refs = list(refs)


def _report_refusal(verb, refusal) -> int:
    """Message on stderr, one JSON object on stdout for the calling skill."""
    sys.stderr.write("bootstrap profile %s: %s\n" % (verb, refusal.message))
    print(json.dumps({"refused": refusal.reason, "message": refusal.message,
                      "refs": refusal.refs}, indent=2, sort_keys=True))
    return EXIT_REFUSED


def _engine_lock(data_dir):
    """proc_lock.engine_lock, importable from an installed plugin tree."""
    from bootstrap_lib.proc_lock import engine_lock
    return engine_lock(data_dir)


def _read_layer(path, problems):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        problems.append("%s: %s" % (path, exc))
        return None
    if not isinstance(data, dict):
        problems.append("%s: manifest is not a JSON object" % path)
        return None
    return data


def _read_layers(project_dir):
    """The four layered manifests as `(path, kind, data)`, lowest priority first.

    The same files, kinds and order as `engine._load_layered_manifests_ex`
    without its deprecated legacy layer. A candidate profile has to be applied
    to these layers BEFORE anything is written, and the engine's loader only
    resolves what is already on disk; a test pins the two readers to the same
    answer for the current selection.
    """
    home = os.environ.get("HOME") or os.path.expanduser("~")
    user_dir = os.path.join(home, ".claude")
    project_claude = os.path.join(str(project_dir), ".claude")
    specs = (
        (os.path.join(user_dir, "bootstrap.json"), "user"),
        (os.path.join(user_dir, "bootstrap.local.json"), "user_local"),
        (os.path.join(project_claude, "bootstrap.json"), "project"),
        (os.path.join(project_claude, "bootstrap.local.json"), "project_local"),
    )
    layers, problems = [], []
    for path, kind in specs:
        if os.path.isfile(path):
            layers.append((path, kind, _read_layer(path, problems)))
    return layers, problems


def _candidate(project_dir, name):
    """Apply profile `name` to the current layers without writing anything.

    Returns `(effective_manifest, ProfileState)` with `status == "selected"`.
    Raises :class:`_Refusal` for a reserved or undeclared name, an unreadable
    layer, or an invalid declaration.
    """
    if (not isinstance(name, str)
            or not bootstrap_profiles.PROFILE_NAME_RE.match(name)
            or name in (bootstrap_profiles.NONE_SELECTION,
                        bootstrap_profiles.UNSET_SELECTION)):
        raise _Refusal("not_a_profile",
                       "'%s' is not a selectable profile name" % (name,))
    layers, problems = _read_layers(project_dir)
    if problems:
        raise _Refusal("unreadable_layer",
                       "cannot read the layered manifests: " + "; ".join(problems))
    candidate_layers, replaced = [], False
    for path, kind, data in layers:
        if kind == "project_local":
            # The candidate selection replaces whatever is selected now.
            data = dict(data)
            data["profile"] = name
            replaced = True
        candidate_layers.append((path, kind, data))
    if not replaced:
        candidate_layers.append(
            (_project_local_profile_path(project_dir), "project_local",
             {"profile": name}))
    home = os.environ.get("HOME") or os.path.expanduser("~")
    effective, state = bootstrap_profiles.resolve_layers(
        candidate_layers, project_dir=str(project_dir), home=home)
    declared = sorted(info.name for info in state.available)
    if state.status == "invalid":
        raise _Refusal("invalid_declaration",
                       "the profile declarations are invalid: "
                       + "; ".join(state.errors or ("unreadable local layer",)))
    if state.status != "selected":
        raise _Refusal("unknown_profile",
                       "'%s' is not a declared profile (available: %s)"
                       % (name, ", ".join(declared) or "none"))
    return effective, state


def _tier_modules():
    """`(plugin_tiers, marketplace_lifecycle)`, or ProfileEngineMissing."""
    try:
        from bootstrap_lib import marketplace_lifecycle, plugin_tiers
        marketplace_lifecycle.plugin_installs
    except (ImportError, AttributeError) as exc:
        raise ProfileEngineMissing(
            "bootstrap profile choices/apply need bootstrap_lib.plugin_tiers and "
            "marketplace_lifecycle.plugin_installs; the installed bootstrap "
            "plugin predates them -- update it and retry.") from exc
    return plugin_tiers, marketplace_lifecycle


def _inventory(entries, project_dir):
    """Installed inventory for every questionable tiered entry, as plain dicts.

    One record per applicable install (dormant ones included, flagged
    `installed: False`), which is the shape `resolve_plugin_tiers` takes.
    """
    _tiers, lifecycle = _tier_modules()
    inventory, seen = [], set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        ref = entry.get("ref")
        if (entry.get("tier") not in bootstrap_profiles.QUESTIONED_TIERS
                or not isinstance(ref, str) or ref in seen):
            continue
        seen.add(ref)
        try:
            installs = lifecycle.plugin_installs(
                ref.strip(), str(project_dir), include_dormant=True)
        except lifecycle.InventoryError as exc:
            raise ProfileInventoryError(str(exc)) from exc
        for install in installs:
            inventory.append({
                "ref": ref.strip(), "scope": install.scope,
                "project_path": install.project_path or None,
                "installed": not install.dormant,
            })
    return inventory


def _resolve_candidate(project_dir, name):
    """`(ProfileState, TierResolution, entries)` for `name`, nothing written.

    No answers are passed: the questions are the ones a fresh run of the
    profile skill would ask. Raises :class:`_Refusal`, ProfileEngineMissing,
    or the lifecycle module's InventoryError for an unreadable registry.
    """
    effective, state = _candidate(project_dir, name)
    tiers, _lifecycle = _tier_modules()
    entries = effective.get("plugins") or []
    try:
        resolution = tiers.resolve_plugin_tiers(
            entries, {}, _inventory(entries, project_dir))
    except tiers.PluginTierError as exc:
        raise _Refusal("invalid_tier_data", str(exc))
    return state, resolution, entries


def _question_json(question) -> dict:
    return {
        "ref": question.ref,
        "tier": question.tier,
        "why_lines": [{"kind": kind, "text": text}
                      for kind, text in question.why_lines],
        "why_install": question.why_install,
        "why_skip": question.why_skip,
        "scopes": list(question.scopes),
        "needs_user_scope_confirm": question.needs_user_scope_confirm,
    }


def cmd_profile_choices(args) -> int:
    """`profile choices --for NAME [--json]`: the questions the skill would ask.

    Read-only: nothing is written and no pass runs. Exit 0 with the questions
    (possibly none), 3 for a name that cannot be selected, 1 when the installed
    bootstrap is too old or the registry cannot be read, 2 for an ambiguous
    marketplace.
    """
    resolved = _profile_context(args)
    if resolved is None:
        return 2
    _data_dir, _plugin_root, project_dir = resolved
    try:
        state, resolution, _entries = _resolve_candidate(project_dir, args.for_profile)
    except _Refusal as refusal:
        return _report_refusal("choices", refusal)
    except (ProfileEngineMissing, ProfileInventoryError) as exc:
        sys.stderr.write("bootstrap profile choices: %s\n" % exc)
        return 1

    questions = [_question_json(q) for q in resolution.questions]
    if args.json:
        print(json.dumps({
            "profile": args.for_profile,
            "chain": list(state.chain),
            "warnings": list(state.warnings),
            "questions": questions,
        }, indent=2, sort_keys=True))
        return 0

    print("profile: %s (applies: %s)" % (args.for_profile, " -> ".join(state.chain)))
    for warning in state.warnings:
        print("warning: %s" % warning)
    if not questions:
        print("no questions: nothing to install or uninstall is optional")
    for question in questions:
        print("[%s] %s" % (question["tier"], question["ref"]))
        for line in question["why_lines"]:
            print("  %s: %s" % (line["kind"], line["text"]))
        if question["scopes"]:
            print("  installed at: %s" % ", ".join(question["scopes"]))
        if question["needs_user_scope_confirm"]:
            print("  removing it touches a user-scope install: needs the "
                  "user-scope double-check")
    return 0


def _load_answers(value):
    """The `--answers` argument: a JSON object, or the path of a file holding one."""
    if value is None:
        return {}
    text = value.strip()
    if not text.startswith("{"):
        try:
            with open(value, "r", encoding="utf-8") as handle:
                text = handle.read()
        except OSError as exc:
            raise _Refusal("unreadable_answers",
                           "--answers is neither a JSON object nor a readable "
                           "file: %s" % exc)
    try:
        answers = json.loads(text)
    except ValueError as exc:
        raise _Refusal("malformed_answers", "--answers is not valid JSON: %s" % exc)
    if not isinstance(answers, dict):
        raise _Refusal("malformed_answers",
                       "--answers must be a JSON object of plugin refs")
    return answers


def _check_answers(answers, entries, resolution):
    """Refuse an answer the candidate profile does not ask, or a user-scope
    removal the user has not double-checked. Raises :class:`_Refusal`."""
    tiers = {}
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("ref"), str):
            tiers[entry["ref"].strip()] = entry.get("tier")
    questions = {q.ref: q for q in resolution.questions}
    needs_confirm = []
    for ref, value in answers.items():
        key = ref.strip() if isinstance(ref, str) else ref
        if tiers.get(key) not in bootstrap_profiles.QUESTIONED_TIERS:
            raise _Refusal(
                "unknown_answer_ref",
                "'%s' is not a recommended or not-recommended plugin of this "
                "profile" % (ref,), [ref])
        if not isinstance(value, dict) or not isinstance(value.get("want"), bool):
            raise _Refusal("malformed_answer",
                           "answer for '%s' must be an object with a boolean "
                           "'want'" % (ref,), [ref])
        scope = value.get("scope")
        if scope is not None and scope != bootstrap_profiles.ANSWER_SCOPE_USER:
            raise _Refusal("malformed_answer",
                           "answer for '%s': 'scope' must be 'user' when present"
                           % (ref,), [ref])
        if scope is not None and value["want"]:
            raise _Refusal("malformed_answer",
                           "answer for '%s': 'scope' only applies to a plugin "
                           "the user does not want" % (ref,), [ref])
        question = questions.get(key)
        if (value["want"] is False and scope is None and question is not None
                and question.needs_user_scope_confirm):
            needs_confirm.append(key)
    if needs_confirm:
        raise _Refusal(
            "user_scope_confirmation_required",
            "removing %s touches a user-scope install; ask the user to confirm "
            "and answer with scope 'user', or keep the plugin"
            % ", ".join(needs_confirm), needs_confirm)


def cmd_profile_apply(args) -> int:
    """`profile apply --profile NAME --answers JSON|FILE`: select and record.

    Takes the engine lock (non-blocking), re-reads and re-validates under it,
    writes the profile and its answers in ONE replace of the project-local
    file, releases the lock, then launches the convergence pass `profile set`
    launches. Exit 2 with nothing written when a pass holds the lock, 3 for a
    refusal (a user-scope removal needs `"scope": "user"` on its answer), 1 for
    a write or pass failure.
    """
    resolved = _profile_context(args)
    if resolved is None:
        return 2
    data_dir, plugin_root, project_dir = resolved
    try:
        answers = _load_answers(args.answers)
    except _Refusal as refusal:
        return _report_refusal("apply", refusal)

    target = _project_local_profile_path(project_dir)
    try:
        with _engine_lock(data_dir) as acquired:
            if not acquired:
                info = holder(data_dir) or {}
                sys.stderr.write(
                    "bootstrap profile apply: a bootstrap pass is running (pid "
                    "%s); nothing was written. Retry after it finishes.\n"
                    % info.get("pid"))
                return 2
            # Everything the write depends on is read HERE, under the lock: a
            # writer that changed a layer or the registry since the caller
            # last looked is seen, and nothing it wrote is lost.
            _state, resolution, entries = _resolve_candidate(
                project_dir, args.profile)
            _check_answers(answers, entries, resolution)
            edit = _switch_edit(project_dir, args.profile, "project_local")
            change = bootstrap_profiles.write_selection_with_answers(
                target, args.profile, answers, uninstall_edit=edit)
    except _Refusal as refusal:
        return _report_refusal("apply", refusal)
    except (ProfileEngineMissing, ProfileInventoryError,
            bootstrap_profiles.ProfileWriteError) as exc:
        sys.stderr.write("bootstrap profile apply: %s\n" % exc)
        return 1

    _exclude_from_vcs(project_dir, "apply")
    print("profile '%s' and %d plugin answer(s) written to %s"
          % (args.profile, len(answers), target))
    _print_uninstall_change(change, target)
    if not plugin_root:
        sys.stderr.write(
            "bootstrap profile apply: selection written, but no bootstrap plugin "
            "tree was found to converge it; run 'bootstrap run' manually.\n")
        return 1
    return _launch_pass(plugin_root, data_dir, project_dir)


def _exclude_from_vcs(project_dir, verb):
    try:
        detail = bootstrap_profiles.ensure_vcs_excluded(project_dir)
    except bootstrap_profiles.ProfileWriteError as exc:
        sys.stderr.write("bootstrap profile %s: warning: %s\n" % (verb, exc))
    else:
        if detail:
            print("git: %s" % detail)


def cmd_profile_clear_all(args) -> int:
    """`profile clear --all`: profile -> "unset", answers removed, no pass.

    Writes the project-local file under the engine lock. "unset" there masks a
    `profile` left in the user-level bootstrap.local.json, which is reported
    because that selection still applies to other projects.
    """
    resolved = _profile_context(args)
    if resolved is None:
        return 2
    data_dir, _plugin_root, project_dir = resolved
    target = _project_local_profile_path(project_dir)
    try:
        with _engine_lock(data_dir) as acquired:
            if not acquired:
                info = holder(data_dir) or {}
                sys.stderr.write(
                    "bootstrap profile clear: a bootstrap pass is running (pid "
                    "%s); nothing was written. Retry after it finishes.\n"
                    % info.get("pid"))
                return 2
            edit = _switch_edit(
                project_dir, bootstrap_profiles.UNSET_SELECTION, "project_local")
            change = bootstrap_profiles.clear_selection(
                target, uninstall_edit=edit)
    except bootstrap_profiles.ProfileWriteError as exc:
        sys.stderr.write("bootstrap profile clear: %s\n" % exc)
        return 1

    _exclude_from_vcs(project_dir, "clear")
    print("profile selection and plugin answers cleared in %s" % target)
    _print_uninstall_change(change, target, pass_runs=False)
    _warn_user_level_profile()
    return 0


def _warn_user_level_profile():
    path = _user_local_profile_path()
    problems = []
    data = _read_layer(path, problems) if os.path.isfile(path) else None
    if problems:
        sys.stderr.write("bootstrap profile clear: warning: %s\n" % problems[0])
        return
    if data and data.get("profile") not in (None, bootstrap_profiles.UNSET_SELECTION):
        sys.stderr.write(
            "bootstrap profile clear: warning: %s selects profile '%s'. It is "
            "masked in this project by 'unset' but still applies to your other "
            "projects.\n" % (path, data["profile"]))


# --------------------------------------------------------------------------
# install-hook
# --------------------------------------------------------------------------

def cmd_install_hook(args) -> int:
    """Write the ensure-bootstrap hook into the project at the working directory.

    The shim's --plugin-root is the highest installed bootstrap, so its version
    is the administrator's current one; a direct run falls back to this file's
    own plugin tree.
    """
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location(
        "install_bootstrap_hook", os.path.join(here, "install_bootstrap_hook.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.main(args.plugin_root or os.path.dirname(here))


# --------------------------------------------------------------------------

def _harden_stdio() -> None:
    """Make stdout/stderr unable to raise UnicodeEncodeError.

    A Windows console on cp1252 cannot encode the check marks the event
    stream prints; keep the stream's own encoding (a legacy console would show
    mojibake for utf-8) but replace what it cannot encode.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


def main(argv=None) -> int:
    _harden_stdio()
    parser = argparse.ArgumentParser(
        prog="bootstrap",
        description="Inspect lifecycle passes, run a full pass now, or reset cooldowns.")
    parser.add_argument("--plugin-root", default="",
                        help=argparse.SUPPRESS)  # supplied by the shim
    parser.add_argument("--json", action="store_true",
                        help="machine-readable status")
    sub = parser.add_subparsers(dest="command")
    run_parser = sub.add_parser(
        "run",
        help="run the full bootstrap pass the session hooks run "
             "(marketplace refresh, plugin updates, plugin and "
             "user/project manifests) for the working directory, "
             "ignoring the cooldown; refuse while another pass is "
             "running")
    # Declared on `run` only (never on `parser`), so the shared-dest discard
    # trap below does not apply; every other token still passes through.
    run_parser.add_argument(
        "--project-only", dest="project_only", action="store_true",
        help="apply only <cwd>/.claude/bootstrap.json and bootstrap.local.json "
             "and the project venv; skip user layers, marketplace refresh, "
             "plugin updates and plugin manifests")
    # add_help=False so `bootstrap reset --help` reaches the lever this verb
    # delegates to and prints ITS flags, rather than argparse printing a
    # subcommand help that lists none of them.
    sub.add_parser("reset", add_help=False,
                   help="clear the cooldown so the next session start runs a "
                        "real pass; trailing flags (e.g. --all, --status) "
                        "pass through to bootstrap-reset-cooldown")

    # parse_known_args, and NO positional to collect the pass-through flags.
    # Neither nargs="*" nor argparse.REMAINDER works for them: a plain list
    # rejects any token starting with a dash, and REMAINDER as a subparser's
    # FIRST positional does not capture a LEADING option-like token either
    # (CPython bpo-17050), so `bootstrap run --verbose` -- the spelling the
    # help text advertises -- died with "unrecognized arguments: --verbose".
    sub.add_parser("install-hook",
                   help="write the ensure-bootstrap SessionStart hook into the "
                        "project in the working directory, with this "
                        "bootstrap's version as the minimum")

    codex_hook_parser = sub.add_parser(
        "codex-hook",
        help="run a full synchronous pass and emit Codex SessionStart JSON")
    codex_hook_parser.add_argument(
        "--project-dir", default=None,
        help="project directory (default: the working directory)")

    # --engine is declared ONLY here, never on `parser` above -- the
    # discard-before-the-subcommand trap (plugins/CLAUDE.md, "A flag on both
    # a parser and its subparser is discarded") applies only to a dest shared
    # by both, which this is not.
    python_parser = sub.add_parser(
        "python",
        help="print the project's Python interpreter for the working "
             "directory; with --engine, print this lever's own interpreter "
             "instead")
    python_parser.add_argument("--engine", action="store_true",
                               help="print this lever's own interpreter "
                                    "instead of the project default")

    profile_parser = sub.add_parser(
        "profile",
        help="show the bootstrap profile selection, or change it with "
             "'set <name|none>' / 'clear' / 'choices' / 'apply'")
    # SUPPRESS here too: `--json` is declared on BOTH this parser and the root
    # `parser` above (for the unrelated bare `bootstrap --json` status
    # probe), so `bootstrap --json profile ...` has the identical
    # before-the-subcommand discard bug `--project-dir` had. A plain
    # `default=False` would silently turn a preceding `--json` back off.
    profile_parser.add_argument("--json", action="store_true",
                                 default=argparse.SUPPRESS,
                                 help="machine-readable status, plus the "
                                      "AskUserQuestion payload for a switch")
    profile_parser.add_argument("--project-dir", default=None,
                                 help="project directory (default: the "
                                      "working directory)")
    # `default=argparse.SUPPRESS` on every subparser copy below, not
    # `default=None`: argparse parses a subparser into the SAME namespace but
    # then applies the subparser's OWN defaults, so a subparser-level
    # `default=None` unconditionally overwrites whatever the parent parser
    # (this parser, or `parser` above) already parsed for the same dest --
    # silently discarding `--project-dir` (or `--json`) when given BEFORE the
    # subcommand instead of after it. SUPPRESS means "only touch this dest if
    # the flag is actually present here", which lets the value set by an
    # outer parser survive. See _profile_context's getattr(..., None) below,
    # which already tolerates the attribute being absent entirely.
    profile_sub = profile_parser.add_subparsers(dest="profile_command")

    set_parser = profile_sub.add_parser(
        "set", help="select a profile (or 'none' for the base manifest)")
    set_parser.add_argument("name", help="a declared profile name, or 'none'")
    set_target = set_parser.add_mutually_exclusive_group()
    set_target.add_argument("--user", action="store_true",
                             help="write to ~/.claude/bootstrap.local.json")
    set_target.add_argument("--project", action="store_true",
                             help="write to <project>/.claude/bootstrap.local.json")
    set_parser.add_argument("--project-dir", default=argparse.SUPPRESS,
                             help="project directory (default: the working "
                                  "directory)")

    status_parser = profile_sub.add_parser(
        "status", help="cheap read of the selection and the verbs this "
                       "bootstrap provides (the form a hook calls)")
    status_parser.add_argument("--json", action="store_true",
                               default=argparse.SUPPRESS,
                               help="machine-readable status, including "
                                    "'capabilities'")
    status_parser.add_argument("--project-dir", default=argparse.SUPPRESS,
                               help="project directory (default: the working "
                                    "directory)")

    choices_parser = profile_sub.add_parser(
        "choices", help="the questions selecting a profile would ask; read-only")
    choices_parser.add_argument("--for", dest="for_profile", required=True,
                                metavar="NAME", help="the candidate profile")
    choices_parser.add_argument("--json", action="store_true",
                                default=argparse.SUPPRESS,
                                help="machine-readable questions")
    choices_parser.add_argument("--project-dir", default=argparse.SUPPRESS,
                                help="project directory (default: the working "
                                     "directory)")

    apply_parser = profile_sub.add_parser(
        "apply", help="select a profile and record its plugin answers in one "
                      "locked write, then run a convergence pass")
    apply_parser.add_argument("--profile", required=True, metavar="NAME",
                              help="a declared profile name")
    apply_parser.add_argument("--answers", default=None, metavar="JSON|FILE",
                              help="a JSON object {ref: {\"want\": bool, "
                                   "\"scope\": \"user\" (optional)}} or the "
                                   "path of a file holding one")
    apply_parser.add_argument("--project-dir", default=argparse.SUPPRESS,
                              help="project directory (default: the working "
                                   "directory)")

    clear_parser = profile_sub.add_parser(
        "clear", help="remove the profile selection")
    clear_target = clear_parser.add_mutually_exclusive_group()
    clear_target.add_argument("--all", action="store_true",
                              help="set the project-local profile to 'unset' "
                                   "and remove its plugin answers, under the "
                                   "engine lock; no pass runs")
    clear_target.add_argument("--user", action="store_true",
                               help="clear from ~/.claude/bootstrap.local.json")
    clear_target.add_argument("--project", action="store_true",
                               help="clear from <project>/.claude/bootstrap.local.json")
    clear_parser.add_argument("--project-dir", default=argparse.SUPPRESS,
                               help="project directory (default: the working "
                                    "directory)")

    args, extra = parser.parse_known_args(argv)
    if args.command == "install-hook":
        if extra:
            parser.error("unrecognized arguments: %s" % " ".join(extra))
        return cmd_install_hook(args)
    if args.command == "codex-hook":
        if extra:
            parser.error("unrecognized arguments: %s" % " ".join(extra))
        return cmd_codex_hook(args)
    if args.command in ("run", "reset"):
        args.forward = extra
        return cmd_run(args) if args.command == "run" else cmd_reset(args)
    if args.command == "profile":
        if extra:
            parser.error("unrecognized arguments: %s" % " ".join(extra))
        return cmd_profile(args)
    if args.command == "python":
        if extra:
            parser.error("unrecognized arguments: %s" % " ".join(extra))
        return cmd_python(args)
    # Only `run` and `reset` forward anything, so an unknown flag anywhere
    # else is still an error rather than something silently swallowed.
    if extra:
        parser.error("unrecognized arguments: %s" % " ".join(extra))
    return cmd_status(args)


if __name__ == "__main__":
    sys.exit(main())
