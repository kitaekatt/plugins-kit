# llm-kit architecture: package boundaries

Part of [the llm-kit Python package architecture](../llm-kit-architecture.md).

## Terms and package principles

The plugin is the REP release unit: one manifest, version, marketplace entry, and release cadence. An import package is the component used for CCP, CRP, ADP, SDP, and SAP. The root llm_kit and grouping package llm_kit.pipeline contain no behavior and are not components.

- REP: every component ships in one llm-kit release.
- CCP: code that changes for the same actor and reason belongs together.
- CRP: consumers do not import or initialize unrelated behavior.
- ADP: every allowed import points down the graph.
- SDP: volatile applications depend on stable contracts and utilities.
- SAP: stable packages expose abstractions at actual variation points.

One release prevents undeclared internal skew, but gives up TanStack's ability to version each npm package independently. SAP does not require an interface for frozen formats; schemas, DDL, and event bytes remain concrete and are protected by compatibility fixtures.

## Package boundaries

| Package | Responsibility | CCP reason to change | CRP reuse without the rest |
|---|---|---|---|
| llm_kit.schema | JSON Schema subset, validation, errors, deterministic repair. | The supported subset or repair rules change. | Bootstrap interrupt validation and both execution products need no transports. |
| llm_kit.registry | Endpoint/model declarations, effort vocabulary, conserve metadata, credential paths and precedence, config resolution. No HTTP. | Configuration, endpoint identity, credential precedence, or declaration syntax changes. | awesome-kit, git-kit, p4-kit, workflow-kit, jobs, runtime, and frontdoor resolve models without pipeline products. |
| llm_kit.storage | SQLite connection/transaction posture, WAL/network handling, atomic JSON, and schema primitives. Product DDL, migration loops, and product ownership policy stay out. | Safe local persistence and transaction mechanics change. | Jobs, pipeline execution, and spend ledger reuse mechanics without sharing schemas. |
| llm_kit.scaffold | Command dispatch, scope filtering, suggestions, YAML rendering, stable exit codes. | Reusable command-composition semantics change. | Pipeline authors use it without llm-kit commands. |
| llm_kit.completion | Request/result/usage/halt/capability/requirement/output-contract types plus LLMBackend, BackendFactory, and CapabilityProvider protocols. No filled adapter tables or factories. | The meaning of a completion call or provider-neutral contract changes. | Completion-only consumers type calls without config, transports, jobs, or pipelines. |
| llm_kit.execution | Bootstrap event/interrupt adapters, shared schema-validator loading, common request/resolution values, lapse delegation, bounded-pool control. | Bootstrap contract shape or common bounded-execution semantics change. | Jobs and pipeline execution reuse it without sharing state machines. |
| llm_kit.adapters | OpenAI-compatible, Claude, Codex, OpenCode, harness, swapper, process, usage-source and account-probe integrations; endpoint profiles and adapter capability tables. | An SDK, CLI, wire request, filesystem source, process protocol, account endpoint, or endpoint specialization changes. | Dispatch and frontdoor reuse integrations; completion-only consumers import none. |
| llm_kit.dispatch | Declaration/run policy, configured backend factory, reachability, seats, pacing cache, observer, review-lane service, and policy-facing re-exports. | Selection, construction, reachability, pacing, or invocation policy changes. | Measured direct LLM consumers need no job or pipeline product. |
| llm_kit.jobs | Flat jobs, schema-13 ledger (schema 12 plus cancellation) and migration loop, selection, runner, workers, acceptance, workspaces, events, interrupts. | Flat-job, workspace, acceptance, or job-ledger policy changes. | skills-kit's emitter needs jobs without leased pipeline execution. |
| llm_kit.pipeline.core | Stages, work units, gates, convergence, seeding, validator/rejection contracts, extension ports. | Pipeline unit, stage, validation, or port meaning changes. | Runtime, artifacts, execution, and analysis reuse it. |
| llm_kit.pipeline.artifacts | Stores, unsupported registry, freshness, delivery, round trip, provider assembly, Git/null adapters. | Artifact identity, precedence, freshness, correction, or delivery changes. | Runtime, pipeline execution, and analysis reuse it. |
| llm_kit.pipeline.runtime | Factory binding, retry/backpressure/cache/cost/budget/validate loop, spend ledger, YAML extraction. | Pipeline call economics, retry, cache, validation, or spend policy changes. | Inline callers and yaml-data-editor-kit need no leased reporting or flat jobs. |
| llm_kit.pipeline.execution | Schema-10 migration loop, unit store, claims, fencing, leases, controller, waves, workers, status, drivers. | Worker, lease, claim, wave, or durable-unit policy changes. | yaml-data-editor-kit consumes it without flat jobs. |
| llm_kit.pipeline.analysis | Audit reports, reasoning chains, provenance, call audits, snapshots, replay, impact-per-cost views. | Traceability, replay, audit, or reporting requirements change. | The reporting CLI needs no worker controller. |
| llm_kit.frontdoor | FastAPI routes, translation, group routing, server lifecycle, swapper acceptance. | HTTP compatibility or server lifecycle changes. | Other paths avoid FastAPI, Uvicorn, and httpx. |
| llm_kit.relay | The per-machine loopback relay and its hub: the relay-protocol/1 messaging contract, configuration, mailbox, discovery, HTTP service, hub and the `llm-kit relay` command group's service side. Its package initializer re-exports nothing. Message validation uses `llm_kit.schema`; model calls go through `llm_kit.dispatch`. | The relay wire contract, mailbox state machine, grant rules or relay service change. | Relay consumers need it; nothing else in llm_kit imports it except the CLI. Its third-party packages sit behind the `relay` extra. |
| llm_kit.runs | Run records (`llm-kit.run-record/v1`), the run store with its content-class policy, the derived SQLite index, and comparisons of model selections. Standard library only; it never runs git and makes no model call itself: a comparison takes the model caller as an argument, and the CLI composes it with `llm_kit.dispatch` and `llm_kit.registry`. Format ids, schemas and validation come from `llm_kit.schema`; run ids, record-path checks, the blob store and prompt filling from `llm_kit.graph`; content hashing from `llm_kit.pipeline.artifacts`. | The run-record, run-import, run-store or compare-case format, the write contract, the index or the comparison rules change. | Run consumers need it; nothing else in llm_kit imports it except the CLI. |
| llm_kit.cli | argv parsing, subcommand routing, formatting, bootstrap guard, lazy composition. | User-facing syntax or application composition changes. | Executable entry points only. |

## Optional dependencies

The base shared-library path is standard-library only.

| Extra | Reachable package | Requirements |
|---|---|---|
| config | registry and dispatch config paths | pyyaml>=6.0 |
| sdk | OpenAI-compatible adapter | openai>=1.0.0 |
| local | local swapper/process adapter | psutil>=6.0 |
| frontdoor | frontdoor | fastapi>=0.110, uvicorn>=0.29, httpx>=0.27 |
| jobs | job YAML and CLI | pyyaml>=6.0 |
| pipeline | pipeline YAML and CLI | pyyaml>=6.0 |
| relay | relay service and hub | mcp>=2.3, uvicorn>=0.29, httpx>=0.27, psutil>=6.0, openai>=1.0.0, pyyaml>=6.0 |

The owner venv enables every extra its bundled CLI and skills reach. Importing llm_kit.completion costs only the source link and standard library. A dispatch consumer enables config; selecting the SDK adapter also enables sdk. Optional imports occur at the call site and a missing requested capability refuses. pyyaml and psutil are hard dependencies of llm-scripting-kit, so moving them to extras requires migration guards and refusal tests; it is not a free packaging change.

## TanStack insights

| Insight | Decision and reason |
|---|---|
| Core plus adapters | Adopt: completion contracts sit below concrete adapters. |
| Durability as a layer | Adopt with two CCP packages: execution contracts and storage mechanics. |
| Uniform naming | Adopt: public components use llm_kit.*. |
| Independent versions | Reject: the plugin is one REP unit and cannot express internal install ranges. |
| Many installed packages | Reject: shared links would recreate cross-plugin skew probes. |
