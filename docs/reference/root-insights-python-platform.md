# Root CLAUDE.md insights: Python invocation and platform

```yaml
insights:
  - id: host_python_via_plugin_venv
    keywords: [host-side python, plugin venv, uv run python, ModuleNotFoundError, foreign cwd, project root, pyyaml, skill examples]
    summary: SKILL.md examples that invoke host-side Python never use `uv run python`, which resolves the venv from the cwd. The default form launches the script under `"${BOOTSTRAP_PYTHON:?...}"` and lets it re-exec into its plugin venv; for a script without a re-exec guard, name the plugin-venv interpreter under `${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}`, never the bare `~/.claude/plugins/data` path.
    detail: |
      Explicit plugin-venv interpreter, for a script without a re-exec guard
      (version-independent, resolves from any cwd). The base is
      "${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}" (bash/zsh
      syntax; expand it first in PowerShell or cmd), because the variable is
      set only in a claudx session, where the production venv under
      ~/.claude/plugins/data holds the installed release, not the working copy:
        Windows:     <base>/<marketplace>/<plugin>/.venv/Scripts/python.exe
        macOS/Linux: <base>/<marketplace>/<plugin>/.venv/bin/python
      Variable forms and re-exec rule:
      plugins/bootstrap/skills/bootstrap/references/python-interpreter.md.
    origin: "Surfaced 2026-05-05 in unreal-kit fix-up-redirectors -- broke Phase 2 with ModuleNotFoundError: yaml. Fixed in 0.9.4."
    added: "2026-05-05"
  - id: bootstrap_python_interpreter_variables
    keywords: [BOOTSTRAP_PYTHON, BOOTSTRAP_PROJECT_PYTHON, python, python3, py, interpreter, bare python, uv run python, project_python, interpreter_env, python_interpreter, requires_bootstrap, python not found, default vs forced]
    summary: Every Python call site outside plugins-kit's own maintainer commands invokes Python through `BOOTSTRAP_PYTHON` / `BOOTSTRAP_PROJECT_PYTHON`, never bare `python`/`python3`/`py` and never `uv run python` -- the engine exports both every pass, the SessionStart hook writes both into every Claude session before any skip gate, and shell integration keeps `BOOTSTRAP_PROJECT_PYTHON` current per directory in a terminal.
    detail: |
      Call-site forms, default-vs-forced, contract, visibility table, per-shell forms,
      opt-outs and the per-session cd gotcha:
      plugins/bootstrap/skills/bootstrap/references/python-interpreter.md.
      Guard: tests/repo-scripts/test_python_invocation_standard.py.
    origin: "2026-09-16 -- BOOTSTRAP_PYTHON / BOOTSTRAP_PROJECT_PYTHON shipped for every Python call site, on every OS, superseding an engine-process-only draft that never landed on the root CLAUDE.md."
    added: "2026-09-16"
  - id: claude_plugin_root_not_in_bash
    keywords: [CLAUDE_PLUGIN_ROOT, unset in Bash, /scripts/x.py, <PLUGIN>_ROOT, plugin_root_env_var_name, CLAUDE_ENV_FILE, gate-skipped session, hooks.json command, preload, CLAUDE_PLUGIN_DATA, sync_to_data]
    summary: "`CLAUDE_PLUGIN_ROOT` is substituted by Claude Code in three surfaces (a hooks.json `command:`, a skill `!` preload, a plugin skill's markdown body and `allowed-tools` Bash rules) and is UNSET in the Bash tool's environment, so a command an agent types or copies from any other document runs it as `/scripts/x.py`. There, an agent-typed command anchors on the bootstrap-exported `<PLUGIN>_ROOT` with a `:?` guard instead."
    detail: |
      Mechanism: `plugins/CLAUDE.md`, "Three surfaces expand `${CLAUDE_PLUGIN_ROOT}`";
      the preload rule: plugins/bootstrap/skills/bootstrap/references/python-interpreter.md,
      "Skill preload commands". Rejected anchor: never `CLAUDE_PLUGIN_DATA`; the data
      dir anchors a venv interpreter, not a script.
      `docs/reference/plugin-root-variable-sites.md`. Search when you need a site's classification or the reason another anchor was rejected.
      Guard: tests/repo-scripts/test_claude_plugin_root_expansion.py.
    origin: "2026-10-01 -- measured while finding that agent-typed commands in skills and references used ${CLAUDE_PLUGIN_ROOT}; the complementary correction to the Plugin System 'Variable expansion' bullet."
    added: "2026-10-01"
  - id: windows_spawn_no_detached_process
    keywords: [DETACHED_PROCESS, CREATE_NO_WINDOW, creationflags, console window, popup, terminal window spam, OpenConsole, background process, detached spawn, Windows]
    summary: "On Windows, detach a background child with CREATE_NO_WINDOW (plus CREATE_NEW_PROCESS_GROUP), never DETACHED_PROCESS. A DETACHED_PROCESS child has no console, so every console program it starts gets a new VISIBLE console window."
    detail: |
      The two flags are mutually exclusive; combining them leaves DETACHED_PROCESS in
      effect. CREATE_NO_WINDOW gives the child its own hidden console, which is already
      independent of the parent's, so detachment intent is kept. Rationale and
      measurement: plugins/bootstrap/bootstrap_lib/harvest.py (the comment above its
      creationflags). Guard for llm_kit.jobs.supervisor._spawn_options:
      katsoft-libs tests/llm-kit/test_job_supervisor.py::test_spawned_console_programs_get_no_visible_window,
      which asserts a grandchild has no visible console window.
    origin: "2026-10-24 -- llm_kit.jobs.supervisor spawned with DETACHED_PROCESS and a test run opened dozens of terminal windows (the venv interpreter launcher of each grandchild); bootstrap's harvest had hit the same trap earlier. Fixed in katsoft-llm-kit 1.7.1."
    added: "2026-10-24"
```
