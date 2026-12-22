# Skill Glossary: Material

```yaml
glossary:
  files:
    - term: SKILL.md file
      keywords: [skill.md, frontmatter, body, l2 layer, progressive disclosure, required main file]
      definition: |
        The required main file of every skill. Holds the YAML frontmatter and the markdown body. The L2 layer of progressive disclosure: loaded when the skill is invoked -- its trigger matches, the user runs its slash command, or a paired agent auto-loads it.

    - term: Reference file
      keywords: [reference file, supplementary markdown, l3 layer, one-hop-deep, on demand]
      definition: |
        Supplementary markdown in the skill directory, linked from SKILL.md and loaded on demand when its link is followed. The L3 layer of progressive disclosure. Reference files should be one hop deep from SKILL.md, not nested -- Claude tends to read partial content from deeply-nested references.

    - term: Script
      keywords: [script, executable, python, shell, stdout, bundled, user-only distinction]
      definition: |
        An executable file (Python, shell, etc.) shipped inside a skill. The agent runs the script via bash but never loads its contents into the conversation; only the script's stdout/stderr enters context. Do not confuse the *script* file block with the `trigger: user-only` attribute -- a script is a file you ship; user-only is how a skill is invoked.

    - term: Template / asset
      keywords: [template, asset, template.docx, config.json, lookup table, csv, non-executable resource]
      definition: |
        A non-executable resource: a `template.docx`, a `config.json`, a lookup table CSV. Loaded only when SKILL.md instructs the agent to read it.

  conventions:
    - term: Frontmatter
      keywords: [frontmatter, yaml header, skill.md top, name, description, allowed-tools, metadata]
      definition: |
        The YAML header at the top of a SKILL.md file. Holds `name` (<=64 chars, lowercase letters/numbers/hyphens, no reserved words "anthropic" or "claude"), `description` (<=160 chars; see Trigger entry for content rules), and optionally `allowed-tools` and `metadata`.

    - term: Trigger
      keywords: [trigger, directive clause, description field, use when, invoke when, cost-justified]
      definition: |
        The directive clause inside the `description` field. The single signal Claude uses to decide whether to load the skill, and the only purpose the description serves. A trigger must:

        - Be **directive**: "Use when..." or "Invoke when...". Capability summaries ("Enables...", "Provides...", "Manages...") cause Claude to follow the description instead of reading the body.
        - Name a **clear, unambiguous condition** for invocation. If the condition isn't crisp, the skill's design probably has a deeper flaw -- the skill is doing too much or doesn't have a real role.
        - Be **cost-justified, not over-aggressive**. Every skill load is tokens and a tool-call boundary; the trigger condition must justify that cost. A description that fires on topical adjacency ("...for any Python work...", "...whenever you read code...") violates the user's trust by burning tool calls without bringing value.
        - Stay within the **length budget** (<=160 chars). A description that doesn't fit in 160 chars is summarizing capability, not naming a trigger.

    - term: Exclusion
      keywords: [exclusion, do not use for, clause, overtriggering, adjacent topics]
      definition: |
        A "Do NOT use for..." clause appended to `description`. Prevents overtriggering on adjacent topics. Cited in the literature as the single most important sentence in many skill descriptions because positive triggers alone do not bound the activation surface.

    - term: Rule
      keywords: [rule, must, must not, discipline-skill, statement]
      definition: |
        A single MUST/MUST NOT statement in the body of a discipline-skill. A rule without a counter is incomplete.

    - term: Counter
      keywords: [counter, rationalization, rebuttal, loophole, excuse, reality, table]
      definition: |
        The rationalization rebuttal that closes a loophole on a rule. Lives next to the rule it protects, typically in an `excuse -> reality` table. A discipline-skill needs a counter for every rationalization observed in baseline testing.

    - term: Step
      keywords: [step, ordered instruction, procedure, technique-skill, ordered]
      definition: |
        One ordered instruction in a procedure. Steps live in technique-skills and in the procedural sections of script-bundled domain-skills.

    - term: Checklist
      keywords: [checklist, copyable, tickable, list, tick-off, procedure]
      definition: |
        A copyable, tickable list the agent pastes into its response and ticks off as it progresses. Used for procedures with more than three steps. Each turn's unchecked items are what raise the bar against premature completion claims.

    - term: Example
      keywords: [example, input output pair, tone, format, detail level, embedded]
      definition: |
        An input/output pair embedded in the skill body. Shows tone, format, and detail level more clearly than prose can. Strong enough that style bias in examples reproduces across all invocations -- the example set should span the variation the skill needs to support.

    - term: Gotcha
      keywords: [gotcha, failure mode, documented, real runs, happy path]
      definition: |
        A documented failure mode observed in real runs. Often the most valuable content in a mature reference-skill or technique-skill -- happy paths Claude can usually figure out; gotchas it cannot.

    - term: Index
      keywords: [index, member skills, triggers, container skills, domain-skills]
      definition: |
        A list of member skills with their triggers, used by container skills to declare what they aggregate. The only convention specific to domain-skills.

  external_binding:
    - term: Sub-agent binding
      keywords: [sub-agent binding, paired agent, auto-load, agent-bundled, session start]
      definition: |
        A paired agent definition that auto-loads its companion skill on session start. The convention is typically to name the agent after the skill it wraps (`<skill-name>-a`; e.g. an agent wrapping the `/unreal-domain` domain-skill would be `unreal-domain-a`). The mechanism by which a domain-skill becomes ambient context for a specialized agent. Carried as the `agent-bundled` attribute on the skill.
```
