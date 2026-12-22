# Root CLAUDE.md insights: bootstrap manifests, registry and venvs

```yaml
insights:
  - id: bootstrap_json_for_deps
    keywords: [bootstrap.json, plugin dependencies, venv, pyyaml, uv, no manual install, dependency manifest]
    summary: Plugin Python dependencies are declared in bootstrap.json + pyproject.toml and installed by the bootstrap engine using uv. Do not create a venv or install packages by hand.
    detail: |
      Venv lives at ~/.claude/plugins/data/<marketplace>/<plugin>/.venv/. Add a dependency
      to <plugin>/pyproject.toml and to venv.check_imports in <plugin>/bootstrap.json in the
      same change: pyproject.toml drives the uv install, and check_imports is what the
      engine verifies afterwards, so skipping it hides a failed install. Never create a
      venv or install packages with pip by hand for plugin dependencies.
      (Source: root CLAUDE.md scope contract.)
    origin: User directive 2026-04-28 during YAML contract refactor; existing pattern in unreal-kit/bootstrap.json + p4-kit/bootstrap.json.
    added: "2026-04-28"
  - id: registry_v2_empty
    keywords: [installed_plugins.json, empty registry, registry v2, "plugins {}", fresh machine, deleted plugins dir, provisions nothing, rescue, sessionstart missed, sessionstart-rescue, cache fallback, discover_cache_plugins, enabledPlugins, empty inventory, dev-tree synthesize, harvest blind, new machine test]
    summary: Claude Code registry v2 can leave installed_plugins.json EMPTY ({"version":2,"plugins":{}}) for marketplace installs (observed 2026-07-16 after wiping ~/.claude/plugins; other v2 registries are populated) -- enablement lives in settings enabledPlugins, code in the cache layout. Everything that read the registry needed a cache-scan fallback (bootstrap 0.47.0) and a SessionStart that races the fresh-machine plugin sync is caught by the UserPromptSubmit rescue (0.46.0).
    detail: |
      Engine-side fixes (rescue 0.46.0, cache-scan fallback 0.47.0) are owned by the bootstrap
      skill references (cache-scan fallback: engine-architecture.md; rescue:
      plugin-reload-lifecycle.md) -- consult those for
      mechanics. The REPO-specific residue to remember here:
      - dev-tree.py must SYNTHESIZE entries for repo plugins the registry doesn't record,
        or dev-tree mode loads nothing on a v2 machine (claudx's own synthetic registry
        does the same job for the same reason). It rewrites install paths and versions
        in the installed-plugin registry; it does not generate repository artifacts.
      - awesome-kit's generate.py needed the same cache fallback (awesome-kit 0.10.0,
        merge_cache_fallback) or the poster renders empty.
      - Claude Code still WRITES enabledPlugins to the live ~/.claude/settings.json on
        `claude plugin install` -- check `git diff` before assuming settings.json's committed
        state matches the live file.
    origin: "Live fresh-machine testing 2026-07-16 (this machine, wiped ~/.claude/plugins repeatedly); fixed in bootstrap 0.46.0 (rescue) + 0.47.0 (cache fallback) + dev-tree.py synthesis."
    added: "2026-07-16"
  - id: manifest_changes_need_version_bump
    keywords: [bootstrap.json, manifest change, version bump, cache key, silent divergence, download recipe, dead config, install path, installPath]
    summary: Edits to bootstrap.json (or any per-plugin manifest) need a version bump to reach consumers, same rule as code changes -- the engine reads each plugin's bootstrap.json from its cached installPath.
    detail: |
      The bootstrap engine's per-plugin loop reads `bootstrap.json` from the plugin's
      `installPath` recorded in `~/.claude/plugins/installed_plugins.json`. That installPath
      is the cache directory (`~/.claude/plugins/cache/<mkt>/<plugin>/<version>/`), keyed on
      version. Adding a new tool, a `download:` block, a new venv import, etc. to bootstrap.json
      without bumping the plugin version means consumers still see the OLD bootstrap.json
      from their cache. The added manifest content is structurally invisible until a version
      bump triggers a cache refresh. Same "burned version" failure mode as code changes
      (CLAUDE.md gotcha 3). Surfaced when the tool-resolution redesign added jq's download
      recipe to bootstrap.json on dev without bumping bootstrap's version -- master and dev
      both showed v0.10.14 with completely different bootstrap.json content. Recovery: bump
      to a fresh version (e.g. 0.10.14 -> 0.11.0) and republish.
    origin: "Surfaced 2026-05-27 while smoke-testing the tool-resolution redesign via claudx (--plugin-dir all dev plugins). jq/gh never got download-recorded because the engine was reading the cached 0.10.14 bootstrap.json which had no download: block."
    added: "2026-05-27"
  - id: plugin_dir_doesnt_test_cross_plugin
    keywords: [--plugin-dir, claudx, claude-plugin-test, claude_plugin_test.py, smoke test, cross-plugin, bootstrap testing, installPath, dev tree, cache, layered manifests, synthetic registry, CLAUDE_BOOTSTRAP_DATA_ROOT, dev-tree superseded]
    summary: "BARE --plugin-dir still cannot exercise manifest content -- the engine's per-plugin loop reads each plugin's bootstrap.json from its cached installPath. The REMEDY changed: claudx runs scripts/claude_plugin_test.py, which closes the gap with a synthetic dev-layout registry plus a redirected data root, so it validates manifests without touching machine-global state."
    detail: |
      THE UNDERLYING FACT IS UNCHANGED. `--plugin-dir <dev tree>` only overrides Claude
      Code's loading of that plugin's hooks/skills. The bootstrap engine's per-plugin loop
      iterates `installed_plugins.json` and reads each plugin's bootstrap.json from its
      cached installPath, so a BARE --plugin-dir session exercises dev engine CODE against
      PUBLISHED manifests.
      Remedy: claudx; see the root CLAUDE.md "Pre-publish validation (default)".
    origin: Surfaced 2026-05-27 -- the claudx smoke test couldn't validate jq's added download recipe because the engine kept reading the cached bootstrap.json.
    added: "2026-05-27"
    updated: "2026-09-20"
  - id: stale_editable_self_install
    keywords: [editable install, __editable__ pth, venv runs old code, stale pth, plugin version change, silently old release, site-packages, venv_check, scan_editable_installs, own package not shared lib, fixed, detected and remediated]
    summary: RESOLVED. Before 2026-08-21 a plugin venv's editable self-install .pth could keep pointing at the previous version's cache dir, so a plugin's OWN venv could silently execute a superseded release. Since 2026-08-21, bootstrap's venv_check detects it on the recorded path and re-syncs; the durable lesson is the detection ARGUMENT, not an open defect.
    detail: |
      When the symptom is the right answer from the wrong source, test the wiring, not
      the behaviour. Never hand-clear a stale .pth. Fixed:
      venv_check.scan_editable_installs, pinned by tests/bootstrap/test_venv_check.py.
    origin: "2026-08-10 -- found while verifying that a published bootstrap_lib.codex resolved from the INSTALLED copy; llm-scripting-kit's own venv was resolving its superseded 0.6.1 cache dir. (A first reading blamed a second repo clone, because the recorded path spelled ~/.claude through a Windows drive path to the claude-settings checkout; that is the same directory through the symlink, so compare paths with realpath before concluding the root moved.) RESOLVED 2026-08-21: two live bootstrap passes (bootstrap 0.86.0 -> 0.86.1, content-pipeline-kit 0.12.0 -> 0.13.0) each named the stale .pth and re-synced, both resulting .pth files were confirmed to point at the 0.86.1 and 0.13.0 cache dirs, and venv_check plus its tests were read to confirm both shapes are covered rather than only the two that happened to fire."
    added: "2026-08-10"
    updated: "2026-08-21"
```
