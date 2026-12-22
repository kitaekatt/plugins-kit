# Task system design -- discovery

Section 8 of the task system design specification, [task-system-design.md](task-system-design.md). Where code and this document disagree, the code is authoritative.

Two crawl modes, both script-driven:

1. **By folder (primary).** Discover `task.yaml` files under the known roots (`dev/tasks/`, tmp) -- the
   authoritative enumeration of live tasks.
2. **By reference (scoped association).** Read the `task_list` references embedded in a given document
   set to get the tasks *associated with* that scope.

**Scopes** (a query is constrained to where you point it):

| Scope | Set crawled |
|---|---|
| `user` | user-level task roots (`~/.claude/{tmp,dev/tasks}`) |
| `project` | the project's task roots (`<project>/{tmp,dev/tasks}`) -- **always computed**, never a stored master list |
| `skill` | one skill's `SKILL.md` **plus its `references/`** |
| `file` | a single document |

**Algorithm (`list`/`review --scope <s> [target]`):**
1. **Resolve scope -> roots + document set:**
   - `user` -> roots `~/.claude/{dev/tasks,tmp}`-equivalent; docs = `*.md` under those roots.
   - `project` -> roots `<project>/dev/tasks` + `<project>/tmp`; docs = `*.md` **under those roots only**,
     excluding the parked `<root>/archived-tasks/` subtree under either root (parity with the folder crawl).
   - `skill <name>` -> docs = that skill's `SKILL.md` **plus its `references/*.md`**; roots as project.
   - `file <path>` -> docs = that one file; roots as project.

   **Why `project`/`user` do not crawl the whole tree.** An embedded `task_list:` block is
   indistinguishable from an *example* of one, so a whole-tree crawl reports the format's own
   documentation as live tasks -- [task-entities.md](task-entities.md) section 2.4's sample block did exactly that in the repo that develops this
   skill, yielding three phantom tasks with no folders behind them. Association is therefore **explicit
   rather than implicit**: a `task_list` embedded outside the task roots is reached by naming its
   document (`--scope skill <name>` / `--scope file <path>`), not by an ambient scan.
2. **Collect candidate paths:** union of (a) folder crawl -- every `task.yaml` under the roots, taken as
   its folder path, **skipping the parked `<root>/archived-tasks/` subtree under either root**; and
   (b) reference scan -- every `refs[].path` in a `task_list:` block in the doc set.
3. **Canonicalize + dedupe** by path ([task-entities.md](task-entities.md) section 2.3): one entry per task even if folder-found *and* referenced,
   or referenced from many docs.
4. **Classify each** via `validate`: `active`/`blocked`/`closed`/`deferred`/`archived` (read from `task.yaml`), or
   computed `remote` (tmp + host mismatch -- opaque, not read) / `orphaned` (tmp ref, local, no folder).
5. **Project + filter:** emit `id`(path), `status`, `priority`, `last_update`, `title`; apply
   `--status`/`--priority` filters. A dated `log.md` entry is `- YYYY-MM-DD HH:MM: <detail>`
   (local time; seconds, when present, are dropped; a date-only entry reads as 12:00).
   `last_update` is the latest ISO date in dated `log.md` entries, or `-` when no dated entry
   exists; the structured projection also carries `last_activity`, the latest entry's
   `YYYY-MM-DD HH:MM`, which orders tasks and projects. Folderless-non-tmp refs read as `archived`. With no
   `--status`, active/blocked, deferred, and other non-closed classifications are emitted; the CLI presents
   Open tasks and Deferred tasks sections. The default list skips local closed tasks after reading their
   `task.yaml` status; `--status closed` validates and lists them. An explicit `--status` lists that classification,
    including archived and other non-working states. The shared projection also reads `task.summary`,
    computes summary freshness from a source fingerprint, reads the orientation answer (which takes precedence over `task.summary`), and reports missing/stale/invalid/unavailable
    summaries and answers as non-blocking diagnostics. `review` groups the projection into collapsible HTML and
    sorts each displayed section by latest activity descending.

**Dedupe:** a task referenced from multiple documents appears **once**, keyed by canonical folder path.
References carry no metadata to merge -- the folder's `task.yaml` is the single record.

The home-domain `issues.md` is one ordinary embedding host under this model; there is **no canonical
stored master list**. The project view is the computed `list --scope project` -- which enumerates the
task roots. An embedding host that lives outside them (a skill doc, a domain `issues.md`) is queried
by naming it: `list --scope file <path>` or `--scope skill <name>`.
