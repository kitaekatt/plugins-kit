# task-kit working sessions: units, tests and release

Part of the [task-kit working sessions implementation plan](../working-sessions-plan.md).

## Implementation units

Paths are relative to `plugins/task-kit/skills/task/scripts/` unless they start with `plugins/`,
`tests/` or `docs/`. Each unit runs its targeted tests (`uv run --extra dev pytest
tests/task-kit/<file> -v`) and shows each listed check failing first.

Library API (fixed so U4, U5 and U6 depend on U2/U3 only):
`sessions.register(identity, machine, project_root, ref)`, `sessions.release(identity, machine,
project_root, ref, all_local=False)`, `sessions.refresh(identity, machine, transcript_path)`,
`sessions.rekey_after_clear(identity, machine)`, `sessions.read_root(task_root, machine)` (records
with states and notes), `sessions.dismiss(...)`, `sessions.reconcile(...)`;
`session_publish.preflight(task_root)`, `session_publish.publish(repo_root, machine)`,
`session_publish.pending(repo_root, machine)`. Dashboard route `POST /api/v1/sessions/dismiss`;
background `SessionsMaintainer` (60 s reconcile and publish of its own file).

| Unit | Scope | Owns | Depends on |
|---|---|---|---|
| U0 probe (e6b51a76) | With a scratch plugin carrying only SessionStart hooks that log their input and environment: start a real session; record `CLAUDE_CODE_SESSION_ID`, `CLAUDE_CODE_BRIDGE_SESSION_ID` (if set), `CLAUDE_PID` and `transcript_path`; exit; repeat after `claude --resume <id>`, `claude --continue` and `claude --resume <id> --fork-session`; compare; then `/clear` inside a session and confirm the SessionStart source `clear` carries a different id while `CLAUDE_PID` is unchanged. Record the SessionStart `source` and `session_id` in each case, whether an `async: true` plugin SessionStart hook completes in an interactive session, and `CLAUDE_PID` ancestry from Git Bash and PowerShell on a Windows fleet machine (ssh). Settles the two session hypotheses; if the session id does not survive a plain resume, decision 7 is dropped. | `docs/reference/claude-code-plugin-platform.md` (a "Session identity across resume, measured" section) | none |
| U1 identity (579b8d24) | `task_system/harness.py` (identity, ancestry, dashboard-run detection, transcript lookup); `task_system/machine.py` (host id, fingerprint, `os_instance`); `task_system/procstamp.py` (platform stamp; measures repeated-read stability per platform); `task_system/oslock.py` (OS file lock; `mutation.ProcessLock` delegates); `task_system/datadir.py` (resolver moved from `dashboard/state.py`, re-exported); handshake on the identity, with the shim | those five modules; `task_system/dashboard/{mutation,state,handshake}.py`; `task_hold.py`; `tests/task-kit/{test_task_harness_identity.py,fake_claude.py,conftest.py,test_dashboard_harness_hold.py,test_task_env_sanitized.py}` | none |
| U2 store (3bcba119) | format, validation, fingerprint ownership and collision refusal, per-session and per-root locks, states, register / release / refresh / clear re-key / dismiss / reconcile / drop-closed, reading every file of a root | `task_system/sessions.py`; `tests/task-kit/test_task_sessions_store.py` | U1 |
| U3 publisher (5150783d) | preflight, the attempt loop and its rules, pending detection, `publish.log` | `task_system/session_publish.py`; `tests/task-kit/{test_task_sessions_publish.py,git_remote_support.py}` | U1 |
| U4 CLI and skill (e45181cf) | `work` registration and `session:` lines (in `_cmd_work` after `state_ops.work` returns; `state_ops` untouched); `sessions` verb; `list`/`show`/`status`; docstring; SKILL.md (work relay, hand-off release step, `sessions` capability); the `sessions:` keys of `task.local.yaml` | `task.py`; `task_system/listing.py`; `plugins/task-kit/skills/task/SKILL.md`; `tests/task-kit/test_task_sessions_cli.py` and any task-kit test asserting list/show/status/work text | U2, U3 |
| U5 session-start hook (d95665c5) | `hooks.json` (SessionStart, matchers `resume` and `clear`, `async: true`); the bash 3.2/zsh-safe script (forced interpreter chain as in `plugins/presence-kit/hooks/stop/presence-stop.sh`; `task.py` re-execs into the venv), dispatching on the input's `source` | `plugins/task-kit/hooks/hooks.json`; `plugins/task-kit/hooks/sessionstart/session-start.sh`; `task_session_start.py`; `tests/task-kit/test_task_session_start_hook.py`; the allowlist entry in `tests/repo-scripts/test_python_invocation_standard.py` | U2, U3, U0 |
| U6 dashboard (283b4ec5) | inventory read of `.sessions` per physical root; task-row `sessions`; revision; `held` from registrations; Re-check reports only; dismiss route; `SessionsMaintainer`; badge and details | `task_system/dashboard/{inventory,snapshot,scheduler,server}.py`; `task_system/dashboard/static/{app.js,app.css}`; `plugins/task-kit/skills/task/references/dashboard.md`; `tests/task-kit/{test_dashboard_sessions.py,test_dashboard_inventory.py,test_dashboard_ui_contract.py,ui_harness.js}` | U2, U3 |
| U-noindex (landed as 38a1e497) | Remove the machine-local session index and `publish.log`; records are found from the root files only (decisions 16, 17) | `task_system/sessions.py`, `task_system/session_publish.py`, the hook script and their tests | U2, U3, U5 |
| U7 docs, Windows gate, release | register entry (plugins/CLAUDE.md: registration lasts until hand-off; the git-privilege entry extended to session publication); README; design doc section; version 0.13.0 in plugin.json and pyproject.toml; Windows smoke over ssh (or ship with Windows registration refused and say why); review; claudx smoke; publish | `plugins/CLAUDE.md`; `plugins/task-kit/{README.md,.claude-plugin/plugin.json,pyproject.toml}`; `plugins/task-kit/skills/task/design/task-system-design.md` | all |

Order: U0 and U1 in parallel; then U2 and U3 in parallel; then U4, U5 and U6 in parallel; then U-noindex; U7 last.

## Tests (each shown to fail by the stated revert)

1. Identity: a fake-Claude parent sets `CLAUDE_PID` to itself and runs a child through `bash -c`
   with `.claude/shell-snapshots` in its argv. The resolver returns the fake Claude; reverting the
   handshake to `find_session_process` returns the shell (red).
2. Identity refusals: `CLAUDE_PID` naming a non-ancestor; `CLAUDE_PID` unset with
   `CLAUDE_CODE_SESSION_ID` set; an unreadable machine id.
3. Machine: a same-name file with another fingerprint is refused for writing and read as foreign
   (revert the fingerprint check -> the foreign file is overwritten, red); a renamed host still owns
   its old file; the WSL rule with a faked kernel release; `sessions.host` override.
4. Stamp: a stamp 0.5 s off reads `not running` (revert to the 1.0 s tolerance -> `running`, red);
   a live sleeper reads `running`; a killed sleeper reads `not running` and its record is KEPT
   (revert: prune on death -> the record disappears, red).
5. Store: same-session refresh; same-process refresh when the clear hook did not run; a running
   other session is kept; a not-running other session is kept beside the new registration and
   reported; release by session id and by process stamp;
   `--all-local`; records on closed, archived or absent tasks dropped at the owner's next write;
   a dismissed record is dropped by its owner at the next write although its process is alive,
   and the tombstone is dropped once the target is gone but kept while a session file is unreadable;
   an unchanged set rewrites nothing; an invalid own file is not overwritten.
6. Publisher, against a bare remote and clones: offline first -- with the remote unreachable,
   `git status --porcelain -- <file>` is clean and `git log -1 -- <file>` shows the record commit
   (revert to fetch-before-commit -> the file is still modified, red); in step; behind then merged
   and pushed; two
   barrier-synchronized publishers on two clones both reach the remote (remove the retry -> one is
   missing, red); a racing upstream task-record commit is merged and the push succeeds; a local
   foreign commit blocks integration and push (remove the guard -> the foreign commit reaches the
   remote, red); exhausted retries name the last git line; ignored, non-git and no-upstream durable
   roots refuse registration with no write and no commit; `tmp` stays local; pre-staged unrelated
   content survives; the committed pending file from the offline case is delivered by a later
   publish.
7. `work`: stdout byte-identical with and without registration; each `session:` line; nothing
   without `CLAUDE_CODE_SESSION_ID`; refusal under `TASK_KIT_AGENT_DEPTH` and with
   `sessions.record: false`; exit 0 on a registration failure.
8. Read verbs never write: `list`, `show`, `status` and `sessions` leave the tree and the data
   directory byte-identical with `not running` and foreign records present.
9. Session-start hook: the real script with a fake interpreter that writes a marker -- no marker
   when this machine holds no matching record (revert the fast path ->
   marker written, red); with a matching record the stamp and `transcript_path` refresh; no write
   when the session holds no record; `hooks.json` shape; bash 3.2 constructs only. Scenario: one
   session registers two tasks, then `/clear` -> BOTH records move to the post-clear id
   (revert to re-keying only the record `/task work` touches -> one record keeps the old id, red);
   then exit -> both stay, `not running`; then resume of the post-clear id -> both refresh to the resumed
   process; then hand-off of one task releases only that one. The re-key is also interrupted after
   each phase and re-run to completion.
10. validate, list and the inventory ignore a dirty `.sessions` sibling (control: the same file
    inside the task folder trips validate).
11. Dashboard: one read per physical root across three checkouts; a verified-running
    local record holds the task (revert -> the scheduler starts a run, red); a not-running local
    record and a foreign record never hold; Re-check releases nothing; the dismiss route; the revision changes when a process dies;
    the background publish touches only this machine's files.
12. Environment guard: a child pytest started with `CLAUDE_PID` and `CLAUDE_CODE_SESSION_ID` set
    sees both removed (remove the conftest removal -> the child sees them, red).

## Release (U7)

Run the targeted files, then the task-kit directory serially; `git-kit:git-code-review` over the
range; Windows gate; `claudx --all` smoke in a scratch project whose `dev/tasks` is a clone of a
scratch bare remote (`/task work` on two tasks, confirm the records and their push; `/clear`,
confirm the re-key; exit and resume, confirm the refresh; `/task hand-off` of one, confirm the
release and its push); then
`uv run python scripts/publish.py --only task-kit`, and confirm that a real `/task work` in Afterplay produces a
pushed record in the tasks repository. `requires_bootstrap` stays 0.138.0.
