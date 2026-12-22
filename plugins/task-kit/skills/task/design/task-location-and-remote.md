# Task system design -- location, move and remote tasks

Sections 7.2-7.4 of the task system design specification, [task-system-design.md](task-system-design.md). Where code and this document disagree, the code is authoritative.

### 7.2 `move` rewrites references

Because **id = path**, moving a folder changes its id. `move` therefore:
1. relocates the folder, then
2. scans every document for references to the old path and rewrites them to the new path.

A move that skipped step 2 would leave **orphaned references** -- interpreted as `archived` if they
point at a (now-absent) non-tmp folder, or `orphaned` if they point at an absent tmp folder. Both are
defects `move` exists to prevent.

### 7.3 Remote tasks

A reference with a `host` that does not match the current host, pointing at a **tmp** path, is a
**remote task**. The folder is **assumed to exist** on `host`; it is not verified or fetched.

Local behavior on a remote task:
- `list` classifies it as `remote` and never reads its `task.yaml`. The default text output has no section for remote tasks; `list --status remote` prints a row whose Task cell is `<path> @<host>`.
- `work` / `validate` / `move` / `close` / `update` cannot act on it locally (the folder isn't here).

A remote task is effectively a **read-only existence pointer** locally -- "work for this is happening
on `host`." (v1 does not attempt SSH/remote fetch.)

### 7.4 Location and durability

Durability is a **per-task location choice**, not a system-wide mode:

| Location | Tracking | Use |
|---|---|---|
| `tmp/<stub>` | none (ephemeral) | session-local scratch work (`--dest tmp`) |
| `dev/tasks/<stub>` | version-controlled (git automated; other VCS agent-driven) | default; durable, auditable work |

`move` promotes/demotes between them and rewrites references. Git-tracked documents may reference tmp
tasks via the optional `host` parameter (section 7.3).

**Uncommitted-archive guard.** `archive` deletes a non-tmp folder on the
assumption version-control history is the record. A `dev/tasks/<stub>` deleted without a submitted
record would be lost. The principle: **the task system has no dependency on git** (version control
is the record; git is merely the VCS the scripts can detect and automate):

- [lifecycle-operations.md](../references/lifecycle-operations.md), "archive" and "delete". Must read
  when changing archive or delete behavior.
- The final state `archive` records is `status: archived` plus a dated log entry. In a git repo both of
  its commits are pathspec-limited to the task folder, so unrelated staged work never rides along.
- **Outside a git repo**, the scripts run only read-only git detection commands, **never a git command
  that writes** (add, commit), and pass no judgment -- the workspace may use Perforce or another VCS the
  agent understands.
- `delete` never auto-commits: it is the no-ceremony removal verb.
- The **`validate` warning** for a git-dirty `dev/tasks` folder remains (warnings gate `work`, [task-validation.md](task-validation.md));
  outside a git repo it is an advisory **note** ("version-control state unverified"), never a blocking
  warning -- a Perforce-backed workspace must not be permanently gated by a git check.
