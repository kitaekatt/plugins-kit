---
_schema_version: 1
name: worktrees
author: christina
skill-type: technique-skill
description: Use when inspecting, configuring, migrating, or operating a repository's opt-in worktree lifecycle. Do NOT use for code review.
---

# Opt-in worktree lifecycle

This skill describes repositories that enable `git_kit.worktrees` through
approved repository settings. Installation alone imposes no checkout policy.

```yaml
technique_skill:
  _schema_version: "1"
  trigger_model: auto
  identity: Operate the repository-approved worktree lifecycle and report its outcomes.
  scope:
    covers:
      - inspecting lifecycle enablement, claims, and maintenance
      - taking, adopting, and releasing worktrees in enabled repositories
      - inspecting parked work and task-close blockers
      - applying discard only for explicit user direction about identified work
      - proposing settings when the user requests enablement
      - inventorying and migrating legacy worktrees after Claude sessions using candidate paths exit
    excludes:
      - code review
      - enabling a repository without approval
  techniques:
    - id: worktree_lifecycle
      name: Opt-in worktree lifecycle
      keywords: [worktree, pool, claim, adopt, parked, release, discard, migration, maintenance, reap-aged, disk floor]
      goal: Operate the configured lifecycle while preserving claims and unpublished work.
      preconditions:
        - The selected repository is a Git checkout with origin or exactly one remote.
      gotchas:
        - A partial push keeps the claim; report push success separately from a release error.
        - A failed take preserves files. It reports a claim if ownership was retained.
        - Adoption preserves the branch and files. Live or uncertain process evidence blocks adoption.
        - A discard proposal is not authority. Only targeted user direction authorizes its application.
        - Lifecycle operations read repository settings from the upstream branch. A configure --apply takes effect when its commit reaches that branch.
        - Migration blocks Claude processes whose cwd or open files are inside candidate worktrees, and uncertain process evidence. Sessions elsewhere are reported as ignored_claude_processes. A restart or compaction does not prove that waiting work is complete.
      steps:
        - n: 1
          action: |
            Run "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${CLAUDE_PLUGIN_ROOT}/scripts/worktrees.py" status --json.
            If enabled is false, the lifecycle applies no worktree policy.
            If the user requests enablement, read references/pool.md#cli-and-approval.
            Show the proposal and obtain approval before configure --apply.
            Use the same interpreter and script for the commands below.
            If a legacy namespace blocks status or mutation, read references/migration.md.
            Exit Claude sessions whose cwd or open files are inside migration candidate worktrees, then run migration.
            Sessions elsewhere, including the caller, can remain open. Uncertain process evidence blocks migration.
        - n: 2
          action: |
            Inspect parked [--session <session-id> | --task <task-id>] for waiting work.
            The --agent value is a claim ID, unique among live claims.
            Use the task name or another unique ID, not the agent type.
            To resume an identified parked entry, run adopt --id <worktree-id> --agent <unique-id> --session <session-id>.
            To claim a ready spare, run "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${CLAUDE_PLUGIN_ROOT}/scripts/worktrees.py" take --agent <unique-id> --session <session-id> [--task <task-id>] [--wait <seconds>].
            Outside this skill, the same command names the installed root through GIT_KIT_ROOT (references/pool.md#cli-and-approval).
            If a live claim holds the ID, take and adopt name its session, path, and claim; choose a different, unique ID.
            Report take or adoption success only after the command returns success.
            Take uses completed spare setup and runs project after_take commands. Use the returned path.
            Take returns stored parked metadata for its session or task and counts the rest.
            On exit 4, report the empty pool and maintenance request, including builds,
            failures, holders, and disk evidence. Use --wait to wait longer for a prepared spare.
        - n: 3
          action: |
            Work in the returned path. Commit with plain git commit.
            Apply the repository's review and delivery rules.
            If pool.closeout_hours is set, use the closeout procedure in references/pool.md#closeout.
            For a delivery, record the work ID and planned remote revision before pushing.
            For scratch work, run finish --id <worktree-id> --claim <claim> when the check ends.
            On resume after compaction, identify reports the worktree and claim IDs for comparison with the saved IDs.
            After a full push, run release --claim <claim-id> or release --agent <agent-id>; it can run from inside that path.
            Use release only for claims that do not have closeout settings.
            A claim taken inside a subagent ends when that subagent stops; an idle claim ends after pool.idle_claim_hours.
            Report push and release outcomes separately; retain the claim after partial delivery.
            Repository after_take and before_release scripts retain ownership on failure.
        - n: 4
          action: |
            Run status --json to inspect current Git observations, holders, errors, and maintenance.
            Status lists live records only; removed and retired-duplicate records move to archive/<worktree-id>.json
            in the lifecycle state directory (references/pool.md#shared-state-and-record-schema); read that file by ID.
            Before task closure, inspect check-task-close --task <task-id> --json.
            For task-kit integration, read references/pool.md#task-close-hook.
            If the user requests discard, read references/pool.md#user-directed-discard before proposing or applying it.
            Report a legacy namespace as requiring migration before lifecycle mutation.
            Below the disk floor, or for max_checkout_hours age retirement, read references/pool.md#closeout (reap-aged).
        - n: 5
          action: |
            For an enabled repository, report a creation-hook refusal with the named lifecycle command.
            Read references/pool.md#creation-enforcement for hook scope and managed-build ownership.
            Report maintenance errors and their logs. Operation requests replace SessionStart refill.
      checklist:
        - "[ ] Repository enablement checked; any configuration application approved"
        - "[ ] Parked work inspected; take or adoption outcome reported with the final path or preserved claim and failure evidence"
        - "[ ] Push and release outcomes reported separately; partial delivery retains the claim"
        - "[ ] Status inspected for holders, errors, maintenance, and migration blockers"
        - "[ ] Any discard application records targeted user direction and unchanged proposal evidence"
        - "[ ] Creation-hook refusals and any migration prerequisite reported with the supported next command"
```

For holder PID selection, push integration, safety evidence, record fields,
and shared locks, read [the lifecycle reference](references/pool.md).
