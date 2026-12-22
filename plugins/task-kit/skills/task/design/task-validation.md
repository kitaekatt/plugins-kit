# Task system design -- validation

Section 9 of the task system design specification, [task-system-design.md](task-system-design.md). Where code and this document disagree, the code is authoritative.

`validate <ref>` checks a task against its **type schema** and the structural rules, classifies it, and
emits findings. It is a **gate on `work`** -- **both errors and warnings block** (you cannot work a task
with any open finding). **All warnings originate here.** No back-compat, no recovery: findings are fixed
forward.

**Classification (the outcome):**
- **`remote`** -- tmp path + `host` != current host. Short-circuits: not read or further validated locally.
- **`archived`/`orphaned`** (folder absent) -- a dev/tasks path, or a tmp path with a parked copy, reads
  as `archived`; any other local tmp path reads as `orphaned` with a warning ([task-states.md](task-states.md)).
- **`invalid`** -- any **error** below.
- **`active`/`blocked`/`closed`/`deferred`/`archived`** -- no errors; `status` read from `task.yaml`
  (`blocked` when `blocked_by` is non-empty).

**Errors (block; task is `invalid`):**

| Condition | Detail |
|---|---|
| missing `task.yaml` | folder exists but has no record |
| unparseable YAML | `task.yaml` not valid YAML |
| schema violation | missing required field, wrong type, `status`/`priority` outside the type vocabulary, unknown `_schema_version` |
| missing scaffolding | a file the type's `scaffolding` requires is absent |
| unknown `type` | `type:` names no registered type |

**Errors from the `task_items` unit ([task-entities.md](task-entities.md) section 2.6; block; task is `invalid`):** unparseable/schema-failing
block, state outside the item vocabulary, priority outside the type pattern, non-kebab or duplicate
`id`, more than one block, or a block outside plan.md.

**Warnings (also block `work`; do not by themselves make a task `invalid`):**

| Condition | Detail |
|---|---|
| non-tmp `status: archived` folder | version control is the record -- submit any pending state, then `delete` the folder (a `vcs_pending` archive awaiting its finishing `delete` sits in exactly this state) |
| uncommitted `dev/tasks` folder | git sees unsaved durable work; commit it -- `archive` commits the final state itself, `delete` refuses until committed. Outside a git repo this is an advisory *note* ("version-control state unverified"), not a warning ([task-location-and-remote.md](task-location-and-remote.md) section 7.4) |
| dangling `depends_on`/`blocked_by` | references a path with no resolvable task |
| orphaned tmp reference | a tmp ref (local host) whose folder is absent ([task-states.md](task-states.md)) |
| no `task_items` block in plan.md | pre-contract folder; prompts the one-time forward conversion ([task-entities.md](task-entities.md) section 2.6) |
| stale item reference in CLAUDE.md | a backticked hyphenated id under Immediate Priorities matching no item |
| oversized document | a top-level `*.md` over its line ceiling. The finding names the largest `##` sections; the fix is decomposition per the rotation strategy, not trimming (2026-07-20) |

**Notes (advisory third tier, added 2026-07-20; NOT findings -- never gate, never affect exit codes):**
approaching-budget (a doc past its healthy target), dominant-section (a single `##` section over half
of a long context or plan doc -- the accretion pattern caught before the ceiling), and session-diary
(dated narrative markers accumulating in the context file). Constants sit at the top of
[validate.py](../scripts/task_system/validate.py).
Must read when changing a size threshold or which documents it applies to: [handoff-size-budgets.md](../references/handoff-size-budgets.md), "Document size budgets".

**Reuse of audit machinery.** `validate` is intended to run the **same typed-unit schema validation**
skills-kit uses for embedded YAML (the `task`/`task_list` units registered as schemas). The wiring is a
**shared library** -- `skills_kit_lib` exposed via bootstrap `shared_libs` and imported by task-kit.
The **rules above are the contract** regardless of how validation is wired.

## `task_items` validation additions

In validate.py, for types whose scaffolding includes plan.md (hand-off):

**Errors** (task is `invalid`):

- `task_items` block present but unparseable YAML, or failing the schema
  (missing id/title/state, wrong types).
- `state` outside the vocabulary; `priority` not matching the type's pattern;
  `id` not matching the kebab pattern.
- Duplicate `id` within the block; more than one `task_items` block in the
  folder's documents.

**Warnings** (gate `work`, per the existing rule):

- plan.md has no `task_items` block. A warning, not an error: the folder is
  structurally sound, but pre-contract. Consistent with the system's
  no-back-compat posture, a folder without the block is converted forward on its
  first `work`: the conversion enumerates the open items once and persists them.
- A backticked kebab token in CLAUDE.md's Immediate Priorities section that
  matches no item id (the stale-reference check). Heuristic and narrow (that
  section only) to avoid false positives; if noise emerges in practice, this
  drops to a rotation-pass instruction rather than a finding.

Schema dict `TASK_ITEMS_SCHEMA` joins `TASK_SCHEMA` / `TASK_LIST_SCHEMA` in
schemas.py; the state vocabulary and id/priority patterns are post-walker
checks in task_items.py (`read_task_items`), same layering as task.yaml's;
validate.py calls it and adds its errors to the task's findings.
