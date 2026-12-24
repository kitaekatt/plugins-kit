#!/usr/bin/env python3
"""Run a Codex unit with a durable, content-addressed dispatch cache."""

from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import importlib
import json
import ntpath
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from typing import Any, Sequence

# Re-exec under awesome-kit's bootstrap-provisioned venv before importing
# llm_kit: a bare `python` / `uv run python` invocation builds a different
# environment that has no katsoft-llm-kit. No-op when already there. The guard
# is the vendored, stdlib-only bootstrap_guard next to this script. See
# plugins/CLAUDE.md.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bootstrap_guard import (  # noqa: E402
    EXIT_BOOTSTRAP_MISSING,
    _REEXEC_GUARD_ENV,
    reexec_under_plugin_venv,
    require_bootstrap,
)

reexec_under_plugin_venv("awesome-kit")

import orchestration_guidance

# Launching Codex is dispatch.py's entire job, so llm_kit.adapters.codex_command
# -- "the ONE sanctioned codex exec invocation" -- is a REQUIRED dependency, not
# an optional DEGRADE: there is no fallback command to hand-roll if it is
# unavailable (the hand-rolled fallback is exactly the bug this closes). It is
# part of the katsoft-llm-kit package in awesome-kit's own venv (pyproject.toml
# pins `katsoft-llm-kit>=2.0,<3`), imported directly with no bootstrap_lib in
# between. "Absent" and "too old" are diagnosed separately: the module first
# shipped in katsoft-llm-kit 1.3.0, so an llm_kit that imports without it is
# a 1.2 or older install, and running anything else would be a stale builder.
# The model a shipped entry names is a family (`sol`), resolved at dispatch by
# llm_kit.dispatch.model_resolution, first shipped in katsoft-llm-kit 2.0.0;
# an llm_kit without it is the same stale-venv case and is diagnosed apart.
LLM_KIT_REQUIREMENT = "katsoft-llm-kit>=2.0,<3"
CODEX_COMMAND_MODULE = "llm_kit.adapters.codex_command"
MODEL_RESOLUTION_MODULE = "llm_kit.dispatch.model_resolution"
try:
    import llm_kit.adapters.codex_command as codex_lib  # noqa: E402
except ImportError as exc:
    # Print the real exception before the canonical message: an ImportError
    # here is usually an unprovisioned venv, but it can also be a symptom of
    # something else (e.g. a PermissionError surfacing as an ImportError for
    # an unrelated name), and the canonical text alone would hide that.
    print(
        f"[awesome-kit] underlying error: {type(exc).__name__}: {exc}",
        file=sys.stderr,
    )
    if getattr(exc, "name", None) == CODEX_COMMAND_MODULE:
        print(
            "[awesome-kit] the katsoft-llm-kit installed in this venv predates "
            f"{CODEX_COMMAND_MODULE} (first shipped in katsoft-llm-kit 1.3.0), "
            f"so codex dispatch cannot build its argv. Upgrade it to "
            f"'{LLM_KIT_REQUIREMENT}': update awesome-kit, run `bootstrap run`, "
            "and start a new session.",
            file=sys.stderr,
        )
        sys.exit(EXIT_BOOTSTRAP_MISSING)
    require_bootstrap(
        "awesome-kit", feature="codex dispatch", missing="llm_kit", force=True
    )
    raise  # pragma: no cover - require_bootstrap always exits the process


# `--model` is a model-declaration id (orchestrate's routing rows name ids,
# not provider model values), resolved to its `harness: codex` registry entry
# through llm-kit (`llm_kit.registry.models.discover_model_entries`). There is
# no default model: the row's chosen entry is always passed. Posture: REFUSE --
# without llm-kit there is no registry to resolve an id against, and a dispatch
# on a guessed model value would be read as the entry the routing chose. No
# legacy library is consulted in its place. llm-kit is the `katsoft-llm-kit`
# package in awesome-kit's own venv (pyproject.toml pins the release range), so
# only absence is diagnosed.
EXIT_REFUSED = 3
DEFAULT_EFFORT = "high"
DEFAULT_SANDBOX = "workspace-write"
DEFAULT_GLOBAL_CACHE = (
    Path.home() / ".claude" / "plugins" / "data" / "plugins-kit" / "awesome-kit" / "agent-cache"
)
LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
ENTRY_RE = re.compile(r"^\d{8}-\d{6}-[A-Za-z0-9][A-Za-z0-9._-]*$")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="list cached dispatch entries")
    parser.add_argument("--label", help="short slug used in the entry directory name")
    parser.add_argument("--brief", type=Path, help="file containing the unit brief")
    parser.add_argument(
        "--model",
        metavar="ENTRY_ID",
        help="model registry entry id whose harness is codex (for example `sol`); required to dispatch",
    )
    parser.add_argument(
        "--effort",
        help=f"reasoning effort; default: the entry's own effort, else {DEFAULT_EFFORT}",
    )
    parser.add_argument(
        "--cwd",
        type=Path,
        help="absolute working directory for Codex; with --list, the cwd a dispatch used",
    )
    parser.add_argument("--add-dir", action="append", default=[], metavar="DIR")
    parser.add_argument("--sandbox", choices=("read-only", "workspace-write"), default=DEFAULT_SANDBOX)
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--ttl-days", type=float, default=7)
    parser.add_argument("--no-cache", action="store_true", help="force a new Codex run")
    parser.add_argument(
        "--no-commit", action="store_true",
        help="the orchestrator commits: skip the git-dir checks; on Windows, also empty the config's writable_roots",
    )
    parser.add_argument("--print-only", action="store_true", help="show the run without launching Codex")
    return parser


def _absolute(path: Path) -> Path:
    # resolve() also restores existing components' on-disk case on Windows.
    # absolute() preserves caller casing, which can break writable roots.
    return path.expanduser().resolve()


def _cache_location(cwd: Path, requested: Path | None) -> tuple[Path, str]:
    if requested is not None:
        return _absolute(requested), "explicit"
    project_tmp = cwd / "tmp"
    if project_tmp.is_dir():
        return project_tmp / "agent-cache", "project tmp"
    # Resolved like --cache-dir: codex cannot open its -o file through a
    # symlinked ancestor (a relative ~/.claude symlink fails with ENOTDIR).
    return _absolute(DEFAULT_GLOBAL_CACHE), "global fallback"


def _ensure_cache(cache_dir: Path) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)


def _sweep(cache_dir: Path, ttl_days: float, excluded: Path | None = None) -> tuple[int, int]:
    cutoff = time.time() - (ttl_days * 86400)
    swept = 0
    skipped = 0
    for entry in cache_dir.iterdir():
        if entry == excluded:
            continue
        if (
            not entry.is_dir()
            or entry.is_symlink()
            or not ENTRY_RE.fullmatch(entry.name)
            or not (entry / "meta.json").is_file()
        ):
            skipped += 1
            continue
        try:
            is_old = entry.stat().st_mtime < cutoff
        except OSError:
            continue
        if is_old:
            try:
                shutil.rmtree(entry)
            except OSError as exc:
                print(f"dispatch cache: could not sweep {entry}: {exc}", file=sys.stderr)
            else:
                swept += 1
    return swept, skipped


def _entry_path(cache_dir: Path, label: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    candidate = cache_dir / f"{stamp}-{label}"
    suffix = 1
    while candidate.exists():
        candidate = cache_dir / f"{stamp}-{label}-{suffix}"
        suffix += 1
    return candidate


def _cache_key(
    model: str,
    effort: str,
    sandbox: str,
    cwd: Path,
    add_dirs: Sequence[Path],
    brief: bytes,
    no_commit: bool = False,
    auto_compact_token_limit: int | None = None,
    auto_compact_scope: str | None = None,
) -> str:
    components = [
        model.encode("utf-8"),
        effort.encode("utf-8"),
        sandbox.encode("utf-8"),
        str(no_commit).encode("ascii"),
        repr(auto_compact_token_limit).encode("ascii"),
        (auto_compact_scope or "").encode("utf-8"),
        str(cwd).encode("utf-8"),
        *[str(path).encode("utf-8") for path in sorted(add_dirs)],
        brief,
    ]
    material = b"\0".join(components)
    return hashlib.sha256(material).hexdigest()


def _cache_hit(
    cache_dir: Path, key: str, cwd: Path, add_dirs: Sequence[Path]
) -> tuple[Path, Path, dict[str, Any]] | None:
    for entry in sorted(cache_dir.iterdir(), reverse=True):
        if not entry.is_dir() or entry.is_symlink():
            continue
        try:
            meta = json.loads((entry / "meta.json").read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                continue
            result = entry / "result.md"
            # A codex dispatch can fail silently at exit 0, so the exit code is
            # recorded for --list but never consulted here: a hit is judged by the
            # -o file alone, and the caller reads result.md exactly as it would a
            # fresh dispatch (--no-cache forces a re-run).
            if (
                meta.get("key") == key
                and meta.get("cwd") == str(cwd)
                and meta.get("add_dirs") == [str(path) for path in sorted(add_dirs)]
                and result.stat().st_size > 0
            ):
                return entry, result, meta
        except (AttributeError, OSError, TypeError, ValueError):
            continue
    return None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_meta(path: Path, meta: dict[str, Any]) -> None:
    path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _argv(
    *,
    model: str,
    effort: str,
    sandbox: str,
    cwd: Path,
    add_dirs: Sequence[Path],
    result: Path,
    no_commit: bool = False,
    auto_compact_token_limit: int | None = None,
    auto_compact_scope: str | None = None,
) -> list[str]:
    """Build the codex argv through the shared builder -- see the module-level
    comment on why this is REQUIRED rather than a fallback-capable import."""
    extra_config = []
    if no_commit and os.name == "nt":
        # Large configured roots stall the Windows sandbox, and only a commit
        # needs them there. -C and each --add-dir stay writable.
        extra_config.append("sandbox_workspace_write.writable_roots=[]")
    if auto_compact_token_limit is not None:
        extra_config.extend(
            (
                f"model_auto_compact_token_limit={auto_compact_token_limit}",
                f'model_auto_compact_token_limit_scope="{auto_compact_scope}"',
            )
        )
    return codex_lib.build_codex_exec_argv(
        root=cwd,
        model=model,
        effort=effort,
        output_file=result,
        add_dirs=add_dirs,
        sandbox=sandbox,
        extra_config=extra_config,
    )


def _auto_compact_policy(config: dict[str, Any]) -> tuple[int | None, str | None]:
    """Read the merged Codex auto-compaction settings validated by the loader."""
    backend = next(
        (record for record in config.get("backends") or []
         if isinstance(record, dict) and record.get("id") == "codex"),
        {},
    )
    settings = backend.get("auto_compact")
    if not isinstance(settings, dict) or "token_limit" not in settings:
        raise ValueError(
            f"shipped defaults file ({orchestration_guidance.DEFAULTS_PATH}): "
            "merged backends[codex].auto_compact is missing token_limit"
        )
    token_limit = settings["token_limit"]
    if token_limit is None:
        return None, None
    if "scope" not in settings:
        raise ValueError(
            f"shipped defaults file ({orchestration_guidance.DEFAULTS_PATH}): "
            "merged backends[codex].auto_compact is missing scope"
        )
    return token_limit, settings["scope"]


# --- Sandbox preflight --------------------------------------------------------
#
# A unit whose sandbox cannot write where it must still runs to the end, exits
# 0 and narrates the denial, so the whole run is wasted. The preflight finds
# that out first, in seconds: it runs a probe in the same sandbox the unit
# would get and refuses the launch when a root the unit needs is not writable.
#
# The probe script reaches the sandbox as ONE `-c` argument that is a single
# line free of cmd.exe metacharacters: a base64 wrapper around `_PROBE_SOURCE`.
# A Windows npm or scoop codex is a `.cmd` launcher that CreateProcess runs
# through `cmd /c`, and cmd.exe ends the command line at the first line break
# and rewrites `%` and `!`, so the multi-line source arrived as an empty script
# (python printed nothing, exited 0, and the preflight refused every launch).
# Measured 2026-12-16, codex-cli 0.161.0-alpha.2, Windows 11. The base64
# alphabet has none of those characters. `_refuse_cmd_unsafe` fails the
# preflight loudly if an edit puts one back.
#
# `codex sandbox` is the probe host. Measured on codex-cli 0.172.0 (macOS):
# with `-c sandbox_mode="<mode>"` it applies the same policy as `codex exec -s
# <mode>` -- the process cwd is the workspace root, /tmp and $TMPDIR are
# writable, the config's sandbox_workspace_write.writable_roots apply, and a
# git worktree's gitdir stays read-only unless that exact directory is a
# writable root (a writable parent, such as the main checkout's .git, does not
# open it). A real `codex exec` unit reported the same result, path for path.
# It has no -s, no --add-dir, and its -C needs a permission profile, so: the
# mode is passed as `-c sandbox_mode`, the -C root is the probe's cwd, and each
# --add-dir is probed as the workspace root of its own run (`-c
# sandbox_workspace_write.writable_roots=[...]` would REPLACE the config's
# list, not extend it). Every -c pair of the launch argv is passed unchanged.
EXIT_PREFLIGHT = 4
PREFLIGHT_PREFIX = ".codex-preflight-"
_EXEC_VALUE_FLAGS = frozenset(("-s", "-c", "-C", "--add-dir", "-m", "-o", "--output-schema", "-i", "--color"))
_EXEC_BARE_FLAGS = frozenset(("--skip-git-repo-check", "--json", "--ignore-user-config", "-"))
_PROBE_SOURCE = r"""
import json, os, sys, tempfile
result = {}
for path in sys.argv[1:]:
    try:
        handle, name = tempfile.mkstemp(prefix=%r, dir=path)
        os.close(handle)
        os.unlink(name)
    except OSError as exc:
        result[path] = "%%s: %%s" %% (type(exc).__name__, exc.strerror or exc)
    else:
        result[path] = None
print(json.dumps(result))
""" % PREFLIGHT_PREFIX
_PROBE_ARGUMENT = "import base64;exec(base64.b64decode('%s'))" % (
    base64.b64encode(_PROBE_SOURCE.encode("ascii")).decode("ascii")
)
# What cmd.exe cannot carry through a .cmd launcher; the same set as
# llm_kit.adapters._cmd_shell.REFUSED_CHARACTERS (a private module, so not imported).
_CMD_UNSAFE_CHARACTERS = ("&", "|", "^", "<", ">", "%", "!", "\r", "\n")


# Bound, in seconds, on each preflight subprocess (`git rev-parse`, one `codex
# sandbox` probe). Without it a hung child hangs dispatch silently forever.
# Measured 2026-12-17 on Windows 11 (codex through codex.CMD, `_preflight` on a
# scratch directory, workspace-write): 0.17 to 0.26 s per run over three runs.
# 60 s is about 250 times that: room for a cold sandbox start or a busy
# machine, and a hang still becomes a refusal within a minute.
_PREFLIGHT_TIMEOUT_S = 60.0
# How long the killed process tree gets to release its pipes before dispatch
# gives up on reading them and says so.
_KILL_REAP_S = 10.0


class PreflightError(RuntimeError):
    """The preflight probe itself could not run or be read."""


@dataclass(frozen=True)
class Blocked:
    """A root the unit needs that its sandbox cannot write."""

    path: Path
    role: str
    reason: str


def _parse_exec_argv(run_argv: Sequence[str]) -> tuple[list[str], str, Path, list[Path], list[str]]:
    """Split a launch argv into (codex prefix, sandbox mode, -C root, add-dirs, -c pairs)."""
    exec_at = list(run_argv).index("exec")
    prefix = list(run_argv[:exec_at])
    sandbox: str | None = None
    root: Path | None = None
    add_dirs: list[Path] = []
    configs: list[str] = []
    rest = list(run_argv[exec_at + 1 :])
    index = 0
    while index < len(rest):
        flag = rest[index]
        if flag in _EXEC_BARE_FLAGS:
            index += 1
            continue
        if flag not in _EXEC_VALUE_FLAGS:
            raise PreflightError(f"preflight does not know the codex exec argument {flag!r}")
        value = rest[index + 1]
        if flag == "-s":
            sandbox = value
        elif flag == "-c":
            configs.append(value)
        elif flag == "-C":
            root = Path(value)
        elif flag == "--add-dir":
            add_dirs.append(Path(value))
        index += 2
    if sandbox is None or root is None:
        raise PreflightError("the codex exec argv has no -s or no -C, so there is no sandbox to probe")
    return prefix, sandbox, root, add_dirs, configs


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill `proc` and every process it started.

    `Popen.kill` ends only the direct child: on Windows that is cmd.exe, which
    orphans the node, codex and python processes below it. Windows ends the tree
    with `taskkill /T /F`; POSIX kills the process group `_run_bounded` started.
    """
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.kill()


def _run_bounded(
    argv: Sequence[str], *, cwd: Path | str, env: dict[str, str], timeout: float
) -> subprocess.CompletedProcess:
    """`subprocess.run` for a preflight command, killed with its whole tree after `timeout` seconds.

    Raises PreflightError naming the command and the timeout on expiry.
    """
    group: dict[str, Any] = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    )
    proc = subprocess.Popen(
        list(argv),
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **group,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        shown = shlex.join(argv[: argv.index("--") + 1] if "--" in argv else argv)
        try:
            proc.communicate(timeout=_KILL_REAP_S)
        except subprocess.TimeoutExpired:
            raise PreflightError(
                f"preflight command timed out after {timeout:g} s and its process tree did not release "
                f"its output within {_KILL_REAP_S:g} s of the kill: {shown} ... No codex unit was launched."
            ) from None
        raise PreflightError(
            f"preflight command timed out after {timeout:g} s and its process tree was killed: "
            f"{shown} ... No codex unit was launched."
        ) from None
    return subprocess.CompletedProcess(list(argv), proc.returncode, stdout, stderr)


def _git_dirs(root: Path, env: dict[str, str]) -> list[tuple[Path, str]]:
    """The git dir and common dir a commit in `root` writes, or [] outside a work tree."""
    proc = _run_bounded(
        ["git", "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"],
        cwd=root,
        env=env,
        timeout=_PREFLIGHT_TIMEOUT_S,
    )
    if proc.returncode != 0:
        if "not a git repository" in proc.stderr:
            return []
        raise PreflightError(f"git rev-parse failed in {root}: {proc.stderr.strip()}")
    lines = [line for line in proc.stdout.splitlines() if line]
    if len(lines) != 2:
        raise PreflightError(f"git rev-parse printed {lines!r} in {root}, not two directories")
    git_dir, common_dir = (_absolute(Path(line)) for line in lines)
    found = [(git_dir, "git dir (a commit writes here)")]
    if common_dir != git_dir:
        found.append((common_dir, "git common dir (a commit writes here)"))
    return found


def _is_cmd_launcher(part: str) -> bool:
    """Whether `part` names cmd.exe, as a Windows .cmd launcher's argv starts."""
    return ntpath.splitext(ntpath.basename(part))[0].casefold() == "cmd"


def _refuse_cmd_unsafe(argv: Sequence[str], *, behind_cmd: bool) -> None:
    """Refuse an argv that cmd.exe would truncate or rewrite, naming the argument.

    The probe script is always checked: it is ours, and a line break or `%` in
    it silently turns the probe into an empty script on a Windows .cmd launcher.
    The interpreter and target paths are checked only behind `cmd`, where a
    path with `&` or `!` would be re-parsed; elsewhere they pass unchanged.
    """
    tail = argv[argv.index("--") + 1 :]
    checked = tail if behind_cmd else [_PROBE_ARGUMENT]
    for argument in checked:
        found = [char for char in _CMD_UNSAFE_CHARACTERS if char in argument]
        if found:
            shown = argument if len(argument) <= 240 else argument[:80] + "..."
            raise PreflightError(
                f"preflight argument {shown!r} must be a single line without cmd.exe "
                f"metacharacters, but carries {found!r}; a Windows .cmd launcher would run it "
                "through cmd.exe, which truncates at a line break and rewrites % and !. "
                "No codex unit was launched."
            )


def _probe(
    prefix: Sequence[str], sandbox: str, configs: Sequence[str], cwd: Path,
    targets: Sequence[tuple[Path, str]], env: dict[str, str],
) -> list[Blocked]:
    """Run one `codex sandbox` probe with `cwd` as its workspace root."""
    argv = [*prefix, "sandbox"]
    for pair in configs:
        argv += ["-c", pair]
    argv += ["-c", f'sandbox_mode="{sandbox}"', "--", sys.executable, "-I", "-c", _PROBE_ARGUMENT]
    argv += [str(path) for path, _ in targets]
    _refuse_cmd_unsafe(argv, behind_cmd=any(_is_cmd_launcher(part) for part in prefix))
    proc = _run_bounded(argv, cwd=cwd, env=env, timeout=_PREFLIGHT_TIMEOUT_S)
    lines = proc.stdout.strip().splitlines()
    try:
        results = json.loads(lines[-1]) if lines else None
    except ValueError:
        results = None
    if not isinstance(results, dict) or set(results) != {str(path) for path, _ in targets}:
        raise PreflightError(
            f"the sandbox probe did not report (exit {proc.returncode}): "
            f"{shlex.join(argv[: argv.index('--') + 1])} ...\n"
            f"stdout: {proc.stdout.strip()}\nstderr: {proc.stderr.strip()}"
        )
    return [Blocked(path, role, results[str(path)]) for path, role in targets if results[str(path)]]


def _preflight(
    run_argv: Sequence[str], env: dict[str, str], *, no_commit: bool = False
) -> list[Blocked]:
    """Probe every root the unit needs in the sandbox `run_argv` would launch.

    The roots: the -C root, each --add-dir, and, when the -C root is in a git
    work tree, the git dir and common dir (a linked worktree keeps both in the
    main checkout's .git, which codex keeps read-only unless it is a writable
    root). `no_commit` omits only the git-dir checks. Returns roots the probe
    could not write; [] means launch.

    A `read-only` launch is not probed at all. The unit writes nothing, so
    whether its roots are writable cannot matter; the probe would at best
    refuse every read-only unit and, observed on Windows, hangs (python under
    the read-only sandbox never reports).
    """
    prefix, sandbox, root, add_dirs, configs = _parse_exec_argv(run_argv)
    if sandbox == "read-only":
        return []
    git_targets = [] if no_commit else _git_dirs(root, env)
    blocked = _probe(prefix, sandbox, configs, root, [(root, "-C root"), *git_targets], env)
    for directory in add_dirs:
        blocked += _probe(prefix, sandbox, configs, directory, [(directory, "--add-dir")], env)
    return blocked


def _preflight_message(sandbox: str, blocked: Sequence[Blocked]) -> str:
    lines = [f"codex preflight: under -s {sandbox} the unit cannot write these roots it needs:"]
    lines += [f"  {item.path} ({item.role}): {item.reason}" for item in blocked]
    lines.append("No codex unit was launched.")
    lines.append(
        "Fix: make each path itself a writable root in the bootstrap-managed Codex config "
        "(sandbox_workspace_write.writable_roots; for Afterplay, the .claude/bootstrap.json "
        "tools entry codex-sandbox-roots, tools/worktrees/codex-sandbox.mjs), then dispatch "
        "again. A writable parent does not open a worktree's own git dir. The fix is "
        "never a per-call flag (--add-dir, -c). A Windows --no-commit launch drops "
        "those roots: there, fix the blocked folder's permissions instead."
    )
    return "\n".join(lines)


class RefusedError(RuntimeError):
    """The model registry this dispatch needs is not importable."""


def _discover_model_entries() -> Any:
    """Return llm-kit's discover_model_entries, or refuse when llm_kit is absent."""
    try:
        importlib.import_module("llm_kit")
    except ImportError as exc:
        raise RefusedError(
            "[awesome-kit] codex dispatch resolves --model through llm-kit's "
            "model registry (the katsoft-llm-kit package in awesome-kit's "
            f"venv), which is not importable here ({type(exc).__name__}). Run "
            "this script with the plugin venv's interpreter; if that venv is "
            "not provisioned yet, run `bootstrap run` and start a new session."
        ) from exc
    registry = importlib.import_module("llm_kit.registry.models")
    return registry.discover_model_entries


def _model_resolution() -> Any:
    """Return llm-kit's model-resolution module, or refuse when llm_kit predates it."""
    try:
        return importlib.import_module(MODEL_RESOLUTION_MODULE)
    except ImportError as exc:
        raise RefusedError(
            "[awesome-kit] codex dispatch resolves a model family to a concrete model "
            f"with {MODEL_RESOLUTION_MODULE} (first shipped in katsoft-llm-kit 2.0.0), "
            f"which is not importable here ({type(exc).__name__}: {exc}). Upgrade the "
            f"venv's katsoft-llm-kit to '{LLM_KIT_REQUIREMENT}': update awesome-kit, run "
            "`bootstrap run`, and start a new session."
        ) from exc


def _resolve_codex_entry(
    parser: argparse.ArgumentParser,
    entry_id: str,
    cwd: Path,
    cli_effort: str | None = None,
) -> tuple[str, str]:
    """Resolve a declaration id to (concrete codex model id, effective effort).

    The effort is chosen first, by the dispatch's own precedence (`--effort`,
    else the entry's default, else DEFAULT_EFFORT), and checked with the model
    against the active Codex catalogue read in `cwd`, where the unit runs. A
    model that cannot be resolved, or does not accept the effort, refuses the
    dispatch: nothing is lowered and no other model is substituted.
    """
    discovery = _discover_model_entries()(project_root=str(cwd))
    entries = getattr(discovery, "entries", discovery)

    def is_codex(entry: Any) -> bool:
        return (
            getattr(entry, "kind", None) == "harness"
            and str(getattr(entry, "harness", None) or "").lower() == "codex"
        )

    entry = entries.get(entry_id)
    names_a_model = entry is not None and (
        getattr(entry, "model", None) or getattr(entry, "model_family", None)
    )
    if entry is None or not is_codex(entry) or not names_a_model:
        codex_ids = sorted(str(key) for key, value in entries.items() if is_codex(value))
        parser.error(
            f"--model {entry_id!r} is not a codex model entry; codex entries here: "
            + (", ".join(codex_ids) if codex_ids else "none")
        )
    scope = orchestration_guidance.CONSENT_SCOPE
    try:
        consent = orchestration_guidance.OrchestrateConsent(orchestration_guidance.load_consent_api(), cwd)
        refusal = consent.refusal(entry_id, entries)
    except (ImportError, AttributeError, OSError, ValueError) as exc:
        raise RefusedError(
            f"[awesome-kit] codex dispatch of {entry_id!r} refused: "
            f"cannot apply consent scope {scope!r}: {exc}"
        ) from exc
    if refusal is not None:
        _, reason = refusal
        raise RefusedError(f"[awesome-kit] codex dispatch of {entry_id!r} refused: {reason}")
    entry_effort = getattr(entry, "effort", None)
    effort = cli_effort or (str(entry_effort) if entry_effort else None) or DEFAULT_EFFORT
    resolution = _model_resolution()
    try:
        resolved = resolution.resolve_entry(
            entry, effort=effort, project_root=str(cwd), cwd=cwd
        )
    except resolution.ModelResolutionError as exc:
        raise RefusedError(
            f"[awesome-kit] codex dispatch of {entry_id!r} refused ({exc.reason}): {exc}"
        ) from exc
    return str(resolved.model), str(resolved.effort or effort)


def _validate_run_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if not args.label or not LABEL_RE.fullmatch(args.label):
        parser.error("--label must be an ASCII slug containing letters, digits, '.', '_' or '-'")
    if args.brief is None:
        parser.error("--brief is required unless --list is used")
    if not args.model:
        parser.error("--model is required unless --list is used: name a codex model entry id")
    if args.ttl_days < 0:
        parser.error("--ttl-days must be non-negative")


def _list_entries(cache_dir: Path) -> None:
    if not cache_dir.is_dir():
        return
    for entry in sorted(cache_dir.iterdir(), reverse=True):
        if not entry.is_dir() or entry.is_symlink():
            continue
        try:
            meta = json.loads((entry / "meta.json").read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                continue
        except (AttributeError, OSError, TypeError, ValueError):
            continue
        result = entry / "result.md"
        try:
            result_size = result.stat().st_size
        except OSError:
            result_size = 0
        timestamp = entry.name[:15]
        print(
            f"{timestamp} {meta.get('label', '-')} {meta.get('model', '-')} "
            f"{meta.get('exit_code', '-')} {result_size} {entry} {result}"
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)

    if args.list:
        if args.brief is not None or args.label is not None:
            parser.error("--list accepts --cache-dir, --cwd and --ttl-days only")
        cwd = _absolute(args.cwd) if args.cwd is not None else Path.cwd().resolve()
        cache_dir, _ = _cache_location(cwd, args.cache_dir)
        # --list is read-only: it never sweeps. Deletion happens only on a dispatch.
        _list_entries(cache_dir)
        return 0

    _validate_run_args(parser, args)
    cwd = _absolute(args.cwd) if args.cwd is not None else Path.cwd().resolve()
    if not cwd.is_dir():
        parser.error(f"--cwd is not a directory: {cwd}")
    add_dirs = [_absolute(Path(path)) for path in args.add_dir]
    brief_path = _absolute(args.brief)
    try:
        brief = brief_path.read_bytes()
    except OSError as exc:
        parser.error(f"could not read brief: {exc}")

    try:
        policy_root = orchestration_guidance.resolve_project_root(cwd)
        config, _provenance = orchestration_guidance.resolve_config(policy_root)
        compact_limit, compact_scope = _auto_compact_policy(config)
    except ValueError as exc:
        parser.error(str(exc))

    try:
        if "codex" in orchestration_guidance.disabled_harnesses(config):
            raise RefusedError(f"[awesome-kit] codex dispatch of {args.model!r} refused: backend is disabled")
        model, effort = _resolve_codex_entry(parser, args.model, cwd, args.effort)
    except RefusedError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_REFUSED

    cache_dir, cache_source = _cache_location(cwd, args.cache_dir)
    _ensure_cache(cache_dir)
    key = _cache_key(
        model, effort, args.sandbox, cwd, add_dirs, brief, args.no_commit,
        compact_limit, compact_scope,
    )
    swept, skipped = _sweep(cache_dir, args.ttl_days)
    if not args.no_cache:
        hit = _cache_hit(cache_dir, key, cwd, add_dirs)
        if hit is not None:
            entry, result, hit_meta = hit
            print(f"CACHE HIT {entry}")
            print(f"SWEPT {swept} entries; skipped {skipped} (not an entry)", file=sys.stderr)
            print(result)
            return int(hit_meta.get("exit_code") or 0)

    entry = _entry_path(cache_dir, args.label)
    result = entry / "result.md"
    run_argv = _argv(
        model=model,
        effort=effort,
        sandbox=args.sandbox,
        cwd=cwd,
        add_dirs=add_dirs,
        result=result,
        no_commit=args.no_commit,
        auto_compact_token_limit=compact_limit,
        auto_compact_scope=compact_scope,
    )
    if args.print_only:
        print(entry)
        print(f"ARGV {shlex.join(run_argv)}")
        print(f"SWEPT {swept} entries; skipped {skipped} (not an entry)", file=sys.stderr)
        return 0

    # A dispatched session starts in a scratch directory; BOOTSTRAP_NO_PASS stops
    # its bootstrap hook from provisioning that directory as a project
    # (bootstrap's BOOTSTRAP_NO_PASS gate, session-bootstrap.sh).
    env = {**os.environ, "BOOTSTRAP_NO_PASS": "1"}
    # The agent starts a new session with its own bootstrap re-exec.
    env.pop(_REEXEC_GUARD_ENV, None)
    try:
        blocked = _preflight(run_argv, env, no_commit=args.no_commit)
    except PreflightError as exc:
        print(f"codex preflight could not run, so no codex unit was launched:\n{exc}", file=sys.stderr)
        return EXIT_PREFLIGHT
    if blocked:
        print(_preflight_message(args.sandbox, blocked), file=sys.stderr)
        return EXIT_PREFLIGHT

    entry.mkdir()
    (entry / "brief.md").write_bytes(brief)
    result.touch()
    log_path = entry / "log.txt"
    log_path.touch()
    started = _utc_now()
    meta: dict[str, Any] = {
        "label": args.label,
        "entry": args.model,
        "model": model,
        "effort": effort,
        "sandbox": args.sandbox,
        "no_commit": args.no_commit,
        "cwd": str(cwd),
        "add_dirs": [str(path) for path in add_dirs],
        "brief_sha256": hashlib.sha256(brief).hexdigest(),
        "started": started,
        "ended": None,
        "exit_code": None,
        "key": key,
        "cache_dir": str(cache_dir),
        "cache_source": cache_source,
    }
    _write_meta(entry / "meta.json", meta)
    print(entry, flush=True)
    print(f"SWEPT {swept} entries", file=sys.stderr, flush=True)

    try:
        with log_path.open("wb") as log:
            completed = subprocess.run(
                run_argv,
                input=brief,
                stdout=log,
                stderr=subprocess.STDOUT,
                cwd=str(cwd),
                env=env,
                check=False,
            )
        exit_code = completed.returncode
    except OSError as exc:
        with log_path.open("ab") as log:
            log.write(f"{type(exc).__name__}: {exc}\n".encode("utf-8", errors="replace"))
        exit_code = 127

    meta["ended"] = _utc_now()
    meta["exit_code"] = exit_code
    _write_meta(entry / "meta.json", meta)
    print(result)
    return int(exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
