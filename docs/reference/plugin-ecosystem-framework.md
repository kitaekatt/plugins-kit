# plugin-ecosystem in audit-framework terms

Maintainer material for `plugins/awesome-kit/skills/plugin-ecosystem/SKILL.md`.
It maps the skill onto the shared audit framework; a consumer of the skill does
not need it, so it lives here rather than in the shipped plugin.

## Framework

This skill operationalizes the **plugin_ecosystem** viewer-kind under the shared audit framework. The shared glossary (`subject`, `primitive`, `composition`, `discovery`, `viewer-kind`, `summary projection`, layered personalization, self-parameterizing overrides) is canonical at `plugins/skills-kit/skills/md-domain/references/audit-framework.md`.

In framework terms, plugin-ecosystem is:

- **Subject:** `marketplace` composition; **subject_type:** corpus (every installed marketplace under `~/.claude/plugins/marketplaces/`).
- **Compositions traversed:** `marketplace -> plugin -> skill` (stops at skill-name).
- **Primitives consumed:** `marketplace_manifest` (gate), `plugin_manifest` (card data), `skill_md` frontmatter (skill list), plus per-level `poster.yaml` overrides.
- **Discovery gate:** a marketplace participates only if it ships `.claude-plugin/poster.yaml`.
- **Layered personalization:** operator config YAML, marketplace `poster.yaml`, and plugin `poster.yaml` (whose `skills:` map overrides per-skill blurbs, falling back to SKILL.md frontmatter) -- see "Data Model" in the SKILL.md.
- **Viewer scaffolding:** `scripts/generate.py` (stdlib-only, single self-contained HTML).
