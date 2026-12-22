# Bootstrap Engine Stamp Files

### Stamp files (`stamps.py`)

Bootstrap keeps several small string-valued **stamp** files -- the cooldown epoch (`cooldowns/last_run_epoch.<sha1-of-cwd>`), `last_version` (engine + per-plugin), and `engine_ran_version`. `bootstrap_lib/stamps.py` consolidates them behind one API with **one atomic-write convention** (mkstemp + `os.replace`, via `atomic_write`) and **one missing-file convention** (`read` returns the caller's default; never raises). It is generic over **scope** (`global_stamp` in the data dir, `plugin_stamp` in a plugin's data dir, `project_stamp` keyed by sha1-of-cwd) and **value** (an opaque string the caller parses -- epoch int, version string); it bakes in no "timestamp" semantics.

**mtime is explicit on purpose.** The cooldown stamp's mtime is load-bearing -- the shell's `-nt` registry-bypass gate compares it -- so a cooldown *skip* must never refresh it. The module therefore never touches mtime on `read`; only `write` advances it (`Stamp.mtime()` exposes the value, e.g. for the Python-side mirror of the gate). The Python cooldown helpers (`_clear_project_cooldown` / `_restamp_project_cooldown`) route through `project_stamp` while preserving their exact prior behavior (same path, "skip doesn't restamp").

**bash/Python path-convention boundary.** The cooldown stamp is *also* read and written by `session-bootstrap.sh` (it runs before Python is available, so it can't call this module). bash and Python share the **path convention** -- `cooldowns/<name>.<sha1-of-cwd>` -- not a single function. `project_stamp()`'s layout must stay in lockstep with the shell's `_COOLDOWN_FILE` construction; there is intentionally no cross-boundary shared implementation, only a shared format. The bash `-nt` gate is left as-is.

**`engine_ran_version` and the harvest.** At the end of every completed non-console pass the engine advances the global `engine_ran_version` stamp to its running `version`, never backwards (see the monotonic rule below) -- the loop guard for the single-session update protocol (see [plugin-reload-lifecycle.md](plugin-reload-lifecycle.md#single-session-update-protocol-the-harvest)). The `UserPromptSubmit` harvest (`bootstrap_lib/harvest.py`) compares it against the installed bootstrap version and, when strictly behind, launches the new engine by its real `installPath` so a published bootstrap update converges in one session instead of two restarts.

**The stamp is monotonic.** The write is `max(stored, own_version)` by semver, not an unconditional overwrite. An OLDER engine completing a pass must never regress the stamp: under rapid restarts a resident old engine can win the single-instance lock while the newer harvest-launched one stands down, and a regressing write there re-opened the update as un-run *after* the harvest marker had already been consumed. An empty or unparseable stored value counts as `(0, 0, 0)`; equal versions still rewrite (idempotent).

**`last_version` and the self-transition line.** Step 2b compares the running engine's `version` against the global `last_version` stamp. Two rules keep that line honest:

- **Direction.** Only a genuine upgrade (`version > last_version` by semver) is an action entry, `updated: X -> Y`. The reverse direction -- an older binary running after a newer one, which is normal for a dev tree or an older resident session -- emits a **verbose-only ok** entry instead: `engine X ran (a newer Y ran previously -- dev tree or older resident session)`. Equal versions emit nothing. Reporting the reverse case as `updated: 0.62.0 -> 0.61.0` described a downgrade that never happened.
- **`--console` never writes it.** Console mode returns before the `engine_ran_version` stamp. Before 0.145.0 (see below) console mode reached the `last_version` write, so a dev-tree `--console` run left the two stamps inconsistent and manufactured a phantom transition on the next cache-engine pass. A plain `--console` run writes no `bootstrap.log`, no display file and none of the engine's own stamps. It is not read-only: it still refreshes marketplaces, installs and updates plugins, rewrites the registry and writes each plugin's own `last_version`. The same contract keeps a plain `--console` pass from writing the env gate stamp (`env_state.json`) and the fix queue: before 0.145.0 it ran the env phase and stamped the gate but skipped the queue step, so it could close the gate while the queue still held that origin's fixes. The console passes that write both are a `--fix-all` run and the re-check it spawns (`--recheck`; see `_pass_writes_queue_and_stamp`). The re-check rewrites the queue (no launch, no fix-all item) and stamps its origin, so a fix-all cycle leaves queue and stamp consistent.

**Log-section labels name the version they mean.** Bootstrap is the one plugin whose per-plugin log section carries the **registry** version (from `plugin_info.version`) while its other sections carry the **running binary's** version -- so one pass could emit two `bootstrap@X` headers with different `X` and no way to tell them apart. When the two differ, `_plugin_log_label` labels bootstrap's own section `bootstrap@<registry-version> (engine <running-version>)`. Other plugins are unaffected.

**The stale-restart notice stops once provisioning converges.** `_bootstrap_stale_advice` suppresses the "bootstrap was updated to X; restart to load it" notice when `engine_ran_version` is already `>=` the registry version: the new engine has completed a pass (via the harvest or an earlier restart), so a restart would only reload plugin *code*. The notice is kept while `engine_ran_version` is still behind.

**The harvest logs the version actually on disk.** `launch_new_engine` launches an `installPath`, not a version number. `read_path_version` reads that path's own `.claude-plugin/plugin.json`, and when it disagrees with the registry-claimed version the harvest's log line names both -- otherwise a mismatch (a half-written cache dir, a dev-tree repoint) is invisible and the status line reports a version that never ran.

**The harvest stands down in a claudx session.** `harvest.main` returns before any
trigger runs when `CLAUDE_PLUGIN_TEST` is set. Every trigger resolves its target
engine from `$HOME/.claude/plugins/installed_plugins.json` -- the production
registry -- so inside a session whose data tree is redirected it would detach the
cached engine against that redirected tree, and the cached hook's own stand-down
(a glob on its `.claude/plugins/cache` path) does not match an install path
spelled through a link. The working copy's SessionStart pass owns provisioning
there, so the harvest, the import-crash retry and the mid-session install
relaunch do not run in a claudx session.

**A nested `claude` child of a claudx session is a claudx session, or it is
refused.** `scripts/claude_plugin_test.py` exports `CLAUDE_PLUGIN_TEST`,
`CLAUDE_BOOTSTRAP_DATA_ROOT` and `CLAUDE_PLUGIN_TEST_DIRS` (the absolute
`--plugin-dir` directories joined with `os.pathsep`, in argument order). A child
inherits those variables but not the `--plugin-dir` flags, so without them it would
load the PUBLISHED plugins against the redirected data root.
`bootstrap_lib/claudx.py` is the one place that decides what a child gets:

- `nested_claude_args(child_env=None)` compares the child environment with the
  parent's (`os.environ`) on all three variables and raises
  `ClaudxPropagationError` when any differs, including a child that lost one or
  carries a different but well-formed directory list. After that check it
  validates the parent's list (absolute, each holding `.claude-plugin/plugin.json`,
  a data root present) and returns `["--plugin-dir", d, ...]` built from the
  PARENT's list. Outside claudx (neither side sets `CLAUDE_PLUGIN_TEST`) it
  returns `[]` and reads nothing else.
- `refuse_supervised(what, child_env=None)` raises under claudx. `claude --bg` and
  `claude respawn` run under a background supervisor whose environment and plugin
  flags are not carried over, so they are refused rather than started without the
  redirect.
- `contract_command(command, child_env=None)` is the form for a job's contract command: it leaves a
  command alone unless `command[0]` is the claude CLI, leaves session-less
  invocations (`--version`, `--help`, a management subcommand) alone, refuses
  `--bg` and `respawn`, and otherwise inserts the flags after the executable.

Callers import the module lazily, only when `CLAUDE_PLUGIN_TEST` is set, so a
production code path never touches it and no `requires_bootstrap` floor moves.
The wired sites live in the llm-kit library (`ClaudeCliBackend`, the job runner's
`run_contract`, and the pipeline driver's `ClaudeCli.launch_bg` and
`ClaudeCli.respawn`), audited in katsoft-libs. `tests/repo-scripts/test_nested_claude_sites.py` lists the Python
code sites in `plugins/` that match its patterns for resolving or starting
`claude` (shell, JS and `.cmd` launchers are not covered) and fails
on one that is neither wired nor an anchored exemption (a `--version` probe, a
`claude plugin` operation, a stop/rm/logs/agents call, the `--bg -p x` usage-error
probe).
