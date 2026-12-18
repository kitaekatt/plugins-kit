# task-kit working sessions: format, lifecycle and publication

Part of the [task-kit working sessions implementation plan](../working-sessions-plan.md).

Every section of this file is the design as built in task-kit 0.13.0. The current contract is the task skill's [work-and-hand-off.md](../../../../plugins/task-kit/skills/task/references/work-and-hand-off.md) and [query-operations.md](../../../../plugins/task-kit/skills/task/references/query-operations.md).

## File format

Written atomically (temporary file in the same directory, then `os.replace`), keys in the order
shown, records sorted by `(task, session_id)`; an unchanged set is never rewritten:

```yaml
_schema_version: 1
host: m5pro                    # equals the file name
machine: 3f9c0a1b7d2e4c55      # machine fingerprint (decision 2)
os_instance: macos             # macos | linux | linux-wsl | windows
sessions:
  - session_id: e4a0712e-91f0-4c7f-bdd5-61c7ea094a4a
    harness: claude-code
    task: beta-narrative-pipeline           # stub under this task root
    checkout: Afterplay2                    # basename of the project root it worked from
    transcript_path: ~/.claude/projects/<project slug>/e4a0712e-91f0-4c7f-bdd5-61c7ea094a4a.jsonl
    registered_at: "2026-10-21T18:04:11Z"
    process:
      pid: 46063
      created: 1792613951.174184            # macOS and Windows stamp
      # Linux adds boot_id and start_ticks, which are the compared stamp there
      recorded_at: "2026-10-21T18:04:11Z"   # registration or resume refresh
dismissed:                      # optional; omitted when empty
  - host: 5090w                 # the dismissed record's file
    session_id: 7b1c0d52-0000-4000-8000-000000000000
    registered_at: "2026-10-20T09:00:00Z"
    dismissed_at: "2026-10-21T18:10:00Z"
```

- No absolute paths. `checkout` is display only; records match tasks by physical task root plus
  stub, so plugins-kit, plugins-kit2 and plugins-kit3 (one physical `dev/tasks`) agree.
- `dismissed:` lists tombstones, written only by the dismisser into its own file; records sort by
  `(host, session_id)`. Semantics: decision 16.
- An empty set is `sessions: []`; the file is never deleted.
- A file that does not parse or validate is reported by every reader as a `note:` naming the file
  and the reason, and its records are ignored. Its owner refuses to overwrite it.

No machine-local session index and no publish log (decision 17). Only OS locks stay local, in the
user-scoped data directory (`${CLAUDE_BOOTSTRAP_DATA_ROOT:-~/.claude/plugins/data}/plugins-kit/task-kit/sessions/locks/`),
taken per physical root and per repository, never nested out of that order.

## Record states

| State | Condition | Shown as |
|---|---|---|
| `running` | file owned by this machine (fingerprint), the process stamp matches a running process | `m5pro running (Afterplay2, 2h)` |
| `not running` | file owned by this machine, no process matches the stamp; kept (decision 3) | `m5pro not running (registered 2d ago)` |
| `unverified` | another machine's file | `5090w unverified (registered 3h ago)`; tinted marker, "unverified" in title and aria-label, dismissable |
| reserved: `confirmed running`, `confirmed not running` | answered by the owning machine's task-kit service | not built ("Future direction") |

Only `running` holds a task (decision 12). A record on a closed, archived or absent task is shown with that fact (`... on a closed task`)
until its owner's next write drops it (decision 11).

## Lifecycle

**Register** (`task.py work <ref>`, after the gate). Nothing happens when `CLAUDE_CODE_SESSION_ID`
is unset (not a Claude Code subprocess). Inside a dashboard run (`TASK_KIT_AGENT_DEPTH` set):
`session: not registered` (the dashboard shows its runs, and a run must not commit). With
`sessions.record: false`: `session: not registered: sessions.record is false`. Otherwise: resolve
identity; preflight the root (durable roots: git work tree, file not ignored, upstream present --
else `session: not registered: <reason>` and nothing written); take the root lock; apply decision 5 and drop this machine's
records on closed, archived or absent tasks and dismissed records; add or refresh the record; write; release the locks; publish.

**Release** (`task.py sessions release <ref>`, the hand-off step). Removes this machine's records
for the task whose session id or process stamp is the caller's; `--all-local` removes every record
this machine holds for the task. Publish after the write.

**Resume refresh** (decision 7). The hook finds this machine's records for
`CLAUDE_CODE_SESSION_ID` in the task roots' session files, updates their stamp and `transcript_path`,
and publishes; with no matching record it writes nothing. A forked session (`--fork-session`, source `fork`) gets a fresh
id and registers through `/task work`.

**Clear re-key** (decision 7). With the calling process's stamp S and the post-clear id N, the hook
rewrites, under each root lock, every record of this machine whose stamp is S to session id N, then
publishes; with no such record it writes nothing. Each step is idempotent, so a re-run after an
interruption completes the move, and the root files are the truth throughout. Resuming the
conversation from before the `/clear` afterwards finds no records under its id (they moved to N)
and registers again through `/task work`.

**Dismiss and reconcile.** `sessions.dismiss` writes a tombstone into the dismisser's own file
(decision 16). `sessions.reconcile` runs on the owner: it drops dismissed records and closed,
archived or absent ones, and drops the dismisser's tombstones whose target is gone, then publishes
its own file.

**Interruption.** A session that ends without hand-off leaves its registration in place, shown as
`not running` on its own machine and `unverified` elsewhere, until a human releases or dismisses it (per the
ruling, that is on the human).

## Git publication

`session_publish.publish(repo)` holds the per-repository lock, runs every git command with
`GIT_TERMINAL_PROMPT=0`, stdin closed, 20 s bounds on network commands and 30 s on local ones, and
makes at most 3 network attempts within 60 s.

First, before any network access (R2-1): commit each of this machine's session files in the
repository that differs from HEAD -- `git add -- <file>` only when untracked, then
`git commit -q -m "task-kit sessions: <host id>" -- <files>` (pathspec commit; other staged content
is left alone). A commit failure stops here (`not committed`). From this point the record is
committed whatever the network does. Then each network attempt:

1. `git fetch` the upstream. A failure stops (`not published: fetch failed`).
2. If any local-only commit (merge-base..HEAD) touches a path that is not this machine's session
   file: stop, `not published: unpushed commits outside this machine's session records`.
3. If HEAD is an ancestor of upstream: `git merge --ff-only`. Else, if upstream has commits HEAD
   lacks: `git merge --no-edit -q <upstream>`. Because the record commit comes first, a branch that
   was behind is integrated by a merge commit rather than a fast-forward; that is the cost of never
   leaving a record uncommitted. Content conflicts cannot occur, because this machine's commits
   change only its own files and no other writer changes those; a merge git refuses to start
   (uncommitted edits on incoming paths) leaves no merge state and is reported; a merge that stops
   with conflicts anyway is aborted (`git merge --abort`) and reported.
4. If the net diff `git diff --name-only <upstream> HEAD` is non-empty and names only this
   machine's session files: `git push -q <remote> HEAD:<upstream branch>`. A non-fast-forward
   rejection starts the next attempt; any other failure stops.

| Situation | Outcome |
|---|---|
| durable root not a git work tree, file ignored, no upstream | registration refused before any write |
| `tmp` root | `local only: tmp is machine-local` (no git) |
| in step | `published` |
| behind upstream | merge (record commit first), push -> `published` |
| another machine pushed first | retried: fetch, merge, push -> `published` |
| retries exhausted | `registered on this machine; committed; not published after 3 attempts: <last git line>` |
| offline, auth failure, fetch timeout | `registered on this machine; committed; not published: fetch failed: <line>` |
| fast-forward or merge refused (local edits on incoming paths) | `registered on this machine; not published: <line>` |
| unpushed commits by others | `registered on this machine; not published: unpushed commits outside this machine's session records` |
| commit fails (`index.lock` held, a commit hook) | `registered on this machine; not committed: <line>` |

Every "not published" line ends with "other machines cannot see it until this machine's next
publish (`task sessions publish`)". The file is a whole-state snapshot, so any later publish carries
everything earlier ones missed. Pending files are derived, not recorded: this machine's session
files that are uncommitted or differ from upstream after the last fetch.
