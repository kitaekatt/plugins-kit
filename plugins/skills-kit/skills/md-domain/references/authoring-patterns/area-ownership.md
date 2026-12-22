# Area ownership

An "area" is the unit of document ownership. This doc defines what an area is, what it means for a document to own one, and how that ownership is expressed structurally in the document body. For the runtime contract carried by an area (state vocabulary, operations, scopes), see `area-config.md`.

## What is an area?

An **area** is a named, scope-bounded body of work, knowledge, conventions, vocabulary, operations, or rules. It is the "thing being owned" in a multi-document system. Areas have:

- A **name** that identifies the area in human and machine surfaces ("the authentication system", "dialog work", "the configuration pipeline").
- **Explicit scope boundaries** -- a `covers` list naming what's in-scope and an `excludes` list naming what's adjacent but out-of-scope.
- **A runtime contract** -- the `area_config:` block declaring state vocabulary, operations, scopes, and the other runtime details. See `area-config.md`.
- **Optional sub-areas** -- when the area is large enough, it decomposes into named slices that the parent document also owns. Each sub-area is itself an area in the recursive sense, with its own runtime contract.

An area is NOT a section heading, a folder, a markdown anchor, or a topic the document happens to discuss in passing. It is what the document declares itself responsible for being the canonical source of truth on.

## What does ownership mean?

A document **owns** an area when it declares itself the **canonical source of truth** for that area. Three consequences follow from ownership:

1. **Other documents defer** to the owning document for questions in the area. The owning document is where decisions, conventions, and runtime contracts live; other documents that touch the area reference back rather than duplicating.
2. **Routing tools use ownership** to pick the right document for a question. An agent presented with a user request matches the request against each candidate document's area declaration and picks the document that owns the matching area.
3. **The exclusion clause is load-bearing.** Without explicit exclusions, adjacent areas drift into the document's claimed scope; ownership erodes; routing decays.

Ownership is what makes a multi-document system navigable. Without it, every question requires guessing which document to load.

## How ownership is expressed

A document expresses ownership through four structural elements. Two are required for any owned area: identity and scope. The other two are optional: area config applies when the area has runtime detail, and the sub-area registry applies when ownership decomposes.

### 1. Identity (required)

One sentence stating what the document is the source of truth for. Lives in the `identity:` field of the document's top-level typed unit. Read aloud, it answers "what does this document own."

```yaml
identity: Source of truth for the authentication system -- login flows, token issuance and refresh, and password reset.
```

The identity sentence is short, descriptive, and names the area. It is NOT a feature list, a goal statement, or a tagline.

### 2. Scope (required)

The boundaries of the owned area, declared as `covers` (in-scope) and `excludes` (out-of-scope) lists. Lives in the `scope:` field of the document's top-level typed unit.

```yaml
scope:
  covers:
    - login flow including session establishment
    - token issuance and refresh
    - password reset and recovery
  excludes:
    - authorization rules (owned by the policy-engine doc)
    - user-profile management (owned by the profile doc)
    - audit logging (owned by the observability doc)
```

The `excludes` list is what prevents adjacent areas from drifting into the document's ownership claim. Each excluded item ideally names where that ownership DOES live ("owned by ..."), so a reader who follows the exclusion can find the canonical source.

### 3. Area config (the runtime contract)

Optional: area config applies when the area has runtime detail.

The runtime contract for the area -- state vocabulary, operations, scopes, canonical phrasing, LLM-dependent fields, dependency ordering. See `area-config.md` for the schema.

The runtime contract attaches at whatever the area-tree leaves are. There are three attachment patterns, picked by document shape:

#### Pattern 3a: Single-area inline

For documents that own ONE area (no sub-area decomposition), `area_config:` is a sibling field of `identity:` and `scope:` in the document's top-level typed unit.

```yaml
reference_skill:
  identity: ...
  scope: ...
  area_config:
    state_terms: [...]
    operations: [...]
    ...
```

#### Pattern 3b: Multi-area inline

For documents whose sub-areas are small enough to keep all their configs inline, the parent document carries `area_configs:` as a list -- each entry adds a `name` field identifying which sub-area the config belongs to.

```yaml
reference_skill:
  identity: ...
  scope: ...
  sub_areas:
    - name: ingestion
      description: ...
      keyword_cues: [...]
    - name: transformation
      description: ...
      keyword_cues: [...]
  area_configs:
    - name: ingestion
      state_terms: [...]
      operations: [...]
    - name: transformation
      state_terms: [...]
      operations: [...]
```

#### Pattern 3c: Multi-area extracted

For documents whose sub-areas are large enough to warrant per-sub-area reference docs, the registry's `reference:` field points at a doc that carries the sub-area's `area_config:` at its top level.

In the parent document:
```yaml
reference_skill:
  identity: ...
  scope: ...
  sub_areas:
    - name: transformation
      description: ...
      keyword_cues: [...]
      reference: references/transformation.md
```

In `references/transformation.md`:
```yaml
area_config:
  state_terms: [...]
  operations: [...]
  ...
```

The three patterns are equivalent semantically; layout is the author's choice based on document size and how independently each sub-area's content evolves.

### 4. Sub-area registry (optional)

When the owned area decomposes into multiple related sub-areas, the document extends ownership into named sub-areas via a structured registry. The registry is a list of records under a top-level `sub_areas:` key.

```yaml
sub_areas:
  - name: <canonical-sub-area-id>
    description: <one-sentence scope>
    keyword_cues: [phrase-1, phrase-2, alt-phrase]
    reference: <path/to/per-sub-area/doc.md>   # for Pattern 3c only
```

Field semantics:

- **`name`** -- canonical sub-area identifier. Stable across versions; used as the dispatch token in argument-dispatch invocations and as the index key for cross-references.
- **`description`** -- one sentence stating the sub-area's scope. Read aloud, it should answer "what does this sub-area cover."
- **`keyword_cues`** -- list of phrases that route a user request to this sub-area. The agent matches the user's request against the union of all sub-areas' keyword_cues and picks the best match.
- **`reference`** -- path to the sub-area's deeper documentation. Required when attachment pattern 3c is in use; omitted for patterns 3a and 3b (where the runtime contract is inline).

The structure asserts every sub-area is complete: each entry must carry name, description, and keyword_cues (with at least one cue), plus `reference` when pattern 3c is in use. A bullet list of sub-area names in prose carries none of these assertions.

Each sub-area still belongs to the parent document. Decomposition is internal organization, not a transfer of ownership -- a reader looking for "anything about authentication" still routes to this document; the sub-area registry then disambiguates internally.

Should read when you are rendering the bare-invocation greeting menu from a sub-area registry: [greeting-menu.md](greeting-menu.md).

## Single-area vs multi-area ownership

A document is **single-area** when its ownership does not decompose. The expression uses elements 1 and 2, plus element 3 when the area has runtime detail (attachment pattern 3a -- inline `area_config:`). No sub-area registry. Common case for tightly-scoped reference docs.

A document is **multi-area** when its ownership extends to a sub-area registry. The expression uses identity, scope, and the sub-area registry itself, plus area_config (per the registry's attachment pattern) for each sub-area that has runtime detail. Common case for larger documents that own a body of work big enough to need internal navigation.

The transition from single-area to multi-area is a refactor signal: if a single-area document grows large enough that readers struggle to find the right section, the area has probably been decomposing implicitly already. Naming the sub-areas explicitly (by adding a registry and attaching area_configs per sub-area) makes the internal structure tractable.

Should read when you need a full worked example of a multi-area document (Pattern 3c) or of cross-document routing: [area-ownership-examples.md](area-ownership-examples.md).

Must read when you are auditing a document's area-ownership declaration: [area-ownership-audit-hooks.md](area-ownership-audit-hooks.md).

## Composition with other patterns

Area ownership is the foundation; other document-shape patterns build on top:

- The **runtime contract schema** (`area-config.md`) is the per-area structural detail referenced by the area_config attachment.
- The **actions pattern** can apply within any area or sub-area where multi-step recipes fit.
- The **query-tool facade** can apply within any area or sub-area that has a catalog of entities to look up.
- The **content-authoring index** ([content-authoring.md](content-authoring.md)) covers how the content of an owned area is shaped across frontmatter, markdown text and embedded YAML.
