# Configuring skills-kit standards

skills-kit ships every opinion on by default. This reference is the
user-and-Claude-facing guide to tuning them: where the configuration lives, how
to disable an optional rule or tune a threshold, the full catalog of what is and
is not configurable, and how to add standards of your own. It covers
CONFIGURING the standards; authoring an additive standards file is covered by
[authoring-standards.md](authoring-standards.md), cross-referenced below.

Three tiers of opinion, one rule per row in the audit output:

- **Architectural** -- the structural spine (the YAML type contract, mixed-type
  and cross-block drift). Never configurable. Extensible only through the
  `audit-framework.yaml` registry, not through this configuration surface.
- **Optional** -- the tunable opinions (frontmatter hygiene, size limits,
  record floors, the per-type heuristic rows). Each carries a stable id you can
  disable, and some consume a tunable threshold.
- **Inoffensive** -- mechanical integrity checks (frontmatter and name presence
  and charset, reference reachability, asset-path resolution). No knob. The
  razor: disabling one could never make a correct document.

## Layer model

Configuration lives in version-controllable directories that mirror
`bootstrap.json` layering. Precedence runs lowest to highest; `config.yaml`
values deep-merge later-wins, and additive `*-standards.md` files union across
every layer (a later layer appends, never replaces).

| # | Location | Kind | Durability |
|---|----------|------|------------|
| 0 | `skills_kit_lib/defaults/standards/` (inside the plugin) | shipped standards | ships with the plugin; must exist |
| 1 | `<user_dir>/skills-kit/config.yaml` + `*-standards.md` | config + standards | version-controlled in the user's `~/.claude` repo -> fleet-wide |
| 2 | `<user_dir>/skills-kit/config.local.yaml` | config only | gitignored per-machine overlay |
| 3 | `<project>/.claude/skills-kit/config.yaml` + `*-standards.md` | config + standards | committed to the project -> team-wide |
| 4 | `<project>/.claude/skills-kit/config.local.yaml` | config only | gitignored personal overlay |

`<user_dir>` is `$CLAUDE_CONFIG_DIR` when set, else `~/.claude` (the harness
config directory).

Layer 0 holds three files. `SKILL-standards.md` declares the frontmatter-hygiene
(description and skill-type), body-size, references-layout and YAML-contract
floor criteria every SKILL.md audit applies. `SKILL-legacy-standards.md`
declares the legacy per-skill-type heuristic criteria: they apply only to a
SKILL.md that declares the skill type a criterion names and carries no YAML
contract block, and they read the body with fenced code removed.
`CLAUDE-md-standards.md` declares the size and record-floor criteria every
CLAUDE.md / AGENTS.md audit applies (see "Shipped standards criteria" in the
catalog below). All three are part of the install: when any file is missing,
every SKILL.md and CLAUDE.md audit stops with an error instead of skipping
those rows. A plain `audit.py` run without `--config` applies layer 0 alone;
`--config` and `scripts/resolve_standards.py` apply every layer.

Durability rationale, one line each:

- **User layer** (`<user_dir>/skills-kit/`) is version-controlled in the user's
  `~/.claude` repo, so its config and standards apply fleet-wide across every
  machine and project.
- **Project layer** (`<project>/.claude/skills-kit/`) is committed to the
  project, so its config and standards apply to everyone on the team.
- **`config.local.yaml`** at either layer is gitignored, so it carries
  per-machine or personal overrides that must not travel to other machines or
  teammates. It carries config only -- no standards files.

## `config.yaml` format

A layer's `config.yaml` (and its `config.local.yaml` overlay) carries six
optional top-level keys:

```yaml
rules:
  <rule-id>: off        # disable an optional rule
thresholds:
  <threshold-name>: <positive int>   # override a threshold default
adapters:
  <adapter-id>:
    <setting>: <value>  # opt an adapter in (see Adapters)
audit:
  fix_mode: apply       # apply | propose (see Audit behaviour)
  size_violation: fail  # fail | improve (see Size violations)
lane_models:
  detect: [{id: sonnet, effort: low}]   # per lane family, in preference order
exclude_paths:
  - Docs/ClaudeDocumentation/**   # never audit these files (see Excluded paths)
```

`lane_models` sets the model and effort of each md-domain lane family
(`detect`, `classify`, `coverage`, `generate`, `remediate`, `audit_job`). A
layer's list for a family replaces the lower layer's list wholesale. Ids that
`agent()`/Agent cannot run (anything but `fable`, `opus`, `sonnet`, `haiku`)
are dropped from the agent families and reported, not rejected. Run
`skills_kit_tool.py lane-models --check` to validate; the full contract is in
`references/lanes/audit-lane.md`, "Lane models".

All six keys are optional. An absent file is skipped silently; a present file with
a malformed root, an un-tunable rule id, or an unknown threshold is a loud error
(see Troubleshooting).

### Worked example: disable an optional rule

To stop the audit from flagging descriptions that lack a "Do NOT use for..."
exclusion clause, disable `desc-exclusion-clause`:

```yaml
rules:
  desc-exclusion-clause: off
```

A rule value accepts only `off` (or `false`); the id must be one of the optional
rules below, or the `id` of a criterion declared by a standards file resolved
for this project (any layer, any subject) -- see
[authoring-standards.md](authoring-standards.md). Disabling an architectural or
inoffensive rule is refused.

### Worked example: disable a coverage criterion

The `analyze` verb's admission criteria carry the same kind of id. To stop
coverage suppressing a fact that an ancestor CLAUDE.md already carries -- the
one opinion in `standards/coverage-standards.md` whose own text concedes a
competent team disputes it -- disable `already-ambient-suppressed`:

```yaml
rules:
  already-ambient-suppressed: off
```

The criterion is ON by default and stays on for everyone who writes nothing. A
team that prefers a second placement at a trigger site near the code switches it
off in whichever layer the preference belongs to: the user layer for a personal
posture, the project layer for a team's. Every id in
`standards/coverage-standards.md` takes the same key.

### Worked example: tune a threshold

To change the configured SKILL.md body line limit, raise `body_max_lines`:

```yaml
thresholds:
  body_max_lines: 750
```

A threshold override must be a positive integer and must name one of the
thresholds below. Tuning a threshold is independent of disabling a rule: a
threshold consumed by an architectural or inoffensive rule (for example
`mixed_min_score` or `name_max_chars`) is still tunable even though that rule
cannot be disabled.

## Rule-id catalog

Every built-in rule id belongs to exactly one bucket. Audit findings use the
`rule` field. The tables below are the complete catalog.

Two kinds of id share the Optional table, and the difference is WHO applies
them, not whether they are configurable. Most rows are mechanical rules the
`audit.py` validator evaluates. The `CV-` rows are the coverage lane's
admission criteria (`standards/coverage-standards.md`): their enforcement is
judgment, so an agent applies them inside
`workflow/coverage-detect.js`, which stops applying a criterion whose id
this configuration disables, so the candidates it would have rejected are
proposed. Disabling one therefore changes what an `analyze`
run proposes, not what an `audit` run reports. The two surfaces read the same
`rules:` block and the same id namespace -- see "Worked example: disable a
coverage criterion" above.

The shipped standards criteria have a table of their own. They are not
catalog rules: the shipped `SKILL-standards.md`, `SKILL-legacy-standards.md`
and `CLAUDE-md-standards.md` declare each one (statement, severity, and any threshold default), and a
registered `audit.py` evaluator, keyed by the criterion id, performs the check.
They take the same `rules: {<id>: off}` key, and a threshold one of them
declares takes the same `thresholds:` key as a built-in threshold. A criterion
declares only a threshold it alone owns (`desc_max_chars`, `import_max_lines`);
its evaluator may also read a built-in threshold without declaring it, as
`body-size-signal` and `claude-md-size-signal` read `body_max_lines` and
`body_max_tokens`, so one override of a built-in threshold moves every rule that
reads it.

<!-- BEGIN GENERATED: rule-catalog (gen_standards_doc.py; SSOT: rule_catalog.py + audit.py THRESHOLDS) -->

### Architectural -- never configurable

The structural contract. These rules have no config knob and are extended only
through `audit-framework.yaml`.

| Rule id | What it checks |
|---------|----------------|
| `yaml-contract` | The YAML type-contract block is recognized and validates against its schema (root key found, required keys present, rules satisfied). |
| `mixed-type` | A SKILL.md declares exactly one skill-type root -- no drift across two type contracts (consumes `mixed_min_score`). |
| `cross-block-drift` | Multiple YAML blocks in one document do not disagree about the document's type. |

### Optional -- disableable via `rules: {<id>: off}`

| Rule id | Meaning |
|---------|---------|
| `absent-fact-earns-ambient-cost` | CV-1: a coverage candidate is durable and consequential rather than cheaply recoverable from the local files. |
| `already-ambient-suppressed` | CV-2: a fact already carried by any CLAUDE.md in the directory's ancestor chain is not a candidate, a trigger site closer to the code included. |
| `fact-scoped-to-this-directory` | CV-3: a candidate is a fact about the assessed directory's own direct code, and its destination is that directory. |
| `candidate-tier-classified` | CV-4: every surviving candidate is classified finding-convertible or context-only, and the classification is reported. |
| `hazard-durability` | CV-5: an observed hazard earns ambient prose only when it is durable, or severe and not being fixed. |
| `loud-failure-excluded` | CV-6: a constraint that is documented, fails loudly at runtime, and is test-enforced is not a candidate. |
| `evidence-floor` | CV-7: every candidate cites a file and line observed in source; a convention needs two or more instances or one authoritative source. |
| `present-content-not-re-audited` | CV-8: coverage judges absent facts only and never evaluates content already present. |

### Optional -- shipped standards criteria, disableable via `rules: {<id>: off}`

Declared in the shipped standards layer, `skills_kit_lib/defaults/standards/`,
and evaluated by a registered `audit.py` evaluator. The standards file is the
source of each statement, severity and threshold default.

| Criterion id | Subject | Severity | Statement |
|--------------|---------|----------|-----------|
| `claude-md-import-size` | `claude_md` | fail | Every `@import` target in a CLAUDE.md / AGENTS.md is at most `import_max_lines` lines. |
| `claude-md-size-signal` | `claude_md` | fail | A CLAUDE.md / AGENTS.md body is at most `body_max_lines` lines and `body_max_tokens` approximate tokens. |
| `claude-md-record-floor` | `claude_md` | fail | A CLAUDE.md that carries a `claude_md:` block declares at least one record across the `insights` / `conventions` union. |
| `ref-example-block` | `skill_md` | judgment | A reference-skill body has an "Example" heading. |
| `ref-gotcha-block` | `skill_md` | judgment | A reference-skill body has a "Gotcha" heading. |
| `ref-prohibited-discipline` | `skill_md` | fail | A reference-skill body omits discipline content (rule+counter, RED/GREEN/REFACTOR). |
| `ref-prohibited-checklist` | `skill_md` | fail | A reference-skill body omits a workflow tickbox checklist. |
| `pattern-recognition-block` | `skill_md` | judgment | A pattern-skill body carries a recognition-criteria marker. |
| `pattern-counter-example` | `skill_md` | judgment | A pattern-skill body carries a counter-example or "do NOT apply" marker. |
| `pattern-prohibited-bundle` | `skill_md` | fail | A pattern-skill ships no `scripts/` or `bin/` utility bundle. |
| `pattern-prohibited-checklist` | `skill_md` | fail | A pattern-skill body omits a workflow tickbox checklist. |
| `pattern-prohibited-rule-counter` | `skill_md` | fail | A pattern-skill body omits rule+counter (excuse-to-reality) pairs. |
| `technique-ordered-steps` | `skill_md` | fail | A technique-skill body has an ordered-step sequence. |
| `step-tracking` | `skill_md` | fail | A technique-skill with more than three steps carries a tickbox checklist or a step-tracker invocation. |
| `technique-prohibited-pressure-test` | `skill_md` | fail | A technique-skill body omits adversarial RED/GREEN/REFACTOR pressure testing. |
| `wrapper-ordered-step` | `skill_md` | fail | A technique-wrapper body has an ordered-step sequence (its one numbered step). |
| `wrapper-procedure-cited` | `skill_md` | fail | A technique-wrapper body cites at least one references/ document, and every document it cites exists. |
| `wrapper-max-lines` | `skill_md` | fail | A technique-wrapper body stays within `wrapper_max_lines` lines. |
| `discipline-rule-counter` | `skill_md` | fail | A discipline-skill body carries at least one rule+counter pair. |
| `discipline-red-flags` | `skill_md` | fail | A discipline-skill body carries a "Red flags" list. |
| `discipline-pressure-test` | `skill_md` | fail | A discipline-skill applies adversarial pressure testing to its own rules. |
| `domain-identity-sentence` | `skill_md` | judgment | A domain-skill body carries a single-sentence identity after the H1. |
| `domain-companion-declaration` | `skill_md` | fail | A domain-skill declares its companions (siblings, or an explicit "no sibling"). |
| `domain-orientation` | `skill_md` | fail | A domain-skill body carries orientation content (at least one H2 beyond the index). |
| `domain-reference-index` | `skill_md` | fail | A domain-skill body carries a Conditional-Loading reference index. |
| `domain-prohibited-index-only` | `skill_md` | fail | A domain-skill is not an index-only stub (an index with no orientation content). |
| `desc-160-char` | `skill_md` | fail | The description frontmatter field is at most `desc_max_chars` characters. |
| `desc-directive-form` | `skill_md` | fail | The description opens with "Use when..." or "Invoke when...". |
| `desc-exclusion-clause` | `skill_md` | fail | The description carries a "Do NOT use for..." exclusion clause. |
| `skill-type-tag` | `skill_md` | judgment | A `skill-type` advisory tag is present in frontmatter (else the agent infers the type). |
| `skill-type-valid` | `skill_md` | fail | The `skill-type` value is one of the canonical skill types. |
| `body-line-count` | `skill_md` | info | Reports the SKILL.md body line count (informational count row that always passes). |
| `body-token-count` | `skill_md` | info | Reports the approximate SKILL.md body token count (informational count row that always passes). |
| `body-size-signal` | `skill_md` | fail | A SKILL.md body is at most `body_max_lines` lines and `body_max_tokens` approximate tokens. |
| `refs-one-hop-deep` | `skill_md` | fail | `references/` is one hop deep, except that a nested reference file counts as one hop when SKILL.md's `index.references[]` declares that file's own relative path or its containing directory. |
| `facts-floor` | `skill_md` | fail | A reference-skill declares at least one fact (nested in `reference_skill:` or as a top-level `facts:` unit). |
| `facts-gotcha` | `skill_md` | fail | At least one fact carries a `gotchas` list. |
| `facts-example` | `skill_md` | fail | At least one fact carries an `example` block. |
| `caution-floor` | `skill_md` | fail | A technique-skill carries at least one per-technique gotcha or at least one `anti_patterns` record. |

### Inoffensive -- no knob

Mechanical integrity checks. The razor: disabling one could never make a correct
document, so they carry no config knob.

| Rule id | What it checks |
|---------|----------------|
| `frontmatter-present` | A leading frontmatter block exists. |
| `name-present` | `frontmatter.name` is present. |
| `name-length` | `frontmatter.name` is at most `name_max_chars` characters. |
| `name-charset` | `frontmatter.name` uses the allowed charset. |
| `name-reserved` | `frontmatter.name` is not a reserved name. |
| `desc-present` | `frontmatter.description` is present. |
| `refs-cited-exist` | Every reference cited in the body resolves to a file. |
| `asset-paths-resolve` | Every declared asset-dependency and `tools[].tests` path resolves. |
| `refs-reachable` | Every file under `references/` is reachable from SKILL.md. |
| `claude-md-links-resolve` | Every relative markdown link target and `@import` path in a CLAUDE.md / AGENTS.md (outside code fences) resolves on disk; URLs, `#fragment`-only and absolute targets are skipped. |
| `claude-md-fences-closed` | Every code fence opened in a CLAUDE.md / AGENTS.md is closed. |

## Thresholds

Seven named thresholds carry the numeric limits some rules apply. Override any of
them in `thresholds:`; an override must be a positive integer. A threshold
declared by a shipped criterion takes its default from that criterion.

| Threshold | Default | Consumed by |
|-----------|---------|-------------|
| `name_max_chars` | 64 | `name-length` |
| `body_max_lines` | 500 | `body-size-signal`, `claude-md-size-signal` |
| `body_max_tokens` | 3000 | `body-size-signal`, `claude-md-size-signal` |
| `mixed_min_score` | 2 | `mixed-type` |
| `wrapper_max_lines` | 40 | `wrapper-max-lines` |
| `import_max_lines` | 50 | `claude-md-import-size` (declared by the criterion) |
| `desc_max_chars` | 160 | `desc-160-char` (declared by the criterion) |

<!-- END GENERATED: rule-catalog -->

## Audit behaviour (`audit:`)

The `audit:` block holds behaviour settings, not rule ids, so it is separate
from `rules:`.

`fix_mode: apply | propose`. The default is `apply`: the audit applies FIX
findings as edits. `propose` reports every FIX finding, and every IMPROVE or
SPECIAL item with an apply decision, as a proposal (file, line, criterion,
instruction) and makes no edit.

```yaml
audit:
  fix_mode: propose
```

It layers like the rest of the config. An unknown key or value fails the run
loudly, like an unknown threshold.

Two facts about how `propose` is enforced:

- With two or more files, the remediate lane refuses to dispatch. With a single
  file, the audit lane instructs the agent to make no edit.
- The setting reaches the lane through the run's resolved config as the
  required `fixMode` input. A remediate lane called without it, or with any
  value other than `apply` or `propose`, throws before it edits anything; it
  never assumes `apply`.

`size_violation: fail | improve`. The default is `fail`. Every size threshold
is FAIL by default; `size_violation: improve` makes an over-threshold size
finding advisory with disposition IMPROVE, without making the file
NON-COMPLIANT. This setting covers every size threshold checked by md-domain.

```yaml
audit:
  size_violation: improve
```

The setting layers with the rest of `audit:` and appears in resolved config so
detect workflows and the audit lane apply the same choice.

## Excluded paths (`exclude_paths:`)

`exclude_paths` is a list of globs for files that the audit never touches. A
file that matches is never an audit subject and never a link in a read-reach
chain, so a file it links to is not agent-read through it.

```yaml
exclude_paths:
  - Docs/ClaudeDocumentation/**
  - notes/scratch-*.md
```

- Each glob matches the path relative to the project root, with `/` as the
  separator. Matching is case-sensitive. A glob that matches a parent
  directory excludes every file under it.
- `*` matches within one path segment, `?` matches one character, and `**`
  matches across directories. `dir/**` matches everything under `dir`.
- The list is the union of every layer that sets it (user, then project, each
  with its `config.local.yaml`). A higher layer cannot remove a lower layer's
  glob.
- A value that is not a list, an entry that is not a non-empty string, or an
  absolute path is a loud error: `resolve_standards.py` and the discover
  scripts exit 1 and name the file.
- `discover_all.py` lists each excluded file in `skipped` with reason
  `config-exclude` and counts them in `counts.configExcluded`. The per-lane
  discover scripts print the excluded files.

An excluded file still counts as a citer when the project-doc lane counts the
inbound links of other docs. Coverage and composition discovery do not read
`exclude_paths`.

## Adapters

An adapter is task-specific prompt context that is admitted only for the
model-task pairs it was MEASURED on. Adapters are configured under `adapters:`,
keyed by adapter id.

| Adapter id | Setting | Default | What it does |
|------------|---------|---------|--------------|
| `md-audit-evidence-pack` | `admitted_endpoints` | empty list | Endpoint ids whose project-doc audit jobs get the pre-computed md-audit evidence pack attached to their prompt. |

```yaml
adapters:
  md-audit-evidence-pack:
    admitted_endpoints:
      - local-27b-endpoint      # a placeholder; use your own endpoint ids
```

Three things to know before you add an id:

- **The default is empty, and empty is safe.** With no ids admitted, no job ever
  gets the pack -- exactly the behaviour of not having the adapter. Endpoint ids
  differ per user and per fleet, so skills-kit ships none.
- **An id here is a CLAIM that the adapter was measured for that endpoint on
  markdown audit** -- not that the endpoint is small, local, or likely to
  benefit. Attaching the pack to a model that does not need it costs tokens for
  no gain, so do not widen the set to make a run attach a pack.
- **A mixed preference list is an error, not a guess.** The `audit_job`
  family of `lane_models` (the job's `models`) naming both admitted and
  non-admitted endpoints fails the emit (`emit_audit_jobs.py`, exit 4), because
  the endpoint is resolved at run time and either choice would be wrong. An
  admitted list whose slot effort differs from the measured effort also exits 4.
  Set `audit_job` in a layer so it names one endpoint class, and emit one job
  file per class.

## Additive standards files

Beyond disabling and tuning skills-kit's own rules, a layer may ADD standards of
its own -- opinions skills-kit did not ship. Each is a markdown file carrying one
fenced `standards_set:` block, one file per subject, discoverable by
a filename convention:

| Filename | `applies_to` subject |
|----------|------------------------|
| `SKILL-standards.md` | `skill_md` |
| `CLAUDE-md-standards.md` | `claude_md` |
| `reference-standards.md` | `reference_doc` |
| `doc-standards.md` | `plain_md` |
| `coverage-standards.md` | `code_directory` (shipped only; an authored set is rejected) |

The block's `applies_to:` key is authoritative; the filename is the
discoverability convention. A subject is a file-type primitive or a composition
id. A `code_directory` set (or the former spelling `code_subtree`, normalised
to it) is rejected with a `StandardsConfigError`: the coverage lane applies only
its shipped criteria, so an authored set would be ignored. To change coverage
behaviour, disable a shipped criterion with `rules: {<id>: off}`. Standards
files live in a layer directory (user or
project, not the gitignored `config.local.yaml` overlay) and union across every
layer. Each criterion carries a stable `id`, a `statement`, a `severity`, and a
keyword cluster. A criterion id is unique across every resolved layer, the
shipped one included, and may not repeat a built-in rule id. The
`standards` map that `scripts/resolve_standards.py` prints lists user- and
project-authored files only: the shipped layer's criteria are mechanical, and
`audit.py` evaluates them. For the full block schema, the severity and enforcement
semantics, and a complete example, see
[authoring-standards.md](authoring-standards.md).

## How disables and standards surface in audit reports

Every audit finding quotes the id of the rule or criterion that produced it. A
finding against a skills-kit rule quotes its `rule` id (one of the catalog ids
above); a finding against an additive criterion quotes that criterion's `id`.
This lets a reader go straight from a finding to the config line that would
disable it: read the id, decide the opinion is not for this project, add
`rules: {<id>: off}` -- the same key takes a skills-kit rule id or an
additive criterion's `id`.

At the design level, the audit lanes consume the resolved configuration as
follows:

- A per-run resolver (`scripts/resolve_standards.py`) computes, for the file
  under audit, the disabled-rule set, the threshold overrides, the `audit:` behaviour settings, and the additive
  standards that apply to that file's primitive.
- Additive criteria for the file-type primitives are enforced by the audit
  detect lane and reported under taxonomy `N_user_standard_violation`. The
  coverage lane applies no authored criteria, so a `code_directory` set is
  rejected at resolution rather than accepted and ignored. The
  enforcement is modeled on the ancestor-CLAUDE.md convention
  mechanism: the finding emits the criterion's exact `statement` text verbatim
  together with the source path of the standards file that declared it. The
  agent does not infer a rule the standards file does not state and does not
  restate a criterion in its own words.
- Disabled optional rules are switched off via a `disabledCriteria` set threaded
  into the detect lane (the coverage detect lane included). An audit lane does not report a finding for a disabled id. The coverage lane stops applying a disabled admission criterion, so the candidates it would have rejected are proposed. `disabledCriteria` is a required input: an empty list means nothing is disabled, and a detect lane called without it throws before dispatching any agent rather than applying every criterion. The disable reaches the agent as a prompt instruction rather than a mechanical filter.

## Troubleshooting

Configuration errors are loud, never silent. The resolver raises rather than
degrading to an empty config, and the message names the problem:

- **Disabling an un-tunable rule.** `rules: {yaml-contract: off}` (architectural)
  or `rules: {name-length: off}` (inoffensive) raises an error naming the id and
  its bucket -- only optional rules and authored standards criteria are
  configurable.
- **An unknown rule id.** A typo'd or removed id in `rules:` -- one that names
  neither a catalog rule nor a criterion declared by a standards file resolved
  for this project -- raises an error naming the id (bucket `unknown`).
- **An unknown threshold.** A `thresholds:` key not among the thresholds above raises
  an error listing the valid threshold names.
- **A bad value.** A rule value other than `off`/`false`, or a threshold value
  that is not a positive integer, raises an error naming the offending value.
- **An unknown adapter or adapter setting.** An `adapters:` id that is not in
  the table above, a setting that adapter does not take, or an
  `admitted_endpoints` value that is not a list of non-empty strings, raises an
  error naming the offending id or value. It is loud rather than ignored
  because a typo'd endpoint list admits nothing, which looks identical to the
  empty default.
- **An unknown `audit:` key or value.** An `audit:` key other than `fix_mode`,
  or a `fix_mode` value other than `apply` or `propose`, raises an error naming
  the offending key or value.
- **Malformed config.** A `config.yaml` that is not valid YAML, or whose root is
  not a mapping, raises an error naming the path.
- **An invalid standards file.** A `*-standards.md` whose `standards_set:` block
  is missing or fails schema validation raises an error naming the path and the
  validation failure.
- **A repeated criterion id.** A criterion id that appears twice in one
  `criteria:` list, in two files, in two layers, or under two subjects, or that
  equals a built-in rule id (including a shipped criterion such as
  `desc-160-char`), raises an error naming both sources.
- **A mechanical criterion nothing evaluates.** `enforcement: mechanical` on a
  criterion whose id has no registered evaluator raises an error. Declare it
  `enforcement: judgment` so the detect lane applies its statement.
- **A bad threshold declaration.** A criterion `threshold:` that names a
  threshold its evaluator does not own, that a non-mechanical criterion
  declares, whose default is not a positive integer, that names a built-in
  threshold (even one its evaluator reads), or that two criteria declare,
  raises an error naming the criterion.
- **Shipped standards missing.** When `skills_kit_lib/defaults/standards/`
  or any of its `SKILL-standards.md`, `SKILL-legacy-standards.md` and
  `CLAUDE-md-standards.md` is absent,
  resolution and every SKILL.md and CLAUDE.md audit exit 1 naming the path. The install is incomplete; reinstall or update the
  plugin.
- **pyyaml unavailable.** Resolution raises an error naming the missing
  dependency and the skills-kit plugin venv to run under, and
  `scripts/resolve_standards.py` exits 1. It does not fall back to defaults:
  an unread config would look identical to an empty one. The audit without
  `--config` still runs in its contract-staged state, and reports each shipped
  criterion that applies to the document as a deferred judgment-required row:
  the shipped file cannot be read, so neither its severity nor its threshold
  default is assumed. The body-size checks are exceptions: their built-in
  thresholds and FAIL severity are known and still checked. A `skill-type-valid` finding is therefore a deferred
  row, not a FAIL, on an interpreter without pyyaml; likewise
  `refs-one-hop-deep` is a deferred row (a nested, undeclared reference file is
  not a FAIL there), and the two count rows carry no count. `claude-md-import-size`
  is a deferred row on a CLAUDE.md, and
  `claude-md-record-floor` has no row because the `claude_md:` block it needs
  cannot be parsed. The four SKILL.md contract floors (`facts-floor`,
  `facts-gotcha`, `facts-example`, `caution-floor`) have no row for the same
  reason: they read the parsed contract block, so without pyyaml they report
  nothing, not a deferred row. The legacy per-skill-type heuristic rows
  (`SKILL-legacy-standards.md`) are the exception to the deferral: they are
  deterministic heading and marker tests that a bare interpreter has always
  reported with their real verdict, so they still do, each at the severity its
  evaluator carries a pinned copy of.
- **A `--primitive` no lane consumes.** `scripts/resolve_standards.py
  --primitive code_directory`, or an unknown name, exits 2 with a usage error.
  No lane applies authored standards for that subject, so its list could only
  ever be empty.
- **Custom standards ignored by an unattended run's acceptance check.** The
  project-doc audit contract (`scripts/check_project_doc_audit.py`, described in
  [lanes/audit-lane.md](lanes/audit-lane.md)) parses the valid criterion and
  taxonomy ids from ONE standards document. It does not run the layer resolver,
  so it defaults to the shipped
  `references/standards/project-doc-standards.md`. When a layer supplies your
  own project-doc standards, pass that resolved path with `--standards` or the
  check validates findings against the shipped id set.

## Source of truth

The rule-id catalog and threshold table above are generated; do not edit the
marked region by hand. Their sources are `skills_kit_lib/rule_catalog.py`, the
built-in `THRESHOLDS` in `skills_kit_lib/audit.py`, and the shipped
`skills_kit_lib/defaults/standards/SKILL-standards.md`,
`SKILL-legacy-standards.md` and `CLAUDE-md-standards.md`.
