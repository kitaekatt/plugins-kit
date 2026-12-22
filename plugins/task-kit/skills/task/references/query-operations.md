# Query operations

Load the selected section for task discovery, field inspection, item menus, or
working-session registrations.

## list

Operation signature: `task.py list [--scope all|user|project|skill|file]
[--target X] [--status S] [--priority P] [--format text|json|yaml]
[--include-hidden] [--root PATH]`.

Default output has Open tasks and Deferred tasks sections. Open means active
or blocked. Deferred means purposefully on hold and intended to resume. A
local task with stored status `closed` is skipped after its `task.yaml` status
is read; the list does not validate or read its other files, and it does not
count closed tasks. Use `--status closed` to validate and list them. Each
section is a Markdown table
`| Stale | Pri | Session | Task | Summary |`, freshest task first:
- Stale: the newest file mtime in the task folder (`answers/` ignored; the
  system regenerates it), as hours under a day (`5h`) and whole days from 24
  hours (`2d`). `-` without a local folder (remote, archived).
- Session: the name of each session registered on the task (the last
  `customTitle` of its transcript, else the first 8 characters of its id), or
  `-` when unclaimed.
- Summary: the summary, else the title, cut at 70 characters.
Absent fields are `-`. Explicit `--status` prints one such table of the
matching tasks, including archived and other classifications. Invalid tasks
keep the one-line form with their first error.
List deduplicates by canonical path, validates each included task, and exits 0
when empty. Notes and summary warnings use stderr.

A task hidden until a later date (`task.hidden_until`, see core-contracts.md,
"Hidden until") is left out of every list and of review, the dashboard export
and the answers catalogs. `--include-hidden` lists it too, and its line ends
`(hidden until YYYY-MM-DD)`. JSON and YAML carry `hidden_until` and `hidden`
per task. A `--status` filter does not unhide a task. By-name verbs (show,
work, update, close, ...) work on a hidden task.

Text format preserves the line output. JSON and YAML emit listing projection
version 2: summary, summary source and state, answers and coverage, update
history, diagnostics, items, and sessions. A current orientation answer's
headline replaces `task.summary`. List never invokes inference or writes a
task folder. Documents are the registry; there is no stored master list.

JSON and YAML carry `last_update` (the date of the newest dated `log.md`
entry) and `last_activity` (`YYYY-MM-DD HH:MM`, which orders their tasks, the
`--scope all` projects and review); summary-maintenance entries do not count.
Summary staleness comes from a fingerprint of the task material. With no
`--status`, JSON and YAML omit archived tasks and local closed tasks, and,
without `--include-hidden`, hidden tasks.

Should read when writing a `log.md` entry by hand: [handoff-log-md.md](handoff-log-md.md).

A task with registrations shows their session names in the Session column.
JSON and YAML carry `sessions` per task. List only reads them.

`--scope all` scans direct, non-hidden project directories under each parent
in `~/.claude/task.local.yaml`'s `project_directories`. Entries may be absolute
or contain `${NAME}` / `%NAME%` environment references. Without configured
parents, DEVROOT is the single parent. With neither, the command errors and
names both options. Each project contributes tmp and dev/tasks; physical task
folders reached through shared links are emitted once under the shortest
project name.

Project and user scopes enumerate TASK ROOTS: folder crawl over tmp and
dev/tasks plus task_list references in markdown directly under those roots,
excluding parked `archived-tasks`. They do not crawl the whole project tree,
where examples are indistinguishable from live blocks. Reach a task_list in a
specific document with `--scope skill <name>` or `--scope file <path>`.

## show

Operation signature: `task.py show <ref> [--root PATH]`.

This is a pure task.yaml field read with no inference. An unresolvable ref or
unreadable local folder exits non-zero with a reason (archived, orphaned, or
remote). Output ends with one
`working: <host> <state> (<checkout>, session <id>, since <time>)` line per
registration, or `working: -`.

## items

Operation signature: `task.py items <ref> [--state S] [--priority P]
[--root PATH]`.

Requires an explicit ref and reads plan.md's `task_items` unit. It prints one
parseable `id  state  priority  title` line per item (absent priority `-`),
sorted by priority then block order. `--state` and `--priority` filter; states
are `available`, `in-flight`, `blocked-user`, and `deferred`. Empty output is
success. Block findings use stderr notes; validate is the findings gate.

An unresolvable ref or missing local directory exits non-zero with a reason.
Archived, orphaned, or remote refs may have no locally readable directory.

This answers "what else can I work on in this task?" For "what tasks are open
here?", use list. A pre-contract folder prints a note naming the one-time
conversion procedure.

Item edits are plan.md edits; there are no item CLI flags. Add, remove, or
re-state items by editing the block during update rotation. Completion is
REMOVAL from the block, and the block is the only place open work may live.

## sessions

Operation signatures:

- `task.py sessions [list] [--scope project|all] [--format text|json]
  [--root PATH]`
- `task.py sessions release <ref> [--all-local] [--root PATH]`
- `task.py sessions handoff <ref> [--handoff-ref REF --handoff-sha SHA]
  [--root PATH]`
- `task.py sessions publish [--root PATH]`

Work creates a registration; release or a `/clear` ends it. Harness exit, resume
and compaction do not; `/clear` does, because the cleared session no longer works the
task (the SessionStart `clear` hook releases every registration of that process). On
startup, resume, or compaction, the SessionStart hook names the held task
folders and prints one orchestrate render notice. The session can continue
without registering again. The record lives at `<task root>/.sessions/<host id>.yaml`, one file
per machine, committed and pushed with the task repository.

Only the writing machine can judge `running` or `not running`, using the exact
process stamp. Another machine reports `unverified`. Every display includes
record age.

Default list and `list` are read-only and offline. `release <ref>` removes the
calling session's registration and needs the Claude Code session; outside a
session, pass `--all-local` to remove every registration this machine holds
for the task. Both release forms publish. `publish` drains committed but
unpushed session files. A `not published` line means other machines cannot see
the change. When it names outside commits, commit and push the task root first.

A publish first commits this machine's changed session files (a pathspec
commit that leaves other staged content alone), then makes at most 3 network
attempts within 60 s. Its outcome ends the `session:` line:

| Situation | Outcome |
|---|---|
| `tmp` root | `local only: tmp is machine-local` (no git) |
| in step, behind upstream (merged, then pushed), or another machine pushed first (fetched, merged and pushed again) | `published` |
| commit fails (`index.lock` held, a commit hook) | `not committed: <line>` |
| another publish holds the repository lock | `not committed: another publish holds the repository lock ...` |
| offline, auth failure, fetch timeout | `committed; not published: fetch failed: <line>` |
| local-only commits touch files other than this machine's session records and answer files | `committed; not published: unpushed commits outside this machine's session records and answer files (...)` |
| fast-forward or merge refused, or stopped by conflicts and aborted | `committed; not published: <line>` |
| the push would carry other files | `committed; not published: the push would carry files outside ...` |
| push rejected for a reason other than the race | `committed; not published: push failed: <line>` |
| retries exhausted | `committed; not published after <n> attempts: <line>` |

Every `committed; not published` line ends with "other machines cannot see it
until this machine's next publish (`task sessions publish`)". The file is a
whole-state snapshot, so a later publish carries everything earlier ones
missed.

Use `handoff` for a user-requested hand-off. If the project sets
`task_kit.pre_handoff` to `"git-kit"` in `.claude/bootstrap.json`, give the
published continuation branch and exact commit. The task folder must match
its remote branch. The registration stays if Git Kit reports a blocker. See
[hand-off](hand-off.md#hand-off).

Release another session's registration only when the user asks. Work keeps a
not-running registration from another session and names the release command.
