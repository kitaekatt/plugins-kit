# skills-kit plugin orientation

Plugin-level orientation for `plugins-kit:skills-kit`. The plugin's artifact is **markdown generally** -- every md file a project accumulates: SKILL.md, CLAUDE.md, project docs, READMEs, and skill references (see "Total ownership" below). It is organized around a **verb x artifact matrix** over that `md` artifact -- **audit** and **author** crossed with the artifacts (`skill` = SKILL.md, `claude-md` = CLAUDE.md, `project-doc`, `references`), plus **generate** (claude-md only, written from analysis-produced coverage), **analyze** (report-only, subject is CODE) and **render** (skill only; one command lane that prints a skill as prompt text) -- and since 2026-07-29 that matrix is expressed as DATA inside a single skill rather than as topology. Author and generate differ by INPUT PROVENANCE, not output: see md-domain/CLAUDE.md `author_and_generate_split_on_provenance`. `skill` and `claude-md` are the *typed* specializations (the ones with a formal schema contract), not the whole surface: the domain also audits project docs and cross-references, and the framework claims ownership of every md role.

The plugin ships **four skills**:

- **`md-domain`** (`/md-domain`) -- the single front door. One dispatch table (verb x artifact -> lane record), three shared verb procedures (audit; one producing lane serving both author and generate; analyze) plus render's short command procedure, four per-artifact standards docs, the placement spine, and all the audit machinery.
- **`knowledge-encoding`** -- encoding a discovered insight into a persistent home.
- **`update-documentation`** -- end-of-session review of what the work implies for the docs.
- **`materialized-output`** -- designing a tool that produces a materialized insight.

A fresh agent landing here should read this file first; the `plugin_surface_overview` insight below is the canonical per-surface map, and `which_surface_for_which_task` points at the right file for the task at hand.

The framework the plugin advocates:

- **Total ownership (the conceptual goal).** skills-kit is an opinionated model for owning EVERY md artifact in a project: SKILL.md, CLAUDE.md (root / subsystem / directory / .local), skill references, project docs, README (the derived human brief), committed generated artifacts (provenance-only), and the out-of-band surfaces the md graph touches (in-code contract docs, runtime asset dependencies). An md file the framework cannot name a role for is a gap in the framework -- not an exempt file. Stress-test gaps are worked into the spine (`md-domain/references/cohesion-principles.md`) and the audits, never waved off.
- **Audience-Claude.** Skills are runtime context for Claude, not human documentation.
- **Form-choice bias toward structured data.** Default to YAML for LLM-facing content; prose only when content is naturally narrative.
- **Schemas are floors, not ceilings.** Each per-type schema names the required minimum; authors may add load-bearing structured keys beyond it.
- **Audits drive refinement.** Friction is discovered by running real audits, not theoretical iteration.

The YAML block below is the load-bearing surface for routing into the skills, the scripts, and the canonical references.

```yaml
claude_md:
  _schema_version: "1"
  scope:
    directory: plugins/skills-kit
    covers:
      - what the skills-kit plugin ships and how to use it
      - the canonical surfaces (standards docs, cohesion-principles, glossary, framework, schemas, scripts) and which to load when
      - the merge-gate convention for any change touching schemas or canonical references
      - dependency posture (pyyaml, katsoft-llm-kit and katsoft-contracts via bootstrap.json + pyproject.toml, never manual pip)
    excludes:
      - shape decisions about md-domain itself (covered by skills/md-domain/CLAUDE.md)
      - audit-driven framework decision provenance (covered by skills/md-domain/references/provenance/)
      - validator and script internals (covered by skills_kit_lib/CLAUDE.md)
      - per-plugin dependency posture for other plugins (covered by plugins-kit/CLAUDE.md)
  insights:
    - id: plugin_surface_overview
      keywords:
        - skills-kit overview
        - what is this plugin
        - md-domain front door
        - four skills
        - standards docs
        - audit script
        - classify script
        - tag script
        - schema validator
        - configure standards
        - rule catalog
        - standards resolver
      origin: Phase 4.6 P5 plugin-level orientation surface (2026-04-30); rewritten for the md-domain fold (2026-07-29).
      added: "2026-04-30"
      summary: >-
        skills-kit ships four skills -- md-domain (the single verb x artifact front door, owning the standards docs, both verb lanes, the placement spine, the audit framework, and the discover/workflow machinery) plus knowledge-encoding, update-documentation, and materialized-output. The audit/classify/tag/material validators and the standards-configuration surface live in skills_kit_lib. Error-driving constraints: schema_registry.py wins over glossary/framework.md on divergence; standards resolution does NOT degrade without pyyaml (exit 1, never an empty config); audit.py DOES degrade to contract-staged without pyyaml; material.py exits 0 printed, 1 refused, 2 usage, 3 library unavailable, 4 over budget.
      detail: |
        File index: skills/md-domain/SKILL.md (its references block lists every
        file; its dispatch table is the routing source). Shape decisions for the
        skill: skills/md-domain/CLAUDE.md. The fold that created md-domain is
        recorded there too (`md_domain_fold`,
        `contracts_preserved_verbatim_through_the_fold`).

        The other three skills (knowledge-encoding, update-documentation,
        materialized-output) own neither placement nor the standards.

        Validators (skills_kit_lib/, invoked by md-domain's capabilities):
        - schema_registry.py -- canonical machine-readable per-type contract;
          SCHEMAS_BY_ROOT dispatches by YAML root key. It wins over
          references/skill-domain/glossary.md, framework.md and the
          standards/skill-standards.md contract tables on divergence.
        - audit.py -- three states (yaml-validated / contract-staged /
          legacy-fallback); degrades to contract-staged without pyyaml.
        - classify.py -- the YAML root key is deterministic; heuristic scoring
          is the legacy fallback.
        - tag.py -- idempotent skill-type: frontmatter writer; refuses to
          overwrite a differing value without --force and refuses missing
          frontmatter (never invents).
        - material.py -- the one binding to bootstrap_lib.skill_material and
          the `material` command behind the md-domain `render` verb (exit codes
          0 printed, 1 refused, 2 usage, 3 library unavailable, 4 over budget).
          No fifth skill exists for it; the skill count stays four.

        Standards-configuration surface: rule_catalog.py (RULES, SSOT for rule
        id -> bucket / description); standards_resolve.py (self-contained,
        stdlib+pyyaml, no bootstrap_lib); defaults/standards/SKILL-standards.md,
        SKILL-legacy-standards.md and CLAUDE-md-standards.md are layer 0 and all
        three must exist (evaluated by audit.MECHANICAL_EVALUATORS). Layer
        model, config.yaml format, thresholds and error behavior:
        skills/md-domain/references/configuring-standards.md.
    - id: which_surface_for_which_task
      keywords:
        - reading order
        - which file
        - vocabulary lookup
        - contract lookup
        - schema lookup
        - standards lookup
        - placement question
        - audit operation
        - classify operation
        - tag operation
      origin: Phase 4.6 P5 plugin-level orientation surface (2026-04-30); re-pointed at the md-domain surfaces (2026-07-29).
      added: "2026-04-30"
      summary: Vocabulary -> md-domain/references/skill-domain/glossary.md. Contract floor -> skills_kit_lib/schema_registry.py. Framework tables -> md-domain/references/standards/skill-standards.md section 6. What good looks like -> md-domain/references/standards/. Decision provenance -> md-domain/references/provenance/ + md-domain/CLAUDE.md. Validator internals -> skills_kit_lib/CLAUDE.md.
      detail: |
        - "What does <term> mean?" -> md-domain/references/skill-domain/glossary.md,
          search the appropriate sub-grouping (files / conventions /
          external_binding / principles / patterns / skill_types / attributes /
          sources). Every record has a keywords cluster for routing.
        - "What are the required keys for type X?" -> skills_kit_lib/schema_registry.py
          (canonical, machine-readable contract floor).
        - "What do the type contracts look like for human review?" ->
          md-domain/references/standards/skill-standards.md section 6 tables;
          schema_registry.py wins on divergence.
        - "What does a good SKILL.md / CLAUDE.md / project doc / cross-reference
          look like?" -> md-domain/references/standards/<artifact>-standards.md.
          Same doc for both verbs -- read detecting for an audit, producing for
          generation.
        - "Where should this fact live?" -> md-domain/references/cohesion-principles.md.
          Never re-derive the placement algorithm from memory.
        - "Does this skill satisfy its type contract?" -> run audit.py against the
          SKILL.md path. Zero FAILs is well-formed.
        - "Why does the framework forbid Y / require Z?" ->
          md-domain/references/provenance/ (the dec_N framework decisions and the
          folded skills' histories) for contract rationale;
          md-domain/CLAUDE.md for why the SKILL tree has this shape.
        - "How does the validator decide between yaml-validated / contract-staged /
          legacy-fallback?" -> skills_kit_lib/CLAUDE.md three_audit_states insight.
    - id: merge_gate_convention
      keywords:
        - re-audit gate
        - merge criterion
        - schema change discipline
        - framework change discipline
        - standards change discipline
        - zero fails
      origin: P1 convention generalized to plugin level during P5 (2026-04-30); CLAUDE.md roster updated for the md-domain fold (2026-07-29).
      added: "2026-04-30"
      summary: Any change touching schema_registry.py, the glossary, framework.md, or a standards doc must re-audit every plugins-kit SKILL.md (the plugins/*/skills/*/SKILL.md glob -- the count grows; do not hardcode it) plus the CLAUDE.md files enumerated below, to zero FAILs before shipping.
      detail: |
        The plugin advocates schema validation as the audit substrate. Shipping a
        contract change that breaks the plugin's own skills would violate the
        principle the plugin teaches.

        Re-audit invocation pattern:

          for f in plugins/*/skills/*/SKILL.md \\
                   plugins/skills-kit/skills/md-domain/CLAUDE.md \\
                   plugins/skills-kit/skills/materialized-output/CLAUDE.md \\
                   plugins/skills-kit/skills_kit_lib/CLAUDE.md \\
                   plugins/skills-kit/CLAUDE.md \\
                   CLAUDE.md; do
            (cd plugins/skills-kit && "${BOOTSTRAP_PROJECT_PYTHON:-${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}}" -m skills_kit_lib.audit --config "../../$f")
          done

        Catch second-order effects: a tightened technique-skill row may force one or
        more SKILL.md files to gain steps: blocks (this is what happened during the
        audit-prep work unit -- cache-report and test-greeting both gained 1-step
        bodies after Dec-2 was codified).
    - id: dependency_posture
      keywords:
        - pyyaml dependency
        - skills-kit venv path
        - audit graceful degradation
        - HAVE_YAML
      origin: User directive 2026-04-28 codified in plugins-kit/CLAUDE.md; surfaced at plugin level during P5 (2026-04-30).
      added: "2026-04-30"
      summary: skills-kit's Python dependencies are pyyaml, katsoft-llm-kit[config] and katsoft-contracts (pyproject.toml); the plugin venv lives at ~/.claude/plugins/data/plugins-kit/skills-kit/.venv. audit.py degrades gracefully when pyyaml is unavailable (contract-staged state). For the cross-plugin dep-management rule, see plugins-kit/CLAUDE.md.
      detail: |
        skills-kit-specific facts (the cross-plugin rule lives in plugins-kit/CLAUDE.md):

        - bootstrap.json declares venv.check_imports = ["yaml", "llm_kit"]; pyproject.toml
          declares pyyaml, katsoft-llm-kit[config]>=2.1.0,<3 and katsoft-contracts>=1.0,<2 in [project] dependencies.
        - The plugin venv path is ~/.claude/plugins/data/plugins-kit/skills-kit/.venv.
        - audit.py degrades gracefully when pyyaml is unavailable (HAVE_YAML False) --
          the contract-staged state; mechanics in skills_kit_lib/CLAUDE.md
          three_audit_states.
        - Standards resolution does NOT degrade: without pyyaml,
          standards_resolve.resolve() raises StandardsUnavailableError, so
          scripts/resolve_standards.py and audit.py --config exit 1 naming the
          venv. An unread config must not pass for an empty one.
    - id: invocation_paths
      keywords:
        - invoke md-domain
        - run audit
        - run classify
        - run tag
        - discover script
        - bootstrap-installed venv interpreter
      origin: Phase 4.6 P5 plugin-level orientation surface (2026-04-30); re-pointed at md-domain (2026-07-29).
      added: "2026-04-30"
      summary: md-domain loads on its trigger (audit or generation intent over project markdown) or via /md-domain; there is no /md-audit or /md-authoring alias. Scripts run via the plugin venv's Python.
      detail: |
        - Skill: /md-domain bare shows the verb x artifact menu; argument dispatch
          is `/md-domain <verb> <artifact> [selector] [flags]`. Natural language
          routes by the verb and artifact named -- each lane record declares its
          invocation_phrasings. The former /md-audit and /md-authoring commands do
          NOT exist as aliases (clean break, 2026-07-29).
        - Scripts: launch scripts/skills_kit_tool.py under the bootstrap
          interpreter; it re-execs under the plugin venv the bootstrap engine
          provisions (~/.claude/plugins/data/plugins-kit/skills-kit/.venv), so
          audit.py / classify.py / tag.py / material.py run with pyyaml available,
          from any directory:

          "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" \\
            "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/scripts/skills_kit_tool.py" audit \\
            <path-to-SKILL.md-or-CLAUDE.md>

          "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" \\
            "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/scripts/skills_kit_tool.py" material \\
            --skill <path> --budget <n> [--json]

        - The md-domain lane scripts (scripts/discover_*.py, references_audit.py,
          report.py) are stdlib-only entry points invoked by the lanes themselves.
        - Outside the venv (bare system Python): audit.py runs but reports
          judgment-required on the YAML contract row and on each shipped
          standards criterion row (deferred), except that the contract floors
          have no row and the legacy per-type heuristic rows keep their real
          verdicts. classify.py and tag.py operate
          on frontmatter and a regex-detected YAML root key; they do not need pyyaml.
          material.py does not degrade: without bootstrap_lib or pyyaml it prints a
          diagnosis and exits 3. Neither do resolve_standards.py and
          audit.py --config: without pyyaml they exit 1.
    - id: audit_framework_paths_are_cross_plugin_api
      keywords: [audit-framework.md, audit-framework.yaml, cross-plugin consumers, breaking rename, md-domain references, awesome-kit, path contract]
      summary: skills/md-domain/references/audit-framework.md is consumed BY PATH from awesome-kit (plugins/awesome-kit/skills/plugin-ecosystem/SKILL.md); no awesome-kit file names audit-framework.yaml. Renaming or moving them is a breaking cross-plugin change requiring consumer version bumps.
      detail: |
        awesome-kit references plugins/skills-kit/skills/md-domain/references/audit-framework.md
        by literal path (plugin-ecosystem SKILL.md); no awesome-kit file names
        audit-framework.yaml (the shared audit framework is a
        cross-plugin API surface, not a private reference). Treat any
        rename/move/restructure of those two files like a breaking library
        change: update every consumer in the same release and bump the
        consumers' plugin versions, or do not move the files. Grep
        plugins/awesome-kit for "audit-framework" before touching it.

        The md-domain fold is the worked example: the files moved from
        skills/md-audit/references/ to skills/md-domain/references/, and the
        consumers were re-pointed and version-bumped in the same change. No stub
        was left at the old path -- a stub would be the half-migration
        anti-pattern.
      origin: Arch-review finding S19 (2026-06-09); path updated for the md-domain fold (2026-07-29).
      added: "2026-06-10"
  conventions:
    - rule: "Audit workflow lanes take an explicit model AND effort from the lane_models config slot -- never inherit either from the session and never hard-code a `model:` literal in a workflow script. Every script takes a REQUIRED `laneModels = {run, dropped}` argument and throws when it is absent. The shipped defaults live in skills_kit_lib/defaults/lane_models.yaml (haiku + low then luna low for the decided-edit lanes classify and remediate, sonnet + low then luna high for the rest; audit_job is luna high then sonnet low). lane_models.lane_route ranks each agent-only family with llm-kit describe(caller=session), so the user's disabled and reserve overrides apply, and routes a Claude core id to agent() and a codex harness entry to the md-lane bridge (agents/md-lane-bridge.md running scripts/run_lane.py); any other id is dropped and reported, not rejected. Slot, layers, route and bridge: skills/md-domain/references/lanes/audit-lane-models.md, 'Lane models'. A new audit workflow script must follow the same shape."
      keywords:
        - workflow lane model
        - lane_models
        - lane_route codex bridge
        - sonnet low default
        - no inherited effort
        - token cost
        - agent() model default
      why: "Without explicit routes, every fan-out lane inherits the main-loop session model and effort. User decision 2026-10-02, replacing the earlier opus/high detect pin (user directive 2026-07-13): 'md-domain: can always be [luna high, sonnet low]'; 'if luna is incompatible drop luna'; 'yeah i get it you can't use luna in a workflow'; 'it should just be dropped if it doesn't work'; 'and it shouldn't be specified for a workflow specific specification, but even if it is, it should be dropped as incompatible'. Coverage and generate lanes: 'All sonnet low'. For the llm-kit project-doc audit (emit_audit_jobs): 'That sounds wrong it should do it the same way as everything else'. Frontier models (astra, fable) stay banned from review lanes as a convention. Codex route (user, 2026-11-25): 'build them', with the goal 'right now i ahve a bunch of codex resets to use up, and I'd like to put Reset Mode on codex'; the Claude seat stays first so codex leads only when a reserve on Claude lowers its pace below codex's. Reserve (user, 2026-12-15, replacing Reset Mode): 'I'll say 40% is a good number so after you implement this configure us with 40% for claude'; 'At 100%, we're always using codex.' A Claude seat on a subscription login is paced, so the reserve applies; on API-key or metered auth it is unpaced and ignores the reserve."
    - rule: "A workflow lane is shipped only after ONE REAL DISPATCH through the Workflow tool. Reading it is not testing it, `node --check` is not testing it, and the text-substring contract tests in tests/skills-kit are not testing it -- all three pass on a lane that dispatches zero agents. Two known unrunnable shapes, each of which defeated the checks that caught the other: (a) a bare `input` instead of `let input = args` (with the JSON.parse guard for the string form), which throws `Error: input is not defined` on the first line; (b) a markdown-style backtick-quoted word in prompt prose inside a template literal, which ends the template early -- node accepts the result as a tagged template on an undefined identifier while the Workflow parser rejects the whole script. Do not treat either enumerated shape as the rule; the rule is the dispatch."
      keywords:
        - input is not defined
        - workflow args binding
        - let input = args
        - lane never ran
        - written not working
        - verify by running
        - one real dispatch
        - backtick in prompt prose
        - tagged template
        - unexpected token
        - node --check passes
        - parse error workflow
        - JSON string args
      why: "coverage-detect.js and hierarchy-detect.js both shipped without the binding and were unrunnable from the day they were published -- every call died before the criteria guard and before the preflight, so no failure surfaced in any report. The defect survived the 0.46.0 publish because the campaign using coverage had worked around it with a plain opus agent handed the same refs.criteria path, which was recorded as an off-pin shortcut rather than as evidence the pinned path was broken. Fixed in 0.46.1; the eight older workflows all had the binding (e.g. skill-detect.js, `let input = args`). THEN IT HAPPENED AGAIN: coverage-detect.js shipped unrunnable in 0.47.0 on the backtick shape and was caught only by the first real dispatch (fixed 0.47.1, with a regression test in tests/skills-kit/test_workflow_js_drift.py). That recurrence is why this rule now names the DISPATCH rather than a line to check: the 0.46.1 wording was followed to the letter -- the file did bind `let input = args`, and a session verified exactly that by reading -- which is precisely what made it look tested. The general lesson is the repo's never_hand_make_a_plugins_output rule applied to a lane: a plugin change is verified by the plugin doing the thing."
    - rule: Surface a framework decision as a lessons-learned entry with surface / finding / follow-up provenance before the contract change ships. Land it in skills/md-domain/references/provenance/ (framework and standards decisions), skills/md-domain/CLAUDE.md (decisions about the skill's own shape), or skills_kit_lib/CLAUDE.md (validator-side decisions).
      keywords:
        - provenance
        - decision log
        - lessons-learned
        - surface finding follow-up
      why: A contract change without provenance cannot be rewound. A future agent must be able to reconstruct what audit surface revealed the friction; outcomes alone (the new schema) do not carry that signal.
```
