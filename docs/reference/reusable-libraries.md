# Reusable library capabilities

Use this index before building project-local machinery. It covers the Python packages that plugins publish through a `bootstrap.json` `shared_libs` declaration. It does not catalog plugin commands, hooks, one-off scripts, or internal algorithms. It also lists `llm_kit`, which ships as the katsoft-llm-kit PyPI package.

To consume one from a provisioned plugin environment, declare its package name in that plugin's `shared_lib_imports`. Consume `llm_kit` by pinning `katsoft-llm-kit` in the plugin's pyproject.toml and listing it in `venv.check_imports`, not through `shared_lib_imports`. A project outside the plugin bootstrap environment must arrange its own import path and dependencies.

## `bootstrap_lib`

**Capability:** Harness-neutral, cross-platform machine and project state-management primitives: inspect and repair tools, paths, virtual environments, Git dependencies and configuration, JSON/INI/YAML configuration, downloads, plugin/marketplace state, and managed environment resources such as symlinks, shell entries, macOS defaults, hotkeys, and login items. It also provides bootstrap-state guards, Codex CLI discovery/argument construction, and skill material: a caller-selected, token-budgeted text block from named skills, with a provenance report.

**Use when:** A project bootstrap CLI needs safe, reusable inspect, install, update/converge, or repair operations, or a plugin needs to test whether provisioning completed. Prefer composing these primitives over creating a one-off installer or updater. Codex-facing tools must expose them through Codex-legal CLI and permission semantics; OpenCode and Claude Code integrations should consume the same core through adapters. Claude SessionStart hooks are one consumer, not the library boundary.

**Platform direction:** The primary goal is a portable state-management platform exposed through a harness-compatible CLI. Claude Code is the first integration in this repository (root CLAUDE.md, "Harness ownership"); the Codex-first adapters live in `../codex-plugins-kit`. Codex and OpenCode layers consume the same neutral core, and a Codex layer works through Codex-legal CLI and permission semantics, never private harness mutation mechanisms. Harness integrations are consumers, not the architecture; Claude SessionStart behavior may consume the core, but must not define it. The `AGENTS.md` symlink is an initial proving resource, not a special-purpose architecture or the limit of the feature set. Treat `bootstrap_lib` as the reusable source of the platform's capabilities and lifecycle semantics: inspection and discovery, explicit install, update/convergence and drift repair, checks, change reporting, and safe operations on managed resources. Keep the reusable core harness-neutral: it must not depend on Claude-specific hooks, tools, session events, or configuration types.

The governing architecture is **capability = harness-independent core + harness layer**: the core owns capability/state semantics and operations; each harness layer translates them into that harness's invocation, permissions, lifecycle integration, and presentation without forking or redefining the capability.

Harness layers may add optional native ergonomics, automation, richer presentation, and lifecycle integration. Essential behavior remains complete in the core; an enhancement cannot become an implicit prerequisite or create harness-dependent core semantics.

**Project bootstrap CLIs:** Keep project-level `bootstrap.py` files thin and declarative: they describe the resources a project requires and expose explicit `install`, `update`, and `check` CLI operations by composing the shared library. A symlink is one kind of managed resource, not a reason to build a project-specific setup or update architecture. Do not infer automatic startup or session-hook wiring from the existence of a bootstrap entry point. Bootstrap CLIs may be intentionally user-invoked only.

**Entry points:** `bootstrap_lib.managed_state` is the explicit public surface for project declarations, `check` / `install` / `update` planning and reporting, CLI execution, and managed resources such as `Symlink`. The `bootstrap_lib` package root does not declare a public export list for its older focused modules; imports such as `bootstrap_lib.bootstrap_guard`, `bootstrap_lib.env_features`, `bootstrap_lib.json_check`, `bootstrap_lib.ini_check`, `bootstrap_lib.downloader`, `bootstrap_lib.codex`, or `bootstrap_lib.skill_material` (its `__all__` is the public surface; the contract is the plugin-dev skill's `skill-material.md`) remain module-level contracts. Treat other modules as internal unless their module documentation or an existing consumer establishes a contract. The pre-gate env record helpers in `bootstrap_lib.env_var_check` (`plugin_roots_record_path`, `read_env_record`, `write_env_record`, `record_line_is_safe`) are internal: in production they are reached only through the engine's `_maintain_env_records`, and the SessionStart hook reads the plugin-root record by name rather than importing the helpers. The `PLUGIN_ROOTS_FILENAME` constant has no production caller. The tool-bin pre-gate record was removed in bootstrap 0.142.0, and the `BOOTSTRAP_BIN_<TOOL>` and `<PLUGIN>_VENV` session exports in 0.143.0 (`tool_paths.tool_env_var_name`, `tool_paths.export_tool_env_vars`, `venv_check.venv_env_var_name` and `venv_check.export_venv_env_var` went with them; none was a listed contract). Session-env admission: the razor in `manifest-reference.md`, "What bootstrap writes to the session env". A consumer that adopts the plugin-root record sets its `requires_bootstrap` floor to 0.141.0 or later, the version that shipped that name, per "Set the `requires_bootstrap` floor from the CALLS a plugin makes" in `plugins/CLAUDE.md`.

**More:** [`plugins/bootstrap/README.md`](../../plugins/bootstrap/README.md), [`plugins/bootstrap/bootstrap_lib/`](../../plugins/bootstrap/bootstrap_lib/), and the bootstrap skill's [`engine-internals.md`](../../plugins/bootstrap/skills/bootstrap/references/engine-internals.md).

## `llm_kit`

**Capability:** LLM access (named models and endpoints, API keys, OpenAI-compatible clients, endpoint/account health, completion-shaped work across HTTP, Claude, Codex and OpenCode backends, persistent-halt classification), durable agent jobs, and project-independent building blocks for LLM-in-the-loop batch content pipelines (stores, freshness, validation, model calls and accounting, stages, durable execution state, delivery, audit, human review round trips, CLI scaffolding, and a VCS seam).

**Use when:** A script or pipeline needs model selection and invocation, durable supervised agent jobs, or reusable batch-content seams, without binding its own configuration, credentials, transport or monolithic pipeline.

**Entry points:** The library is the released `katsoft-llm-kit` package (source in katsoft-libs). Import from the relevant subpackage, such as `llm_kit.completion`, `llm_kit.registry`, `llm_kit.adapters`, `llm_kit.dispatch`, `llm_kit.jobs`, or `llm_kit.pipeline`; each declares its own public surface, and `plugins/llm-kit/contract/public-surface.json` lists the public pipeline names.

**More:** [`plugins/llm-kit/README.md`](../../plugins/llm-kit/README.md), [`plugins/llm-kit/CLAUDE.md`](../../plugins/llm-kit/CLAUDE.md), and [`llm-kit-architecture.md`](llm-kit-architecture.md).

## `p4kit_vcs`

**Capability:** A Perforce implementation of llm-kit's `VcsBackend` seam (`llm_kit.pipeline.core.vcs_seam`), kept structurally compatible without importing `llm_kit`.

**Use when:** A content-pipeline consumer needs Perforce changeset operations in place of the built-in Git or null backend, or another Python consumer needs the same narrow Perforce abstraction.

**Entry points:** `p4kit_vcs.__all__` declares `P4Vcs`, `P4Changeset`, `P4VcsError`, and `P4Runner`.

**More:** [`p4kit_vcs/__init__.py`](../../plugins/p4-kit/lib/p4kit_vcs/__init__.py) and [`p4_vcs.py`](../../plugins/p4-kit/lib/p4kit_vcs/p4_vcs.py).

## `skills_kit_lib`

**Capability:** Schema-driven validation and auditing for skill and instruction documents: fenced-YAML unit extraction, schema registration and validation, reusable rule fragments, Markdown shape heuristics, corpus discovery, bounded directory walking, and corpus-level checks.

**Use when:** Tooling needs to inspect, classify, validate, or audit `SKILL.md` and related typed Markdown without duplicating skills-kit's schemas and parsing rules.

**Entry points:** The package root performs schema registration but declares no public export list. Import from focused modules such as `skills_kit_lib.schema_engine`, `document_walker`, `schema_registry`, `markdown_heuristics`, `corpus`, `dirwalk`, or `checks`. The absence of `__all__` means public stability is not formally marked; prefer names already used by repository consumers and tests. For `skills_kit_lib.audit` and `skills_kit_lib.lane_models`, [`contract/public-surface.json`](../../plugins/skills-kit/contract/public-surface.json) lists the public names, plus the names removed in 0.101.0 with their replacements.

**More:** [`skills_kit_lib/__init__.py`](../../plugins/skills-kit/skills_kit_lib/__init__.py), [`plugins/skills-kit/README.md`](../../plugins/skills-kit/README.md), and [`skills_kit_lib/`](../../plugins/skills-kit/skills_kit_lib/).

## `yaml_data_editor_kit`

**Capability:** A project-independent YAML data dialect with schema/profile loading and corpus validation, anchored comments that can be resolved, checked for staleness, and re-anchored, and an llm_kit (katsoft-llm-kit) dispatch binding with inline and staged background execution. The editor boundary is owned by Databench; this package ships no web editor.

**Use when:** A project needs typed YAML records and views, corpus diagnostics, or comments attached to stable semantic locations rather than raw line numbers.

**Entry points:** `yaml_data_editor_kit.schema.__all__` declares the profile, corpus, validation, merge, and diagnostic API. `yaml_data_editor_kit.comments.__all__` declares addressing, comment storage, staleness, and re-anchoring APIs. `yaml_data_editor_kit.dispatch.__all__` declares planning, inline execution, staged background lifecycle, worker protocol, and question-recovery APIs. `editor/` is a Databench-owned boundary and has no shipped Python export surface.

**More:** [`schema/__init__.py`](../../plugins/yaml-data-editor-kit/lib/yaml_data_editor_kit/schema/__init__.py), [`comments/__init__.py`](../../plugins/yaml-data-editor-kit/lib/yaml_data_editor_kit/comments/__init__.py), [`dispatch/__init__.py`](../../plugins/yaml-data-editor-kit/lib/yaml_data_editor_kit/dispatch/__init__.py), and [`yaml_data_editor_kit/`](../../plugins/yaml-data-editor-kit/lib/yaml_data_editor_kit/).

## Boundary notes

- Cited phrases: keep "Every check must log its outcome" exact in bootstrap's `references/engine-design-principles.md` and in its pointer line in `references/engine-internals.md`; `CLAUDE.md`, `references/manifest-reference.md` and engine modules cite it.
- Inclusion here means the package is published as a bootstrap shared library (except `llm_kit`, which is a PyPI package), not that every module inside it is a stable public API.
- An explicit `__all__` or consumer-facing package documentation is the strongest public-surface signal in this repository. Packages without either need a deliberate API decision before compatibility can be assumed.
- Development-only importable packages that are not declared in `shared_libs` are outside this index because bootstrap does not publish them for cross-plugin consumption.
