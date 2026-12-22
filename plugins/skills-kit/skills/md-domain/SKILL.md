---
_schema_version: 1
name: md-domain
author: christina
skill-type: domain-skill
description: Use when auditing/authoring/generating/analyzing SKILL.md, CLAUDE.md, docs or rendering a skill prompt. Do NOT use for knowledge-encoding/update-documentation.
disable-model-invocation: false
user-invocable: true
argument-hint: "[audit|author|generate|analyze|render] [skill|claude-md|project-doc|references|<directory>] [<path>|--diff|jobs <dir>] [--coverage <dir>] [--review] [--density] [--json] [--advanced] [--budget <n>] [fast]"
---

# md-domain

Front door for auditing, authoring, generating, analyzing, and rendering
project markdown. Use the [operator guide](references/operator-guide.md) for
dispatch, argument grammar, and procedures. The guide owns the lane registry;
keep its consistency checks aligned.
For each task, load the selected lane procedure and artifact standards.

## Binding rules

- Follow the user's scope. Never widen an audit or invent a constraint.
- Pass the selected standards document **verbatim** to every delegated worker.
- A brief handed to another agent states no constraint or rule it cannot cite.
  Each cites the user's quoted words or a `file:line`. An uncitable constraint
  the author thinks is needed is a proposal for the user, never a brief rule.
- Accept delegated audit or remediation only after a fresh re-audit verdict,
  not on the worker's own report.
- Every breached size threshold is FAIL by default, NON-COMPLIANT, and FIX. `size_violation: improve` makes it advisory with disposition IMPROVE. Remediate
  to at most 0.8X by relocating content; a plan that cannot reach it states the
  shortfall and is not applied. Progressive disclosure may guide placement but
  cannot waive a size failure.
- Present audit findings on the review page built by `scripts/review_page.py`
  (audit lane, Step 3), never as an inline list. Every finding carries a
  recommended default, so the user can answer "do the defaults".
- `NOT-AUDITED` is not a pass. In review mode, count declined files separately.
- `--review` applies to skill, CLAUDE.md, and project-document audits only. For
  references, explain the lane does not support it and stop.
- Generate requires analyzed or persisted coverage. Existing CLAUDE.md means
  regeneration; follow section 6.4 of its standards.

## Shipped size thresholds

Configured values take precedence. Each overage is FAIL / FIX by default; `size_violation: improve` makes it advisory. An unread project document has no size limit.

| Artifact / check | Threshold |
|---|---:|
| SKILL.md or CLAUDE.md body | 500 effective lines or ~3000 tokens |
| Root / child CLAUDE.md or AGENTS.md | 200 / 60 effective lines |
| Project document read by agents (`readReach: agent-read`) | 500 effective lines or ~3000 tokens |
| Skill reference document (`references/*.md`) | 500 effective lines or ~3000 tokens |
| Skill description / name | 160 / 64 characters |
| Technique wrapper / imported target | 40 / 50 lines |

There are no sibling domains. Adjacent skills handle knowledge encoding,
materialized insights, and end-of-session documentation review.

```yaml
domain_skill:
  _schema_version: "1"
  identity: The front door for auditing, authoring, generating, analyzing, and rendering project markdown.
  companions:
    siblings: []
    note: There are no sibling domains; adjacent skills own knowledge encoding, materialized insights, and end-of-session review.
  scope:
    covers: [dispatch, artifact standards, procedures, placement, configuration]
    excludes: [encoding insights, end-of-session review, invoking audited skills]
  orientation:
    summary: Route by verb and artifact; use the registered lane, its procedure, and artifact standards. Placement follows cohesion-principles.md.
  index:
    references:
      - id: operator_guide
        path: references/operator-guide.md
        keywords: [dispatch, invocation, review, argument grammar]
        summary: Lane registry, routing details, and domain operating contract.
      - id: standards
        path: references/standards/
        keywords: [standards, audit, artifact, criteria]
        summary: Per-artifact requirements.
      - id: lanes
        path: references/lanes/
        keywords: [lane, procedure, audit, generation]
        summary: Audit, generation, coverage, and render procedures.
      - id: authoring_patterns
        path: references/authoring-patterns/
        keywords: [authoring, pattern, composition, content]
        summary: Reusable document-authoring patterns.
      - id: skill_domain
        path: references/skill-domain/
        keywords: [domain, schema, skill, report]
        summary: Skill-kit domain schemas and detailed guidance.
      - id: provenance
        path: references/provenance/
        keywords: [provenance, decisions, history, standards]
        summary: Historical decisions and rationale.
      - id: framework
        path: references/audit-framework.md
        keywords: [framework, audit, registry, terms]
        summary: Audit framework concepts.
      - id: authoring_standards
        path: references/authoring-standards.md
        keywords: [authoring, standards, yaml, criteria]
        summary: Additive standards authoring.
      - id: capability_boundaries
        path: references/capability-boundaries.md
        keywords: [capability, boundaries, scope, audit]
        summary: Capability and scope boundaries.
      - id: coverage_gap
        path: references/coverage-gap.md
        keywords: [coverage, gap, directory, analysis]
        summary: Coverage-gap details.
      - id: deferred_defects
        path: references/deferred-defects.md
        keywords: [deferred, defects, audit, handling]
        summary: Deferred defect handling.
      - id: reference_taxonomy
        path: references/references-finding-taxonomy.md
        keywords: [references, findings, taxonomy, disposition model, scanner-rule dispositions, hard-dep, soft-ref, name-mismatch, shadowed]
        summary: Disposition model and scanner-rule default dispositions for cross-reference findings.
      - id: reference_finding_categories
        path: references/references-finding-categories.md
        keywords: [references, categories, A-K, detection signals, remediation]
        summary: Cross-reference finding categories A-K.
      - id: reference_remediate_brief
        path: references/references-remediate-brief.md
        keywords: [references, FIX payload, remediate brief, template]
        summary: Per-file FIX payload template for references remediation.
      - id: cohesion_principles
        path: references/cohesion-principles.md
        keywords: [placement, CCP, CRP, ADP, summarize_and_reference, link forms]
        summary: Document placement principles and link forms.
      - id: configuring_standards
        path: references/configuring-standards.md
        keywords: [config.yaml, thresholds, size_violation, lane_models, fix_mode, disable rule]
        summary: Standards configuration and threshold overrides.
```

## Conditional Loading

- Dispatch and argument grammar: `references/operator-guide.md`
- Standards: `references/standards/`; procedures: `references/lanes/`
- Placement: `references/cohesion-principles.md`
- Configuration and thresholds: `references/configuring-standards.md`
- Tooling source: [scripts](scripts/) and [workflow](workflow/)
- Reference browser: [index.html](references/index.html)
