# Area ownership: audit hooks

Audit checks for the area-ownership declaration defined in [area-ownership.md](area-ownership.md).

A document that claims area ownership can be mechanically checked against:

**Ownership-level checks:**

- The `identity:` field is present and a single sentence.
- The `scope:` field is present with non-empty `covers` and `excludes` lists.
- Each `excludes` entry ideally names where the excluded ownership lives ("owned by X"), though this is judgment-flavored rather than mechanical.
- No `area_config:` or `area_configs:` block is required; area config is optional and applies when the area has runtime detail. When one is present, the area config attachment checks below apply.

**Sub-area registry checks (when present):**

- Each `sub_areas:` entry has all required fields (name, description, keyword_cues; reference required for Pattern 3c).
- `keyword_cues` contains at least one phrase per entry.
- `name` values are unique within the registry.
- When `reference:` is present, the path resolves to a file that exists on disk.
- Cross-entry `keyword_cues` overlaps are reported (not failures -- shared cues are legitimate when surrounding context disambiguates -- but a reviewer should see them).

**Area config attachment checks (when present):**

- Pattern 3a: `area_config:` is a sibling of `identity:` and `scope:` in the top-level typed unit; no `sub_areas:` is present.
- Pattern 3b: `area_configs:` (plural) is a list; each entry has a `name` matching an entry in `sub_areas:`.
- Pattern 3c: each `sub_areas:` entry's `reference:` resolves to a file that carries its own top-level `area_config:` block.

The semantic check -- whether the document actually IS the canonical source for the named area -- is human judgment and not mechanically checkable.
