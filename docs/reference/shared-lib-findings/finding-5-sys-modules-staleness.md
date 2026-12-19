## Finding 5: "picks up fresh source on its next import" is misleading

**Confirmed at review time (2026-09-20). Fixed in bootstrap 0.140.0
(2026-10-01) for the `.pth` consumers (modes 1-2; mode 3a, which also uses
the `.pth`, inherits it); mode 3b has a documented opt-in.** The fix write-up follows the original claim.

`library-consumption.md`, Mode 3b ("Foreign-interpreter project consumer"),
"Update" section, states:

> ...a scheduled job or a long-running process using the project's interpreter
> picks up fresh source on its next import.

This is misleading for exactly the audience the sentence addresses (a
long-running process). CPython caches every imported module object in
`sys.modules`, keyed by fully-qualified module name. Once `import pkg` has run
once in a process, every later `import pkg` statement in that process is a
cache hit: it returns the existing module object without re-reading
`__init__.py` or re-executing any of the package's top-level code.
`sync_shared_lib`'s re-sync replaces what is on disk (`_swap_directory` does an
`os.replace` of the whole package directory), but that changes only the
filesystem -- it does nothing to a process's `sys.modules` entry. A process
that already holds `pkg` keeps running the module object it imported before
the swap until it explicitly calls `importlib.reload(pkg)`, deletes the
`sys.modules` entry, or restarts. "Next import" reads as "the next `import`
statement," which is false for that process; the accurate claim is closer to
"next process start."

The finding's second half is also real and sharper: because the resync is a
directory-level swap and Python resolves each submodule independently the
first time something imports it, a process can end up running two generations
of the same package at once. If a process already imported `pkg` (pinned to
the pre-swap generation in `sys.modules`) and later does `import
pkg.newmodule` for a submodule that did not exist, or was simply never
imported, before the resync, that submodule loads fresh off the post-swap
tree -- coexisting in the same process with the pre-swap `pkg` package object.
If the two generations' internal contract changed together (a renamed helper,
a changed internal signature, a moved constant), the mix can misbehave in a
way that has no "stale code" signature to search for, because part of the
package genuinely is current.

**The fix is versioned generations behind a stable link.** Task
`loc-pipeline-consumer-needs`, item `bootstrap-shared-lib-hot-swap`, recorded
a live occurrence of the exposure: on 2026-09-30 an llm-scripting-kit re-sync
(0.56.0 -> 0.57.0) landed while a paid pipeline run was in progress. A later
cycle of that run hung for about 17 minutes; the re-sync is the only observed
correlate, and causation is not established. The exposure itself does not
depend on that.

Since bootstrap 0.140.0, `sync_shared_lib` also installs each published content as an immutable
generation, `<entry_dir>/.generations/<id>/<name>/` (`<id>` is a 16-hex prefix
of the content hash), and only then points `<entry_dir>/.current` at it. The
`.pth` that `link_shared_lib` writes (`pth_line`) still names only
`<entry_dir>`, so it is never rewritten on a publish; it reads the pointer once
at interpreter start and prepends the generation directory to `sys.path`,
falling back to `<entry_dir>` when the pointer is missing, unreadable, not
alphanumeric, or names no complete generation, and containing every error so a
bad pointer cannot break interpreter startup. Python resolves each submodule
through its package's `__path__`, which points into the immutable
generation, so a process's lazy imports after a publish come from the
generation it started with. The stable `<entry_dir>/<name>/` copy is still
swapped in place: the mode-3b recipe in `library-consumption.md` reads it, and
as of bootstrap 0.140.0 that document gives mode-3b shims the same pointer rule and replaces the
misleading sentence. A superseded generation gets a `.superseded` marker and a
later publish deletes it once the marker is older than
`GENERATION_RETENTION_S` (7 days), renaming it out of place first so it is
either intact or gone.

Alternative considered and rejected: deferring the re-sync while a consumer
process holds the library. A pure-Python package keeps no file handle or lock
once imported, so there is nothing portable for the engine to observe; the
remaining route is a lease each consumer process writes, which is a change in
every consuming plugin and project, and a lease held by a long-lived process
would postpone every later publish indefinitely.

Tests: `TestRunningProcessKeepsItsGeneration` in
`tests/bootstrap/test_shared_lib.py` starts a process that imports the
library, re-syncs a new version, and asserts that the running process's first
import of a submodule still returns the old file while a new process gets the
new one; with `shared_lib.py` reverted to its pre-fix version the test fails
with the re-synced file loaded. `TestGenerations` and `TestPthLine` cover
generation reuse, the one-time re-publish of a pre-generation tree, retention
and pruning, the reported prune failure, and every pointer fallback.
