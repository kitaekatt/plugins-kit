# Task system design -- operations

Section 7.1 of the task system design specification, [task-system-design.md](task-system-design.md). Where code and this document disagree, the code is authoritative.

The `task` skill exposes one entry point with these verbs. Most are script-driven; `status` is the
inference exception.

### 7.1 Verb catalog

| Verb | Kind | Purpose | Contract |
|---|---|---|---|
| `init` | script | Create the folder + scaffolding for a new task, seeded from current request context; location: [task-location-and-remote.md](task-location-and-remote.md) section 7.4. | [lifecycle-operations.md](../references/lifecycle-operations.md), "init" |
| `work <ref>` | script | Load an explicitly named task's working context, gated by `validate`, and emit the dispatch directive ([work-and-hand-off.md](../references/work-and-hand-off.md), "Step 2: invoke and dispatch immediately"). | [work-and-hand-off.md](../references/work-and-hand-off.md), "work" |
| `update <ref>` | script | Upsert the folder's record and re-validate it. | [lifecycle-operations.md](../references/lifecycle-operations.md), "update" |
| `close <ref>` | script | Mark the work done while keeping the folder. | [lifecycle-operations.md](../references/lifecycle-operations.md), "close" |
| `reopen <ref>` | script | Return a terminal state to `active` while the folder still exists. | [lifecycle-operations.md](../references/lifecycle-operations.md), "reopen" |
| `archive <ref>` | script | Retire an active task per its closure policy, after the durable-outputs check ([task-entities.md](task-entities.md) section 2.7). | [lifecycle-operations.md](../references/lifecycle-operations.md), "archive" |
| `delete <ref>` | script | Remove the task folder, even a tmp one. | [lifecycle-operations.md](../references/lifecycle-operations.md), "delete" |
| `move <ref> <dest>` | script | Relocate the folder (commonly `tmp/<stub>` -> `dev/tasks/<stub>`) and rewrite every reference ([task-location-and-remote.md](task-location-and-remote.md) section 7.2). | [lifecycle-operations.md](../references/lifecycle-operations.md), "move" |
| `status <ref>` | **inference** | Summarize **any** task in a background agent. | [background-workflows.md](../references/background-workflows.md), "status" |
| `list [--scope ...]` | script | Enumerate the tasks in a scope ([task-discovery.md](task-discovery.md)). | [query-operations.md](../references/query-operations.md), "list" |
| `review [--scope ...]` | script + model-assisted maintenance | Build a self-contained collapsible HTML review of tasks. | [task-review.md](../references/task-review.md), "review" |
| `answers refresh\|status\|prune --format json --protocol N` | script + model-assisted maintenance | Compute, inspect or prune question-catalog answers (the same command as `task-kit answers`). | [task-answers-protocol.md](../references/task-answers-protocol.md), "Answers commands" |
| `show <ref>` | script | Render one task's selected `task.yaml` fields. | [query-operations.md](../references/query-operations.md), "show" |
| `items <ref>` | script | Enumerate the task's open items ([task-entities.md](task-entities.md) section 2.6). | [query-operations.md](../references/query-operations.md), "items" |
| `validate <ref>` | script | Check the folder against its type schema and the `task_items` unit, classify it, and report findings ([task-validation.md](task-validation.md)). | [lifecycle-operations.md](../references/lifecycle-operations.md), "validate" |

**Common conventions.** `<ref>` is a path or a stub (stub resolved via [task-system-design.md](task-system-design.md) section 5; ambiguous stub -> error listing candidates). Script verbs exit `0` on success, non-zero on failure/block, and print findings to stderr.

#### Per-verb contracts

The per-verb contracts are owned by the skill references:
[`../references/lifecycle-operations.md`](../references/lifecycle-operations.md) (init, validate,
update, close, reopen, archive, delete, move, and relocation and removal failures),
[`../references/work-and-hand-off.md`](../references/work-and-hand-off.md) (work),
[`../references/query-operations.md`](../references/query-operations.md) (list, show, items),
[`../references/background-workflows.md`](../references/background-workflows.md) (status),
[`../references/task-review.md`](../references/task-review.md) (review), and
[`../references/task-answers-protocol.md`](../references/task-answers-protocol.md) (answers).

`archive` rules that hold in addition to that contract:

- An occupied parking spot refuses, before any write.
- Where git ignores some or all of the folder, `archive` still records the final state and flags the
  result `vcs_ignored`. A partly ignored folder stays in place because moving it would take tracked
  files off their tracked paths with no commit.
