# Architecture

How the UE Python API skill works under the hood.

## UE Plugin Requirements

- **Required**: "Python Editor Script Plugin" (`PythonScriptPlugin`) -- provides the `import unreal` module and the `-run=pythonscript` commandlet runtime. Without this plugin enabled in the `.uproject`, UE Python scripts cannot run.
- **Recommended**: "Editor Scripting Utilities" (`EditorScriptingUtilities`) -- provides convenience classes like `EditorAssetLibrary`, `EditorUtilityLibrary`, and `EditorLevelLibrary`. Not required for `import unreal` to work, but needed for many of the patterns in the skill.

## Script Execution Modes

The terminal runner (`ue_runner.py`) supports two execution modes and auto-detects which to use:

| Editor open? | Method | How it works |
|--------------|--------|-------------|
| Yes | Remote execution | Sends script to the running Editor via UDP multicast (`upyrc` library). The Editor's `PythonScriptPlugin` executes the script in-process. |
| No | Headless commandlet | Launches `UnrealEditor-Cmd.exe -run=pythonscript -script=<path>`. Starts a headless UE process, loads the project, runs the script, and exits. |

Remote execution is faster since the Editor is already loaded. The commandlet must load the engine from scratch but has access to the same asset APIs -- loading, saving, registry queries, property access, and reference graph traversal all work. Only operations that require a live UI context (active selection, open viewport, progress dialogs) need the Editor. See `references/script-execution.md` section 4 ("Commandline Execution (Headless)") for the full capability breakdown.

Fallback rule: only CONNECTION failures (editor not reachable) auto-fall back to the commandlet. A remote *script* error does not -- the script already ran in the Editor, so a silent commandlet retry would re-execute its side effects. Pass `--fallback-on-error` (for idempotent scripts) or `--mode commandlet` to retry headless after a remote script error.

### Manual execution methods

These bypass the terminal runner:

```
# Output Log (switch dropdown to Python) -- requires Editor open
py "C:/path/to/script.py"

# Startup scripts (auto-run on editor load)
# Place .py files in <Project>/Content/Python/

# Commandline (headless) -- no Editor needed
UnrealEditor-Cmd.exe project.uproject -ExecutePythonScript="C:/path/to/script.py"
```

## UE-side Dependency Management

Scripts running inside UE use a separate Python environment from the host. Third-party packages are installed into UE's embedded Python via **unreal-pip**.

The `ensure_dependencies()` function in `lib/bootstrap.py` reads `requirements.yaml`, checks what's installed, and uses unreal-pip for anything missing. For the bootstrapping flow, see `references/script-bootstrap.md`. For the unreal-pip API, see `references/unreal-pip.md`.

## API Stubs

API search has two sources, resolved in this order:

- **Durable enriched stub** (`<project>/.plugin-data/plugins-kit/unreal-kit/unreal.py`) -- includes project-specific custom types. UE generates the source at `<Project>/Intermediate/PythonStub/unreal.py` when Developer Mode is enabled and the project receives a full compile. Bootstrap checks presence and freshness without writing it. Refresh it explicitly with `"${BOOTSTRAP_PROJECT_PYTHON:-${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}}" "${UNREAL_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/scripts/refresh_unreal_stub.py" --project-root <project-root>`.
- **Machine-local stock stub** (`~/.claude/plugins/data/plugins-kit/unreal-kit/stubs/unreal.py`) -- generic stock UE API from the public `unreal-stub` PyPI package. Bootstrap downloads it automatically.

`scripts/search_unreal_stub.py` implements that fallback chain. If neither file
exists, it reports that API search is unavailable and explains how to obtain a
stub; Unreal script execution remains available.
