# llm-kit Python package architecture

Status: signed off by the user 2026-10-16 (all 14 decisions).

Addition 2026-10-30, approved by the user: `llm_kit.graph` (added in katsoft-llm-kit 1.10) joins the graph as the 17th component at Layer 6, and `cli` moves to Layer 7 with `graph` added to its set. The other signed decisions are unchanged.

Addition 2026-11-03, approved by the owner: `llm_kit.relay` (added in katsoft-llm-kit 1.11) joins the graph as the 18th component at Layer 6, and `cli` adds `relay` to its set. The other signed decisions are unchanged.

Addition 2026-11-14, approved by the owner (recorded in the katsoft-libs copy of this document: "Sign off (Recommended)"): `llm_kit.runs` (run records and run stores, added in katsoft-llm-kit 1.26) joins the graph as the 19th component at Layer 7 with the edges `runs -> {schema, graph, pipeline.artifacts}`, and `cli` moves to Layer 8 and adds `runs` to its set. The other signed decisions are unchanged.

Source ownership: the library tree and source tests described below live in
[katsoft-libs](https://github.com/kitaekatt/katsoft-libs). Paths under
`packages/katsoft-llm-kit/` refer to that repository. This marketplace retains
the plugin adapter and integration tests and consumes released PyPI wheels.
Library and plugin releases have independent versions.

Legacy deletion: the llm-scripting-kit, content-pipeline-kit and job-kit plugins were deleted from this repository at the user's direction (migration plan section 7). This document is the design record of the consolidation; passages describing coexistence with, copying from, or freezing those plugins describe the migration period, not the present layout.

## Decision summary

- Create one published plugin, llm-kit, with one release version and one library, llm_kit.
- Consolidate under the final namespace privately, prove differential parity, then restructure one boundary at a time before consumer migration.
- Use 19 import components (16 at the first sign-off, plus `graph`, `relay` and `runs` by the additions above) with the exact acyclic edge set below; namespace initializers re-export nothing.
- Keep completion contracts and capability types below concrete adapters, capability tables, factories, and account probes.
- Route pipeline backend construction through dispatch while preserving every constructor option and injection seam.
- Keep flat jobs and leased pipeline execution separate above shared execution and storage mechanics.
- Preserve job schema 12 (as the common prefix; llm-kit's job ledger is schema 13, see "Job ledger schema 13"), pipeline schema 10, spend-ledger schema 1, DDL, pragmas, and event bytes during coexistence.
- Preserve job-kit's unsupported, undetected one-process-per-ledger stance; preserve pipeline leases and fencing; retain the verdict file's last-writer-wins semantics.
- Publish only llm_kit; keep the old plugins published, installable, and feature-frozen for at least two llm-kit minor versions.
- Migrate qualified skill, agent, workflow, launch-flag, and resumable references before retiring any registration.
- Defer a generic migration runner until differential tests demonstrate a common algorithm worth extracting.
- Require Python 3.12 and raise the four lagging consumer declarations during migration.
- User sign-off on the numbered decisions is required before implementation.

## Ruling, scope, and repository rules

Should read when changing llm-kit public names, registrations, launchers or the bootstrap recognition of llm_kit: [llm-kit-architecture/migration.md](llm-kit-architecture/migration.md#ruling-scope-and-repository-rules).

## Terms and package principles

Must read when adding, splitting or changing the responsibility or extras of an llm_kit component: [llm-kit-architecture/package-boundaries.md](llm-kit-architecture/package-boundaries.md#terms-and-package-principles).

## Proposed source tree

~~~text
packages/katsoft-llm-kit/src/
  llm_kit/
    __init__.py
    schema/
    completion/
    registry/
    scaffold/
    adapters/
    dispatch/
    storage/
    execution/
    jobs/
    pipeline/
      __init__.py
      core/
      artifacts/
      runtime/
      execution/
      analysis/
    frontdoor/
    graph/
    relay/
    runs/
    cli/
~~~

Public symbols are exported from their owning component, never the root.

## Package boundaries

Must read when adding, splitting or changing the responsibility or extras of an llm_kit component: [llm-kit-architecture/package-boundaries.md](llm-kit-architecture/package-boundaries.md#package-boundaries).

## Execution-overlap ruling

The measured execution-overlap recommendation is adopted with a split shared kernel. Flat jobs and leased pipeline execution keep different state machines, schemas, users, and acceptance rules. A job runner owns a call; a pipeline worker claims a unit under a lease and fencing token. Combining them would violate CRP and weaken the pipeline concurrency contract.

Shared bootstrap execution contracts live in execution; SQLite and ownership mechanics live in storage. Product interrupt records, transitions, schemas, and migration loops remain product-owned. A generic migration runner is not in the first contract. Differential parity tests must first show that the legacy runners share an algorithm rather than only similar syntax.

## Exact dependency graph

Must read when adding or changing an import edge between llm_kit components or touching the import-graph guard: [llm-kit-architecture/dependency-graph.md](llm-kit-architecture/dependency-graph.md#exact-dependency-graph).

## Cycles removed

Must read when adding or changing an import edge between llm_kit components or touching the import-graph guard: [llm-kit-architecture/dependency-graph.md](llm-kit-architecture/dependency-graph.md#cycles-removed).

## Optional dependencies

Must read when adding, splitting or changing the responsibility or extras of an llm_kit component: [llm-kit-architecture/package-boundaries.md](llm-kit-architecture/package-boundaries.md#optional-dependencies).

## Namespace and public-name migration

Should read when changing llm-kit public names, registrations, launchers or the bootstrap recognition of llm_kit: [llm-kit-architecture/migration.md](llm-kit-architecture/migration.md#namespace-and-public-name-migration).

## Skills, agents, workflows, and CLIs

Should read when changing llm-kit public names, registrations, launchers or the bootstrap recognition of llm_kit: [llm-kit-architecture/migration.md](llm-kit-architecture/migration.md#skills-agents-workflows-and-clis).

## Sequencing decision

Should read when changing llm-kit public names, registrations, launchers or the bootstrap recognition of llm_kit: [llm-kit-architecture/migration.md](llm-kit-architecture/migration.md#sequencing-decision).

## TanStack insights

Must read when adding, splitting or changing the responsibility or extras of an llm_kit component: [llm-kit-architecture/package-boundaries.md](llm-kit-architecture/package-boundaries.md#tanstack-insights).

## Persisted-state compatibility

Must read when changing an llm-kit ledger schema, DDL, config/credential path or the verdict cache: [llm-kit-architecture/persisted-state.md](llm-kit-architecture/persisted-state.md#persisted-state-compatibility).

### Job ledger schema 13

Must read when changing an llm-kit ledger schema, DDL, config/credential path or the verdict cache: [llm-kit-architecture/persisted-state.md](llm-kit-architecture/persisted-state.md#job-ledger-schema-13).

## Caller consent

User rulings (2026-10-23, verbatim):

> the library does not make any llm calls, the user of the library makes the llm calls, we don't need the user to consent to writing code that makes llm calls

> this principle should be durable

Operative rule: katsoft-* libraries enforce no consent gate on calls a caller's code makes. Cost-class classification may be reported as information. This section supersedes any statement that the library refuses a call without consent. Callers may opt into the library's optional consent layer; its design is docs/planning/shared-lib-packaging/consent-design.md.

## Python, bootstrap, marketplace, and guard changes

Should read when changing llm-kit public names, registrations, launchers or the bootstrap recognition of llm_kit: [llm-kit-architecture/migration.md](llm-kit-architecture/migration.md#python-bootstrap-marketplace-and-guard-changes).

## Decisions for sign-off

Search when checking what one of the 14 signed decisions said or where a legacy module went: [llm-kit-architecture/sign-off.md](llm-kit-architecture/sign-off.md#decisions-for-sign-off).

## Appendix A: legacy module map

Search when checking what one of the 14 signed decisions said or where a legacy module went: [llm-kit-architecture/sign-off.md](llm-kit-architecture/sign-off.md#appendix-a-legacy-module-map).

## Appendix B: evidence

Search when you need the measured consumer-separation or co-change evidence behind the split: [llm-kit-architecture/sign-off.md](llm-kit-architecture/sign-off.md#appendix-b-evidence).
