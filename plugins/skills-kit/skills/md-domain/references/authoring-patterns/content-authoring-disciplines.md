## Disciplines

Disciplines for using the three surfaces well: keeping content out of frontmatter, wrapping embedded YAML in markdown, and composing typed units across blocks.

```yaml
facts:

  # --- disciplines --------------------------------------------------------

  - id: frontmatter_is_metadata_not_content
    category: disciplines
    summary: Frontmatter is for metadata the harness or a quick scan consumes; load-bearing content -- even when structured -- belongs in the body, in embedded YAML.
    keywords: [frontmatter discipline, metadata only, no load-bearing fields, discovery cost, body vs header]
    detail: |
      Frontmatter is parsed on every document discovery. Putting load-bearing content there
      inflates discovery cost and conflates metadata with content; both lose. The frontmatter
      surface is for a fixed set of known keys, each consulted at discovery (name, description,
      skill-type, harness flags) or by a one-glance human scan (author, _schema_version).
      Everything else -- contracts, lookup data, records -- belongs in the body.

  - id: wrap_yaml_in_markdown
    category: disciplines
    summary: Every embedded YAML block lives inside a markdown wrapper -- a section heading and an optional one-line context primes the reader for what the block carries. The discipline applies at two scales -- the document grain and the per-block grain.
    keywords: [embedded not pure yaml, markdown wrapper, orientation surface, identity sentence, priming, wrapper rule, per-block heading, one-line context, bare yaml block]
    detail: |
      The principle has two scales:

      **Document grain.** The SKILL.md (or any document) wraps its embedded YAML in markdown.
      The document-level wrapper carries the identity sentence (one-line statement of what the
      document owns), the orientation paragraph (priming for what the YAML carries), behavioral
      guardrails (hard rules expressed as prose), and pointers to related documents.

      **Block grain.** When a document has multiple embedded YAML blocks (typed-unit
      composition), each block gets its own wrapper too: a section heading (`## Contract`,
      `## Facts`, `## Conditional Loading`) and an optional one-line prose context above the
      fence. The heading anchors the reader's navigation; the one-liner primes them for what
      the block carries.

      Both wrappers are short -- a heading plus one line per block, plus a short document-level
      intro. Together they make a multi-block document scannable; without them a long file is
      a wall of fenced YAML.
    gotchas:
      - A pure-YAML SKILL.md has no markdown text between the frontmatter close and the first fenced YAML block. The document-level orientation surface is gone; the reader lands cold.
      - A bare YAML block (no markdown section heading and no one-line context above the fence) is an anti-pattern at the block grain even when the document-level wrapper exists. The reader cannot tell where they are in the document or what the block is for.
      - When markdown above an embedded YAML block re-states what the YAML carries, the reader pays twice. The wrapper should prime; the YAML should carry.

  - id: typed_unit_composition
    category: disciplines
    summary: A document's embedded YAML is one or more "typed units" -- top-level keys with a registered schema -- and the author chooses whether units share a block, get their own blocks, or both.
    keywords: [typed unit, yaml unit, unit registry, multi-block, multi-unit, encoding flexibility, portable surfaces, schema registry, layout choice]
    detail: |
      A typed YAML unit is a top-level key with a registered schema (e.g. `reference_skill`,
      `references`, `facts`). The schema layer validates each unit independently. A document
      body contains one or more fenced yaml blocks; each block is one YAML document containing
      one or more top-level keys; each recognized key is a unit validated by its schema.

      The author picks the physical encoding from three equivalent shapes:

      - one block, one unit (compact -- works for small documents)
      - separate blocks per unit (visual separation; portable units stand alone)
      - one block with multiple top-level keys (merge units that share lifecycle)

      All three are semantically equivalent. The schema sees the union of typed units
      across all blocks; layout is presentation.

      Portable units (e.g. `references`, `facts`) may live either as a sub-field of a
      skill-type unit (the original convention) or as their own top-level unit elsewhere
      in the document. Both are valid; the schema accepts whichever the author chooses.
    example:
      input: A reference-skill grows past 200 lines. The `facts:` list is conceptually distinct from the contract identity but sits nested inside the `reference_skill:` block, making the contract definition hard to see at a glance.
      output: Extract `facts:` to its own fenced yaml block. The `reference_skill:` block now carries just identity / scope (small, visible at the top); the `facts:` block carries the content (the bulk). Two blocks, two units, equivalent semantic content, easier to navigate.
    gotchas:
      - More than one skill-type unit in a document signals mixed-type drift (e.g. `reference_skill` and `discipline_skill` together, in any layout). Portable units like `references` and `facts` are NOT skill-type roots and coexist freely with any skill-type unit.
      - Splitting units across blocks does not partition validation -- the schema sees every recognized unit in every block. Do not expect "this block is private" semantics.
      - Existing documents that keep portable units nested inside their skill-type unit continue to validate without change. Migration to a separate block is optional, not required.
```
