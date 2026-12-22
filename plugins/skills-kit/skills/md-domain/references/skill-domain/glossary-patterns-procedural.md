# Skill Glossary: Patterns: procedural composition, executable code and discipline

```yaml
glossary:
  patterns:
    - id: technique
      term: Technique
      sub_grouping: Procedural composition
      keywords: [technique, self-contained, how-to, ordered sequence, defined goal, bundled script, gotchas]
      definition: |
        A self-contained how-to: an ordered sequence of steps for accomplishing a defined goal, optionally with a bundled script and known gotchas. A technique is the unit of action-oriented content in a skill. A skill may contain one or more techniques -- the technique-skill type does not imply 1-to-1.

    - id: capability
      term: Capability
      sub_grouping: Procedural composition
      keywords: [capability, technique, structural metadata, user-objective, operation, tool reference, sub-cases, scope axes]
      definition: |
        A technique extended with structural metadata: a user-objective description, an operation/tool reference, optional sub-cases, scope axes, and a pointer to a reference section that owns full mechanics. Capabilities surface action units as discrete, auditable entries with consistent vocabulary and scope. Most commonly used inside domain-skills (where multiple capabilities aggregate under one container), but applicable in any skill that benefits from structured procedural surfaces -- e.g. a technique-skill exposing several variants of an action with shared scope semantics. Capabilities are techniques+.

    - id: actions
      term: Actions pattern
      sub_grouping: Procedural composition
      keywords: [actions, multi-step, recipe, deterministic, capture, tell_user, facade script, narration, ordered sequence]
      definition: |
        A YAML step sequence attached to a sub-domain or capability that encodes a deterministic multi-step recipe. Each step is either a `tool` invocation or a `tell_user` message; the agent runs every step in order rather than improvising. Steps may declare `capture` to extract output fields used as `<field>` placeholders in later steps. When a recipe has 3+ tool calls that always co-occur, pair the action with a facade script (a single subcommand wrapping the sequence and emitting YAML) to avoid tool-call doubling. Single tool calls in or out of an action carry a one-line narration before the call.
      realized_by: [patterns-actions.md]

    - id: subdomain_config
      term: Sub-domain config schema
      sub_grouping: Procedural composition
      keywords: [subdomain config, state terms, operations, scope axes, canonical phrasing, llm-dependent content, dependency order, sub-area record, capability-skill subdomain]
      definition: |
        A legacy structured record (superseded by the `area_config` portable unit in `authoring-patterns/area-config.md`; retained for backward compatibility, so prefer `area_config` when authoring) on a capability-skill that declares a sub-area's runtime configuration: canonical state vocabulary (`state_terms`), supported verbs (`operations`), capability-space axes (`scope_axes`), readback rules (`canonical_phrasing`), LLM-produced fields (`llm_dependent_content`), and capability ordering constraints (`dependency_order`). The schema gives audit tooling a mechanical floor for verifying a sub-area's vocabulary; a capability-skill with multiple sub-areas declares one record per sub-area. Single-area capability-skills omit the field entirely.
      realized_by: [subdomain-schema.md]

    - id: utility_bundle
      term: Utility bundle
      sub_grouping: Executable code
      keywords: [utility bundle, purpose-built scripts, scripts directory, deterministic operations, helper]
      definition: |
        Purpose-built scripts shipped in a `scripts/` subdirectory of the skill, used for deterministic operations rather than asking Claude to regenerate the same helper each time.
      fulfills: [Tool-call efficiency, Inference efficiency, Context efficiency]
      citation: Anthropic best-practices doc

    - id: autonomy_calibration
      term: Autonomy calibration
      sub_grouping: Executable code
      keywords: [autonomy calibration, allowed-tools, frontmatter, pre-approved, hard restriction, over-broad]
      definition: |
        Declaring `allowed-tools` in the SKILL.md frontmatter so the skill is pre-approved to use only the tools it needs. Pre-approval is not the same as a hard restriction; over-broad lists silently grant unintended autonomy.
      citation: Generative Programmer 14-pattern synthesis

    - id: query_tool_facade
      term: Query-tool facade
      sub_grouping: Executable code
      keywords: [query tool, facade, gazetteer, lookup, did-you-mean, YAML output, spelling discovery, catalog index, exact match, substring filter, structured catalog]
      definition: |
        A single facade script with multiple modes wrapping a structured catalog (gazetteer, inventory, directory, configuration tree). Modes provide exact-match lookups by ID/name and substring enumeration; misses return a `did_you_mean:` list of close suggestions rather than silently resolving. Output is YAML on every path. The agent's discipline: when uncertain about canonical spelling, run `list --substring <fragment>` first or accept did-you-mean suggestions before grepping the codebase. Replaces ad-hoc greps and spelling-from-memory with a deterministic, fast lookup surface.
      realized_by: [../authoring-patterns/query-tool-pattern.md]

    - id: adversarial_pressure_testing
      term: Adversarial pressure testing
      sub_grouping: Discipline
      keywords: [adversarial pressure testing, red, green, refactor, baseline failure, subagent, complies, loopholes]
      definition: |
        The RED -> GREEN -> REFACTOR cycle for discipline-skills. RED is the baseline failure: a subagent without the skill violates the rule. GREEN is the skill written so the same subagent now complies. REFACTOR closes loopholes the agent finds under combined pressures (time + sunk cost + fatigue).
      citation: obra/superpowers

    - id: rationalization_counter_table
      term: Rationalization counter table
      sub_grouping: Discipline
      keywords: [rationalization counter table, excuse, reality table, rationalization, baseline agent, refutes]
      definition: |
        An explicit `excuse -> reality` table that names every rationalization the baseline agent produced and refutes it directly.
      citation: obra/superpowers

    - id: red_flags_list
      term: Red flags list
      sub_grouping: Discipline
      keywords: [red flags list, stop signals, self-checking, phrases, code before test, just this once]
      definition: |
        A short list of STOP signals the agent uses for self-checking -- phrases like "code before test", "just this once", "tests after achieve the same purpose."
      citation: obra/superpowers
```
