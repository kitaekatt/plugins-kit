# skills_kit_lib insight records: schema engine and registry

**Phase / finding identifiers.** [skill-authoring-decisions.md](../../plugins/skills-kit/skills/md-domain/references/provenance/skill-authoring-decisions.md). Search when an origin field cites `Phase Y1`-`Y7`, `Phase 4.x` / `P5` / `P7`, `F-4-2-N` or `Dec-N`.

```yaml
insights:
  - id: schema_walker_rule_vocabulary
    keywords: [schema, walker, validator, rule grammar, required, type, min_len, forbid_regex, items, keys, value_schema]
    summary: schema_engine.py uses a small Python-dict rule vocabulary (enumerated in its module docstring); no external schema language.
    detail: |
      Each schema row is a dict using a small fixed rule vocabulary; schema_engine.py's module
      docstring is the SSOT for the key list (it changes in the same diff as the validator).
      Cross-record rules (e.g. the facts-floor evaluator) live in audit.py as document-level checks
      evaluated after the walker. No jsonschema or pydantic dependency.
    origin: Phase Y1 design choice for the YAML contract refactor.
    added: "2026-04-28"
  - id: extra_keys_allowed
    keywords: [extra keys, schema strictness, open record, narration, subagents, skill-specific structure]
    summary: The validator does not reject unknown keys; skill-specific structure (e.g. orchestrate's policy, secrets-kit's invariants) is preserved.
    detail: |
      validate() walks declared schema keys but does not error on additional keys present in the YAML data. This permits skill-specific structured fields the generic schema doesn't cover (e.g. awesome-kit orchestrate's technique_skill carries policy:, and secrets-kit's carries invariants:, alongside the required keys). Forbidden cross-type keys (rules:, counters:, facts:, etc. inside a wrong root) DO fail. The trade: unknown keys pass silently rather than flagging for review. The decision log's Dec-3 (schemas are floors) settles that extra keys are allowed.
    origin: Phase Y4 conversion of local-code-review; proposal recommendation in section E.3.
    added: "2026-04-28"
  - id: owner_doc_bidirectional_drift
    keywords: [owner_doc, schema drift, prose spec, audit, bidirectional protection, instance block]
    summary: Each registered schema declares owner_doc pointing at its canonical prose spec; corpus audit asserts the owner doc contains a valid instance of the schema's root key.
    detail: |
      Every schema in schemas/* declares an owner_doc field (plugin-root-relative path). The
      check_schema_owner_docs_validate() function in checks.py walks the registry, opens each
      owner_doc, finds <root>: blocks via document_walker.collect_yaml_units, and validates each
      instance against its schema. This catches drift in both directions: a schema change that
      adds a required field breaks the owner doc's example; an owner doc edit that drops a
      required key, breaks a type or uses a forbidden key fails validation (other unknown
      keys pass; see extra_keys_allowed). Schemas are Python literals (canonical);
      .md docs are prose specs that must round-trip through validation. The owner_doc field
      does NOT make .md the source of truth -- it's a back-reference, not a forward dependency.
    origin: Library-extraction design (2026-05-19).
    added: "2026-05-19"
  - id: portable_units_vs_skill_type_roots
    keywords: [portable unit, skill type, registry role, mutual exclusion, mixed-type drift]
    summary: Portable units coexist freely; skill-type roots are mutually exclusive within a document.
    detail: |
      schema_registry tracks two role categories: SKILL_TYPE_ROOTS (reference_skill,
      pattern_skill, technique_skill, technique_wrapper, discipline_skill, domain_skill, capability_skill,
      audit_skill) and PORTABLE_UNIT_ROOTS (references, facts, area_config, sub_areas, actions,
      asset_dependencies, standards_set).
      detect_mixed_type_yaml only flags drift on skill-type roots; portable units are
      first-class typed YAML primitives that can attach to any skill-type unit or stand
      alone. claude_md is a third role -- one document type, no mutual exclusion with anything
      because it identifies a CLAUDE.md not a SKILL.md.
    origin: Typed-unit composition design (2026-05-19).
    added: "2026-05-19"
```
