# Work and hand-off

Load `work` for initialization and session registration. Load `refresh` only
when the user invokes it.
Load `hand_off` only when the user's own message invoked /task hand-off or /restart hand-off, or asked in plain words to hand off the task.

## work

Operation signature: `task.py work <ref> --self ALIAS [--init] [--refresh-policy] [--root PATH]`.
Use your registry alias for `--self` or set `ORCHESTRATE_SELF` to the alias.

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

Statusline behavior: [statusline-cell.md](statusline-cell.md).

Registration adds `session:` lines on stderr without changing stdout or exit
status. Relay every line in one sentence. A `session: kept:` line names another
session's release command; run it only when the user asks. Registration lasts
until hand-off, a /clear, or `task.py sessions release` releases it. Harness exit or crash does not end it; it appears
`not running` locally and `unverified` elsewhere.

### Step 2: invoke and dispatch immediately

On success the script prints one initialization block with these exact lines,
in order: `== task init ... ==`; one `Skill(skill: "<name>")` line per
required skill; `task_ref: <project-relative task path>`; `task_root: <project root>`;
an optional orchestrate render notice; optional `agent_hint: <type>`; and the closing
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

### Orchestrate policy

Follow `awesome-kit:orchestrate` step 2 before routing work. Reuse an orchestrate
render for the same project, model alias, and context generation. Otherwise
render inline with Task Kit's command if supplied, or the skill's inline command.

Claude Code startup, resume, and compaction each advance the context generation.
For each recorded project, the hook restores a render notice with the hook's
model alias if supplied, or one notice per saved alias. Task Kit tracks delivery
by session, project, model alias, and context generation. If the policy changes
during a generation, run
`task.py work <ref> --self ALIAS --refresh-policy` and render again with its command.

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

Hand-off procedure: [hand-off.md](hand-off.md).

## Orchestration boundary

Orchestrate owns planning placement, worker routing, optional delegation
economics, and autonomy edges. Main-thread planning requires both best-suited
model fit under rendered policy and sufficient verified, decision-relevant
context; otherwise delegate it. Keep optional coordination or read-only
investigation in main only when its model is best and total delegation cost
exceeds direct work. None of those choices authorizes main-thread work-product
implementation. Name the model explicitly per orchestrate's tiers.
