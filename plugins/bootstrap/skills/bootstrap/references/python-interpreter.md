# Python interpreter variables

Bootstrap exports two environment variables so nothing that needs Python has
to guess a name on PATH: on Windows `python3` is usually absent and `python`
may be a Microsoft Store stub, a stray Anaconda install, or any stranger's
interpreter. Contract, minimum version `0.120.0` (`MIN_VERSION` in
`interpreter_env.py`):

- **`BOOTSTRAP_PYTHON`** -- the bootstrap-owned interpreter. On a machine
  bootstrap provisioned itself, this is the deterministic standalone install
  under `~/.local/share/python-standalone/` (Windows:
  `~/.local/share/python-standalone/python/python.exe`; elsewhere:
  `~/.local/bin/python3`, a symlink the SessionStart hook maintains).
- **`BOOTSTRAP_PROJECT_PYTHON`** -- the current project's own interpreter: a
  `.venv` found by walking up from the working directory, or an active
  `$VIRTUAL_ENV`; falling through to the same value as `BOOTSTRAP_PYTHON` when
  neither is found. A project can opt OUT of this detection entirely with
  `"project_python": false` in its layered manifest, in which case this name
  is not set at all for that project -- see "Opting out of project interpreter
  detection" in [python-interpreter-opt-outs.md](python-interpreter-opt-outs.md).

Call-site expressions (verbatim from `interpreter_env.py`; copy these, do not
retype them):

    # Project code -- prefers the project's own venv, falls back to bootstrap's:
    "${BOOTSTRAP_PROJECT_PYTHON:-${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}}"

    # Plugin scripts and stdlib-only glue run as a command -- always the bootstrap interpreter:
    "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}"

The `:?` form fails the command loudly, with `requires bootstrap >= 0.120.0`
in the error, on an engine that predates the export -- never silently falling
through to whatever `python` happens to resolve on PATH.

Bootstrap's own hooks and levers do not use the second form; they use the
path-first order in "Default vs. forced" below.

## Default vs. forced

Two different questions get two different expressions, and mixing them up is
the most common mistake:

- **Project calls default.** Code that runs against a project -- a script a
  developer invokes from their own checkout, a documented human command, a
  project's own tooling -- uses the nested form. It DEFAULTS to that
  project's venv, then to the bootstrap interpreter, and is never forced past
  that: if neither exists, the `:?` still fires, but only after the project
  venv had its chance.
- **Bootstrap's own code is forced.** A script that IS bootstrap (a
  SessionStart hook, a lever, a Claude Code hook script bootstrap ships) must
  run under the SAME interpreter every time, regardless of what venv happens
  to sit in the current directory. These call sites use the deterministic
  standalone path first; `BOOTSTRAP_PYTHON` is accepted only when that file
  is absent and the variable's realpath resolves inside
  `~/.local/share/python-standalone/`, then PATH (see "Why the SessionStart
  hook writes the session block" in
  [python-interpreter-gaps-and-rationale.md](python-interpreter-gaps-and-rationale.md)).

A shipped plugin's own scripts that need the PLUGIN's venv (not the
project's) are a third, unrelated case: launch under `BOOTSTRAP_PYTHON` and
let the script `reexec_under_plugin_venv` into its own venv. See
`plugins/CLAUDE.md`, "Shared-lib scripts must re-exec under the plugin venv".

## Skill preload commands

A skill's `!` preload (`` !`cmd` ``, or a ```` ```! ```` block) cannot use
either variable. Claude Code runs the preload before the skill renders and
refuses any preload command that contains a shell expansion ("Contains
expansion"), so the whole skill fails. Only the names Claude Code substitutes
itself, such as `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_SESSION_ID}`, may appear.
A preload is one of three surfaces where Claude Code substitutes the plugin
root; the other two are a hooks.json `command:` field and a plugin skill's
markdown body with its `allowed-tools` Bash rules (see
https://code.claude.com/docs/en/skills, "Available string substitutions").
Launch Python in a preload as:

    !`uv run --no-project python "${CLAUDE_PLUGIN_ROOT}/scripts/<script>.py" $ARGUMENTS`

Commands the agent runs itself (step text, `tool:` values, "run ..." lines)
still use the interpreter variable forms above. That includes a skill body:
`BOOTSTRAP_PYTHON` and `BOOTSTRAP_PROJECT_PYTHON` apply there unchanged. Only
the path to a plugin script differs in a skill body, which uses the harness
variable (`${CLAUDE_SKILL_DIR}` or `${CLAUDE_PLUGIN_ROOT}`) because Claude Code
substitutes it there.

## Where each value comes from

| Surface | `BOOTSTRAP_PYTHON` | `BOOTSTRAP_PROJECT_PYTHON` | Provided by |
|---|---|---|---|
| Engine process, full pass, from pass start | yes | yes: normative rule without manifest knowledge at start; manifest-aware once the layered manifest loads; verified after the project venv step; recorded per project | Engine |
| Engine process, always lane (throttled sessions) | yes | yes: the per-project record if one exists, else the normative rule | Engine |
| `bootstrap run` / `bootstrap profile set` (terminal CLI) | yes | yes, as in a full pass for the exact working directory, except that the record is neither read nor written (`--project-key _global_`) -- the CLI cannot reproduce the hook's project key from a native cwd | Engine, launched by the Bootstrap CLI |
| The fix queue (`fix_runner.py`) | yes (the runner's own interpreter) | popped -- not carried into the queue; the nested call-site form degrades correctly to `BOOTSTRAP_PYTHON` | Fix runner |
| Claude session Bash tool calls -- every session, including throttled and `--resume` | yes (written by the SessionStart hook prelude, before any skip gate) | yes: the per-project record if present, else the normative rule from `$PWD`; the engine's own verified value is never overridden (the prelude writes only names that are still absent) | SessionStart hook |
| A Bash tool call after `cd` to a different project, inside one session | the session's value (unchanged) | the session's value (unchanged) -- see "Gaps not covered" in [python-interpreter-gaps-and-rationale.md](python-interpreter-gaps-and-rationale.md) | -- |
| Terminals: bash on Linux/macOS/Git Bash; zsh on macOS | persisted (`~/.bashrc`; `~/.zshrc` too on macOS) | a per-directory hook, sourced from the same rc files | Shell integration |
| Terminals: zsh on Linux; login-only bash profiles | not covered (see "Gaps not covered" in [python-interpreter-gaps-and-rationale.md](python-interpreter-gaps-and-rationale.md)) | not covered | -- |
| Terminals: PowerShell 5.1 / pwsh 7 on Windows | the registry (`HKCU\Environment`) | a per-directory hook, ONLY when a PowerShell profile already exists (bootstrap never creates one) | Shell integration |
| Terminals: pwsh on macOS/Linux | not covered (profile writes are Windows-only) | not covered | -- |
| Terminals: `cmd.exe` | the registry | none -- there is no per-directory hook for `cmd.exe`; the nested form degrades to `BOOTSTRAP_PYTHON` | -- |
| Claude Code hook scripts bootstrap ships (not the SessionStart hook itself) | inherited from Claude Code's own process environment only, if any | same, or unset | forced form, deterministic path first |
| git hooks, CI, cron, IDE-launched processes | rc files are not sourced; the registry still applies on Windows | unset unless the project's own tooling sets it | forced form, deterministic path first |
| The SessionStart hook itself | producer -- it computes the deterministic path, it does not read the variable | producer | -- |

## In your project

Prefer the nested form so your script keeps working inside the project's own
venv when there is one, and still runs on a machine that has none.

**bash / zsh**

```bash
python_bin="${BOOTSTRAP_PROJECT_PYTHON:-${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}}"
"$python_bin" -m pytest
```

**PowerShell (5.1 or pwsh 7)**

```powershell
$pythonBin = if ($env:BOOTSTRAP_PROJECT_PYTHON) { $env:BOOTSTRAP_PROJECT_PYTHON }
             elseif ($env:BOOTSTRAP_PYTHON) { $env:BOOTSTRAP_PYTHON }
             else { throw "requires bootstrap >= 0.120.0" }
& $pythonBin -m pytest
```

**cmd.exe** (no per-directory hook -- see the table above; this always runs
the bootstrap interpreter, never a project venv)

```bat
if defined BOOTSTRAP_PROJECT_PYTHON (
    set "PYTHON_BIN=%BOOTSTRAP_PROJECT_PYTHON%"
) else if defined BOOTSTRAP_PYTHON (
    set "PYTHON_BIN=%BOOTSTRAP_PYTHON%"
) else (
    echo requires bootstrap ^>= 0.120.0 1>&2 & exit /b 1
)
"%PYTHON_BIN%" -m pytest
```

**Python, via `os.environ`** (a script that needs to launch a Python
subprocess rather than being launched as one)

```python
import os
python_bin = os.environ.get("BOOTSTRAP_PROJECT_PYTHON") or os.environ["BOOTSTRAP_PYTHON"]
```

Must read when a project or machine should opt out of interpreter detection, rc/registry persistence or the shell hook, or a PowerShell terminal lacks BOOTSTRAP_PROJECT_PYTHON: [python-interpreter-opt-outs.md](python-interpreter-opt-outs.md).

Must read when a terminal sees neither interpreter name (zsh on Linux, login-only bash, pwsh off Windows), when a mid-session cd to another project keeps the starting project's values, or when asking why there is no `${python}` manifest variable or why the SessionStart hook writes the names: [python-interpreter-gaps-and-rationale.md](python-interpreter-gaps-and-rationale.md).
