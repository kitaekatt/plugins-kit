# Content Authoring

> Content-shape reference owned by the **md-domain** skill.
> Loaded on demand from `md-domain`'s
> index, at `authoring-patterns/content-authoring.md`. Answers the orthogonal question to
> placement: *how* a fact should be shaped. The placement question (*where* it lives) belongs to
> `cohesion-principles.md`.

The discipline of authoring LLM-facing documents: deciding how a document's content should be shaped so Claude reads it the way you intended.

A document Claude reads is composed of three surfaces: a **YAML header** (frontmatter) at the top, **markdown text** in the body, and **embedded YAML** (fenced yaml blocks inside that body). Traditionally documents are written entirely as markdown text. For LLM-facing content, both YAML surfaces are often more efficient: they express meaning through structure and tag-names that prose has to spell out at length. A well-authored document mixes all three.

The YAML body below is the load-bearing surface; the prose above is orientation. Deeper material loads on demand from the co-located docs this reference points at. This document uses three embedded YAML blocks -- the `reference_skill:` contract, the `facts:` content (the decision fact here; the foundation, surface and discipline facts in three co-located files, each with its own `facts:` block), and the `references:` pointers -- as a worked example of the typed-unit composition discipline it teaches. Each block gets its own section heading and a one-line prose context (the per-block priming discipline named in `wrap_yaml_in_markdown`).

## Contract

The reference-skill contract -- what this reference claims to be.

```yaml
reference_skill:
  _schema_version: "1"
  identity: Theory and pattern catalog for authoring LLM-facing documents -- the three content-form surfaces (yaml header / markdown text / embedded yaml) and the analysis framework for choosing between them.
  scope:
    covers:
      - foundational principles the framework rests on (audience_claude, structure_asserts, area_ownership)
      - the three content-form surfaces and their distinct audiences and parsers (yaml_header_surface, markdown_text_surface, embedded_yaml_surface)
      - the analysis framework for placing a piece of content in the right surface (analysis_framework)
      - disciplines for using the surfaces well (frontmatter_is_metadata_not_content, wrap_yaml_in_markdown, typed_unit_composition)
      - recurring document-level patterns loaded on demand from references/
    excludes:
      - skill-type contracts and per-type schemas
      - audit machinery and finding taxonomies
      - general writing tasks unrelated to LLM-facing documents
```

## Facts

The facts this reference teaches, grouped by category (foundations, surfaces, decisions, disciplines).

Must read when deciding who a document is written for, what a record list asserts, or how a document declares area ownership: [foundations](content-authoring-foundations.md).

Must read when judging what one surface (frontmatter, markdown text, embedded YAML) fits or must avoid: [surfaces](content-authoring-surfaces.md).

```yaml
facts:

  # --- decisions ---------------------------------------------------------

  - id: analysis_framework
    category: decisions
    summary: For any piece of content you are encoding, walk a fixed decision sequence to pick its surface; the default for LLM-facing content is structured, and prose is the documented exception.
    keywords: [decision framework, where does this go, choose a surface, default to structured, when in doubt, walk down the list]
    detail: Walk the decision_sequence in order; stop at the first match. If nothing matches, the bias rule applies.
    decision_sequence:
      - q: Is this metadata about the document itself (name, type, trigger, harness flags)?
        then: YAML header.
      - q: Is this a list of records that share a shape?
        then: Embedded YAML. Structure asserts each entry conforms; a markdown bullet list does not.
      - q: Is this contract data, a lookup table the LLM will route over, or an ordered step sequence?
        then: Embedded YAML.
      - q: Is this a small lookup table where readable column layout dominates and routing is not needed?
        then: Markdown table inside markdown text.
      - q: Is this naturally narrative -- an identity sentence, orientation paragraph, priming for what comes next?
        then: Markdown text.
      - q: Still unclear -- would the structure carry an assertion the prose cannot?
        then: Default to embedded YAML.
    bias: The default for LLM-facing content is structured. Prose is the exception, used when the content is naturally narrative or hierarchy carries no meaning over flat prose. When in doubt, choose structure.
    gotchas:
      - Stuffing load-bearing content into frontmatter inflates discovery cost. If a field is consulted during work, it belongs in the body.
      - A markdown bullet list of items that share a shape (anti-patterns, criteria, capabilities) carries no schema assertion. The reader cannot tell whether the list is complete or whether each item is fully characterized.
      - A markdown numbered list for ordered operations drifts under edits and carries no structural primitives. Use the actions pattern (embedded YAML steps).
```

Must read when wrapping YAML blocks, keeping content out of frontmatter, or laying out typed units across blocks: [disciplines](content-authoring-disciplines.md).

## Conditional Loading

Pointers to deeper material loaded on demand by keyword match.

```yaml
references:
  - id: content_authoring_foundations
    path: content-authoring-foundations.md
    keywords: [audience, structure asserts, area ownership]
    summary: Foundation facts -- audience_claude, structure_asserts, area_ownership.

  - id: content_authoring_surfaces
    path: content-authoring-surfaces.md
    keywords: [frontmatter, markdown text, embedded yaml, surfaces]
    summary: Surface facts -- yaml_header_surface, markdown_text_surface, embedded_yaml_surface.

  - id: content_authoring_disciplines
    path: content-authoring-disciplines.md
    keywords: [frontmatter discipline, yaml wrapper, typed units]
    summary: Discipline facts -- frontmatter_is_metadata_not_content, wrap_yaml_in_markdown, typed_unit_composition.

  - id: area_ownership
    path: area-ownership.md
    keywords: [area definition, ownership expression, identity, scope, covers excludes, sub-area registry, single-area, multi-area, ownership composition]
    summary: Defines what an area is, what document ownership of an area means, and how ownership is expressed structurally through identity + scope (single-area) and an optional sub-area registry (multi-area).

  - id: area_ownership_examples
    path: area-ownership-examples.md
    keywords: [worked example, project-management document, multi-area example, pattern 3c example, routing across documents, cross-document routing]
    summary: Worked examples for area ownership -- a multi-area project-management document (identity, scope, sub-area registry, derived greeting menu, per-sub-area runtime contract per Pattern 3c) and a request routed across documents by their area declarations.

  - id: area_ownership_audit_hooks
    path: area-ownership-audit-hooks.md
    keywords: [audit hooks, ownership-level checks, sub-area registry checks, area config attachment checks, ownership declaration audit]
    summary: Mechanical checks for a document's area-ownership declaration -- ownership-level checks (identity, scope), sub-area registry checks, and area config attachment checks per pattern -- plus the semantic check that stays human judgment.

  - id: greeting_menu
    path: greeting-menu.md
    keywords: [greeting menu, bare invocation, menu format, sub-area menu, dispatch keyword]
    summary: The greeting menu derived from a sub-area registry on bare invocation -- its shape, what each line shows, and how the markdown menu and the YAML registry carry the same content for different audiences.

  - id: three_surfaces
    path: three-surfaces.md
    keywords: [parser model, surface comparison, structure asserts deep, wrapper rule deep, common authoring mistakes, per-surface analysis]
    summary: Deep treatment of each of the three surfaces -- parser, audience, fits-when / does-not-fit-when -- plus the structure-asserts deep dive, the wrapper rule with worked examples, and common authoring mistakes.

  - id: actions_pattern
    path: actions-pattern.md
    keywords: [actions pattern, ordered operations, multi-step recipe, steps schema, capture, tell_user, facade script, narration discipline, audit hooks]
    summary: The ordered-list-of-operations shape -- a YAML `actions:` schema carrying steps with tool / capture / tell_user fields, the facade-script convention for 3+ co-occurring tool calls, the narration discipline for single tool calls, and worked examples.

  - id: area_config
    path: area-config.md
    keywords: [area config, runtime contract, state_terms, operations, scope_axes, canonical_phrasing, llm_dependent_content, dependency_order, area vocabulary contract, single-area attachment, per-sub-area attachment]
    summary: The schema for an area's runtime contract -- the six fields (state_terms, operations, scope_axes, canonical_phrasing, llm_dependent_content, dependency_order) that govern how the agent and user interact with entities in the area. Same shape whether attached at the area level (single-area document) or per sub-area (multi-area document). Worked examples for both attachment cases.

  - id: query_tool_pattern
    path: query-tool-pattern.md
    keywords: [query tool facade, catalog lookup, YAML output discipline, did-you-mean, spelling discovery, gazetteer, inventory, CLI mode pattern]
    summary: The facade pattern for wrapping a catalog with a single CLI offering multiple lookup modes; the YAML-output discipline; did-you-mean records on misses; the spelling-discovery agent behavior the pattern enables.
```
