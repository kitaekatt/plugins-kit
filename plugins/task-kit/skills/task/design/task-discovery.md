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
| `all` | every project under the configured project parents. Must read when changing multi-project discovery: [query-operations.md](../references/query-operations.md), "list" |

**Algorithm (`list`/`review --scope <s> [target]`):**
1. **Resolve scope -> roots + document set:**
   - `user` -> roots `~/.claude/{dev/tasks,tmp}`-equivalent; docs = `*.md` under those roots.
   - `project` -> roots `<project>/dev/tasks` + `<project>/tmp`; docs = `*.md` **under those roots only**,
     excluding the parked `<root>/archived-tasks/` subtree under either root (parity with the folder crawl).
   - `skill <name>` -> docs = that skill's `SKILL.md` **plus its `references/*.md`**; roots as project.
   - `file <path>` -> docs = that one file; roots as project.
   - `all` -> the `project` resolution, once per configured project.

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
   References carry no metadata to merge -- the folder's `task.yaml` is the single record.
4. **Classify each** via `validate`: `active`/`blocked`/`closed`/`deferred`/`archived` (read from `task.yaml`), or
   computed `remote` (tmp + host mismatch -- opaque, not read) / `orphaned` (tmp ref, local, no folder).
5. **Project + filter** into the listing projection. Folderless non-tmp refs read as `archived`
   (tri-state table: [task-states.md](task-states.md)).
   - Must read when changing list output, its filters, hidden tasks or summaries: [query-operations.md](../references/query-operations.md), "list".
   - Must read when changing `review` grouping or ordering: [task-review.md](../references/task-review.md), "Listing and grouping".

The home-domain `issues.md` is one ordinary embedding host under this model; there is **no canonical
stored master list**. The project view is the computed `list --scope project` -- which enumerates the
task roots. An embedding host that lives outside them (a skill doc, a domain `issues.md`) is queried
by naming it: `list --scope file <path>` or `--scope skill <name>`.
