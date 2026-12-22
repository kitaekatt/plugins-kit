# Task system design -- entities

Section 2 of the task system design specification, [task-system-design.md](task-system-design.md). Where code and this document disagree, the code is authoritative.

### 2.1 Task Folder

The materialized task. A directory (the generalized hand-off folder) created when a task is
**started**. An unstarted task has no folder.

- **Default type layout** (`hand-off`): `CLAUDE.md` (auto-loaded orientation), `plan.md`
  (intra-task step list), `log.md` (on-demand history), and **`task.yaml`** (the structured record).
- **Identity = the folder path.** See [task-system-design.md](task-system-design.md) section 5.
- **Source of truth.** All structured task state lives in `task.yaml`. See [task-system-design.md](task-system-design.md) section 6.

### 2.2 `task.yaml` -- the structured record

The canonical, script-readable/writable record. Lives at the root of the task folder. This is what
`show`, `list`, `review`, `update`, and `validate` read and write. Fields below are the **default
(`hand-off`) type**; the field set and vocabularies are **type-defined** (see section 2.5).

```yaml
# task.yaml  (default "hand-off" type)
task:
  _schema_version: "1"
  type: hand-off                  # which task type (selects schema, vocab, closure policy)
  title: "Re-terminate the My Office closet cat6a run"
  summary: "Re-terminate and validate the damaged office closet cable run."
  status: active                  # active | blocked | closed | deferred | archived  (type-defined vocabulary)
  priority: P2                    # type-defined scale (default P1..P3, P1 highest)
  description: |                  # freeform; readable + updatable
    Data path on the closet run is dead. Re-terminate and re-test to rated speed.
  depends_on: []                  # list of reference paths this task needs done first
  blocked_by: []                  # list of reference paths currently blocking this task
  agent_hint: backend-developer   # suggested sub-agent for `work`/dispatch
  skills_to_invoke:               # self-documenting: loaded when the task is worked
    - home-domain
  merge:                          # optional; where this task's work merges (../references/core-contracts.md)
    policy: on_unit_done
    target: dev
```

**Field contract (default `hand-off` type):**

| Field | Type | Required | Rule |
|---|---|---|---|
| `_schema_version` | string | yes | `"1"`. Dispatches the validator. |
| `type` | string | yes | Registered type name. Default/only: `hand-off`. Selects schema + vocab + closure policy. |
| `title` | string | yes | One-line human title. Non-empty. |
| `status` | enum | yes | One of the type's `state_vocabulary` (default: `active` / `blocked` / `closed` / `deferred` / `archived`). |
| `priority` | string | no | Matches the type's priority pattern (default `^P[1-3]$`, P1 highest). |
| `description` | string | no | Freeform multi-line. |
| `summary` | string | no | One-line review summary: problem it solves; how it is being solved; where it stands now (semicolon-separated, <=240 chars total, <=80 per section). Missing/stale summaries are diagnostics; generated values carry provenance metadata. |
| `summary_fingerprint` | string | no | Fingerprint of the task material used to generate `summary`. |
| `summary_updated` | string | no | Date the generated summary was persisted. |
| `depends_on` | list[path] | no | Reference paths this task needs done first: each should be `closed`/`archived` before this is workable. Declared ordering only, not enforced; `validate` warns only on a dangling entry. |
| `blocked_by` | list[path] | no | Reference paths currently blocking this task (a task with non-empty `blocked_by` reads as `blocked`). |
| `agent_hint` | string | no | Sub-agent type for `work` dispatch (e.g. `backend-developer`). |
| `skills_to_invoke` | list[string] | no | Skills loaded when the task is worked (the self-documenting-task pattern). This is the task's *additional* set: `work` emits `BASELINE_SKILLS` ahead of it, so the always-required skills need not (and should not) be restated here. |
| `merge` | mapping | no | Declared merge target: `policy` (`on_accept` / `on_unit_done` / `never`) and `target` (branch) required, `remote` optional (a reader uses `origin`). Declaration only; task-kit never merges. See `../references/core-contracts.md`. |

Notes:
- `abstract` / `invalid` / `orphaned` / `remote` / `gone` are **computed** states ([task-states.md](task-states.md)), never stored.
- **Schemas are floors, not ceilings** -- a type may add load-bearing fields beyond this set.
- **`deferred`** marks a task purposefully put on hold, intended to be resumed later. It is neither
  open nor closed: `list`/`review` section it separately from both, and `reopen` returns it to `active`.

### 2.3 Reference

A pointer to a task folder, embedded in a markdown document. **Carries no task metadata** -- to learn
a task's status you resolve the reference and read its `task.yaml`.

```yaml
# shape of a reference
ref:
  path: dev/tasks/reterminate-office-closet   # the folder path = the task id
  host: macbook                                # OPTIONAL; only meaningful for tmp paths
```

| Field | Type | Required | Rule |
|---|---|---|---|
| `path` | string | yes | The folder path = the task id ([task-system-design.md](task-system-design.md) section 5). `dev/tasks/<stub>` is **project-relative**; `tmp/<stub>` is machine-local. |
| `host` | string | no | Short hostname (`hostname -s`). Only meaningful for tmp paths. Non-matching `host` + tmp => **remote** ([task-location-and-remote.md](task-location-and-remote.md) section 7.3). |

- A reference is **inert text** until resolved: discovery ([task-discovery.md](task-discovery.md)) collects reference paths, then reads
  each folder's `task.yaml` for state.
- Path canonicalization: paths are normalized (resolve `.`/`..`, project-relative form for `dev/tasks`)
  before equality/dedupe comparisons.

### 2.4 `task_list` -- embedded reference list (association)

A `task_list:` typed-unit embedded in a document is just a list of references. **Embedding a
reference in a document associates that task with the document** -- this is how "tasks in this skill"
or "tasks in this domain" is expressed. The unit carries paths (+ optional host), nothing more.

```yaml
task_list:
  refs:
    - { path: dev/tasks/reterminate-office-closet }
    - { path: dev/tasks/file-ucg-rma }
    - { path: tmp/spike-ipv6-diag, host: macbook }   # remote if not on macbook
```

A task may be referenced from **multiple** documents; `list` dedupes by canonical path ([task-discovery.md](task-discovery.md)).

- `task_list` is a **typed unit** (a top-level YAML key with a registered schema) embedded in a fenced
  YAML block, per the skills-kit embedded-YAML model. Schema: `{ refs: list[ref] }`, `refs` may be empty.
- Discovery ([task-discovery.md](task-discovery.md)) scans documents for `task_list:` blocks and unions their `refs`. A document with no
  `task_list` contributes nothing; the documents *are* the registry.

### 2.5 Task Type

The pluggable **config bundle** that defines what varies between kinds of task. v1 ships one type
(`hand-off`, the default); the architecture allows more.

A type defines four things:
- **scaffolding template** -- which files `init` creates and their shape;
- **embedded-YAML schema** -- the `task.yaml` contract `validate` checks against;
- **state vocabulary** -- the legal `status` values;
- **closure policy** -- what `close` / `archive` / `delete` physically do.

**The default `hand-off` type (the only registered type in v1):**

```yaml
# task type: hand-off
scaffolding:                 # init creates these in the folder
  - CLAUDE.md                #   7-section continuation prompt (the hand-off template)
  - plan.md                  #   accomplished + forward-overview (intra-task task list)
  - log.md                   #   on-demand history
  - task.yaml                #   the structured record (section 2.2)
schema: task@1               # the task.yaml field contract in section 2.2
state_vocabulary: [active, blocked, closed, deferred, archived]
priority_pattern: "^P[1-3]$" # P1 highest
closure_policy:
  close:    "status = closed; keep folder"
  archive:  "tmp: status = archived, move folder to tmp/archived-tasks/<stub> | non-tmp: version control is the record -- git repo: commit final state, delete folder, commit removal; no git repo: record final state, keep folder (agent submits via the workspace's VCS, then delete); git ignores every file: record final state, move folder to dev/tasks/archived-tasks/<stub>; git holds some of it: record final state, keep folder in place"
  delete:   "active or archived precondition + git-dirty guard (no auto-commit; no git check outside a git repo), AND delete the folder even when tmp (unconditional removal)"
```

**Type registration.** A type is identified by the `type:` field in `task.yaml`. v1 ships exactly one
type (`hand-off`), resolved by name from a built-in registry. The registry-extension mechanism (how a
consumer declares a new type) is **deferred** -- out of scope for v1; the `type` field reserves the
seam. (Removed from "open questions" -- v1 is single-type by decision, not by omission.)


### 2.6 `task_items` -- the item enumeration (added 2026-07-09)

An **item** (accepted synonym "work item") is the enumerable unit of next work *within* a task.
The `task_items:` typed unit -- a fenced YAML block in the folder's `plan.md`, one per task -- is the
single home for the task's open items (`id` / `title` / `state` / optional `priority` reusing the
type's pattern / optional `note`). States are the in-flight triage buckets promoted to contract:
`available` / `in-flight` / `blocked-user` / `deferred`; **completion is removal** from the block.
CLAUDE.md's Immediate Priorities references items by id and never restates state. There is no
sub-task entity: an item needing identity/lifecycle outside its plan is promoted to a task. The
`items` verb enumerates the block; `validate` checks it (block findings are errors; a missing block
is the pre-contract warning). Block contract:
[`../references/handoff-plan-md.md`](../references/handoff-plan-md.md), "The `task_items` block (the
open-item menu)". Design rationale: [`task-items-design.md`](task-items-design.md).

### 2.7 `durable_outputs` -- documents that outlive the task

`durable_outputs` is an optional `task.yaml` list of **repo-relative paths in the owning repo**
naming the documents this task produced that outlive it, set by `update --durable-output PATH`.

Separating the authoring-time declaration from the archive-time check is what lets archive **ask
the user nothing**.

**The one-breath authoring test, the rationale, the archive checks, the placement rule, and the
deliberate non-goals are owned by**
[`../references/handoff-durable-outputs.md`](../references/handoff-durable-outputs.md), "Durable
outputs" -- the SSOT for authors. This section defines only the field and its place in the model.
