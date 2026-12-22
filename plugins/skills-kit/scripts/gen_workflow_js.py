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

Two checks guard size remediation. check_remediate_write_rules() fails when a
shipped remediate lane prompt lacks a REMEDIATE_*_CLAUSE (write set, Edit never
Write on an existing file, no unlisted edit). check_detect_size_phrasing() fails
when a detect script phrases a size target as a cut, or a size-carrying detect
script defines a DETECT_RULE_CONSTANTS rule its prompt never interpolates.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SKILLS = PLUGIN_ROOT / "skills"
MD_DOMAIN = SKILLS / "md-domain"

EM = "--"  # ASCII dash; tracked files are ASCII-only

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
// destinations is OPTIONAL per @ITEM_NOUN@: the project-relative paths the @ITEM_NOUN@
// writes besides its target (a move destination, a new file, a sibling it
// edits). A lane writes its target and these paths and nothing else. Any value
// other than an array of non-empty strings throws before any agent is
// dispatched: a write the scheduler cannot see is a write two lanes can race on.
for (const f of input.perFile) {
  for (const @IV@ of (Array.isArray(f.@ITEMS@) ? f.@ITEMS@ : [])) {
    if (@IV@.destinations !== undefined && !(Array.isArray(@IV@.destinations) &&
        @IV@.destinations.every((d) => typeof d === 'string' && d.trim() !== ''))) {
      throw new Error(`remediate.js: ${f.@KEY@}: @ITEM_NOUN@ destinations must be an array of non-empty project-relative paths or absent, got ${JSON.stringify(@IV@.destinations)}.`)
    }
  }
}

// Paths are compared after normalization: separators, '.', '..', repeated
// slashes, a relative path resolved against args.projectRoot when given, and
// case folded (two spellings of one file on a case-insensitive disk must not
// land in one wave; folding can only add a wave, never merge two writers).
const projectRoot = typeof input.projectRoot === 'string' && input.projectRoot !== '' ? input.projectRoot : null
function normPath(p) {
  let s = String(p).replace(/\\\\/g, '/')
  const absolute = /^([A-Za-z]:)?\\//.test(s)
  if (!absolute && projectRoot) s = projectRoot.replace(/\\\\/g, '/') + '/' + s
  const drive = /^[A-Za-z]:/.test(s) ? s.slice(0, 2) : ''
  const rest = drive ? s.slice(2) : s
  const out = []
  for (const part of rest.split('/')) {
    if (part === '' || part === '.') continue
    if (part === '..') { if (out.length > 0 && out[out.length - 1] !== '..') out.pop(); else if (!rest.startsWith('/')) out.push('..') }
    else out.push(part)
  }
  return (drive + (rest.startsWith('/') ? '/' : '') + out.join('/')).toLowerCase()
}

// Size @ITEMS@ keep every destination in the source's directory scope
// (claude-md-standards.md R-3, project-doc-standards.md PD-7, skill-standards.md
// 3.1). A size remedy chooses only the form -- inline, or a document the source
// references inside its scope -- never the directory; moving content to another
// directory is only a scoping finding's remedy. A Workflow script has no
// filesystem, so this guard applies the lexical part of the rule: the
// destination sits in the scope directory or below it, is no CLAUDE.md-family
// file, and is not under a directory whose @SCOPE_OWNER@ this run names.
// scripts/check_content_loss.py snapshot, which both remediation paths run
// before the first edit, applies the full rule (any subdirectory holding its
// own CLAUDE.md). An out-of-scope size @ITEM_NOUN@ throws before any agent is
// dispatched, in both fix modes, naming every offender.
const SIZE_TAXONOMIES = new Set(['F_hygiene_threshold', 'J_size_signal', 'J_hygiene_threshold'])
const SIZE_CRITERIA = new Set(['crp_size_signal', 'R-3', 'PD-7'])
const CLAUDE_NAMES = new Set(['claude.md', 'claude.local.md', 'agents.md'])
const SCOPE_OWNER_NAMES = new Set([@SCOPE_OWNER_NAMES@])
const isSizeItem = (x) => x.size_target !== undefined || x.shortfall !== undefined ||
  SIZE_TAXONOMIES.has(x.taxonomy) || SIZE_CRITERIA.has(x.criterion)
const dirOf = (p) => { const i = p.lastIndexOf('/'); return i < 0 ? '' : p.slice(0, i) }
const baseOf = (p) => p.slice(p.lastIndexOf('/') + 1)
const isAbs = (p) => /^([A-Za-z]:)?[\\\\/]/.test(String(p))
const inDir = (d, scope) => d === scope || (scope === '' ? !(d === '..' || d.startsWith('../')) : d.startsWith(scope + '/'))
@SCOPE_DIR_FN@
const ownerDirs = input.perFile
  .map((f) => normPath(f.@KEY@))
  .filter((p) => SCOPE_OWNER_NAMES.has(baseOf(p)))
  .map(dirOf)
function sizeScopeViolation(target, dest) {
  if (!projectRoot && isAbs(target) !== isAbs(dest)) return 'cannot be compared with the target without args.projectRoot'
  const scope = scopeDirOf(target)
  const d = normPath(dest)
  if (CLAUDE_NAMES.has(baseOf(d))) return `it is a ${baseOf(String(dest).replace(/\\\\/g, '/'))} file, another directory's guidance and never a size destination`
  if (!inDir(dirOf(d), scope)) return `it is outside the source's directory scope (${scope === '' ? 'the project root' : scope + '/'})`
  const owner = ownerDirs.find((o) => o !== scope && inDir(o, scope) && inDir(dirOf(d), o))
  if (owner !== undefined) return `${owner}/ holds its own @SCOPE_OWNER@, so it is in that directory's scope`
  return null
}
const scopeRefusals = []
for (const f of input.perFile) {
  (Array.isArray(f.@ITEMS@) ? f.@ITEMS@ : []).forEach((@IV@, n) => {
    if (@IV@.decision === 'skip' || !isSizeItem(@IV@) || !Array.isArray(@IV@.destinations)) return
    for (const dest of @IV@.destinations) {
      const why = sizeScopeViolation(f.@KEY@, dest)
      if (why) scopeRefusals.push(`- ${f.@KEY@} @ITEM_NOUN@ ${n + 1} (${@IV@.@ACTION_FIELD@ ?? '?'} / ${@IV@.taxonomy ?? '?'}, line ${@IV@.line ?? '?'}): destination ${dest}: ${why}`)
    }
  })
}
if (scopeRefusals.length > 0) {
  throw new Error(`remediate.js: size @ITEM_NOUN@(s) out of directory scope; nothing dispatched:\\n${scopeRefusals.join('\\n')}\\nRule: a size remedy changes only the form (inline, or a document the source references inside its own directory scope) and never the directory. Moving content to another directory is only the remedy of a scoping finding with a cited cause (cohesion-principles.md), never part of a size plan; a destination over its own limit is its own finding, or the plan states a shortfall (claude-md-standards.md R-3, project-doc-standards.md PD-7, skill-standards.md 3.1).`)
}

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

// A shortfall @ITEM_NOUN@ is a size plan that cannot reach its target by
// relocation. It is NOT executable: it is reported
// in notExecuted and never dispatched, so no lane applies a partial plan as if it
// were complete. A file whose only @ITEMS@ were shortfalls dispatches no lane.
const SHORTFALL_REASON = 'shortfall: the size plan cannot reach its target by relocation; reported, never dispatched (audit-lane-remediate.md, Size remediation target)'
const notExecuted = []
const runnable = []
for (const f of actionable) {
  const kept = []
  for (const @IV@ of f.@ITEMS@) {
    if (@IV@.decision !== 'skip' && @IV@.shortfall === true) {
      notExecuted.push({ @KEY@: f.@KEY@, @ITEM_NOUN@: @IV@, reason: SHORTFALL_REASON })
    } else {
      kept.push(@IV@)
    }
  }
  if (kept.some((@IV@) => @IV@.decision !== 'skip')) runnable.push({ ...f, @ITEMS@: kept })
}

// Write sets. A lane writes its target plus every destination its @ITEMS@ name,
// compared after normPath (above).
const destinationsOf = (f) => f.@ITEMS@
  .filter((@IV@) => @IV@.decision !== 'skip' && Array.isArray(@IV@.destinations))
  .flatMap((@IV@) => @IV@.destinations)
const writeKeys = (f) => new Set([f.@KEY@, ...destinationsOf(f)].map(normPath))

// Waves. A lane runs in the wave after the latest earlier lane whose write set
// meets its own, so no two lanes in one wave share a write path and lanes that
// share one run in input order. Each wave fans out through laneParallel; the
// next wave starts when the previous one has finished, and its lanes Read the
// files as the earlier wave left them.
const laneKeys = runnable.map(writeKeys)
const waveOf = []
for (let i = 0; i < runnable.length; i++) {
  let w = 0
  for (let j = 0; j < i; j++) {
    if ([...laneKeys[i]].some((k) => laneKeys[j].has(k))) w = Math.max(w, waveOf[j] + 1)
  }
  waveOf.push(w)
}
const waveCount = runnable.length === 0 ? 0 : Math.max(...waveOf) + 1

// The files a lane may write and, per @ITEM_NOUN@, the destinations and size
// target it carries -- rendered into the lane prompt so the lane sees the same
// write set the scheduler used.
function writeSetText(f) {
  const dests = [...new Set(destinationsOf(f))]
  return 'Files this lane may write: ' + f.@KEY@ + ' (the target)' +
    (dests.length > 0 ? '; destinations: ' + dests.join(', ') : '; no destinations') +
    (projectRoot ? '. Destinations are project-relative to ' + projectRoot + '.' : '. Destinations are project-relative to the working directory.')
}
function itemWrites(@IV@) {
  const out = []
  if (Array.isArray(@IV@.destinations) && @IV@.destinations.length > 0) out.push('   destinations: ' + @IV@.destinations.join(', '))
  const t = @IV@.size_target
  if (t && typeof t === 'object') {
    const parts = []
    if (typeof t.lines === 'number') parts.push('at most ' + t.lines + ' lines')
    if (typeof t.tokens === 'number') parts.push('at most ~' + t.tokens + ' tokens')
    if (typeof t.chars === 'number') parts.push('at most ' + t.chars + ' characters')
    if (parts.length > 0) out.push('   size target: ' + parts.join(', '))
  }
  return out.length > 0 ? '\\n' + out.join('\\n') : ''
}
const WRITE_RULES = `@WRITE_RULES@`

@LANE_PROMPT_FN@

phase('Remediate')
// The model and effort come from args.laneModels through laneAgent (the lane
// route above); nothing is inherited from the session and nothing is pinned here.
const results = new Array(runnable.length).fill(null)
for (let w = 0; w < waveCount; w++) {
  const members = runnable.map((f, i) => i).filter((i) => waveOf[i] === w)
  if (waveCount > 1) log(`Remediate wave ${w + 1}/${waveCount}: ${members.length} @LOG_NOUN@`)
  const waveResults = await laneParallel(members.map((i) => () =>
    laneAgent(runnable[i].@KEY@, lanePrompt(runnable[i]), {
      label: `fix:${runnable[i].@KEY@.replace(/\\\\/g, '/')}`,
      phase: 'Remediate',
      schema: FILE_RESULT_SCHEMA,
      // Apply mode edits files; a codex entry gets a workspace-write sandbox.
      access: 'write',
    }).then((r) => (r ? { ...r, @KEY@: runnable[i].@KEY@ } : null))
  ))
  members.forEach((i, k) => { results[i] = waveResults[k] })
}

// Reconcile requested against returned. A lane that returned nothing (its
// route exhausted, or the agent died) is listed in missing and counted: its
// edits are unknown, and dropping it would read as a file with nothing to do.
const missing = runnable
  .filter((f, i) => !results[i])
  .map((f) => ({ @KEY@: f.@KEY@, reason: 'the lane returned no result (route exhausted or agent error); its edits are unknown -- inspect the file before re-running' }))
const returned = results.filter(Boolean)
const summary = returned.reduce(
  (acc, r) => {
    acc.applied += r.applied
    acc.skipped += r.skipped
    acc.failed += r.failed
    return acc
  },
  { applied: 0, skipped: 0, failed: 0, missing: missing.length, notExecuted: notExecuted.length, waves: waveCount }
)
log(`Remediation across ${returned.length}/${runnable.length} @LOG_NOUN@ in ${waveCount} wave(s) @EM@ applied ${summary.applied}, skipped ${summary.skipped}, failed ${summary.failed}; ${missing.length} missing (no lane result), ${notExecuted.length} not executed (shortfall)`)

return { perFile: returned, summary, missing, notExecuted, routes: laneRoutes() }
"""

# ---------------------------------------------------------------------------
# Write rules every remediate lane prompt carries. These constants are the
# producer of the property check_remediate_write_rules() pins: each shipped
# remediate script must carry all three clauses verbatim, so dropping one from
# the template, or hand-editing a script, fails `--check`. They are rendered
# into a JS template literal, so they carry no backtick and no "${".
# ---------------------------------------------------------------------------

REMEDIATE_WRITE_SET_CLAUSE = (
    "WRITE SET: create or edit exactly the target and the destinations its items "
    "list, and no other file. A decision text (a refined instruction) cannot add a "
    "file outside that set; an item that needs a write outside it is recorded "
    "failed, with a note naming the file."
)
REMEDIATE_NO_WRITE_CLAUSE = (
    "EDIT, NEVER REWRITE: change an existing file only with Edit, on the block an "
    "item names. Never use Write on a file that already exists, the target "
    "included; Write is only for creating a destination that does not exist yet."
)
REMEDIATE_NO_UNLISTED_EDIT_CLAUSE = (
    "NO UNLISTED EDITS: never shorten, reword, reorder or delete text that no item "
    "names. A size target is reached by the moves the items list, not by "
    "condensing other text; if the listed items do not reach it, apply them, "
    "state the resulting size in the note, and stop."
)
REMEDIATE_MOVE_PROTOCOL = (
    "MOVE PROTOCOL, for an item that relocates a block: (1) put the block into its "
    "destination without changing its meaning (Edit an existing destination, Write "
    "a new one); (2) Read the destination back and confirm the block is there; "
    "(3) only then replace the source block with the pointer line the item names. "
    "If step 2 cannot confirm the block, leave the source untouched and record the "
    "item failed. Read every file before you edit it: a lane in an earlier wave "
    "may have changed a destination."
)
REMEDIATE_WRITE_RULES = "\n".join(
    "- " + clause for clause in (
        REMEDIATE_WRITE_SET_CLAUSE,
        REMEDIATE_NO_WRITE_CLAUSE,
        REMEDIATE_NO_UNLISTED_EDIT_CLAUSE,
        REMEDIATE_MOVE_PROTOCOL,
    )
)
if "`" in REMEDIATE_WRITE_RULES or "${" in REMEDIATE_WRITE_RULES:
    raise ValueError("REMEDIATE_WRITE_RULES is rendered into a JS template literal; "
                     "it must not contain a backtick or '${'")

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
// One lane per TARGET file (not per finding); within a lane, remediations are
// applied in order. A lane writes its target plus the destinations its items
// declare, and nothing else. Lanes whose write sets (target + destinations,
// after path normalization) meet run in separate sequential waves, so two
// lanes never write one file concurrently. No worktree isolation.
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
//       destinations?: string[],      // project-relative paths this item writes besides
//                                     // the target; absent = it edits only the target
//       size_target?: {{lines?, tokens?, chars?}},  // a size FIX's numeric target
//       shortfall?: boolean,          // true: the size plan cannot reach its target;
//                                     // reported in notExecuted, never dispatched
//     }} ]
//   }} ],
//   fixMode: "apply"|"propose",  // REQUIRED: audit.fix_mode from
//                                // scripts/resolve_standards.py; absent throws
//   laneModels: {{ run: [{{id, effort}}], dropped: [{{id, effort, reason}}] }}
//                               // REQUIRED: lane_models.remediate from
//                               // scripts/resolve_standards.py; absent throws
//   projectRoot: string|undefined
//                               // OPTIONAL: the directory relative destinations resolve
//                               // against for write-set comparison and in the prompt
//   maxConcurrent: integer|undefined
//                               // OPTIONAL: a positive integer bounding the agents in
//                               // flight in each fan-out (a worker pool: a free slot
//                               // takes the next item at once); absent leaves it
//                               // unbounded apart from the runtime cap; any other
//                               // value throws before any agent runs
// }}
// Returns {{ perFile, summary: {{applied, skipped, failed, missing, notExecuted, waves}},
//   missing: [lanes that returned no result], notExecuted: [shortfall items], routes }};
// propose mode returns {{ perFile (proposals), summary, fixMode, routes }} unchanged.
"""

CLAUDE_MD_LANE_PROMPT = """\
function lanePrompt(f) {
  return `You are ONE lane of a CLAUDE.md remediation pass. Apply the decided edits to one target file and the destinations its items list. Do not audit, re-scan, or fix anything not listed here.

Target: ${f.path}
Role:   ${f.role}
${writeSetText(f)}

Remediations (apply in order):
${f.remediations.map((r, i) => `${i + 1}. [${r.bucket} / taxonomy ${r.taxonomy} / ${r.criterion}${r.line != null ? ` @ line ${r.line}` : ''}]
   instruction: ${r.instruction}
   decision: ${r.decision}${itemWrites(r)}`).join('\\n')}

Rules:
- decision "apply"  -> make the edit exactly as the instruction describes.
- decision "skip"   -> do nothing for that item; record status "skipped".
- any other decision text -> treat it as a refined instruction and apply THAT instead of the original.
${WRITE_RULES}
- Use the Read tool to load each file first, then Edit to make precise changes. Preserve surrounding formatting.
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
// One lane per TARGET file (not per finding); within a lane, remediations are
// applied in order. A lane writes its target plus the destinations its items
// declare, and nothing else. Lanes whose write sets (target + destinations,
// after path normalization) meet run in separate sequential waves, so two
// lanes never write one file concurrently. No worktree isolation.
// Some remediations write a sibling: the skill's co-located CLAUDE.md
// (taxonomy I) or a references/*.md (taxonomy H); the item declares it in
// destinations like any other cross-file write.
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
//       destinations?: string[],      // project-relative paths this item writes besides
//                                     // the target; absent = it edits only the target
//       size_target?: {{lines?, tokens?, chars?}},  // a size FIX's numeric target
//       shortfall?: boolean,          // true: the size plan cannot reach its target;
//                                     // reported in notExecuted, never dispatched
//     }} ]
//   }} ],
//   fixMode: "apply"|"propose",  // REQUIRED: audit.fix_mode from
//                                // scripts/resolve_standards.py; absent throws
//   laneModels: {{ run: [{{id, effort}}], dropped: [{{id, effort, reason}}] }}
//                               // REQUIRED: lane_models.remediate from
//                               // scripts/resolve_standards.py; absent throws
//   projectRoot: string|undefined
//                               // OPTIONAL: the directory relative destinations resolve
//                               // against for write-set comparison and in the prompt
//   maxConcurrent: integer|undefined
//                               // OPTIONAL: a positive integer bounding the agents in
//                               // flight in each fan-out (a worker pool: a free slot
//                               // takes the next item at once); absent leaves it
//                               // unbounded apart from the runtime cap; any other
//                               // value throws before any agent runs
// }}
// Returns {{ perFile, summary: {{applied, skipped, failed, missing, notExecuted, waves}},
//   missing: [lanes that returned no result], notExecuted: [shortfall items], routes }};
// propose mode returns {{ perFile (proposals), summary, fixMode, routes }} unchanged.
"""

SKILL_AUDIT_LANE_PROMPT = """\
function lanePrompt(f) {
  return `You are ONE lane of a SKILL.md remediation pass. Apply the decided edits for one skill: its SKILL.md and the destinations its items list. Do not audit, re-scan, or fix anything not listed here.

Target SKILL.md: ${f.path}
${writeSetText(f)}

Remediations (apply in order):
${f.remediations.map((r, i) => `${i + 1}. [${r.bucket} / taxonomy ${r.taxonomy} / ${r.criterion}${r.line != null ? ` @ line ${r.line}` : ''}]
   instruction: ${r.instruction}
   decision: ${r.decision}${itemWrites(r)}`).join('\\n')}

Rules:
- decision "apply"  -> make the edit exactly as the instruction describes.
- decision "skip"   -> do nothing for that item; record status "skipped".
- any other decision text -> treat it as a refined instruction and apply THAT instead of the original.
- Most edits touch the SKILL.md itself. Two taxonomies write a sibling, which the item lists in its destinations: taxonomy I (decision-provenance) MOVES the Dec-N lines from the SKILL.md into the skill's co-located CLAUDE.md (create it if absent), leaving only the resulting rule in SKILL.md; taxonomy H (ADP back-reference) edits the cited references/*.md to remove the back-citation. An H or I item with no destinations is recorded failed: its sibling write was never declared.
${WRITE_RULES}
- Use the Read tool to load each file first, then Edit to make precise changes. Preserve surrounding formatting.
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
// One lane per TARGET file (not per finding); within a lane, edits are
// applied in order. A lane writes its target plus the destinations its items
// declare, and nothing else. Lanes whose write sets (target + destinations,
// after path normalization) meet run in separate sequential waves, so two
// lanes never write one file concurrently. No worktree isolation.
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
//       destinations?: string[],      // project-relative paths this item writes besides
//                                     // the target; absent = it edits only the target
//       size_target?: {{lines?, tokens?, chars?}},  // a size FIX's numeric target
//       shortfall?: boolean,          // true: the size plan cannot reach its target;
//                                     // reported in notExecuted, never dispatched
//     }} ]
//   }} ],
//   fixMode: "apply"|"propose",  // REQUIRED: audit.fix_mode from
//                                // scripts/resolve_standards.py; absent throws
//   laneModels: {{ run: [{{id, effort}}], dropped: [{{id, effort, reason}}] }}
//                               // REQUIRED: lane_models.remediate from
//                               // scripts/resolve_standards.py; absent throws
//   projectRoot: string|undefined
//                               // OPTIONAL: the directory relative destinations resolve
//                               // against for write-set comparison and in the prompt
//   maxConcurrent: integer|undefined
//                               // OPTIONAL: a positive integer bounding the agents in
//                               // flight in each fan-out (a worker pool: a free slot
//                               // takes the next item at once); absent leaves it
//                               // unbounded apart from the runtime cap; any other
//                               // value throws before any agent runs
// }}
// Returns {{ perFile, summary: {{applied, skipped, failed, missing, notExecuted, waves}},
//   missing: [lanes that returned no result], notExecuted: [shortfall items], routes }};
// propose mode returns {{ perFile (proposals), summary, fixMode, routes }} unchanged.
"""

REFERENCES_LANE_PROMPT = """\
function lanePrompt(f) {
  return `You are ONE lane of a references remediation pass. Apply the decided reference fixes to one target file and the destinations its edits list. Do not re-scan or fix anything not listed here.

Target file: ${f.file}
${writeSetText(f)}

Edits (apply in order):
${f.edits.map((e, i) => `${i + 1}. [${e.bucket} / category ${e.category}${e.line != null ? ` @ line ${e.line}` : ''}]
   ${e.before ? `before: ${JSON.stringify(e.before)}\\n   after:  ${JSON.stringify(e.after)}` : `instruction: ${e.instruction}`}
   decision: ${e.decision}${itemWrites(e)}`).join('\\n')}

Rules:
- decision "apply" + before/after present -> replace the exact before-text with the after-text at the cited line.
- decision "apply" + instruction only -> perform the described edit (e.g. wrap a command in a fenced code block, add a per-file allow-stale frontmatter entry, delete a section).
- decision "skip" -> do nothing for that item; record status "skipped".
- any other decision text -> treat it as a refined instruction and apply THAT instead.
${WRITE_RULES}
- Use the Read tool to load each file first, then Edit to make precise changes. Preserve surrounding formatting.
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
// One lane per TARGET file (not per finding); within a lane, remediations are
// applied in order. A lane writes its target plus the destinations its items
// declare, and nothing else. Lanes whose write sets (target + destinations,
// after path normalization) meet run in separate sequential waves, so two
// lanes never write one file concurrently. No worktree isolation.
// Some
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
//       destinations?: string[],      // project-relative paths this item writes besides
//                                     // the target; absent = it edits only the target
//       size_target?: {{lines?, tokens?, chars?}},  // a size FIX's numeric target
//       shortfall?: boolean,          // true: the size plan cannot reach its target;
//                                     // reported in notExecuted, never dispatched
//     }} ]
//   }} ],
//   fixMode: "apply"|"propose",  // REQUIRED: audit.fix_mode from
//                                // scripts/resolve_standards.py; absent throws
//   laneModels: {{ run: [{{id, effort}}], dropped: [{{id, effort, reason}}] }}
//                               // REQUIRED: lane_models.remediate from
//                               // scripts/resolve_standards.py; absent throws
//   projectRoot: string|undefined
//                               // OPTIONAL: the directory relative destinations resolve
//                               // against for write-set comparison and in the prompt
//   maxConcurrent: integer|undefined
//                               // OPTIONAL: a positive integer bounding the agents in
//                               // flight in each fan-out (a worker pool: a free slot
//                               // takes the next item at once); absent leaves it
//                               // unbounded apart from the runtime cap; any other
//                               // value throws before any agent runs
// }}
// Returns {{ perFile, summary: {{applied, skipped, failed, missing, notExecuted, waves}},
//   missing: [lanes that returned no result], notExecuted: [shortfall items], routes }};
// propose mode returns {{ perFile (proposals), summary, fixMode, routes }} unchanged.
"""

PROJECT_DOC_LANE_PROMPT = """\
function lanePrompt(f) {
  return `You are ONE lane of a project-document remediation pass. Apply the decided edits to one target file and the destinations its items list. Do not audit, re-scan, or fix anything not listed here.

Target: ${f.path}
${writeSetText(f)}

Remediations (apply in order):
${f.remediations.map((r, i) => `${i + 1}. [${r.bucket} / taxonomy ${r.taxonomy} / ${r.criterion}${r.line != null ? ` @ line ${r.line}` : ''}]
   instruction: ${r.instruction}
   decision: ${r.decision}${itemWrites(r)}`).join('\\n')}

Rules:
- decision "apply"  -> make the edit exactly as the instruction describes.
- decision "skip"   -> do nothing for that item; record status "skipped".
- any other decision text -> treat it as a refined instruction and apply THAT instead of the original.
- Some remediations are structural moves: fold-into-CLAUDE.md (C) appends the content to the named CLAUDE.md and deletes the standalone doc; move-into-skill (D) moves the file into the named skill's references/ folder; collapse-duplication (I) replaces duplicated prose with a pointer to the owning skill. The item lists the destination in its destinations. Graduate-to-skill (B) beyond a simple file move is NOT done here -- if the instruction asks for new-skill authoring, record status "skipped" with a note that it is routed to the md-domain author_skill lane.
${WRITE_RULES}
- Use the Read tool to load the file and every destination first, then Edit to make precise changes. Preserve surrounding formatting.
- If an edit cannot be applied safely (anchor not found, ambiguous, destination missing), record status "failed" with a short note rather than guessing.

Return a summary: counts of applied/skipped/failed and a per-item action list.`
}"""

# The size-scope guard's per-lane parts (REMEDIATE_TEMPLATE, "Size ... keep every
# destination in the source's directory scope"). A CLAUDE.md or a project doc
# scopes to its own directory; a SKILL.md to its own directory and a skill
# reference to the skill directory above its references/ folder.
DIR_SCOPE_FN = """\
function scopeDirOf(target) { return dirOf(normPath(target)) }"""
SKILL_SCOPE_FN = """\
function scopeDirOf(target) {
  const t = normPath(target)
  if (baseOf(t) !== 'skill.md') {
    const i = t.lastIndexOf('/references/')
    if (i >= 0) return t.slice(0, i)
  }
  return dirOf(t)
}"""
CLAUDE_SCOPE = {"SCOPE_DIR_FN": DIR_SCOPE_FN, "SCOPE_OWNER": "CLAUDE.md",
                "SCOPE_OWNER_NAMES": "'claude.md', 'claude.local.md', 'agents.md'"}
SKILL_SCOPE = {"SCOPE_DIR_FN": SKILL_SCOPE_FN, "SCOPE_OWNER": "SKILL.md",
               "SCOPE_OWNER_NAMES": "'skill.md'"}

# Keyed by LANE ID (the md-domain dispatch-table ids), not by the dissolved
# member-skill names. "FILE" names the generated script inside md-domain/workflow/.
REMEDIATE_FRAGMENTS = {
    "audit_claude_md": {
        **CLAUDE_SCOPE,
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
        "LOG_NOUN": "files",
    },
    "audit_skill": {
        **SKILL_SCOPE,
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
        "LOG_NOUN": "skills",
    },
    "audit_references": {
        **CLAUDE_SCOPE,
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
        "LOG_NOUN": "files",
    },
    "audit_project_doc": {
        **CLAUDE_SCOPE,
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
        "LOG_NOUN": "docs",
    },
}


def render_remediate(lane: str) -> str:
    frags = REMEDIATE_FRAGMENTS[lane]
    out = REMEDIATE_TEMPLATE
    out = out.replace("@EM@", EM)
    out = out.replace("@LANE_ROUTE_CHUNK@", LANE_ROUTE_CHUNK)
    out = out.replace("@HEADER@", frags["HEADER"])
    out = out.replace("@SCOPE_DIR_FN@", frags["SCOPE_DIR_FN"])
    for token in ("META_NAME", "META_DESC", "PHASE_DETAIL", "KEY", "ACTION_FIELD",
                  "ERR_SHAPE", "ITEM_NOUN", "ITEMS", "IV", "LANE_PROMPT_FN",
                  "LOG_NOUN", "SCOPE_OWNER_NAMES", "SCOPE_OWNER"):
        out = out.replace(f"@{token}@", frags[token])
    out = out.replace("@WRITE_RULES@", REMEDIATE_WRITE_RULES)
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

# The size remediation target (references/lanes/audit-lane-remediate.md, "Size
# remediation target"): the size goes to 0.8 of each breached limit, reached by
# RELOCATING content, and the finding states the number. The detect prompts
# state the numbers so the lane model computes none.
#
# The rule texts below are the producers of the detect prompts' planning and
# evidence rules: each detect script carries them as JS constants (inside the
# pinned chunk) and interpolates them into its prompt (check_detect_rule_use).
# They are rendered into JS template literals, so they carry no backtick and no
# "${".
SIZE_RELOCATION_RULE_TEXT = (
    "SIZE RELOCATION (every FAIL size finding on a body, an @import target or a "
    "wrapper): the remediation is a RELOCATION PLAN, never a cut. For each block it "
    "moves, name the block (its heading, or its first line, with line numbers), its "
    "destination path (project-relative; an existing file, or a new file to create) "
    "and the pointer line left in its place, in a link form from cohesion-principles.md "
    "summarize_and_reference.link_forms (Must read when <trigger>. / Should read when "
    "<trigger>. / Search when <trigger>.). Every destination stays in the source's "
    "directory scope: for a CLAUDE.md, a document in its own directory or below it "
    "where the nearest CLAUDE.md at or above the destination's directory is the source "
    "itself (so <dir>/x.md or <dir>/docs/x.md, never a subdirectory holding its own "
    "CLAUDE.md); for a project doc, its own directory or below it under the same "
    "nearest-CLAUDE.md rule; for a SKILL.md or a skill reference, the skill's own "
    "directory (its references/). A CLAUDE.md, CLAUDE.local.md or AGENTS.md file is "
    "never a size destination. Size never changes the directory: a size plan chooses "
    "only the form (inline, or a referenced document in scope), never a parent, a "
    "sibling, another CLAUDE.md's directory or another skill. A destination's capacity "
    "never selects a directory: a destination over its own limit is its own size "
    "finding, and when the in-scope moves cannot reach the target the plan states the "
    "shortfall. Moving content to another directory is only the remedy of a scoping "
    "finding with a cited cause, never part of a size plan. List every destination path in the "
    "finding's destinations array and set size_target to the numeric target (lines "
    "and/or tokens). A size relocation IS the FIX: the rule that a structural move is "
    "IMPROVE does not apply to it. Removal stays limited to the existing FIX classes "
    "-- falsified content, a duplicate (cite the surviving copy as path:line), default "
    "or obvious-to-any-agent content -- and size pressure never widens them: the "
    "be-aggressive guidance for default content does not apply to a size finding. "
    "Never shorten or reword content to meet a size target. Content the standards rank "
    "move-last -- gotchas and traps, build commands, common error patterns "
    "(claude-md-standards.md R-4) -- is never removed for size. Move it only after every "
    "other movable block has moved and the target is still out of reach, and leave a "
    "pointer that states the hazard or command in one line and links the full text. A "
    "durable hazard never moves into a defects, issues or deferred-defects log. When the "
    "plan cannot reach the target by relocation, the finding stays FAIL / FIX, sets "
    "shortfall true, and its remediation states the shortfall: the size the plan "
    "reaches, the target, and the content that blocks the rest. Never present a "
    "partial plan as complete."
)
EVIDENCE_RULE_TEXT = (
    "EVIDENCE: read every command's full output. Never pipe the validator or any "
    "evidence command through head, tail or another truncation. If a command you need "
    "is denied by a permission rule, fails, times out, or its output arrives cut off, "
    "emit one finding for it: group Hygiene, severity JUDGMENT, criterion "
    "evidence_incomplete, taxonomy none, bucket NONE, attributable true, message naming "
    "the exact command and what happened. Never judge a criterion as passing on "
    "evidence you could not read."
)
SECURITY_RECORD_RULE_TEXT = (
    "A secret, credential or other security record is never FALSIFIED content because "
    "its anchor (a file, key, host or path) no longer exists: the secret may survive in "
    "history or elsewhere. Such a finding is SERIOUS, never a FIX deletion."
)
LIMIT_TEXT_RULE_TEXT = (
    "When a remediation proposes replacement text against a limit (a name or "
    "description length, a line or token target), count the proposed text and confirm "
    "it is within the limit it cites before you write it; never propose text that "
    "breaks the limit it is meant to meet."
)
DESTINATIONS_RULE_TEXT = (
    "On every FIX / SERIOUS / IMPROVE / SPECIAL finding whose remediation writes a file "
    "other than the target (a move destination, a new file, a sibling it edits), list "
    "each such path, project-relative, in destinations; omit the field when the "
    "remediation edits only the target. size_target and shortfall belong to size "
    "findings only (SIZE RELOCATION)."
)
DETECT_RULE_CONSTANTS = {
    "SIZE_RELOCATION_RULE": SIZE_RELOCATION_RULE_TEXT,
    "EVIDENCE_RULE": EVIDENCE_RULE_TEXT,
    "SECURITY_RECORD_RULE": SECURITY_RECORD_RULE_TEXT,
    "LIMIT_TEXT_RULE": LIMIT_TEXT_RULE_TEXT,
    "DESTINATIONS_RULE": DESTINATIONS_RULE_TEXT,
}
for _name, _text in DETECT_RULE_CONSTANTS.items():
    if "`" in _text or "${" in _text:
        raise ValueError(f"{_name} is rendered into a JS template literal; it must not "
                         "contain a backtick or '${'")

DETECT_SIZE_TARGET_CHUNK = """\
// sizeTargetClause states the size target for each breached size limit as a
// number: 0.8 of the limit (audit-lane-remediate.md, "Size remediation target"), reached
// by relocating content (SIZE_RELOCATION_RULE), never by cutting it. lines and
// tokens are the measured counts, or null when not precomputed; then each limit
// gets a conditional target.
function sizeTargetClause(maxLines, maxTokens, lines, tokens) {
  const lineTarget = `reduce to at most ${Math.floor(maxLines * 4 / 5)} lines by relocating`
  const tokenTarget = `reduce to at most ~${Math.floor(maxTokens * 4 / 5)} tokens by relocating`
  const tail = 'State the target and the current size in the finding and set size_target; the plan follows SIZE RELOCATION.'
  if (typeof lines !== 'number' || typeof tokens !== 'number') {
    return `Target: over ${maxLines} lines -> ${lineTarget}; over ~${maxTokens} tokens -> ${tokenTarget}. ${tail}`
  }
  const parts = []
  if (lines > maxLines) parts.push(`${lines} lines is over ${maxLines}: ${lineTarget}`)
  if (tokens > maxTokens) parts.push(`~${tokens} tokens is over ~${maxTokens}: ${tokenTarget}`)
  return parts.length === 0 ? '' : `Target for each breached limit: ${parts.join('; ')}. ${tail}`
}
""" + "".join(
    f"const {name} = `{text}`\n" for name, text in DETECT_RULE_CONSTANTS.items()
)

# The optional plan fields every detect lane's finding schema declares. A
# remediation item carries them verbatim (audit-lane-remediate.md Step 5).
DETECT_PLAN_FIELDS_SCHEMA = """\
          destinations: { type: 'array', items: { type: 'string' }, description: 'project-relative paths the remediation writes besides the target (move destinations, new files, siblings it edits); omit when it edits only the target' },
          size_target: { type: 'object', additionalProperties: false, properties: { lines: { type: 'integer' }, tokens: { type: 'integer' }, chars: { type: 'integer' } }, description: 'size findings only: the numeric target the relocation plan reaches for (0.8 of each breached limit)' },
          shortfall: { type: 'boolean', description: 'size findings only: true when the relocation plan cannot reach size_target by relocation; such an item is reported and never dispatched' },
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
// evidenceIncomplete is computed from EVERY finding the lane returned, BEFORE
// review mode's filter below can suppress any of them: a lane whose command was
// denied, failed or truncated says so with an evidence_incomplete finding, and
// a file that was not fully read must not reach a gate as clean just because
// that finding was judged pre-existing. The verdict vocabulary is unchanged;
// the flag and its tally sit beside it.
const raw = perFile.filter(Boolean).map((r) => ({
  ...r,
  evidenceIncomplete: (Array.isArray(r.findings) ? r.findings : []).some((fnd) => fnd.criterion === 'evidence_incomplete'),
}))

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
  if (r.evidenceIncomplete) acc.evidenceIncomplete++
  return acc
}, { fix: 0, serious: 0, improve: 0, silent: 0, special: 0, fail: 0, nonCompliant: 0, diffClean: 0, notAudited: 0, suppressed: 0, evidenceIncomplete: 0 })
"""

WORKFLOW_DIR = MD_DOMAIN / "workflow"

SHARED_CHUNK_TARGETS = {
    WORKFLOW_DIR / "claude-md-detect.js": [ARGS_NORM_CHUNK, DETECT_DISABLED_CRITERIA_CHUNK, DETECT_SIZE_VIOLATION_CHUNK, DETECT_SIZE_TARGET_CHUNK, DETECT_PLAN_FIELDS_SCHEMA, LANE_ROUTE_CHUNK, DETECT_MECHANICAL_CHUNK, DETECT_REVIEW_TOTALS_CHUNK],
    WORKFLOW_DIR / "skill-detect.js": [ARGS_NORM_CHUNK, DETECT_DISABLED_CRITERIA_CHUNK, DETECT_SIZE_VIOLATION_CHUNK, DETECT_SIZE_TARGET_CHUNK, DETECT_PLAN_FIELDS_SCHEMA, LANE_ROUTE_CHUNK, DETECT_MECHANICAL_CHUNK, DETECT_REVIEW_TOTALS_CHUNK],
    WORKFLOW_DIR / "project-doc-detect.js": [ARGS_NORM_CHUNK, DETECT_DISABLED_CRITERIA_CHUNK, DETECT_SIZE_VIOLATION_CHUNK, DETECT_SIZE_TARGET_CHUNK, DETECT_PLAN_FIELDS_SCHEMA, LANE_ROUTE_CHUNK, DETECT_MECHANICAL_CHUNK, DETECT_REVIEW_TOTALS_CHUNK],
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


# An agent() label must identify its item uniquely. A label built from a path
# component (basename via .pop(), .slice(-N), .split(...)[i]) collides when two
# items share it (109 CLAUDE.md files all labelled "fix:CLAUDE.md").
_LABEL_START_RE = re.compile(r"\blabel:")
_LABEL_TRUNCATION_RE = re.compile(r"\.pop\s*\(|\.slice\s*\(\s*-|\.split\s*\([^)]*\)\s*\[")


def label_key_problems_in_text(name: str, text: str) -> list[str]:
    """Flag `label:` expressions that truncate the item key. The expression is
    the label line plus its continuation lines up to the next `,`-terminated
    line (labels here span at most two lines)."""
    problems: list[str] = []
    lines = text.splitlines()
    for n, line in enumerate(lines, start=1):
        if not _LABEL_START_RE.search(line):
            continue
        expr = line
        if not line.rstrip().endswith(","):
            expr += " " + (lines[n] if n < len(lines) else "")
        if _LABEL_TRUNCATION_RE.search(expr):
            problems.append(
                f"{name}:{n}: label truncates its item key ({line.strip()}); "
                "use the full path so the label identifies one item"
            )
    return problems


def check_label_keys() -> list[str]:
    """Every md-domain workflow script's agent() labels carry the full item key."""
    problems: list[str] = []
    for path in sorted(WORKFLOW_DIR.glob("*.js")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            problems.append(f"{path}: unreadable ({e})")
            continue
        problems.extend(label_key_problems_in_text(str(path), text))
    return problems


# Every remediate lane prompt carries the write rules: the write set, Edit never
# Write on an existing file, no unlisted edit. A lane prompt without them let a
# measured run rewrite whole targets (82 lanes used Write) and condense text no
# item named. The check reads the shipped script: the WRITE_RULES constant the
# lanePrompt body interpolates must carry each clause constant verbatim.
REMEDIATE_REQUIRED_CLAUSES = {
    "REMEDIATE_WRITE_SET_CLAUSE": REMEDIATE_WRITE_SET_CLAUSE,
    "REMEDIATE_NO_WRITE_CLAUSE": REMEDIATE_NO_WRITE_CLAUSE,
    "REMEDIATE_NO_UNLISTED_EDIT_CLAUSE": REMEDIATE_NO_UNLISTED_EDIT_CLAUSE,
}
_WRITE_RULES_DEF_RE = re.compile(r"^const WRITE_RULES = `(.*?)`$", re.MULTILINE | re.DOTALL)


def remediate_write_rule_problems(name: str, text: str) -> list[str]:
    """Clauses missing from one remediate script's lane prompt, as the lane sees
    it: the lanePrompt body with its WRITE_RULES interpolation expanded."""
    start = text.find("function lanePrompt(")
    if start < 0:
        return [f"{name}: no lanePrompt function"]
    end = text.find("\n}", start)
    body = text[start:end if end >= 0 else len(text)]
    rules = _WRITE_RULES_DEF_RE.search(text)
    if rules and "${WRITE_RULES}" in body:
        body = body.replace("${WRITE_RULES}", rules.group(1))
    return [
        f"{name}: lane prompt lacks {cname} ({clause[:40]}...); render it from "
        "REMEDIATE_WRITE_RULES"
        for cname, clause in REMEDIATE_REQUIRED_CLAUSES.items()
        if clause not in body
    ]


def check_remediate_write_rules() -> list[str]:
    problems: list[str] = []
    for path in remediate_targets().values():
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            problems.append(f"{path}: unreadable ({e})")
            continue
        problems.extend(remediate_write_rule_problems(str(path), text))
    return problems


# A detect prompt that phrases a size target as a cut produced bare deletions:
# 64 of 87 CLAUDE.md size items in a measured run named no destination. The
# size target is reached by relocation (SIZE_RELOCATION_RULE_TEXT).
_CUT_TO_RE = re.compile(r"\bcut\s+(?:\w+\s+)?to\b", re.IGNORECASE)


def detect_size_phrasing_problems(name: str, text: str) -> list[str]:
    return [
        f"{name}:{n}: size target phrased as a cut ({line.strip()[:80]}); state it as "
        "'reduce to ... by relocating' (SIZE_RELOCATION_RULE_TEXT)"
        for n, line in enumerate(text.splitlines(), start=1)
        if _CUT_TO_RE.search(line)
    ]


def detect_rule_use_problems(path: Path) -> list[str]:
    """A size-carrying detect script must interpolate every detect rule into its
    prompt; carrying the constant in the pinned chunk is not enough."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        return [f"{path}: unreadable ({e})"]
    return [
        f"{path}: prompt never interpolates {name}; the rule is defined but no lane sees it"
        for name in DETECT_RULE_CONSTANTS
        if "${" + name + "}" not in text
    ]


def check_detect_size_phrasing() -> list[str]:
    problems: list[str] = []
    for path in sorted(WORKFLOW_DIR.glob("*-detect.js")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            problems.append(f"{path}: unreadable ({e})")
            continue
        problems.extend(detect_size_phrasing_problems(str(path), text))
    for path, chunks in SHARED_CHUNK_TARGETS.items():
        if DETECT_SIZE_TARGET_CHUNK in chunks:
            problems.extend(detect_rule_use_problems(path))
    return problems


def check_ascii_only() -> list[str]:
    """Return one message per workflow script holding a non-ASCII byte (repo
    rule: tracked files are ASCII; write `--`, not an em-dash)."""
    problems: list[str] = []
    for path in sorted(WORKFLOW_DIR.glob("*.js")):
        for n, line in enumerate(path.read_bytes().split(b"\n"), 1):
            if any(b > 0x7F for b in line):
                problems.append(f"{path}:{n}: non-ASCII byte (write ASCII: '--' for a dash)")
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
    problems.extend(check_ascii_only())
    problems.extend(check_no_model_literals())
    problems.extend(check_fanout_pool())
    problems.extend(check_label_keys())
    problems.extend(check_remediate_write_rules())
    problems.extend(check_detect_size_phrasing())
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
