# skills_kit_lib insight records: document-level checks

**Phase / finding identifiers.** [skill-authoring-decisions.md](../../plugins/skills-kit/skills/md-domain/references/provenance/skill-authoring-decisions.md). Search when an origin field cites `Phase Y1`-`Y7`, `Phase 4.x` / `P5` / `P7`, `F-4-2-N` or `Dec-N`.

```yaml
insights:
  - id: asset_and_floor_document_checks
    keywords: [check_asset_dependencies_resolve, claude-md-record-floor, asset_dependencies, tools tests, union floor, document-level check, path resolution]
    summary: "Two document-level checks added 2026-07-13 (steam-analysis stress test): check_asset_dependencies_resolve resolves every declared asset_dependencies path (top-level or nested in any skill-type unit) AND every domain_skill tools[].tests path against the skill dir then the nearest project root (markers: .git/.hg/.svn/.p4config.txt), FAILing per unresolved path; the shipped criterion claude-md-record-floor (an evaluator in audit.MECHANICAL_EVALUATORS) enforces >=1 record across the claude_md insights/conventions union (the schema no longer requires insights as a key)."
    detail: |
      Both follow the established convention: cross-key/cross-source rules live in
      audit.py after the walker, not in the schema engine. Asset resolution strips a
      ${CLAUDE_PLUGIN_ROOT}/ prefix and a leading slash before trying bases (declared
      paths are skill-dir-relative or project-root-relative by contract). Nested
      asset_dependencies are collected from inside skill-type units the same way
      the facts evaluators collect nested facts (collect_yaml_units does NOT emit
      nested portable units as separate units). Both checks degrade silently without
      pyyaml, consistent with the contract-staged state.
    origin: steam-analysis stress-test feedback gaps 5/7/8 implementation (2026-07-13).
    added: "2026-07-13"
  - id: references_reachable_document_check
    keywords: [check_references_reachable_from_skill_md, orphaned reference, load graph, reachability, unlinked member directory, dangling index entry, two-hop reference, index coverage]
    summary: "Document-level check added 2026-07-15 (home-domain missing-load-graph-edge incident): check_references_reachable_from_skill_md verifies every file under references/ has an edge from SKILL.md (basename or [[stem]] mention; FAIL for a fully-orphaned .md, JUDGMENT for two-hop-only .md and orphaned non-md), every content-bearing member directory is named in SKILL.md (JUDGMENT when not), and every structured index.references[].path / members[].ref path resolves (FAIL when dangling)."
    detail: |
      Un-parks audit-framework.yaml::future_rules.references_reachable_from_skill_md,
      re-homed from references_audit to skill_md_audit (its subject is one skill
      composition -- the per-skill validator's traversal, not the corpus scanner's).
      Severity tiers are deliberate: a references/*.md nobody cites is FAIL (the
      reference_doc surface's designed inbound edge is SKILL.md; an agent with the
      skill loaded cannot discover the file); everything else is JUDGMENT because a
      legitimate counter-case exists (a lib/ dir only imported by scripts, a data
      file consumed by a script and declared via asset_dependencies, a doc reached
      by an intentional sibling citation). Member refs that are sibling skill names
      (ref: md-domain) or slash commands (ref: /md-domain) are skipped by the
      dangling-path resolution -- only slash-qualified relative refs are treated as
      paths (checks.check_domain_members_resolve owns skill-name resolution).
      references/<name>.md-shaped index paths are also skipped there: the universal
      "references cited in body all exist" row already FAILs them (no double report).
      Mention detection is generous on purpose (any basename citation counts, YAML
      blocks included) -- a false negative is cheaper than a false FAIL across the
      fleet. Taxonomy home: skill-audit category L (L_load_graph_gap); the
      keyword-adequacy half of that category is judgment-only, not mechanical.
    origin: |
      home-domain skill audit 2026-07-15 (findings LG-1/LG-3/LG-4): a pytest suite and an orphaned reference existed in the skill but nothing pointed at them; the mechanical validator passed every row.
    added: "2026-07-15"
```
