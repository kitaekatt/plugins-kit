# The `bootstrap` command

A PATH command for inspecting Claude bootstrap passes and running a full pass
from a terminal.

## Terminal run scope

`bootstrap run` launches the same engine pass as the SessionStart hook and
`bootstrap codex-hook`: `engine/bootstrap_engine.py`, in `--console` mode.
The pass does everything a hook pass does, in the same order:

- self-setup and registry repair;
- every declared marketplace refresh, including bootstrap's own
  `alwaysUpdate` entry, before any plugin version check (engine Step 3c-mkt);
- the four user/project layers, in ascending priority:
  1. `~/.claude/bootstrap.json`
  2. `~/.claude/bootstrap.local.json`
  3. `<working-directory>/.claude/bootstrap.json`
  4. `<working-directory>/.claude/bootstrap.local.json`
- plugin updates for declared (and self-registered) plugins, in the same pass
  that refreshed their marketplace;
- env.json personalization and every installed plugin's own manifest.

Missing layer files are skipped. Later conflicting values win under shared
manifest merge rules. A layer that fails to parse is reported as a failure.

The project directory is the exact working directory, with no parent or Git-root
search. From `/`, the project candidates are `/.claude/bootstrap.json` and
`/.claude/bootstrap.local.json`; user requirements still apply.

The command prints the engine tree and each candidate layer's presence, then
streams checks and actions through the shared recorder.

A terminal pass differs from a hook pass only where it must:

| Terminal pass | Why |
|---|---|
| Console output; no `bootstrap.log` writes, engine version stamps (`last_version`, `engine_ran_version`), pending display file, or fix-all queue | The terminal is the display; the version stamps drive the next session's update handling |
| Not throttled by the cooldown and does not consume it; only an engine stand-down on a held lock clears the project's cooldown, as a hook pass's stand-down does | It is the explicit request for a pass now |
| `--project-key _global_`: the per-project interpreter record is neither read nor written | The record is keyed by the hook's hash of Claude's cwd, which a terminal cwd cannot reproduce |
| No user Codex hook is installed | A console pass does not install the user-level hook; project legacy cleanup may still run |
| Waits for a held lock, then runs its own pass, instead of attaching; exits 2 if the other pass still holds it after `RUN_WAIT_SECONDS` | A running pass may have a different project scope |
| Exits 1 when the pass reports failures (`--exit-status`) | A hook pass always exits 0 so a defect cannot block a session |
| stdin is closed | A manifest command or custom script cannot prompt on, or hang on, the terminal |

[bootstrap-cli-project-only.md](bootstrap-cli-project-only.md). Must read when running `bootstrap run --project-only` or preparing a fresh worktree for a headless agent.

## Invocation

```bash
bootstrap                 # report; follow a running lifecycle pass to completion
bootstrap --json          # non-blocking machine-readable status
bootstrap run             # run the full pass now for the working directory
bootstrap run --verbose   # accepted; a console pass is already verbose
bootstrap run --project-only  # only the project layers and project venv
bootstrap codex-hook      # synchronous full pass + Codex SessionStart JSON
bootstrap reset           # clear this project's next-session throttle
bootstrap reset --all     # all projects; --status and --project also supported
bootstrap install-hook    # administrator: write the ensure-bootstrap hook here
bootstrap python          # print the project interpreter for the cwd
bootstrap python --engine # print the interpreter this lever runs under
bootstrap --help
```

Bare `bootstrap` and `bootstrap --json` also print `BOOTSTRAP_PYTHON=<value>`
and `BOOTSTRAP_PROJECT_PYTHON=<value>` for the current working directory,
before any blocking follow of a running pass -- which interpreter this lever
itself runs under, and which interpreter a project call from this directory
would resolve to right now. For an opted-out project the second line reads
`BOOTSTRAP_PROJECT_PYTHON is not set (...)`.

## The `python` subcommand

`bootstrap python` prints one path: the project interpreter for the current
working directory, by the rule the terminal resolvers apply (see
references/python-interpreter.md). Walking up from the directory, the first
directory that either opts out (`"project_python": false` in its
`.claude/bootstrap.json` or `bootstrap.local.json`; never read at the home
directory, whose file is the user layer) or holds a venv decides. Then: no
value for an opted-out project; else an activated `$VIRTUAL_ENV`; else that
venv; else the bootstrap interpreter. For an opted-out project it prints an
empty line and exits 1, so `"$(bootstrap python)"` never runs a guessed
interpreter.

It does **not** read the per-project record file the engine writes: the CLI
cannot reproduce the SessionStart hook's project key from a native working
directory, so this is a fresh resolution every time, not a cache lookup.
`bootstrap python --engine` prints only the interpreter this lever runs
under (the value `BOOTSTRAP_PYTHON` has inside a pass it launches), skipping
project detection entirely.

The resolver is `bootstrap_lib.interpreter_env` itself (`walk_opted_out` and
`default_project_python`), imported rather than re-implemented;
`bootstrap_lib` is stdlib-only, so the lever still runs before the engine's
own dependencies exist.

`bootstrap install-hook` writes the project SessionStart hook that installs or
updates bootstrap on machines that lack it. It is documented, with its
opt-out, in fleet-management.md.

`bootstrap codex-hook` is the runtime command used by the guarded user-level
Codex adapter that normal bootstrap installs in `$CODEX_HOME/hooks.json`
(default `~/.codex/hooks.json`). It is not a separate hook-installation step.
A clean non-console pass first uses the existing Codex CLI detector; when
Codex is not available, it skips user-hook installation. Every pass strips
bootstrap-owned entries from the project's legacy `.codex/hooks.json`.
The command reads SessionStart JSON from stdin, uses its existing `cwd`, and
runs the full engine synchronously. A duplicate `session_id` is a quiet no-op.
On Windows, the generated `commandWindows` value is a one-line
`cmd.exe /d /c` wrapper that calls `bootstrap.cmd` from PATH, then the quoted
`%USERPROFILE%\\.local\\bin\\bootstrap.cmd` fallback. If bootstrap is absent,
the generated guard exits 0 without output. A changed user hook is announced as
requiring one `/hooks` trust review.

## Running passes and exit codes

The terminal pass uses the shared single-instance lock. If another pass is
running, `bootstrap run` waits for it to finish, then runs its own pass. It
never attaches to that pass: its project may differ. The engine also checks the
lock atomically to cover a race after the initial probe, and exits 2 when it
stands down (`--exit-status`); `bootstrap run` then waits again. It exits 2 when
the other pass is still running after `RUN_WAIT_SECONDS` (30 minutes).

Bare `bootstrap` retains its status-and-follow behavior. `bootstrap --json`
always returns immediately. The status probe reads the lock without acquiring
or clearing it.

| Form | Exit code |
|---|---|
| Bare `bootstrap` | 0 whether idle or running |
| `bootstrap run` | 0 on a clean pass; 1 when the pass reports failures or crashes |
| `bootstrap run`, still busy after `RUN_WAIT_SECONDS`, engine refused its arguments, or ambiguous marketplace | 2 |
| `bootstrap run`, missing plugin tree | 2 |
| `bootstrap reset` | The delegated reset script's exit code |

## Cooldowns and records

`bootstrap run` neither consumes nor advances the SessionStart cooldown (an
engine stand-down on a held lock is the one exception: it clears the project's
cooldown, as a hook pass's stand-down does), and it
does not write the engine version stamps. Because the cooldown does not throttle
it, it is the way to force a pass now: for example, to apply a plugin version
published since the session started. `bootstrap reset` delegates to
`bootstrap-reset-cooldown` to clear the cooldown and session guard for the next
genuine Claude session.

The CLI creates an `events.watch` marker while tailing and removes it afterwards.
The recorder retains console events in `bootstrap_events.jsonl`. Bare status
attaches at the current end of the event stream without replaying older output.

[bootstrap-cli-profile.md](bootstrap-cli-profile.md). Must read when running `bootstrap profile` or one of its verbs (set, clear, status, choices, apply, clear --all), or reading their JSON or exit codes.

[bootstrap-cli-discovery.md](bootstrap-cli-discovery.md). Should read when `bootstrap` picks the wrong engine or data directory, needs BOOTSTRAP_MARKETPLACE, or does nothing in cmd.exe or PowerShell.
