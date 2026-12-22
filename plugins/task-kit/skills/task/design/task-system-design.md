# Task System -- Design Specification

**Status:** Design reference. This document specifies the intended entities, relationships, and
operations. **Implementation may supersede it** -- where code and this document disagree, the code
is authoritative and this document should be updated or retired.

**Date:** 2026-06-09
**Companion artifacts:**
- [`diagrams/task-lifecycle.html`](diagrams/task-lifecycle.html) -- lifecycle (states x operations-as-inputs)
- [`diagrams/task-entities.html`](diagrams/task-entities.html) -- entity/relationship map (cardinalities + invariants)
- [`diagrams/task-work-sequence.html`](diagrams/task-work-sequence.html) -- `work` operation sequence
- [`diagrams/task-discovery.html`](diagrams/task-discovery.html) -- discovery / scoped-list dataflow
- [`diagrams/task-move.html`](diagrams/task-move.html) -- location & move workflow
- The two prior systems this derives from are recorded in a maintainer-only
  exploration document, kept in the plugins-kit repository rather than shipped
  with this skill; it is development history and resolves against nothing in a
  consumer's install.

**Location.** This design package lives with the skill it evolves:
`plugins/task-kit/skills/task/design/`. The task system **evolves the hand-off skill** -- the task
folder *is* the generalized hand-off folder.

**Governing idea.** The **embedded-YAML typed-unit** model from skills-kit: structured records
living inside markdown documents, discoverable by script.

---

## 1. Overview

A **task** is a unit of work that, once started, owns a **folder**. The folder is the single source
of truth for the task. Tasks are **referenced** from any markdown document (a skill, a reference
doc, a CLAUDE.md); a reference is just a pointer -- status is always read from the folder's YAML
record. Tasks are worked by explicit reference; multiple agents can work different tasks in the same repository.

Every task is always named explicitly by ref. There is no implicit "current task" because several agents work in the same repository on different tasks concurrently, so any ambient selection would silently make one agent's ref-less command act on another agent's task.

The system never reimplements what it can derive. State, durability, and discovery are functions of
**where the folder is** and **whether it exists**, not of bookkeeping that can drift.

Design posture: **no backward compatibility, no error recovery.** A malformed task is fixed before
work proceeds -- there is no migration path or graceful degradation.

---

## 2. Entities

Task folder, the task.yaml field contract, references, task_list, task types, task_items and durable_outputs: [task-entities.md](task-entities.md). Must read when changing a task.yaml field, the reference or task_list shape, or a task type.

---

## 3. Relationships

```
Document  --embeds-->  task_list  --contains-->  Reference  --resolves-to-->  Task Folder
                                                      |                              |
                                                 {path, host?}                  task.yaml  (SoT)
                                                                                     |
                                                                              declares  type
                                                                                     |
                                                                              Task Type  --defines-->  schema, vocab, closure, scaffold

depends_on / blocked_by  ----(reference paths)---->  other Task Folders
```

Key invariants:
- **The folder is the source of truth.** References and `task_list` entries hold no status -- they
  point; the folder's `task.yaml` answers.
- **Id = path.** Therefore `move` (which changes the path) must rewrite every reference ([task-location-and-remote.md](task-location-and-remote.md) section 7.2).
- **No folder => not a live task.** What that means depends on the path ([task-states.md](task-states.md)).
- **Project list is computed**, never stored ([task-discovery.md](task-discovery.md)).

---

## 4. States

[task-states.md](task-states.md). Must read when adding or reclassifying a stored or computed task state.

---

## 5. Identity

- **The task id is its folder path.** Unique because paths are unique.
- The **stub** (the folder's base name) is a convenience handle and is **not** guaranteed unique
  (two folders in different locations may share a name). Operations that take a stub must disambiguate
  when more than one folder matches.
- Because the id is the path, **relocating a task changes its id** -- which is why `move` rewrites
  references ([task-location-and-remote.md](task-location-and-remote.md) section 7.2).

---

## 6. Source of truth

- **The folder is authoritative.** task.yaml for the task-level record; plan.md's `task_items`
  unit for the item-level enumeration ([task-entities.md](task-entities.md) section 2.6). Nothing outside the folder carries task OR item state.
- References and `task_list` entries are **pure associations** -- they never duplicate status, so they
  cannot drift from the folder.
- `show` / `list` resolve references to folders and project selected `task.yaml` fields. This is
  **100% script-driven** -- the content of YAML fields, no inference.
- `status` (the operation, [task-operations.md](task-operations.md) section 7.1) is the exception: it **summarizes** a task and runs in a
  **background agent** to preserve context. It is inference, not a field read.

---

## 7. Operations

[task-operations.md](task-operations.md). Must read when adding or renaming a verb or changing its catalog semantics.

[lifecycle-operations.md](../references/lifecycle-operations.md) (init, validate, update, close, reopen, archive, delete, move), [work-and-hand-off.md](../references/work-and-hand-off.md) (work) and [query-operations.md](../references/query-operations.md) (list, show, items). Must read when changing that verb's preconditions, writes or output.

**Why merged script-side:** adherence tracks what the script emits, not what prose requires. Before
this, `orchestrate` lived only in the skill's prose while the task's own skills were emitted lines --
producing the predictable partial failure (invoke the declared skills, skip orchestrate, implement
inline). One emitted list makes the rule "invoke every `Skill(...)` line printed"; the closing
directive is what converts a loaded `orchestrate` into an actual dispatch.

[task-location-and-remote.md](task-location-and-remote.md). Must read when changing move, remote-task handling, task roots or the archive VCS guard.

---

## 8. Discovery

[task-discovery.md](task-discovery.md). Must read when changing list/review scopes, the crawl or dedupe.

---

## 9. Validation

[task-validation.md](task-validation.md). Must read when adding or reclassifying a validate error, warning or note.

---

## 10. Decisions and status

The decision record behind this specification -- which options were weighed, the dated resolutions,
and the remaining implementation polish -- is maintainer-only development history. It is recorded in
the plugins-kit repository rather than shipped with this skill, because it resolves against nothing
in a consumer's install. The conclusions it reached are already stated above: type registration in
[task-entities.md](task-entities.md) section 2.5, the version-control-is-the-record archive policy in
[task-location-and-remote.md](task-location-and-remote.md) section 7.4, and the shared-library
validation wiring in [task-validation.md](task-validation.md).
