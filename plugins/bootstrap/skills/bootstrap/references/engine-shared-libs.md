# Bootstrap Engine Shared Libraries

### Step 4c: Shared-lib convergence sweep

Shared-library *consumer* links (writing `<lib>.pth` into a plugin's own venv,
declared via `shared_lib_imports`) happen inline while that plugin's manifest is
processed. Step 4's dependency order normally ensures the owner has already
published. The sweep remains necessary for consumers whose owner entered the
registry later in the same pass, and for links that could not converge inline.

After the full plugin loop (Step 4 + the 4b re-scan), **every owner has published**, so the engine runs one idempotent re-link sweep (`_shared_lib_convergence_sweep`) over all processed plugins: a consumer-before-owner link that skipped inline now succeeds in the **same** session. `link_shared_lib` returns `cached` when the `.pth` is already correct, so consumers that linked fine inline are cheap no-ops (their `cached`/`skipped` results go to `ok_entries`, which are verbose-only). In steady state the sweep is fully silent; it only surfaces a section when it genuinely converged or failed a link.

The step also owns the pass's **single shared-lib display line**: successful links from all three emission sites (the per-plugin manifest phase, this sweep, and the Step 4c2 project-venv link) are collected in `_SharedLibLinkLog` and rendered here as one aggregated entry -- see [Cross-Plugin Shared Libraries](#cross-plugin-shared-libraries-shared_libs--shared_lib_imports).

This is the engine-side half of "provision everything in one pass." The shell-side half is the cooldown registry-change bypass (see [Throttling](engine-throttling.md#throttling)): together they remove the common reasons a user had to reload Claude more than once after a plugin update.

### Step 4c1 and per-venv revocation: a link is removed when its declaration is

Two revocation sites remove the `.pth` links bootstrap wrote once nothing declares them; contract and rules in [library-consumption.md](library-consumption.md#a-link-is-removed-when-its-declaration-is).

- **Per venv, before the venv check.** `_process_manifest` runs `_phase_revoke_shared_lib_links` ahead of every phase, so ahead of `_phase_venv`; a project venv is revoked by `_process_project_venv` ahead of its own `_process_venv_def`. Both call `_revoke_venv_links`, which resolves the venv's site-packages from its layout (no interpreter is run: the venv may be missing or broken at this point) and removes each `<name>.pth` that `shared_lib.parse_pth_entry_dir` recognizes as bootstrap-written and whose name the owner no longer declares. The order matters because a stale link prepends a legacy copy of a library to `sys.path`, which can fail the venv's own `check_imports` against a newly installed package of the same name.
- **Standalone interpreter, after the sweep (Step 4c1).** `_revoke_standalone_links` revokes a standalone link only when the tree it names carries an `.owner` record (written by `sync_shared_lib` on every publish and every cached pass) naming a plugin that is installed, passes the `requires_bootstrap` gate, and no longer lists the library in `shared_libs`. It is skipped under `CLAUDE_BOOTSTRAP_DATA_ROOT`, as the owner broadcast is.

Plugins gated by `requires_bootstrap` never reach `_process_manifest`, so an engine older than a plugin's floor revokes nothing for it.

### Step 4c2: Project-venv shared-lib link

Runs immediately after the Step 4c sweep, when the layered manifest declares `project_venv` and the engine has a `--project-dir`. It links each library named in `project_venv.shared_lib_imports` into the project's own venv (`_link_project_shared_libs`); the field's schema is in [manifest-reference.md](manifest-reference.md), and the outcomes and what a consumer sees are in [library-consumption.md](library-consumption.md).

**Why here, and not inline at Step 3d.** Step 3d creates and syncs the project venv, but it runs before Step 4, and Step 4 is where owner plugins publish their shared libraries. A link attempted at Step 3d would find nothing published on any pass that first publishes the library, soft-skip with "not yet published; will retry next session", and converge a session late. That is the defect Step 4c removes for plugin consumers. Placing the link after the sweep means every owner has published, so a first pass links in the same session. Step 3d keeps sole ownership of creating and syncing the venv; Step 4c2 only links into it. Moving the link into Step 3d would reintroduce the one-session lag; a steady-state pass cannot show the difference, so the ordering is stated here.

How it works, per declared library:

1. The target is the same venv Step 3d used (`project_venv.subdir`, else the project root). With no `pyproject.toml` there, the step records one ok entry (`skipped - no project venv to link into`) and links nothing.
2. A project has no marketplace of its own, so `resolve_project_shared_root` scans `<data root>/*/_shared_libs/<name>/<name>/` for the one marketplace that publishes the library (restricted to a named marketplace when the entry is qualified). One match resolves; none is `absent`; two or more without a qualifier is `ambiguous`; a named marketplace that does not publish the library while another does is `misqualified`.
3. `link_shared_lib` writes the same executable `<name>.pth` the plugin links use (it prepends the current generation to `sys.path`) and verifies `import <name>` under the venv's interpreter, rolling the write back on failure.

Routing, one outcome entry per declared library:

| Outcome | Route |
|---|---|
| `linked` | Quiet entry, plus the shared `_SharedLibLinkLog` aggregate line the Step 4c sweep also feeds |
| `cached` | Ok entry (verbose-only); nothing written |
| `skipped` (absent owner, unresolved interpreter) | Ok entry; no failure |
| `failed` | Action entry plus a `{"type": "shared_lib", "plugin": "config"}` failure |
| `ambiguous` | Action entry plus the same `shared_lib` failure; the message asks for the qualified form |
| `misqualified` | Action entry naming the marketplaces that do publish it; no failure |

A `linked` or `cached` library that the venv also holds as its own copy gets a
further action entry naming the shadowed copy.

A `sitecustomize.py` already present in the venv's site-packages is reported as an action entry, since it plus the `.pth` prepends the same generation twice.

A malformed `shared_lib_imports` value is validated at Step 3d (`_normalize_project_shared_lib_imports`), reported as a `project_venv` failure marked `blocks_venv: false`, and the valid entries still link at Step 4c2. That mark exempts it from the gate on the `BOOTSTRAP_PROJECT_PYTHON` export; every other `project_venv` failure still withholds the export.

## Shared Library

Python library providing check-and-remediate primitives for common operations. These are the same primitives the engine calls when processing manifest entries -- scripts can call them directly for custom workflows.

### Library Design Principles

Library boundaries follow Robert C. Martin's [package cohesion principles](https://en.wikipedia.org/wiki/Package_principles):

- **Common Reuse Principle (CRP)**: If you use one module in a library, you should plausibly use them all. Don't force a plugin to depend on code it doesn't need.
- **Common Closure Principle (CCP)**: Modules that change for the same reason belong together. A bug fix or feature change should affect one library, not scatter across several.
- **Acyclic Dependencies Principle (ADP)**: Libraries must not have circular dependencies. The dependency graph is a DAG.

## Cross-Plugin Shared Libraries (`shared_libs` / `shared_lib_imports`)

A manifest-phase capability (module `bootstrap_lib/shared_lib.py`, wired into `_process_manifest` after `pypi_packages` and before the script phase) that lets one plugin reuse another's first-party Python package **without a declared plugin dependency** -- the reuse-by-availability posture. It shares first-party SOURCE only via a `.pth`; third-party deps remain each importing plugin's own `pyproject.toml` concern (a static test, `tests/bootstrap/test_dependency_completeness.py`, catches omissions). Schema + author-facing semantics live in [manifest-reference.md](manifest-reference.md#shared_libs--shared_lib_imports--cross-plugin-first-party-libraries); the engine behavior:

- **Owner (`shared_libs`)**: `sync_shared_lib()` content-hashes the package source at `<plugin_root>/<src>/<name>/` and, on change, clean-re-syncs it (remove-then-copy, pruning stale modules -- unlike `sync_to_data`'s merge-only copy) to the stable `~/.claude/plugins/data/<marketplace>/_shared_libs/<name>/<name>/` (the owner plugin's own marketplace), staging via `_make_stage_dir` (the published-access invariant: [manifest-reference.md](manifest-reference.md#shared_libs--shared_lib_imports--cross-plugin-first-party-libraries)). Then `link_shared_lib()` writes `<name>.pth` (pointing at `_shared_libs/<name>/`) into the standalone Python and verifies `import <name>`.
- **Consumer (`shared_lib_imports`)**: `link_shared_lib()` writes the same `.pth` into this plugin's own `<plugin_data_dir>/.venv` (the venv handler ran earlier in the same manifest pass, so it exists as the target).
- **Stable link, versioned generations**: the `.pth` names only the version-independent `_shared_libs/<name>/`, so an owner version bump needs no per-consumer rewrite. Each publish also installs an immutable snapshot at `_shared_libs/<name>/.generations/<id>/<name>/` (`<id>` = a content-hash prefix) BEFORE flipping the `_shared_libs/<name>/.current` pointer to it. The `.pth` line (`pth_line`) reads that pointer once, at interpreter start, and prepends the generation directory to `sys.path`, falling back to `_shared_libs/<name>/` itself when the pointer is missing or names no complete generation. A running process therefore keeps resolving the generation it started with, including submodules it first imports after a later publish, for as long as that generation is retained (see `GENERATION_RETENTION_S` below); only a new process sees the new version. The stable `<name>/<name>/` copy is still swapped in place, for foreign-interpreter consumers ([library-consumption.md](library-consumption.md), mode 3b). A superseded generation gets a `.superseded` marker and is deleted by a later publish once the marker is older than `GENERATION_RETENTION_S` (7 days); the publish message names the generation and every pruned or unprunable one (logged as the quiet entry). A tree published before generations has no pointer, so it re-publishes once.
- **Eventual consistency**: a consumer may be processed before its owner; the inline link is then a soft skip (logged, not a failure), and the Step 4c sweep links it in the same pass once the owner has published. A library that no owner publishes in the pass stays skipped and is retried next session. The runtime `bootstrap_guard` covers the installed-but-not-yet-provisioned window.
- **Logging**: per the "every check logs its outcome" rule -- `log_ok` on cached/skipped (verbose-only); a real sync/link is a **quiet** entry (logged with its `.pth` or destination path, never displayed per-plugin) plus a record on the pass-level `_SharedLibLinkLog`; failure on a post-`.pth` import check that fails stays a normal per-plugin action entry + fix-all failure.
- **One display line per pass**: links fire for every consuming plugin from three emission sites (the per-plugin manifest phase, the Step 4c sweep, and the Step 4c2 project-venv link, where a link appears in the line under the name `project`), so a per-plugin display entry means one path-bearing line per plugin per pass. All three instead record into `_SharedLibLinkLog`, which dedupes `(lib, plugin)` pairs and renders a single Step 4c entry grouped by lib and naming the consuming plugins by short name -- e.g. `--- <mkt>:bootstrap@<v> shared-libs: linked bootstrap_lib (bootstrap, git-kit, p4-kit), p4kit_vcs (p4-kit) ---` (an owner re-publish prefixes `synced <lib>`). No paths reach the display. **Failures are never aggregated**: they stay per-plugin, verbatim, and loud.

This is distinct from the "Shared Library" section above, which describes `bootstrap_lib` itself (the engine's own code package). `bootstrap_lib` is itself published through this capability: bootstrap declares it in `shared_libs`, and p4-kit, git-kit and unreal-kit import it via the `.pth`. The external consumer update06 uses the git-dependency model instead.
