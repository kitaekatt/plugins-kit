# The audit lane

The ONE audit procedure, parameterized by artifact. It replaces the four
near-identical per-member procedures the folded audit skills each carried.

Load this together with exactly one standards doc, selected by the dispatch
table:

| Lane id | Standards doc | Discover / scan script | Detect / classify lane | Remediate lane |
|---|---|---|---|---|
| `audit_skill` | `../standards/skill-standards.md` | `scripts/discover_skill.py` | `workflow/skill-detect.js` | `workflow/skill-remediate.js` |
| `audit_claude_md` | `../standards/claude-md-standards.md` | `scripts/discover_claude_md.py` | `workflow/claude-md-detect.js` | `workflow/claude-md-remediate.js` |
| `audit_project_doc` | `../standards/project-doc-standards.md` | `scripts/discover_project_doc.py` | `workflow/project-doc-detect.js` | `workflow/project-doc-remediate.js` |
| `audit_references` | `../standards/references-standards.md` | `scripts/references_audit.py` | `workflow/references-classify.js` | `workflow/references-remediate.js` |

Script paths are relative to the skill root (`skills/md-domain/`). At runtime
prefix them with
`"${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/"`.

`audit_references` is the structural outlier -- a whole-corpus scanner rather
than a per-file auditor. Its differences are collected in "The references-lane
special case" at the end; everything before that section applies to the three
per-file lanes.

## Parameters the lane reads from its artifact binding

Nothing in this procedure is artifact-specific except these, all supplied by the
lane record in the dispatch table:

- **standards doc** -- the criteria applied in the DETECT phase.
- **taxonomy** -- the finding-shape catalog for the artifact (rule ids and
  taxonomy ids are preserved verbatim from the folded members: `C-*`, `R-*`,
  `A-*`, `H-*`, `PD-*`, `CD-*`, `DD-*`, and the per-lane `A..N` / `..O` / `..S`
  letter taxonomies including the inconsistent ancestor-convention ids `M_` /
  `R_` / `S_`).
- **discover script** -- target enumeration plus the artifact's mechanical signals.
- **detect lane / remediate lane** -- the two workflow scripts.
- **verdict set** -- `COMPLIANT` / `NON-COMPLIANT` / `DIFF-CLEAN` /
  `NOT-AUDITED` for the three per-file lanes.
- **flags supported** -- `--review` (all three per-file lanes), `--density`
  (`audit_claude_md` only).
- **contract script** -- the unattended acceptance check (`audit_project_doc`
  only: `scripts/check_project_doc_audit.py`); see "Unattended runs: the
  acceptance contract".

## Lane models (configured, never inherited)

Every fan-out lane takes its model AND effort from the `lane_models` config
slot; nothing is inherited from the session. No workflow script contains a
model literal for a lane. Each script takes a REQUIRED `laneModels = {run,
dropped}` argument and throws when it is absent.

The slot, one list of `{id, effort}` entries per lane family, in preference
order:

| family | shipped default |
|---|---|
| `detect`, `coverage`, `generate` | `[{id: sonnet, effort: low}, {id: luna, effort: high}]` |
| `classify`, `remediate` | `[{id: haiku, effort: low}, {id: luna, effort: low}]` |
| `audit_job` | `[{id: luna, effort: high}, {id: sonnet, effort: low}]` |

**Layers.** Shipped `skills_kit_lib/defaults/lane_models.yaml`, then the user
layer `<CLAUDE_CONFIG_DIR or ~/.claude>/skills-kit/config.yaml` with its
`config.local.yaml` overlay, then the project layer
`<project>/.claude/skills-kit/config.yaml` with its `config.local.yaml`
overlay (the same files standards resolution reads). A later layer wins per family key,
and its list REPLACES the lower layer's list wholesale. `resolve_standards.py`
resolves the slot once per run and its JSON carries
`lane_models: {<family>: {declared, run, dropped}}` for the agent-only
families.

**The lane route.** `skills_kit_lib.lane_models.lane_route(entries)` ranks a
family's entries with llm-kit's `describe(caller="session")` (katsoft-llm-kit
>= 2.1.0), so the user's model overrides apply: a `disabled` entry is dropped.
Reserve eligibility follows the [llm-kit usage override rules](../../../../../llm-kit/references/model-overrides.md).
A Claude seat is paced: on a subscription login describe reads the seven-day
pool for it, so the reserve applies. It is unpaced only when the account is not
a subscription (API-key or metered auth); the reserve then ignores it. Describe
keeps unpaced local entries in their declared places and orders movable blocks
by reserve preference, reset urgency and pace. Each shipped family names its
Claude seat first so it stays first without a reserve unless it fails. Each usable entry gets a
`route`. `agent`: a core id (`fable`, `opus`, `sonnet`, `haiku`) runs on
Workflow `agent()` or the Agent tool. `codex`: a codex harness entry (for
example `luna`) runs through the md-lane bridge, below. Any other entry (a
transport, an opencode harness, a front-door member) and any entry describe
rules out (out of quota, unreachable, disabled) is dropped with its reason in
`routes.dropped`. A drop is not an error. If `run` ends up empty, the lane
fails loudly. The workflow lanes try `run` entries in order and move to the
next when the dispatch throws, returns nothing or fails its checks; failover
between declared entries is configured behaviour. The `audit_job` family does
not go through `lane_route`: llm-kit's job runner ranks each job's `models`
with the same `describe` for a process caller, so a reserve applies there
too.

**The md-lane bridge (codex lanes).** A Workflow script has no shell, so a
codex entry is dispatched as one `agent()` call to the
`skills-kit:md-lane-bridge` executor (a Bash-only subagent on haiku, low
effort). Its one command runs `scripts/run_lane.py` with the lane payload
(`{v, entry, access, prompt, schema, cwd?}`) in a here-document and the
digest the script computed over it; the helper refuses a payload that arrives
changed. The helper ranks the one entry through llm-kit's `Reselector` (an
out-of-quota entry is refused before any prompt is sent), builds it with
`create_backend`, and runs one `codex exec` with network off. Detect,
classify, coverage and generate's verification step run with
`-s read-only`; generate's compose and apply steps and apply-mode remediate
pass `access: 'write'` and run with `-s workspace-write`, rooted at
`args.projectRoot` when the caller passes it, else the session directory.
Propose-mode remediate still dispatches nothing. The lane schema is normalized
for codex's strict structured output (every property required, the optional
ones nullable); the answer is validated, its optional nulls removed, and
validated again against the lane's own schema. The helper prints one JSON line
carrying the result and its digest; the executor returns that line, and the
script refuses a result whose digest does not match, so a result is never
paraphrased. A quota or credit halt is written back to llm-kit. The route
record of a codex lane names `route: codex`, its access, the endpoint, the
served model and the sandbox controls applied. A caller without the Workflow
tool runs the same helper on a file `lane-prompt.cjs --out-dir` wrote:
`run_lane.py --input-file <laneInputFile> --entry <id> --effort <effort>`.

**Capping codex lanes (`codexMaxConcurrent`).** At most `codexMaxConcurrent`
codex lanes are in flight at once in one script (default 4; no measured codex
concurrency limit exists, so the default is a conservative choice and the
argument is the knob). A lane whose next entry is codex while the cap is full
moves to its following entry at once and records the cap on its route; it does
not wait. An invalid value (zero, negative, fractional, not a number) throws
before any agent launches.

**Overrides apply.** A user or project layer replaces the shipped default on
that machine, so the model a run uses can differ from the table above. Run
`skills_kit_tool.py lane-models` (launched as Step 1 describes for its entry points) to print
the slot a run will resolve, and quote that output rather than the table when
stating a lane's model.

**Checking the slot.** `skills_kit_tool.py lane-models --check` exits 0 when
every entry is complete, 1 when an entry lacks an effort (findings are
collected across all layers), and 2 when a layer is malformed (unknown family
key, non-list value, unknown entry field, effort outside the known levels,
blank or duplicate id, empty list, or missing shipped file). Without `--check`
it prints the resolved slot as YAML.

**Frontier models stay out of review lanes.** `fable` and `astra` are not
declared for any md-domain lane. This is a convention; nothing enforces it.

The md-audit evidence-pack adapter is enforced in `scripts/emit_audit_jobs.py`,
which attaches the pack only for the endpoints it was measured for. Detect
lanes build their prompts in process and run only core ids and codex harness
entries, so no adapter-admitted endpoint (a transport) reaches them.

## Bounding fan-out (`maxConcurrent`)

Every md-domain workflow lane (detect, classify, remediate, coverage and
generate) takes an optional `maxConcurrent` argument: a positive integer that
bounds how many agents are in flight in each of the lane's fan-outs, through a
worker pool. Unset, nothing but the runtime's own cap bounds the fan-out. An
invalid value (zero, negative, fractional, or not a number) throws before any
agent launches; it is never clamped or ignored. It is a Workflow `args` field
like `laneModels`, and it bounds concurrency only: results, their order and the
lane's schema checks are the same at every value.

## Auditing everything (`discover_all.py`)

"Audit everything" is the menu's name for running the four lanes over a repo.
It is not a lane and has no record in the dispatch table: it is one discovery
run, then one top-level Workflow call per lane. The entry point is
`scripts/discover_all.py`, which re-execs under the plugin venv as
`resolve_standards.py` does:

```
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/discover_all.py" \
  [--out FILE] [--max-concurrent N] [--scope SCOPES] [--sources project|all] [--include-dir NAME] \
  [--project-docs agent-read|unread|all]
```

It performs Step 1 for every lane at once: the discoverers of the three
per-file lanes plus the cross-reference scan, under one pruning policy (links,
noise-named directories and VCS-ignored paths are left out and the pruned
directories reported); one `resolve_standards.py` run for all four primitives;
and each file's `ancestorClaudeMdPaths` and `standardsPaths`. A path that
two lanes would take stays with its owner (a skill's reference documents with
`audit_skill`; CLAUDE.md, AGENTS.md and SKILL.md with their own lanes) and the
duplicate claim is listed under `deduplicated` or counted; a path two lanes
claim under no such rule is an error (exit 2). It leaves out `analyze` and
composition, which read one directory and have no whole-repo default.

The JSON it prints has `lanes`, `skipped` (pruned directories, files no lane
took, empty lanes, each with its reason), `deduplicated`, `counts`, `fixMode`,
`notes`, `readReach`, `projectRoot` and `scanRoot`.

Read reach splits the project documents into two groups. The seeds are only
CLAUDE.md, AGENTS.md, SKILL.md and a skill's reference documents. `agent-read`
is every project document a seed reaches through read links in markdown files,
directly or through a chain of markdown documents (project-doc-standards.md
PD-13); `unread` is every other project document. A non-markdown file (YAML,
JSON, a script, a hook, settings) is never a seed and never a link in a chain,
so a document that only such files name is unread. `--project-docs` selects the group that `audit_project_doc` gets:
`agent-read` by default, `unread` only when the user asks for it, `all` for
both. Size criteria do not apply to an unread document (PD-3, PD-7). Each
project-document record carries `readReach`; the output's `readReach` lists the
seed files and both groups, and `counts` gives `projectDocAgentRead` and
`projectDocUnread`. `lanes.<lane id>` is the `args` object of
that lane's detect script, to embed unchanged in one staged Workflow call
(`--args-key lanes.<lane id>`):
`workflow/skill-detect.js`, `workflow/claude-md-detect.js`,
`workflow/project-doc-detect.js`, and `workflow/references-classify.js` for
`audit_references`. A lane with no subjects is absent from `lanes`, because the
scripts throw on an empty `files`; its `skipped` entry says so. Keep the
run-level `fixMode` and surface `notes` as Step 1 describes. The output is
never nested into a driver script: each lane is its own top-level call (see
"Passing a lane script to the Workflow tool").

`--max-concurrent N` (a positive integer, otherwise a usage error with exit 2)
becomes `maxConcurrent` in every lane's `args` and is absent when not given; see
"Bounding fan-out". The remediate calls of Step 5 take the same field, which
the caller adds to their `args`, since they are built from decided findings and
not by this script. `--scope` and `--sources` are the `audit_references` flags
of the same names. The script emits `review: false` and `density: false`:
review mode needs per-file pre-images, so a change-scoped audit still starts
from Step 1. After detection, each lane's result goes through Steps 3 to 6 as
for a single-lane run.

## The pipeline

```
resolve (main loop)
  -> DETECT  (before-Q&A)  : 1 file inline | 2+ files via <artifact>-detect.js  -> structured findings
                             (review mode: ALWAYS via the workflow lane, any file count)
  -> render report (main loop)
  -> Q&A GATE (main loop)  : interactive decisions | inferred when non-interactive
  -> REMEDIATE (after-Q&A) : 1 file inline | 2+ files via <artifact>-remediate.js -> edits applied
                             (apply mode: check_content_loss.py snapshot before, check after; Step 5a)
  -> final summary + "re-run to verify"
```

**Invoking this lane authorizes the Workflow-tool calls described below.** The
lane's instructions are the opt-in; do not re-prompt the user for permission to
orchestrate.

### Step 1 -- Resolve

Resolve the target set from the arguments. Empty -> the cwd artifact if present,
else stop and surface the cwd; do not improvise a target. `list` -> emit a
numbered list via the lane's discover script and stop. On `audit_skill`, pass
`--references` to `discover_skill.py` when the user's request is about
reference documents rather than the skill roster -- the flag adds each skill's
`references/*.md` (the lane's second subject shape) to the listing, attributed
to its owning skill. On `audit_project_doc`, `discover_project_doc.py` lists
only the agent-read project documents by default, and every record carries
`readReach`; pass `--project-docs unread` or `--project-docs all` only when the
user asks for unread documents. A named path is kept whatever its group, and
size criteria apply to it only when its `readReach` is `agent-read` (PD-3,
PD-7). Integers -> map to paths from the last list output. Path -> use directly.

Strip the flags first:

- non-interactive token (`fast`, `--fast`, `--yes`, `-y`) -> set
  `non_interactive`; also set it when the user's prose expresses the intent
  ("just apply everything, don't ask").
- review token (`review`, `--review`) -> set `review`; also set it on prose
  intent ("review my changes before I submit", "audit the diff"). FALSE by default.
- density token (`density`, `--density`) -> `audit_claude_md` only.

**Reject `review` + `non_interactive`.** "Propose instead of applying, but do not
ask" resolves to doing nothing. Tell the user the two are mutually exclusive and stop.

For each target, also capture `ancestorClaudeMdPaths` (the ancestor-convention
check input): starting from the target's PARENT directory, walk up one directory
at a time until and including the workspace root (the cwd when there is no
enclosing project, otherwise the nearest ancestor containing a `.git` entry),
at each level collect `<dir>/CLAUDE.md`, or `<dir>/AGENTS.md` when that
directory has no CLAUDE.md (precedence: `../standards/claude-md-standards.md`
section 1.0; a shadowed AGENTS.md is skipped), ordered NEAREST-ANCESTOR FIRST, EXCLUDING the target itself. Empty when nothing
sits above it.

`<venvPython>` in the commands below is the skills-kit plugin venv's
interpreter, the one bootstrap provisions with pyyaml. It sits at a path that
does not change across versions:

```
Windows:     "${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}/plugins-kit/skills-kit/.venv/Scripts/python.exe"
macOS/Linux: "${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}/plugins-kit/skills-kit/.venv/bin/python"
```

The expression is bash/zsh syntax. `CLAUDE_BOOTSTRAP_DATA_ROOT` is set only in a
`claudx` session, where the production venv holds the installed release instead
of the working copy. The venv is absent until bootstrap has provisioned the
plugin; `bootstrap_guard.py` (vendored in `scripts/`) is a presence check that
reports that case with an install message and does not locate an interpreter
for the caller. `scripts/resolve_standards.py`, `scripts/skills_kit_tool.py` and
`skills/md-domain/scripts/discover_all.py` need no venv path, because each calls
the guard's `reexec_under_plugin_venv` and moves itself into the venv at start:
launch them under `"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}"`. Only
`-m skills_kit_lib.audit` needs the venv interpreter by name; the equivalent
launcher form is `skills_kit_tool.py audit <path> --json --config`. This file
is a reference, not a skill body, so `CLAUDE_PLUGIN_ROOT` is not substituted in
it and is unset in the Bash tool; every command here anchors on
`SKILLS_KIT_ROOT` instead.

ONCE per run (not per file), resolve the configurable standards via the plugin venv:

```
(cd "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}" && "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" scripts/resolve_standards.py \
   --project-root <workspace root> --primitive <artifact primitive>)
```

Valid `--primitive` values: `skill_md`, `claude_md`, `reference_doc`, `plain_md`.

Pass the primitive that names the artifact: `skill_md` (a SKILL.md),
`reference_doc` (a skill reference document), `claude_md` (a CLAUDE.md or
AGENTS.md) or `plain_md` (a project doc); the filename-to-subject table is in
`../configuring-standards.md`, "Additive standards files". `--primitive` is
repeatable. `code_directory` (and its former spelling `code_subtree`) is not
valid here: no lane applies authored standards for it, and the script exits 2.

A non-zero exit means STOP: the script wrote nothing to stdout and a single
diagnostic line to stderr. Exit 1 is a malformed config layer, an un-tunable
rule id, or an interpreter without pyyaml (the line names the skills-kit venv
to use); exit 2 is a usage error, such as a `--primitive` no lane consumes.
No audit runs on a partial config -- surface that stderr line and stop rather
than falling back to defaults.

On a zero exit, parse its JSON `{ disabled, thresholds, standards, audit, exclude_paths, lane_models, notes }`.
Keep run-level `disabledCriteria` = `disabled`, and per target
`standardsPaths` = `standards.<primitive>`. Both thread into DETECT, and
`disabledCriteria` is REQUIRED there: pass the list even when it is empty. A
detect workflow called without it throws rather than applying every
criterion. An absent config yields empty lists, so default behavior is
unchanged. A non-empty `notes` array must be surfaced in the report header
verbatim.

Keep run-level `fixMode` = `audit.fix_mode`: `apply` (the default when the
config sets nothing) or `propose`. `scripts/resolve_standards.py` always
emits it, validated by `AUDIT_KEYS` in `skills_kit_lib/standards_resolve.py`.
It is read again in Step 5, where every remediate workflow requires it.
Keep run-level `sizeViolation` = `audit.size_violation`. Size is FAIL by
default; `size_violation: improve` makes every over-threshold size finding
advisory with disposition IMPROVE. The resolved setting is passed to detect
workflows and governs mechanical `audit.py` size rows as well.

### Step 2 -- DETECT (before-Q&A)

Choose execution mode by file count; the threshold equalizes the Workflow tool's
per-run overhead.

- **ONE file (non-review)** -- audit inline in the main loop.
- **TWO OR MORE files, or ANY count in review mode** -- call the Workflow tool
  with the script
  `"${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/workflow/<artifact>-detect.js"`
  (passed as described in "Passing a lane script to the Workflow tool" below)
  and `args = { files:[{path, ...artifact signals, ancestorClaudeMdPaths, standardsPaths, preImagePath}], disabledCriteria, review, refs }`.
  One lane per file; returns `{ perFile, totals, review }`. A file whose evidence
  was cut short (a denied or truncated command) carries `evidenceIncomplete`
  (criterion `evidence_incomplete`, JUDGMENT), counted in `totals.evidenceIncomplete`
  before review filtering; it is never a clean result.

  The `refs` object carries `pluginRoot` and `venvPython` (every lane) plus
  the lane's document paths, all absolute. Per lane: `audit_skill` needs no
  doc refs (its prompt cites skill-standards.md by repo path);
  `audit_claude_md` takes `criteria`, `codeDirFilter`, and `densityCriteria`
  -- all three the claude-md-standards.md path (the prompt cites its
  sections 3 and 4 for the latter two); `audit_project_doc` takes
  `criteria` (project-doc-standards.md); `audit_references` (classify)
  takes `standardsDoc` (references-standards.md) and `taxonomyDoc`
  (`../references-finding-taxonomy.md` -- the A-K detection signals and
  remediation defaults; standardsDoc is the fallback when absent).

**Passing a lane script to the Workflow tool: stage it.** The tool runs a
`scriptPath` only when the tool itself returned that path. It refuses the
installed script and every other file on disk, Read or not, although its error
text says a readable working-directory file is accepted. It runs whatever the
returned file holds when the call is made. So stage each lane in three calls,
and never send a lane script or its args through the model:

1. Launch the stub inline:
   `export const meta = { name: 'md-lane-stage', description: 'md-domain lane staging stub' }`
   on one line and `return 'staged'` on the next. Note the `Script file` path the
   result names. Use one stub per lane, because each staged file holds one lane.
2. Copy the lane over it, with its args embedded:
   `"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/stage_lane_script.py" <lane>.js <returned path> --args-file <file> [--args-key lanes.<lane id>]`.
   It replaces the script's one `let input = args` line with the args object
   and refuses a target outside a `workflows/scripts/` directory.
3. Call Workflow with `scriptPath` set to the returned path and no `args`.

Write the args to a file first: `discover_all.py --out` for DETECT, a JSON
file you write for REMEDIATE. Without `--args-file` the lane reads `args` from
the Workflow call as before.

Do not nest lane scripts: no nested `workflow({scriptPath})` call inside a
script, and no inlined multi-script driver. Run each lane as its own top-level
Workflow call, staged as above, and pass
the prior stage's output as `args` -- the route this procedure already takes:
DETECT returns `{ perFile, totals, review }`, the Q&A gate decides, and Step 5
builds the REMEDIATE call's `args` from the decided findings, so the two stages
never share a script.

**REVIEW MODE OVERRIDE: the threshold is 1.** Always use the Workflow path, even
for a single file. A review-mode verdict gates a submit, so it must not depend on
whatever model the session happens to be running; only the lane takes its model +
effort from `lane_models` and enforces the schema. Never run a review-mode detect inline.

**Fallback when the Workflow tool is not exposed** (subagent environments do not
have it): run the 1-file inline procedure sequentially per file -- detection for
all files first, then remediation, keeping the two as separate passes with the
Q&A gate between them. **This fallback does NOT apply in review mode.** Inline
detection inherits the session's model, which is exactly the property review
mode's threshold-1 override exists to eliminate. If review mode is requested
where the Workflow tool is unavailable, either stop and tell the user review mode
needs a main-session run, or run inline and label the result explicitly as
advisory-and-unpinned -- never as a passed gate.

Whichever mode: the inline path applies exactly what the lane applies -- the
artifact's standards doc, the mechanical validator where one exists, the
user-authored standards, and the ancestor-convention check. Detection only: **no
file is edited in this phase.**

Mechanical validator (skill and claude-md lanes):

```
(cd "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}" && <venvPython> -m skills_kit_lib.audit <path> --json --config)
```

`--config` makes the validator honor the resolved config (drop disabled
mechanical rows, overlay thresholds). For claude-md it runs on every CLAUDE.md /
AGENTS.md: the default rules (`mechanical_defaults`) always apply, and the
contract rows apply only when a `claude_md:` block is present (otherwise N/A). If the validator is unavailable, mark the
Schema group JUDGMENT ("validator unavailable") and continue with judgment
criteria only -- never fail a file for that.

**Not on a skill reference subject.** The validator's subject is a SKILL.md or
a CLAUDE.md. When `audit_skill` runs on a `references/*.md`, the validator is
not invoked at all and no "validator unavailable" finding is emitted -- there
is no contract to validate. See skill-standards.md section 10.1.

User-authored standards (all lanes, when `standardsPaths` is non-empty): read
each standards file, apply ONLY criteria whose statement is quotable VERBATIM,
SKIP any criterion whose `enforcement` is `mechanical` (the validator owns those
under `--config`), and emit each violation with severity from the criterion's
declared severity (`fail` -> FAIL, `info` -> INFO, `judgment` -> JUDGMENT), the
message carrying the verbatim statement + criterion id + source path. Suppress
any finding whose criterion/rule id is in `disabledCriteria` (never an
architectural or integrity id).

Ancestor conventions (all lanes, when `ancestorClaudeMdPaths` is non-empty): read
each ancestor CLAUDE.md and flag a violation ONLY when the declared rule is
quotable VERBATIM from the ancestor -- no inferred or generic conventions. Emit
under the Hygiene group with the verbatim quote + ancestor source path.
**Exception awareness** (applies to the ancestor check AND to the built-in
non-ASCII / hardcoded-absolute-path convention FIX): when an ancestor EXPLICITLY
declares a scoped exception covering the specific instance -- right file scope
AND right content kind -- do NOT flag that instance under either check; demote it
to PASS/INFO and cite the verbatim exception quote + source path. The one
declared rule plus its exception governs both checks so they never contradict.
No inferred or stretched exceptions; when in doubt the check STILL fires.

Classify each finding into taxonomy + bucket.

### Step 2a -- The decline contract (MANDATORY, every detect lane)

**Every detect lane self-applies its artifact shape test when `kind` is absent,
and declines a non-matching file with `NOT-AUDITED` plus an IMPROVE routing
finding.** This generalizes the PD-1 contract to all four lanes.

The PD-1 three-branch logic is the pattern all lanes follow:

1. **The caller supplied an explicit `kind` that is NOT this lane's artifact**
   -> DECLINE. Verdict `NOT-AUDITED`. Emit the routing finding. No criteria run.
2. **The caller supplied `kind` equal to this lane's artifact** -> APPLY the
   criteria normally. The caller's classification is authoritative.
3. **`kind` is ABSENT** -> the lane SELF-APPLIES its artifact shape test against
   the file, and declines on a non-match exactly as in branch 1.

Branch 3 is the load-bearing one: a kind-less call (a review-mode invocation from
a code-review caller, a bare path from a user) must not be treated as an implicit
"yes, this is my artifact". Absence of a classification is not a classification.

Per-lane shape tests:

- `audit_skill` -- the file is named `SKILL.md`, OR it sits inside a
  `*/skills/*/references/` folder (a skill reference document). Those are the
  `skill` artifact's TWO subject shapes, and the lane applies a different
  criteria set to each (skill-standards.md sections 1-9 vs section 10). A
  `CLAUDE.md` or a standalone project doc is neither, and is declined.
  Accepted `kind` values: `skill` and `skill_reference`.
- `audit_claude_md` -- the file is named `CLAUDE.md` or `CLAUDE.local.md`, or is an
  `AGENTS.md` in a directory with no `CLAUDE.md` (precedence rule:
  `../standards/claude-md-standards.md` section 1.0; a shadowed AGENTS.md is not audited).
- `audit_project_doc` -- the file is a project-level document: NOT inside a
  `*/skills/*/references/` folder (that is a `skill_reference`, and it routes
  to `audit_skill`) and NOT a `CLAUDE.md` / `AGENTS.md` / `SKILL.md` (those are
  `other_claude_artifact`).
- `audit_references` -- no decline branch: the scanner's subject is the corpus,
  not a nominated file.

The routing finding:

- Bucket **IMPROVE**, severity INFO. It is a routing conclusion, not a finding
  against the file, and there is **no edit**.
- It names the correct lane (`/md-domain audit skill` -- which owns SKILL.md
  AND skill reference documents, `/md-domain audit claude-md`,
  `/md-domain audit project-doc`).
- It is **never suppressed**, in either mode. In review mode it skips the
  attributability filter entirely -- it is the record that nothing was read.
- Taxonomy id: the project-doc lane keeps its documented
  `A_misclassified_skill_ref`; the skill and claude-md lanes emit
  `taxonomy: "none"` (criteria ids `artifact_shape_not_skill_md` /
  `artifact_shape_not_claude_md`) -- deliberately unlettered, so the folded
  taxonomy tables stay byte-identical to their pre-fold sources. It is the
  one INFO finding whose bucket is not NONE.

The verdict rule:

- **`NOT-AUDITED` is checked FIRST and overrides everything else**, in BOTH
  modes. A verdict is a claim about criteria that were applied, and none were.
- `NOT-AUDITED` is **not a passing verdict** and is **never folded into the
  COMPLIANT / DIFF-CLEAN counts**. A caller gating on those must be able to tell
  "clean" from "nobody read it".
- The review reducer passes `NOT-AUDITED` through relabel UNTOUCHED and counts it
  APART from `diffClean`.

### Step 3 -- Render the review page

Every audit with findings renders them on ONE review page built from a fixed
template, so the page always looks the same and every finding carries a
recommended decision. Do not print the findings in chat; the chat gets only
the summary below and the page's link. With zero findings there is no page:
report the verdicts in chat.

1. **Write the review data** to
   `<project>/.local-data/plugins-kit/skills-kit/md-audit-review/<audit_id>/review.json`
   (project-ephemeral data; `<audit_id>` is the project name plus the date,
   for example `ozy-2026-12-17`):

   ```json
   {"audit_id": "...", "title": "...", "headline": "<N> of <M> files fail the markdown audit",
    "lede": "<what was audited, when; that nothing has been changed>",
    "files": {"<path>": {"lane": "CLAUDE.md|Skill|Project doc|References", "verdict": "<verdict>", "lines": 0, "tokens": 0}},
    "rows": [{"id": "1", "lane": "...", "file": "<path>", "line": 12, "kind": "Serious|Content fix|Size relocation|Improvement",
              "crit": "<criterion id>", "msg": "<the finding>", "fix": "<the exact proposed change>",
              "dest": ["<new or changed file>"], "target": {"lines": 160, "tokens": 2400}, "short": false,
              "default": "<decision>", "why": "<one-line reason for the default>"}]}
   ```

   Kinds: SERIOUS -> `Serious`; FIX -> `Size relocation` for a size
   relocation, else `Content fix`; IMPROVE and SPECIAL -> `Improvement`.
   SILENT findings are not rows. `short` is true only for a size relocation
   that cannot reach its target (a shortfall). `fix` holds the exact
   before/after text or relocation plan, never a summary of it: the page shows
   it without expanding anything. `why` is one line saying why the `default`
   is the right decision; the page shows it on the row. It is required on a
   Serious row and optional on the others.

2. **Give every row a `default`**, the decision you recommend:

   | Kind | Allowed decisions | Default |
   |---|---|---|
   | Serious | apply / handled / discuss | the decision you recommend, with its `why`: form an opinion; the user disagrees by changing the row |
   | Content fix | apply / skip / discuss | `apply` |
   | Size relocation | apply / propose / skip / discuss | `apply`; `skip` when `short` |
   | Improvement | apply / skip / discuss | the taxonomy's `default_remediation` read against the file content |

   In review mode, or when `fixMode` is `propose`, nothing is auto-applied
   whatever the default says; the defaults are what the user accepts with
   "do the defaults".

3. **Build the page** with
   `scripts/review_page.py build --data <review.json> --out <that directory>`.
   It refuses data where a row has no valid default, or a Serious row has no
   one-line `why` (exit 1, the row named):
   fix the data and run it again, never hand-edit the page.

4. **Show it.** When the session has a tool that creates an artifact from a
   file, create one from the built `index.html` and give its link. Otherwise
   give the absolute path of `index.html`.

5. **Chat summary**, after the link, in this order, no hedging: SERIOUS count
   with a one-line summary each and its recommended decision (never buried); FIX count PENDING (counted
   apart: `<S> not executable (shortfall)`; in review mode or `fixMode` =
   `propose`, `<N> proposed`); IMPROVE count. Omit a zero count. End with the
   question: "Do the defaults, or paste your decisions from the page?"

The per-file criteria rows (`[PASS|FAIL|INFO|JUDGMENT] <criterion>`) and the
compliance verdict (`<P> PASS / <F> FAIL / <I> INFO / <J> JUDGMENT-REQUIRED`,
`Verdict: COMPLIANT | NON-COMPLIANT | DIFF-CLEAN | NOT-AUDITED`) still decide
each file's verdict; the verdict goes in the page's `files` map.

### Step 4 -- Q&A GATE

The review page is the question. Ask nothing else per finding.

- **If `non_interactive` is FALSE (the default):** wait for the user's answer
  to the Step 3 question. "Do the defaults" (or an equivalent yes) takes every
  row's `default`. Pasted decisions from the page's "Copy decisions for
  Claude" button change only the rows they list; their notes are
  instructions for those rows. Either way, get the final decision per row with
  `scripts/review_page.py resolve --data <review.json> [--decisions -]` and
  act on that output, not on a reading of the page. A row decided `discuss`
  is discussed before Step 5 touches it; `handled` and `skip` leave it
  alone; `propose` puts it in the Step 6 summary as a proposal.
  **In review mode**, an applied decision covers only this change. Review-mode
  declines write NOTHING to the `md-audit-declined:` ledger -- that ledger is
  IMPROVE-scoped and per-file-permanent, whereas a review decline usually means
  "not in this change", and once the change lands the finding is in the next
  pre-image and stops being attributable anyway. Offer an explicit "never flag
  this again for this file" only if the user asks, and only then write the
  ledger. **Outside review mode**, an Improvement decided `skip` is recorded in
  the target's `md-audit-declined:` frontmatter so a re-audit does not re-pitch
  it.
  The page's size-relocation choices (apply all / skip all / propose only)
  replace the separate scale question: a shortfall is never applied under any
  choice, and choosing `propose` for every relocation runs Step 5 with
  `fixMode` = `propose` for them.
- **If `non_interactive` is TRUE:** still build the page, then take every
  row's default without asking (not when `fixMode` is `propose`), except a
  Serious row: with no user answer it is surfaced with its recommended
  decision and left open, never applied. List in the final summary every
  decision taken, so the user can see and reverse it. FIX findings need no decision (they apply by
  definition); SILENT findings are never surfaced. FAIL findings are still
  gated by the verdict; non-interactive changes only how the *decisions* are
  obtained, never the audit contract.

For the skill lane's wrong-skill-type category, this is where `classify.py` runs
to confirm the suggestion before any type change.

### Step 5 -- REMEDIATE (after-Q&A)

Assemble per-file remediation lists from the decided findings (FIX = apply;
IMPROVE/SPECIAL = per decision; SERIOUS = per the user's answer, never in
non-interactive mode; drop skips). Choose
mode by how many FILES carry remediation work.

**Propose-only (`fixMode` = `propose`).** The audit makes NO edit, in either mode
below: it reports each FIX finding, and each IMPROVE/SPECIAL item with an
apply decision, as a proposal -- file, line, criterion, and the concrete
instruction -- in Step 6, and stops. Enforcement differs by mode. TWO OR MORE
files: pass `fixMode: "propose"` in the Workflow `args`; the
`workflow/<artifact>-remediate.js` script then returns the items as proposals
and dispatches no agent. ONE file: no script runs, so this instruction is the
only guard -- do not call Edit, and report the proposals as above.

`fixMode` is a REQUIRED Workflow arg in both values. A remediate script called
without it, or with anything other than `apply` or `propose`, throws before it
dispatches a lane; it never assumes `apply`.

- **ONE file** -- apply inline with Edit (never when `fixMode` is `propose`).
  The inline path follows the same write rules as a lane: write only the target
  and the item's `destinations`; never Write over an existing file (Edit only;
  Write is for a destination that does not exist yet); move a block by writing it
  to the destination, reading the destination back, and only then replacing the
  block with its pointer; never apply a shortfall item; edit nothing an item does
  not name.
- **TWO OR MORE files** -- call the Workflow tool with the script
  `"${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/workflow/<artifact>-remediate.js"`
  (passed as in "Passing a lane script to the Workflow tool", Step 2)
  and `args = { fixMode, projectRoot, perFile:[{path, remediations:[{criterion, taxonomy, bucket, line, instruction, decision, destinations?, size_target?, shortfall?}]}] }`.
  Carry `destinations`, `size_target` and `shortfall` verbatim from the findings;
  `projectRoot` is required so a relative destination resolves. A lane writes
  only its target and its destinations. Lanes whose write sets (target plus
  destinations) intersect run in separate sequential waves, so one writer per
  file still holds. The script returns a `summary` with `missing` (a requested
  file whose lane returned nothing: report it, never drop it), `notExecuted`
  (shortfall items, never dispatched) and `waves`.

Remediation lanes do not classify -- they apply edits from the decided list.
Carry exact before/after text for a before/after FIX; a lane records "failed"
(not a guess) when the before-text no longer matches.

### Step 5a -- Measure the remediation (apply mode)

Both paths (the workflow and the inline one) run `scripts/check_content_loss.py`
around the edits. It measures what a lane's "applied" cannot: lost content,
undelivered moves, missing pointers and missed size targets. A lane's own report
is not a measurement. It does not run when `fixMode` is `propose`.

Before the FIRST edit, snapshot:

```
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/check_content_loss.py" \
  snapshot --root <projectRoot> --out <session scratchpad>/loss-snapshot.json \
  --move <source>=<destination>... --whole-file-move <source>=<destination>... \
  --target <path>=lines:<N>|tokens:<N>|chars:<N>... <every target and destination path>
```

Name every target and every destination, one `--move` per declared source and
destination pair, one `--target` per size FIX (the 0.8X number, in the unit the
limit uses), and one `--whole-file-move` per whole file the plan relocates. After
the last lane finishes, run `check --root <projectRoot> --snapshot <snapshot>
[--justify <justify file>]` with the same interpreter and script path.

A source with a `--target` is a size source, and every move out of it is part
of a size plan. `snapshot` refuses (exit 2, writing nothing) each such move
whose destination is outside the source's directory scope (claude-md-standards.md
R-3, project-doc-standards.md PD-7, skill-standards.md 3.1), naming the move,
the reason and the rule; the remediate workflows refuse an out-of-scope size
item the same way before they dispatch a lane. Never answer a refusal by
choosing another directory: fix the plan inside the scope, or state the
shortfall. A scoping relocation out of a file that also carries a size FIX runs
in its own snapshot, apply and check round, with no `--target` on that source,
before the size round.

Remediation is incomplete until `check` exits 0. Exit 0 is not proof that nothing
was lost. The check does not detect a change of unit order, or a change of meaning
that keeps every unit's exact text. Units are keyed by heading path and exact text,
so a heading rename, a unit moved under another heading in the same file, and a
split unit each need a justification (`corrected:`). Case is significant, and
fenced and indented code are compared exactly. The gate blocks on the errors it can
detect; for the rest, read the diff -- the re-audit checks the standards, not what was lost. For each error, restore the
lost content (or finish the move), then re-run `check`. An in-place edit is an
error too, until it is justified. A unit that was changed or removed on purpose is
justified in a justify file: one entry per unit id the check printed, with a reason
that is exactly one of `falsified: <why>`, `default: <why>`,
`corrected: <replacement text or post unit id>` (an in-place correction; the
replacement must be new in the source file), `duplicate-of <path>:<line>` (exact
unit equality within 3 lines) or `restated-at <path>:<line>: <why>` (a paraphrase
you attest lives there). The script verifies the last three mechanically; an
unverified reason is `justification_unverified`. A `restated-at` entry is an
attestation, not a measurement: the check lists it apart under `reports.attested`,
and Step 6 shows those entries for review. Read the unit before justifying it;
never justify a unit unread, and never justify the whole list to get a clean exit.
The snapshot and the justify file live in the session scratchpad, never in the
project.

### Size remediation target (0.8 of the limit)

When a remediation reduces a file, or a set of files that shares one total,
by relocating content because its size is over a limit X (lines, tokens or
characters: a threshold whose breach is a FAIL, such as `import_max_lines` or
`wrapper_max_lines`, or a harness limit such as Claude Code's total for the
instruction files it loads), the reduction brings the size to 0.8X or less.
Stopping just under X is an incomplete remediation: the next small
addition crosses X again, and the audit repeats to relocate a few lines.

- A size finding states the target number (0.8X), the current size, and a
  relocation plan: each block, its destination inside the source's directory
  scope, and its pointer. Size never changes the directory, and a full
  destination never selects another one. Content leaves
  the file by moving; it is removed only when falsified, duplicated (the
  surviving copy cited) or default, and content the standards keep inline is
  never removed to meet a target.
- When the relocations the audit can name do not reach 0.8X, the finding says so
  and gives the shortfall. A shortfall plan is reported, not applied: the remediate
  script returns it in `notExecuted` and dispatches no lane for it, and the finding
  stays open. It does not present a reduction that stops just under X as complete.
- Step 5a measures the outcome: a file that misses its target is incomplete even
  when it is below the FAIL threshold.
- Every size threshold breach is FAIL by default and routes to FIX; `size_violation: improve` makes it advisory with disposition IMPROVE, including R-3,
  PD-7 (agent-read documents only), skill-standards 3.1 and skill reference documents (skill-standards 10.2). Remediation targets 0.8X or less. CRP can
  guide placement, but cannot waive the threshold.
- A harness limit reaches the audit only through the request or the
  harness message that names it. Carry X and the files it totals into the
  findings, because a detect lane reads one file and cannot see a total.

### Step 6 -- Final summary

When `fixMode` is `propose`, nothing was edited: render each FIX finding and
each IMPROVE/SPECIAL item as a PROPOSAL (with its exact before/after text or
instruction) instead of "applied per file", and omit the re-run reminder and the
modified-file scope below -- no file changed, so a re-run reproduces the same
verdict. Otherwise:

Render: FIX applied per file, IMPROVE decisions (including inferred ones),
SERIOUS decisions taken and those still open, any failures. Report the MEASURED
numbers from the Step 5a check (pre and post sizes, each target met or missed;
a `target_missed` file is incomplete even below the threshold, and every
`restated-at` attestation listed for review), the script's
`summary.missing` (a lane that returned nothing), `notExecuted` (shortfall items,
still open) and every file marked `evidenceIncomplete` by detection: such a file
is never reported as a clean acceptance, whatever its verdict says. In
non-interactive mode this summary also lists every default taken and every
size relocation, with its destinations. Remind the user that
re-running the audit should now reproduce a clean (or reduced-FAIL) verdict --
detection and remediation are separate passes, so the re-run IS the verification
step. Scope the verification re-run to the files remediation actually MODIFIED;
results for untouched files stand, and re-auditing them wastes runs.

## Decision rules (verdict)

- **The file was DECLINED** (the shape test failed, so no criteria ran) ->
  `NOT-AUDITED`, in BOTH modes. Checked FIRST; overrides everything below.
- Any FAIL finding -> `NON-COMPLIANT`.
- Only PASS / INFO / JUDGMENT findings -> `COMPLIANT`.
- INFO findings are advisory improvements, not compliance failures, and do not
  escalate to FAIL on subsequent runs.
- **`COMPLIANT` is scoped to the document criteria that ran.** It asserts no
  FAIL among them -- not that the document is sufficient for review. No
  criterion assesses whether the subject's hazard surface is covered, so a
  thin-but-accurate file is COMPLIANT. When reporting a COMPLIANT verdict, say
  which it is: *no document-criteria failures; code-review coverage not
  assessed*. Same weaker-and-honest posture as `DIFF-CLEAN` below.
- **Review mode:** any *attributable* FAIL -> `NON-COMPLIANT`; otherwise
  `DIFF-CLEAN`. Non-attributable FAILs do not gate -- they predate the change --
  but a non-attributable SERIOUS is still reported above the verdict.

## Review mode

Normal mode audits a FILE. Review mode audits a CHANGE: same criteria, same
lanes, but findings the change did not cause are suppressed and nothing is
auto-applied. It exists to gate a submit / publish / handback, where a report
full of pre-existing findings would either bloat the change with unrelated
remediations or train the author to skim past the gate.

Three behavioral differences, and nothing else:

1. **Attributability filter.** Each finding is marked `attributable` by the lane;
   the caller drops the ones the change did not cause. **SERIOUS always survives
   regardless** -- a secret or a violated invariant is not the author's doing and
   is still the most important thing on the page.
2. **Nothing is auto-applied.** FIX is demoted to a proposal at the Q&A gate.
   Mutually exclusive with `fast`, which would mean "propose instead of applying,
   but do not ask" -- i.e. nothing. Reject the combination rather than guessing.
3. **Verdict is `DIFF-CLEAN`, not `COMPLIANT`.** A weaker and more honest claim:
   *this change introduced no failure*, not *this file is clean*. A DIFF-CLEAN
   file may still carry a surviving SERIOUS.

Attributability is model-judged, not mechanical; what that means for a re-run
is stated under "Attributability is judgment, not arithmetic" in the limits
list below.

Also: the fan-out threshold drops to 1 (always the Workflow path).

Review-reducer invariants (preserved verbatim): `NOT-AUDITED` passes through
relabel untouched and is counted apart from `diffClean`; the fan-out threshold is
1 under review; the attributable/SERIOUS keep-rule holds.

**Not available on `audit_references`.** If `--review` reaches that lane, say so
and stop -- see the references special case below.

### You materialize the pre-images; the workflow never does

skills-kit is VCS-agnostic and must stay that way -- do not teach a detect lane
about Perforce or git. Before calling the workflow, write each target's
pre-change content to a temp path and pass it as `preImagePath`:

- Perforce: `p4 print -q -o <tmp> //depot/path/FILE#have`
- git: `git show <base>:<path> > <tmp>`, base = `merge-base(HEAD, origin/main)`,
  with the diff spanning `base..worktree` so committed-but-unpushed work is
  INSIDE the change under review rather than part of its baseline.

Infer which from the local repo. Two cases that are easy to get wrong:

- **Adds have no pre-image.** Pass `preImagePath: null` and every finding is
  attributable, which is correct -- the whole file is new. `p4 diff` emits
  nothing for an add, so detect adds via `p4 opened` rather than concluding the
  diff is unavailable.
- **Moves need the source.** `p4 print //new/path#have` fails for a `move/add`;
  resolve the pre-image through the move source.

For a CHILD CLAUDE.md, also pass `parentPreImagePath` so cross-file duplication
the change introduced *in the parent* is not misattributed to the untouched child.

**If you cannot obtain a pre-image, do not silently fall back to a whole-file
audit.** Say the pre-image was unavailable and label the output as unfiltered, so
nobody mistakes a normal audit for a change-scoped gate.

Two limits worth stating rather than hiding:

- **Findings outside the audited file can escape.** Only the nominated file gets
  a pre-image; its members (`references/*.md`, scripts, a child CLAUDE.md) are
  read at their CURRENT state in both passes, so a change confined to one of them
  fires identically against the pre-image and reads as pre-existing.
- **Attributability is judgment, not arithmetic.** It rests on re-detection, so a
  pre-existing finding the pre-image check happens to miss can resurface as
  attributable. Generous structural matching mitigates this; nothing eliminates it.
  There is no line-range anchor tying a finding to the edited hunks, so the
  detected finding set is stable run-to-run but which of those findings are
  suppressed as pre-existing is not guaranteed to be. `suppressedFindings` (the
  filtered findings, carried next to the `suppressed` count in each per-file
  result) is the diagnostic surface for that -- read it before treating a
  re-run's different finding set as a lane defect.

## The density lens (`audit_claude_md` only)

Runs only when `--density` (or equivalent prose intent) is given; never otherwise.
Applies the DD-1..DD-4 criteria from `../standards/claude-md-standards.md`.
Advisory only -- every finding is JUDGMENT, disposition IMPROVE, never FAIL, so a
density-only run is always COMPLIANT. If the flag arrives on any other lane, say
it does not apply there and continue without it.

## The references-lane special case

`audit_references` preserves the folded references-audit behavior verbatim; only
its location moved. It differs from the three per-file lanes in five ways:

1. **Whole-corpus scanner, not a per-file auditor.** The subject is the corpus.
   Step 1 parses scope intent into `--scope skills|references|md|all` (comma-
   combinable, default `skills`) plus optional repeatable `--path PATH`, and step
   2 runs the scanner ONCE under the bootstrap interpreter (the scanner is
   stdlib-only; skills_kit_lib degrades gracefully without pyyaml):

   ```
   "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/references_audit.py" \
     --project-dir .claude/skills --user-dir $HOME/.claude/skills $ARGUMENTS
   ```

   `--sources project|all` picks which roots the scan REPORTS on; the default,
   `project`, scans only `--project-dir`. `--user-dir` and the installed plugins
   still feed the name pool, so a reference from a project file to a user-level
   or plugin skill resolves, but a broken reference inside a user-level or
   plugin skill is not reported. Pass `--sources all` to scan those roots as
   well, for an audit of the user's own skill tree. `--path` overrides both.

   Re-run with `--json` when remediation will follow, so the classify phase can
   consume structured findings. The scan itself is never fanned out.
2. **CLASSIFY, not DETECT.** Findings are grouped by containing file, then
   classified -- inline for one file, otherwise via
   `workflow/references-classify.js` with
   `args = { files:[{file, findings:[{severity,line,ref}]}], refs:{standardsDoc} }`.
   Same 2+ threshold, same `lane_models` route (family `classify`), no edits in the phase.
3. **AUTO / DISCUSS / SPECIAL lanes.** The lane retains the legacy lane names
   alongside the four-disposition model; they are the structural `remediations`
   lane keys, not per-finding dispositions: AUTO = the FIX categories applied in
   the REMEDIATE phase; DISCUSS = the SERIOUS (a `skill:` hard-dep invocation to a
   genuinely-gone skill with no surviving mechanism -- surfaced at the top, never
   auto-fixed) and IMPROVE categories, plus SILENT by default; SPECIAL = the `K`
   escape hatch.
4. **No `--review`, and no decline branch.** The lane does not implement review
   mode. `--review` on this lane is refused at the router;
   never pass it through and never let a whole-corpus scan be reported as a
   change-scoped gate. There is likewise no shape test to self-apply -- the
   scanner nominates its own subjects.
5. **No per-file COMPLIANT verdict.** The lane emits a scan summary plus the
   report contract; its gate is a merge gate (no ERRORs, i.e. broken hard
   dependencies, in a changelist submitted for merge; WARNINGs and INFOs are
   permissible but should be minimized).

Its findings go on the same review page as every other lane (Step 3): FIX as
`Content fix`, IMPROVE and SPECIAL as `Improvement`, each with the inferred
options in its `fix` text and your recommendation as its `default`. Do NOT
per-finding round-trip. Remediation fans out per file via
`workflow/references-remediate.js` (with the required `fixMode`, Step 5), and the scan is re-run afterwards to verify:
newly-surfaced findings are common (a backticked literal can reveal another
broken ref nearby that was previously masked).

## Unattended runs: the acceptance contract

When the lane runs INTERACTIVELY, you read each finding and judge it. When it
runs UNATTENDED -- dispatched to a job runner with nobody watching -- nothing
reads the output before it is recorded as an accepted result. A finding that
cites a criterion id that does not exist, or a line past the end of the audited
file, is then indistinguishable from a real one.

`scripts/check_project_doc_audit.py` is the acceptance check for that case. It
reads an `audit_project_doc` report as JSON on stdin and exits 0 only if every
finding is GROUNDED: the criterion id and taxonomy id appear in the standards
document, the bucket matches the one that document assigns to that taxonomy id,
and the line is inside the audited file.

```
check_project_doc_audit.py <subject-path> <repo-root> [--standards PATH]
```

It is stdlib-only, so it runs under whatever interpreter the runner has, and it
reads stdin rather than a file so it cannot pass on an artifact an earlier
attempt left behind. `--standards` points it at a configured standards document;
without it, the shipped `references/standards/project-doc-standards.md` is used.

**It checks grounding, not truth.** A grounded finding can still be wrong about
the document, and deciding that stays the reader's job. The floor it raises is
that a finding which cannot even cite correctly is rejected mechanically -- a
failure mode that is invisible in an unattended run, because nothing reads the
output before it is recorded. It is not the only such failure mode, and passing
this check is not evidence that an audit was good. Do not extend it into judging
finding QUALITY: an exit code that depends on a model's opinion is no longer
falsifiable, which is the property the check exists to preserve.

When an unattended run also applies remediation (`fixMode` = `apply`), grounding
is not the whole acceptance. The run is accepted only if, in addition,
`scripts/check_content_loss.py` (Step 5a) exits 0 on the remediated tree, and no
file whose detection reported `evidenceIncomplete` is recorded as a clean
acceptance. The first condition replaces the lane's own "applied" report with a
measurement; the second keeps a file whose evidence was cut short from reading as
compliant. Neither condition judges the quality of a finding.

The valid ids are parsed from the standards document at run time. Do not restate
them in a caller's own checker -- a frozen copy drifts silently, and the first
symptom is a CORRECT finding being rejected for citing an id the copy never
learned about.

### Batch-emitting unattended runs with emit_audit_jobs.py

`scripts/emit_audit_jobs.py` turns the acceptance contract above into an llm-kit
job file, one job per doc:

```
emit_audit_jobs.py <subject-dir> [--repo-root PATH] [--standards PATH]
    [--report-dir PATH] [--max-parallel N] [--limit N] [--out PATH|-]
```

There is no per-invocation model flag. Each job's models come from the
`audit_job` family of the `lane_models` slot (shipped default luna high, then
sonnet low; see "Lane models"). Every job carries `models: [ids]` in slot order
and `model_efforts: {id: effort}`; llm-kit >= 0.1.9 delivers each selected
entry's effort. Exit codes: 0 emitted; 2 subject is not a directory; 3 the
emitted document holds non-ASCII text; 4 a mixed admitted/non-admitted list, or
an evidence-pack list whose slot effort differs from the measured effort; 5
standards unavailable; 6 the `audit_job` slot cannot be resolved or imported; 7 a job carries
`model_efforts` and the `llm-kit` launcher on PATH (resolved to its plugin
root's `.claude-plugin/plugin.json`) is missing, unreadable, or below 0.11.0,
in which case nothing is written.

`subject_dir` is a directory, not a single file -- the script discovers every
`project_doc` under it (via `discover_project_doc.py`) and emits one job per
doc, each wired to `check_project_doc_audit.py` as its acceptance command.

Run the emitted file with llm-kit exactly as the script's own stderr line
prints it, `JOB_KIT_REPORT_DIR` included:

```
JOB_KIT_REPORT_DIR=<repo-root>/reports llm-kit jobs run <job-file>
```

`JOB_KIT_REPORT_DIR` is not optional. The contract script writes each accepted
report to `$JOB_KIT_REPORT_DIR/<job>.<run>.<attempt>.json`, defaulting to `.` --
the process's own working directory -- when the variable is unset, which
scatters report files wherever llm-kit happened to be invoked from.

Every emitted job sets `workspace.isolate: false`. llm-kit passes the attempt
workspace as the contract's cwd, so a `contract.directory` is dead once a
workspace resolves. Isolating into a worktree would also hand the audit a
committed snapshot instead of the working tree it exists to check -- the wrong
subject when the point is auditing uncommitted state.

The emitted job file is a machine-emitted artifact, not authored content, so it
belongs under `tmp/` and is not committed alongside this reference. Committing
it would trip md-domain's own project-doc standards criterion PD-10
(`machine_emitted_artifact_provenance`) against md-domain's own output.

The report shape each job must produce is not restated here -- see "Unattended
runs: the acceptance contract" above; `check_project_doc_audit.py` is its
single source of truth.

## Gotchas

- The mechanical validator is canonical for what it covers. Do not re-implement
  its checks in a lane; consume its JSON and present it under the Schema group.
  The cohesion judgment (CCP / CRP / ADP) is what the lane adds on top.
- Every over-threshold size is FAIL by default and makes the file NON-COMPLIANT; `size_violation: improve` makes it advisory with disposition IMPROVE.
  Route it to FIX and remediate to 0.8X or less by relocating content; do not
  downgrade it through CRP, an absent extraction candidate, or a declined
  improvement. A plan that cannot reach 0.8X states the shortfall and is not
  applied.
- Idempotency: criteria, taxonomy, and bucket assignments are fixed. The same
  input produces the same detected finding set and, in normal mode, the same
  verdict; do not re-rank or re-order findings session-to-session. The one
  model-judged step is review-mode suppression, per "Review mode" above.
- Detection and remediation are ALWAYS separate passes, even in workflow mode.
  The Q&A gate sits between them and a background workflow cannot ask the user
  anything. This split is what makes a re-run reproduce the same findings.
- Do not reclassify findings the taxonomy has already settled. A classify lane's
  job is the category match plus judgment on OPTIONS within a category, not
  second-guessing the taxonomy.
- Review the FIX instructions as a set before remediating. When many share one
  defect (for example every size item says "cut to N" with no destination), the
  guidance that produced them is wrong: correct the guidance and re-detect. Do
  not override the findings one at a time, because the next run reproduces the
  defect and the overrides record nothing.
- A lane's self-report ("applied") is not a measurement. Lanes have reported
  edits that missed their targets, and pointers to files that do not exist. The
  acceptance evidence is the Step 5a check and the re-audit verdict.

## Anti-patterns

- **Audit and remediate in the same pass.** It seems efficient -- one call, fewer
  round trips. It is wrong: conflating the phases invalidates idempotency, lets
  the agent silently mutate the subject before the user has decided the
  IMPROVE/SPECIAL cases, and prevents a re-run from reproducing the findings.
  Instead: run detection to completion, render the verdict, gate, then remediate,
  then re-run to verify.
- **Per-finding user round-trips.** Batch every IMPROVE + SPECIAL finding into
  one foreground round. The cost of being wrong is one revert; the cost of
  friction is the user abandoning the audit.
- **Reporting a declined file as a pass.** A `NOT-AUDITED` file folded into the
  clean count is a fake gate -- the same failure as passing `--review` through to
  the references lane.

## Cross-references

- Where a fact lives (the placement spine) -- `../cohesion-principles.md`.
- Audit vocabulary and the four-disposition bucket model --
  `../audit-framework.md` and `../audit-framework.yaml`.
- Configuring which rules run and their thresholds -- `../configuring-standards.md`.
- Authoring an additive standards file -- `../authoring-standards.md`.
- Producing a compliant artifact instead of judging one -- `generation-lane.md`.
