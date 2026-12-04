# Work and hand-off

Load `work` for initialization and session registration. Load `refresh` only
when the user invokes it. Load `hand_off` only after the complete
user-invocation gate in the capability record passes.

## work

Operation signature: `task.py work <ref> [--init] [--root PATH]`.

### Step 1: validate and register

Run the work verb. It validates first: ANY error OR warning blocks, exits
non-zero, writes findings to stderr, and emits no initialization block. A
remote ref cannot be worked locally. A missing folder is a mistyped path: run
list rather than creating it. `--init` explicitly scaffolds and works a ref
the user meant to promote.

After the gate passes inside a Claude Code or Codex session, work registers
this session and publishes the record. A Claude Code session is named by
`CLAUDE_CODE_SESSION_ID` and its process by `CLAUDE_PID`; a Codex session by
`CODEX_THREAD_ID` and its nearest ancestor process named `codex`. The
`session:` lines print before the initialization block. A
`session: not registered: <reason>` line means the task is not claimed by this
session; tell the user before starting work. It commits this machine's file under the
task root's `.sessions/`, fetches upstream, and fast-forwards or merges it into
the checked-out HEAD and working tree. A merge stopped by conflicts is aborted.
It pushes only when the net upstream change is session files. It never
force-pushes, rebases, stashes, or switches branches. The setting
`sessions: {record: false}` in `~/.claude/task.local.yaml` disables recording.

## Statusline cell

When claude-ui-kit is installed, task-kit adds a cell at the far right of its status bar naming the task the session
works: the task folder name plus its status, for example `better-statusbar [active]`. `task.py work` writes a pointer
file `<task-kit data dir>/statusline/<session id>`; `sessions release` removes it. A bootstrap script copies
`statusline/segment.sh` to claude-ui-kit's `segments/99-task.sh` (the `99-` prefix sorts it last). The segment needs
`jq` (`BOOTSTRAP_BIN_JQ` overrides the probe; set but empty declares no jq) and shows nothing for a session with no
pointer. Compaction keeps the cell and the registration, because the session still works the task; the SessionStart
`compact` hook gives the compacted conversation one line naming each task folder it holds. `/clear` drops it: the SessionStart `clear` hook
releases every registration of the cleared session's process and removes its pointer, since the agent is no longer
working the task. `/task work` again registers it and restores the cell.

The setting `statusline: {cell: false}` in `~/.claude/task.local.yaml` turns the cell off (default true). On the next
bootstrap pass the installer removes a `99-task.sh` it installed and logs the removal; a `99-task.sh` it did not
install is left alone. An unknown key or a non-boolean value is a logged FAILED and changes nothing.

Registration adds `session:` lines on stderr without changing stdout or exit
status. Relay every line in one sentence. A `session: kept:` line names another
session's release command; run it only when the user asks. Registration lasts
until hand-off or a /clear releases it. Harness exit or crash does not end it; it appears
`not running` locally and `unverified` elsewhere.

### Step 2: invoke and dispatch immediately

On success the script prints ONE initialization block: a
`== task init ... ==` header, one `Skill(skill: "<name>")` line per required
skill, optional `agent_hint: <type>`, and a closing
`== then: start ... ==` directive.

Invoke EVERY emitted Skill line via the Skill tool immediately, in printed
order, before any other tool use. The emitted list is the whole required set;
there is nothing to remember elsewhere. Then obey the closing directive and
START in the same turn. Route planning and implementation through
orchestrate's rendered policy and honor eligible agent_hint types. The script
only emits the block; acting on it is the agent's job.

Do not skip any emitted Skill invocation. The list is the SINGLE source of
the required-skill set: baseline plus task-declared, merged script-side.
Orchestrate is emitted even for trivial work and has the same force as direct
invocation. Delegate every work-product implementation unit, including small
code, tests, scripts, configuration, and documentation. Task CLI verbs,
read-only listings, and existing coordination or verification scripts are not
by themselves work-product implementation.

Work is a START, not a checkpoint. Say the folder's orientation line and begin
the first concrete action in the SAME turn. Do not wait for "go" on an
unblocked task.

The failure pattern is treating the initialization block as informational:
invoking only task-declared skills, skipping orchestrate, and implementing
inline. Invoke every line, then follow the dispatch directive.

### Step 3: finish and close

Before sending a final reply, check the open items in plan.md. If you finished
a phase, report it in commentary and start the next authorized action. Keep
working on any item that can proceed when another item is blocked. A decision
the task's CLAUDE.md reserves for the user blocks the items that depend on it.
End the turn when the task is closed, the user asks you to pause or redirect,
or all remaining in-scope work is blocked. If blocked, name what must change
or who needs to decide.

The `work` capability's job is to carry a named task to its end, and in this
skill a task ends at `close` (`lifecycle-operations.md#close`). So the work is
done only when every open item in plan.md's `task_items:` block is finished and
removed, required verification, review, and authorized publication have passed,
and the task is closed. Close it without a separate ask: close only sets
`status: closed` and keeps the folder, and the user can undo it with
`task.py reopen <ref>`.

When the last item is removed, run `bring_current` (rotate and update,
self-verify), then `task.py close <ref>`, then commit and push the task folder
per `bring_current`. Report the task as closed.

## bring_current

The passes that `refresh` and `hand_off` share. Both cite this section; the
variants differ only in what follows it.

### Rotate and update

Run the update rotation, starting with pre-contract conversion when needed.
The four passes are in `handoff-template.md`, "Rotation discipline (the update
passes)". Then run `task.py update <ref>` to append the dated log entry and
re-validate. Findings block; fix forward until clean.

### Self-verify

Read CLAUDE.md and plan.md cold, as the next agent, and fix anything a cold
reader cannot resolve.

### Commit and push the task folder

In a git task root, commit the task folder. Push it only when the user's own
instructions (their CLAUDE.md files on the path) authorize pushing task
records; otherwise report the unpushed commit to the user instead of pushing.
Outside a git task root there is nothing to publish.

## refresh

Operation signature: `/task refresh <ref>`. There is no CLI verb: do not pass
`refresh` to task.py. The script operation is update.

Refresh brings the folder fully current so the session can compact or continue.
Typical use is just before compaction. Unlike `hand_off`, it keeps this
session's registration and emits no baton.

The user invokes it with `/task refresh <ref>` or says in plain words to
refresh the task. The agent does not start it on its own initiative. It needs
no hand-off gate beyond that invocation: it is safe whenever the user asks.

1. Run the three steps of `bring_current`: rotate and update, self-verify, then
   commit and push the task folder in a git task root.
2. Do NOT run `task.py sessions release`. Do NOT emit the `CWD:` and
   `Continue:` baton. The session stays registered as working the task.
3. Report briefly: what changed in the folder, and that the task is current.
   No baton.
4. Then give compact guidance, in this order:
   - **Ready?** You are ready to compact when the folder is current and
     nothing still running (background agent, job) must land its result in the
     task folder first. Name each running item and whether its result must land
     in the folder.
   - **Ready:** show one ready-to-paste `/compact <focus>` line, a single
     paragraph of about 120 words at most. It names the task ref(s) and their
     role; the user's binding rulings and holds the next context must keep
     (verbatim when short); the key artifacts and links; each running job and
     what to do when it reports; and the open findings. It points at the task
     folder as the source of truth and does not repeat it.
   - **Not ready:** do not show the line. State what must finish first and
     when you will be ready, for example: "Ready to compact when the X agent
     reports and its result is in the folder; I will show the compact line
     then." Show the line at that point.

## hand_off

The capability record checks for the user's request before it loads this
reference. The script operations are `update`, `sessions handoff`, and
`sessions publish` when hand-off reports `not published`.

### Step 2: rotate and update

Run `bring_current`, "Rotate and update".

### Step 3: self-verify

Run `bring_current`, "Self-verify".

### Step 4: publish task state and release

First run `bring_current`, "Commit and push the task folder". Include all
facts the next session needs to continue. If `.claude/bootstrap.json` sets
`task_kit.pre_handoff` to `"git-kit"`, use a published `dev/tasks` folder and
record the published continuation branch and exact commit in it. Record how
to recreate any required local setup. Run the command from the stable
project checkout and use it as `<root>`. Move other terminal sessions out
of the worktrees before running hand-off.

Then run the hand-off operation:

```bash
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" \
  "${TASK_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/task/scripts/task.py" \
  sessions handoff <ref> --root <root>
```

For a project with the Git Kit check, add `--handoff-ref <remote/branch>
--handoff-sha <published commit>`. Use network remotes that the next
machine can reach for the task folder and the continuation branch. Task Kit
checks the task folder against its current remote branch. Git Kit then checks
the published work and releases the checkouts associated with the canonical
task path. Pass that path as `--task` when you take Git Kit worktrees for the task.

If the operation fails, report the blocker. Keep the current session and
stop before restart or the baton. If it reports `not published`, run
`sessions publish` and check the result. Push the task folder first if needed
and authorized. Continue to the baton only after the hand-off steps succeed.

When relaunch-kit:restart invoked hand-off, its restart request runs after
this step and before the baton.

### Step 5: baton

End the turn with exactly two lines:

```text
CWD: <project root>
Continue: /task work <CWD-relative task-folder path>
```

The script emits neither line. They belong only to the user-invoked hand-off
turn. The baton contract is defined by the communication framework at
`../../../../awesome-kit/skills/verbose-updates/references/communication-framework.md`.

Never hand off without being asked. A natural stopping point, long turn, or
update that looks final does not authorize packaging, self-verification, an
offer to hand off, or a baton. Finish normally unless the user invoked it.

## Orchestration boundary

Orchestrate owns planning placement, worker routing, optional delegation
economics, and autonomy edges. Main-thread planning requires both best-suited
model fit under rendered policy and sufficient verified, decision-relevant
context; otherwise delegate it. Keep optional coordination or read-only
investigation in main only when its model is best and total delegation cost
exceeds direct work. None of those choices authorizes main-thread work-product
implementation. Name the model explicitly per orchestrate's tiers.
