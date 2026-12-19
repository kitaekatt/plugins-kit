# llm-kit architecture: sign-off decisions and appendices

Part of [the llm-kit Python package architecture](../llm-kit-architecture.md).

## Decisions for sign-off

1. Use only llm_kit as the new top-level package. Recommendation: yes. Cost: consumers change imports once; benefit: deterministic coexistence.
2. Accept the corrected 16-package map, facade splits, factory injection, and exact edges. Recommendation: yes. Cost: code is reorganized rather than copied as three intact trees.
3. Keep jobs and leased pipeline execution separate above shared execution/storage. Recommendation: yes. Cost: two product models remain; benefit: neither receives the other's policy.
4. Choose sequencing option A (parity before restructuring) over option B (restructuring before parity), with identical freeze, migration, rollback, and retirement gates. Recommendation: A. Cost: more temporary internal adapters; benefit: parity and restructuring failures remain separable.
5. Copy job ledger behavior byte-for-byte and preserve its unsupported, undetected one-process rule; preserve pipeline dispatcher leases and unit fencing. Recommendation: yes. Cost: the existing multi-process hazard remains; benefit: the freeze adds no job-kit feature or false guarantee.
6. Retain the verdict cache's advisory last-writer-wins semantics rather than add locking during the merge. Recommendation: yes. Cost: the stale-AVAILABLE resurrection already exists between legacy processes sharing a session key; the merge does not change it.
7. Share legacy credential, config, and routing environment contracts until deletion. Recommendation: yes. Cost: llm-kit carries legacy logical names.
8. Replace migrated CLI use with one venv-first llm-kit command while frozen old commands remain unchanged. Recommendation: yes. Cost: scripts migrate.
9. Keep final skill short names under llm-kit, migrate explicit and resumable references first, and keep old registrations independently functional through the freeze. Recommendation: yes. Cost: duplicate registrations temporarily exist; benefit: either selection path succeeds.
10. Keep third-party dependencies in extras around a standard-library completion core. Recommendation: yes. Cost: consumers declare reached groups, and moving the existing pyyaml/psutil hard dependencies requires migration guards.
11. Require Python 3.12 and raise the four lagging declarations. Recommendation: yes. Cost: metadata, CI, and possible external 3.10/3.11 users.
12. Retain bootstrap's old validator identity and add llm-kit recognition. Recommendation: yes. Cost: dual-name knowledge during coexistence.
13. Release all components under one llm-kit version. Recommendation: yes. Cost: one component change releases the plugin; benefit: no internal skew.
14. Approve the narrow plugin-boundary exception and proposed plugins/CLAUDE.md amendment while retaining maintainer-content and deprecation rules. Recommendation: yes. Cost: one explicit repository-policy exception.

Sign-off accepts all recommendations or names decisions that must change. No implementation begins before that response.

## Appendix A: legacy module map

Prefixes: L is llm_scripting_kit, C is content_pipeline, and J is job_kit. An asterisk means a facade whose internals split by the rules above.

| Destination | Legacy modules |
|---|---|
| Empty namespaces | L:__init__; C:__init__ |
| schema | L:completion/json_repair, completion/json_schema |
| registry | L:api_key, constants, effort*, env_file, model_endpoints*, models*; slices of declaration*, harness_adapters*, usage_budget* |
| completion | Neutral slice of L:completion/__init__; completion/capabilities, contract, contract_types, halt*, prompt_fold, requirements, results, skill_context, skill_context_types, types; request_protocol; AgentTimeoutError slice of completion/claude_runner* |
| adapters | L:account, _swapper_process, client, completion/backends, completion/adapter_capabilities, completion/claude_runner*, completion/codex_backend*, completion/endpoint_profile, completion/opencode_backend, harness_adapters*, swapper, swapper_acceptance; raw-reader slice of usage_budget* |
| dispatch | L:completion/factory, declaration*, observer, reachability, review_lane, seats, usage_budget*; construction and probe slices of C:llm/backends* |
| frontdoor | L:frontdoor/__init__, frontdoor/__main__, frontdoor/acceptance, frontdoor/server |
| scaffold | C:cli/scaffold |
| storage | C:execution/_atomic_json; connection/transaction/lock slices of C:execution/store*, C:llm/spend_ledger*, and J:store*; no product migration loop |
| execution | Shared slices of C:execution/events*, interrupts*, model*, scheduler* and J:events*, interrupts*, model*, run*, including both interrupt _schema_validator loaders |
| jobs | J:__init__, events*, interrupts*, model*, run*, select, store*, workspace, including product DDL and migration loop |
| pipeline.core | C:freshness/seed, llm/convergence, pipeline/__init__, cell_policy, convergence_loop, gate, single_pass, stage, workunit, validate/__init__, validate/contract, validate/floor_guard, validate/riders, vcs/seam |
| pipeline.artifacts | C:cli/unsupported, deliver/*, freshness/* except seed, providers/*, roundtrip/*, store/*, vcs/__init__, vcs/git_vcs, vcs/null_vcs |
| pipeline.runtime | C:cli/budget, llm/__init__, runtime wrapper slice of llm/backends*, llm/gate, llm/platform, llm/spend_ledger*, llm/yaml_extract |
| pipeline.execution | C:execution/__init__, adapter, controller, deadlines, drivers/*, events*, failure_cache, interrupts*, model*, parallel_graph, protocol, scheduler*, status, store*, wave, workerpack, including product DDL and migration loop |
| pipeline.analysis | C:audit/__init__, audit/auditor, audit/reasoning_chain, audit/report, provenance/__init__, provenance/call_audit, provenance/record, provenance/replay, provenance/snapshot |
| cli | L:bootstrap_guard, cli, scripts/llm_scripting_kit_cli; C:cli/__init__, cli/run, scripts/check_consumer_contract; J:cli |

## Appendix B: evidence

Measured consumer separation:

- Jobs only: skills-kit emits job files and launches the job-kit CLI; no production plugin outside job-kit imports job_kit.
- Pipeline execution only: yaml-data-editor-kit imports content_pipeline execution, LLM, and work-unit modules and imports no job_kit module.
- Completion only: awesome-kit, git-kit, p4-kit, and workflow-kit import llm_scripting_kit without importing either execution product.
- No plugin consumer was found that needs both jobs and pipeline execution.

Measured coupling and change history:

- Package imports run one way: content_pipeline and job_kit depend on llm_scripting_kit; llm_scripting_kit imports neither, and jobs and pipeline have no edge between them.
- content_pipeline reaches llm_scripting_kit through nine lazy module pairs. job_kit imports it eagerly from its initializer, run, and select paths; only its interrupt probe is lazy.
- Across the commit window, pair co-change counts were llm-scripting-kit/content-pipeline-kit 26, llm-scripting-kit/job-kit 18, and content-pipeline-kit/job-kit 8.
- Execution history contained 42 job_kit commits, 53 content-pipeline execution commits, and 8 touching both; those eight were cross-cutting sweeps. Same-named event, interrupt, model, and store modules did not co-change in the window.

Scope and limits:

- The inventory analyzed 133 Python modules and the last 300 commits touching the three plugin trees: 296 matching commits from 2026-07-23 through 2026-10-16.
- Its AST inventory included eager, function-local lazy, TYPE_CHECKING, and literal dynamic imports. String probes and references were separate scans.
- The execution-overlap consumer search covered plugins/ only. It did not search external projects, so consumer separation is repository evidence, not an ecosystem census.
- The coupling and history counts above are measurements. The exact dependency graph remains an implementation constraint enforced by the import guard.
