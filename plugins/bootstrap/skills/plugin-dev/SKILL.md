---
_schema_version: 1
name: plugin-dev
author: christina
skill-type: technique-skill
description: Use when cross-plugin edge, REQUIRED/REFUSE/DEGRADE, opt-lib probe/enable, model declaration, exec events, interrupts, skill material. Do NOT use for config/md.
---

# Plugin development

Choose REQUIRED when the plugin cannot work without the other plugin. For an
optional edge, choose REFUSE when the artifact would be false without it, or
DEGRADE when the artifact stays true; enabling is DEGRADE's silent sub-case
when the consuming skill can host a consented probe.

```yaml
technique_skill:
  _schema_version: "1"
  identity: Procedure for choosing and applying the REQUIRED / REFUSE / DEGRADE contract for cross-plugin capability edges, and for the shared model-declaration format, execution-event envelope, interrupt contract, and skill-material library.
  scope:
    covers:
      - cross-plugin imports and optional shared-library edges
      - REQUIRED, REFUSE, and DEGRADE branch selection
      - skill-embedded enabling and consented capability probes
      - the shared model-declaration format and its structural validator
      - the shared execution-event envelope, its vocabulary, ordering rules, and sinks
      - the shared interrupt contract, its request shape, validation rules, injected validator, and resolution document
      - the shared skill-material library, its selection, declared-resource and budget rules, frozen text format, provenance report, and consumer probe
    excludes:
      - bootstrap manifest configuration
      - skill and CLAUDE.md authoring standards
  techniques:
    - id: choose_dependency_branch
      name: Choose and apply the cross-plugin dependency branch
      keywords: [cross-plugin import, REQUIRED REFUSE DEGRADE, optional library, skill enabling, silent degradation]
      goal: Select the dependency branch from the plugin's no-owner path and implement the matching mechanics.
      steps:
        - n: 1
          action: Answer whether the plugin can do its job without the other plugin. Classify the edge as REQUIRED when it cannot, or optional when it can.
          expected: One dependency branch is selected.
        - n: 2
          action: For an optional edge, read the no-owner artifact as a user would. Choose REFUSE if it would be false, or DEGRADE if it remains true; use enabling only for the silent artifact-true sub-case with a consuming skill probe host.
          expected: The optional branch and its artifact-truth reason are recorded.
        - n: 3
          action: Load the matching reference, implement its manifest, import, probe, disclosure, and test mechanics, and preserve the no-silent-substitution rule.
          tool: Read the selected reference in this skill's references/ directory.
          expected: The implementation and its state-specific tests match the selected branch.
      gotchas:
        - Enabling is not a fourth branch: absent and too-old capabilities stay silent only when the no-owner artifact remains true.

references:
  - id: optional_plugin_dependencies
    path: references/optional-plugin-dependencies.md
    keywords: [optional plugin dependency, REQUIRED REFUSE DEGRADE, frontier probe, artifact disclosure, cross-plugin import]
    summary: Decision rule for required or optional cross-plugin imports (REQUIRED, REFUSE, DEGRADE), the vocabulary, and the absent, too-old and stale runtime states.
  - id: optional_dependency_mechanics
    path: references/optional-dependency-mechanics.md
    keywords: [REQUIRED mechanics, optional mechanics, shared_lib_imports, install auto, venv.extras, lazy import, frontier probe, remedy command, absent and too-old tests]
    summary: Manifest, import, probe, disclosure, and test mechanics for a REQUIRED or optional (REFUSE or DEGRADE) cross-plugin edge. Must read when implementing those mechanics.
  - id: optional_dependency_review
    path: references/optional-dependency-review.md
    keywords: [reviewer checklist, cross-plugin import review, shipped cases, REFUSE DEGRADE examples]
    summary: How the decision rule applies to the shipped consumers, and the reviewer checklist for a cross-plugin import. Must read when reviewing a change that adds or edits one.
  - id: skill_embedded_enabling
    path: references/enabling.md
    keywords: [skill enabling, consented probe, silent absence, capability advertisement, stale capability, disclosure scope, EN criteria, enabling reviewer checklist]
    summary: Skill-hosted enabling contract for present disclosure and silence when an absent or old capability leaves the artifact true; EN-1..EN-7 criteria, consent rules, anti-patterns, and reviewer checklist.
  - id: model_declaration
    path: references/model-declaration.md
    keywords: [model declaration, models list, registry id, core ids, fable opus sonnet haiku, agent prefix, peer prefix, duplicate id, empty list, bootstrap_lib.model_declaration]
    summary: The one format every plugin uses to declare which models may do a unit of work -- a list of registry ids -- plus the core ids, the deprecated prefixes, and the stdlib-only structural validator.
  - id: execution_events
    path: references/execution-events.md
    keywords: [execution event, event envelope, run identity, seq ordering, usage payload, zero versus unknown, extension event name, schema revision, bootstrap_lib.execution_event]
    summary: The shared envelope every plugin uses to record execution facts in its own store -- the frozen v1 vocabulary, the extension and revision rules, ordering and identity, and the zero-versus-unknown usage rule.
  - id: execution_events_revisions
    path: references/execution-events-revisions.md
    keywords: [schema v2, interrupt event, interrupt phases, INTERRUPT_PAYLOAD_KEYS, schema v3, contract event, CONTRACT_KINDS, CONTRACT_VERDICTS, CONTRACT_PAYLOAD_KEYS, mixed-revision stream]
    summary: The v2 and v3 execution-event revisions -- the attempt-scoped interrupt event, its closed payload and lifecycle rules, and the unit-scoped contract event, its closed payload and stream rules. Must read when emitting or validating a v2 interrupt or v3 contract event.
  - id: execution_events_api
    path: references/execution-events-api.md
    keywords: [make_event, Emitter, emit, EventError, utc_timestamp, usage_payload, validate_stream, InMemorySink, JsonlSink, read_jsonl]
    summary: The bootstrap_lib.execution_event names (constants, vocabulary sets, make_event, Emitter, validators) and its sinks (InMemorySink, JsonlSink modes, read_jsonl). Must read when calling make_event, Emitter, a sink or read_jsonl.
  - id: execution_events_probe
    path: references/execution-events-probe.md
    keywords: [consumer probe, REQUIRED_SCHEMA, SUPPORTED_SCHEMAS, too old, stale module, katsoft-contracts, shared_lib_imports, requires_bootstrap]
    summary: The consumer probe for bootstrap_lib.execution_event -- its states, the remedy each names, a worked v1 example, the manifest declarations, and why a stale module is safe. Must read when writing a consumer probe for bootstrap_lib.execution_event.
  - id: interrupt_contract
    path: references/interrupt-contract.md
    keywords: [interrupt contract, durable interrupt, waiting state, interrupt request, request envelope, request_schema, resolution document, injected validator, json schema subset, decision outcome, replay, expiry, lapse, bootstrap_lib.interrupt_contract]
    summary: The shared contract a plugin checks a durable wait against while keeping the wait in its own store -- the frozen v1 request shape, field rules and limits, the three per-store inputs, the injected validator and the subset literal it must advertise, and what stays in the implementing plugin (store, continuation, outcome policy, event phases).
  - id: interrupt_contract_resolution
    path: references/interrupt-contract-resolution.md
    keywords: [decision_outcome, validate_input, same_resolution, replay, expiry, lapsed, resolution document, canonical JSON]
    summary: Decisions and outcomes, input validation, the replay test, the lapse rule, the resolution document and canonical JSON. Must read when your store resolves an interrupt, tests a replay or a lapse, or writes a resolution document.
  - id: interrupt_contract_probe
    path: references/interrupt-contract-probe.md
    keywords: [consumer probe, REQUIRED_CONTRACT, SUPPORTED_CONTRACTS, SUPPORTED_SUBSETS, too old, requires_bootstrap]
    summary: The consumer probe for bootstrap_lib.interrupt_contract and the validator. Must read when your plugin probes for bootstrap_lib.interrupt_contract or the validator before it records a wait.
  - id: interrupt_contract_api
    path: references/interrupt-contract-api.md
    keywords: [CONTRACT_V1, check_request, parse_request_document, ContractError, RequestError, ValidatorError, REASON_LIMIT, contract revision]
    summary: The bootstrap_lib.interrupt_contract constants, error classes and function signatures, and the revision rule. Should read when you look up a constant, error class or function signature, or add a contract revision.
  - id: skill_material
    path: references/skill-material.md
    keywords: [skill material, skill context, token budget, declared resources, catalog level, full level, provenance report, format version, strict frontmatter, PyYAML, bootstrap_lib.skill_material]
    summary: The shared library that turns caller-named skills into one token-bounded text block with a provenance report -- the selection and its levels, the strict reader, the resources a skill declares and how they are resolved, the budget refusal, duplicate suppression, the frozen format "1" bytes, the report document and its schema id, the PyYAML rule, the consumer probe, and the revision rule.
```
