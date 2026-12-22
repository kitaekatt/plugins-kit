# Skill Glossary: Skill types

```yaml
glossary:
  skill_types:
    - id: reference_skill
      term: Reference-skill
      keywords: [reference-skill, facts, lookup, api specs, syntax guides, vocabulary, glossaries, atomic, no procedure]
      definition: |
        A skill whose content is pure facts and lookup -- API specs, syntax guides, project conventions, vocabulary glossaries, error and symptom tables. No procedure, no rule, no workflow. Atomic; composes from nothing.
      source: obra/superpowers (line 69)

    - id: pattern_skill
      term: Pattern-skill
      keywords: [pattern-skill, mental model, way of thinking, problem class, teaches recognition, atomic, peer]
      definition: |
        A skill that teaches a mental model -- a way of thinking about a class of problem. Teaches recognition, not procedure. Atomic; peer of reference-skill.
      source: obra/superpowers (line 66)

    - id: technique_skill
      term: Technique-skill
      keywords: [technique-skill, procedure, ordered steps, techniques, user-only attribute, script-skill]
      definition: |
        A skill whose primary content is one or more *techniques* (the procedural pattern). Composes pattern + reference into procedure(s), and may bundle scripts as canonical executable forms. A technique-skill invoked only by user slash command (rather than by LLM auto-discovery) carries the `trigger: user-only` attribute; `script-skill` is a retired name for this case; use the attribute.
      source: obra/superpowers (line 63)

    - id: technique_wrapper
      term: Technique-wrapper
      keywords: [technique-wrapper, repeat invocation, stub skill, procedure in references, one numbered step, wrapper_max_lines]
      definition: |
        A technique-skill packaged for repeat firing: SKILL.md is a short prose stub with one numbered step that follows a procedure document under `references/`, so a skill invoked many times in a session re-injects the stub and not the procedure. It carries no YAML contract block in the normal case and is identified by its declared `skill-type: technique-wrapper`, never by body signals.
      source: skill-standards.md section 3.3

    - id: capability_skill
      term: Capability-skill
      keywords: [capability-skill, wrapper, external capability, tool wrapper, mcp wrapper, api wrapper, service wrapper, layering manifest, capabilities at root]
      definition: |
        A skill whose primary content is a structured set of *capabilities* (techniques+ per the Capability pattern) wrapping an external capability provider -- a tool, MCP server, API, service, IDE, framework, or harness. The skill brings the external thing into the project's workflow with project-specific setup, conventions, and gotchas. Conceptually IS-A technique-skill: capabilities are techniques+, so capability-skill is a technique-skill with stronger structural requirements on each technique. The schema requires `capabilities:` at root (replacing technique-skill's `techniques:`), an `external_capability` declaration naming what is wrapped, a `layering` manifest declaring how content is allocated across CLAUDE.md / SKILL.md / references/, and >=1 capability-skill-level gotcha. Member skills + Conditional Loading + aggregated capability surface fire conditionally when capabilities grow into separate skills.
      source: "project addition (no upstream canonical reference; provenance: references/provenance/skill-authoring-decisions.md dec_6)"

    - id: discipline_skill
      term: Discipline-skill
      keywords: [discipline-skill, enforces rule, pressure, wraps, target, rules, counters, compliance]
      definition: |
        A skill that enforces a rule under pressure. Wraps a target technique-skill or pattern-skill with rules + counters and demands compliance even when faster alternatives exist.
      source: obra/superpowers (line 399, Discipline-Enforcing Skills)

    - id: domain_skill
      term: Domain-skill
      keywords: [domain-skill, container, leaf skills, references, patterns, techniques, disciplines, knowledge area, ambient context]
      definition: |
        A container skill that gathers leaf skills (references, patterns, techniques, disciplines, scripts) for a knowledge area. Loading a domain-skill primes the LLM with awareness of the whole set; specific members load via their own triggers when relevant. Often paired with a sub-agent that auto-loads the domain-skill on session start.
      source: project addition (no upstream canonical reference)
```
