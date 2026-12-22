## Surfaces

The three content-form surfaces a document Claude reads is composed of, each with its shape, parser, audience, and when it fits or must be avoided.

```yaml
facts:

  # --- surfaces ---------------------------------------------------------

  - id: yaml_header_surface
    category: surfaces
    summary: The YAML header (frontmatter) is sparse metadata between `---` fences at the top of the file; the harness parses it on every document discovery.
    keywords: [frontmatter, metadata, fence, name field, description field, skill-type, harness routing, discovery cost, first surface]
    shape: YAML between `---` fences at the very top of the file.
    parser: The Claude Code harness on document discovery.
    audience: The harness machinery first (description-as-trigger, skill-type-as-contract-selector, name-as-identity); a one-glance human scan second.
    fits_when:
      - the content is metadata about the document itself (name, type, trigger condition, harness flags)
      - the set of keys is fixed and known
      - the field is consumed at discovery or by a one-glance scan
    avoid_when:
      - the content is something a reader consults repeatedly during work
      - the shape is open-ended -- load-bearing content belongs in the body
    detail: Frontmatter is the document's metadata surface. Keep it small; load-bearing content belongs in the body, not the header.

  - id: markdown_text_surface
    category: surfaces
    summary: Markdown text is the natural-language surface in the document body -- prose, headings, lists, code fences, tables -- with no implicit parser; it carries no structural assertion.
    keywords: [prose, narrative, identity sentence, orientation, headings, tables, code fences, priming, natural language, second surface]
    shape: Prose, headings, lists, code fences, and tables in the document body.
    parser: None implicit -- the reader (LLM or human) does the parsing.
    audience: A reader being primed for what comes next, navigating by heading, or consuming small data where readable column layout dominates.
    fits_when:
      - the content is naturally narrative (identity sentence, orientation paragraph, single-paragraph explanation)
      - the content's job is priming the reader before structured content follows
      - the content is a small lookup table where readable column layout dominates and the reader is not routing by keyword
      - the content is a hard rule expressed as a single sentence
    avoid_when:
      - the content is a list of items that share a shape (use embedded YAML)
      - the content is an ordered sequence of operations (use the actions pattern in embedded YAML)
    detail: Markdown text primes the reader. It carries identity, orientation, and pointers. It does not carry the load-bearing contract.

  - id: embedded_yaml_surface
    category: surfaces
    summary: Embedded YAML is one or more fenced yaml blocks inside the markdown body, carrying load-bearing structured data the LLM reads as data rather than prose.
    keywords: [fenced yaml, structured data, records, lookup tables, indexes, contract data, schema-validated, load-bearing, routable, third surface]
    shape: One or more fenced yaml blocks inside the markdown body. Each block is one YAML document; each top-level key in a block is a typed unit, validated by a schema when one exists for that key.
    parser: A YAML parser at consumption time. Optionally validated against a schema when one exists for the root key.
    audience: The LLM at runtime; audit tooling when the YAML has a schema; a human reviewer second.
    fits_when:
      - the content is a list of records that share a shape (anti-patterns, capabilities, rules, steps, criteria, gotchas)
      - the content is contract data the reader consumes mechanically
      - the content is a lookup table the LLM routes by key or by a keyword cluster
      - the content is an ordered sequence of operations the LLM must execute in order
      - the content benefits from an implicit assertion the prose cannot carry
    avoid_when:
      - the content is a single sentence or paragraph that does not decompose into discrete records
      - the content is conversational priming meant to set context before the next section
    detail: Embedded YAML carries the load-bearing content. It is the place for records, lookup tables, contracts, and step sequences.
    example:
      input: A SKILL.md author has six related anti-patterns to encode, each with a name, a rationalization, a failure mode, and an alternative.
      output: Encode them as an embedded YAML `anti_patterns:` list with one record per pattern (id, name, why_it_seems_right, why_it_is_wrong, alternative). The structure asserts every entry is complete; a markdown bullet list would not.
    gotchas:
      - A plain (unquoted) YAML scalar fails to parse when it starts with a backtick; backticks later in the scalar parse fine. Use double-quoted strings for short content or YAML folded block scalars for multi-sentence content.
      - Schema-flexible content forced into YAML is anti-shape. A single narrative paragraph broken into three block-scalar fields (description / summary / detail) is not better than the paragraph -- it manufactures structure without the assertion that justifies the overhead.
```
