# skills_kit_lib insight records

**Phase / finding identifiers.** [skill-authoring-decisions.md](../../plugins/skills-kit/skills/md-domain/references/provenance/skill-authoring-decisions.md). Search when an origin field cites `Phase Y1`-`Y7`, `Phase 4.x` / `P5` / `P7`, `F-4-2-N` or `Dec-N`.

- [Schema engine and registry records](skills-kit-lib-insights-schemas.md). Must read when changing schema_engine.py, schema_registry.py or schemas/ (`schema_walker_rule_vocabulary`, `extra_keys_allowed`, `owner_doc_bidirectional_drift`, `portable_units_vs_skill_type_roots`).
- [Document-level check records](skills-kit-lib-insights-document-checks.md). Must read when changing check_asset_dependencies_resolve, claude-md-record-floor or check_references_reachable_from_skill_md (`asset_and_floor_document_checks`, `references_reachable_document_check`).
- [Shipped criteria records](skills-kit-lib-insights-shipped-standards.md). Must read when moving a rule into defaults/standards/, changing audit.MECHANICAL_EVALUATORS or removing a public name from audit.py (`shipped_standards_criteria_have_evaluators`, `user_only_via_disable_model_invocation`: user-only technique-skills do NOT skip the ordered-step requirement).

```yaml
insights:
  - id: strip_code_fences_before_heuristics
    keywords: [code fence, fenced block, narrative body, mixed-type false positive, audience-claude, yaml block, stripped body, heuristic over-fire]
    summary: Apply narrative heuristics to body text with fenced code blocks removed; structured data inside fences must not raise type-signal scores.
    detail: |
      markdown_heuristics.strip_code_fences() removes ```...``` blocks before applying type signal heuristics
      (count_ordered_steps, has_recognition_marker, etc.). The principle: structured data inside
      fenced YAML/JSON/python is reference content for machine comprehension, not narrative or
      procedure. Counting ordered list items inside a fenced ```python code block raised technique
      scores on reference-skills (bootstrap mixed-type false positive). markdown_heuristics.has_yaml_block()
      is the inverse signal: presence of a fenced YAML block is a positive reference-content marker.
    origin: Phase 4.2 audit lessons-learned (F-4-2 series); Audience-Claude principle.
    added: "2026-04-28"
  - id: three_audit_states
    keywords: [audit states, yaml-validated, contract-staged, legacy fallback, pyyaml, transition]
    summary: audit.py has three runtime states; the staged middle state lets converted skills audit cleanly before pyyaml lands.
    detail: |
      State 1 (yaml-validated): pyyaml present + a recognized YAML contract block. Schema walker runs, deterministic per-row pass/fail, mixed-type signal deterministic. Legacy heuristics skipped.
      State 2 (contract-staged): pyyaml absent BUT a YAML contract block is detected by regex (root key match). Universal rows pass; YAML contract row reports judgment-required ("install pyyaml to validate"); legacy heuristics skipped (because a contract is staged, just unvalidated). Mixed-type signal deferred.
      State 3 (legacy markdown fallback): no YAML contract block at all. The legacy per-type heuristics run (they are the criteria of the shipped defaults/standards/SKILL-legacy-standards.md, in the type_specific list, with a bare interpreter's real verdicts kept via bare_severity); mixed-type via narrative scoring.
      The middle state was added so the converted skills don't report bogus markdown-heuristic failures during the transition.
    origin: Phase Y1.3 implementation; permission denial on global pip install of pyyaml in this dev env.
    added: "2026-04-28"
  - id: pyyaml_dependency_posture
    keywords: [pyyaml, dependency, stdlib, plugin venv, bootstrap, optional]
    summary: Library-local rule -- do not add stdlib-only YAML parsing; dependency posture itself is stated in the parent plugin CLAUDE.md.
    detail: |
      Dependency posture (pyproject.toml, the venv path, graceful degradation) is stated in
      plugins/skills-kit/CLAUDE.md `dependency_posture`, which loads ambient for work under plugins/skills-kit/. Library-local
      rule: do not add stdlib-only YAML parsing -- the multi-step YAML sequence pattern uses real
      YAML (lists, nested mappings) a hand-rolled subset parser cannot cover (see three_audit_states).
    origin: Phase Y1.1 dependency decision; proposal section E.6.
    added: "2026-04-28"
  - id: domain_member_resolution_check
    keywords: [member resolution, domain members, index.members, capability members, dangling ref, reorg guardrail, member ref resolve, corpus check]
    summary: checks.check_domain_members_resolve asserts every domain-skill (index.members[]) and capability-skill (members[]) member ref/name resolves to a real skill on disk; checks._cli runs it alongside the owner-doc check (python -m skills_kit_lib.checks [repo_root]).
    detail: |
      Companion corpus check to check_schema_owner_docs_validate. Globs
      plugins/*/skills/*/SKILL.md, builds the resolvable name pool from each
      skill's directory name + frontmatter name, then for every skill declaring
      members (domain_skill.index.members[] or capability_skill.members[])
      resolves each member's ref/name -- normalized by stripping a leading '/'
      and any 'plugin:' qualifier -- against the union of ALL on-disk skill names
      repo-wide, so same-plugin and cross-plugin refs both resolve. Catches the
      common reorg failure: a ref left pointing at a renamed/moved/never-created
      skill. Degrades silently without pyyaml (parse_skill_md can't populate
      body_contract), consistent with the contract-staged state (see
      three_audit_states). Codified in checks.py + tests/skills-kit/test_domain_members_resolve.py.
    origin: |
      skills-kit verb x artifact reorg, P3 make-testable step (2026-05-31). The
      reorg re-wires md-authoring / md-audit members; a script guard makes a
      mis-pointed member fail the audit instead of dangling silently.
    added: "2026-05-31"
  - id: strict_frontmatter_mode_delegates
    keywords: [strict mode, parse_frontmatter strict, StrictFrontmatterError, SkillMaterialUnavailable, skill_material, bootstrap_lib binding, material.py, never degrades, audit path, lazy import, requires_bootstrap]
    summary: "parse_frontmatter(mode=\"strict\") is the only mode that raises. It delegates to bootstrap_lib.skill_material.parse_frontmatter_strict through material.py, and the audit path never imports that binding."
    detail: |
      light and full degrade (None with no block; full gives empty fields on
      invalid YAML or no pyyaml), and audit, classify, tag and corpus rely on
      that. strict raises instead: StrictFrontmatterError (a ValueError, the
      library's FrontmatterError as __cause__) for no block, invalid YAML or a
      non-mapping, and material.SkillMaterialUnavailable (an ImportError with
      state "absent", "too-old" or "no-pyyaml") when the library cannot be
      used. A missing PyYAML is never reported as invalid frontmatter.
      material.load_skill_material probes every call skills-kit makes before
      returning the module; its SKILL_MATERIAL_BOOTSTRAP constant is at most
      requires_bootstrap in ../../plugins/skills-kit/bootstrap.json, which also covers the
      katsoft-llm-kit package handling (0.160.0). markdown_heuristics imports
      the binding inside the strict branch only, so importing it (as every
      audit caller does) imports neither material nor bootstrap_lib, and the
      audits run unchanged against an older bootstrap_lib. Keep both imports
      out of module top. Pinned by tests/skills-kit/test_frontmatter_strict.py
      and tests/skills-kit/test_skills_kit_bootstrap_manifest.py.
    origin: explicit-skill-context plan, unit SC4 (decision SC-D9).
    added: "2026-09-30"
```
