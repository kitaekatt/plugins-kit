# Bootstrap Engine Plugin Loop

### Step 4 Processing Order

**Marketplace name of bootstrap itself.** Bootstrap's own data directory is `data/<marketplace>/bootstrap`, and the same name labels its log (`<marketplace>:bootstrap@<version>`) and feeds `_plugin_sort_key`. It comes from the plugin root, two directories up. In the cache layout (`cache/<marketplace>/bootstrap/<version>`) that directory's name is the marketplace. In a dev checkout (`<checkout>/plugins/bootstrap`) it is `name` in `<checkout>/.claude-plugin/marketplace.json`, because the checkout directory carries whatever name it was cloned as; a checkout without that file falls back to the directory name. `marketplace_name.marketplace_name_for` is the Python derivation; the two hook scripts run before Python exists and source `hooks/marketplace-name.sh`, a bash port of it. A `marketplace.json` that exists but has no non-empty string top-level `name` raises in the engine (reported by the crash path); the hooks warn on stderr and use the directory name so they still emit their JSON. `tests/bootstrap/test_marketplace_name.py` runs both derivations on the same trees.

Plugins are processed in a deterministic, dependency-aware order:
1. **Bootstrap plugin** (`plugins-kit:bootstrap`)
2. **Shared-library owners before consumers** within each marketplace, derived
   from enabled manifests (`shared_libs` -> `shared_lib_imports`)
3. **Stable sort order otherwise** (`_plugin_sort_key`): same-marketplace
   plugins alphabetically, then other marketplace plugins alphabetically

The owner-before-consumer constraint applies to both the initial Step 4 pass
and the Step 4b re-scan. It is load-bearing because a consumer's `venv`
`check_imports` runs before that consumer's `shared_lib_imports` phase. When an
owner's library floor rises in the same pass, the owner must publish the fresh
source before the consumer import check sees the previously linked copy. A
dependency cycle raises a pass-level `shared-library dependency cycle` error;
the engine never chooses one side to provision against stale state. Bootstrap
remains first, and a declaration that would require an owner before bootstrap
also raises rather than weakening that invariant.

Marketplace refreshes do not depend on this order: Step 3c-mkt settles every
declared marketplace before any plugins phase. The Step 3c-mkt barrier uses
the bootstrap-first, marketplace, alphabetical order (`_plugin_sort_key`)
without shared-library reordering, so pin precedence between manifests is
unchanged.

### Step 4b: Phase 2 Re-scan

After Step 4 completes, the engine re-scans for newly installed plugins. This handles plugins that were installed during Step 4 (e.g. via a `plugins` manifest entry or a bootstrap script that calls `install_plugin`). The re-scan:

1. Calls `list_enabled_plugins()` again (reads `installed_plugins.json` fresh from disk, with the same cache fallback)
2. Filters out already-processed plugins using a `processed_plugin_keys` set keyed by (ref, version, install path), so a plugin updated during the pass is processed again at its new version
3. Derives the same shared-library owner-before-consumer order over the full
   refreshed plugin set (which also detects cycles spanning the two passes)
4. Processes only the plugins that remain using the same `_bootstrap_single_plugin()` helper

This is a **single pass** -- no recursive re-scanning. Plugins installed by Phase 2 plugins bootstrap on the next session start. Install and bootstrap of the first-pass plugins therefore happen in the same session.

For each discovered plugin, the engine resolves the plugin's install path via `plugins/installed_plugins.json` (e.g. `~/.claude/plugins/cache/plugins-kit/unreal-kit/0.1.5`), falling back to the plugin cache layout for an enabled plugin that the registry does not record (Must read when the registry is empty: [engine-architecture.md](engine-architecture.md#engine-phases), "Registry-v2 fallback"), and processes bootstrapping in two phases:

1. **Manifest phase**: The engine reads `bootstrap.json` and calls the appropriate library primitives for each declared operation. No plugin code runs -- the engine drives everything.
2. **Script phase**: If the manifest declares a `script`, the engine imports it and calls its entry point. The script runs **in-process** within a try/except, so one plugin's failure doesn't affect others. Scripts share state with the engine (e.g. aggregating fix-all directives) and avoid subprocess overhead.

A `bootstrap.json` is required: a plugin without one is not discovered. The script phase is optional and runs only when the manifest declares a `script` field.

### Step 4b3: Pre-gate env records (`_maintain_env_records`, 0.141.0)

Both skip gates short-circuit the engine, so the names a pass exports through
`session_env` (the families admitted by the razor in
[manifest-reference.md](manifest-reference.md), "What bootstrap writes to the
session env") are absent from most sessions (measured: a session inside the
cooldown window had `BOOTSTRAP_PYTHON` but zero `*_ROOT` names). This step
rewrites the plugin-root record under bootstrap's data dir for
`session-bootstrap.sh`'s own pre-gate block to re-emit, so bash resolves
nothing itself:

- `<data_dir>/plugin_roots` -- one `<PLUGIN>_ROOT=<install path>` line per
  plugin that ships a `bootstrap.json`. That is the same gate the per-plugin
  `export_env_var` sits behind, so the record covers the same plugins this pass
  exported, except a value the format below drops.

Format is one `NAME=path` line per entry, LF, UTF-8, no quoting and no
escaping. The name must be an upper-case shell identifier, and a value holding
a single quote, a newline or a carriage return is dropped at write time
(`record_line_is_safe` in `bootstrap_lib/env_var_check.py`), because the
prelude re-emits the value inside single quotes into a file that is sourced as
shell code. The write is atomic, so a reader gets one complete record or the
previous one, never half a file.

**Staleness is handled by two mechanisms and nothing else.** The record is
rewritten WHOLE every full pass, so a plugin that left the registry loses its
line; and the prelude re-emits a name only while its recorded directory still
exists, so a path deleted between passes is skipped rather than exported. A
stale `tool_bins` file from bootstrap 0.141.x is removed during the first
0.142.0 full pass and is never read by the hook. There is no revocation list
and no expiry. A consumer's `"${<PLUGIN>_ROOT:?<msg>}"` guard therefore
still aborts loudly, naming the missing variable, instead of running against a
version directory that no longer exists. A `cadence: always` throttled lane
returns before Step 4 and never rewrites the record.

**A claudx session refuses a plugin root that points into the plugin cache of
the marketplace under test.**
When `CLAUDE_PLUGIN_TEST` is set (only `scripts/claude_plugin_test.py` sets it),
a `<PLUGIN>_ROOT` whose resolved path passes through
`plugins/cache/<marketplace>`, where `<marketplace>` is the one named in
`CLAUDE_PLUGIN_TEST_MARKETPLACE`, is neither exported, nor recorded, nor
re-emitted: a command anchored on it would run the
installed plugin instead of the working copy under test. The refusal is loud --
one stderr line naming the variable and the value -- and the consumer's `:?`
guard then fails naming the missing variable. A cache root under another
marketplace is kept, because claudx does not replace that plugin; with the
variable unset, every cache path is refused. Three writers apply the same test:
the per-plugin export (`_bootstrap_single_plugin`, which also drops an earlier
`export` line for the name from the env file), this record
(`_maintain_env_records`), and the prelude's re-emit in `session-bootstrap.sh`.
The two Python writers resolve links with `realpath`, so a directory reached
through a junction or symlink is judged by where it lives. The prelude cannot
fork, so it tests the recorded string lexically for a `plugins/cache` component
(either separator) and compares the marketplace component after it; a record written by this engine already passed the resolved
test. Other sessions are unchanged.

Placement is after Step 4b, so a plugin installed mid-pass is in the record,
and before Steps 5/6, so the entries reach `bootstrap.log`. Write policy
follows `_maintain_project_python_record` and [Every check must log its
outcome](engine-design-principles.md#design-principles): a changed record is a `quiet` entry (always
logged, never displayed -- a record rewrite is log-only, never a display item),
a steady state is a verbose `ok` entry, and a failed write is a `quiet` entry.
No entry carries a path.
