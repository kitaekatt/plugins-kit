# Skill Glossary

Canonical terms for skill authoring in this project. Use these terms verbatim in skill documentation, framework references, and conversation about skill design. When a contributor uses different language, re-phrase in these terms to keep usage consistent.

This glossary defines vocabulary only. The contracts that bind these terms into rules -- what a given skill type must contain, recommend, or prohibit -- live in section 6 of [../standards/skill-standards.md](../standards/skill-standards.md) (Search when you need a type's contract). Schemas are floors, not ceilings: authors may add load-bearing keys beyond the schema names below.

Sections are organized by what they describe: Material (physical artifacts), Method (design vocabulary), Skill types (auditable contracts), Orthogonal attributes (independent flags), and Sources (upstream citations). The first two sections preserve their internal sub-groupings (Files/Conventions/External binding, then Principles/Patterns). Every term record carries `keywords:` for routing; source records do not.

```yaml
glossary:
  _schema_version: "1"
  scope:
    covers:
      - Material foundations (files, conventions, external binding)
      - Design method (principles and patterns)
      - Skill type contracts
      - Orthogonal attributes across types
    excludes:
      - Type contracts and audit rules (see ../standards/skill-standards.md sections 6 and 7)
      - Validators and codegen (see scripts/)
      - Integration specifics and platform features
```

## Index

- [glossary-material.md](glossary-material.md). Should read when you need a definition of a skill file kind or body building block (SKILL.md file, reference file, frontmatter, trigger, exclusion, rule, counter, step, checklist, example, gotcha, index, sub-agent binding). Holds `files:` (SKILL.md file, Reference file, Script, Template / asset), `conventions:` (Frontmatter, Trigger, Exclusion, Rule, Counter, Step, Checklist, Example, Gotcha, Index), `external_binding:` (Sub-agent binding).

- [glossary-principles.md](glossary-principles.md). Should read when you need a design principle (audience_claude, crp, ccp, adp, ssot, bottom_up, context_efficiency, tool_call_efficiency, inference_efficiency, investigate_before_answering). Holds `principles:`.

- [glossary-patterns-discovery.md](glossary-patterns-discovery.md). Should read when you need a discovery or context-economy pattern (activation_metadata through conditional_details). Holds `patterns:` ids activation_metadata, exclusion_clause, chat_term_relevance_hints, subdomain_layering, subagent_dispatch, context_budget, progressive_disclosure, domain_specific_organization, conditional_details.

- [glossary-patterns-instruction.md](glossary-patterns-instruction.md). Should read when you need an instruction-calibration or workflow-control pattern (control_tuning through plan_validate_execute). Holds `patterns:` ids control_tuning, explain_the_why, template_scaffold, in_skill_examples, known_gotchas, workflow_checklist, self_correcting_loop, plan_validate_execute.

- [glossary-patterns-procedural.md](glossary-patterns-procedural.md). Should read when you need a procedural, executable-code or discipline pattern (technique through red_flags_list). Holds `patterns:` ids technique, capability, actions, subdomain_config, utility_bundle, autonomy_calibration, query_tool_facade, adversarial_pressure_testing, rationalization_counter_table, red_flags_list.

- [glossary-skill-types.md](glossary-skill-types.md). Should read when you need the definition of a skill type. Holds `skill_types:` ids reference_skill, pattern_skill, technique_skill, technique_wrapper, capability_skill, discipline_skill, domain_skill.

- [glossary-attributes.md](glossary-attributes.md). Should read when you need an orthogonal skill attribute (trigger-model, agent-bundled, harness-targeted, integration, bootstrap, scheduled, script-bundling). Holds `attributes:`.

- [glossary-sources.md](glossary-sources.md). Should read when you need the upstream source behind a citation. Holds `sources:` ids anthropic_best_practices, generative_programmer_14_patterns, obra_superpowers, martin_package_cohesion.
