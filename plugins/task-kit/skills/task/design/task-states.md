# Task system design -- states

Section 4 of the task system design specification, [task-system-design.md](task-system-design.md). Where code and this document disagree, the code is authoritative.

There is **no `ready` state.** `init` cannot produce an invalid task, so the output of `init` is an
**`active`** task (valid + extant). `validate` (re-run on every `update`) is the classifier that
decides a task's state (outcomes below). The lifecycle diagram
([`diagrams/task-lifecycle.html`](diagrams/task-lifecycle.html)) is the canonical picture.

> **Naming note.** Lifecycle `active` means a valid, extant task; task selection is explicit through the task ref and is not a lifecycle state.

| State | Origin | Meaning |
|---|---|---|
| `abstract` | computed | Referenced but **not initialized** -- no folder yet. `init`, `work --init` or `update` materializes it; plain `work` on a missing folder is an error. |
| `active` | stored | A **valid, initialized** task. The output of `init`, and of `update` when validation passes. The resting/live state. |
| `invalid` | computed (validate) | Fails validation. Must be **fixed forward** -- no back-compat, no recovery -- then re-validated. |
| `blocked` | stored / computed (validate) | A valid task stored as `blocked`, or one with a non-empty `blocked_by` (which overrides the stored status). `depends_on` alone does not block, and entries are not checked for completion. Emptying `blocked_by` returns the task to its stored status. *(In the spec; omitted from the lifecycle diagram for clarity.)* |
| `deferred` | stored | Purposefully put on hold, intended to be resumed later. Neither open nor closed; `reopen` clears it back to `active`. |
| `closed` | stored | Work done; folder retained (not yet archived). |
| `archived` | stored / computed | Terminal. tmp: folder marked + **parked** at `tmp/archived-tasks/<stub>` (user-purgeable; a parked folder also reads as `archived` via the tri-state below). non-tmp: final state submitted to version control, folder **deleted** (version control is the record; git is automated, other VCS agent-driven) -- except where git ignores EVERY file in the folder, which parks it at `dev/tasks/archived-tasks/<stub>` for the same reason tmp parks (no commit can carry it, so it is local scratch); a folder git holds only PARTLY is kept in place. Either way the result reads as `archived` via the tri-state below. |
| `orphaned` | computed | A **tmp** reference (local host) whose folder is absent -- cleaned up without a proper archive. A defect. *(In the spec; omitted from the lifecycle diagram.)* |
| `remote` | computed (validate) | A **tmp** reference tagged with a non-matching `host`. Assumed to exist there; not locally resolvable. |
| `gone` | computed | No folder **and** no reference anywhere -- vanished completely (no tombstone). |

**`validate` classification:** `remote` (tmp + host mismatch; nothing local is read); `archived` or
`orphaned` when the folder is absent (table below); `invalid` on any error; otherwise `blocked` when
`blocked_by` is non-empty, else the stored status (`active`, `blocked`, `closed`, `deferred`, `archived`).

**The "no local folder" resolution (tri-state):**

| Reference | Local folder present? | Resolves to |
|---|---|---|
| non-tmp path | absent | `archived` (expected end state; version control holds the record) |
| tmp path, host = me / unset | absent, parked copy at `tmp/archived-tasks/<stub>` | `archived` (proper archive) |
| non-tmp path | absent, parked copy at `dev/tasks/archived-tasks/<stub>` | `archived` (proper archive; same reading as absent-and-committed) |
| tmp path, host = me / unset | absent | `orphaned` (defect) |
| tmp path, host = other | n/a | `remote` (assumed valid on `host`) |

A task with **no folder and no reference anywhere** does not exist -- it has vanished completely
(there is no tombstone).
