// md-domain audit_project_doc lane -- REMEDIATE workflow (after-Q&A phase).
//
// Fan-out remediation, one lane per project document, applying the decisions the
// main loop gathered during the Q&A gate (interactive) or inferred
// (non-interactive / "fast" intent). Runs AFTER detection + the user decision
// step -- never folded into detection (the `audit_then_self_remediate`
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
// move-into-skill D) -- the lane applies the move it is instructed to make;
// authoring a brand-new skill beyond a simple move is handed to the md-domain
// author_skill lane by the main loop, not performed blind in a lane.
//
// Invoked by the md-domain SKILL.md (audit_project_doc lane) only when there is remediation work
// spanning 2+ files (the multi-file threshold that equalizes Workflow-tool
// overhead). Single-file remediation runs inline in the main loop.
//
// args = {
//   perFile: [ {
//     path: string,
//     remediations: [ {
//       criterion: string, taxonomy: string, bucket: "FIX"|"SERIOUS"|"IMPROVE"|"SILENT"|"SPECIAL",
//       line: integer|null,
//       instruction: string,          // the concrete edit/move to make
//       decision: "apply"|"skip"|string  // user/inferred decision; free-text = a
//                                          // refined instruction to apply instead
//       destinations?: string[],      // project-relative paths this item writes besides
//                                     // the target; absent = it edits only the target
//       size_target?: {lines?, tokens?, chars?},  // a size FIX's numeric target
//       shortfall?: boolean,          // true: the size plan cannot reach its target;
//                                     // reported in notExecuted, never dispatched
//     } ]
//   } ],
//   fixMode: "apply"|"propose",  // REQUIRED: audit.fix_mode from
//                                // scripts/resolve_standards.py; absent throws
//   laneModels: { run: [{id, effort}], dropped: [{id, effort, reason}] }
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
// }
// Returns { perFile, summary: {applied, skipped, failed, missing, notExecuted, waves},
//   missing: [lanes that returned no result], notExecuted: [shortfall items], routes };
// propose mode returns { perFile (proposals), summary, fixMode, routes } unchanged.

export const meta = {
  name: 'md-domain-project-doc-remediate',
  description: 'Fan-out project-document remediation: apply the decided edits/moves, one lane per file (after-Q&A phase)',
  phases: [{ title: 'Remediate', detail: 'one lane per project document' }],
}

const FILE_RESULT_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    path: { type: 'string' },
    applied: { type: 'integer' },
    skipped: { type: 'integer' },
    failed: { type: 'integer' },
    actions: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          criterion: { type: 'string' },
          status: { type: 'string', enum: ['applied', 'skipped', 'failed'] },
          note: { type: 'string' },
        },
        required: ['criterion', 'status', 'note'],
      },
    },
  },
  required: ['path', 'applied', 'skipped', 'failed', 'actions'],
}

let input = args
if (typeof input === 'string') {
  try { input = JSON.parse(input) } catch (_) { input = null }
}
if (!input || !Array.isArray(input.perFile) || input.perFile.length === 0) {
  throw new Error('remediate.js requires args.perFile = [{path, remediations}]')
}

// fixMode is REQUIRED. It is the resolved `audit.fix_mode` from
// scripts/resolve_standards.py, threaded by the caller. An absent or unknown
// value throws before anything else runs: reading "not passed" as "apply" would
// edit files for a consumer whose config says propose.
if (input.fixMode !== 'apply' && input.fixMode !== 'propose') {
  throw new Error(`remediate.js requires args.fixMode = "apply" | "propose", got ${JSON.stringify(input.fixMode) ?? 'nothing'}. Pass audit.fix_mode from scripts/resolve_standards.py; an absent fixMode is never read as "apply".`)
}

// lane-route: begin (shared chunk; the generator rewrites this region)
// laneModels is REQUIRED: this lane family's resolved route from
// scripts/resolve_standards.py (lane_models.<family>), threaded by the caller.
// run is the ordered list of {id, effort, route} entries, ranked by llm-kit
// describe() (a usable reset entry first); route is 'agent' (agent() runs a
// Claude core id) or 'codex' (the md-lane bridge runs a codex harness entry), and
// an entry with no route is an agent entry. dropped lists the declared entries
// that cannot run, each with its reason. An absent or malformed value throws
// before any agent is dispatched: reading "not passed" as "inherit the session
// model" is the default this argument exists to remove.
const LANE_CORE_IDS = ['fable', 'haiku', 'opus', 'sonnet']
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
    '--input-digest ' + laneDigest(payloadText) + " <<'" + LANE_BRIDGE_EOF + "'\n" +
    payloadText + '\n' + LANE_BRIDGE_EOF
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
  const r = await agent('Run this md-domain codex lane through the md-lane bridge.\nCOMMAND:\n' + laneBridgeCommand(text) + '\n', bridgeOpts)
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
// lane-route: end

// destinations is OPTIONAL per remediation: the project-relative paths the remediation
// writes besides its target (a move destination, a new file, a sibling it
// edits). A lane writes its target and these paths and nothing else. Any value
// other than an array of non-empty strings throws before any agent is
// dispatched: a write the scheduler cannot see is a write two lanes can race on.
for (const f of input.perFile) {
  for (const r of (Array.isArray(f.remediations) ? f.remediations : [])) {
    if (r.destinations !== undefined && !(Array.isArray(r.destinations) &&
        r.destinations.every((d) => typeof d === 'string' && d.trim() !== ''))) {
      throw new Error(`remediate.js: ${f.path}: remediation destinations must be an array of non-empty project-relative paths or absent, got ${JSON.stringify(r.destinations)}.`)
    }
  }
}

// Paths are compared after normalization: separators, '.', '..', repeated
// slashes, a relative path resolved against args.projectRoot when given, and
// case folded (two spellings of one file on a case-insensitive disk must not
// land in one wave; folding can only add a wave, never merge two writers).
const projectRoot = typeof input.projectRoot === 'string' && input.projectRoot !== '' ? input.projectRoot : null
function normPath(p) {
  let s = String(p).replace(/\\/g, '/')
  const absolute = /^([A-Za-z]:)?\//.test(s)
  if (!absolute && projectRoot) s = projectRoot.replace(/\\/g, '/') + '/' + s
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

// Size remediations keep every destination in the source's directory scope
// (claude-md-standards.md R-3, project-doc-standards.md PD-7, skill-standards.md
// 3.1). A size remedy chooses only the form -- inline, or a document the source
// references inside its scope -- never the directory; moving content to another
// directory is only a scoping finding's remedy. A Workflow script has no
// filesystem, so this guard applies the lexical part of the rule: the
// destination sits in the scope directory or below it, is no CLAUDE.md-family
// file, and is not under a directory whose CLAUDE.md this run names.
// scripts/check_content_loss.py snapshot, which both remediation paths run
// before the first edit, applies the full rule (any subdirectory holding its
// own CLAUDE.md). An out-of-scope size remediation throws before any agent is
// dispatched, in both fix modes, naming every offender.
const SIZE_TAXONOMIES = new Set(['F_hygiene_threshold', 'J_size_signal', 'J_hygiene_threshold'])
const SIZE_CRITERIA = new Set(['crp_size_signal', 'R-3', 'PD-7'])
const CLAUDE_NAMES = new Set(['claude.md', 'claude.local.md', 'agents.md'])
const SCOPE_OWNER_NAMES = new Set(['claude.md', 'claude.local.md', 'agents.md'])
const isSizeItem = (x) => x.size_target !== undefined || x.shortfall !== undefined ||
  SIZE_TAXONOMIES.has(x.taxonomy) || SIZE_CRITERIA.has(x.criterion)
const dirOf = (p) => { const i = p.lastIndexOf('/'); return i < 0 ? '' : p.slice(0, i) }
const baseOf = (p) => p.slice(p.lastIndexOf('/') + 1)
const isAbs = (p) => /^([A-Za-z]:)?[\\/]/.test(String(p))
const inDir = (d, scope) => d === scope || (scope === '' ? !(d === '..' || d.startsWith('../')) : d.startsWith(scope + '/'))
function scopeDirOf(target) { return dirOf(normPath(target)) }
const ownerDirs = input.perFile
  .map((f) => normPath(f.path))
  .filter((p) => SCOPE_OWNER_NAMES.has(baseOf(p)))
  .map(dirOf)
function sizeScopeViolation(target, dest) {
  if (!projectRoot && isAbs(target) !== isAbs(dest)) return 'cannot be compared with the target without args.projectRoot'
  const scope = scopeDirOf(target)
  const d = normPath(dest)
  if (CLAUDE_NAMES.has(baseOf(d))) return `it is a ${baseOf(String(dest).replace(/\\/g, '/'))} file, another directory's guidance and never a size destination`
  if (!inDir(dirOf(d), scope)) return `it is outside the source's directory scope (${scope === '' ? 'the project root' : scope + '/'})`
  const owner = ownerDirs.find((o) => o !== scope && inDir(o, scope) && inDir(dirOf(d), o))
  if (owner !== undefined) return `${owner}/ holds its own CLAUDE.md, so it is in that directory's scope`
  return null
}
const scopeRefusals = []
for (const f of input.perFile) {
  (Array.isArray(f.remediations) ? f.remediations : []).forEach((r, n) => {
    if (r.decision === 'skip' || !isSizeItem(r) || !Array.isArray(r.destinations)) return
    for (const dest of r.destinations) {
      const why = sizeScopeViolation(f.path, dest)
      if (why) scopeRefusals.push(`- ${f.path} remediation ${n + 1} (${r.criterion ?? '?'} / ${r.taxonomy ?? '?'}, line ${r.line ?? '?'}): destination ${dest}: ${why}`)
    }
  })
}
if (scopeRefusals.length > 0) {
  throw new Error(`remediate.js: size remediation(s) out of directory scope; nothing dispatched:\n${scopeRefusals.join('\n')}\nRule: a size remedy changes only the form (inline, or a document the source references inside its own directory scope) and never the directory. Moving content to another directory is only the remedy of a scoping finding with a cited cause (cohesion-principles.md), never part of a size plan; a destination over its own limit is its own finding, or the plan states a shortfall (claude-md-standards.md R-3, project-doc-standards.md PD-7, skill-standards.md 3.1).`)
}

// Drop files whose every remediation is a skip -- nothing to do, no lane needed.
const actionable = input.perFile.filter(
  (f) => Array.isArray(f.remediations) && f.remediations.some((r) => r.decision !== 'skip')
)

// Propose-only guard. args.fixMode comes from resolve_standards.py's
// `audit.fix_mode`. When it is "propose" the lane makes NO edit and dispatches NO
// agent: it returns the actionable items as proposals. This return sits before
// the first agent() call; the dispatch below is unreachable on this path.
if (input.fixMode === 'propose') {
  const proposed = actionable.map((f) => ({
    path: f.path,
    applied: 0,
    skipped: 0,
    failed: 0,
    actions: [],
    proposed: f.remediations.filter((r) => r.decision !== 'skip'),
  }))
  const proposedCount = proposed.reduce((n, f) => n + f.proposed.length, 0)
  log(`Propose-only (audit.fix_mode = propose) -- no edits made; ${proposedCount} remediation(s) across ${proposed.length} docs reported as proposals`)
  return { perFile: proposed, summary: { applied: 0, skipped: 0, failed: 0, proposed: proposedCount }, fixMode: 'propose', routes: laneRoutes() }
}

// A shortfall remediation is a size plan that cannot reach its target by
// relocation. It is NOT executable: it is reported
// in notExecuted and never dispatched, so no lane applies a partial plan as if it
// were complete. A file whose only remediations were shortfalls dispatches no lane.
const SHORTFALL_REASON = 'shortfall: the size plan cannot reach its target by relocation; reported, never dispatched (audit-lane-remediate.md, Size remediation target)'
const notExecuted = []
const runnable = []
for (const f of actionable) {
  const kept = []
  for (const r of f.remediations) {
    if (r.decision !== 'skip' && r.shortfall === true) {
      notExecuted.push({ path: f.path, remediation: r, reason: SHORTFALL_REASON })
    } else {
      kept.push(r)
    }
  }
  if (kept.some((r) => r.decision !== 'skip')) runnable.push({ ...f, remediations: kept })
}

// Write sets. A lane writes its target plus every destination its remediations name,
// compared after normPath (above).
const destinationsOf = (f) => f.remediations
  .filter((r) => r.decision !== 'skip' && Array.isArray(r.destinations))
  .flatMap((r) => r.destinations)
const writeKeys = (f) => new Set([f.path, ...destinationsOf(f)].map(normPath))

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

// The files a lane may write and, per remediation, the destinations and size
// target it carries -- rendered into the lane prompt so the lane sees the same
// write set the scheduler used.
function writeSetText(f) {
  const dests = [...new Set(destinationsOf(f))]
  return 'Files this lane may write: ' + f.path + ' (the target)' +
    (dests.length > 0 ? '; destinations: ' + dests.join(', ') : '; no destinations') +
    (projectRoot ? '. Destinations are project-relative to ' + projectRoot + '.' : '. Destinations are project-relative to the working directory.')
}
function itemWrites(r) {
  const out = []
  if (Array.isArray(r.destinations) && r.destinations.length > 0) out.push('   destinations: ' + r.destinations.join(', '))
  const t = r.size_target
  if (t && typeof t === 'object') {
    const parts = []
    if (typeof t.lines === 'number') parts.push('at most ' + t.lines + ' lines')
    if (typeof t.tokens === 'number') parts.push('at most ~' + t.tokens + ' tokens')
    if (typeof t.chars === 'number') parts.push('at most ' + t.chars + ' characters')
    if (parts.length > 0) out.push('   size target: ' + parts.join(', '))
  }
  return out.length > 0 ? '\n' + out.join('\n') : ''
}
const WRITE_RULES = `- WRITE SET: create or edit exactly the target and the destinations its items list, and no other file. A decision text (a refined instruction) cannot add a file outside that set; an item that needs a write outside it is recorded failed, with a note naming the file.
- EDIT, NEVER REWRITE: change an existing file only with Edit, on the block an item names. Never use Write on a file that already exists, the target included; Write is only for creating a destination that does not exist yet.
- NO UNLISTED EDITS: never shorten, reword, reorder or delete text that no item names. A size target is reached by the moves the items list, not by condensing other text; if the listed items do not reach it, apply them, state the resulting size in the note, and stop.
- MOVE PROTOCOL, for an item that relocates a block: (1) put the block into its destination without changing its meaning (Edit an existing destination, Write a new one); (2) Read the destination back and confirm the block is there; (3) only then replace the source block with the pointer line the item names. If step 2 cannot confirm the block, leave the source untouched and record the item failed. Read every file before you edit it: a lane in an earlier wave may have changed a destination.`

function lanePrompt(f) {
  return `You are ONE lane of a project-document remediation pass. Apply the decided edits to one target file and the destinations its items list. Do not audit, re-scan, or fix anything not listed here.

Target: ${f.path}
${writeSetText(f)}

Remediations (apply in order):
${f.remediations.map((r, i) => `${i + 1}. [${r.bucket} / taxonomy ${r.taxonomy} / ${r.criterion}${r.line != null ? ` @ line ${r.line}` : ''}]
   instruction: ${r.instruction}
   decision: ${r.decision}${itemWrites(r)}`).join('\n')}

Rules:
- decision "apply"  -> make the edit exactly as the instruction describes.
- decision "skip"   -> do nothing for that item; record status "skipped".
- any other decision text -> treat it as a refined instruction and apply THAT instead of the original.
- Some remediations are structural moves: fold-into-CLAUDE.md (C) appends the content to the named CLAUDE.md and deletes the standalone doc; move-into-skill (D) moves the file into the named skill's references/ folder; collapse-duplication (I) replaces duplicated prose with a pointer to the owning skill. The item lists the destination in its destinations. Graduate-to-skill (B) beyond a simple file move is NOT done here -- if the instruction asks for new-skill authoring, record status "skipped" with a note that it is routed to the md-domain author_skill lane.
${WRITE_RULES}
- Use the Read tool to load the file and every destination first, then Edit to make precise changes. Preserve surrounding formatting.
- If an edit cannot be applied safely (anchor not found, ambiguous, destination missing), record status "failed" with a short note rather than guessing.

Return a summary: counts of applied/skipped/failed and a per-item action list.`
}

phase('Remediate')
// The model and effort come from args.laneModels through laneAgent (the lane
// route above); nothing is inherited from the session and nothing is pinned here.
const results = new Array(runnable.length).fill(null)
for (let w = 0; w < waveCount; w++) {
  const members = runnable.map((f, i) => i).filter((i) => waveOf[i] === w)
  if (waveCount > 1) log(`Remediate wave ${w + 1}/${waveCount}: ${members.length} docs`)
  const waveResults = await laneParallel(members.map((i) => () =>
    laneAgent(runnable[i].path, lanePrompt(runnable[i]), {
      label: `fix:${runnable[i].path.replace(/\\/g, '/')}`,
      phase: 'Remediate',
      schema: FILE_RESULT_SCHEMA,
      // Apply mode edits files; a codex entry gets a workspace-write sandbox.
      access: 'write',
    }).then((r) => (r ? { ...r, path: runnable[i].path } : null))
  ))
  members.forEach((i, k) => { results[i] = waveResults[k] })
}

// Reconcile requested against returned. A lane that returned nothing (its
// route exhausted, or the agent died) is listed in missing and counted: its
// edits are unknown, and dropping it would read as a file with nothing to do.
const missing = runnable
  .filter((f, i) => !results[i])
  .map((f) => ({ path: f.path, reason: 'the lane returned no result (route exhausted or agent error); its edits are unknown -- inspect the file before re-running' }))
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
log(`Remediation across ${returned.length}/${runnable.length} docs in ${waveCount} wave(s) -- applied ${summary.applied}, skipped ${summary.skipped}, failed ${summary.failed}; ${missing.length} missing (no lane result), ${notExecuted.length} not executed (shortfall)`)

return { perFile: returned, summary, missing, notExecuted, routes: laneRoutes() }
