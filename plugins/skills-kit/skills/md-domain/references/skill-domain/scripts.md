# Skill-authoring scripts

The skill-authoring tooling ships as modules of the plugin-level `skills_kit_lib` package: `audit`, `classify`, and `tag` are the per-skill CLI utilities, backed by the shared `markdown_heuristics` detectors and the `corpus` discovery module. They support the audit / classify / tag operations the agent applies during authoring and refinement. A fourth command, `material`, prints skills as prompt text through bootstrap's skill-material library. All of it is plain Python. `audit`, `classify` and `tag` have one optional dependency (pyyaml) and degrade gracefully without it. `material` requires both pyyaml and bootstrap's `bootstrap_lib`, and refuses without either (exit 3).

The scripts surface candidates and structural facts; the agent weighs them. They never make semantic judgments on whether a rule has a real counter, whether a hedge softens vs. carves a bounded exception, or whether content is meaningfully complete. Those rows return `judgment-required` and the agent runs them by hand against the contract in `framework.md`.

## Invocation (all four CLIs)

The CLIs are package modules, so run them with `-m` from the plugin root (the directory containing `skills_kit_lib/`), under the plugin venv:

```
cd plugins/skills-kit            # dev tree; or the plugin's install path
python -m skills_kit_lib.audit <path-to-SKILL.md>
```

The bootstrap-provisioned venv lives at `"${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"/plugins-kit/skills-kit/.venv` (use its `bin/python` / `Scripts/python.exe` from any cwd). A bare system Python also works for the first three: `audit` degrades to the contract-staged state without pyyaml; `classify` and `tag` fall back to regex detection. `material` does not degrade: it needs bootstrap's `bootstrap_lib` and pyyaml, and without either it prints a diagnosis and exits 3. Run it through the launcher, which re-executes under the plugin venv that has both.

## audit (skills_kit_lib/audit.py)

**Purpose.** Run the deterministic contract checks against a SKILL.md. Each row of the contract for the declared skill-type emits a verdict; the agent extends the report with the judgment-required rows.

**Usage.**

```
python -m skills_kit_lib.audit <path-to-SKILL.md>
python -m skills_kit_lib.audit <path-to-SKILL.md> --json
```

**Output.** Three sections: universal (frontmatter, line/token counts, reference integrity), type-specific (per the declared `skill-type` frontmatter value), and mixed-type signal. Each row emits one of:

- `pass` -- the check confirms the row is satisfied.
- `fail` -- the check confirms the row is not satisfied.
- `judgment-required` -- the row is not deterministic at the script level; the agent runs it by hand against `framework.md`.
- `n/a` -- a conditional row whose IF clause does not fire.

**Gotchas.**

- Heuristic detectors fire on structural markers (headings, ordered lists, tables, specific phrases). The legacy type-specific checks run on the narrative body with fenced code blocks stripped, so numbered lists or discipline tables inside examples do not count. The agent reads each verdict in context, not in isolation.
- The token count is approximated as `word_count * 1.3`. It is calibrated for the progressive-disclosure threshold (3000 tokens) at the order-of-magnitude level; for precise budgeting, use a real tokenizer.
- The mixed-type signal score is a count of distinct typed-marker categories detected. Score `>= 2` is flagged for agent judgment because organic skills often grow across boundaries; per the SSOT extension in `glossary.md`, orientation summaries that name a canonical reference and stay short do not count as cross-type drift even when their structural markers fire.

## classify (skills_kit_lib/classify.py)

**Purpose.** Infer a SKILL.md's type from its content shape. Useful for organic skills that haven't adopted the `skill-type:` frontmatter convention, or for cross-checking whether a declared type matches the actual content.

**Usage.**

```
python -m skills_kit_lib.classify <path-to-SKILL.md>
python -m skills_kit_lib.classify <path-to-SKILL.md> --json
```

**Output.** A score per canonical type, a suggested type, and a verdict. When the body carries a fenced YAML contract block, the root key decides deterministically (source `yaml-contract`); the heuristic scores are the legacy fallback.

**Verdict values.**

- `single-type` -- one type scores strictly higher than the others (or one YAML contract root is present); suggestion is that type.
- `frontmatter-disagreement` -- the YAML contract root implies a different type than the declared `skill-type:` frontmatter; align them.
- `ambiguous` -- the top heuristic types tie; the agent picks based on intent.
- `mixed-type` -- multiple contract roots present, or two or more types score at or above the mixed threshold (default `2`); agent must split the skill or reclassify.
- `indeterminate` -- no canonical signals fire; either the skill is too small to classify or the heuristics need extension.

**Gotchas.**

- Heuristic scoring is a fallback. A domain-skill with orientation sections that include ordered steps will score on technique-content; treat the verdict as a starting point, not a verdict.
- A SKILL.md without canonical signals at all (no headings matching the heuristic vocabulary, no tables, no ordered lists) returns `indeterminate`. This is a real signal: the skill may be too thin to classify, or it may use vocabulary the heuristics don't recognize. Either way, the agent inspects directly.
- The mixed-type threshold is the config-tunable `thresholds: {mixed_min_score: N}` (default 2), resolved via `skills_kit_lib.audit.THRESHOLDS` and read by `classify.py`. Tuning it changes how aggressive the classifier is about flagging cross-type drift.

## tag (skills_kit_lib/tag.py)

**Purpose.** Write a `skill-type:` value into the SKILL.md frontmatter. Idempotent. Refuses to overwrite an existing value without `--force`.

**Usage.**

```
python -m skills_kit_lib.tag <path-to-SKILL.md> <skill-type>
python -m skills_kit_lib.tag <path-to-SKILL.md> <skill-type> --check
python -m skills_kit_lib.tag <path-to-SKILL.md> <skill-type> --force
```

**Behavior.**

- If the file has no frontmatter, the script flags the file and refuses. It never invents frontmatter; that would silently regularize a SKILL.md the framework expects to surface as flagged.
- If the file's frontmatter has the requested `skill-type:` value, the script is a no-op.
- If the file's frontmatter has a different `skill-type:` value, the script refuses unless `--force` is passed.
- `--check` reports what would happen without writing.

**Gotchas.**

- `tag` modifies the file in place. For bulk-tagging operations, run on a clean working tree so changes are reviewable per-file.
- The valid type values are the canonical types registered in `skills_kit_lib/schema_registry.py` (dashed form). Passing any other value errors out before touching the file.
- The frontmatter parser is regex-based and handles the simple `key: value` shape used throughout this project. Frontmatter using YAML features beyond simple flat keys (lists, nested mappings) is not preserved verbatim by tag and should be hand-edited instead.

## material (skills_kit_lib/material.py)

**Purpose.** Print the text of named skills, and the reference files each declares, as one block for another model or agent, or print the report of what went into that block. It reads files and writes nothing. The rules for what is read, how duplicates merge and how the budget is checked belong to bootstrap's skill-material library, which this command calls; the `plugin-dev` skill in the bootstrap plugin documents them.

**Usage.** Run it through the launcher, from any directory:

```
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/scripts/skills_kit_tool.py" material --skill <path> [--catalog] [--no-declared] [--resource <rel>]... [--skill <path> ...] --budget <n> [--json]
```

- `--skill <path>` is a skill directory or its `SKILL.md`; it is repeatable and the order is kept. A relative path resolves against the caller's working directory.
- `--catalog`, `--no-declared` and `--resource <rel>` apply to the `--skill` before them, and are usage errors before the first one. `--catalog` renders name and description only. `--no-declared` leaves out the files the skill declares in its own `SKILL.md`. `--resource` names one further file, relative to that skill's directory, and is repeatable.
- `--budget <n>` is required, must be greater than zero, and has no default.
- `--json` prints the report instead of the block.

**Output.** On success stdout holds one of two things and nothing else, in UTF-8 with LF line ends. Without `--json` it is the text block followed by one newline. With `--json` it is the report as JSON (two-space indent, sorted keys, ASCII only) followed by one newline; it carries the digest, the token estimates, each skill's declared list, each file rendered with its hash, and the suppressed duplicates, and it does not carry the text.

**Exit codes.** On any failure stdout is empty and stderr holds the diagnosis, marked with a `material:` prefix.

- `0` -- printed.
- `1` -- the library refused the input: no frontmatter, invalid YAML, no `name`, a named or declared file that is missing or unsafe, or two different skills with one name. The message names the ref at fault, counted from zero in command-line order, and the file.
- `2` -- usage: argparse's message (a missing `--budget` or `--skill`, a modifier before the first `--skill`, a budget that is not above zero).
- `3` -- the library cannot run in this interpreter. The message says which of three states it is: `bootstrap_lib` is absent (install bootstrap), the linked copy is older than bootstrap 0.138.0 (update bootstrap), or PyYAML is missing (run through the launcher). With `--json`, a report whose `to_json()` fails or returns anything but plain JSON values is reported as the second state.
- `4` -- over budget. The message gives the estimate against the budget and the way to fit. When the block was rendered before it was refused, the message also itemizes each skill and file with its estimate and the total; a single file too large to read within the budget is refused from its size alone.

**Gotchas.**

- The estimate is the character count divided by four, rounded up. It can undercount code-heavy or CJK text.
- Exit 4 is the one refusal answered by changing the arguments and running again. Nothing is truncated and no smaller block is printed.
- The md-domain `render` verb is this command behind a lane, and `references/lanes/render-lane.md` is the procedure Claude follows for it.

## HTML hierarchy report

The interactive HTML hierarchy report ships with the `md-domain` skill's `audit_skill` lane (the umbrella for skill analysis, reports, and fixes; reached via `/md-domain audit skill`). Since v0.7.0 the renderer (`render_html(corpus)`) sits in `skills-kit/skills/md-domain/scripts/skill_hierarchy_report.py` and is invoked via the `hierarchy` subcommand:

- `/md-domain audit skill hierarchy` -- write `<project-root>/tmp/skill-hierarchy.html` and echo the path.
- `/md-domain audit skill hierarchy <path>` / `/md-domain audit skill hierarchy -` -- explicit path / stdout.
- `(cd plugins/skills-kit && "${BOOTSTRAP_PROJECT_PYTHON:-${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}}" skills/md-domain/scripts/skill_hierarchy_report.py [...flags])` -- direct invocation for dev iteration from a synced dev tree (`uv sync --extra dev` once first; default output `<project-root>/tmp/skill-hierarchy.html`).

See `report-usage.md` (in this same skill-domain/ directory) for the full reference, including the companion `roster` subcommand for the markdown view.

The `skill-report` slash command from 0.6.x has been retired -- both reports moved under the skill-audit lane (now the `audit_skill` lane) because the namespace covers analysis broadly (single-skill audits, corpus-wide reports, future auto-fixes); skill-audit's own slash command was later collapsed into the `/md-audit` front door, and that front door dissolved in turn into `/md-domain audit skill` at the phase-3 restructure.

The hierarchy is three levels deep:

```
All (N skills)
  |- User skills (N)         -- ~/.claude/skills/
  |- Project skills (N)      -- <project>/.claude/skills/
  `- Plugins (N)             -- enumerated from installed_plugins.json
        |- <marketplace-1>
        |    |- <marketplace-1>:<plugin-a> (N)
        |    `- <marketplace-1>:<plugin-b> (N)
        `- <marketplace-2>
             `- ...
```

Sections are HTML `<details>`/`<summary>` -- expand and collapse interactively, no JavaScript required. The `skill-type` cell carries a hover tooltip describing the type's purpose, audit criterion, prohibited patterns, required frontmatter, and required contract-block fields. Tooltip content is authored from `skills_kit_lib/schema_registry.py` and `framework.md`; the static table in the script body is the source of truth.

Corpus discovery is delegated to `skills_kit_lib/corpus.py` (see the "Shared discovery" section below), so the HTML and markdown views enumerate the same set of skills.

## Shared discovery: skills_kit_lib/corpus.py

The plugin-level `skills_kit_lib.corpus` module is the single source of truth for "what skills exist in this session's universe?" Both `skill_hierarchy_report.py` (HTML) and `scripts/report.py` (markdown roster dispatcher) consume it -- and references-audit's scanner derives its plugin tier from it -- so their corpora cannot diverge.

What `corpus.discover_corpus()` returns:

- `SkillCorpus.user` -- list of `SkillRecord` from `~/.claude/skills/`.
- `SkillCorpus.project` -- list of `SkillRecord` from `<project-root>/.claude/skills/` (only when `project_root=` is supplied).
- `SkillCorpus.plugins` -- list of `PluginEntry`, one per active install per `installed_plugins.json`. Each `PluginEntry` has `name`, `marketplace`, `version`, `install_path`, and a `skills` list.

Each `SkillRecord` carries the parsed YAML frontmatter and (when present) the body's YAML type contract -- extracted via `skills_kit_lib.document_walker`, so every fenced block is considered and a skill-type root wins over an example block. `detect_skill_type(record)` returns `(skill_type, variant)` using the same rules both renderers apply.

The helper does not read CLAUDE.md, does not walk cwd-downward (the audit-flow `discover.py` scripts handle that, separately, on the shared `skills_kit_lib.dirwalk` walk), and does not edit anything.

## Shared structural detectors: skills_kit_lib/markdown_heuristics.py

`markdown_heuristics` exports the parsing primitives (`parse_frontmatter` -- the one frontmatter parser, with light/regex and full/pyyaml modes -- and `parse_body`) and the structural detectors (`has_excuse_reality_table`, `count_ordered_steps`, `has_conditional_loading`, etc.) plus the `type_signals()` scoring function used by `audit` and `classify`. Per SSOT, the detectors live there exactly once.

`markdown_heuristics` is intentionally narrower than `corpus`: the audit / classify CLIs work on a single SKILL.md path supplied by the user and don't need corpus-wide discovery. Likewise, `corpus` does not implement structural detectors -- it stops at "find SKILL.md files and parse their frontmatter + body type contract."

When extending the heuristics (new structural marker, new type signal), modify `markdown_heuristics.py` first, then add the row to whichever consumer needs the new signal.

[Remediation content-loss check](check-content-loss.md). Must read when running audit-lane.md Step 5a.

## Calibration history

The scripts are v1. Friction surfaced during smoke-testing on existing plugins-kit skills will feed Phase 4 calibration:

- The skill-authoring SKILL.md itself classifies as mixed-type because its orientation sections include ordered steps and a "recognize and split" callout. This is the SSOT-extension orientation-summary case in action -- the script flags for judgment, not for failure.
- The cache-report SKILL.md classifies as `indeterminate` because its content uses formatting the heuristics don't yet recognize (e.g. user-objective descriptions without ordered-list steps). Phase 4 audits will surface whether this is a heuristic gap or a genuine gap in the skill's structure.
- The bootstrap SKILL.md scores tied between technique-content and reference-content. It declares reference-skill but contains both shapes. This is a real mixed-type finding, separate from script calibration.
