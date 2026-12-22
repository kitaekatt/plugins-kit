# Audit lane: parameters, lane models and fan-out bounds

## Parameters the lane reads from its artifact binding

Nothing in this procedure is artifact-specific except these, all supplied by the
lane record in the dispatch table:

- **standards doc** -- the criteria applied in the DETECT phase.
- **taxonomy** -- the finding-shape catalog for the artifact (rule ids and
  taxonomy ids: `C-*`, `R-*`,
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
by reserve preference, reset urgency and pace. Each shipped agent-only family (all but `audit_job`) names its
Claude seat first, but declaration order only breaks ties between paced entries:
on a subscription login a codex seat with a higher pace leads even without a
reserve. Each usable entry gets a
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
