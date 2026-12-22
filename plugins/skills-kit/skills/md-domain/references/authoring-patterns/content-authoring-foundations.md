## Foundations

The foundational principles the content-authoring framework rests on: who the documents are for, what structure asserts, and how a document declares area ownership.

```yaml
facts:

  # --- foundations -----------------------------------------------------

  - id: audience_claude
    category: foundations
    summary: The audience for these documents is Claude at runtime, not a human reading the source; structure aids Claude's comprehension while prose is what Claude generates on demand for the human user.
    keywords: [audience-claude, llm-facing, runtime context, not human documentation, structure aids comprehension]
    detail: |
      A document written for human ergonomics first leans prose-heavy and loses the routability
      and assertion-carrying that structure provides. The reader of a SKILL.md, a CLAUDE.md, or
      an in-skill reference doc is Claude at runtime -- author for that reader. Human-facing
      prose is what Claude produces on demand from the structured content; it is not what the
      source files should contain by default.

  - id: structure_asserts
    category: foundations
    summary: An embedded YAML record list carries an implicit assertion that prose cannot -- every entry conforms to the record shape -- and that assertion is auditable, routable, and visible.
    keywords: [structure asserts, implicit assertions, record shape, list of records, contract floor, completeness signal]
    detail: |
      Consider two encodings of "anti-patterns this skill should warn against." A prose form
      ("common anti-patterns: skipping validation, using the wrong tool, treating the threshold
      as a verdict") lists three items and says nothing about completeness or shape. A future
      reader has no way to know whether "skipping validation" is fully characterized or just
      named.

      An embedded YAML form (`anti_patterns:` list, one record per pattern, each carrying id /
      name / why_it_seems_right / why_it_is_wrong / alternative) makes a structural commitment
      every entry must satisfy. An entry missing a field is visibly incomplete. The structure
      asserts completeness; the prose does not.

      The assertion's value scales with record count. A single-entry list rarely earns the
      structural overhead.
    example:
      input: A skill collects six gotchas. Encoded as prose, the document reads "watch out for X, Y, Z..." -- a future audit cannot check whether each gotcha names its detection signal.
      output: Encoded as `gotchas:` records with id / summary / detection, the audit can mechanically verify every gotcha carries a detection field; missing fields surface as incomplete entries.

  - id: area_ownership
    category: foundations
    summary: An "area" is the unit of document ownership -- a named, scope-bounded body of work that a document declares itself the canonical source of truth for. Ownership is expressed structurally through four elements -- identity, scope, an optional area_config (the runtime contract), and an optional sub-area registry when the area decomposes.
    keywords: [area, area ownership, canonical source, ownership declaration, scope, area config, runtime contract, sub-areas, multi-area, single-area]
    detail: |
      An area is the unit of document ownership -- a named, scope-bounded body of work,
      knowledge, conventions, vocabulary, operations, or rules. A document owns an area
      when it declares itself the canonical source of truth for that area. Other documents
      defer; routing tools pick the right document by matching questions to the areas
      each document claims to own. The exclusion clause in `scope` is load-bearing -- it
      is what prevents adjacent areas from drifting into the document's ownership claim.

      Ownership is expressed structurally through four elements:

      1. **Identity** (required) -- one sentence stating what the document is the source
         of truth for.
      2. **Scope** (required) -- `covers` and `excludes` lists declaring the boundaries.
      3. **Area config** (optional; applies when the area has runtime detail) -- the runtime
         contract for the area (state vocabulary, operations, scopes, canonical phrasing, LLM-dependent fields, dependency order). Attaches at
         the area level for single-area documents and per sub-area for multi-area documents.
         See `area-config.md` for the six-field schema.
      4. **Sub-area registry** (optional) -- a list of named sub-areas with routing keywords
         and per-sub-area reference docs, used when the area decomposes.

      The deep treatment is split across four documents:

      - Must read when attaching area_config or a sub-area registry: `area-ownership.md` (the three attachment patterns, the registry schema, single-area vs multi-area).
      - Should read when rendering the greeting menu: `greeting-menu.md` (the menu derivation).
      - Should read when auditing area ownership: `area-ownership-audit-hooks.md` (the audit hooks).
      - Should read when you need a worked example: `area-ownership-examples.md`.
    example:
      input: A document is being authored to own "the authentication system." The author needs to express ownership in the document.
      output: |
        Identity: "Source of truth for the authentication system."
        Scope: `covers:` lists what's in (login flows, token management, password reset); `excludes:` lists what's adjacent but out-of-scope, ideally naming where the excluded ownership lives.
        Area config: the six-field runtime contract. If single-area, attached at the document top level; if multi-area, per sub-area in each per-sub-area reference doc.
        Optional sub-area registry: if the area decomposes (login, token, password reset), each gets a registry entry with keywords and a reference. See `area-ownership.md` for the full mechanics.
```
