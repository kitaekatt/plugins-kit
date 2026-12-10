"""Install an opt-in per-repository macOS worktree maintenance schedule."""

from __future__ import annotations

import hashlib
import os
import plistlib
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any
from xml.parsers.expat import ExpatError

from bootstrap_guard import plugin_venv_python
from worktree_config import home_config
from worktree_enforcement import maintenance_lock
from worktree_pool import _file_lock
from worktrees import git

if TYPE_CHECKING:
    from worktree_lifecycle import Lifecycle

DEFAULT_INTERVAL_SECONDS = 15 * 60
LABEL_PREFIX = "com.plugins-kit.git-kit.worktree-maintenance."
DISPATCHER_MARKER = "# git-kit worktree maintenance dispatcher\n"
# The service opens the current install at every tick. Its old release directory can be retired.
# Each tick runs a full pass: closeouts alone never removed parked or retired trees.
DISPATCHER = DISPATCHER_MARKER + '''\
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

registry, repo, common_dir, remote_hash = sys.argv[1:]

def git(*args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()

try:
    remotes = git("remote").splitlines()
    remote = "origin" if "origin" in remotes else remotes[0] if len(remotes) == 1 else None
    if not remote or hashlib.sha256(git("remote", "get-url", "--", remote).encode()).hexdigest() != remote_hash:
        raise ValueError("repository identity changed")
    if Path(git("rev-parse", "--path-format=absolute", "--git-common-dir")).resolve() != Path(common_dir):
        raise ValueError("repository common directory changed")
    entries = json.loads(Path(registry).read_text(encoding="utf-8"))["plugins"]["git-kit@plugins-kit"]
    installs = {Path(entry["installPath"]) for entry in entries if entry["scope"] == "user"}
    if len(installs) != 1:
        raise ValueError("expected one user Git Kit install; run bootstrap convergence")
    path = installs.pop()
    script = path / "scripts" / "worktrees.py"
    if not path.is_absolute() or not script.is_file():
        raise ValueError("current Git Kit runtime is missing; run bootstrap convergence")
    os.execv(sys.executable, [sys.executable, str(script), "maintenance", "--repo", repo])
except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError) as exc:
    raise SystemExit(f"Git Kit scheduled maintenance could not start: {exc}")
'''


def _is_macos() -> bool:
    return sys.platform == "darwin"


def _launch_agents() -> Path:
    return Path.home() / "Library" / "LaunchAgents"


def _launch_domain() -> str:
    return f"gui/{os.getuid()}"


def _launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"launchctl {args[0]} failed: {exc}") from exc


def _launchctl_error(result: subprocess.CompletedProcess[str], operation: str) -> ValueError:
    detail = (result.stderr or result.stdout).strip()
    return ValueError(f"launchctl {operation} failed ({result.returncode}): {detail}")


def _loaded(target: str) -> bool:
    result = _launchctl("print", target)
    if result.returncode == 0:
        return True
    if result.returncode == 113 and "Could not find service" in result.stderr:
        return False
    raise _launchctl_error(result, "print")


def _calendar(seconds: int) -> list[dict[str, int]]:
    if type(seconds) is not int or seconds < 60 or seconds % 60 or 86400 % seconds:
        raise ValueError("A calendar interval must be a whole number of minutes that divides one day.")
    minutes = seconds // 60
    if 60 % minutes == 0:
        return [{"Minute": minute} for minute in range(0, 60, minutes)]
    return [{"Hour": minute // 60, "Minute": minute % 60} for minute in range(0, 1440, minutes)]


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _manifest(obj: Lifecycle, label: str, seconds: int) -> dict[str, Any]:
    calendar = _calendar(seconds)
    interpreter = plugin_venv_python("git-kit")
    if interpreter is None or not interpreter.is_absolute():
        raise ValueError("Git Kit's bootstrap Python is missing. Run bootstrap convergence before installing.")
    config = home_config().resolve()
    registry = config / "plugins" / "installed_plugins.json"
    search_path = [item for item in os.environ.get("PATH", "").split(os.pathsep) if Path(item).is_absolute()]
    search_path.extend(item for item in os.defpath.split(os.pathsep) if item not in search_path)
    environment = {"PATH": os.pathsep.join(search_path), "CLAUDE_CONFIG_DIR": str(config), "GIT_TERMINAL_PROMPT": "0"}
    if data_root := os.environ.get("CLAUDE_BOOTSTRAP_DATA_ROOT"):
        environment["CLAUDE_BOOTSTRAP_DATA_ROOT"] = str(Path(data_root).resolve())

    obj.initialize()
    repo = obj.source().resolve()
    common_dir = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    return {
        "Label": label,
        "ProgramArguments": [str(interpreter), "-c", DISPATCHER, str(registry), str(repo), str(common_dir), _digest(obj.url)],
        "WorkingDirectory": str(repo),
        "EnvironmentVariables": environment,
        "StandardErrorPath": str(obj.state.resolve() / "maintenance.log"),
        "StandardOutPath": str(obj.state.resolve() / "maintenance.out.log"),
        "RunAtLoad": True,
        "StartCalendarInterval": calendar,
    }


def _read_manifest(path: Path, label: str, remote_digest: str) -> dict[str, Any] | None:
    if path.is_symlink():
        raise ValueError(f"Refusing a symbolic link for the LaunchAgent: {path}")
    try:
        with path.open("rb") as stream:
            manifest = plistlib.load(stream)
    except FileNotFoundError:
        return None
    except (OSError, plistlib.InvalidFileException, ExpatError) as exc:
        raise ValueError(f"Cannot read LaunchAgent {path}: {exc}") from exc
    unowned = f"Existing file is not a Git Kit managed LaunchAgent: {path}"
    if not isinstance(manifest, dict) or manifest.get("Label") != label:
        raise ValueError(unowned)
    argv = manifest.get("ProgramArguments")
    if (not isinstance(argv, list) or len(argv) != 7 or not all(isinstance(item, str) for item in argv)
            or argv[1] != "-c" or not argv[2].startswith(DISPATCHER_MARKER) or argv[6] != remote_digest):
        raise ValueError(unowned)
    return manifest


def _write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    stream = NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False)
    staging = Path(stream.name)
    try:
        with stream:
            plistlib.dump(manifest, stream)
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def _status(path: Path, label: str, installed: dict[str, Any] | None, loaded: bool, outcome: str) -> dict[str, Any]:
    calendar = installed.get("StartCalendarInterval", []) if installed else []
    count = 0
    if isinstance(calendar, list) and calendar and isinstance(calendar[0], dict):
        count = len(calendar) if "Hour" in calendar[0] else len(calendar) * 24
    return {"label": label, "path": str(path), "installed": installed is not None, "loaded": loaded,
            "interval_seconds": 86400 // count if count else None, "outcome": outcome}


def schedule(obj: Lifecycle, action: str, *, interval_seconds: int | None = None) -> dict[str, Any]:
    if not _is_macos():
        raise ValueError("Git Kit's installed maintenance schedule is supported on macOS.")
    if action not in {"install", "status", "remove"} or (interval_seconds is not None and action != "install"):
        raise ValueError("Use schedule install, status, or remove. Only install accepts an interval.")

    remote_digest = _digest(obj.url)
    label = LABEL_PREFIX + _digest(f"{obj.state.resolve()}\n{remote_digest}")
    path = _launch_agents() / f"{label}.plist"
    if path.parent.is_symlink():
        raise ValueError(f"Refusing a symbolic link for the LaunchAgents directory: {path.parent}")
    domain = _launch_domain()
    target = f"{domain}/{label}"

    if action == "status":
        return _status(path, label, _read_manifest(path, label, remote_digest), _loaded(target), "status")
    if action == "remove" and not path.parent.exists():
        if _loaded(target):
            raise ValueError(f"A job is loaded without a managed LaunchAgent at {path}.")
        return _status(path, label, None, False, "removed")

    seconds = DEFAULT_INTERVAL_SECONDS if interval_seconds is None else interval_seconds
    manifest = _manifest(obj, label, seconds) if action == "install" else None
    with _file_lock(path.parent / ".git-kit-worktree-schedule.lock", blocking=True):
        installed = _read_manifest(path, label, remote_digest)
        loaded = _loaded(target)
        if loaded and installed is None:
            raise ValueError(f"A job is loaded without a managed LaunchAgent at {path}.")
        if action == "remove":
            if loaded:
                with maintenance_lock(obj) as held:
                    if not held:
                        raise ValueError("Maintenance is running. Retry schedule removal after this pass finishes.")
                    result = _launchctl("bootout", target)
                    if result.returncode:
                        raise _launchctl_error(result, "bootout")
                    if _loaded(target):
                        raise ValueError(f"LaunchAgent is still loaded: {target}")
            path.unlink(missing_ok=True)
            return _status(path, label, None, False, "removed")
        assert manifest is not None
        kept = installed.get("StartCalendarInterval") if installed is not None else None
        if kept is not None and kept != manifest["StartCalendarInterval"]:
            if interval_seconds is not None:
                raise ValueError(f"An interval is already configured at {path}. Remove the schedule before changing it.")
            manifest["StartCalendarInterval"] = kept
        if installed != manifest:
            # A manifest from an older release is replaced; launchd reads it only at load.
            if loaded:
                with maintenance_lock(obj) as held:
                    if not held:
                        raise ValueError("Maintenance is running. Retry schedule install after this pass finishes.")
                    result = _launchctl("bootout", target)
                    if result.returncode:
                        raise _launchctl_error(result, "bootout")
                loaded = _loaded(target)
                if loaded:
                    raise ValueError(f"LaunchAgent is still loaded: {target}")
            _write_manifest(path, manifest)
            installed = manifest
        if not loaded:
            result = _launchctl("bootstrap", domain, str(path))
            if result.returncode:
                raise _launchctl_error(result, "bootstrap")
            if not _loaded(target):
                raise ValueError(f"LaunchAgent did not load: {path}")
        return _status(path, label, installed, True, "installed")
