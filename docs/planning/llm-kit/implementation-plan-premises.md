# llm-kit implementation plan: premise checks P1-P3

Part of the [llm-kit implementation plan](implementation-plan.md). Every command
runs as `cd "$DEVROOT/plugins-kit2" && <command>`.

### P1 - Private publication hold: confirmed

Create `plugins/llm-kit/.claude-plugin/plugin.json` with `"published": false`.
This is sufficient to prevent an ordinary publish of other plugins from
shipping llm-kit:

- `scripts/regen_marketplace.py:132-170` treats only explicit false as
  unpublished and builds the listing from published manifests, so llm-kit has
  no marketplace entry.
- `scripts/publish.py:270-272` (`is_published`) uses the same predicate.
- `scripts/publish.py:1214-1219` (`_dev_only_owned`, applied by
  `_publish_projection` at :1718) adds every dev-only plugin to the held set,
  removes `plugins/<name>/**` and `tests/<name>/**` from the projected tree,
  and restores master's copy only if one exists.
- `tests/repo-scripts/test_publish.py:1215-1223`
  (`test_ships_dev_content_and_holds_the_dev_only_plugin_back`) proves a
  dev-only source file is absent from master while a published plugin advances.
- `tests/repo-scripts/test_publish.py:1626-1635`
  (`test_flags_a_dev_only_plugin_leaking_into_the_listing`) rejects a dev-only
  listing.

Therefore `.claude-plugin/marketplace.json` is not edited in this scope. The
manifest flips to published only after the user declares llm-kit stable and
authorizes the separately gated publish flow.

### P2 - One blind namespace rewrite: refuted

The copy is not import-clean after only
`llm_scripting_kit.* -> llm_kit.*`. Option A separates copying from boundary
restructuring, so increment 1 uses these private mappings:

| Legacy package | Private copy target |
|---|---|
| `llm_scripting_kit` | `llm_kit._copy.llm_scripting_kit` |
| `content_pipeline` | `llm_kit._copy.content_pipeline` |
| `job_kit` | `llm_kit._copy.job_kit` |
| `bootstrap_guard` | `llm_kit.bootstrap_guard` |

The fourth row is required by `plugins/job-kit/lib/job_kit/__init__.py:12` and
`plugins/job-kit/lib/job_kit/cli.py:420`. The architecture assigns the legacy
guard to `cli`, while `jobs` consumes it during import and CLI re-exec; I2
therefore permits only `cli` and `jobs` to import the CLI-owned root module.

Measured executable absolute imports, excluding docstring examples:

| Package tree | Absolute self-imports | Absolute imports of `llm_scripting_kit` |
|---|---:|---:|
| `llm_scripting_kit` | 6 in `review_lane.py` | n/a |
| `content_pipeline` | 99 in 33 files | 13 in 2 files |
| `job_kit` | 0 | 10 in 3 files |

Outside those package trees, llm-scripting-kit has six more executable
self-imports in `custom_bootstrap.py` and `scripts/llm_scripting_kit_cli.py`;
job-kit has one in `lib/job_kit_entrypoint.py`.

Runtime string sites require classification, not text replacement:

- llm-scripting-kit has five loader/entry occurrences: its pyproject entry
  point, two Python `-m` argv targets, and two `frontdoor.sh` module targets.
  `plugins/llm-scripting-kit/lib/llm_scripting_kit/frontdoor/server.py:494`
  is a sixth, display-only program name.
- content-pipeline-kit has two loader sites in
  `execution/interrupts.py:88,239`, plus the two-module provenance tuple at
  `provenance/record.py:249` and the static checker package at
  `scripts/check_consumer_contract.py:30`.
- job-kit has ten loader/entry/classifier sites: one top-level shared-lib set,
  five `_require_module` literals, two `import_module` literals, one Python
  `-m` argv target, and one pyproject entry point.

The rewrite tool operates on parsed imports and approved runtime-string sites.
Its inventory test fails on every unclassified legacy-root occurrence.

### P3 - Test reuse requires an in-repo mirror and dispositions

The 181 legacy test files cannot be copied unchanged under pytest's temporary
directory. Fifty-six files contain 57 `parents[2]` anchors; the temporary mirror
loses `tests/conftest.py:114-293`, seven `test_support` importers, about 116
legacy-plugin path references, and about 280 quoted module strings. The latter
include 17 llm-scripting-kit patch/setattr targets and 64 strings in
`tests/content-pipeline-kit/test_package_imports.py`. Subprocess tests such as
`tests/content-pipeline-kit/test_execution_events.py:94` also inject a legacy
library through `PYTHONPATH`, so a parent-only import-root assertion can pass
falsely. About 51 files cover non-copied surfaces such as `bin`,
`custom_bootstrap`, scripts, and manifests; the disposition ledgers establish
the authoritative count.

I1 mirrors suites directly under ignored `tmp/` as
`tmp/{llm-scripting-kit,content-pipeline-kit,job-kit}/`, so `parents[2]` still
resolves to the repository root. It also mirrors the root `tests/conftest.py` as
`tmp/conftest.py` and `tests/test_support/**` as `tmp/test_support/**`. A generated
`tmp/sitecustomize.py` checks import roots in the parent and every subprocess and
rejects all legacy plugin libraries, including injected `PYTHONPATH` entries.
The re-pointer also rewrites every classified legacy plugin/lib path constant,
including `_SHARED_LIB`, before collection.

Each source test has one row in one of:

- `tests/llm-kit/repoint-dispositions/llm-scripting-kit.json`
- `tests/llm-kit/repoint-dispositions/content-pipeline-kit.json`
- `tests/llm-kit/repoint-dispositions/job-kit.json`

Each row records source path, `rewrite` / `legacy-only` / `deferred-to-I9`,
reason, rewrite classes, expected collection count, and baseline failures.
`test_copy_inventory.py` reconciles all 181 files and per-row collection totals
to 5,276; missing, duplicate, or unclassified rows fail.

Measured Windows full-suite costs, serial:

| Suite | Tests | Wall time |
|---|---:|---:|
| job-kit | 618 | 32s |
| content-pipeline-kit | 2,732 | 55s |
| llm-scripting-kit | 1,926 | 76s |
| Total | 5,276 | about 2.7 min |

An old-plus-repointed differential is about six minutes. Run it at the I1 and
I9 joins, not per parallel leaf.
