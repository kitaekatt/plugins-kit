# Bootstrap Engine Project Steps

### Step 3c-pull: `project_git_pull` -- safe fast-forward of the project checkout

Runs immediately after the layered manifest loads and before every other
project phase, when the merged layers declare `project_git_pull`, the engine
has a `--project-dir`, and no layer failed to parse. Implementation:
`bootstrap_lib/project_git_pull.py` (the checks and outcome codes) and
`engine._process_project_git_pull` (the entries). Running first is the point:
`tools`, `git_config`, `project_venv`, `project_npm` and the project's
check/fix entries all see the updated tree in the same pass, and a moved HEAD
reloads the layered manifest so a changed `.claude/bootstrap.json` applies
too. `bootstrap run` runs this same engine step.

Every outcome of an attempted pull is a quiet (always-logged) entry with its full diagnostics. A declaration with `enabled: false` is an ok entry, logged only in verbose mode or with `log_success_checks`; a malformed declaration is an action entry plus a failure. An
update or a blocked update also yields one notice line, rendered at Step 4d
through the same `<label> notice` section as the reload advisory -- but not
gated by `notify_reload_needed`, because the user opted in and a blocked update
they never hear about is the failure the feature prevents. The notice is an
`Entry` whose authored short label is its full text, so the collated-width
limit cannot cut the classification off. Only a malformed declaration is a
failure dict; a blocked update never is. The outcome table and the gate
contract: manifest-reference.md, `project_git_pull`.

### Step 3c-mkt: marketplace barrier -- every refresh before any version check

`engine._marketplace_barrier` settles every `marketplaces[]` entry of the
pass before the first plugins phase runs: the layered manifest's entries,
then each enabled plugin manifest's, in bootstrap-first, marketplace,
alphabetical order (`_plugin_sort_key`). The Step 4 shared-library dependency
reordering does not apply here. Bootstrap's own
`alwaysUpdate` entry for its marketplace is one of them. It runs after
self-setup, registry repair and Step 3c-pull, and before Step 3c processes
the layered manifest.

The barrier exists because, without it, the layered plugins phase (Step 3c)
compares installed versions against a marketplace clone that Step 4 refreshes
only afterwards: a published update reports "up to date" and applies one
pass late, by the SessionStart hook, `bootstrap codex-hook` and
`bootstrap run` alike. The barrier ensures one pass refreshes the clone and
updates the plugin.

Rules the barrier keeps:

- **Same order, same pin precedence.** The manifests use the bootstrap-first,
  marketplace, alphabetical order (`_plugin_sort_key`) that the in-order
  phases use before shared-library dependency reordering, so a layered `pin`
  still wins over a plugin manifest's `alwaysUpdate`
  (`_pinned_marketplaces_this_run`).
- **Tools before marketplaces.** Without a resolvable `claude` CLI the
  barrier does nothing. On a fresh extension-only machine the CLI arrives
  through bootstrap's own `tools` phase in Step 4, and each manifest's
  marketplaces phase then runs in its normal Step 4 order.
- **Once per pass.** A marketplace the barrier processed is recorded in
  `_marketplace_pass["settled"]`; a later marketplaces phase logs
  `settled earlier this pass` for it instead of fetching again or reporting a
  failure twice. A plugin that Step 3c installs mid-pass is not in the
  barrier's plugin set, so its manifest's marketplaces run in order in
  Step 4b.
- **Pass-wide unusable set.** A marketplace the barrier could not add, with
  no clone on disk, is recorded in `_marketplace_pass["unusable"]`. Every
  later plugins phase skips installs from it, whichever manifest declares
  the plugins.
- A plugin manifest that fails to parse, is not an object, or whose
  `requires_bootstrap` this engine does not meet is skipped by the barrier;
  its Step 4 processing reports it. Barrier entries appear in bootstrap's
  own section, prefixed `config:` or `<plugin>:`.

`_main` resets `_marketplace_pass` on entry and exit. Regression tests:
`tests/bootstrap/test_marketplace_barrier.py`.

### Step 3c1: interpreter export, persistence, and shell integration

Two environment variables, `BOOTSTRAP_PYTHON` and `BOOTSTRAP_PROJECT_PYTHON`,
are exported at three points in a pass rather than one, because the correct
value changes as more is learned: (1) immediately after the pass begins --
`BOOTSTRAP_PYTHON` set to this process's own interpreter, and
`BOOTSTRAP_PROJECT_PYTHON` to the normative resolution rule's answer with no
manifest knowledge yet (a `--project-dir` is known, but not yet whether the
project declares `project_venv` or opts out of detection via
`project_python: false`); (2) here, at
Step 3c1, immediately after the layered manifest loads and before
`_process_manifest` runs, so that pass's `tools[].check`/`install` commands
see the manifest-aware value; (3) after the `project_venv` step (3d)
completes, the VERIFIED interpreter is exported and the per-project record
under `<data_dir>/project_python/<key>` is written (or removed, if this pass
resolved to the bootstrap interpreter for a project that previously had a
record) -- the record is what lets a throttled session's SessionStart hook and
the always lane answer correctly without loading the manifest themselves.

Persistence and the shell hook are also decided here, from the layered
`interpreter_env` key (`persist`, `shell_hook`; both default `true`, read
from user layers only): `persist` runs `BOOTSTRAP_PYTHON` through the same
`env_vars` machinery as any other persisted variable (rc files, the Windows
registry), but only when the deterministic standalone interpreter exists and
is executable -- a venv or fallback interpreter is never persisted
machine-wide. The first successful persist on a machine displays one
discoverability line; steady state is a verbose ok entry. `shell_hook` calls
`shell_hook.ensure(...)`, which copies the shell templates into the data
directory and adds (or, when disabled, removes) the rc line / PowerShell
profile line that keeps `BOOTSTRAP_PROJECT_PYTHON` current per directory in a
terminal -- see references/python-interpreter.md for what each does and does
not cover. Both steps are skipped entirely, with a verbose note, under test
isolation (`BOOTSTRAP_SKIP_SHELL_INTEGRATION`) or a redirected data root
(`CLAUDE_BOOTSTRAP_DATA_ROOT`), and when the layered manifests themselves
failed to parse -- a broken layer must never silently drop a user's opt-out.

Full contract: references/python-interpreter.md.

### Step 3d4: `links` -- project links to ignored paths

Runs once per pass, directly after Step 3d3 in `_pass_project_npm_and_links`.
Implementation: `bootstrap_lib/project_links_check.py` (declaration reader,
side-effect-free check, fixer) plus `bootstrap_lib/engine.py::_run_project_links_check`
(owns every message). Declarations are read from `<project>/.claude/bootstrap.json`
only; the merged `links` value is passed in solely to report a declaration made
in another layer as ignored. Check, fix and re-check follow Step 3d3: the fixer
re-runs the check first (the check/fix window is closed), and the engine
re-checks after the fix, so only an `ok_same` re-check is logged as `created`.
Field semantics and statuses: `manifest-reference.md`, "`links`".

### Step 4e: Codex user SessionStart adapter

After all automatic work completes, `_run_codex_hook_setup` always removes
bootstrap-owned entries from the project's legacy `.codex/hooks.json`. On a
clean non-console pass, it also uses `bootstrap_lib.codex_detection.detect_codex()` and,
when Codex is available, merges one guarded `SessionStart` hook into the
user-level `$CODEX_HOME/hooks.json` (default `~/.codex/hooks.json`). The user
directory may be a symlink; `hooks.json` itself is never followed when it is a
symlink. Foreign hooks are preserved and concurrent merges use the existing
lock plus an atomic replacement.

The generated matcher covers `startup` and `resume`. Its stable command first
looks for `bootstrap` on PATH, then `$HOME/.local/bin/bootstrap`, and exits 0
silently when neither exists. The Windows command is a one-line
`cmd.exe /d /c` wrapper that appends `%USERPROFILE%\.local\bin` to PATH, looks
up `bootstrap.cmd` with `where`, and calls it, or exits 0 silently when the
lookup fails. It embeds no double quotes inside the wrapper, because Windows
PowerShell 5.1 re-parses the string and mangles them; `set` takes the rest of
the line, so a profile path with spaces still works. A newly written or changed user hook tells the user to
review the new hook once with `/hooks`.

`bootstrap codex-hook` reads SessionStart JSON from stdin and uses its existing
`cwd`, falling back to the process directory. It runs the full engine
synchronously and emits the normal Codex `SessionStart` JSON response. A
`session_id` marker under bootstrap's data directory makes a duplicate legacy
and user-hook invocation a quiet success. The engine remains bounded below
the hook's 300-second timeout.
