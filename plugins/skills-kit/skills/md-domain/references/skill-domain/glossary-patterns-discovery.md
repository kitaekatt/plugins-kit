# Skill Glossary: Patterns: discovery and context economy

```yaml
glossary:
  patterns:
    - id: activation_metadata
      term: Activation metadata
      sub_grouping: Discovery and selection
      keywords: [activation metadata, trigger, key terms, description field, third person, use when, specific]
      definition: |
        The trigger and key terms packed into the `description` field. Third person, "use when...", specific. The single signal Claude uses to select which skill to load.
      citation: Anthropic best-practices doc

    - id: exclusion_clause
      term: Exclusion clause
      sub_grouping: Discovery and selection
      keywords: [exclusion clause, do not use for, activation surface, bounds]
      definition: |
        A "Do NOT use for..." appended to `description`. Bounds the activation surface that activation metadata alone leaves open.
      citation: Generative Programmer 14-pattern synthesis (cites Ruben Hassid)

    - id: chat_term_relevance_hints
      term: Chat-term relevance hints
      sub_grouping: Discovery and selection
      keywords: [chat-term relevance hints, keywords, summaries, structured data, yaml blocks, table rows, conditional loading]
      definition: |
        Keywords or short summaries embedded inside a skill's structured data (YAML blocks, table rows, capability entries) that match user-language phrasing, so Claude can route the user's words to the right data piece without needing to read full reference text. The conditional-loading block is the domain-skill version; in-record `keywords:` lists are the same pattern applied per-entry. Without these hints, Claude has to read body content top-to-bottom hunting for relevance; with them, Claude jumps to the right slot directly.
      fulfills: [Audience-Claude, Tool-call efficiency, Inference efficiency]

    - id: subdomain_layering
      term: Sub-domain layering
      sub_grouping: Discovery and selection
      keywords: [sub-domain, layering, greeting menu, argument dispatch, overview detection, sub-domain registration, capability menu, bare invocation]
      definition: |
        The user-facing surface mechanics of a domain-skill that decomposes into 2+ sub-domains: a bare-invocation greeting menu listing every sub-domain, argument dispatch that jumps directly into a named sub-domain, overview-request detection that returns only the matching sub-domain's capability table when the user asks "what can I do here", and a machine-readable sub-domain registration index that drives the menu and dispatch. Use only when a domain has 2+ sub-areas; single-area domains carry the cost without the orientation benefit.
      realized_by: [domain-layering.md]

    - id: subagent_dispatch
      term: Sub-agent dispatch
      sub_grouping: Discovery and selection
      keywords: [sub-agent dispatch, agent-bundled, paired agent, parent skill invocation, agent name suffix, dispatch convention]
      definition: |
        The convention that a domain-skill paired with a `<skill-name>-a` sub-agent is always invoked via that bundled agent rather than a generic agent that loads the skill manually. The bundled agent invokes its companion skill on session start, so it always has the domain's vocabulary loaded; this preserves the agent-bundled invariant the skill was designed against. The skill declares the convention explicitly when a paired agent exists, so any future caller composing with sub-agents knows the parent-spawns-bundled rule.
      realized_by: [domain-layering.md]

    - id: context_budget
      term: Context budget
      sub_grouping: Context economy
      keywords: [context budget, paragraph justify, tokens, capable, explanatory prose]
      definition: |
        The discipline of making every paragraph in a SKILL.md justify its tokens. Assume Claude is capable; remove explanatory prose Claude doesn't need.
      citation: Generative Programmer 14-pattern synthesis (Concise is key)

    - id: progressive_disclosure
      term: Progressive disclosure
      sub_grouping: Context economy
      keywords: [progressive disclosure, load levels, l1, l2, l3, metadata, body, reference files, 500 lines, one-hop-deep]
      definition: |
        Splitting content across the three load levels -- L1 metadata always loaded, L2 SKILL.md body loaded on trigger, L3 reference files loaded on demand. SKILL.md should stay under 500 lines, and references should be one hop deep, not nested.
      fulfills: [CRP, ADP, Context efficiency]
      citation: Anthropic best-practices doc

    - id: domain_specific_organization
      term: Domain-specific organization
      sub_grouping: Context economy
      keywords: [domain-specific organization, reference content, sub-domain, mutually exclusive, relevant, task]
      definition: |
        Splitting reference content by sub-domain (e.g. `finance.md`, `sales.md`) when sub-domains are mutually exclusive, so Claude reads only what's relevant to the current task.
      fulfills: [CRP, Context efficiency]
      citation: Anthropic best-practices doc

    - id: conditional_details
      term: Conditional details
      sub_grouping: Context economy
      keywords: [conditional details, basic content, inline, advanced material, reference files, linking]
      definition: |
        Keeping basic content inline in SKILL.md and linking to advanced material in reference files.
      fulfills: [CRP, Context efficiency]
      citation: Anthropic best-practices doc
```
