"""gen_workflow_js.py -- canonical template for the md-domain remediate lanes.

The four md-domain audit lanes (audit_skill, audit_claude_md, audit_project_doc,
audit_references) ship a fan-out remediation workflow script each. The scripts
are ~90% identical: the
same args normalization, result schema shape, actionable filter, parallel
runner, and summary reducer -- they differ only in field names, the header
comment, and the lane prompt. That is a copy-paste-with-future-drift shape, so
the shared skeleton lives HERE as the canonical template, the per-lane
differences live here as fragment data, and a drift test
(tests/skills-kit/test_workflow_js_drift.py) asserts the shipped .js files are
byte-identical to the rendered template (the bootstrap_guard vendoring
pattern, applied to generated-not-copied files).

Edit flow: change the template or a fragment below, regenerate, commit both.

Usage:
    uv run python plugins/skills-kit/scripts/gen_workflow_js.py            # rewrite the .js files
    uv run python plugins/skills-kit/scripts/gen_workflow_js.py --check    # exit 1 on drift, write nothing

The detect/classify/generate scripts are NOT fully generated (their bodies
diverge more than the remediate trio), but their shared skeleton chunks (args
normalization; the detect totals reducer; the lane route) are enforced by
check_shared_chunks(). LANE_ROUTE_CHUNK is the one chunk this generator also
WRITES into those hand-written scripts: it sits between its own begin and end
marker lines, and a write run replaces that region, so the core-id list it
carries is re-derived from bootstrap_lib.model_declaration.CORE_IDS rather
than hand-copied. The same chunk carries the optional args.maxConcurrent bound
and laneParallel(), the worker pool every fan-out goes through; a bare parallel()
in a script is a defect (check_fanout_pool()). No workflow script carries a
`model: '...'` literal; the model and effort of every lane come from the caller's
args.laneModels (check_no_model_literals()).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SKILLS = PLUGIN_ROOT / "skills"
MD_DOMAIN = SKILLS / "md-domain"

EM = "\u2014"  # em-dash; the escape keeps this source file ASCII-only

# bootstrap_lib.model_declaration -- import posture REQUIRED (plugins/CLAUDE.md
# "Optional use of another plugin"): bootstrap is already a universal, declared
# dependency of every plugin (D2 of declaration-format-design.md), and
# skills-kit's own bootstrap.json already lists bootstrap_lib in
# shared_lib_imports (migration step 1). This generator runs as repo-maintainer
# tooling (`uv run python`), not under skills-kit's provisioned plugin venv, so
# it resolves the shared lib itself via a sys.path insert at this plugin's
# sibling "bootstrap" directory -- the same checkout-relative layout every
# in-repo test relies on (root pyproject.toml's pythonpath entry) -- rather than
# via the .pth link a provisioned venv would carry.
#
# Distinct messages for the two failure states import alone cannot tell apart
# (optional-plugin-dependencies.md): ABSENT (bootstrap_lib is not importable at
# all -- this checkout has no plugins/bootstrap, or it is not on sys.path) vs
# TOO OLD (bootstrap_lib imports, but predates model_declaration or its
# `CORE_IDS` symbol -- the frontier symbol this generator reads).
_BOOTSTRAP_ROOT = PLUGIN_ROOT.parent / "bootstrap"
if str(_BOOTSTRAP_ROOT) not in sys.path:
    sys.path.insert(0, str(_BOOTSTRAP_ROOT))

try:
    from bootstrap_lib import model_declaration
except ImportError as _exc:
    raise ImportError(
        "bootstrap_lib is not importable from "
        f"{_BOOTSTRAP_ROOT} -- bootstrap is a required dependency of every "
        "plugin (plugins/CLAUDE.md); run this generator from a plugins-kit "
        f"checkout with the bootstrap plugin present ({_exc})"
    ) from _exc

if not hasattr(model_declaration, "CORE_IDS"):
    raise ImportError(
        "bootstrap_lib.model_declaration has no CORE_IDS -- this "
        "checkout's bootstrap plugin predates the core-id set "
        "(requires bootstrap >= 0.129.0); update plugins-kit"
    )

# The ids Workflow agent() can run. The JS list in LANE_ROUTE_CHUNK is rendered
# from this tuple, so it is the producer's set, never a re-typed copy. Sorted so
# the rendered chunk is deterministic.
LANE_CORE_IDS = tuple(sorted(model_declaration.CORE_IDS))

# ---------------------------------------------------------------------------
# Lane route chunk: shared by every md-domain workflow script that dispatches an
# agent. It guards the REQUIRED args.laneModels = {run, dropped} (resolved by
# scripts/resolve_standards.py through skills_kit_lib.lane_models.lane_route),
# and defines laneAgent(key, prompt, opts), which tries the run entries in order
# and moves to the next when agent() throws or returns nothing. laneRoutes()
# is the {dropped, perFile: [{path, used, failed}]} record every script returns
# as `routes`. The chunk's first and last lines are the markers a write run
# splices between in the hand-written scripts.
# ---------------------------------------------------------------------------

LANE_ROUTE_BEGIN = "// lane-route: begin (shared chunk; the generator rewrites this region)"
LANE_ROUTE_END = "// lane-route: end"

LANE_ROUTE_TEMPLATE = """\
@BEGIN@
// laneModels is REQUIRED: this lane family's resolved route from
// scripts/resolve_standards.py (lane_models.<family>), threaded by the caller.
// run is the ordered list of {id, effort, route} entries, ranked by llm-kit
// describe() (a usable reset entry first); route is 'agent' (agent() runs a
// Claude core id) or 'codex' (the md-lane bridge runs a codex harness entry), and
// an entry with no route is an agent entry. dropped lists the declared entries
// that cannot run, each with its reason. An absent or malformed value throws
// before any agent is dispatched: reading "not passed" as "inherit the session
// model" is the default this argument exists to remove.
const LANE_CORE_IDS = [@CORE_IDS@]
const laneModels = input.laneModels
const laneRouteOf = (e) => (e.route === undefined ? 'agent' : e.route)
const isLaneEntry = (e) => !!e && typeof e === 'object' &&
  typeof e.id === 'string' && e.id.trim() !== '' &&
  typeof e.effort === 'string' && e.effort.trim() !== '' &&
  (laneRouteOf(e) === 'agent' || laneRouteOf(e) === 'codex')
if (!laneModels || typeof laneModels !== 'object' || !Array.isArray(laneModels.run) ||
    laneModels.run.length === 0 || !laneModels.run.every(isLaneEntry) || !Array.isArray(laneModels.dropped)) {
  throw new Error(`md-domain lane requires args.laneModels = {run: [{id, effort, route}, ...], dropped: [...]} with a non-empty run list and route "agent" or "codex", got ${JSON.stringify(laneModels) ?? 'nothing'}. Pass this lane family's lane_models entry from scripts/resolve_standards.py; an absent route is never read as "inherit the session model".`)
}
const laneUnrunnable = laneModels.run.filter((e) => laneRouteOf(e) === 'agent' && !LANE_CORE_IDS.includes(e.id))
if (laneUnrunnable.length > 0) {
  throw new Error(`md-domain lane: args.laneModels.run names ${laneUnrunnable.map((e) => JSON.stringify(e.id)).join(', ')} on the agent route, which agent() cannot run (runnable ids: ${LANE_CORE_IDS.join(', ')}). The resolver gives a codex entry the codex route and moves any other id to laneModels.dropped; a run list that still carries one was not produced by it.`)
}
const laneEntryText = (e) => String(e.id) + ' (' + String(e.effort) + ')'
if (laneModels.dropped.length > 0) {
  log('md-domain lanes: dropped ' + laneModels.dropped.map(laneEntryText).join(', ') +
    ' -- see routes.dropped for each reason; running ' + laneModels.run.map(laneEntryText).join(', '))
}

// codexMaxConcurrent is OPTIONAL: a positive integer bounding the codex lanes in
// flight at once across this script (default LANE_CODEX_DEFAULT_CAP). A lane whose
// next entry is codex while the cap is full moves to its following entry at once;
// it does not wait. Any other value throws before any agent is dispatched.
const LANE_CODEX_DEFAULT_CAP = 4
const laneCodexArg = input.codexMaxConcurrent
if (laneCodexArg !== undefined && !(typeof laneCodexArg === 'number' && Number.isInteger(laneCodexArg) && laneCodexArg >= 1)) {
  throw new Error(`md-domain lane: args.codexMaxConcurrent must be a positive integer (the most codex lanes in flight at once) or absent, got ${JSON.stringify(laneCodexArg)}. Omit it for the default of ${LANE_CODEX_DEFAULT_CAP}.`)
}
const laneCodexCap = laneCodexArg === undefined ? LANE_CODEX_DEFAULT_CAP : laneCodexArg
let laneCodexInFlight = 0

// The md-lane bridge. A Workflow script has no shell, so a codex entry runs
// through the skills-kit:md-lane-bridge executor (a Bash-only haiku subagent at
// low effort) running scripts/run_lane.py once. The lane payload travels in a
// here-document; laneDigest over its exact text goes with it, and run_lane.py
// refuses a payload that arrives changed. The helper validates codex's answer
// against the lane schema and prints it with laneDigest(laneCanonical(result));
// the executor returns that line, and a result whose digest does not match was
// not returned verbatim and fails the entry. Both functions mirror
// skills_kit_lib/lane_bridge.py (digest, canonical) exactly.
const LANE_BRIDGE_AGENT = 'skills-kit:md-lane-bridge'
const LANE_BRIDGE_MODEL = 'haiku'
const LANE_BRIDGE_EFFORT = 'low'
const LANE_BRIDGE_EOF = 'MD_LANE_BRIDGE_INPUT'
const laneCanonical = (v) => {
  if (Array.isArray(v)) return '[' + v.map(laneCanonical).join(',') + ']'
  if (v !== null && typeof v === 'object') {
    return '{' + Object.keys(v).sort().map((k) => JSON.stringify(k) + ':' + laneCanonical(v[k])).join(',') + '}'
  }
  return JSON.stringify(v)
}
const laneDigest = (s) => {
  let h = 0x811c9dc5
  let n = 0
  for (const ch of s) {
    h = Math.imul(h ^ ch.codePointAt(0), 0x01000193) >>> 0
    n++
  }
  return 'fnv1a32:' + n + ':' + h.toString(16).padStart(8, '0')
}
function laneBridgeCommand(payloadText) {
  return '"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" ' +
    '"${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/scripts/run_lane.py" ' +
    '--input-digest ' + laneDigest(payloadText) + " <<'" + LANE_BRIDGE_EOF + "'\\n" +
    payloadText + '\\n' + LANE_BRIDGE_EOF
}
function laneBridgeSchema(resultSchema) {
  return {
    type: 'object',
    additionalProperties: false,
    properties: {
      exit_code: { type: 'integer' },
      status: {
        type: 'object',
        additionalProperties: false,
        properties: {
          ok: { type: 'boolean' },
          error: { type: 'string' },
          exit: { type: 'integer' },
          entry: { type: ['object', 'null'] },
          access: { type: 'string' },
          endpoint: { type: 'string' },
          served_model: { type: 'string' },
          argv: { type: 'array', items: { type: 'string' } },
          controls: { type: 'array', items: { type: 'string' } },
          digest: { type: 'string' },
          result: resultSchema,
        },
        required: ['ok'],
      },
    },
    required: ['exit_code', 'status'],
  }
}
// Run one lane on a codex entry; resolve to the helper's status, or throw the
// reason the entry failed.
async function laneBridge(e, prompt, opts, access) {
  if (!opts.schema) throw new Error('the codex route needs the lane result schema; this dispatch passed none')
  const payload = { v: 1, entry: { id: e.id, effort: e.effort }, access, prompt, schema: opts.schema }
  if (typeof input.projectRoot === 'string' && input.projectRoot !== '') payload.cwd = input.projectRoot
  const text = JSON.stringify(payload)
  const bridgeOpts = { agentType: LANE_BRIDGE_AGENT, model: LANE_BRIDGE_MODEL, effort: LANE_BRIDGE_EFFORT, schema: laneBridgeSchema(opts.schema) }
  if (opts.label !== undefined) bridgeOpts.label = opts.label
  if (opts.phase !== undefined) bridgeOpts.phase = opts.phase
  const r = await agent('Run this md-domain codex lane through the md-lane bridge.\\nCOMMAND:\\n' + laneBridgeCommand(text) + '\\n', bridgeOpts)
  if (r === null || r === undefined) throw new Error('md-lane bridge returned nothing')
  const st = r.status
  if (!st || st.ok !== true) {
    throw new Error('codex lane failed (exit ' + String(r.exit_code) + '): ' + String((st && st.error) || 'no status'))
  }
  if (!st.entry || st.entry.id !== e.id) {
    throw new Error('md-lane bridge ran ' + JSON.stringify(st.entry) + ', not ' + e.id)
  }
  if (st.result === undefined || laneDigest(laneCanonical(st.result)) !== st.digest) {
    throw new Error('md-lane bridge result digest mismatch: the executor did not return the helper result verbatim')
  }
  return st
}

const laneRoutePerFile = []
// Dispatch one lane through the run list. Entries are tried in order; the next
// one runs when agent() or the bridge throws or returns nothing, and when a codex
// entry meets a full codex cap. opts.access is 'write' for a lane that edits
// files (generate's compose and apply steps, apply-mode remediate) and is read-only
// otherwise; it reaches only the codex sandbox. A lane whose every entry failed
// returns null, as a single agent() call that died does, and each failure stays
// on its route record.
async function laneAgent(key, prompt, opts) {
  const { access, ...agentOpts } = opts || {}
  const laneAccess = access === 'write' ? 'write' : 'read-only'
  const failed = []
  for (const e of laneModels.run) {
    if (laneRouteOf(e) === 'codex') {
      if (laneCodexInFlight >= laneCodexCap) {
        failed.push({ id: e.id, effort: e.effort, reason: 'codex lane cap reached: ' + laneCodexCap + ' codex lane(s) already in flight (args.codexMaxConcurrent)' })
        continue
      }
      laneCodexInFlight++
      let st = null
      try {
        st = await laneBridge(e, prompt, agentOpts, laneAccess)
      } catch (err) {
        failed.push({ id: e.id, effort: e.effort, reason: String((err && err.message) || err) })
        continue
      } finally {
        laneCodexInFlight--
      }
      laneRoutePerFile.push({
        path: key,
        used: { id: e.id, effort: e.effort, route: 'codex', access: laneAccess, endpoint: st.endpoint, servedModel: st.served_model, controls: st.controls || [] },
        failed,
      })
      return st.result
    }
    let r = null
    try {
      r = await agent(prompt, { ...agentOpts, model: e.id, effort: e.effort })
    } catch (err) {
      failed.push({ id: e.id, effort: e.effort, reason: String((err && err.message) || err) })
      continue
    }
    if (r !== null && r !== undefined) {
      laneRoutePerFile.push({ path: key, used: { id: e.id, effort: e.effort }, failed })
      return r
    }
    failed.push({ id: e.id, effort: e.effort, reason: 'agent() returned nothing' })
  }
  laneRoutePerFile.push({ path: key, used: null, failed })
  log('md-domain lane route exhausted for ' + key + ': ' +
    failed.map((f) => laneEntryText(f) + ': ' + f.reason).join('; '))
  return null
}
const laneRoutes = () => ({ dropped: laneModels.dropped, perFile: laneRoutePerFile })

// maxConcurrent is OPTIONAL: a positive integer bounding the agents in flight in
// each fan-out. Absent leaves the fan-out unbounded apart from the runtime cap.
// Any other value (0, negative, fractional, string, null) throws before any agent
// is dispatched, because a bound that is silently ignored is a bound that was
// never applied.
const laneMaxConcurrent = input.maxConcurrent
const laneBounded = laneMaxConcurrent !== undefined
if (laneBounded && !(typeof laneMaxConcurrent === 'number' && Number.isInteger(laneMaxConcurrent) && laneMaxConcurrent >= 1)) {
  throw new Error(`md-domain lane: args.maxConcurrent must be a positive integer (the most agents in flight per fan-out) or absent, got ${JSON.stringify(laneMaxConcurrent)}. Pass a whole number of 1 or more, or omit it for an unbounded fan-out.`)
}
if (laneBounded) {
  log('md-domain lanes: at most ' + laneMaxConcurrent + ' agent(s) in flight per fan-out (args.maxConcurrent)')
}
// Every fan-out in a lane script goes through laneParallel, never a bare
// parallel(). Unset, or no more items than the bound: parallel() itself, so the
// call behaves as it always has. Bounded: a worker pool of laneMaxConcurrent
// workers, each taking the next item the moment it finishes its last, so a free
// slot never waits on the slowest of a fixed batch. Results keep input order. An
// item that throws resolves to null, as it does under parallel(), and never stops
// the other workers.
async function laneParallel(thunks) {
  if (!laneBounded || thunks.length <= laneMaxConcurrent) return parallel(thunks)
  const results = new Array(thunks.length).fill(null)
  let next = 0
  const worker = async () => {
    while (next < thunks.length) {
      const i = next++
      try { results[i] = await thunks[i]() } catch (_) { results[i] = null }
    }
  }
  await parallel(Array.from({ length: laneMaxConcurrent }, () => worker))
  return results
}
@END@
"""

LANE_ROUTE_CHUNK = (
    LANE_ROUTE_TEMPLATE
    .replace("@BEGIN@", LANE_ROUTE_BEGIN)
    .replace("@END@", LANE_ROUTE_END)
    .replace("@CORE_IDS@", ", ".join(f"'{i}'" for i in LANE_CORE_IDS))
)

# ---------------------------------------------------------------------------
# Canonical remediate.js template. Tokens (@...@) are filled per lane.
# ---------------------------------------------------------------------------

REMEDIATE_TEMPLATE = """\
@HEADER@
export const meta = {
  name: '@META_NAME@',
  description: '@META_DESC@',
  phases: [{ title: 'Remediate', detail: '@PHASE_DETAIL@' }],
}

const FILE_RESULT_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    @KEY@: { type: 'string' },
    applied: { type: 'integer' },
    skipped: { type: 'integer' },
    failed: { type: 'integer' },
    actions: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          @ACTION_FIELD@: { type: 'string' },
          status: { type: 'string', enum: ['applied', 'skipped', 'failed'] },
          note: { type: 'string' },
        },
        required: ['@ACTION_FIELD@', 'status', 'note'],
      },
    },
  },
  required: ['@KEY@', 'applied', 'skipped', 'failed', 'actions'],
}

let input = args
if (typeof input === 'string') {
  try { input = JSON.parse(input) } catch (_) { input = null }
}
if (!input || !Array.isArray(input.perFile) || input.perFile.length === 0) {
  throw new Error('remediate.js requires args.perFile = [{@ERR_SHAPE@}]')
}

// fixMode is REQUIRED. It is the resolved `audit.fix_mode` from
// scripts/resolve_standards.py, threaded by the caller. An absent or unknown
// value throws before anything else runs: reading "not passed" as "apply" would
// edit files for a consumer whose config says propose.
if (input.fixMode !== 'apply' && input.fixMode !== 'propose') {
  throw new Error(`remediate.js requires args.fixMode = "apply" | "propose", got ${JSON.stringify(input.fixMode) ?? 'nothing'}. Pass audit.fix_mode from scripts/resolve_standards.py; an absent fixMode is never read as "apply".`)
}

@LANE_ROUTE_CHUNK@
// Drop files whose every @ITEM_NOUN@ is a skip @EM@ nothing to do, no lane needed.
const actionable = input.perFile.filter(
  (f) => Array.isArray(f.@ITEMS@) && f.@ITEMS@.some((@IV@) => @IV@.decision !== 'skip')
)

// Propose-only guard. args.fixMode comes from resolve_standards.py's
// `audit.fix_mode`. When it is "propose" the lane makes NO edit and dispatches NO
// agent: it returns the actionable items as proposals. This return sits before
// the first agent() call; the dispatch below is unreachable on this path.
if (input.fixMode === 'propose') {
  const proposed = actionable.map((f) => ({
    @KEY@: f.@KEY@,
    applied: 0,
    skipped: 0,
    failed: 0,
    actions: [],
    proposed: f.@ITEMS@.filter((@IV@) => @IV@.decision !== 'skip'),
  }))
  const proposedCount = proposed.reduce((n, f) => n + f.proposed.length, 0)
  log(`Propose-only (audit.fix_mode = propose) -- no edits made; ${proposedCount} @ITEM_NOUN@(s) across ${proposed.length} @LOG_NOUN@ reported as proposals`)
  return { perFile: proposed, summary: { applied: 0, skipped: 0, failed: 0, proposed: proposedCount }, fixMode: 'propose', routes: laneRoutes() }
}

@LANE_PROMPT_FN@

phase('Remediate')
// The model and effort come from args.laneModels through laneAgent (the lane
// route above); nothing is inherited from the session and nothing is pinned here.
const results = await laneParallel(actionable.map((f) => () =>
  laneAgent(f.@KEY@, lanePrompt(f), {
    label: `fix:${f.@KEY@.split(/[\\\\/]/)@LABEL_TAIL@}`,
    phase: 'Remediate',
    schema: FILE_RESULT_SCHEMA,
    // Apply mode edits files; a codex entry gets a workspace-write sandbox.
    access: 'write',
  }).then((r) => (r ? { ...r, @KEY@: f.@KEY@ } : null))
))

const summary = results.filter(Boolean).reduce(
  (acc, r) => {
    acc.applied += r.applied
    acc.skipped += r.skipped
    acc.failed += r.failed
    return acc
  },
  { applied: 0, skipped: 0, failed: 0 }
)
log(`Remediation across ${results.filter(Boolean).length} @LOG_NOUN@ @EM@ applied ${summary.applied}, skipped ${summary.skipped}, failed ${summary.failed}`)

return { perFile: results.filter(Boolean), summary, routes: laneRoutes() }
"""

# ---------------------------------------------------------------------------
# Per-lane fragments (the data side of the template).
# ---------------------------------------------------------------------------

CLAUDE_MD_HEADER = f"""\
// md-domain audit_claude_md lane {EM} REMEDIATE workflow (after-Q&A phase).
//
// Fan-out remediation, one lane per file, applying the decisions the main loop
// gathered during the Q&A gate (interactive) or inferred (non-interactive /
// "fast" intent). Runs AFTER detection + the user decision step {EM} never folded
// into detection (the `audit_then_self_remediate` anti-pattern keeps the two
// phases apart so re-running the audit reproduces the same findings).
//
// One lane per FILE (not per finding) so two lanes never edit the same file
// concurrently; within a lane, remediations are applied in order. No worktree
// isolation: lanes touch disjoint files, so they cannot conflict.
//
// Invoked by the md-domain SKILL.md (audit_claude_md lane) only when there is remediation work
// spanning 2+ files (the multi-file threshold that equalizes Workflow-tool
// overhead). Single-file remediation runs inline in the main loop.
//
// args = {{
//   perFile: [ {{
//     path: string,
//     role: string,
//     remediations: [ {{
//       criterion: string, taxonomy: string, bucket: "FIX"|"SERIOUS"|"IMPROVE"|"SILENT"|"SPECIAL",
//       line: integer|null,
//       instruction: string,          // the concrete edit to make
//       decision: "apply"|"skip"|string  // user/inferred decision; free-text = a
//                                          // refined instruction to apply instead
//     }} ]
//   }} ],
//   fixMode: "apply"|"propose",  // REQUIRED: audit.fix_mode from
//                                // scripts/resolve_standards.py; absent throws
//   laneModels: {{ run: [{{id, effort}}], dropped: [{{id, effort, reason}}] }}
//                               // REQUIRED: lane_models.remediate from
//                               // scripts/resolve_standards.py; absent throws
//   maxConcurrent: integer|undefined
//                               // OPTIONAL: a positive integer bounding the agents in
//                               // flight in each fan-out (a worker pool: a free slot
//                               // takes the next item at once); absent leaves it
//                               // unbounded apart from the runtime cap; any other
//                               // value throws before any agent runs
// }}
"""

CLAUDE_MD_LANE_PROMPT = """\
function lanePrompt(f) {
  return `You are ONE lane of a CLAUDE.md remediation pass. Apply the decided edits to exactly one file. Make ONLY the edits listed; do not audit, re-scan, or fix anything not listed here.

Target: ${f.path}
Role:   ${f.role}

Remediations (apply in order):
${f.remediations.map((r, i) => `${i + 1}. [${r.bucket} / taxonomy ${r.taxonomy} / ${r.criterion}${r.line != null ? ` @ line ${r.line}` : ''}]
   instruction: ${r.instruction}
   decision: ${r.decision}`).join('\\n')}

Rules:
- decision "apply"  -> make the edit exactly as the instruction describes.
- decision "skip"   -> do nothing for that item; record status "skipped".
- any other decision text -> treat it as a refined instruction and apply THAT instead of the original.
- Use the Read tool to load the file first, then Edit to make precise changes. Preserve surrounding formatting.
- If an edit cannot be applied safely (anchor not found, ambiguous), record status "failed" with a short note rather than guessing.

Return a summary: counts of applied/skipped/failed and a per-item action list.`
}"""

SKILL_AUDIT_HEADER = f"""\
// md-domain audit_skill lane {EM} REMEDIATE workflow (after-Q&A phase).
//
// Fan-out remediation, one lane per SKILL.md, applying the decisions the main
// loop gathered during the Q&A gate (interactive) or inferred (non-interactive).
// Runs AFTER detection + the user decision step {EM} never folded into detection
// (the `audit_then_self_remediate` anti-pattern keeps the two phases apart so
// re-running the audit reproduces the same findings).
//
// One lane per FILE (not per finding) so two lanes never edit the same file
// concurrently; within a lane, remediations are applied in order. No worktree
// isolation: lanes touch disjoint files, so they cannot conflict. Note: some
// remediations also touch the skill's co-located CLAUDE.md (taxonomy I) or a
// references/*.md (taxonomy H) {EM} those still live under the skill's own
// directory, so disjoint-skill lanes remain conflict-free.
//
// Invoked by the md-domain SKILL.md (audit_skill lane) only when there is remediation work
// spanning 2+ files (the multi-file threshold that equalizes Workflow-tool
// overhead). Single-file remediation runs inline in the main loop.
//
// args = {{
//   perFile: [ {{
//     path: string,
//     remediations: [ {{
//       criterion: string, taxonomy: string, bucket: "FIX"|"SERIOUS"|"IMPROVE"|"SILENT"|"SPECIAL",
//       line: integer|null,
//       instruction: string,          // the concrete edit to make
//       decision: "apply"|"skip"|string  // user/inferred decision; free-text = a
//                                          // refined instruction to apply instead
//     }} ]
//   }} ],
//   fixMode: "apply"|"propose",  // REQUIRED: audit.fix_mode from
//                                // scripts/resolve_standards.py; absent throws
//   laneModels: {{ run: [{{id, effort}}], dropped: [{{id, effort, reason}}] }}
//                               // REQUIRED: lane_models.remediate from
//                               // scripts/resolve_standards.py; absent throws
//   maxConcurrent: integer|undefined
//                               // OPTIONAL: a positive integer bounding the agents in
//                               // flight in each fan-out (a worker pool: a free slot
//                               // takes the next item at once); absent leaves it
//                               // unbounded apart from the runtime cap; any other
//                               // value throws before any agent runs
// }}
"""

SKILL_AUDIT_LANE_PROMPT = """\
function lanePrompt(f) {
  return `You are ONE lane of a SKILL.md remediation pass. Apply the decided edits for exactly one skill. Make ONLY the edits listed; do not audit, re-scan, or fix anything not listed here.

Target SKILL.md: ${f.path}

Remediations (apply in order):
${f.remediations.map((r, i) => `${i + 1}. [${r.bucket} / taxonomy ${r.taxonomy} / ${r.criterion}${r.line != null ? ` @ line ${r.line}` : ''}]
   instruction: ${r.instruction}
   decision: ${r.decision}`).join('\\n')}

Rules:
- decision "apply"  -> make the edit exactly as the instruction describes.
- decision "skip"   -> do nothing for that item; record status "skipped".
- any other decision text -> treat it as a refined instruction and apply THAT instead of the original.
- Most edits touch the SKILL.md itself. Two taxonomies edit a sibling instead: taxonomy I (decision-provenance) MOVES the Dec-N lines from the SKILL.md into the skill's co-located CLAUDE.md (create it if absent), leaving only the resulting rule in SKILL.md; taxonomy H (ADP back-reference) edits the cited references/*.md to remove the back-citation. The instruction names the exact target file and lines.
- Use the Read tool to load the target file first, then Edit to make precise changes. Preserve surrounding formatting.
- If an edit cannot be applied safely (anchor not found, ambiguous), record status "failed" with a short note rather than guessing.

Return a summary: counts of applied/skipped/failed and a per-item action list.`
}"""

REFERENCES_HEADER = f"""\
// md-domain audit_references lane {EM} REMEDIATE workflow (after-Q&A phase).
//
// Fan-out remediation, one lane per file, applying the decided reference fixes
// the main loop gathered during the Q&A gate (interactive IMPROVE/SPECIAL) or the
// FIX bucket (auto-applied, no decision needed). Runs AFTER classification + the
// user decision step {EM} never folded into classification (detection and
// remediation stay separate so re-running the scan reproduces the same findings).
//
// One lane per FILE (not per finding) so two lanes never edit the same file
// concurrently; within a lane, edits are applied in order. No worktree isolation:
// lanes touch disjoint files, so they cannot conflict.
//
// Invoked by the md-domain SKILL.md (audit_references lane) only when remediation work spans 2+
// files (the multi-file threshold that equalizes Workflow-tool overhead). A
// single file's edits are applied inline in the main loop.
//
// args = {{
//   perFile: [ {{
//     file: string,
//     edits: [ {{
//       category: string, bucket: "FIX"|"SERIOUS"|"IMPROVE"|"SILENT"|"SPECIAL",
//       line: integer|null,
//       before: string,                // exact current text (before/after FIX)
//       after: string,                 // replacement text (before/after FIX)
//       instruction: string,           // human-readable edit description (instruction-type FIX / IMPROVE / SPECIAL)
//       decision: "apply"|"skip"|string  // user/inferred decision; free-text = refined instruction
//     }} ]
//   }} ],
//   fixMode: "apply"|"propose",  // REQUIRED: audit.fix_mode from
//                                // scripts/resolve_standards.py; absent throws
//   laneModels: {{ run: [{{id, effort}}], dropped: [{{id, effort, reason}}] }}
//                               // REQUIRED: lane_models.remediate from
//                               // scripts/resolve_standards.py; absent throws
//   maxConcurrent: integer|undefined
//                               // OPTIONAL: a positive integer bounding the agents in
//                               // flight in each fan-out (a worker pool: a free slot
//                               // takes the next item at once); absent leaves it
//                               // unbounded apart from the runtime cap; any other
//                               // value throws before any agent runs
// }}
"""

REFERENCES_LANE_PROMPT = """\
function lanePrompt(f) {
  return `You are ONE lane of a references remediation pass. Apply the decided reference fixes to exactly one file. Make ONLY the edits listed; do not re-scan or fix anything not listed here.

Target file: ${f.file}

Edits (apply in order):
${f.edits.map((e, i) => `${i + 1}. [${e.bucket} / category ${e.category}${e.line != null ? ` @ line ${e.line}` : ''}]
   ${e.before ? `before: ${JSON.stringify(e.before)}\\n   after:  ${JSON.stringify(e.after)}` : `instruction: ${e.instruction}`}
   decision: ${e.decision}`).join('\\n')}

Rules:
- decision "apply" + before/after present -> replace the exact before-text with the after-text at the cited line.
- decision "apply" + instruction only -> perform the described edit (e.g. wrap a command in a fenced code block, add a per-file allow-stale frontmatter entry, delete a section).
- decision "skip" -> do nothing for that item; record status "skipped".
- any other decision text -> treat it as a refined instruction and apply THAT instead.
- Use the Read tool to load the file first, then Edit to make precise changes. Preserve surrounding formatting.
- If the before-text no longer matches (the file changed) or the edit is ambiguous, record status "failed" with a short note rather than guessing.

Return a summary: counts of applied/skipped/failed and a per-item action list.`
}"""

PROJECT_DOC_HEADER = f"""\
// md-domain audit_project_doc lane {EM} REMEDIATE workflow (after-Q&A phase).
//
// Fan-out remediation, one lane per project document, applying the decisions the
// main loop gathered during the Q&A gate (interactive) or inferred
// (non-interactive / "fast" intent). Runs AFTER detection + the user decision
// step {EM} never folded into detection (the `audit_then_self_remediate`
// anti-pattern keeps the two phases apart so re-running the audit reproduces the
// same findings).
//
// One lane per FILE (not per finding) so two lanes never edit the same file
// concurrently; within a lane, remediations are applied in order. No worktree
// isolation: lanes touch disjoint files, so they cannot conflict. Some
// remediations are structural MOVES (graduate-to-skill B, fold-into-CLAUDE.md C,
// move-into-skill D) {EM} the lane applies the move it is instructed to make;
// authoring a brand-new skill beyond a simple move is handed to the md-domain
// author_skill lane by the main loop, not performed blind in a lane.
//
// Invoked by the md-domain SKILL.md (audit_project_doc lane) only when there is remediation work
// spanning 2+ files (the multi-file threshold that equalizes Workflow-tool
// overhead). Single-file remediation runs inline in the main loop.
//
// args = {{
//   perFile: [ {{
//     path: string,
//     remediations: [ {{
//       criterion: string, taxonomy: string, bucket: "FIX"|"SERIOUS"|"IMPROVE"|"SILENT"|"SPECIAL",
//       line: integer|null,
//       instruction: string,          // the concrete edit/move to make
//       decision: "apply"|"skip"|string  // user/inferred decision; free-text = a
//                                          // refined instruction to apply instead
//     }} ]
//   }} ],
//   fixMode: "apply"|"propose",  // REQUIRED: audit.fix_mode from
//                                // scripts/resolve_standards.py; absent throws
//   laneModels: {{ run: [{{id, effort}}], dropped: [{{id, effort, reason}}] }}
//                               // REQUIRED: lane_models.remediate from
//                               // scripts/resolve_standards.py; absent throws
//   maxConcurrent: integer|undefined
//                               // OPTIONAL: a positive integer bounding the agents in
//                               // flight in each fan-out (a worker pool: a free slot
//                               // takes the next item at once); absent leaves it
//                               // unbounded apart from the runtime cap; any other
//                               // value throws before any agent runs
// }}
"""

PROJECT_DOC_LANE_PROMPT = """\
function lanePrompt(f) {
  return `You are ONE lane of a project-document remediation pass. Apply the decided edits to exactly one file. Make ONLY the edits listed; do not audit, re-scan, or fix anything not listed here.

Target: ${f.path}

Remediations (apply in order):
${f.remediations.map((r, i) => `${i + 1}. [${r.bucket} / taxonomy ${r.taxonomy} / ${r.criterion}${r.line != null ? ` @ line ${r.line}` : ''}]
   instruction: ${r.instruction}
   decision: ${r.decision}`).join('\\n')}

Rules:
- decision "apply"  -> make the edit exactly as the instruction describes.
- decision "skip"   -> do nothing for that item; record status "skipped".
- any other decision text -> treat it as a refined instruction and apply THAT instead of the original.
- Some remediations are structural moves: fold-into-CLAUDE.md (C) appends the content to the named CLAUDE.md and deletes the standalone doc; move-into-skill (D) moves the file into the named skill's references/ folder; collapse-duplication (I) replaces duplicated prose with a pointer to the owning skill. The instruction names the exact destination. Graduate-to-skill (B) beyond a simple file move is NOT done here -- if the instruction asks for new-skill authoring, record status "skipped" with a note that it is routed to the md-domain author_skill lane.
- Use the Read tool to load the file (and any destination file) first, then Edit to make precise changes. Preserve surrounding formatting.
- If an edit cannot be applied safely (anchor not found, ambiguous, destination missing), record status "failed" with a short note rather than guessing.

Return a summary: counts of applied/skipped/failed and a per-item action list.`
}"""

# Keyed by LANE ID (the md-domain dispatch-table ids), not by the dissolved
# member-skill names. "FILE" names the generated script inside md-domain/workflow/.
REMEDIATE_FRAGMENTS = {
    "audit_claude_md": {
        "FILE": "claude-md-remediate.js",
        "HEADER": CLAUDE_MD_HEADER,
        "META_NAME": "md-domain-claude-md-remediate",
        "META_DESC": "Fan-out CLAUDE.md remediation: apply the decided edits, one lane per file (after-Q&A phase)",
        "PHASE_DETAIL": "one lane per file",
        "KEY": "path",
        "ACTION_FIELD": "criterion",
        "ERR_SHAPE": "path, role, remediations",
        "ITEM_NOUN": "remediation",
        "ITEMS": "remediations",
        "IV": "r",
        "LANE_PROMPT_FN": CLAUDE_MD_LANE_PROMPT,
        "LABEL_TAIL": ".pop()",
        "LOG_NOUN": "files",
    },
    "audit_skill": {
        "FILE": "skill-remediate.js",
        "HEADER": SKILL_AUDIT_HEADER,
        "META_NAME": "md-domain-skill-remediate",
        "META_DESC": "Fan-out SKILL.md remediation: apply the decided edits, one lane per file (after-Q&A phase)",
        "PHASE_DETAIL": "one lane per SKILL.md",
        "KEY": "path",
        "ACTION_FIELD": "criterion",
        "ERR_SHAPE": "path, remediations",
        "ITEM_NOUN": "remediation",
        "ITEMS": "remediations",
        "IV": "r",
        "LANE_PROMPT_FN": SKILL_AUDIT_LANE_PROMPT,
        "LABEL_TAIL": ".slice(-2).join('/')",
        "LOG_NOUN": "skills",
    },
    "audit_references": {
        "FILE": "references-remediate.js",
        "HEADER": REFERENCES_HEADER,
        "META_NAME": "md-domain-references-remediate",
        "META_DESC": "Fan-out reference-fix remediation: apply the decided edits, one lane per file (after-Q&A phase)",
        "PHASE_DETAIL": "one lane per file",
        "KEY": "file",
        "ACTION_FIELD": "category",
        "ERR_SHAPE": "file, edits",
        "ITEM_NOUN": "edit",
        "ITEMS": "edits",
        "IV": "e",
        "LANE_PROMPT_FN": REFERENCES_LANE_PROMPT,
        "LABEL_TAIL": ".pop()",
        "LOG_NOUN": "files",
    },
    "audit_project_doc": {
        "FILE": "project-doc-remediate.js",
        "HEADER": PROJECT_DOC_HEADER,
        "META_NAME": "md-domain-project-doc-remediate",
        "META_DESC": "Fan-out project-document remediation: apply the decided edits/moves, one lane per file (after-Q&A phase)",
        "PHASE_DETAIL": "one lane per project document",
        "KEY": "path",
        "ACTION_FIELD": "criterion",
        "ERR_SHAPE": "path, remediations",
        "ITEM_NOUN": "remediation",
        "ITEMS": "remediations",
        "IV": "r",
        "LANE_PROMPT_FN": PROJECT_DOC_LANE_PROMPT,
        "LABEL_TAIL": ".pop()",
        "LOG_NOUN": "docs",
    },
}


def render_remediate(lane: str) -> str:
    frags = REMEDIATE_FRAGMENTS[lane]
    out = REMEDIATE_TEMPLATE
    out = out.replace("@EM@", EM)
    out = out.replace("@LANE_ROUTE_CHUNK@", LANE_ROUTE_CHUNK)
    out = out.replace("@HEADER@", frags["HEADER"])
    for token in ("META_NAME", "META_DESC", "PHASE_DETAIL", "KEY", "ACTION_FIELD",
                  "ERR_SHAPE", "ITEM_NOUN", "ITEMS", "IV", "LANE_PROMPT_FN",
                  "LABEL_TAIL", "LOG_NOUN"):
        out = out.replace(f"@{token}@", frags[token])
    return out


def remediate_targets() -> dict[str, Path]:
    return {
        lane: MD_DOMAIN / "workflow" / frags["FILE"]
        for lane, frags in REMEDIATE_FRAGMENTS.items()
    }


# ---------------------------------------------------------------------------
# Shared skeleton chunks for the detect/classify scripts (not fully generated;
# the chunks below must appear verbatim, so the copy-paste skeleton cannot
# drift silently).
# ---------------------------------------------------------------------------

ARGS_NORM_CHUNK = """\
let input = args
if (typeof input === 'string') {
  try { input = JSON.parse(input) } catch (_) { input = null }
}
if (!input || !Array.isArray(input.files) || input.files.length === 0) {
"""

DETECT_MECHANICAL_CHUNK = """\
function mechanicalPreamble(f) {
  const scan = f.mechanicalScan
  if (!scan || typeof scan !== 'object') {
    return `Mechanical scan: absent for this file. Do not infer mechanical coverage.`
  }
  const phrases = input.mechanicalCheckPhrases && typeof input.mechanicalCheckPhrases === 'object'
    ? input.mechanicalCheckPhrases
    : {}
  const checks = Array.isArray(scan.checks_run) ? scan.checks_run : []
  const findings = Array.isArray(scan.findings) ? scan.findings : []
  const diagnostics = Array.isArray(scan.diagnostics) ? scan.diagnostics : []
  const coverage = checks.length > 0
    ? checks.map((id) => `${id} (${phrases[id] || id})`).join(', ')
    : 'none (no mechanical coverage for this file)'
  const findingLines = findings.length > 0
    ? findings.map((row) => `- ${scan.file || f.path}:${row.line ?? '?'} [${row.check || '?'}] ${row.detail || ''}`).join('\\n')
    : 'none for the checks listed above'
  const diagnosticLines = diagnostics.length > 0
    ? `\\nDiagnostics (failed checks are uncovered):\\n${diagnostics.map((row) => `- ${row}`).join('\\n')}`
    : ''
  return `Mechanical scan (added lines only):
- File: ${scan.file || f.path}
  Checks run: ${coverage}
  Findings: ${findingLines}${diagnosticLines}

The checks listed above already ran. Do not repeat any listed check for this file. A listed hit is a located observation, not a verdict: judge it against this lane's governing standards and return it through the lane's normal finding schema only when a rule forbids it; stay silent otherwise. Never invent a hit for a covered file/check pair that the scan did not list. An omitted or uncovered check, an unrecognized result, or a diagnostic remains this lane's responsibility; inspect it normally. This scan answers only its mechanical questions. It does not audit the file, does not satisfy this lane, and does not change a NOT-AUDITED verdict.`
}
"""

# The detect lanes' required-input guard: an absent disabledCriteria throws
# rather than reading as "nothing disabled". Shared verbatim by all four detect
# lanes so the guard and its message cannot drift apart.
DETECT_DISABLED_CRITERIA_CHUNK = """\
// disabledCriteria is REQUIRED: the resolved `disabled` list from
// scripts/resolve_standards.py, threaded by the caller. An empty array means
// "resolved, nothing disabled". An absent or malformed value throws before any
// agent is dispatched: reading "not passed" as "nothing disabled" would apply
// criteria the consumer's config switched off.
if (!Array.isArray(input.disabledCriteria) || !input.disabledCriteria.every((d) => typeof d === 'string')) {
  throw new Error(`md-domain detect lane requires args.disabledCriteria = string[] (an empty array when nothing is disabled), got ${JSON.stringify(input.disabledCriteria) ?? 'nothing'}. Pass "disabled" from scripts/resolve_standards.py; an absent list is never read as "nothing disabled".`)
}
"""

# The detect lanes require the resolved size policy so prompts and the
# mechanical validator apply the same fail/improve choice.
DETECT_SIZE_VIOLATION_CHUNK = (
    "// sizeViolation comes from the resolved audit.size_violation setting. The\n"
    "// shipped default is `fail`; retain that default for direct lane callers.\n"
    "const sizeViolation = input.sizeViolation === undefined ? 'fail' : input.sizeViolation\n"
    "if (sizeViolation !== 'fail' && sizeViolation !== 'improve') {\n"
    "  throw new Error(`md-domain detect lane requires args.sizeViolation = fail | improve, got ${JSON.stringify(sizeViolation)}.`)\n"
    "}\n"
)

# The size remediation target (references/lanes/audit-lane.md, "Size
# remediation target"): a cut goes to 0.8 of each breached limit, and the
# finding states the number. The detect prompts state the numbers so the lane
# model computes none.
DETECT_SIZE_CUT_CHUNK = """\
// sizeCutClause states the cut target for each breached size limit as a
// number: 0.8 of the limit (audit-lane.md, "Size remediation target"). lines
// and tokens are the measured counts, or null when not precomputed; then each
// limit gets a conditional target.
function sizeCutClause(maxLines, maxTokens, lines, tokens) {
  const lineCut = `cut to at most ${Math.floor(maxLines * 4 / 5)} lines`
  const tokenCut = `cut to at most ~${Math.floor(maxTokens * 4 / 5)} tokens`
  const tail = 'State the target and the current size in the finding.'
  if (typeof lines !== 'number' || typeof tokens !== 'number') {
    return `Target: over ${maxLines} lines -> ${lineCut}; over ~${maxTokens} tokens -> ${tokenCut}. ${tail}`
  }
  const parts = []
  if (lines > maxLines) parts.push(`${lines} lines is over ${maxLines}: ${lineCut}`)
  if (tokens > maxTokens) parts.push(`~${tokens} tokens is over ~${maxTokens}: ${tokenCut}`)
  return parts.length === 0 ? '' : `Target for each breached limit: ${parts.join('; ')}. ${tail}`
}
"""

# Only one totals-reducer chunk is shipped: DETECT_REVIEW_TOTALS_CHUNK below,
# shared verbatim by the three lanes that implement `--review` (audit_claude_md,
# audit_skill, audit_project_doc). A prior non-review variant, DETECT_TOTALS_CHUNK,
# was defined here but rendered and pinned nowhere -- every SHARED_CHUNK_TARGETS
# entry already used the review variant, review mode's reducer subsumes the
# non-review shape (it degrades to the same tallies when `review` is false), and
# it was removed as dead code rather than kept "for later use with a non-review
# lane". audit_references is the sole remaining non-review lane and its classify
# script carries only ARGS_NORM_CHUNK -- it has no detect totals reducer to pin.
DETECT_REVIEW_TOTALS_CHUNK = """\
const raw = perFile.filter(Boolean)

// Review mode owns the filter and the relabel -- NOT the lanes. Lanes emit every
// finding plus `attributable`; the reducer decides what survives and what the
// verdict is called. Keeping this out of the lane is what lets one lane prompt
// serve both modes.
//
// SERIOUS ALWAYS SURVIVES, attributable or not. A secret, or an invariant the
// docs claim is protected but isn't, is not the author's doing and is still the
// most important thing on the page. Filtering it because "the diff didn't cause
// it" would turn review mode into a way to walk past exactly the findings that
// most need a human.
const isKept = (fnd) => !review || fnd.attributable !== false || fnd.bucket === 'SERIOUS'

const results = raw.map((r) => {
  if (!review) return r
  // A DECLINED file is never relabelled. When a lane judges the file outside its
  // criteria's scope it never applied them, so neither verdict vocabulary is
  // available -- and the routing finding explaining the decline must survive
  // regardless of attributability, since it is the only record that nothing was
  // read. Relabelling this DIFF-CLEAN is the fake gate: a caller reads "audited,
  // no failure" where the truth is "declined, not my department".
  if (r.verdict === 'NOT-AUDITED') return { ...r, suppressed: 0, suppressedFindings: [] }
  const kept = r.findings.filter(isKept)
  // suppressedFindings carries the actual dropped findings (not just their
  // count) as the diagnostic surface for an unstable suppression -- review
  // mode's attributability filter is an LLM re-judgment against the
  // pre-image, not a mechanical diff, so a different pre-existing finding can
  // surface on each re-run of an unchanged file. The count stays alongside it
  // for compatibility with existing readers.
  const suppressedFindings = r.findings.filter((f) => !isKept(f))
  const suppressed = suppressedFindings.length
  // The lane's verdict is computed over ALL findings, so it cannot stand once we
  // filter. DIFF-CLEAN says "the change under review introduced no failure" --
  // deliberately NOT the same claim as COMPLIANT, which would assert the whole
  // file is clean. A DIFF-CLEAN file may still carry a surviving SERIOUS.
  const attributableFail = kept.some((f) => f.severity === 'FAIL' && f.attributable !== false)
  return { ...r, findings: kept, suppressed, suppressedFindings, verdict: attributableFail ? 'NON-COMPLIANT' : 'DIFF-CLEAN' }
})

const totals = results.reduce((acc, r) => {
  for (const fnd of r.findings) {
    if (fnd.bucket === 'FIX') acc.fix++
    else if (fnd.bucket === 'SERIOUS') acc.serious++
    else if (fnd.bucket === 'IMPROVE') acc.improve++
    else if (fnd.bucket === 'SILENT') acc.silent++
    else if (fnd.bucket === 'SPECIAL') acc.special++
    // Guard on attributability, not just severity. Non-attributable SERIOUS
    // findings survive isKept by design, and a SERIOUS can carry FAIL.
    // Counting those here would print "N attributable FAIL" next to a
    // DIFF-CLEAN verdict that correctly ignored them.
    if (fnd.severity === 'FAIL' && fnd.attributable !== false) acc.fail++
  }
  acc.suppressed += r.suppressed || 0
  if (r.verdict === 'NON-COMPLIANT') acc.nonCompliant++
  if (r.verdict === 'DIFF-CLEAN') acc.diffClean++
  // Counted separately and never folded into diffClean -- a declined file is
  // neither a pass nor a failure, and a gate must be able to tell it apart.
  if (r.verdict === 'NOT-AUDITED') acc.notAudited++
  return acc
}, { fix: 0, serious: 0, improve: 0, silent: 0, special: 0, fail: 0, nonCompliant: 0, diffClean: 0, notAudited: 0, suppressed: 0 })
"""

WORKFLOW_DIR = MD_DOMAIN / "workflow"

SHARED_CHUNK_TARGETS = {
    WORKFLOW_DIR / "claude-md-detect.js": [ARGS_NORM_CHUNK, DETECT_DISABLED_CRITERIA_CHUNK, DETECT_SIZE_VIOLATION_CHUNK, DETECT_SIZE_CUT_CHUNK, LANE_ROUTE_CHUNK, DETECT_MECHANICAL_CHUNK, DETECT_REVIEW_TOTALS_CHUNK],
    WORKFLOW_DIR / "skill-detect.js": [ARGS_NORM_CHUNK, DETECT_DISABLED_CRITERIA_CHUNK, DETECT_SIZE_VIOLATION_CHUNK, DETECT_SIZE_CUT_CHUNK, LANE_ROUTE_CHUNK, DETECT_MECHANICAL_CHUNK, DETECT_REVIEW_TOTALS_CHUNK],
    WORKFLOW_DIR / "project-doc-detect.js": [ARGS_NORM_CHUNK, DETECT_DISABLED_CRITERIA_CHUNK, DETECT_SIZE_VIOLATION_CHUNK, DETECT_SIZE_CUT_CHUNK, LANE_ROUTE_CHUNK, DETECT_MECHANICAL_CHUNK, DETECT_REVIEW_TOTALS_CHUNK],
    WORKFLOW_DIR / "coverage-detect.js": [DETECT_DISABLED_CRITERIA_CHUNK, LANE_ROUTE_CHUNK],
    WORKFLOW_DIR / "references-classify.js": [ARGS_NORM_CHUNK, LANE_ROUTE_CHUNK],
    WORKFLOW_DIR / "claude-md-generate.js": [LANE_ROUTE_CHUNK],
}

# A `model: '<id>'` literal anywhere in a workflow script is a pinned model: the
# lane would run that id whatever the consumer's lane_models slot says. Every
# dispatch goes through laneAgent, which takes the model from args.laneModels.
_MODEL_LITERAL_RE = re.compile(r"model:\s*'")


def check_no_model_literals() -> list[str]:
    """Every md-domain workflow script is free of a `model: '...'` literal."""
    problems: list[str] = []
    for path in sorted(WORKFLOW_DIR.glob("*.js")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            problems.append(f"{path}: unreadable ({e})")
            continue
        for n, line in enumerate(text.splitlines(), start=1):
            if _MODEL_LITERAL_RE.search(line):
                problems.append(
                    f"{path}:{n}: pinned model literal ({line.strip()}); dispatch "
                    "through laneAgent so args.laneModels decides the model"
                )
    return problems


# A bare fan-out primitive in a lane script bypasses args.maxConcurrent: the
# bound would silently not apply to that call. The only sanctioned call sites
# are inside LANE_ROUTE_CHUNK (laneParallel itself); every script body routes
# through laneParallel. A lowercase-p `parallel(` or `pipeline(` not preceded by
# an identifier character or a dot, or a Promise combinator, is a bare fan-out.
_BARE_FANOUT_RE = re.compile(
    r"(?<![A-Za-z0-9_$.])(?:parallel|pipeline)\s*\(|\bPromise\s*\.\s*(?:all|allSettled|race|any)\s*\("
)
_POOL_CALL_RE = re.compile(r"(?<![A-Za-z0-9_$.])laneParallel\s*\(")


def _blank_comments_and_chunk(text: str) -> str:
    """Return text with the lane-route region and whole-line comments blanked,
    keeping every line number stable."""
    text = _LANE_ROUTE_REGION_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    out: list[str] = []
    in_block = False
    for line in text.splitlines():
        stripped = line.lstrip()
        if in_block:
            if "*/" in line:
                in_block = False
            out.append("")
        elif stripped.startswith("//"):
            out.append("")
        elif stripped.startswith("/*"):
            in_block = "*/" not in line
            out.append("")
        else:
            out.append(line)
    return "\n".join(out)


def bare_fanout_problems(path: Path) -> list[str]:
    """Problems for one workflow script: a bare parallel()/pipeline()/Promise
    combinator outside the lane-route chunk, or no laneParallel call at all."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        return [f"{path}: unreadable ({e})"]
    body = _blank_comments_and_chunk(text)
    problems = [
        f"{path}:{n}: bare fan-out ({line.strip()}); route it through laneParallel "
        "so args.maxConcurrent bounds it"
        for n, line in enumerate(body.splitlines(), start=1)
        if _BARE_FANOUT_RE.search(line)
    ]
    if not _POOL_CALL_RE.search(body):
        problems.append(f"{path}: no fan-out routed through laneParallel")
    return problems


def check_fanout_pool() -> list[str]:
    """Every md-domain workflow script routes its fan-out through laneParallel."""
    problems: list[str] = []
    for path in sorted(WORKFLOW_DIR.glob("*.js")):
        problems.extend(bare_fanout_problems(path))
    return problems


def check_shared_chunks() -> list[str]:
    """Return drift messages for the hand-written scripts' shared-skeleton
    chunks, plus any pinned model literal and any bare fan-out in a workflow
    script."""
    problems: list[str] = []
    for path, chunks in SHARED_CHUNK_TARGETS.items():
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            problems.append(f"{path}: unreadable ({e})")
            continue
        for chunk in chunks:
            if chunk not in text:
                first_line = chunk.splitlines()[0]
                problems.append(
                    f"{path}: shared skeleton chunk starting '{first_line}' "
                    "not found verbatim"
                )
    problems.extend(check_no_model_literals())
    problems.extend(check_fanout_pool())
    return problems


_LANE_ROUTE_REGION_RE = re.compile(
    "^" + re.escape(LANE_ROUTE_BEGIN) + r"\n.*?^" + re.escape(LANE_ROUTE_END) + r"\n",
    re.MULTILINE | re.DOTALL,
)


def splice_lane_route(text: str) -> str:
    """Replace the one lane-route region in a hand-written script with the
    current LANE_ROUTE_CHUNK. A script with no region, or more than one, is a
    defect the caller must fix by hand: there is no safe place to guess."""
    matches = _LANE_ROUTE_REGION_RE.findall(text)
    if len(matches) != 1:
        raise ValueError(
            f"expected exactly one lane-route region, found {len(matches)}"
        )
    return _LANE_ROUTE_REGION_RE.sub(lambda _m: LANE_ROUTE_CHUNK, text)


def lane_route_targets() -> list[Path]:
    return [p for p, chunks in SHARED_CHUNK_TARGETS.items() if LANE_ROUTE_CHUNK in chunks]


def check_remediate() -> list[str]:
    problems: list[str] = []
    for lane, path in remediate_targets().items():
        rendered = render_remediate(lane)
        try:
            on_disk = path.read_text(encoding="utf-8")
        except OSError as e:
            problems.append(f"{path}: unreadable ({e})")
            continue
        if on_disk != rendered:
            problems.append(
                f"{path}: drifted from the canonical template "
                "(edit gen_workflow_js.py and regenerate, or revert the .js edit)"
            )
    return problems


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    if check_only:
        problems = check_remediate() + check_shared_chunks()
        for p in problems:
            print(p, file=sys.stderr)
        print(f"workflow-js drift check: {len(problems)} problem(s)")
        return 1 if problems else 0

    # newline="\n" forces LF regardless of platform -- without it, Python's
    # text-mode write translates \n to \r\n on Windows, leaving the generated
    # .js files perpetually "modified" (CRLF) against the LF-committed blobs.
    for lane, path in remediate_targets().items():
        path.write_text(render_remediate(lane), encoding="utf-8", newline="\n")
        print(f"wrote {path}")
    problems: list[str] = []
    for path in lane_route_targets():
        text = path.read_text(encoding="utf-8")
        try:
            spliced = splice_lane_route(text)
        except ValueError as e:
            problems.append(f"{path}: {e}")
            continue
        if spliced != text:
            path.write_text(spliced, encoding="utf-8", newline="\n")
            print(f"wrote lane route into {path}")
    problems.extend(check_shared_chunks())
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
