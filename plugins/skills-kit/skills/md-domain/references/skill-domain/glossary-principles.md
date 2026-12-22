# Skill Glossary: Principles

```yaml
glossary:
  principles:
    - id: audience_claude
      term: Audience-Claude (skills are written for Claude, not users)
      keywords: [audience-claude, llm-facing, structured data, form choice, bias toward structured, prose exception, schemas as floors]
      definition: |
        Skills are runtime context for Claude, not documentation for humans. Claude is the translator: when a user asks a question, Claude loads the skill, picks the relevant data, and presents it to the user in the user's natural language. This shapes authoring choices -- structured data (YAML, tables, code-fenced blocks) is appropriate because Claude consumes it; user-friendly prose is unnecessary because Claude generates it on demand. The user is the audience of Claude's reply, not of the skill itself.

        Form choice (bias toward structured data): the default for LLM-facing content is structured YAML. Use prose only when (a) the content is naturally narrative -- an identity sentence, an orientation paragraph, a single-paragraph explanation that does not decompose into discrete records; or (b) structure carries no meaning over prose. **When in doubt, bias toward structured data.** Structure carries assertions prose cannot: an `anti_patterns:` list with each entry as a record asserts implicitly that every item is genuinely an anti-pattern; a markdown bullet list carries no such assertion. Records are routable, keyword-able, and validatable; prose is none of those. The test is "does this structure aid Claude's comprehension better than prose would?" -- the default answer for LLM-facing content is yes.

        Schemas are floors, not ceilings. The per-type schema names the required minimum; authors may add load-bearing structured keys beyond the schema (an `exceptions:` list inside an anti-pattern entry, a `narration:` sub-block inside a technique). Forbidding extras would push authors toward unstructured prose when they want to add legitimate structure, which contradicts the bias-toward-structured-data default.
      audit_consequence: Structural choices (YAML data blocks, dense tables, condensed lists) are evaluated for whether they aid Claude's comprehension, not for whether they read smoothly as prose.
      realized_by: [chat-term relevance hints]

    - id: crp
      term: CRP -- Common Reuse Principle (read-together)
      keywords: [crp, common reuse principle, read-together, cohesion, split for reading, package cohesion]
      definition: |
        If a reader loads one section of a SKILL.md or reference file, they should plausibly need the rest. When sections serve different reading tasks, split them into separate files.
      why: Forcing readers through irrelevant content burns tokens and dilutes signal.
      realized_by: [progressive disclosure, domain-specific organization, conditional details]

    - id: ccp
      term: CCP -- Common Closure Principle (write-together)
      keywords: [ccp, common closure principle, write-together, content changes, same reason]
      definition: |
        Content that changes for the same reason belongs in the same file. When a system updates, only one file should need updating.
      why: A single conceptual change should be a single edit, not a hunt across files.
      realized_by: []

    - id: adp
      term: ADP -- Acyclic Dependencies Principle (link-forward-only)
      keywords: [adp, acyclic dependencies principle, link-forward-only, dag, cycles]
      definition: |
        References between files form a directed acyclic graph. No cycles.
      why: Cycles cause partial reads and ambiguous resolution order; a DAG guarantees the reader can always tell what comes first.
      realized_by: [progressive disclosure]

    - id: ssot
      term: SSOT -- Single Source of Truth
      keywords: [ssot, single source of truth, canonical, duplicates, drift]
      definition: |
        Every fact, term, or definition has exactly one canonical location. Other places reference it by name; they do not redefine or duplicate.

        Drift between duplicates is the most common decay mode in skill documentation; one source means no drift. Orientation-level summaries are not duplicates. A short summary that primes a reader to load the canonical reference is allowed when (a) the summary names the reference and (b) the canonical wins on divergence. A summary that has accumulated detail or examples beyond priming level has decayed into duplication; collapse it to a pointer.
      why: Drift between duplicates is the most common decay mode in skill documentation.
      realized_by: []

    - id: bottom_up
      term: Bottom-up composition
      keywords: [bottom-up composition, atomic primitives, dependency order, composed concepts]
      definition: |
        Atomic primitives are introduced before composed concepts that depend on them. Within a document, sections appear in dependency order; within the type system, atomic skill types (reference, pattern) come before composed ones (technique, discipline, domain).
      why: The reader understands each section using only what they've already seen -- this is also what makes ADP visible.
      realized_by: []

    - id: context_efficiency
      term: Context efficiency
      keywords: [context efficiency, footprint, context window, structure, writing, progressive disclosure]
      definition: |
        Skills minimize their footprint in the context window. Two faces, both required:

        Structure -- defer optional material to reference files; keep scripts as executables (their code never enters context); pull content into the always-loaded SKILL.md body only when the agent needs it every time.

        Writing -- every loaded paragraph justifies its tokens; assume Claude is capable; remove explanatory prose Claude doesn't need.

        Content the agent doesn't need wastes shared context that the user's task could use.
      why: Content the agent doesn't need wastes shared context that the user's task could use.
      realized_by: [progressive disclosure, domain-specific organization, conditional details, utility bundle, context budget]

    - id: tool_call_efficiency
      term: Tool-call efficiency
      keywords: [tool-call efficiency, latency, context cost, bundle, single script invocation]
      definition: |
        Bundle repeated multi-call sequences into single script invocations. Every tool call carries latency, context cost, and a turn boundary; collapsing N calls into one is faster and cheaper.
      why: Every tool call carries latency, context cost, and a turn boundary.
      realized_by: [utility bundle]
      audit_consequence: Audit by observing actual tool-call sequences in transcripts and identifying repeated multi-call patterns that could become a single script invocation.

    - id: inference_efficiency
      term: Inference efficiency
      keywords: [inference efficiency, deterministic scripts, expensive, non-deterministic, cheap, predictable]
      definition: |
        Replace inference with deterministic scripts for operations the agent performs repeatedly. Inference is expensive and non-deterministic; scripts are cheap and predictable.
      why: Inference is expensive and non-deterministic; scripts are cheap and predictable.
      realized_by: [utility bundle, template scaffold, self-correcting loop, plan-validate-execute]
      audit_consequence: Audit by reviewing inference-cost retrospectives and identifying operations that could move to scripts.

    - id: investigate_before_answering
      term: Investigate before answering
      keywords: [investigate before answering, no speculation, multi-source data, ground truth, runtime vs source, data location, do not assume, grep before assume]
      definition: |
        When a domain spans multiple data sources (config files, code, database, CSVs, external services), never speculate about which source holds a particular fact. Investigate (grep, read, query) before answering. Multiple sources create ambiguity; speculation manufactures bugs downstream when the agent edits the wrong file, misses a value cached elsewhere, or applies an update that runtime overwrites. The discipline is: list candidate sources from memory, query each, report the actual location, note any conflicts. When the question is "what's the current value", query runtime state; when the question is "how do I change it permanently", find the authoritative source rather than the runtime cache.
      why: Speculation about data location feels fast but produces wrong answers when the data is multi-source; the cost of grep is small relative to the cost of editing the wrong file.
      realized_by: [behavioral guardrail in domain-skill orientation]
      audit_consequence: A domain-skill with 2+ data sources cited in its scope or references should declare an investigate-before-answering guardrail in its `behavioral_guardrails:` block.
```
