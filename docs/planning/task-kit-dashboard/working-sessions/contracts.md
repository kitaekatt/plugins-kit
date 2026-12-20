# task-kit working sessions: contracts

Part of the [task-kit working sessions implementation plan](../working-sessions-plan.md).

The "Contract changes" section is the design as built in task-kit 0.13.0. The current contract is the task skill's [work-and-hand-off.md](../../../../plugins/task-kit/skills/task/references/work-and-hand-off.md) and [query-operations.md](../../../../plugins/task-kit/skills/task/references/query-operations.md).

## Contract changes

The prior ruling that the DASHBOARD changes no verb contract still holds: every verb change below
rests on the user's 2026-10-21 rulings, and the dashboard calls the library, not a verb.

**`work`**: exit codes, the validation gate and stdout (the initialization block) are
byte-identical. Added after a passing gate, inside a Claude Code subprocess only: the registration
(a write under `<task root>/.sessions/`, a publish) and stderr lines prefixed
`session:`:

- `session: registered <host id> on <task id> (session <first 8>); <publication outcome>`
- `session: also working this task: <host id> <state> <age> (session <first 8>)`, per other record
- `session: this session also holds <task id>[, ...]`
- `session: not registered: <reason>` -- exit stays 0, because the gate passed and work may proceed

**Hand-off (skill)**: a step between self-verify and the baton runs `task.py sessions release
<ref>` and relays its `session:` line in one sentence.
**`list`**: a task line with records gains a trailing ` [working: <host id> <state>[ <age>]; ...]`
after the title; the first four two-space fields are unchanged. `--format json|yaml` gain
`sessions` per task.
**`show`**: one `working: <host id> <state> (<checkout>, session <first 8>, since <time>)` line per
record, or `working: -`.
**`status`**: a `sessions:` block in the substrate.
**`sessions`** (the fifteenth verb): default lists records with states and this machine's pending
files (`--scope project|all`, `--format text|json`); `release <ref> [--all-local]`; `publish`.
Release is the only CLI way to end a record.
**Skill**: the work capability relays any `session:` line in one sentence; a `sessions` capability
routes "who is working on X".
**Handshake**: `task_hold.py` takes its PID and session id from decision 2; otherwise unchanged.
`find_session_process` stays as a shim emitting `DeprecationWarning` for two minor versions
(docs/reference/deprecation-policy.md).
**Plugin hooks**: `plugins/task-kit/hooks/hooks.json` gains one SessionStart hook with matchers
`resume` and `clear` (decision 7). task-kit ships no other hook.
**Dashboard**: each task row carries `sessions` (host id, state, age, checkout, short session id)
and a badge; the details list them. `held` is "runtime hold OR this machine's verified-running
record" (decision 12), with the reason naming the machine and how to release. Re-check reports and
never releases; there is no Release button. Unverified markers are tinted ("unverified" in title and
aria-label) and the details carry Dismiss (`POST /api/v1/sessions/dismiss`, decision 16). A
background `SessionsMaintainer` runs `sessions.reconcile` and publishes this machine's own file every
60 s. The snapshot revision covers records and states.
references/dashboard.md changes accordingly, including the blocked-run resolution flow
(`/task work`, fix, `/task hand-off`, then Re-check).

## Cross-cutting cases

- **One folder, several checkouts.** Records key on physical root plus stub; the inventory reads
  each physical root's `.sessions` once, as it assigns each physical task folder once.
- **Several sessions on one machine.** One file, many records; the root lock serializes
  read-modify-write; the repository lock serializes git work.
- **Windows.** `CLAUDE_PID` is documented for Bash and PowerShell tool commands; locks use `msvcrt`;
  host ids are lowercase for case-insensitive filesystems; the hook runs through `bash` as the
  shipped hooks do. Release gate in U7.
- **Tests run inside Claude sessions.** pytest inherits `CLAUDE_PID` and `CLAUDE_CODE_SESSION_ID`,
  so a test running `task.py work` would register real sessions and push. `tests/task-kit/conftest.py`
  removes both at import and redirects the data directory (guard: finding 8).
- **Dashboard runs.** Never register.

## Razor, write paths, directives (submit gates)

| Opinion | Verdict |
|---|---|
| Automatic commit, fetch, integrate and push of session records | Passes, so configurable: `sessions.record` (default `true`). Scenarios: tasks tracked in a project repository whose pushes start CI or whose branch is protected; a repository readable by people who should not see host names or transcript paths. `false` records nothing (finding 7: no undistributed state). |
| A registration survives harness exit until hand-off | Passes for a user who ends sessions without hand-off (registrations accumulate and stay listed); declined on the user's 2026-10-21 ruling. U7 adds a register entry in plugins/CLAUDE.md; the remedy is `/task hand-off`, `task sessions release --all-local`, or `sessions.record: false`. |
| Only this machine's verified-running record holds its dashboard | Follows from decision 12: no action is prevented by an unverifiable state. |
| Host id from the hostname | Not an opinion (an observed fact); `sessions.host` exists only to resolve a detected collision, which refuses registration with a message naming the key. |
| No heartbeat | Fails: the age is always shown. |

Write paths: `<task root>/.sessions/<host id>.yaml` is project-durable (task-kit's own durable task
root; reason in decision 1). The locks are user-scoped. None derives from a
script's location. Directives: the added skill lines (relay `session:` lines; run release before
the baton) are true, claim no authority, and keep the user informed. No worktree text. No
cross-plugin import.
