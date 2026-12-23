# Opt-in worktree lifecycle

This reference describes repositories that explicitly enable the lifecycle.
Installation alone imposes no worktree policy. Settings default to disabled.

## CLI and approval

Launch the CLI through the provisioned plugin:

```bash
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${GIT_KIT_ROOT:?requires git-kit provisioning}/scripts/worktrees.py" configure --propose --repo /path/to/repo
```

`GIT_KIT_ROOT` is the root of the installed git-kit version. Bootstrap
exports it. The plugin cache can also hold older git-kit versions, and an
older CLI can refuse the current repository settings, so name the CLI
through `GIT_KIT_ROOT`.

The following arguments use that same CLI. Every command accepts `--repo`
before or after its name. For example, a take is:

```bash
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${GIT_KIT_ROOT:?requires git-kit provisioning}/scripts/worktrees.py" take --agent <unique-id> --session <session-id> [--task <task-id>]
```

The `--agent` value is a claim ID. It must be unique among live claims. Use
the task name or another unique ID. Use the returned `path` to locate the checkout.
Take also prints the path as its last stderr line, `git-kit worktrees: worktree path: <path>`;
stdout stays the JSON object alone.
When a live claim holds the ID, take and adopt refuse. The error names that
holder's session, worktree path, and claim. Choose a different, unique ID.

| Arguments | Result |
|---|---|
| `configure --propose` | Show defaults and a project-fit proposal without changing settings. |
| `configure --apply approved.json` | Validate and write the approved repository settings. |
| `take --agent <unique-id> --session <session-id> [--task <task-id>] [--wait <seconds>]` | Claim a prepared spare and run project `after_take` commands. |
| `adopt --id w-... --agent <unique-id> --session <session-id>` | Claim a parked worktree and complete setup while preserving its branch and files. |
| `parked [--session s1 | --task task-id]` | Show all parked entries, or entries for one session or task. |
| `check-task-close --task task-id --json` | Return `{allowed, parked:[...], claimed:[...]}` for a task-close check. |
| `discard --id w-... --propose` | Identify the target and the work that discard will remove. |
| `discard --id w-... --apply approved.json` | Apply targeted user direction for an unchanged proposal. |
| `release --claim c-...` | Release the exact claim after full delivery and successful safety checks. |
| `release --agent <id>` | The same, found by the take `--agent` value. |
| `status [--json]` | Show records, current Git observations, process blockers, disk, and maintenance. |
| `migrate --inventory [--clone /path/to/clone ...]` | Journal legacy candidates and clone identities after the Claude-process guard passes. |
| `migrate --apply [--clone /path/to/clone ...]` | Resume safe removal or preservation, convert records, and request maintenance. |
| `maintenance` | Run the internal maintenance pass in the foreground. |

Status always emits JSON. `config` and `list` are status aliases.
When status cannot observe one record (for example, its Git admin directory
is gone), it still lists every record. The broken record gets one `failures`
entry with its `id`, `path`, `step: "status"`, `reason` and `exit`, and status
exits 0.
`pool status` and `pool refill` delegate to status and maintenance.
`pool refill --background` requests a detached pass.
Raw `new`, positional `take <task-name>`, and raw `remove` refuse mutation.
The supported `take --agent <unique-id> --session <session-id> --task <task-id>`
form accepts task metadata. The positional legacy form refuses mutation.

Review the proposal with the user before applying it. Save the approved
`proposal` object as JSON, then pass its file path to `--apply`.
Apply changes only repository `.claude/bootstrap.json`, preserving unrelated
sections. Commit this file through the repository's normal procedure.
Lifecycle operations read the settings from the upstream branch, so the change
takes effect when its commit reaches that branch. The apply result names that
branch in `takes_effect`. User disk settings remain separate.

A usable git-kit installation must be enabled at user scope.

| Installation scenario | Lifecycle result |
|---|---|
| Usable, enabled user scope | Works after repository approval. |
| Project scope only | Refuses with "install git-kit at user level" and the install command. |
| Not installed | Not applicable: git-kit provides no lifecycle commands or hooks. |

An unconfigured repository directs the caller to configure.
A disabled repository creates no lifecycle state or worktrees.
An existing legacy namespace blocks mutation until migration.
For migration prerequisites, discovery, and recovery, read [Cutover](migration.md).

## Closeout

### Hard checkout age

For a repository that approves time-based deletion, set
`git_kit.worktrees.pool.max_checkout_hours` on its approved upstream. Each
maintenance pass checks the linked checkouts in the source clone. The limit
starts at Git registration. Renewing a claim or taking a prepared spare
keeps that registration age.

After the limit, Git Kit pins the current commit and removes the checkout
even if it has a claim, local changes, ignored files or a Git lock. Save
local changes and private data that you need before the limit. Recovery
refs preserve committed Git objects. The timer also applies the limit to
legacy and unclaimed checkouts.

### Reap aged checkouts below the disk floor

`reap-aged [--min-hours 72] [--apply] --repo <source-checkout>` runs only
while free space is at or below the user disk floor; above it, it fails with
`REAP_ABOVE_FLOOR`. A session runs it by hand; the schedule never runs it, and
it does not change `max_checkout_hours`. Without `--apply` it lists each linked
checkout older than `--min-hours` with its age, size and blockers. With
`--apply` it retires each one the same way as the hard age limit (recovery ref
and `age-retirements` receipt), but it skips a checkout that a live process
uses or that has a claim whose holder is not proven dead. Report the listed
checkouts, so the gap that left them can be found.

### Claim-based closeout

Set `git_kit.worktrees.pool.closeout_hours` to an integer from 1 to 720 to
enable closeout for new claims. Existing claims keep their release procedure.
Choose a period that covers normal work and review in this repository. On macOS
run `schedule install` from the source checkout. Use `schedule status` to
check the job and `schedule remove` to remove it. The job runs a full
`maintenance` pass every 15 minutes and when the Mac wakes: closeouts, parked
rechecks and removal of finished trees. Its output goes to `maintenance.out.log`
and `maintenance.log` in the state directory. Run `schedule install` again after
an upgrade to replace an older job. On other platforms, run
`maintenance --repo <source-checkout>` from an existing periodic job.
`--closeouts-only` checks only closeout claims.

1. Save the worktree ID, claim token and work ID from `take`. Git Kit supplies
   a work ID if you omit `--work-id`. For a separate review checkout, take
   `--purpose preview --work-id <delivery-work-id>`. For a temporary test,
   take `--purpose scratch` and finish it when the test ends.
2. On resume after compaction, run `identify --repo <checkout>` and compare
   its ID and claim to the values you saved. Renew an open claim with
   `renew --claim <claim>` when the work needs more time.
3. When the work is approved for delivery, run
   `prepare-finish --work-id <work-id> --claim <claim> --ref origin/main --sha <full-push-sha>`
   before the push. Use the configured upstream or a branch allowed by
   `pool.delivery_refs`. The SHA must contain
   the current HEAD of each development checkout in the group. Maintenance
   closes the prepared group when the remote branch contains that SHA. A
   failed push does not trigger delivery closeout. A retry may push a
   descendant of the prepared SHA. If a failed check requires another
   commit, prepare again before pushing. Git Kit checks that the earlier
   revision was not delivered before replacing its receipt.
4. Report the push result and run `reconcile-finish --work-id <work-id>` from
   outside the checkouts. The manual closeout commands are `finish --id
   <worktree-id> --claim <claim>` and `finish --work-id <work-id> --claim <claim>`.
   Inspect blockers when a closeout is pending. For a handoff, use `finish
   --task <task-id> --handoff-ref <remote/branch> --handoff-sha <full-sha>`.
   It verifies the remote and requires all selected checkout commits to be
   reachable from the handoff SHA. If a holder runs outside the current
   session, its owner must finish the checkout before the handoff can complete.

Maintenance retries blocked closeout after 15 minutes. It reports an
escalation when a blocker lasts 24 hours. A checkout with uncommitted files,
unique ignored data, or a live process needs attention. Remove or preserve
those items through the repository's normal procedure, then run `finish`
again. A prepared HEAD that changed needs an explicit decision before
closeout. A live holder blocks closeout on expiry. A session that still
requires its checkout must renew before expiry.

Clean commits remain in the source clone at
`refs/git-kit/recovery/<worktree-id>/<full-sha>`. The removed record has the
exact ref. Use it to recover the commit into a new claim in that clone. The
ref stays local and has no automatic deletion date.

Repositories with preview services can add `git_kit.worktrees.before_finish`
commands. Register the service's identity after allocating it with
`register-resource --repo <checkout> --claim <claim> --name <resource>
--receipt <json-object>`. A preview handler receives `GIT_KIT_WORKTREE_PATH`,
`GIT_KIT_WORKTREE_ID`, `GIT_KIT_WORKTREE_CLAIM`, and
`GIT_KIT_WORKTREE_RESOURCES`. It must check the service assignment before
stopping it and succeed when that exact assignment is already gone. It runs
under the claim lock and must not invoke the lifecycle CLI. An error preserves
the checkout for a retry.

## Creation enforcement

For an enabled repository, the PreToolUse hook blocks these creation requests:

- The Agent tool with `isolation: "worktree"`.
- A Bash command that invokes Git's raw `worktree add` subcommand.
  Detection includes Git's `-C` argument and common command wrappers.

The hook reads tracked repository `.claude/bootstrap.json`, under `git_kit.worktrees`.
User settings and local overrides cannot enable this enforcement.
Disabled and unconfigured repositories keep their ordinary tool behavior.
The hook returns a PreToolUse `permissionDecision: "deny"` with the full take
command through `GIT_KIT_ROOT`, the rule that the agent ID is unique, and the
configure command for settings approval.

In every repository, enabled or not, the hook also refuses an Agent worktree,
a raw `worktree add`, and a Bash `git clone` when the disk that would hold the
new checkout is at or below the user disk floor. The refusal starts with
`DISK_BELOW_FLOOR` and gives the free space and the floor.

An internal build creates a staging checkout through the lifecycle worker.
The worker proves maintenance-lock ownership and its recorded process identity.
An environment variable cannot grant build authority.
A raw tool request remains refused even during a legitimate background build.

Git-kit registers no SessionStart maintenance hook.
Completed and blocked lifecycle operations request maintenance.
Project SessionStart duties, such as main-status reports and `core.hooksPath`,
remain project-owned.

## Settings

Repository settings live under `git_kit.worktrees` in tracked
`.claude/bootstrap.json`. User and local opt-ins cannot enable a repository.

Lifecycle operations read these settings from the upstream branch, not from the
source checkout's working tree. A main checkout that is behind its upstream
therefore cannot apply old settings. Status and the gate read the upstream
remote-tracking ref as the clone last fetched it. Each operation that fetches,
such as take, adopt, release, discard and maintenance, reads the settings
again from the fetched commit. Setup, `rebuildable` and the other checks then
use the settings of the commit that they act on.

The working-tree file only names the first branch to read: its `pool.upstream`,
or the remote default branch. When that branch does not exist yet, reading
starts at the remote default branch. The settings on the branch must name the
same branch. One step follows a changed `pool.upstream`; a disagreement after
that step blocks the operation. An unreadable or invalid file on the branch
blocks the operation with an error that names the branch and commit. Git-kit
never uses the working-tree copy instead. When the branch has no
`.claude/bootstrap.json`, the repository is unconfigured.

Validation checks tracked paths (`rerun_files`, `recreate`, `rebuildable`)
against the files of that commit. The worktree `root` and user
`disk_floor_percent` come from the bootstrap layers on disk, including an
untracked `bootstrap.local.json`, because they are machine settings.
The creation-enforcement hook, `check-task-close` and `pool --quiet-if-off`
still decide whether the lifecycle applies from the working-tree file.

```json
{
  "git_kit": {
    "worktrees": {
      "enabled": true,
      "after_take": [],
      "before_release": [],
      "pool": {
        "size": 2,
        "setup": [
          {"id": "root", "argv": ["npm", "ci"], "recreate": ["node_modules"]},
          {"id": "bootstrap", "argv": ["bootstrap", "run", "--project-only"],
           "path_bound": true, "recreate": [".venv"]}
        ],
        "rerun_files": {
          "package-lock.json": ["root"],
          ".nvmrc": ["root"],
          "uv.lock": ["bootstrap"]
        }
      }
    }
  }
}
```

The example requires every listed input to be tracked.
Remove inputs that the repository does not use.

| Field | Rule |
|---|---|
| `enabled` | Boolean, default false. Explicit repository approval enables the lifecycle. |
| `root` | Absolute or `~/` path, default `~/.worktrees`. The namespace is `<root>/<repo>`. |
| `after_take`, `before_release` | Lists of nonempty argument arrays. Default: empty lists. See [Project extensions](#project-extensions). |
| `pool.size` | Positive integer, default 2. Ready spares and active builds count toward capacity. |
| `pool.stable_paths` | Boolean, default false. Give newly created spares permanent two-word directories. The claim ID and branch track the task. |
| `pool.build_workers` | Positive integer, default 1. Prepare up to this many spares at once, capped by pool size. Each spare becomes ready after its own setup passes. Use checkout-local setup or a tool that locks the shared resource it changes. |
| `pool.upstream` | Optional remote-tracking branch, such as `origin/dev` or `upstream/develop`. The remote must exist, the name must have the form `<remote>/<branch>`, and `..` is invalid. Default: the remote default branch resolved below. |
| `pool.rebuildable` | Optional list of relative gitignore-style globs for reproducible ignored outputs. Default: empty list. No glob can match tracked files. |
| `pool.delivery_refs` | List of `remote/branch` entries, default empty; the branch part may be an fnmatch pattern (`origin/*`). A commit outside `pool.upstream` still counts as delivered when one of these refs, as last fetched, reaches it: the project branch a session pushes to before upstream. |
| `pool.idle_claim_hours` | Integer, default 2. Maintenance ends a live session's claim after this many hours without change or process use: it parks a plain claim and requests finish for a closeout claim. 0 keeps every live claim. |
| `pool.copy_on_write` | Boolean, default true. Clone a step's `recreate` outputs from the source clone instead of running the step. See [Copy-on-write setup](#copy-on-write-setup). false always runs the steps. |
| `pool.sparse_exclude` | List of literal repository-relative paths, default empty. Each new worktree uses a sparse checkout that leaves these paths out of the working tree; they show as skip-worktree (`S` in `git ls-files -t`), `git status` stays clean, and commits keep them. The main checkout and the source clone stay full. A path that ends in `/` or has a glob character is refused. Trees built before the setting changed keep their old checkout. |
| `setup[].id` | Unique stable ID: letters, digits, underscore, or hyphen, starting with a letter. |
| `setup[].argv` | Nonempty argument array. Commands run in declaration order without a shell. |
| `setup[].path_bound` | Boolean, default false. Repeat this step after relocation during preparation, take, or adoption. |
| `setup[].recreate` | Relative reproducible outputs. Paths cannot overlap or contain tracked data. |
| `rerun_files` | Map from tracked inputs to known setup IDs. Default: empty map. |

Preparation runs every setup step in declaration order.
A step can get its outputs by a copy-on-write clone instead; see [Copy-on-write setup](#copy-on-write-setup).
Take follows the selection rules in [Claims](#claims).
The record stores input object IDs and a definition hash.
`pool.upstream` selects the upstream for spare creation, freshness, and safety checks.
Set it when integration uses a branch such as `dev` or `develop`, or a fork's
canonical `upstream` remote.
When the setting is absent, the upstream is the remote default branch, named by
the remote's HEAD. Git-kit uses `origin`, or the sole remote when `origin` is absent.
It reads the local remote HEAD symbolic ref, then queries the remote if absent.
An undetermined default branch blocks the operation. The source checkout's
current branch and its tracking settings do not select the upstream.
`configure --propose` includes `pool.upstream` with the resolved remote default.
Review and change that value as needed before approving the proposal.
The root uses bootstrap's effective layered settings, including user, project,
local overrides, and profiles. Repository enablement and setup approval still
come only from tracked repository settings.

The proposal includes one `npm ci` step per tracked `package-lock.json`
directory, including the root. Each lockfile maps to its own step.
Untracked lockfiles are excluded.

The proposal includes no `pool.rebuildable` entries by default.
After project-specific user approval, Claude can add entries under `git_kit.worktrees.pool`:

```json
{
  "rebuildable": [
    "packages/*/dist/",
    "*.tsbuildinfo",
    "web/dist",
    ".venv.sync.sha256",
    "node_modules/"
  ]
}
```

These globs use Git's ignore syntax, including `*`, `**`, and directory patterns.
Patterns must be relative and contain no `..` component.
Absolute paths, negations, comments, backslashes, and `.git` paths are invalid.
Git-kit rejects settings whose globs match tracked files.
It repeats this check against each candidate worktree before classification.
Only ignored files that match a glob count as reproducible.
Unmatched ignored files remain unique data and block retirement.
An ignored symlink or junction whose target resolves outside the worktree is reproducible:
removal deletes the link and never its target. A link that resolves inside the
worktree stays unique data. Git for Windows lists the files behind a junction;
the evidence names the junction instead.
Untracked files still block retirement, even when a glob matches their names.
This setting does not add setup commands or guarantee that setup rebuilds these outputs.

User `~/.claude/bootstrap.json` and `bootstrap.local.json` can set
`git_kit.worktrees.disk_floor_percent`. The default is 10 percent.
Project layers cannot change it. At or below the floor, no new tree is built:
refill stops, each build checks the floor again right before it creates the tree,
and a take with no ready tree fails at once with `DISK_BELOW_FLOOR` (the message
keeps `READY_POOL_EMPTY`, so the exit code stays 4) instead of waiting for a build.
A take of a ready tree, release, reconciliation, reuse, and removal remain available.
Setup can still fail for lack of space.
The refusal names the `reap-aged` command, which frees space by retiring old
unused checkouts (see "Reap aged checkouts below the disk floor").

## Copy-on-write setup

By default (`pool.copy_on_write: true`), each setup run (preparation, take
reruns) first checks whether the source clone can supply a step's outputs.
The source clone is the record's `repo.source_clone`, normally the main checkout.
A step gets its outputs by a clone when all of these are true:

- The step is not `path_bound` and declares `recreate` paths.
- `rerun_files` maps at least one input to the step.
- Each of those inputs in the source clone's working tree has the same blob as the worktree's `HEAD`.
- Each `recreate` path exists in the source clone, is not a symbolic link, and is not older than the newest of those inputs.
- A probe clone of one input into the worktree succeeds.

Then git-kit clones each `recreate` path and does not run the step's command.
The step counts as built. Only `recreate` paths are cloned, so a step must
declare every output it makes. Other ignored data, such as a local database or
`pool.rebuildable` files that no step recreates, is never cloned.
macOS uses clonefile(2) (APFS). Linux uses `cp --reflink=always` after an
FICLONE probe. Symbolic links stay links. A cloned file shares no data with the
source after a write: each side changes only its own copy.

Otherwise the step runs as before. The reason is in the log and the record.
Windows and other platforms always run the steps. A probe that reports an
unsupported filesystem or a clone across volumes runs the steps. A clone
that fails after the probe passed fails the setup: the record keeps the error
and the log, the same as a failed command.

Each setup run adds `setup.steps.<id>` to the record:
`{"method": "clone" | "run", "reason": <why not cloned, or null>, "seconds": <duration>}`.
When a run step waited for another bootstrap pass's engine lock, the entry also
has `"lock_wait"`: the `bootstrap run: another pass ...` lines from its output.
A failed run step also gets its entry, with `"exit"` and any `"lock_wait"`.
Take's result includes `setup`, so its caller sees the wait inside `seconds`.
A failed take's error message ends with `setup steps: <JSON>`, and the record keeps them.
The setup log has one `copy-on-write <id>:` line and one `setup <id>: cloned|ran|failed with exit <n> in <seconds>s` line for each step.

## Claims

Take reserves a holder under the claim lock. In a stable pool the spare stays
in its original directory. When a pool opts in, existing managed spares and
claims can keep their paths. New worktrees receive names such as `bluebell-spirit`.
In the legacy layout take records both paths and moves the spare to `<root>/<repo>/<agent-id>`.
An agent ID that a live claim holds refuses the take and names that holder.
The optional task is record metadata.

Take repairs registration, fetches the source upstream, and proves a fast-forward.
It creates a separate branch and runs project `after_take` commands.
The READY spare already passed setup before it entered the pool.
Stable worktrees retain their prepared outputs. Git Kit refreshes a step if
its definition or tracked inputs changed, an output is missing or linked,
or a previous preparation failed. Setup refuses paths that escape the worktree. Legacy worktrees repeat
path-bound steps after a move and steps whose mapped inputs changed.
Selected steps run once in `pool.setup` declaration order. Take records the
current input blobs after those steps pass.
Maintenance owns pool preparation, output removal, recycling, and parked rechecks.
Selected setup steps recreate only their own declared outputs.
Additional project commands for the claim belong in `after_take`.
The result's `timings` object reports phase durations in seconds.
It includes `initialize`, `holder`, `claim`, `freshness`, `branch`, `path_bound`, `rerun`, `after_take`, `finalize`, `maintenance`, and `total`.
The `path_bound` and `rerun` durations sum the selected setup calls in each category.
A step selected by both rules counts only toward `path_bound`.
The `maintenance` duration covers the background launch request, and `total` includes project commands and that request.
An empty pool requests maintenance. Take waits up to `--wait <seconds>` and
prints preparation progress and failure logs to standard error. Stable pools
wait up to 120 seconds by default. Legacy pools and `--wait 0` return
immediately. If no ready spare becomes available, take exits 4.
A stable spare that fails preparation stays unavailable and keeps its files,
failed step, and log. A failure in `after_take` retains the claim for recovery.

Take and adopt use the nearest Claude Code CLI ancestor as the holder.
Records include its PID, process start identity, executable, and command.
Without a Claude ancestor, take and adopt require an explicit holder selector.
Use `--holder-pid <pid>` to name a live process.

Other hosts can pass `--holder-executable <name>` to select the nearest live
ancestor with that executable basename, for example `--holder-executable codex`.
Use the name of the long-lived host process. Git Kit reads the process identity
itself. Claims from other hosts still require explicit closeout.

Reconciliation parks a claim after proven Claude holder death, or when the claim is idle
(see [Retirement and maintenance](#retirement-and-maintenance): no change for `pool.idle_claim_hours` and no process using it).
For death, if the record has a session ID, a live Claude process for that session blocks parking.
Uncertain session evidence also blocks parking for death.
An older holder record without Claude executable or command evidence is not dead after PID death.

A claim taken inside a subagent ends with that subagent. A PostToolUse hook on
Bash records the subagent's `agent_id` as `holder.subagent` on the claim that a
`take` command printed, or on the claim that its `--agent` value names. On
SubagentStop the hook ends each claim bound to that subagent: a closeout claim
gets `requested: finish`, and a plain claim is parked with `last_claim`. The hook
then requests maintenance; the safety checks still decide removal. A claim that
the hook did not bind falls back to the idle rule.

## Parked work and adoption

`parked` includes taskless entries. Its optional filters select the last
holder's session or the recorded task. A full entry includes path, branch,
task, session, last holder, waiting work, approved boundary, and process blockers.
Take returns stored metadata for its session or task and counts the other entries.
It does not inspect parked paths. The explicit `parked` command observes their current state.

`adopt` reserves a parked worktree under the same claim lock as take.
The caller names one stable worktree ID. The adopting agent ID must have no
live claim; otherwise the error names that holder.
A holder or live or uncertain process evidence blocks adoption.
A competing adopter receives the winning holder's details.

Adoption moves the worktree to the agent path and repairs Git registration.
It preserves the existing branch, commits, and files. It repeats path-bound
setup after relocation. A setup error retains the adopting holder and files.
Adoption consumes no ready spare.

`check-task-close --task task-id --json` returns `allowed`, `parked`, and
`claimed`. Claimed or parked work for the task blocks closure.
The check accepts the folder slug and its `dev/tasks/` form. Use
`--task-ref` to supply another canonical ref for the same task.
Taskless work remains visible in project status and the unfiltered parked list.
Disabled or unconfigured repositories allow closure.
An enabled repository's evidence error exits 2 and does not permit closure.

## Task-close hook

Set `task_kit.pre_close` to `"git-kit"` in the project manifest. Task Kit
finds the installed Git Kit checker and passes the task slug and canonical
ref before close or archive. A missing checker blocks closure.

For a custom command, `.claude/bootstrap.json` can set `task_kit.pre_close` to a
nonempty argument array or an object with `argv` and optional `required_paths`.
For an interpreter command, guard the git-kit script's existence:

```json
{
  "task_kit": {
    "pre_close": {
      "argv": ["/resolved/bootstrap-python", "/resolved/git-kit/scripts/worktrees.py", "check-task-close", "--task", "{task_id}", "--json", "--repo", "{repo}"],
      "required_paths": ["/resolved/git-kit/scripts/worktrees.py"]
    }
  }
}
```

Replace the example paths with resolved values from `BOOTSTRAP_PYTHON` and
`GIT_KIT_ROOT`. This setting does not expand shell variables.
`required_paths` contains absolute literal paths. Whole arguments `{task}`, `{task_id}`,
and `{repo}` expand to the canonical task ref, folder slug, and absolute
project root. Other arguments remain literal. The command runs without a
shell, from the project root, with a 120-second timeout.

Exit 0 with `allowed: true` and `parked: []` permits close or archive.
Other responses, nonzero exits, invalid JSON, and timeouts block before mutation.
An absent setting preserves ordinary task-kit behavior. An absent configured
executable or required path also preserves that behavior and prints an omitted-check diagnosis.
Task-kit imports no git-kit code and enables no hook automatically.

## User-directed discard

Only explicit user direction for identified work authorizes discard.
`discard --id w-... --propose` shows the target and work at risk without removal.
Save its returned `proposal` field as JSON, including the token and inventory fingerprint.
After the user directs that loss, add this field to the approved JSON file:

```json
{
  "user_direction": {
    "actor": "user",
    "id": "w-...",
    "text": "The user's explicit direction about this target and its identified work"
  }
}
```

This example shows the added field, not a complete proposal.
Pass the complete file to `discard --id w-... --apply approved.json`.
The target ID and inventory must still match the proposal.
A changed inventory requires another proposal and user direction.

A holder, live or uncertain process evidence, or ambiguous scope blocks discard.
Submodules, tracked files marked assume-unchanged, and skip-worktree files make the
loss scope ambiguous and block discard. A skip-worktree file does not block when the
worktree is a sparse checkout, its own sparse patterns exclude the path, and the
path is absent from disk (`pool.sparse_exclude` trees and trees made sparse by hand).
`--force` supplies no authority and bypasses no guard.
The record retains the identified lost work, user direction, and outcome.
Ordinary retirement continues to require the full safety proof.

When the worktree path, its source clone and that clone's Git directory all
no longer exist, the proposal's `lost_work` has `absent: true`, empty `files`,
`commits` and `branch_refs`, the `checked` paths, and a `statement` that
nothing remains on disk to lose. The same user direction applies it. Apply
repeats the holder and declared-process checks, retires the record as
`removed`, and deletes nothing. If any checked path exists again, apply refuses.

## Project extensions

Repository `after_take` and `before_release` settings contain lists of argument arrays:

```json
{
  "after_take": [["node", "tools/worktree-after-take.mjs"]],
  "before_release": [["node", "tools/worktree-before-release.mjs"]]
}
```

These settings belong under `git_kit.worktrees` in tracked `.claude/bootstrap.json`.
Commands run sequentially in the worktree directory, without a shell.
After-take commands run at the final claim path. Adoption completes its setup first.
Before-release commands run while the holder still owns the claim.
A script error retains ownership and records the script and log.
Release errors remain separate from any successful push.

Each command receives these environment variables:

| Variable | Value |
|---|---|
| `GIT_KIT_WORKTREE_ID` | Stable worktree ID. |
| `GIT_KIT_WORKTREE_PATH` | Current absolute worktree path. |
| `GIT_KIT_WORKTREE_CLAIM` | Current holder claim. |
| `GIT_KIT_EXTENSION_PHASE` | `after_take` or `before_release`. |
| `GIT_KIT_EXTENSION_RESULT` | Absolute path for an optional JSON result file. |

A command can write this result object:

```json
{
  "processes": [{"pid": 123, "start": "platform process start identity", "runtime_paths": ["/absolute/runtime/path"]}],
  "resources": [{"project_resource": "opaque claim"}],
  "result": {"project_status": "ready"}
}
```

Git-kit retains stdout, stderr, result JSON, process identities, and opaque resources.
The record's `extension` object stores command history under each phase name.
Each run records its arguments, path, times, exit, outcome, result, and log paths.
Logs live under `logs/`; optional result files live under `extensions/` in the
lifecycle state directory. An empty result cannot erase earlier process evidence.
Live or uncertain declared processes block retirement, even after the holder exits.
An interrupted command or unreadable or invalid resource report leaves uncertain evidence.
That evidence blocks adoption, discard, and retirement until inspection resolves it.
The lifecycle retains the command logs and result file for inspection.
Project scripts own server startup, port allocation, routing, and public-slot claims.
Git-kit stores their evidence without interpreting those project resources.

Project-only setup, such as `bootstrap run --project-only`, keeps global launcher links unchanged.
Project extension scripts must preserve those links too.

## Push integration

Agents use plain `git commit`. After a full push, the caller runs release
from any directory, including the claimed worktree:

```bash
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${GIT_KIT_ROOT:?requires git-kit provisioning}/scripts/worktrees.py" release --repo /path/to/source --claim c-...
```

The library seam is `worktree_lifecycle.release(repo: Path, claim: str)`.
The caller imports it from git-kit's provisioned `scripts` directory.
It returns the release result and maintenance outcome, or raises `ValueError`.
For a Python caller in the provisioned environment:

```python
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.environ["GIT_KIT_ROOT"]) / "scripts"))
from worktree_lifecycle import release

result = release(Path(source_checkout), claim_id)
```

The caller reports push success separately from a release error.
Partial delivery keeps the claim. Later commits outside upstream also block release.
An old token cannot release a subsequent holder.

## Retirement and maintenance

Release proves safety before it atomically persists the cleared holder.
Uncommitted files or commits outside upstream end the safety check early: the
ignored-file and process scans do not run, and the evidence lists only those blockers.
A live or uncertain builder blocks release.
Release ignores its callers. They are its caller chain, which is each parent
process from the release process up to and including the holder's recorded
process. They also include every process below each chain member except the
holder, at any depth: all processes of the shell command that runs release,
such as `grep` and `head` in `release ... | grep ... | head`, a pipeline element
that runs through a shell function or a `( ... )` subshell, or a `sleep &` of that
command. Their cwd or open files in the worktree do not block release.
The release process itself never blocks, so release can run with its cwd in
the worktree. Its directory scan runs from the filesystem root, so the scanner
does not report itself. A `before_release` command finishes before the scan, so
a server it leaves running is no longer in that subtree (the system reparents
it) and still blocks release.
A chain that does not reach the holder (same PID and start) excludes nothing.
An ignored process that ends or changes identity during inspection blocks release.
Every other process still blocks. This includes the holder's other children and
their subtrees, such as another shell command of the session, a background job
or a server.
Maintenance has no callers. It reuses or removes a released worktree only
after every process, including an ignored sibling, stops using it.
Ordinary retirement requires clean tracked files, no untracked files, no holder,
and no live or uncertain process found by the platform inspection described below.
It also requires no `+` in `git cherry <fresh-upstream> HEAD`,
no unique ignored data, and no locked Git registration.
The hard checkout age and reap-aged bypass these checks (see "Hard checkout age").
The main checkout never enters retirement. A remote task branch cannot prove delivery
unless a delivery ref names it: a commit reachable from a `pool.delivery_refs` entry, or from a
user entry, counts as delivered. A user names refs for one repository, on one machine, in
`~/.claude/bootstrap.json` or `bootstrap.local.json`:
`{"git_kit": {"worktrees": {"delivery_refs": {"<repository>": ["origin/<branch>"]}}}}`, where
`<repository>` is the pool folder name (the remote URL's last path part). The repository setting
serves a team whose sessions all push to project branches; the user entry serves one person's
workflow before a team adopts it.

A recycle or build that fails is recorded on its own record (state `failed`, with the step,
reason and log), and maintenance goes on with the rest of the pool. The run then reports
`outcome: failed` with a `failures` entry per record, and `maintenance` exits 2. A record that
failed in a run holds its pool slot until the next run, so a build environment that fails every
build leaves at most `pool.size` failed records. A failed record already at its ready path is
recycled in place.

A parked record whose directory and Git registration are both gone (removed outside the
lifecycle, for example by a raw `git worktree remove`) is retired as `removed`; nothing is
deleted, and a branch ref stays. When the directory is gone but Git still registers it, the
record stays parked and its blocker names `git worktree prune`, which drops the stale
registration so the next maintenance retires the record.

A closeout record with `requested` set or an expired closeout whose directory
and Git registration are both gone is also retired as `removed`. Before that,
maintenance pins its recorded head under `refs/git-kit/recovery/<id>/<sha>`.

At the disk floor, maintenance can reclaim ignored outputs that a setup step
declares in `setup[].recreate` from parked worktrees. It checks the Git
registration, claim, and process evidence before removing outputs. The parked
checkout, its branch, and its work stay in place. Adoption runs the setup
steps that need their outputs back. The wider `pool.rebuildable` list applies
to ordinary retirement.

Only ignored outputs declared by `setup[].recreate` or matched by
`pool.rebuildable` qualify for removal. Git-kit checks each output before removal.
Unique ignored data remains in place. Removal uses no blanket `--force`.
The lifecycle never removes branches.

Each completed or blocked public operation requests background maintenance.
The parked recheck reads each tree's evidence without claim.lock and holds it only to save the result or remove the tree, after a full recheck.
The worker runs the installed git-kit (`installed_plugins.json`), not the caller's version; with no entry there, it runs the caller's.

Disabled and unconfigured repositories perform no pass.
One OS lock coordinates all clones of a remote.
Internal steps continue the same pass without starting another timer.

Maintenance resolves interrupted journals and dead holders first.
A holder is dead when its process ended and no live Claude process names its
session, in argv or in Claude Code's `sessions/<pid>.json` with a matching
`procStart`. A claim whose session still lives is idle when nothing in the
worktree changed for `pool.idle_claim_hours` (Git HEAD, index, HEAD log, changed
paths) and no process uses it. Maintenance parks dead and idle plain claims with
`last_holder`. An idle plain claim also keeps `last_claim`, so the session's own later
release succeeds without a change. An idle closeout claim gets `requested: finish`.
Unfinished work becomes parked. Safe candidates enter reuse before new builds.
Reuse completes full setup before ready publication.
Surplus safe candidates enter removal. Removed records remain available.
A setup or Git error stops the pass and retains its evidence.
Detached stdout and stderr go to a log. Status shows launcher and worker errors.

A recorded source clone that no longer exists (no `.git` at its path) blocks
nothing else. Git never runs in that path. Status shows a `git_blockers` line
for each of its records. Take skips its ready spares. Maintenance parks its
unheld records, keeps holder claims, and adds one `failures` line for each such
clone that lists the live records that name it. A clone stays in
`namespace.json` `sources` while a live record names it. A pass drops it once
no live record names it, and reports that drop once. The configured source clone
never leaves `sources`. Maintenance deletes nothing on disk for a missing clone.
To retire a record whose files are also gone, use
[User-directed discard](#user-directed-discard).

`migrate` treats a missing source clone the same way: it skips that clone for
inventory and apply, and lists it as `missing_sources` (`path`, `origins`: the
journal, records, namespace or legacy data that still name it). A pending
candidate whose clone is gone becomes parked with its files. A symlinked source
clone is still refused.

### Unrecorded worktrees and orphan directories

Each maintenance pass records the linked worktrees of every existing source
clone that have no live record: those Git registers for the clone (created
outside the lifecycle by Git or another tool) and each `<clone>/.claude/worktrees/*`
directory. The record is parked with origin `unrecorded` and no holder. The
same pass then rechecks it like any parked record, so only a clean, delivered
worktree with no process use is retired. Nothing else is removed. A worktree
whose `.git` marker is under an hour old is `deferred` and picked up later.
The pass reports `unrecorded` with `adopted` and `deferred`.

`maintenance` and `migrate` report `orphan_directories` (`path`, `gitdir`,
`source_clone`): a directory in this repository's namespace, or one level below
another namespace of the managed root that a recorded source clone once owned,
whose `.git` file names a Git directory that no longer exists. Git-kit only
reports these; it never deletes them.

On macOS, process inspection reads the kernel in-process (sysctl and libproc)
and needs `lsof`; it never runs `ps`, which is setuid root and which a sandbox
such as Codex's refuses to run. Other users' command lines are skipped. A
same-user command line that a sandbox hides is uncertain evidence: it blocks
retirement and keeps a dead holder's claim.
On Linux it reads `/proc` for processes owned by the current UID.
Other users' processes are skipped. Unreadable same-user evidence blocks retirement.
On Windows it asks NTFS whether any handle is open at or below the worktree,
which covers the processes of every user, and names each process that holds one.
It also reads loaded modules and command lines, except those of processes that
the current user cannot open. A failed or incomplete check is uncertain evidence
and blocks retirement.

## Shared state and record schema

The checkout namespace is `<root>/<remote-basename>/`.
Clones share the same remote URL.
Each worktree registration must match its recorded source clone and Git common directory.
A basename collision fails with an identity error.

All lifecycle state belongs in git-kit's user-scoped plugin data home:
`~/.claude/plugins/data/plugins-kit/git-kit/worktrees/<repo>/`.
The repo key uses the same remote basename as the checkout namespace.
The path resolves through `bootstrap_guard.data_dir("git-kit")`, so
`CLAUDE_BOOTSTRAP_DATA_ROOT` redirects the plugin data tree for test sessions.
Worktree checkouts remain under the configured root.

| Path under the lifecycle state directory | Purpose |
|---|---|
| `namespace.json` | Version, remote URL, source clone, common Git directory, and migrated clone `sources`. |
| `records/<stable-id>.json` | Durable record and current transition journal of a live worktree, or of a terminal one that still names a holder or worker (see `archive/`). |
| `archive/<stable-id>.json` | A record in a terminal state (`removed`, `retired-duplicate`) with no holder or worker. A save moves it here at once; a terminal record that still names a holder or worker stays in `records/`. Lookups by ID, a repeated release, closeout delivery, duplicate retirement, orphan reports and migration read it; take, status, parked and pool filling do not. |
| `records-format.json` | Storage format of `records/` and `archive/`, version 2: compact evidence and archived terminal records. It is separate from each record's own schema `version` (1). Maintenance converts older state at its start (see below). |
| `logs/<stable-id>.log` | Setup command output and errors. |
| `logs/<stable-id>-<phase>-<token>.log` | Extension command output and errors. |
| `extensions/<stable-id>-<phase>-<token>.json` | Optional result written by an extension command. |
| `claim.lock` | Holder reservation, rename journal, and retirement exclusion. |
| `fetch.lock` | Serialized source fetches. |
| `maintenance.lock` | One maintenance worker across clones. |
| `launch.lock` | Launcher/worker acceptance handshake. |
| `maintenance.json`, `maintenance.log` | Worker identity, outcome, and output. |
| `launcher-error.json` | Failed launcher operation and reason. |
| `migration.json` | Clone identities, legacy-to-record mappings, and resumable cutover phases. |
| `migration.lock`, `migration-legacy/` | Cutover exclusion and verified copies of retired legacy metadata. |

A record's schema (`"version": 1` in the record) contains `id`, `repo`, `path`, `state`, `operation`, `holder`,
`task`, `branch`, `head`, `upstream`, `boundary`, `waiting`, `setup`,
`processes`, `extension`, `safety`, `worker`, and `error`.
Operation stores name, phase, previous state, time, and rename paths.
Holder stores agent, session, claim, claim time, PID, and start identity.
Setup stores built OID, definition hash, input OIDs, selected steps, per-step
method (`steps`), and the final-path result. Errors store step, reason, exit code, and log.
Release retains `last_claim`. Dead-holder recovery retains `last_holder`.
Adoption retains the prior waiting details in `last_waiting`.
Optional `discard` stores the inventory-bound proposal, `user_direction`, and outcome,
including a reconciled removal outcome after an interrupted discard.
Status adds live `observed` fields and marks stored safety as historical.
Status, parked, check-task-close and an empty-pool take print each live record with
bounded evidence; archived records do not appear. In `safety`, `discard` and `error`, a list other than
`blockers` becomes `<key>_count`, and text over 500 characters is cut.
`record_file` names the stored record file.

Stored evidence is bounded. A `migration.json` candidate keeps its phase and no
`safety`; the record holds that evidence. In a record's `safety`, in
`discard.proposal.lost_work`, and in migrated `legacy.safety`, a list longer
than 20 items is stored as
`{"count": <n>, "sample": <first 20 items>, "sha256": <digest>}`.
Items are ordered by canonical JSON (`json.dumps(item, sort_keys=True,
separators=(",", ":"))`); the digest is the SHA-256 of those canonical items,
sorted and joined by newlines. A `blockers` entry for unique ignored data names
the count, digest and first 20 paths instead of the full list. Only the
operation that computed the evidence holds the full list; output removal refuses
a stored compact list, so every removal recomputes its evidence first.
A discard proposal is stored and returned in the same compact form; its
`fingerprint` covers the full inventory, so a change to any file invalidates it.

At its start, maintenance converts state written before format 2: under the
maintenance lock it drops safety evidence from the migration journal, then compacts each record
and archives each terminal record under its own short `claim.lock` hold, then
writes `records-format.json`. A rerun changes nothing. A proposal made before
the conversion no longer matches its stored compact form; propose again.
`migration-history/` and `records-history/`, left by git-kit 0.75 and 0.76, have
no reader and are safe to delete.
