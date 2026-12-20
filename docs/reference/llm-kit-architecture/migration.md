# llm-kit architecture: migration

Part of [the llm-kit Python package architecture](../llm-kit-architecture.md).

## Ruling, scope, and repository rules

The controlling ruling from 2026-10-16 is:

> how we're going to do this is we're going to create a new plugin called llm-kit which will be the merged plugin. Once this plugin is stable we will migrate customers, freeze the other plugins for a while, and eventually delete them.

The design assumes that llm-kit, llm-scripting-kit, content-pipeline-kit, and job-kit coexist. llm-kit starts from copies; source is not moved out of the old plugins. The old plugins remain published and installable for a freeze of at least two llm-kit minor versions before deletion is eligible.

The merge is a narrow, user-approved exception to plugins/CLAUDE.md, section "Published-plugin boundaries", which otherwise forbids moving content between plugins or creating a unifying plugin. It must still honor that section's rule against shipping maintainer-only material. Renamed or removed names within llm-kit follow docs/reference/deprecation-policy.md; the old plugins instead follow the freeze defined here.

The design proposed this amendment to plugins/CLAUDE.md; this design does not edit that file:

> **Approved consolidation exception: llm-kit.** The user-approved llm-kit merge may copy and restructure behavior from llm-scripting-kit, content-pipeline-kit, and job-kit into llm-kit. The old plugins retain their source during migration and freeze. This exception does not generalize to other plugin-boundary cohesion work. Every renamed or removed public name follows docs/reference/deprecation-policy.md.

Adopted: plugins/CLAUDE.md, "Published-plugin boundaries", paragraph "Approved consolidation exception: llm-kit" (the adopted wording records the legacy plugins' deletion).

## Namespace and public-name migration

Option A, recommended: publish only llm_kit. Consumers change imports and shared_lib_imports once. Bootstrap recognizes both llm_kit and llm_scripting_kit during coexistence; distinct shared-library names avoid cache and .pth collisions.

Option B: llm-kit also publishes llm_scripting_kit, content_pipeline, and job_kit. This is rejected during coexistence because old plugins own those names and shared-library publication is keyed by package name.

Legacy names remain owned and implemented by their old plugins. Once llm-kit is stable, each old plugin receives only a version bump plus README and plugin-description pointers to llm-kit. The frozen release does not import or delegate to llm_kit, and old CLIs remain unchanged. Each old plugin stays published and installable for at least two llm-kit minor versions; during that window it takes no feature changes, only fixes needed to keep it working. llm-kit never publishes the old top-level packages.

*Amendment 2026-10-17 (user ruling):* stability is not a gate. The user ruled: "whether or not llm-kit is stable is absolutely irrelevant as i am the only user". The user is the only user and controls every machine, so "Once llm-kit is stable" above means "now": the pointer-only freezes and consumer migration proceed without a stability decision. Only deleting the old plugins remains the user's call.

| Old surface | New surface |
|---|---|
| Neutral llm_scripting_kit.completion exports | llm_kit.completion |
| Completion transports, runners, endpoint profiles, capability tables | llm_kit.adapters |
| Completion factory exports and policy-facing profile re-exports | llm_kit.dispatch |
| llm_scripting_kit.account network APIs | llm_kit.adapters.account |
| Model/config/credential resolution | llm_kit.registry |
| Declaration, seats, reachability, pacing | llm_kit.dispatch |
| job_kit.* | llm_kit.jobs.* facades |
| Content pipeline audit/provenance | llm_kit.pipeline.analysis.* |
| content_pipeline.cli.scaffold | llm_kit.scaffold |
| Content pipeline artifacts and VCS implementations | llm_kit.pipeline.artifacts.* |
| Content pipeline stages, validation, convergence, seed, VCS port | llm_kit.pipeline.core.* |
| Content pipeline LLM wrappers and spend policy | llm_kit.pipeline.runtime.* |
| Content pipeline backend construction | llm_kit.dispatch.pipeline_backends |
| content_pipeline.execution.* | llm_kit.pipeline.execution.* facades |

## Skills, agents, workflows, and CLIs

The final qualified names are llm-kit:openrouter-account, llm-kit:content-pipeline-domain, llm-kit:background-pipeline, llm-kit:execute-work-unit, llm-kit:workflow-pipeline, llm-kit:pipeline-worker, and llm-kit:run-ready-wave.

Legacy registrations are not converted to refusals. pipeline-worker can be selected explicitly through launch flags, and resumable workflows can persist qualified names. Before activation, implementation must migrate maintained qualified references, launch flags, and resumable records, or provide a tested old-name translator within llm-kit. Frozen registrations keep executing their own unchanged implementations; description wording is not a safety mechanism.

Activation requires all of these machine-checkable conditions:

1. Source and manifest scans find no unsupported old qualified reference.
2. Old-created resumable fixtures resume through both the old name and final llm-kit name.
3. Rollback tests disable llm-kit registration and resume through the old names.

Retirement requires a freeze spanning at least two llm-kit minor versions, zero maintained old references, and zero nonterminal persisted records that require an untranslated old identity. Rollback restores routing to the still-functional frozen registrations; it does not reverse persisted data.

The console script is llm-kit = llm_kit.cli:main, with account, completion, models, jobs, pipeline, frontdoor, and local groups. Old executable names and behavior remain unchanged in the frozen plugins. The new POSIX and .cmd launchers are venv-first and retain redirected-data-root and cached-copy refusals; launcher tests cover both platforms.

## Sequencing decision

Option A, recommended:

1. Consolidate behavior privately under the final llm_kit namespace.
2. Establish old-vs-llm-kit differential parity for API, CLI, events, schemas, state, and failure behavior.
3. Restructure one boundary at a time and enforce the final import graph.
4. Publish and stabilize llm-kit under the final public namespace.
5. Release version-bumped old plugins whose README and description point to llm-kit, with their code and CLIs otherwise unchanged.
6. Migrate consumers, skills, agents, workflows, launch flags, and resumable references once.
7. Keep each old plugin published, installable, and feature-frozen for at least two llm-kit minor versions; accept only fixes needed to keep it working.
8. Retire and delete old plugins only after the migration and persisted-record gates pass.

An llm-kit version may ship before customer migration, but it exposes no temporary public namespace and triggers no migration before the stability gate. A generic migration runner is considered only after differential parity demonstrates reusable behavior.

*Amendment 2026-10-17 (user ruling):* "stabilize" and "the stability gate" in this section are not gates. The user ruled: "whether or not llm-kit is stable is absolutely irrelevant as i am the only user". Steps 5-7 proceed without a stability decision; only step 8's deletion is the user's call.

Option B restructures the private llm_kit tree to the final package boundaries before establishing differential parity; option A establishes parity before restructuring those boundaries. Both options keep the same final public namespace, freeze, consumer migration, rollback checks, and retirement gates. Option B can reduce temporary internal adapters, but parity failures span consolidation and restructuring and are therefore harder to localize. Option B is not recommended.

## Python, bootstrap, marketplace, and guard changes

llm-kit requires Python 3.12. Migration raises requires-python in awesome-kit, workflow-kit, yaml-data-editor-kit, and skills-kit and updates their CI matrices.

Implementation also:

- Adds plugins/llm-kit and its generated marketplace entry.
- Ships llm_kit as the katsoft-llm-kit package, whose one source is packages/katsoft-llm-kit/src/llm_kit; the plugin holds no library source and publishes no shared lib. The plugin imports bootstrap_lib.
- Adds llm_kit to bootstrap first-party recognition while retaining llm_scripting_kit through coexistence.
- Keeps the old interrupt validator constant and adds an llm-kit-specific probe.
- Migrates consumer plugin declarations and shared imports only after parity.
- Keeps all old marketplace entries through their freeze windows.

An AST guard over packages/katsoft-llm-kit/src/llm_kit uses the exact adjacency set above. It counts eager, local, TYPE_CHECKING, and literal dynamic imports; forbids root re-exports and old-package imports; forbids jobs/execution cross-imports; keeps product DDL and migration loops product-owned; and reports both packages, import mode, and line. Implementation proves the guard by observing a forbidden import fail before removing it and observing the test pass.
