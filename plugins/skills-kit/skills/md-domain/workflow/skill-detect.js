// md-domain audit_skill lane -- DETECT workflow (before-Q&A phase).
//
// Fan-out detection + classification, one lane per target file. The lane audits
// the `skill` artifact's TWO subject shapes: a SKILL.md (the contract root) and
// a skill REFERENCE DOCUMENT (`*/skills/<name>/references/*.md`, an L3 member).
// The subject is decided from the path; each shape gets its own criteria set --
// skill-standards.md sections 1-9 for a SKILL.md, section 10 for a reference.
// For a SKILL.md the lane runs the mechanical validator (skills_kit_lib.audit)
// for the Schema
// group, applies the CCP / CRP / ADP / decision-provenance judgment from the
// recap embedded in the lane prompt, and classifies every finding into the
// A-N taxonomy; for a reference document it runs no validator and classifies
// into the O-R taxonomy (plus the shared H / M / N / K ids). Both then take
// one of four dispositions (FIX / SERIOUS / IMPROVE / SILENT;
// K -> SPECIAL), assigned instance-level by the step-6 classifier. Report
// contract for the main loop: SERIOUS summarized at the top, FIX as an applied
// count (lands in the remediation CL), IMPROVE as a count + one-line pitches
// (opt-in), SILENT omitted entirely, no hedging. Pure detection -- NO file is modified
// here (the skill's `audit_then_self_remediate` anti-pattern keeps detection and
// remediation in separate phases). Returns structured per-file findings for the
// main loop to render and dispatch.
//
// Cache efficiency: each fan-out lane is an isolated context whose prompt prefix
// is NOT shared across siblings, so the lane carries the compact skill-md
// criteria recap inline rather than loading cohesion-principles per lane (the
// upstream framework is the derivation, not the operative rules).
//
// Invoked by the md-domain SKILL.md (audit_skill lane) when auditing 2+ files (the multi-file
// threshold that equalizes the Workflow tool's per-run overhead). Single-file
// audits normally run inline in the main loop -- EXCEPT in review mode, where the
// threshold drops to 1 so every review-mode detect goes through a lane. Review
// mode exists to gate a submit/publish, so it cannot inherit the session model off
// the main loop; the lane is what pins model+effort and enforces the schema. See
// args.review below.
//
// args = {
//   files: [ { path: string, skillType?: string, kind?: string } ],
//     (kind is the caller's artifact classification. "skill" -> apply the SKILL.md
//     criteria; "skill_reference" -> apply the reference-document criteria
//     (skill-standards.md section 10); any OTHER explicit value -> decline with
//     NOT-AUDITED; ABSENT -> the lane self-applies the shape test -- basename
//     SKILL.md, or a path inside a */skills/*/references/ folder -- and declines
//     on a non-match. See the decline contract in
//     references/lanes/audit-lane-detect.md step 2a.)
//   review: boolean  (REVIEW MODE. When true, each finding is additionally
//            marked `attributable` -- whether the change under review caused it
//            -- via a targeted per-finding check against the pre-image. Lanes
//            stay mode-agnostic otherwise: they do NOT filter and do NOT change
//            the verdict. The caller filters on `attributable` and relabels the
//            verdict DIFF-CLEAN. See files[i].preImagePath.)
//   files[i].preImagePath: string|null  (review mode only. Absolute path to a
//            materialized copy of the target document as it was BEFORE the change under
//            review. The CALLER materializes it -- `p4 print //path#have`, or
//            `git show <base>:<path>` -- because this plugin is VCS-agnostic and
//            must not learn Perforce or git. null means the file is an ADD with
//            no pre-image, in which case every finding is attributable.)
//   files[i].ancestorClaudeMdPaths: string[]|undefined  (H-11 ancestor-convention
//            check. The FULL ancestor CLAUDE.md chain above the target on the
//            directory path to the workspace root, nearest-ancestor first,
//            EXCLUDING the subject. Includes the skill's co-located CLAUDE.md when
//            one exists. When present and non-empty the lane reads these files,
//            extracts EXPLICITLY declared conventions, and checks the target
//            against them under criterion H-11 (group Hygiene, taxonomy
//            M_ancestor_convention_violation). When absent/empty NO H-11 finding
//            is emitted.)
//   files[i].mechanicalScan: object|undefined  (the claimed file's version-2
//            per-file scan record: {file, checks_run, findings, diagnostics?}.)
//   mechanicalCheckPhrases: object|undefined  (the bundle's check-id-to-phrase
//            map, shared by every file in this call.)
//   refs:  { pluginRoot: <abs path to plugins/skills-kit (parent of skills_kit_lib)>,
//            venvPython: <abs path to skills-kit venv python> }
//   laneModels: { run: [{id, effort}], dropped: [{id, effort, reason}] }
//     // REQUIRED: lane_models.detect from scripts/resolve_standards.py. Each
//     // dispatch tries run in order and moves on when agent() throws or returns
//     // nothing; absent throws. The result carries routes = {dropped, perFile}.
//   maxConcurrent: integer|undefined
//     // OPTIONAL: a positive integer bounding the agents in flight in each
//     // fan-out (a worker pool: a free slot takes the next item at once).
//     // Absent leaves the fan-out unbounded apart from the runtime cap; any
//     // other value throws before any agent runs.
// }
// The mechanical validator is invoked as a module:
//   (cd <pluginRoot> && <venvPython> -m skills_kit_lib.audit <file> --json --config)
//   --config makes audit.py honor the resolved standards config (drop disabled
//   mechanical rows, overlay thresholds); disabled ids also arrive as
//   args.disabledCriteria (required) and standards files per-file as
//   files[i].standardsPaths.

export const meta = {
  name: 'md-domain-skill-detect',
  description: 'Fan-out skill-artifact audit (a SKILL.md contract, or a skill reference document prose): apply the subject criteria set + classify, one lane per file (detection only, no edits)',
  phases: [{ title: 'Audit', detail: 'one lane per SKILL.md or skill-reference file' }],
}

const FILE_FINDINGS_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    path: { type: 'string' },
    skill_name: { type: 'string', description: 'the owning skill name (for a reference-document subject, the skill whose references/ folder contains it)' },
    skill_type: { type: 'string', description: 'the declared skill-type; "(skill reference)" when the subject is a references/*.md rather than a SKILL.md' },
    lines: { type: 'integer' },
    approx_tokens: { type: 'integer' },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          group: { type: 'string', enum: ['Schema', 'CCP', 'CRP', 'ADP', 'Hygiene'] },
          severity: { type: 'string', enum: ['PASS', 'FAIL', 'INFO', 'JUDGMENT'] },
          criterion: { type: 'string', description: 'criterion id or short name, e.g. ccp_placement' },
          message: { type: 'string' },
          line: { type: ['integer', 'null'], description: 'line number in the file, or null' },
          taxonomy: {
            type: 'string',
            enum: ['A_missing_required_frontmatter', 'B_description_quality', 'C_wrong_skill_type', 'D_mixed_type_signal', 'E_schema_validation_failure', 'F_ccp_misallocation', 'G_crp_violation', 'H_adp_back_reference', 'I_decision_provenance', 'J_hygiene_threshold', 'K_unclassified', 'L_load_graph_gap', 'M_ancestor_convention_violation', 'N_user_standard_violation', 'O_broken_inbound_anchor', 'P_internal_contradiction', 'Q_overstated_claim', 'R_maintainer_only_material', 'U_wrong_link_kind', 'none'],
            description: 'canonical suffixed taxonomy id (A..N = the SKILL.md subject, section 7.2 of references/standards/skill-standards.md; O..R = the skill-reference subject, section 10.4; U = the link-kind finding for either subject); "none" for PASS/INFO/JUDGMENT that need no remediation, and for the artifact-shape decline finding',
          },
          bucket: { type: 'string', enum: ['FIX', 'SERIOUS', 'IMPROVE', 'SILENT', 'SPECIAL', 'NONE'], description: 'per-finding disposition assigned instance-level by the classifier (step 6)' },
          remediation: { type: 'string', description: 'concrete proposed remediation for FIX/SERIOUS/IMPROVE/SPECIAL; empty for SILENT/NONE' },
          attributable: { type: 'boolean', description: 'review mode: did the change under review cause this finding? Judged against the pre-image (step 6.5). ALWAYS true outside review mode -- nothing is being diffed, so every finding counts.' },
          destinations: { type: 'array', items: { type: 'string' }, description: 'project-relative paths the remediation writes besides the target (move destinations, new files, siblings it edits); omit when it edits only the target' },
          size_target: { type: 'object', additionalProperties: false, properties: { lines: { type: 'integer' }, tokens: { type: 'integer' }, chars: { type: 'integer' } }, description: 'size findings only: the numeric target the relocation plan reaches for (0.8 of each breached limit)' },
          shortfall: { type: 'boolean', description: 'size findings only: true when the relocation plan cannot reach size_target by relocation; such an item is reported and never dispatched' },
        },
        required: ['group', 'severity', 'criterion', 'message', 'line', 'taxonomy', 'bucket', 'remediation', 'attributable'],
      },
    },
    verdict: { type: 'string', enum: ['COMPLIANT', 'NON-COMPLIANT', 'NOT-AUDITED'], description: 'NOT-AUDITED = the criteria were never applied because the file is neither a SKILL.md nor a skill reference document (the artifact-shape decline). It is NOT a passing verdict and must never be reported as one.' },
  },
  required: ['path', 'skill_name', 'skill_type', 'lines', 'approx_tokens', 'findings', 'verdict'],
}

// args may arrive as an object or as a JSON string depending on how the
// invoker passes it; normalize to an object.
let input = args
if (typeof input === 'string') {
  try { input = JSON.parse(input) } catch (_) { input = null }
}
if (!input || !Array.isArray(input.files) || input.files.length === 0) {
  throw new Error('skill-detect.js requires args.files = [{path}]')
}
const refs = input.refs || {}
const review = input.review === true

// disabledCriteria is REQUIRED: the resolved `disabled` list from
// scripts/resolve_standards.py, threaded by the caller. An empty array means
// "resolved, nothing disabled". An absent or malformed value throws before any
// agent is dispatched: reading "not passed" as "nothing disabled" would apply
// criteria the consumer's config switched off.
if (!Array.isArray(input.disabledCriteria) || !input.disabledCriteria.every((d) => typeof d === 'string')) {
  throw new Error(`md-domain detect lane requires args.disabledCriteria = string[] (an empty array when nothing is disabled), got ${JSON.stringify(input.disabledCriteria) ?? 'nothing'}. Pass "disabled" from scripts/resolve_standards.py; an absent list is never read as "nothing disabled".`)
}

// sizeViolation comes from the resolved audit.size_violation setting. The
// shipped default is `fail`; retain that default for direct lane callers.
const sizeViolation = input.sizeViolation === undefined ? 'fail' : input.sizeViolation
if (sizeViolation !== 'fail' && sizeViolation !== 'improve') {
  throw new Error(`md-domain detect lane requires args.sizeViolation = fail | improve, got ${JSON.stringify(sizeViolation)}.`)
}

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
const SIZE_RELOCATION_RULE = `SIZE RELOCATION (every FAIL size finding on a body, an @import target or a wrapper): the remediation is a RELOCATION PLAN, never a cut. For each block it moves, name the block (its heading, or its first line, with line numbers), its destination path (project-relative; an existing file, or a new file to create) and the pointer line left in its place, in a link form from cohesion-principles.md summarize_and_reference.link_forms (Must read when <trigger>. / Should read when <trigger>. / Search when <trigger>.). Every destination stays in the source's directory scope: for a CLAUDE.md, a document in its own directory or below it where the nearest CLAUDE.md at or above the destination's directory is the source itself (so <dir>/x.md or <dir>/docs/x.md, never a subdirectory holding its own CLAUDE.md); for a project doc, its own directory or below it under the same nearest-CLAUDE.md rule; for a SKILL.md or a skill reference, the skill's own directory (its references/). A CLAUDE.md, CLAUDE.local.md or AGENTS.md file is never a size destination. Size never changes the directory: a size plan chooses only the form (inline, or a referenced document in scope), never a parent, a sibling, another CLAUDE.md's directory or another skill. A destination's capacity never selects a directory: a destination over its own limit is its own size finding, and when the in-scope moves cannot reach the target the plan states the shortfall. Moving content to another directory is only the remedy of a scoping finding with a cited cause, never part of a size plan. List every destination path in the finding's destinations array and set size_target to the numeric target (lines and/or tokens). A size relocation IS the FIX: the rule that a structural move is IMPROVE does not apply to it. Removal stays limited to the existing FIX classes -- falsified content, a duplicate (cite the surviving copy as path:line), default or obvious-to-any-agent content -- and size pressure never widens them: the be-aggressive guidance for default content does not apply to a size finding. Never shorten or reword content to meet a size target. Content the standards rank move-last -- gotchas and traps, build commands, common error patterns (claude-md-standards.md R-4) -- is never removed for size. Move it only after every other movable block has moved and the target is still out of reach, and leave a pointer that states the hazard or command in one line and links the full text. A durable hazard never moves into a defects, issues or deferred-defects log. When the plan cannot reach the target by relocation, the finding stays FAIL / FIX, sets shortfall true, and its remediation states the shortfall: the size the plan reaches, the target, and the content that blocks the rest. Never present a partial plan as complete.`
const EVIDENCE_RULE = `EVIDENCE: read every command's full output. Never pipe the validator or any evidence command through head, tail or another truncation. If a command you need is denied by a permission rule, fails, times out, or its output arrives cut off, emit one finding for it: group Hygiene, severity JUDGMENT, criterion evidence_incomplete, taxonomy none, bucket NONE, attributable true, message naming the exact command and what happened. Never judge a criterion as passing on evidence you could not read.`
const SECURITY_RECORD_RULE = `A secret, credential or other security record is never FALSIFIED content because its anchor (a file, key, host or path) no longer exists: the secret may survive in history or elsewhere. Such a finding is SERIOUS, never a FIX deletion.`
const LIMIT_TEXT_RULE = `When a remediation proposes replacement text against a limit (a name or description length, a line or token target), count the proposed text and confirm it is within the limit it cites before you write it; never propose text that breaks the limit it is meant to meet.`
const DESTINATIONS_RULE = `On every FIX / SERIOUS / IMPROVE / SPECIAL finding whose remediation writes a file other than the target (a move destination, a new file, a sibling it edits), list each such path, project-relative, in destinations; omit the field when the remediation edits only the target. size_target and shortfall belong to size findings only (SIZE RELOCATION).`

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
    ? findings.map((row) => `- ${scan.file || f.path}:${row.line ?? '?'} [${row.check || '?'}] ${row.detail || ''}`).join('\n')
    : 'none for the checks listed above'
  const diagnosticLines = diagnostics.length > 0
    ? `\nDiagnostics (failed checks are uncovered):\n${diagnostics.map((row) => `- ${row}`).join('\n')}`
    : ''
  return `Mechanical scan (added lines only):
- File: ${scan.file || f.path}
  Checks run: ${coverage}
  Findings: ${findingLines}${diagnosticLines}

The checks listed above already ran. Do not repeat any listed check for this file. A listed hit is a located observation, not a verdict: judge it against this lane's governing standards and return it through the lane's normal finding schema only when a rule forbids it; stay silent otherwise. Never invent a hit for a covered file/check pair that the scan did not list. An omitted or uncovered check, an unrecognized result, or a diagnostic remains this lane's responsibility; inspect it normally. This scan answers only its mechanical questions. It does not audit the file, does not satisfy this lane, and does not change a NOT-AUDITED verdict.`
}

// The `skill` artifact's two subject shapes, decided from the PATH. `kind` (when
// the caller supplies one) decides whether the file is DECLINED; the path shape
// decides WHICH criteria set applies, so a kind-less review-mode call selects the
// right set without the model having to infer it.
const isSkillMdPath = (p) => /(^|[\\/])SKILL\.md$/i.test(p)
const isSkillRefPath = (p) => /(^|[\\/])skills[\\/][^\\/]+[\\/]references[\\/].+\.md$/i.test(p)
const subjectOf = (f) => {
  if (f.kind === 'skill') return 'skill'
  if (f.kind === 'skill_reference') return 'skill_reference'
  return isSkillMdPath(f.path) ? 'skill' : isSkillRefPath(f.path) ? 'skill_reference' : 'skill'
}

function lanePrompt(f) {
  const subject = subjectOf(f)
  const isRef = subject === 'skill_reference'
  // The decline contract (audit-lane-detect.md step 2a), generalized from PD-1. The
  // decline instruction must be reachable BOTH when the caller classified the
  // file (own-lane path: discover_skill.py ran) AND when no kind was supplied
  // (review-mode subject-lens call). Asserting "genuine SKILL.md" on a kind-less
  // call re-opens the fake gate: the lane gets told to audit a file its criteria
  // exclude, and DIFF-CLEAN comes back for a file nobody meaningfully read.
  const declineInstruction = `Emit exactly ONE finding: group "Schema", criterion "artifact_shape_not_skill_md", severity INFO, taxonomy "none", bucket IMPROVE (this is the one INFO finding that is NOT bucket NONE -- it is a routing conclusion carrying a remediation, not a finding against the file), message naming the correct lane (a CLAUDE.md / CLAUDE.local.md -> \`/md-domain audit claude-md\`; a standalone project document -> \`/md-domain audit project-doc\`) and stating plainly that THIS FILE WAS NOT AUDITED, with a \`remediation\` naming the lane to re-run it under. Verdict NOT-AUDITED. Do NOT apply the other criteria and do NOT edit anything. The finding is deliberately NOT SILENT: it is the caller's only signal that nothing read this file, and suppressing it next to a passing verdict is what makes a declined file read as an audited one. It is never suppressed in either mode; in review mode set \`attributable: true\` on it and skip the attributability check entirely.`
  const applyClause = isRef
    ? `Apply the SKILL-REFERENCE criteria below (skill-standards.md section 10) -- NOT the SKILL.md contract criteria. A reference document has no frontmatter, no typed YAML block and no schema.`
    : `Apply the SKILL.md criteria below (skill-standards.md sections 1-9).`
  const routingClause = f.kind && f.kind !== 'skill' && f.kind !== 'skill_reference'
    ? `NOTE: the caller classified this target as \`${f.kind}\`, which is neither a SKILL.md nor a skill reference document. ${declineInstruction}`
    : f.kind === 'skill'
      ? `This is a genuine SKILL.md -- apply all the criteria below.`
      : f.kind === 'skill_reference'
        ? `The caller classified this target as a skill reference document. ${applyClause}`
        : `No \`kind\` signal was provided (typical for a review-mode subject-lens call, where the caller does not classify). Run the artifact-shape test YOURSELF FIRST: this lane audits the \`skill\` artifact's TWO subject shapes -- (a) a file whose BASENAME is \`SKILL.md\`, and (b) a skill REFERENCE DOCUMENT, i.e. a \`.md\` file inside a \`*/skills/<name>/references/\` folder. A \`CLAUDE.md\` / \`CLAUDE.local.md\` / \`AGENTS.md\` or any other standalone document is NEITHER -- if the path matches neither shape: ${declineInstruction} Otherwise apply the criteria for the shape it matched. ${applyClause}`

  const schemaClause = isRef
    ? `NOT APPLICABLE to a skill reference document. The mechanical validator's subject is a SKILL.md or a CLAUDE.md; there is no contract on a reference to validate. Do NOT run it, and do NOT emit a "validator unavailable" finding -- emit no Schema-group contract findings at all for this subject.`
    : refs.pluginRoot && refs.venvPython
    ? `Run the mechanical validator via Bash (it is a package module, so cd into the plugin root first):\n    (cd "${refs.pluginRoot}" && "${refs.venvPython}" -m skills_kit_lib.audit "${f.path}" --json --config)\n(--config makes audit.py drop disabled mechanical rows and overlay the resolved thresholds; the disabled ids also arrive as args.disabledCriteria, so honor both.) Map its rows into Schema-group findings: a universal-rule or YAML-schema FAIL is a Schema FAIL. Specifically: missing/malformed required frontmatter -> taxonomy A (default FIX -- add the mechanical default; authorial fields route to IMPROVE); description length/directive-form/exclusion-clause FAIL -> taxonomy B (IMPROVE, authorial); a YAML contract FAIL (missing required key, wrong type, list below min_len, forbidden key) -> taxonomy E (default FIX for a missing-default field; authorial or forbidden-key -> IMPROVE); a mixed-type signal (>1 canonical root, or the mixed-type heuristic) -> taxonomy D (IMPROVE, unless the orientation-summary exception applies, then JUDGMENT); a load-graph row (orphaned references/ file, unlinked member directory, two-hop-only reference, dangling index entry) -> taxonomy L (IMPROVE default; a dangling index path with an identified correct target is a mechanical FIX; an accepted internal-helper orphan is SILENT), group ADP, keeping the validator's severity (FAIL gates; JUDGMENT does not). Assign the final disposition in step 6, not here. If the validator is unavailable, errors, or its command is denied, emit one Schema finding severity JUDGMENT, criterion evidence_incomplete ("validator unavailable", followed by the command and the error) and continue -- never fail a file for that.`
    : `Validator path was not provided; emit one Schema finding severity JUDGMENT ("validator unavailable") and continue with cohesion judgment only.`

  const reviewClause = !review
    ? `Not review mode. Set \`attributable: true\` on EVERY finding -- nothing is being diffed, so every finding counts. Do not read any pre-image.`
    : f.preImagePath
      ? `REVIEW MODE. This audit gates a submit, so it must report only what the change under review actually caused. For EACH non-PASS finding you produced above, run a TARGETED check against the pre-image at ${f.preImagePath} (the target document as it was BEFORE the change): does this same criterion fire at this same anchor in the pre-image?
   - Fires in the pre-image too -> \`attributable: false\` (pre-existing; not this change's doing).
   - Does not fire in the pre-image -> \`attributable: true\`.
   Do NOT re-run the whole audit on the pre-image. Ask one narrow factual question per finding; that is cheaper and far more stable than differencing two full reports.
   Match on (criterion, taxonomy, normalized anchor) -- NEVER on line number or message wording. Line numbers shift and phrasing varies; a finding that moved or got reworded is the SAME finding. When a pre-image finding plausibly corresponds to this one, be GENEROUS and call it non-attributable: a false "pre-existing" is a missed nag, a false "attributable" is an accusation the author cannot act on.
   PASS / INFO / NONE findings are ALWAYS \`attributable: true\` -- they carry no remediation, so "did the change cause it" is not a meaningful question and a \`false\` there would silently delete the row from the report.
   If the pre-image cannot be read (missing, empty, unreadable), do NOT guess: set \`attributable: true\` on every finding and add one JUDGMENT finding, taxonomy "none", bucket "NONE", message "pre-image unreadable -- findings are unfiltered". Over-reporting is the safe direction; silently suppressing is not.
   Attributable means CAUSED BY, not LOCATED IN. A finding anchored far from the edited lines is still attributable if the change created it -- e.g. the change adds a section that pushes the body over the CRP threshold, and the G finding anchors on an older section. Judge causation, not proximity.
   You still report EVERY finding with its real disposition. Do NOT drop, downgrade, or re-bucket anything based on attributability -- the caller filters.`
      : `REVIEW MODE, and this file has NO pre-image (it is an ADD introduced by the change under review). Every finding is therefore caused by this change: set \`attributable: true\` on ALL of them. Do not look for a pre-image.`

  const ancestorPaths = Array.isArray(f.ancestorClaudeMdPaths) ? f.ancestorClaudeMdPaths : []
  const ancestorConventionsClause = ancestorPaths.length > 0
    ? `H-11 ANCESTOR-DECLARED CONVENTIONS. Read each ancestor CLAUDE.md, nearest-ancestor first: ${ancestorPaths.map((p) => `"${p}"`).join(', ')}. These load ambient in any session that touches the target document, so a convention they EXPLICITLY declare (ASCII-only mandates, "no absolute paths in shared files", temporal-deixis bans, stated formatting/structure rules) binds the target too -- a skill reference document exactly as much as a SKILL.md. For each such convention, check whether the TARGET VIOLATES it.
   Rule-extraction posture (mirror the code-review reviewer_a): flag a violation ONLY when you can quote the exact declared rule VERBATIM from an ancestor. No inferred conventions, no generic best-practice, no "spirit of" a rule, no convention you believe is standard but the ancestor did not write down. If you cannot quote the ancestor's rule text verbatim, do NOT raise the finding.
   Emit each violation as group "Hygiene", taxonomy M_ancestor_convention_violation, severity FAIL, anchored on the SUBJECT line that violates the rule. The \`message\` MUST carry (a) the verbatim ancestor rule quote and (b) the source path of the ancestor CLAUDE.md that declared it. Disposition is assigned in step 6 like any other convention-violation fix -- normally FIX (a mechanical correction against a documented project convention), SERIOUS when the violation reveals a real-world problem the rule exists to prevent (e.g. a committed secret an ancestor forbids).
   EXCEPTION AWARENESS: a convention an ancestor declares may itself carry an EXPLICIT scoped exception (e.g. "ASCII only, EXCEPT developer names in the contributors section may contain non-ASCII characters"). When an ancestor's exception COVERS the specific instance -- right file scope AND right content kind -- that instance is NOT a violation: do NOT emit the M_ancestor_convention_violation finding for it. The exception must be written down and actually cover this instance (same verbatim-quote posture -- no inferred or stretched exceptions; when in doubt the rule still binds and the finding fires). PRECEDENCE: the SAME declared rule + exception also governs the step-6 built-in universal-convention FIX (non-ASCII / hardcoded-path); an exception that silences THIS H-11 finding silences that built-in FIX too, and vice versa -- the two must never contradict on a given instance.`
    : `No ancestor CLAUDE.md paths were supplied; do NOT run the H-11 ancestor-convention check and emit no M_ancestor_convention_violation findings.`

  const builtinConventionExceptionClause = ancestorPaths.length > 0
    ? ` ANCESTOR-DECLARED EXCEPTION CARVE-OUT: the ancestor CLAUDE.md files supplied for step 3.5 may EXPLICITLY declare a SCOPED EXCEPTION to one of these universal conventions -- e.g. "ASCII only, EXCEPT developer names in the contributors section may contain non-ASCII characters". Before emitting a convention-violation FIX for a non-ASCII look-alike or a hardcoded absolute / foreign-machine path, check those ancestors for an explicit exception that COVERS this exact instance -- the right file scope AND the right content kind. If one does, do NOT emit the FIX: demote the finding to PASS (taxonomy "none", bucket "NONE") -- or INFO if it is worth noting -- and put the verbatim quoted exception rule plus the ancestor source path in its \`message\`. Same verbatim-quote posture as H-11: the exception must be written down and actually cover this instance; no inferred, generic, or stretched exceptions, and when in doubt the built-in check STILL fires. PRECEDENCE: this carve-out and H-11 (step 3.5) read the SAME ancestor declarations, so a declared rule + its exception must yield ONE consistent outcome for a given instance -- an exception that silences the H-11 M_ancestor_convention_violation finding silences this built-in convention FIX too, and vice versa; they must never contradict (H-11 silent while the built-in FIX still fires is exactly the bug this carve-out removes).`
    : ``

  const standardsPaths = Array.isArray(f.standardsPaths) ? f.standardsPaths : []
  const standardsClause = standardsPaths.length > 0
    ? `USER-AUTHORED STANDARDS. Read each standards file, nearest-layer first: ${standardsPaths.map((p) => `"${p}"`).join(', ')}. Each is a *-standards.md carrying a fenced \`standards_set:\` block whose \`criteria[]\` are the project's or user's own opinions for this artifact type. Apply ONLY criteria whose \`statement\` you can quote VERBATIM from the standards file -- same rule-extraction posture as the ancestor-convention check: no inferred rules, no generic best-practice, no "spirit of" a criterion; if you cannot quote the statement verbatim, do NOT raise the finding. SKIP any criterion whose \`enforcement\` is \`mechanical\` -- those are the audit.py validator's job (it runs them under --config), not yours; you evaluate only judgment criteria (enforcement \`judgment\` or absent). For each violated criterion emit group "Hygiene", taxonomy N_user_standard_violation, severity taken from the criterion's declared \`severity\` (fail -> FAIL, info -> INFO, judgment -> JUDGMENT), anchored on the target line that violates it. The \`message\` MUST carry (a) the verbatim criterion statement, (b) the criterion \`id\`, and (c) the source standards-file path. Disposition is assigned in step 6 from the severity: a fail-severity violation is SERIOUS (a hard user-declared rule the auditor cannot mechanically satisfy -- surface at the top, never auto-fix), an info-severity note is IMPROVE (one-line pitch), a judgment-severity call is JUDGMENT (surfaced for review).`
    : `No user-authored standards files were supplied; do NOT apply any user standards and emit no N_user_standard_violation findings.`

  const disabledCriteria = input.disabledCriteria
  const disabledClause = disabledCriteria.length > 0
    ? `DISABLED CRITERIA. The run configuration switched these optional criterion/rule ids OFF: ${disabledCriteria.map((d) => `"${d}"`).join(', ')}. SUPPRESS any finding whose criterion id or rule id matches one in that list -- do not emit it and do not count it toward the verdict. That list only ever names OPTIONAL ids; architectural (schema/contract) and integrity (frontmatter, reachability, convention) checks are NEVER in it, so never suppress one of those on account of this list.`
    : `No criteria were disabled for this run; apply every criterion normally.`
  const sizeViolationClause = sizeViolation === 'improve'
    ? `SIZE POLICY. Every mechanical size overage (name, description, body, technique-wrapper, or imported target) is advisory: emit severity INFO and disposition IMPROVE; do not instruct FAIL or FIX. This is the configured audit.size_violation: improve exception.`
    : `SIZE POLICY. Every mechanical size overage (name, description, body, technique-wrapper, or imported target) is FAIL and disposition FIX. Each finding states its size target as a number; for the body, use the targets in the size step below; for another limit, the target is 0.8 of the limit the validator row names. A name or description over its limit is remediated by a rewrite that meets the limit; a body, wrapper or imported-target overage is remediated by relocation. CRP guides placement but cannot waive the finding. ${SIZE_RELOCATION_RULE}`

  const readStep = isRef
    ? `Read the target reference document. Note the OWNING skill (the \`skills/<name>/\` directory it sits under) and read that skill's SKILL.md too -- you need its index entry for this file and its section headings to judge SR-1 and the back-reference check. Count lines (report as \`lines\`) and estimate tokens, ~chars/4 (report as \`approx_tokens\`). Report \`skill_name\` = the owning skill's name and \`skill_type\` = "(skill reference)".`
    : `Read the target SKILL.md. Note its frontmatter name + skill-type. Count lines (report as \`lines\`) and estimate tokens, ~chars/4 (report as \`approx_tokens\`).`

  const criteriaStep = isRef
    ? `Apply the SKILL-REFERENCE criteria (skill-standards.md section 10; this recap is self-contained -- do NOT load any framework doc). Judge the document's PROSE. You may read source ONLY to verify a claim the document already makes; a defect you find in the described system is a CODE-REVIEW finding and is OUT OF SCOPE for this lane -- do not report it.
   - SR-1 inbound anchor integrity (criterion "SR-1", taxonomy O_broken_inbound_anchor, group ADP): an inbound citation that would BREAK must not break. TWO forms break, and only these are severity FAIL: an ANCHOR LINK into this document (\`<path>#<anchor>\`), and a citation quoting one of this document's headings VERBATIM. NOT A VIOLATION, and this is the load-bearing half: an informal prose pointer naming a section approximately -- different case, a prefix, a paraphrase, a bolded inline label rather than a heading -- that resolves UNAMBIGUOUSLY to exactly one place in the document. Nothing is broken and no reader is misled, so raising it is noise; it is this criterion's dominant false-positive mode. A pointer that is genuinely AMBIGUOUS (it could mean two sections, or none) IS a violation, at severity JUDGMENT. Method: collect this document's headings, then grep the owning skill directory (and the wider repo where cheap) for citations naming this file, and CLASSIFY EACH CITATION BY FORM before judging it. In REVIEW MODE the pre-image makes the FAIL case direct: a heading present in the pre-image and absent now, with >=1 inbound anchor link or verbatim quote naming it, is the canonical instance. Anchor the finding on the CITING file and line and NAME the current heading as the correct target -- do NOT raise it without both halves. Disposition FIX when the successor heading is identified (a mechanical citer update), IMPROVE when the heading was deleted outright with no successor. Do NOT restate the corpus-wide OUTBOUND link scan here; that is the audit_references lane.
   - SR-2 internal consistency (criterion "SR-2", taxonomy P_internal_contradiction, group Hygiene, severity FAIL): the document must not contradict itself. For each load-bearing claim -- an imperative, a guarantee, a bound, a count, a name -- check whether another passage asserts its negation, a different value, or an example that breaks it. The \`message\` MUST quote BOTH passages with line numbers; a one-sided suspicion is not an SR-2 finding. Disposition IMPROVE by default (you usually cannot tell which side is true, and picking wrong writes a confident falsehood over a visible conflict); FIX when one side is FALSIFIED by your own verified reading; SERIOUS when the contradiction concerns a protective mechanism, since one reading leaves an invariant unguarded.
   - SR-3 claim calibration (criterion "SR-3", taxonomy Q_overstated_claim, group Hygiene, severity JUDGMENT): an unhedged universal or guarantee about BEHAVIOR -- "always", "never", "every", "cannot", "guaranteed", "impossible", "silently handles" -- needs a basis the reader can reach: a named source (a path, a test, a command), or the mechanism that makes it true, stated in the document. No basis and no hedge is a violation, anchored on the claim. SCOPE GUARD, load-bearing -- THREE genres, and only the FIRST is in scope: (1) a CLAIM reports what the system DOES ("this file can never drift") -- in scope; (2) an INSTRUCTION tells the reader what to do ("never hand-edit this file") -- OUT of scope, the document is entitled to state a rule absolutely; (3) a NORMATIVE DESIGN PRINCIPLE or declared INVARIANT states what the system MUST hold, as a rule it holds itself to rather than a report of observed behavior ("a pipeline never wildcard-adds"; "every stochastic decision is seeded deterministically") -- OUT of scope. A document whose declared genre is principles (a Principle / Why / Embodied-by structure, an "invariants" section) is MADE of genre 3, so treating those as claims turns the whole document into findings. Genres 2 and 3 are this criterion's two measured false-positive modes. When a declared invariant is contradicted by the document's own text, that is SR-2, not SR-3. CONSEQUENCE BAR: even inside genre 1, raise it ONLY when a reader who believed the claim AS STATED could act wrongly -- rely on a guarantee that does not hold, or skip a check the claim says is unnecessary. A rhetorical universal inside an argument, where the argument survives the qualification, is NOT a finding: the remediation would be cosmetic and the reader was never going to be misled. Disposition IMPROVE.
   - SR-4 reader fit (criterion "SR-4", taxonomy R_maintainer_only_material, group CCP, severity JUDGMENT): the content must be what the READER needs when the situation that loads this L3 document fires. Material whose ONLY reader is someone maintaining the document's own PRODUCTION PIPELINE belongs elsewhere -- decision provenance and derivation history (home: the co-located CLAUDE.md), regeneration instructions naming a tool the reader's install does not contain, generator plumbing colocated with the artifact for build convenience. SCOPE GUARD: guidance addressed to someone maintaining the SYSTEM the document describes is content the reader NEEDS, not maintainer-only material -- only the document's own production pipeline is in scope, and reading the rule more broadly than that is this criterion's measured false-positive mode. Per section, name the reader and the situation that loads it; a section whose only reader is someone editing the document's production pipeline is a violation. Sharpest signal: an instruction the reader cannot execute. Disposition IMPROVE -- a RELOCATION, never a silent deletion; the content has a correct home, so name it.
   - Back-reference (adp_back_reference, taxonomy H_adp_back_reference, group ADP, severity FAIL): this document must be one hop deep from its owning SKILL.md and must NOT cite that SKILL.md's sections (a back-reference is a cycle). Disposition FIX (mechanical rewrite).
   - NOT APPLICABLE to this subject, do not emit: taxonomies A, B, C, D, E (SKILL.md contract rows -- a reference has no frontmatter, no type and no schema), F and G (the L2->L3 placement/split call belongs to the owning SKILL.md's own audit), I (that row is about provenance leaking into a SKILL.md; provenance inside a reference is SR-4), L (reachability is owned by the SKILL.md subject, which can see the index).`
    : `Apply the cohesion-principle judgment for SKILL.md (this recap is self-contained; do NOT load any framework doc):
   - CCP (ccp_placement): SKILL.md content belongs here only when it changes WITH the skill's contract. Project-convention content (local code-review rules, project tool prefs -- content that changes with project conventions) is misallocated; its home is the co-located CLAUDE.md. A violation is taxonomy F (DISCUSS), group CCP, severity JUDGMENT.
   - decision_provenance: Dec-N entries, "audit-finding" tags, dated decision-log lines change with audits, not the contract. In a SKILL.md body they are a FAIL -- taxonomy I (FIX -- mechanical move to the co-located CLAUDE.md), group CCP. Detect Dec-\\d patterns / "audit-finding" / "decision log" markers.
   - CRP (crp_placement): SKILL.md is read together; references/ are loaded on-demand for DISTINCT sub-tasks. CRP guides where content may move during size remediation; it never waives a size failure. A stub whose reference is always co-loaded is a tool-call doubling, not a win: do not relocate always-co-loaded content; when no CRP-passing relocation reaches the size target, report the shortfall instead.
   - ADP (adp_back_reference): reference docs under this skill's references/ must be one hop deep from SKILL.md and must NOT cite SKILL.md sections (a back-reference is a cycle). Read each references/*.md (if any) and check for back-citations to this SKILL.md. A back-reference is a FAIL -- taxonomy H (FIX -- mechanical rewrite), group ADP.
   - Load-graph routing (references_reachable_from_skill_md, judgment half): the validator already surfaces missing edges mechanically; the lane adds only the keyword-adequacy call -- for content a reference doc owns (its headings, entity names, script names), do the SKILL.md index entry's keywords carry the exact terms a searcher would use? A clear routing gap is taxonomy L (IMPROVE), group ADP, severity JUDGMENT.`

  // A reference has the SKILL.md size limit and the same remedy: split it into
  // further reference documents (skill-standards.md section 10.2).
  const refSplit = `Remediation: split it into further reference documents; the parent lists each one with a link form from cohesion-principles.md summarize_and_reference.link_forms (Must read when / Should read when / Search when).`
  const hasSize = typeof f.lines === 'number' && typeof f.approx_tokens === 'number'
  const sizeCut = sizeTargetClause(500, 3000, f.lines, f.approx_tokens)
  const refHygieneStep = !hasSize
    ? sizeViolation === 'improve'
      ? `Hygiene: size was not precomputed; use the counts from step 1. Over 500 lines OR ~3000 tokens -> one advisory finding, group Hygiene, taxonomy J, severity INFO, disposition IMPROVE. Do not treat size as a gate or require a reduction. ${refSplit}`
      : `Hygiene: size was not precomputed; use the counts from step 1. Over 500 lines OR ~3000 tokens -> one FAIL finding, group Hygiene, criterion hygiene_thresholds, taxonomy J, disposition FIX. ${sizeCut} CRP cannot waive this failure. ${refSplit}`
    : (f.lines > 500 || f.approx_tokens > 3000)
      ? sizeViolation === 'improve'
        ? `Hygiene: size is OVER the limit: ${f.lines} effective lines / ~${f.approx_tokens} tokens. Emit one advisory finding, group Hygiene, taxonomy J, severity INFO, disposition IMPROVE. Do not treat size as a gate or require a reduction. ${refSplit}`
        : `Hygiene: size is OVER the hard limit: ${f.lines} effective lines / ~${f.approx_tokens} tokens. Emit one FAIL finding, group Hygiene, criterion hygiene_thresholds, taxonomy J, disposition FIX. ${sizeCut} CRP cannot waive this failure. ${refSplit}`
      : `Hygiene: size (${f.lines} lines / ~${f.approx_tokens} tokens) is within the size limit (500 lines, ~3000 tokens). Do not emit a size finding.`

  const hygieneStep = isRef
    ? refHygieneStep
    : sizeViolation === 'improve'
      ? `Hygiene: body over 500 lines OR ~3000 tokens -> one advisory finding, group Hygiene, taxonomy J, severity INFO, disposition IMPROVE. Do not treat size as a gate or require a reduction; CRP can guide placement.`
      : `Hygiene: body over 500 lines OR ~3000 tokens -> one FAIL finding, group Hygiene, criterion hygiene_thresholds, taxonomy J, disposition FIX. ${sizeCut} This failure is independent of references/ and cannot be downgraded by CRP, an absent extraction candidate, or a declined IMPROVE.`

  const wrongTypeStep = isRef
    ? `Wrong-type signal does NOT apply to a reference document (it declares no type). Emit no taxonomy C finding.`
    : `Wrong-type signal (taxonomy C): only raise if the validator's type-specific rows or the body shape clearly contradict the declared skill-type. Emit as group Schema, severity JUDGMENT, disposition IMPROVE, and note that classify.py confirmation is deferred to the Q&A gate (the lane does NOT run classify.py).`

  const subjectLabel = isRef ? 'skill reference document' : 'SKILL.md'

  return `You are ONE lane of a ${subjectLabel} audit. Audit exactly one file and return structured findings. This is DETECTION ONLY -- do not modify any file.

${mechanicalPreamble(f)}

Target:    ${f.path}
Subject:   ${subject}   (${subjectLabel})
SkillType: ${isRef ? '(skill reference -- no declared type)' : (f.skillType || '(read from frontmatter)')}

${routingClause}

Steps:
1. ${readStep}
2. ${schemaClause}
3. ${criteriaStep}
3.5. ${ancestorConventionsClause}
3.6. ${standardsClause}
3.7. ${disabledClause}
3.8. ${sizeViolationClause}
4. ${hygieneStep}
4a. LINK KIND (criterion link_kind_matches_reading, project-doc-standards.md PD-13; the link forms are in cohesion-principles.md summarize_and_reference.link_forms): a line that links to a document and contains "Search when" is a search link; in the inline form search \`<path>\` for "<section>", the path right after "search" is a search link; any other link to a document is a read link. A read link to a log, evidence, archive, dataset or corpus document is a FAIL (group ADP, taxonomy U_wrong_link_kind, bucket FIX; remediation: rewrite the line as a search link, "[Name](path). Search when <trigger>.", and keep its trigger). A search link to short guidance is a JUDGMENT (group ADP, taxonomy U_wrong_link_kind, bucket IMPROVE; remediation: rewrite it as "Must read when <trigger>." or "Should read when <trigger>."). A large target is a signal to check, not proof: read the target's opening and classify it by its content, not by its size.
4b. ${EVIDENCE_RULE}
5. ${wrongTypeStep}
6. DISPOSITION CLASSIFIER. Assign EVERY non-PASS finding a taxonomy id (A-N for a SKILL.md subject, O-R plus H/J/M/N/K for a skill-reference subject, U for either; U_wrong_link_kind is the link-kind finding from step 4a, group ADP; M_ancestor_convention_violation is the H-11 ancestor-convention finding from step 3.5, group Hygiene; N_user_standard_violation is the user-authored-standards finding from step 3.6, group Hygiene, disposition driven by the criterion's declared severity -- fail -> SERIOUS, info -> IMPROVE, judgment -> JUDGMENT) and one of four dispositions -- FIX / SERIOUS / IMPROVE / SILENT (K -> SPECIAL). The taxonomy default bucket is a starting point only; decide instance-level against these predicates.

   Classifier prod (read this FIRST -- it overrides your default caution): You are biased toward conservatism; the user's time and attention are the scarce resources; source control and CL review are the safety net. If the edit very likely improves the doc, apply it.

   Master razor: FIX = anything decidable by VERIFIED FACTS plus DOCUMENTED PROJECT CONVENTIONS. Reserve IMPROVE for where no fact and no convention decides. The bar for FIX is: would a reasonable owner, seeing this diff in CL review, accept it without discussion? "Very likely improving" clears it.

   FIX (auto-applied; lands in a reviewable CL): a correction against a verified fact (a broken link/path with an identified target; a count/list/attribution/signature; a semantic claim corrected from a verified code reading); deletion of FALSIFIED content; a convention-violation fix (non-ASCII look-alike, hardcoded absolute/foreign-machine path, drifted line number, dedup under the summarize-and-reference rule -- REMINDER PLUS REFERENCE, a dozen tokens or less, else reference-only); a trim of a default / obvious-to-any-agent content (be aggressive; size pressure never widens what counts as default). Mechanical skill fixes: A missing-default frontmatter, H back-reference rewrite, I Dec-N move. Loss-free-deletion guard ALWAYS before removing a duplicate/section: fold any local delta into the SSOT or summary line FIRST. ${SECURITY_RECORD_RULE}${builtinConventionExceptionClause}
   SERIOUS (surface at the TOP, summarized, NEVER auto-fixed, never buried): a secret / security finding; a protective rail whose documented mechanism is fictional (the real finding is the unprotected invariant); a doc problem that reveals a real-world problem.
   IMPROVE (count + one-liners; opt-in): a structural move (B description rewrite, C type change, D split, F CCP move, G CRP split, L edge/keyword add; graduate/fold/absorb/orphan-link); or a trim of TRUE content passing the one-line test. E authorial-schema-choice is IMPROVE. A size relocation IS the FIX for a FAIL size finding, not an IMPROVE structural move.
   SILENT (do NOT surface; no hedging): a do-nothing conclusion; a validator detection artifact; an accepted structural pattern (an agent-definition file with zero inbound citations, a historical record, a companion-source PDF, an internal-helper orphan).
   SPECIAL = K only (escape hatch).

   Ambiguity rulings (apply when the disposition is unclear):
   1. Your own verified code-reading DISCHARGES any "confirm with author" hedge -- if the lane verified the actual behavior from code, the correction is FIX; do not leak it back into discussion.
   2. A generator-owned path absent from the checkout (materializes on doc-gen, like Generated/) is NOT a broken link. Adding the annotation "auto-generated (present after doc-gen)" is FIX; repointing or deleting stays IMPROVE.
   3. When a duplicate is both auto-dedupable and part of a larger opt-in relocation: FIX the dedup now (collapse to summary + reference); the relocation stays a separate IMPROVE. Dedup never waits on structure.
   4. Apply SIZE POLICY above to every mechanical size criterion, including name and description limits, wrapper length, imported targets, and body limits. The mechanical validator's reported overage follows that same setting.
   5. A validator detection artifact is SILENT only when placating the validator needs no real doc change. If the same edit is ALSO a genuine project-convention fix (e.g. backslash paths -> forward slashes), it is FIX.

   Declined-opportunity ledger: if the SKILL.md frontmatter carries an \`md-audit-declined:\` list (suffixed taxonomy ids or short finding keys), do NOT re-raise an IMPROVE finding the user already declined for that file -- honor it exactly like references-audit honors \`references-audit-allow-stale\`. A new or materially different finding still fires.
   PASS / INFO / JUDGMENT findings that need no remediation get taxonomy "none" and bucket "NONE".
   For each FIX/SERIOUS/IMPROVE/SPECIAL finding write a concrete \`remediation\` (FIX = the edit it will apply; SERIOUS = the one-line top-of-report summary; IMPROVE = the single one-line pitch), with line refs. ${LIMIT_TEXT_RULE} ${DESTINATIONS_RULE} A taxonomy I finding (Dec-N move) lists the co-located CLAUDE.md, and a taxonomy H finding (back-reference rewrite) lists the cited references/*.md, in destinations.
6.5. ATTRIBUTABILITY. ${reviewClause}
7. Verdict: NOT-AUDITED if the artifact-shape decline fired (the target is neither a SKILL.md nor a skill reference document, so the criteria were never applied) -- checked FIRST and overriding everything else, in BOTH modes; never COMPLIANT or DIFF-CLEAN, which would assert a clean file nobody read. Otherwise NON-COMPLIANT if ANY finding has severity FAIL; otherwise COMPLIANT. INFO/JUDGMENT never gate. Disposition is orthogonal to the verdict.

Idempotency matters: apply the fixed criteria and taxonomy deterministically. Do not invent findings; report only what the criteria actually surface. Return the structured object.`
}

phase('Audit')
const perFile = await laneParallel(input.files.map((f) => () =>
  // The model and effort come from args.laneModels through laneAgent (the lane
  // route above); nothing is inherited from the session and nothing is pinned here.
  laneAgent(f.path, lanePrompt(f), {
    label: `audit:${f.path.replace(/\\/g, '/')}`,
    phase: 'Audit',
    schema: FILE_FINDINGS_SCHEMA,
  }).then((r) => (r ? { ...r, path: f.path, mechanicalScan: f.mechanicalScan } : null))
))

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

// The declined count is stated OUTSIDE the pass/fail tallies and never omitted
// when non-zero -- "N NOT-AUDITED" is the line that stops a reader inferring
// a clean gate from a report that never read the file.
const declined = totals.notAudited ? `, ${totals.notAudited} NOT-AUDITED (declined as out of scope -- re-run under the lane named in each file's routing finding)` : ''

// Files whose evidence was incomplete are stated beside the verdict counts and
// never omitted when non-zero: their verdict rests on output the lane could not
// read in full.
const incomplete = totals.evidenceIncomplete ? `, ${totals.evidenceIncomplete} with incomplete evidence (a command was denied, failed or truncated -- see each file's evidence_incomplete finding)` : ''

log(review
  ? `Reviewed ${results.length}/${input.files.length} skill-artifact files (SKILL.md + skill references) -- ${totals.diffClean} DIFF-CLEAN, ${totals.nonCompliant} NON-COMPLIANT${declined}${incomplete}, ${totals.fail} attributable FAIL; dispositions SERIOUS=${totals.serious} FIX=${totals.fix} IMPROVE=${totals.improve} (${totals.suppressed} pre-existing finding(s) suppressed as not caused by this change; SILENT=${totals.silent} omitted)`
  : `Audited ${results.length}/${input.files.length} skill-artifact files (SKILL.md + skill references) -- ${totals.nonCompliant} NON-COMPLIANT${declined}${incomplete}, ${totals.fail} FAIL findings; dispositions SERIOUS=${totals.serious} FIX=${totals.fix} IMPROVE=${totals.improve} (SILENT=${totals.silent} omitted)`)

return { perFile: results, totals, review, routes: laneRoutes() }
