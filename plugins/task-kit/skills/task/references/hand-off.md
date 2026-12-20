# Hand-off

The capability record checks for the user's request before it loads this
reference. The script operations are `update`, `sessions handoff`, and
`sessions publish` when hand-off reports `not published`.

## Step 2: rotate and update

Run `bring_current`, "Rotate and update" in
[`work-and-hand-off.md#bring_current`](work-and-hand-off.md#bring_current).

## Step 3: self-verify

Run `bring_current`, "Self-verify" in
[`work-and-hand-off.md#bring_current`](work-and-hand-off.md#bring_current).

## Step 4: publish task state and release

First run `bring_current`, "Commit and push the task folder" in
[`work-and-hand-off.md#bring_current`](work-and-hand-off.md#bring_current). Include all
facts the next session needs to continue. If `.claude/bootstrap.json` sets
`task_kit.pre_handoff` to `"git-kit"`, use a published `dev/tasks` folder and
record the published continuation branch and exact commit in it. Record how
to recreate any required local setup. Run the command from the stable
project checkout and use it as `<root>`. Move other terminal sessions out of
the worktrees before running hand-off.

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

## Step 5: baton

End the turn with exactly two lines:

```text
CWD: <project root>
Continue: /task work <CWD-relative task-folder path>
```

The Task Kit CLI (`task.py`, `_cmd_sessions`) emits neither line. They belong
only to the user-invoked hand-off turn. The baton contract is defined by the communication framework at
`../../../../awesome-kit/skills/verbose-updates/references/communication-framework.md`.

Never hand off without being asked. A natural stopping point, long turn, or
update that looks final does not authorize packaging, self-verification, an
offer to hand off, or a baton. Finish normally unless the user invoked it.
