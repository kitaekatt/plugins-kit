"""Optional repository command gate for task close and archive.

The repository may select the Git Kit check or set a custom argv command in
task_kit.pre_close. Whole custom arguments {task},
{task_id}, and {repo} name the canonical ref, folder slug, and absolute project
root. No shell or cross-plugin import runs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


class PreCloseError(ValueError):
    """The configured command refused closure or could not establish safety."""


def git_kit_argv(root: Path, operation: str) -> list[str]:
    try:
        from bootstrap_lib.plugin_resolve import list_enabled_plugins
    except ImportError as exc:
        raise PreCloseError(f"{operation}: cannot load the Git Kit resolver. Run bootstrap run: {exc}") from exc

    ref = "git-kit@plugins-kit"
    interpreter = os.environ.get("BOOTSTRAP_PYTHON")
    if not interpreter:
        raise PreCloseError(f"{operation}: the required Git Kit checker needs BOOTSTRAP_PYTHON")
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    plugins = config / "plugins"
    try:
        enabled = {}
        # Registry v2 may keep enablement only in settings. Use the same user
        # config directory as the registry, with project settings taking precedence.
        for settings in (config / "settings.json", root / ".claude/settings.json",
                         root / ".claude/settings.local.json"):
            try:
                data = json.loads(settings.read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue
            if isinstance(data, dict) and isinstance(data.get("enabledPlugins"), dict):
                enabled.update(data["enabledPlugins"])
        installs, _ = list_enabled_plugins({}, str(plugins / "installed_plugins.json"), str(plugins),
                                           enabled_refs={ref}, fallback_enabled_refs={ref} if enabled.get(ref) is True else set())
    except (OSError, ValueError) as exc:
        raise PreCloseError(f"{operation}: cannot resolve the installed Git Kit checker: {exc}") from exc
    if len(installs) != 1:
        raise PreCloseError(f"{operation}: this project requires the Git Kit checker, but no installation was found")
    script = Path(installs[0].install_path) / "scripts/worktrees.py"
    if not script.is_file():
        raise PreCloseError(f"{operation}: the installed Git Kit checker is missing: {script}")
    return [interpreter, str(script)]


def read_task_kit_config(root: Path, operation: str) -> dict[str, Any]:
    config_path = root / ".claude/bootstrap.json"
    try:
        config: Any = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PreCloseError(f"{operation}: cannot read {config_path}: {exc}") from exc
    if not isinstance(config, dict) or not isinstance(config.get("task_kit", {}), dict):
        raise PreCloseError(f"{operation}: {config_path}: task_kit must be an object")
    return config.get("task_kit", {})


def check_pre_close(project_root: Path, canonical: str, task_id: str) -> None:
    """Run the configured checker before mutation; absent capability is disclosed."""
    root = project_root.resolve()
    config_path = root / ".claude/bootstrap.json"
    section = read_task_kit_config(root, "pre-close")
    if "pre_close" not in section:
        return
    command = section["pre_close"]
    git_kit = command == "git-kit"
    if git_kit:
        command = [*git_kit_argv(root, "pre-close"), "check-task-close", "--task", "{task_id}",
                   "--task-ref", "{task}", "--json", "--repo", "{repo}"]
    required_paths: Any = []
    if isinstance(command, dict):
        unknown = set(command) - {"argv", "required_paths"}
        if unknown:
            raise PreCloseError(f"pre-close: {config_path}: unknown task_kit.pre_close keys: {sorted(unknown)}")
        required_paths = command.get("required_paths", [])
        command = command.get("argv")
    if not isinstance(command, list) or not command or not all(isinstance(arg, str) and arg and "\0" not in arg for arg in command):
        raise PreCloseError(f"pre-close: {config_path}: task_kit.pre_close must be 'git-kit' or a nonempty argv string list")
    if not isinstance(required_paths, list) or not all(
            isinstance(path, str) and path and "\0" not in path and Path(path).is_absolute() for path in required_paths):
        raise PreCloseError(f"pre-close: {config_path}: task_kit.pre_close.required_paths must be a list of absolute literal paths")
    for name in required_paths:
        try:
            Path(name).stat()
        except FileNotFoundError:
            print(f"task-kit pre-close: required path is absent: {name}; check omitted", file=sys.stderr)
            return
        except OSError as exc:
            raise PreCloseError(f"pre-close: cannot inspect required path {name}: {exc}") from exc
    substitutions = {"{task}": canonical, "{task_id}": task_id, "{repo}": str(root)}
    argv = [substitutions.get(arg, arg) for arg in command]
    try:
        result = subprocess.run(argv, cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding="utf-8", timeout=120, check=False)
    except FileNotFoundError as exc:
        if git_kit:
            raise PreCloseError(f"pre-close: cannot run the required Git Kit checker: {exc}") from exc
        print(f"task-kit pre-close: configured executable is absent: {argv[0]}; check omitted", file=sys.stderr)
        return
    except (OSError, UnicodeDecodeError, subprocess.SubprocessError) as exc:
        raise PreCloseError(f"pre-close: checker failed for {canonical}: {exc}") from exc
    if result.returncode:
        raise PreCloseError(f"pre-close: checker exited {result.returncode} for {canonical}: {result.stderr.strip() or result.stdout.strip()}")
    try:
        response: Any = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise PreCloseError(f"pre-close: checker did not return JSON for {canonical}: {exc}") from exc
    if (not isinstance(response, dict) or not isinstance(response.get("allowed"), bool)
            or not isinstance(response.get("parked"), list)
            or not all(isinstance(entry, dict) for entry in response["parked"])):
        raise PreCloseError(f"pre-close: checker must return {{allowed: boolean, parked: [objects]}} for {canonical}")
    if not response["allowed"] or response["parked"] or (git_kit and response.get("claimed")):
        detail = f"pre-close: {canonical} is blocked: {json.dumps(response)}"
        if git_kit:
            detail += (
                "\nUse the Git Kit worktrees skill to clear the listed blockers, then retry this task operation. "
                "Check the work against upstream and preserve any unique commits and data before retiring a checkout. "
                "If another session holds the checkout, coordinate with its owner. "
                "Ask the user only when a specific decision or authorization blocks safe cleanup."
            )
        raise PreCloseError(detail)
