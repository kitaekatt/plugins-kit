# Skill Types Framework

This document defines the **contracts** that skills in this project must
satisfy. Per SSOT, vocabulary lives in `glossary.md` -- types,
building blocks, patterns, principles, and attributes. Read the glossary
first; this document references entries by name without redefining them.

## Canonical contract surface (schema v1, locked 2026-04-28)

The **canonical** contract per skill type is the YAML schema declared in
`${CLAUDE_PLUGIN_ROOT}/skills_kit_lib/schema_registry.py` (with the schema
literals in `skills_kit_lib/schemas/`). Each
skill carries a `<type>:` YAML block in its SKILL.md body; the audit
script validates that block against the schema. A skill is well-formed
when its YAML contract block parses successfully against its type's
schema.

Schema v1 was locked after all six existing plugins-kit skills converted
cleanly. Future schema changes ship as v2 alongside v1; the validator dispatches by `_schema_version:` in each
skill's YAML root.

The structurally-repetitive framework content below is captured as YAML records. The per-type contract tables for human review are in ../standards/skill-standards.md section 6; skills_kit_lib/schema_registry.py is authoritative on divergence.

```yaml
framework:
  _schema_version: "1"
  scope:
    covers:
      - what every skill must satisfy regardless of type (description requirements, schemas-as-floors, content-form choice)
      - the framework's two design goals (auditability, robustness)
      - the conditional-requirement grammar
      - the audit procedure for an existing skill
      - open questions awaiting real-world friction signal
    excludes:
      - vocabulary (lives in glossary.md)
      - the per-type contracts (markdown tables in ../standards/skill-standards.md section 6; canonical machine form in skills_kit_lib/schema_registry.py)

  schemas_are_floors:
    summary: "Per-type schemas enforce the required minimum, not a ceiling: extra structured keys are allowed, `forbidden_keys:` signals cross-type drift, and `anti_patterns` is a promoted optional extension."
    see: ../standards/skill-standards.md section 2.2

  framework_goals:
    summary: "Auditability (evaluable against a defined contract) and robustness (consistent across calls, resists organic decay)."
    see: ../standards/skill-standards.md section 2.5

  conditional_requirements:
    summary: "IF condition (testable by criterion) THEN pattern or block is required; there is no 'recommended' category."
    see: ../standards/skill-standards.md section 2.4

  description_requirements:
    summary: "Every description meets the length (<=160 chars), directive form, clear condition, cost-justified and exclusion-clause rules."
    see: ../standards/skill-standards.md section 2.1

  content_form_choice:
    summary: "YAML by default for LLM-facing content; prose only when naturally narrative; embedded YAML in a markdown wrapper."
    see: ../standards/skill-standards.md section 2.3

  compositional_order:
    summary: "Author bottom-up: reference and pattern skills, then technique, then discipline, then domain."
    see: ../standards/skill-standards.md section 4.1

  auditing_procedure:
    keywords: [audit procedure, mixed-type check, contract checklist, audit criterion]
    mixed_type_check:
      summary: "Check for multiple types before running a contract; split a mixed-type skill along its type boundaries."
      see: ../standards/skill-standards.md section 5.1
    steps:
      - n: 1
        action: identify the declared (or implicit) type
        detail: "If the skill claims none, infer from content shape."
      - n: 2
        action: run the contract checklist
        detail: "Required blocks present? Required patterns applied? Conditional requirements: do any conditions hold, and if so are the required patterns present? Any prohibited patterns?"
      - n: 3
        action: run the audit criterion
        detail: "This is the behavioral test, not a static check."
    worked_example_writing_skills: |
      Applied to `writing-skills`: it teaches discipline-skill authoring (RED/GREEN/REFACTOR with adversarial subagents) and presents that approach as universal. Under this framework that fits the discipline contract correctly but is the wrong shape for the other four types. A redraft should:
      
      1. Assume the glossary.
      2. Lead with this framework's contracts.
      3. Scope the existing red/green/refactor pressure-testing content to the discipline-skill contract.
      4. Provide per-type contract checklists and audit criteria.

  open_questions:
    - id: q1_five_types_granularity
      keywords: [five types, granularity, technique-skill user-only attribute, script-skill collapse]
      question: "Are the skill types the right granularity?"
      context: |
        Specifically, does collapsing the previous `script-skill` into `technique-skill` with a `trigger: user-only` attribute lose anything important about user-invoked workflows?
    - id: q2_harness_targeted_type_status
      keywords: [harness-targeted, type vs attribute, audit criterion change]
      question: "Does `harness-targeted` deserve type status?"
      context: |
        It changes the audit criterion (verify the harness reflects the change) more than other attributes do. It is treated as an attribute.
    - id: q3_prohibited_patterns_strictness
      keywords: [prohibited patterns, discipline hedge prohibition, rule-with-exception]
      question: "Are the prohibited patterns per type too strict?"
      context: |
        Notably: discipline-skills prohibit hedging. Real rules often have legitimate exceptions; should the contract distinguish "rule" from "rule-with-exception"?
    - id: q4_index_block_machine_readable
      keywords: [index machine-readable, conditional loading, automated audit of index]
      question: "Should the `index` block in domain-skills be machine-readable?"
      context: |
        A YAML or table of `{name, trigger, file}` would enable automated audits.
```

## Content allocation across CLAUDE.md / SKILL.md / references/

A separate-from-type principle allocating content across the three load levels. Must read when allocating content across CLAUDE.md, SKILL.md and references/: [../standards/skill-standards.md](../standards/skill-standards.md) section 3.

### L1 -- CLAUDE.md (ambient, always loaded)

Content the agent needs in MOST sessions to avoid a failed tool call or a convention violation. Must read when deciding whether a fact is ambient: [../standards/skill-standards.md](../standards/skill-standards.md) section 3.

### L2 -- SKILL.md (triggered, loaded on activation)

Content a fresh agent needs to navigate to the right reference once the trigger fires. Must read when deciding what a SKILL.md body holds: [../standards/skill-standards.md](../standards/skill-standards.md) section 3.

### L3 -- references/*.md (on-demand, loaded by name)

Content relevant only when one specific advanced situation fires. Must read when deciding what moves to references/: [../standards/skill-standards.md](../standards/skill-standards.md) section 3.

### The contested boundary: L1 vs L2

Frequency of need plus cost of absence decides between L1 and L2; the allocation is required for capability-skill and the default guide elsewhere. Must read when a fact could sit in either CLAUDE.md or SKILL.md: [../standards/skill-standards.md](../standards/skill-standards.md) section 3.

### CRP is the test for L2 -> L3 splits

Split a SKILL.md only where sections serve different reading tasks; the >500-line / >3000-token size limit is a hard FAIL that CRP cannot waive. Must read when planning a SKILL.md split or a size remediation: [../standards/skill-standards.md](../standards/skill-standards.md) section 3.1.

### When to consolidate skills into a domain (the merge direction)

Merge only when 2+ doer-type skills (technique / capability / audit) share one subject; the corpus inventory (`/md-domain audit skill hierarchy`) flags candidates. Must read when deciding whether existing skills merge into a domain-skill: [../standards/skill-standards.md](../standards/skill-standards.md) section 4.3.

### Shared references across sibling domains stay standalone

A reference cited by 2+ sibling domains stays standalone, because folding it into one severs the others' edge to it. Must read when a reference has more than one consuming domain: [../standards/skill-standards.md](../standards/skill-standards.md) section 4.4.

### Specialization by artifact (a second merge axis)

A domain may also group members by artifact specialization (`skill` is-a `md` plus a contract), under the same CRP gate as merge-by-subject. Must read when members differ by artifact rather than by operation: [../standards/skill-standards.md](../standards/skill-standards.md) section 4.5.

### Broader union domains over sub-domains (union vs nest)

A domain member may itself be a domain when the parent selectively dispatches into one sub-domain (union, allowed) rather than co-loading them all (nest, prohibited); `md-domain`'s dispatch table applies the same discipline. Must read when one domain routes to another: [../standards/skill-standards.md](../standards/skill-standards.md) section 4.6.

### Visibility criterion for examples and anti-patterns

At the example/anti-pattern grain: L1 if COMMON, L2 if DIRECTLY RELATED to why the skill is invoked, L3 if ESOTERIC. Must read when placing a single gotcha, anti-pattern or example: [../standards/skill-standards.md](../standards/skill-standards.md) section 3.2.

## Portable typed units

A *typed unit* is a top-level YAML key with a registered schema. Skill-type units (`reference_skill`, `pattern_skill`, `technique_skill`, `technique_wrapper`, `discipline_skill`, `domain_skill`, `capability_skill`, `audit_skill`) are the per-skill contracts; portable units (`references`, `facts`, `asset_dependencies`) may sit nested or top-level, in any fenced block. Must read when placing or validating a portable unit: [../standards/skill-standards.md](../standards/skill-standards.md) section 5.2.

See the `typed_unit_composition` fact in `../authoring-patterns/content-authoring-disciplines.md` for the design rationale and worked encoding examples.

## Runtime asset dependencies and script contracts

Declare every repo file a skill consumes at runtime in `asset_dependencies:` (its `invariant` names the SSOT a bundled script tracks), and declare skill-shipped script tests on `tools[].tests`. Must read when a skill's scripts or tool-argument examples embed repo paths: [../standards/skill-standards.md](../standards/skill-standards.md) section 5.3.

## Type contracts

A skill claiming a type satisfies its required rows and the conditionally required rows whose conditions hold; `skills_kit_lib/schema_registry.py` wins on divergence. Must read when checking a skill against its type contract: [../standards/skill-standards.md](../standards/skill-standards.md) section 6 (YAML-safe quoting for taxonomy strings: section 5.6). The examples per type:

### reference-skill

Examples: `/bootstrap` (plugins-kit) -- engine behavior reference, config schemas, remediation lookup tables. Generally: any skill that primarily collects facts, conventions, or syntax for retrieval.

### pattern-skill

Examples: `flatten-with-flags`, `test-invariants`, `reducing-complexity` (from the obra/superpowers public skill set). In plugins-kit: `materialized-output` (skills-kit).

### technique-skill

Examples: `condition-based-waiting`, `root-cause-tracing` (from obra/superpowers); `/cache-report`, `/p4-code-review`, `/git-code-review` (plugins-kit, all `trigger: user-only`).

### capability-skill

Examples: a skill wrapping a CLI tool (e.g. version-control mirror operations); a skill wrapping an MCP server's tool surface; a skill wrapping a third-party API for a specific project workflow; a skill wrapping the Claude Code harness's exposed surfaces (hook system, settings, MCP config, status line, slash-command runtime) with project-specific conventions -- declared with `kind: harness`. Harness-targeted skills are eligible when their content shape is capabilities-wrapping-an-external-thing; harness-targeted skills whose content is rules / lookup tables / techniques stay in their respective non-capability types and use the `harness-targeted: true` frontmatter flag for cross-cutting categorization. In plugins-kit: `task` (task-kit), `ue-python-api` and `ue-mcp-server` (unreal-kit).

### discipline-skill

Examples: red/green/refactor discipline (write test first; rationalization counters for "too simple to test", "tests after achieve the same purpose", etc.) is the canonical reference shape for this type. plugins-kit has no discipline-skill.

### audit-skill (container)

An audit-skill's per-artifact criterion-check loop is validation-as-shape, a procedure-level pattern rather than a separate type: see the Composition note under audit-skill in [../standards/skill-standards.md](../standards/skill-standards.md) section 6.

Examples: the `audit_references` lane (via `/md-domain audit references`) -- audits markdown corpus for broken skill cross-references; A--K taxonomy with detection signals per scanner output kind; AUTO/DISCUSS/SPECIAL dispatch routes findings to background-agent fixes or foreground user conversation. The `audit_skill` and `audit_claude_md` lanes (via `/md-domain audit skill` / `/md-domain audit claude-md`) -- single-artifact subject (or list-of-artifacts via the cwd-relative selection helper); taxonomy maps the framework's required-blocks / cohesion / hygiene check failures to remediation buckets.

### domain-skill (container)

Examples: `/unreal-domain` (unreal-kit) -- Unreal Engine automation domain that routes to its member skills over one shared UE runtime; `/md-domain` (skills-kit).

## Instance examples

Should read when you need the smallest legal instance of a schema root key: [schema-fixtures.md](schema-fixtures.md).
