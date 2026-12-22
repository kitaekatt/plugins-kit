# skills_kit_lib insight records: shipped criteria

**Phase / finding identifiers.** [skill-authoring-decisions.md](../../plugins/skills-kit/skills/md-domain/references/provenance/skill-authoring-decisions.md). Search when an origin field cites `Phase Y1`-`Y7`, `Phase 4.x` / `P5` / `P7`, `F-4-2-N` or `Dec-N`.

```yaml
insights:
  - id: user_only_via_disable_model_invocation
    keywords: [user-only, disable-model-invocation, slash-command, technique-skill carve-out, ordered-step exemption, no exemption, Dec-2, dead param]
    summary: "CORRECTED 2026-09-06: user-only technique-skills (disable-model-invocation true) do NOT skip the ordered-step body requirement at either layer. The version before 2026-09-06 was false."
    detail: |
      markdown_heuristics.is_user_only(fm) returns true when frontmatter sets
      disable-model-invocation: true, and type_signals(body, fm) still adds +3 to
      technique-skill score for user-only skills so classify recognizes the type
      even with zero ordered-step entries -- that half stands.

      The retracted claim: "audit.check_technique_skill threads frontmatter so the
      ordered-step row reports n/a for user-only skills". False as shipped --
      check_technique_skill accepted an `fm` parameter but never read it; the
      ordered-step row is FAIL, not n/a, for a user-only technique with no steps.
      The function was removed in skills-kit 0.101.0: the row is the
      technique-ordered-steps criterion of
      defaults/standards/SKILL-legacy-standards.md, whose evaluator reads no
      frontmatter field either.
      tests/skills-kit/test_schemas.py (Dec-2, TestTechniqueSkill::
      test_user_only_still_requires_steps) already pinned the opposite at the
      schema layer: user-only does NOT exempt from steps ("trigger_model is
      metadata"). tests/skills-kit/test_technique_user_only_no_exemption.py pins
      the same fact at this legacy-fallback audit layer.

      The unified TECHNIQUE_SKILL_SCHEMA in schemas/skill_types.py replaced the
      variant-separated schemas, but it does NOT accept output_template
      in place of steps: steps is required with min_len 1 for every technique
      "regardless of trigger_model", and output_template is an optional companion,
      explicitly "not an alternative to steps" (skill_types.py, the technique item
      rule and its header comment). The original entry's "steps OR output_template"
      wording was wrong too and is retracted here.

      The dead `is_user_only` import into audit.py and the dead
      TYPE_RUNNERS["technique-skill"] dict entry were removed; the technique
      rows were later moved to shipped criteria and the TYPE_RUNNERS table left the audit
      path (the name was removed in skills-kit 0.101.0).
    origin: Phase 4.2 audit lessons-learned F-4-2-2 / F-4-2-3; corrected 2026-09-06 by the plugin architecture audit after the claim was found false against shipped behavior and Dec-2.
    added: "2026-04-28"
    updated: "2026-09-06"
  - id: shipped_standards_criteria_have_evaluators
    keywords: [shipped standards, defaults/standards, SKILL-standards.md, CLAUDE-md-standards.md, MECHANICAL_EVALUATORS, mechanical criterion, evaluator registry, threshold_defaults, resolve_shipped, desc-160-char, skill-type-valid, claude-md-import-size, SkillContext, ClaudeMdContext, applies gate, reads_builtin_thresholds, deferred row]
    summary: "A rule that moves out of rule_catalog.RULES into the shipped standards layer (defaults/standards/*-standards.md) keeps only its check in code: a MechanicalEvaluator registered in audit.MECHANICAL_EVALUATORS under the criterion id. Statement, severity and any threshold default live in the standards file."
    detail: |
      To move another rule: add the criterion to the shipped file for its
      file (SKILL-standards.md, SKILL-legacy-standards.md or
      CLAUDE-md-standards.md) with
      enforcement: mechanical (and `threshold: {name, default}` when the
      check reads a limit only that criterion owns), register the evaluator
      with the same id (its `evaluate` takes a SkillContext of frontmatter,
      body, skill dir, and (for the yaml_contract rows) the resolved contract
      root and the parsed YAML units for skill_md, or a ClaudeMdContext of
      path, content, body and parsed claude_md block for claude_md; its
      `applies` gate decides whether the criterion has a row for that
      document at all (the four contract floors return false without pyyaml,
      so they have no deferred row either); its
      `evaluate` returns (label, outcome, note) where the outcome is True
      (pass), False (violated: the criterion's severity maps it to fail or
      judgment-required) or None (n/a: the row appears with verdict n/a, as
      refs-one-hop-deep does with no references/ directory); its
      `reads_builtin_thresholds` names built-in thresholds it reads without
      declaring them; its `section` places the row in the universal or the
      yaml_contract list: check_universal evaluates the universal skill_md
      criteria, audit() the yaml_contract ones after the portable-unit rows
      and the type_specific ones, the legacy per-skill-type heuristics,
      last: their `applies` gate holds only with no staged contract and a
      matching declared skill-type, the context's body is the fence-stripped
      narrative body, and `bare_severity` keeps their real verdict on a
      bare interpreter; the outcome may also be JUDGMENT, a row that is
      judgment-required whatever the severity),
      delete the RULES entry (a criterion id may not
      repeat a catalog id), and run ../../plugins/skills-kit/scripts/gen_standards_doc.py.
      standards_resolve raises when a mechanical criterion has no evaluator,
      when the evaluator and the criterion disagree about the threshold, when
      a criterion declares a built-in threshold, and when an id repeats.
      An evaluator receives only the thresholds its record names.
      audit() and audit_claude_md resolve through
      mechanical_criteria(applies_to, resolved): with no `resolved` it
      applies resolve_shipped(), and without pyyaml it checks that every
      required shipped file exists and emits one deferred row per registered
      evaluator of that file type whose `applies` gate accepts the document.
      check_universal takes skill_criteria as a required keyword, so a direct
      caller states which criteria it evaluates. Provenance: search
      ../../plugins/skills-kit/skills/md-domain/references/provenance/standards-decisions.md for
      shipped_standards_layer_enabled, skill_type_criteria_shipped,
      claude_md_criteria_shipped, body_refs_criteria_shipped,
      contract_floor_criteria_shipped and legacy_heuristic_criteria_shipped.
      Pinned by
      tests/skills-kit/test_shipped_standards.py.

      A check function, constant or parameter that leaves audit.py when its
      rows move is a public-name removal: update every caller in the same
      change and record the entry as removed in
      ../../plugins/skills-kit/contract/public-surface.json (docs/reference/deprecation-policy.md).
      No shim is kept.
    origin: skills-kit 0.92.0, milestone M5 of the configurable-standards work.
    added: "2026-10-16"
```
