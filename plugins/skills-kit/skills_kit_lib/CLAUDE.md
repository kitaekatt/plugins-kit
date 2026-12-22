# skills_kit_lib insights

Per-directory insight repository for the plugin-level Python library that powers audit / classify / tag / schema-validation across the skills-kit ecosystem. Insights accumulate from the work that touches this library -- the YAML contract refactor (Phase Y1-Y4), the library extraction (2026-05-19), the verb x artifact reorg, and subsequent audit stress tests; each record carries its own origin.

Must read when changing audit.py, schema_engine.py, markdown_heuristics.py, checks.py, material.py or the shipped standards layer: `docs/reference/skills-kit-lib-insights.md` (13 insight records with detail and provenance; 5 in that file, 8 in the topic files named below the list).
- `strip_code_fences_before_heuristics`: Apply narrative heuristics to body text with fenced code blocks removed; structured data inside fences must not raise type-signal scores.
- `user_only_via_disable_model_invocation`: CORRECTED 2026-09-06: user-only technique-skills (disable-model-invocation true) do NOT skip the ordered-step body requirement at either layer. The version before 2026-09-06 was false.
- `three_audit_states`: audit.py has three runtime states; the staged middle state lets converted skills audit cleanly before pyyaml lands.
- `strict_frontmatter_mode_delegates`: parse_frontmatter(mode="strict") is the only mode that raises. It delegates to bootstrap_lib.skill_material.parse_frontmatter_strict through material.py, and the audit path never imports that binding. Keep both imports out of module top.
- `shipped_standards_criteria_have_evaluators`: A rule that moves out of rule_catalog.RULES into the shipped standards layer (defaults/standards/*-standards.md) keeps only its check in code: a MechanicalEvaluator registered in audit.MECHANICAL_EVALUATORS under the criterion id. Statement, severity and any threshold default live in the standards file. No shim is kept.

Must read when changing schema_engine.py, schema_registry.py or schemas/: `docs/reference/skills-kit-lib-insights-schemas.md`.

Must read when changing check_asset_dependencies_resolve, claude-md-record-floor or check_references_reachable_from_skill_md: `docs/reference/skills-kit-lib-insights-document-checks.md`.

Must read when moving a rule into defaults/standards/, changing audit.MECHANICAL_EVALUATORS, removing a public name from audit.py or changing how user-only skills are audited: `docs/reference/skills-kit-lib-insights-shipped-standards.md`.

```yaml
claude_md:
  _schema_version: "1"
  scope:
    directory: plugins/skills-kit/skills_kit_lib
    covers:
      - schema_engine / schema_registry / rule_fragments design (the typed-unit DSL)
      - schemas/portable, schemas/skill_types, schemas/claude_md (the registered schemas)
      - document_walker (fenced-yaml-block extraction)
      - markdown_heuristics (the heuristic vocabulary used by the legacy markdown fallback)
      - material (the binding to bootstrap_lib.skill_material behind parse_frontmatter's strict mode, and the material command: main, and OUTCOMES, the exit-code contract; md-domain's render lane invokes it through scripts/skills_kit_tool.py)
      - corpus (SKILL.md discovery across user/project/plugin tiers)
      - checks (owner_doc validation and other corpus-level rules)
      - audit / classify / tag (per-skill CLI utilities, invoked via `python -m skills_kit_lib.<module>`)
      - no stdlib-only YAML parsing (dependency posture lives in the parent CLAUDE.md)
      - rule_catalog / standards_resolve (the optional-rule catalog and the layered shipped/user/project standards resolver)
      - defaults/standards (the shipped standards layer) and audit.MECHANICAL_EVALUATORS (its evaluators)
      - schemas/standards (the standards_set portable unit)
      - dirwalk (the shared depth-limited cwd-downward directory walk used by the audit discover scripts)
    excludes:
      - skill content authoring (covered by ../skills/md-domain/references/skill-domain/glossary.md and framework.md)
      - bootstrap-engine internals (covered by plugins/bootstrap/skills/bootstrap/SKILL.md)
  conventions:
    - rule: When extending heuristics, modify markdown_heuristics.py first; audit.py and classify.py both import from there.
      keywords: [SSOT, markdown_heuristics, helper extraction, drift]
      why: Duplicating heuristics between audit.py and classify.py was an early-version mistake; the refactor pulled them into a shared module so a single update reaches both consumers.
    - rule: Custom schema rules go in audit.py as document-level checks evaluated after the walker. Do not embed custom logic inside the schema engine itself.
      keywords: [walker, custom rule, schema flag, validation order]
      why: Engine stays general; custom rules are per-document and benefit from explicit audit-time invocation (the facts-floor evaluator, check_cross_block_drift). Engine should remain reusable across schema types.
    - rule: Audit output rows describe what was checked, not what was good or bad in isolation. Verdict is one of pass/fail/judgment-required/n/a.
      keywords: [verdict vocabulary, four-state output, audit row]
      why: Three-state (pass/fail) loses the conditional-not-fired case (n/a) and the agent-must-judge case (judgment-required). Both are real and deserve their own slot.
    - rule: Every schema declares an owner_doc pointing at the canonical prose spec; the prose spec must contain a valid instance block of the schema's root key.
      keywords: [owner_doc, schema registration, prose spec, drift protection]
      why: Bidirectional drift protection. Schema changes that break the owner doc's example are caught; owner doc edits that drift from the schema are caught. Adding a schema without an owner_doc bypasses this and silently allows drift.
```
