# llm-kit implementation plan: ordered increments

Part of the [llm-kit implementation plan](implementation-plan.md). Every command
runs as `cd "$DEVROOT/plugins-kit2" && <command>`.

## Ordered increments

### I1 - Serial private consolidated parity baseline

- Goal: create one installable dev-only plugin, one generated quarantined copy, and a trustworthy old-vs-copy harness.
- Paths: `CLAUDE.md`; `plugins/CLAUDE.md`; `plugins/llm-kit/{.claude-plugin/plugin.json,bootstrap.json,pyproject.toml,README.md}`; `plugins/llm-kit/lib/llm_kit/{__init__.py,bootstrap_guard.py,_copy/**}`; `tests/llm-kit/{conftest.py,repoint.py,repoint-map.json,repoint-dispositions/**,porting-ledger.json,test_copy_inventory.py,test_repointed_suites.py}`; `plugins/bootstrap/{bootstrap_lib/engine.py,.claude-plugin/plugin.json,pyproject.toml}`; `tests/bootstrap/{test_transient_import_retry.py,test_dependency_completeness.py}`; `tests/repo-scripts/{test_python_invocation_standard.py,test_nested_claude_sites.py,test_launch_paths.py,test_llm_cli_invocation_standard.py}`.
- Fixed interface: only top-level `llm_kit`; empty root initializer; P2 mappings; Python 3.12; signed extras; `shared_libs` publishes `llm_kit`; no config seeding; dependency `bootstrap`; `published: false`; `tests/llm-kit/conftest.py` sets `_BOOTSTRAP_GUARD_SKIP_REEXEC=1`; root `CLAUDE.md` lists llm-kit as dev-only.
- Check `C1-copy-parity`: from `$DEVROOT/plugins-kit2`, run the inventory, re-pointed differential, bootstrap tests, and all four repo-script tests named above. Compare normalized old/copy failure sets after ledger-declared differences; no side is required to be green. Prove red by omitting one path rewrite, allowing one child to import a legacy library, and removing one llm-kit path classification; restore and pass.
- Dependencies: signed architecture only. Parallel: only the three disposition-ledger leaves, each owning one JSON file. Their join is serial: freeze the map, generate all three copies and mirrors, apply join-owned guard changes, and run C1. `copy-lsk`, `copy-content`, and `copy-jobs` are not independent because package initializers cross-import and the inventory is whole-tree.
- Release coupling: adding `llm_kit` to `plugins/bootstrap/bootstrap_lib/engine.py` ships in the bootstrap publication that first contains I1, regardless of who runs that publication; llm-kit's dev-only hold does not hold back bootstrap.

### I2 - Import-direction guard before restructuring

- Goal: make every final-package move subject to the signed 16-component DAG.
- Paths: `tests/llm-kit/test_import_graph.py` and the two llm-kit version files.
- Fixed interface: architecture lines 103-128 exactly; eager, local, `TYPE_CHECKING`, and literal dynamic imports count; root initializers re-export nothing; final packages cannot import `_copy`; declared `_copy` shims may import final targets; jobs and pipeline execution cannot cross-import; DDL and migrations remain product-owned; `llm_kit.bootstrap_guard` is CLI-owned with only `cli` and `jobs` consumers.
- Check `C2-import-direction`: `cd "$DEVROOT/plugins-kit2" && uv run --extra dev pytest tests/llm-kit/test_import_graph.py -v`. Prove red with completion -> adapters and an unclassified root-module import; restore and pass.
- Dependencies: I1. Parallel: no.

### I3 - Layer 0 foundations

- Goal: establish `schema`, `registry`, `storage`, `pipeline.core`, and `scaffold`.
- Paths: final package subtrees and matching `tests/llm-kit/test_*_parity.py`; migration join paths; version files.
- Fixed interface: architecture lines 78-95; no root re-exports; registry performs no HTTP; storage contains no product DDL or migration loop.
- Check `C3-layer-0`: from `$DEVROOT/plugins-kit2`, run five parity files, affected re-pointed tests, and the import guard. Prove red in each leaf with one changed return or exception fixture; restore and pass.
- Dependencies: I2. Parallel leaves: `schema`, `registry`, `storage`, `pipeline-core`, `scaffold`; each owns one subtree and parity file. The serial join converts moved copy modules to shims and updates every import and patch target.

### I4 - Layer 1 contracts and artifact port

- Goal: create neutral `completion`, shared `execution`, and `pipeline.artifacts`.
- Paths: final package subtrees and matching parity files; migration join paths; version files.
- Fixed interface: completion holds only protocols and neutral types; execution owns the llm-kit validator probe; artifacts depend only on pipeline core.
- Check `C4-layer-1`: from `$DEVROOT/plugins-kit2`, run three parity files, affected re-pointed tests, and the guard. Prove red by moving one filled capability record into completion; restore and pass.
- Dependencies: I3. Parallel leaves: `completion`, `execution`, `pipeline-artifacts`; serial migration join.

### I5 - Layer 2 integrations and analysis

- Goal: isolate concrete `adapters` from `pipeline.analysis`.
- Paths: both final package subtrees and parity files; migration join paths; version files.
- Fixed interface: adapters depend only on completion/registry; analysis only on pipeline core/artifacts; optional imports occur at call sites and missing selected capabilities refuse.
- Check `C5-layer-2`: from `$DEVROOT/plugins-kit2`, run both parity files, affected re-pointed tests, and the guard. Prove red with adapters -> dispatch; restore and pass.
- Dependencies: I4. Parallel leaves: `adapters`, `pipeline-analysis`; serial migration join.

### I6 - Layer 3 composition services

- Goal: provide configured `dispatch` and the HTTP `frontdoor` without product state machines.
- Paths: both final package subtrees and parity files; migration join paths; version files.
- Fixed interface: immutable construction spec; injected `completion.BackendFactory`; omitted runner stays omitted; both packages depend only on completion, registry, and adapters.
- Check `C6-layer-3`: from `$DEVROOT/plugins-kit2`, run both parity files, affected re-pointed tests, and the guard. Prove red by passing `runner=None` to a captured constructor; restore and pass.
- Dependencies: I5. Parallel leaves: `dispatch`, `frontdoor`; serial migration join.

### I7 - Jobs and pipeline runtime

- Goal: establish flat `jobs` and `pipeline.runtime` above completed lower layers.
- Paths: both final package subtrees; parity files; job/spend schema fixtures; migration join paths; version files.
- Fixed interface: schema-12 jobs retain the unsupported/undetected one-process rule; runtime preserves retry, cache, budget, spend, constructor options, and spend schema 1.
- Check `C7-products`: from `$DEVROOT/plugins-kit2`, run both parity files, affected re-pointed tests, and the guard. Prove red by changing one destination DDL byte; restore and pass.
- Dependencies: I6. Parallel leaves: `jobs`, `pipeline-runtime`; serial migration join.

### I8 - Leased pipeline execution

- Goal: move schema-10 pipeline execution after runtime is fixed.
- Paths: final subtree; parity file; pipeline schema fixture; migration join paths; version files.
- Fixed interface: one dispatcher lease/fence per run, expiring unit claims, monotonic fences, stale-fence refusal, distinct-run concurrency, and product-owned migrations.
- Check `C8-pipeline-execution`: from `$DEVROOT/plugins-kit2`, run its parity file, affected re-pointed tests, and the guard. Prove red by removing a stale-fence predicate; restore and pass.
- Dependencies: I7. Parallel: no.

### I9 - Final composition and stability gate

- Goal: expose only final public names, complete deferred test dispositions, prove cross-version state behavior, and remove `_copy`.
- Paths: `plugins/llm-kit/lib/llm_kit/{cli/**,__init__.py,pipeline/__init__.py,_copy/**}`; llm-kit bin/scripts/skills/agents/workflows/README/bootstrap/pyproject surfaces; final parity tests and fixtures; disposition, mapping, and porting ledgers; I1 repo-script guards.
- Fixed interface: `llm-kit = llm_kit.cli:main`; groups `account`, `completion`, `models`, `jobs`, `pipeline`, `frontdoor`, `local`; architecture line 219 registrations; venv-first POSIX/cmd launchers with both refusals; empty root initializers; no `_copy`.
- Check `C9-stability`: from `$DEVROOT/plugins-kit2`, run all `tests/llm-kit/`, all three serial legacy suites, all I1 repo-script guards, and `tests/bootstrap/test_bootstrap_guard.py`; compare normalized old/final failure sets with ledger-declared intentional differences; run `claudx --all` and exercise every CLI group, one skill, the agent, and the workflow. Prove red with one stale patch target and one changed event byte; restore and pass.
- Dependencies: I8.
- Parallel leaves: `cli-launchers`, `registrations`, `cross-state-parity`; each owns disjoint paths and a targeted check. The serial join finalizes maps and ledgers, removes `_copy`, and runs the six-minute differential.
