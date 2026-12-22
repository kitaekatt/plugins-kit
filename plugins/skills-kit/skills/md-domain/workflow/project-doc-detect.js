// md-domain audit_project_doc lane -- DETECT workflow (before-Q&A phase).
//
// Fan-out detection + classification, one lane per target project document. Each
// lane reads the doc, loads the SINGLE self-contained audit-criteria doc, applies
// the cohesion-principles project_reference_md role criteria using the mechanical
// signals discover_project_doc.py already computed (orphan = inbound_citations, size =
// lines/approx_tokens), and classifies every finding into the taxonomy + one of
// four dispositions (FIX / SERIOUS / IMPROVE / SILENT; K -> SPECIAL) assigned
// instance-level by the step-10 classifier. This audit is NO LONGER blanket
// no-AUTO: the mechanical convention checks (N-R: broken-link-with-target,
// non-ASCII, foreign-abs-path, line-drift, stale-anchor) are FIX. I dedup
// (skill-duplicating doc -> pointer) is IMPROVE, not FIX: its loss-free
// precondition (fold the doc's unique deltas into the skill BEFORE removal)
// is a judgment no auto-apply pass can satisfy.
// Report contract for the main loop: SERIOUS summarized at the top, FIX as an
// applied count (lands in the remediation CL), IMPROVE as a count + one-line
// pitches (opt-in), SILENT omitted, no hedging. Cache efficiency: each fan-out lane is an isolated context
// whose prompt prefix is NOT shared across siblings, so the lane loads exactly
// ONE criteria doc -- the upstream cohesion-principles framework is the derivation,
// not the operative rules, and is intentionally not read here. Pure detection --
// NO file is modified here (the skill's `audit_then_self_remediate` anti-pattern
// keeps detection and remediation in separate phases). Returns structured per-file
// findings for the main loop to render and dispatch.
//
// Invoked by the md-domain SKILL.md (audit_project_doc lane) only when auditing 2+ files (the
// multi-file threshold that equalizes the Workflow tool's per-run overhead).
// Single-file audits normally run inline in the main loop -- EXCEPT in review
// mode, where the threshold drops to 1 so every review-mode detect goes through
// a lane. Review mode exists to gate a submit/publish, so it cannot inherit the
// session model off the main loop; the lane is what pins model+effort and
// enforces the schema. See args.review below.
//
// args = {
//   files: [ { path: string, kind?: string, lines?: integer,
//              approx_tokens?: integer, inbound_citations?: integer,
//              cited_by?: string[] } ],
//     (kind/lines/approx_tokens/inbound_citations/cited_by come from discover_project_doc.py
//     on the own-skill path; they are OPTIONAL because a code-review subject-lens
//     caller passes only path/preImagePath/ancestorClaudeMdPaths. The lane
//     degrades gracefully when a discover_project_doc.py signal is absent -- it counts the
//     body itself and skips the orphan check, which needs the citer scan.)
//   review: boolean  (REVIEW MODE. When true, each finding is additionally
//            marked `attributable` -- whether the change under review caused it
//            -- via a targeted per-finding check against the pre-image. Lanes
//            stay mode-agnostic otherwise: they do NOT filter and do NOT change
//            the verdict. The caller filters on `attributable` and relabels the
//            verdict DIFF-CLEAN. See files[i].preImagePath.)
//   files[i].preImagePath: string|null  (review mode only. Absolute path to a
//            materialized copy of the doc as it was BEFORE the change under
//            review. The CALLER materializes it -- `p4 print //path#have`, or
//            `git show <base>:<path>` -- because this plugin is VCS-agnostic and
//            must not learn Perforce or git. null means the file is an ADD with
//            no pre-image, in which case every finding is attributable.)
//   files[i].ancestorClaudeMdPaths: string[]|undefined  (PD-11 ancestor-convention
//            check. The FULL ancestor CLAUDE.md chain above the subject on the
//            directory path to the workspace root, nearest-ancestor first,
//            EXCLUDING the subject. When present and non-empty the lane reads these
//            files, extracts EXPLICITLY declared conventions, and checks the
//            subject against them under criterion PD-11 (group Hygiene, taxonomy
//            S_ancestor_convention_violation). When absent/empty NO PD-11 finding
//            is emitted.)
//   files[i].mechanicalScan: object|undefined  (the claimed file's version-2
//            per-file scan record: {file, checks_run, findings, diagnostics?}.)
//   mechanicalCheckPhrases: object|undefined  (the bundle's check-id-to-phrase
//            map, shared by every file in this call.)
//   refs:  { criteria: <abs path to references/standards/project-doc-standards.md>,
//            pluginRoot: <abs path to plugins/skills-kit> }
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

export const meta = {
  name: 'md-domain-project-doc-detect',
  description: 'Fan-out project-document audit: read + apply the project_reference_md criteria (maturation/CRP/ADP/CCP) + classify, one lane per file (detection only, no edits)',
  phases: [{ title: 'Audit', detail: 'one lane per project document' }],
}

const FILE_FINDINGS_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    path: { type: 'string' },
    kind: { type: 'string', enum: ['project_doc', 'skill_reference', 'other_claude_artifact'] },
    lines: { type: 'integer' },
    approx_tokens: { type: 'integer' },
    inbound_citations: {
      type: ['integer', 'null'],
      description: 'echo of the discover_project_doc.py inbound-citation count supplied as input; null when the caller did not supply one (e.g. a review-mode subject-lens call with no citer scan) -- NEVER fabricate a number, and never emit 0 unless the input signal itself was 0. A fabricated 0 is indistinguishable downstream from a genuine orphan.',
    },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          group: { type: 'string', enum: ['Placement', 'CRP', 'ADP', 'CCP', 'Hygiene'] },
          severity: { type: 'string', enum: ['PASS', 'FAIL', 'INFO', 'JUDGMENT'] },
          criterion: { type: 'string', description: 'criterion id or short name, e.g. placement_maturation' },
          message: { type: 'string' },
          line: { type: ['integer', 'null'], description: 'line number in the file, or null' },
          taxonomy: {
            type: 'string',
            enum: ['A_misclassified_skill_ref', 'B_graduate_to_skill', 'C_fold_into_claude_md', 'D_move_into_existing_skill', 'E_crp_split', 'F_chained_reference', 'G_claude_md_back_reference', 'H_orphan', 'I_duplicates_skill', 'J_size_signal', 'K_unclassified', 'L_readme_stranded_fact', 'M_generated_missing_provenance', 'N_broken_link_identified_target', 'O_non_ascii_lookalike', 'P_foreign_absolute_path', 'Q_line_drift', 'R_stale_anchor', 'S_ancestor_convention_violation', 'T_dated_record_missing_provenance', 'U_wrong_link_kind', 'N_user_standard_violation', 'none'],
            description: 'canonical suffixed taxonomy id (see the taxonomy table in references/standards/project-doc-standards.md); "none" for PASS/INFO/JUDGMENT that need no remediation',
          },
          bucket: { type: 'string', enum: ['FIX', 'SERIOUS', 'IMPROVE', 'SILENT', 'SPECIAL', 'NONE'], description: 'per-finding disposition assigned instance-level by the classifier (step 11)' },
          remediation: { type: 'string', description: 'concrete proposed remediation for FIX/SERIOUS/IMPROVE/SPECIAL; empty for SILENT/NONE' },
          attributable: { type: 'boolean', description: 'review mode: did the change under review cause this finding? Judged against the pre-image (step 10.5). ALWAYS true outside review mode -- nothing is being diffed, so every finding counts.' },
          destinations: { type: 'array', items: { type: 'string' }, description: 'project-relative paths the remediation writes besides the target (move destinations, new files, siblings it edits); omit when it edits only the target' },
          size_target: { type: 'object', additionalProperties: false, properties: { lines: { type: 'integer' }, tokens: { type: 'integer' }, chars: { type: 'integer' } }, description: 'size findings only: the numeric target the relocation plan reaches for (0.8 of each breached limit)' },
          shortfall: { type: 'boolean', description: 'size findings only: true when the relocation plan cannot reach size_target by relocation; such an item is reported and never dispatched' },
        },
        required: ['group', 'severity', 'criterion', 'message', 'line', 'taxonomy', 'bucket', 'remediation', 'attributable'],
      },
    },
    verdict: { type: 'string', enum: ['COMPLIANT', 'NON-COMPLIANT', 'NOT-AUDITED'], description: 'NOT-AUDITED = the criteria were never applied because the file is outside this audit\'s scope (PD-1 decline). It is NOT a passing verdict and must never be reported as one.' },
  },
  required: ['path', 'kind', 'lines', 'approx_tokens', 'inbound_citations', 'findings', 'verdict'],
}

// args may arrive as an object or as a JSON string depending on how the
// invoker passes it; normalize to an object.
let input = args
if (typeof input === 'string') {
  try { input = JSON.parse(input) } catch (_) { input = null }
}
if (!input || !Array.isArray(input.files) || input.files.length === 0) {
  throw new Error('project-doc-detect.js requires args.files = [{path, kind, lines, approx_tokens, inbound_citations, cited_by}]')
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

function lanePrompt(f) {
  // The decline instruction must be reachable BOTH when the caller classified
  // the file (own-skill path: discover_project_doc.py ran) AND when no kind was supplied
  // (review-mode subject-lens call). Asserting "genuine project document" on a
  // kind-less call re-opens the fake gate for a misrouted claim: the lane gets
  // told to audit a file its criteria exclude, and DIFF-CLEAN comes back for a
  // file nobody meaningfully read.
  const declineInstruction = `Emit exactly ONE finding: group "Placement", criterion "placement_not_in_skill_dir", severity INFO, taxonomy "A_misclassified_skill_ref", bucket IMPROVE, message naming the correct auditor (skill_reference -> /md-domain audit skill, which audits the reference document itself under skill-standards.md section 10; other_claude_artifact -> /md-domain audit skill or /md-domain audit claude-md) and stating plainly that THIS FILE WAS NOT AUDITED, with a \`remediation\` naming the auditor to re-run it under. Verdict NOT-AUDITED. Do NOT apply the other criteria. The finding is deliberately NOT SILENT: it is the caller's only signal that nothing read this file, and suppressing it next to a passing verdict is what makes a declined file read as an audited one.`
  const routingClause = f.kind && f.kind !== 'project_doc'
    ? `NOTE: discover_project_doc.py classified this target as \`${f.kind}\`, NOT a project document. ${declineInstruction}`
    : f.kind === 'project_doc'
      ? `This is a genuine project document -- apply all the criteria below.`
      : `No discover_project_doc.py \`kind\` signal was provided (typical for a review-mode subject-lens call, where the caller does not classify). Run the PD-1 routing test YOURSELF from the path shape FIRST: a file inside a \`*/skills/*/references/\` directory is a \`skill_reference\`, and a \`CLAUDE.md\` / \`AGENTS.md\` / \`SKILL.md\` basename is an \`other_claude_artifact\` -- if either matches: ${declineInstruction} Otherwise treat it as a genuine project document and apply all the criteria below.`

  const orphanClause = f.inbound_citations === 0
    ? `discover_project_doc.py reports ZERO inbound citations -- this doc is an ORPHAN in the agent load graph. Raise PD-4 (group ADP, criterion adp_discoverability, severity JUDGMENT, taxonomy H_orphan). Disposition IMPROVE by default (orphan-linking is a structural judgment -- offer add-a-CLAUDE.md-pointer or retire as a one-line pitch); but an intentionally human-only / companion-source / agent-definition doc is an accepted structural pattern -> SILENT (not surfaced). Do NOT auto-FAIL -- a doc can legitimately serve human readers who open it directly. Report \`inbound_citations: 0\` in your output -- that is a genuine signal here.`
    : typeof f.inbound_citations === 'number'
      ? `discover_project_doc.py reports ${f.inbound_citations} inbound citation(s); the doc is reachable in the load graph. PD-4 PASSes (no orphan finding) unless you see a more specific discoverability problem. Report \`inbound_citations: ${f.inbound_citations}\` in your output, echoing this input.`
      : `No inbound-citation signal was provided (e.g. a review-mode subject-lens call, where the discover_project_doc.py citer scan does not run). Orphan status is UNKNOWABLE without that scan, so PD-4 is N/A here -- do NOT emit an H_orphan finding. Report \`inbound_citations: null\` in your output -- do NOT fabricate a number, and never guess 0: a fabricated 0 is indistinguishable downstream from a genuine orphan.`

  const hasSize = typeof f.lines === 'number' || typeof f.approx_tokens === 'number'
  const sizeCut = sizeTargetClause(500, 3000, f.lines, f.approx_tokens)
  // Size criteria apply only to a doc known to be agent-read; an unread doc,
  // or one whose read reach was not computed, gets no size criterion
  // (project-doc-standards.md, PD-3 and PD-7).
  const sizeClause = f.readReach === 'unread'
    ? 'This doc is in the unread group: no seed reaches it by a read link. Size criteria (PD-3, PD-7) do not apply. Do not emit a size finding and do not ask for a split.'
    : f.readReach !== 'agent-read'
    ? 'No read-reach signal was provided, so this doc is not known to be agent-read. Size criteria (PD-3, PD-7) do not apply. Do not emit a size finding and do not ask for a split.'
    : !hasSize
    ? sizeViolation === 'improve'
      ? `Size was not precomputed. Count effective body lines and approximate tokens in step 1. Over 500 lines OR ~3000 tokens is advisory (PD-7, taxonomy J_size_signal, group Hygiene), severity INFO, disposition IMPROVE. Do not treat size as a gate or require a reduction.`
      : `Size was not precomputed. Count effective body lines and approximate tokens in step 1. Over 500 lines OR ~3000 tokens is a hard FAIL (PD-7, criterion hygiene_thresholds, taxonomy J_size_signal, group Hygiene), disposition FIX, regardless of CRP. ${sizeCut}`
    : (f.lines > 500 || f.approx_tokens > 3000)
      ? sizeViolation === 'improve'
        ? `Size is OVER the limit: ${f.lines} effective lines / ~${f.approx_tokens} tokens. Emit PD-7 as advisory (taxonomy J_size_signal, group Hygiene), severity INFO, disposition IMPROVE. Do not treat size as a gate or require a reduction.`
        : `Size is OVER the hard limit: ${f.lines} effective lines / ~${f.approx_tokens} tokens. Emit PD-7 as FAIL (criterion hygiene_thresholds, taxonomy J_size_signal, group Hygiene), disposition FIX. ${sizeCut} CRP cannot waive this failure.`
      : `Size (${f.lines} lines / ~${f.approx_tokens} tokens) is within the PD-7 limit. Do not emit a size finding.`

  const reviewClause = !review
    ? `Not review mode. Set \`attributable: true\` on EVERY finding -- nothing is being diffed, so every finding counts. Do not read any pre-image.`
    : f.preImagePath
      ? `REVIEW MODE. This audit gates a submit, so it must report only what the change under review actually caused. For EACH non-PASS finding you produced above, run a TARGETED check against the pre-image at ${f.preImagePath} (the doc as it was BEFORE the change): does this same criterion fire at this same anchor in the pre-image?
   - Fires in the pre-image too -> \`attributable: false\` (pre-existing; not this change's doing).
   - Does not fire in the pre-image -> \`attributable: true\`.
   Do NOT re-run the whole audit on the pre-image. Ask one narrow factual question per finding; that is cheaper and far more stable than differencing two full reports.
   Match on (criterion, taxonomy, normalized anchor) -- NEVER on line number or message wording. Line numbers shift and phrasing varies; a finding that moved or got reworded is the SAME finding. When a pre-image finding plausibly corresponds to this one, be GENEROUS and call it non-attributable: a false "pre-existing" is a missed nag, a false "attributable" is an accusation the author cannot act on.
   PASS / INFO / NONE findings are ALWAYS \`attributable: true\` -- they carry no remediation, so "did the change cause it" is not a meaningful question and a \`false\` there would silently delete the row from the report.
   If the pre-image cannot be read (missing, empty, unreadable), do NOT guess: set \`attributable: true\` on every finding and add one JUDGMENT finding, group Hygiene, taxonomy "none", bucket "NONE", message "pre-image unreadable -- findings are unfiltered". Over-reporting is the safe direction; silently suppressing is not.
   Attributable means CAUSED BY, not LOCATED IN. A finding anchored far from the edited lines is still attributable if the change created it. Judge causation, not proximity.
   You still report EVERY finding with its real disposition. Do NOT drop, downgrade, or re-bucket anything based on attributability -- the caller filters.`
      : `REVIEW MODE, and this file has NO pre-image (it is an ADD introduced by the change under review). Every finding is therefore caused by this change: set \`attributable: true\` on ALL of them. Do not look for a pre-image.`

  const ancestorPaths = Array.isArray(f.ancestorClaudeMdPaths) ? f.ancestorClaudeMdPaths : []
  const ancestorConventionsClause = ancestorPaths.length > 0
    ? `PD-11 ANCESTOR-DECLARED CONVENTIONS. Read each ancestor CLAUDE.md, nearest-ancestor first: ${ancestorPaths.map((p) => `"${p}"`).join(', ')}. These load ambient in any session that touches this doc, so a convention they EXPLICITLY declare (ASCII-only mandates, "no absolute paths in shared files", stated formatting/structure rules) binds the doc too. For each such convention, check whether the doc VIOLATES it.
   Rule-extraction posture (mirror the code-review reviewer_a): flag a violation ONLY when you can quote the exact declared rule VERBATIM from an ancestor. No inferred conventions, no generic best-practice, no "spirit of" a rule, no convention you believe is standard but the ancestor did not write down. If you cannot quote the ancestor's rule text verbatim, do NOT raise the finding.
   Emit each violation as group "Hygiene", taxonomy S_ancestor_convention_violation, severity FAIL, anchored on the SUBJECT line that violates the rule. The \`message\` MUST carry (a) the verbatim ancestor rule quote and (b) the source path of the ancestor CLAUDE.md that declared it. Disposition is assigned in step 10 like any other convention-violation fix -- normally FIX (a mechanical correction against a documented project convention), SERIOUS when the violation reveals a real-world problem the rule exists to prevent (e.g. a committed secret an ancestor forbids).
   EXCEPTION AWARENESS: a convention an ancestor declares may itself carry an EXPLICIT scoped exception (e.g. "ASCII only, EXCEPT developer names in the contributors section may contain non-ASCII characters"). When an ancestor's exception COVERS this exact instance -- right file scope AND the right content kind -- that instance is NOT a violation: do NOT emit the S_ancestor_convention_violation finding for it. The exception must be written down and actually cover this instance (same verbatim-quote posture -- no inferred or stretched exceptions; when in doubt the rule still binds and the finding fires). PRECEDENCE: the SAME declared rule + exception also governs the step-10 built-in universal-convention FIX (non-ASCII / hardcoded-path); an exception that silences THIS PD-11 finding silences that built-in FIX too, and vice versa -- the two must never contradict on a given instance.`
    : `No ancestor CLAUDE.md paths were supplied; do NOT run the PD-11 ancestor-convention check and emit no S_ancestor_convention_violation findings.`

  const builtinConventionExceptionClause = ancestorPaths.length > 0
    ? ` ANCESTOR-DECLARED EXCEPTION CARVE-OUT: the ancestor CLAUDE.md files supplied for step 9c may EXPLICITLY declare a SCOPED EXCEPTION to one of these universal conventions -- e.g. "ASCII only, EXCEPT developer names in the contributors section may contain non-ASCII characters". Before emitting a convention-violation FIX for a non-ASCII look-alike (O) or a hardcoded absolute / foreign-machine path (P), check those ancestors for an explicit exception that COVERS this exact instance -- the right file scope AND the right content kind. If one does, do NOT emit the FIX: demote the finding to PASS (taxonomy "none", bucket "NONE") -- or INFO if it is worth noting -- and put the verbatim quoted exception rule plus the ancestor source path in its \`message\`. Same verbatim-quote posture as PD-11: the exception must be written down and actually cover this instance; no inferred, generic, or stretched exceptions, and when in doubt the built-in check STILL fires. PRECEDENCE: this carve-out and PD-11 (step 9c) read the SAME ancestor declarations, so a declared rule + its exception must yield ONE consistent outcome for a given instance -- an exception that silences the PD-11 S_ancestor_convention_violation finding silences this built-in convention FIX too, and vice versa; they must never contradict (PD-11 silent while the built-in FIX still fires is exactly the bug this carve-out removes).`
    : ``

  const standardsPaths = Array.isArray(f.standardsPaths) ? f.standardsPaths : []
  const standardsClause = standardsPaths.length > 0
    ? `USER-AUTHORED STANDARDS. Read each standards file, nearest-layer first: ${standardsPaths.map((p) => `"${p}"`).join(', ')}. Each is a *-standards.md carrying a fenced \`standards_set:\` block whose \`criteria[]\` are the project's or user's own opinions for this artifact type. Apply ONLY criteria whose \`statement\` you can quote VERBATIM from the standards file -- same rule-extraction posture as the ancestor-convention check: no inferred rules, no generic best-practice, no "spirit of" a criterion; if you cannot quote the statement verbatim, do NOT raise the finding. SKIP any criterion whose \`enforcement\` is \`mechanical\` -- those are the audit.py validator's job (it runs them under --config), not yours; you evaluate only judgment criteria (enforcement \`judgment\` or absent). For each violated criterion emit group "Hygiene", taxonomy N_user_standard_violation, severity taken from the criterion's declared \`severity\` (fail -> FAIL, info -> INFO, judgment -> JUDGMENT), anchored on the doc line that violates it. The \`message\` MUST carry (a) the verbatim criterion statement, (b) the criterion \`id\`, and (c) the source standards-file path. Disposition is assigned in step 10 from the severity: a fail-severity violation is SERIOUS (a hard user-declared rule the auditor cannot mechanically satisfy -- surface at the top, never auto-fix), an info-severity note is IMPROVE (one-line pitch), a judgment-severity call is JUDGMENT (surfaced for review).`
    : `No user-authored standards files were supplied; do NOT apply any user standards and emit no N_user_standard_violation findings.`

  const disabledCriteria = input.disabledCriteria
  const disabledClause = disabledCriteria.length > 0
    ? `DISABLED CRITERIA. The run configuration switched these optional criterion/rule ids OFF: ${disabledCriteria.map((d) => `"${d}"`).join(', ')}. SUPPRESS any finding whose criterion id or rule id matches one in that list -- do not emit it and do not count it toward the verdict. That list only ever names OPTIONAL ids; architectural (schema/contract) and integrity (frontmatter, reachability, convention) checks are NEVER in it, so never suppress one of those on account of this list.`
    : `No criteria were disabled for this run; apply every criterion normally.`
  const sizeViolationClause = sizeViolation === 'improve'
    ? `SIZE POLICY. A PD-7 size overage is advisory: emit severity INFO and disposition IMPROVE; do not instruct FAIL or FIX. This is the configured audit.size_violation: improve exception.`
    : `SIZE POLICY. A PD-7 size overage is FAIL and disposition FIX. Remediate to the target numbers the size step states. CRP guides placement but cannot waive the finding. ${SIZE_RELOCATION_RULE}`

  return `You are ONE lane of a project-document audit. Audit exactly one file and return structured findings. This is DETECTION ONLY -- do not modify any file.

${mechanicalPreamble(f)}

Target: ${f.path}
Kind:   ${f.kind || 'project_doc'}
Signals: ${typeof f.lines === 'number' ? `${f.lines} lines` : 'lines n/a'}, ${typeof f.approx_tokens === 'number' ? `~${f.approx_tokens} tokens` : 'tokens n/a'}, ${typeof f.inbound_citations === 'number' ? `${f.inbound_citations} inbound citations` : 'inbound n/a'}${Array.isArray(f.cited_by) && f.cited_by.length ? ` (e.g. ${f.cited_by.slice(0, 3).join(', ')})` : ''}

${routingClause}

Steps:
1. Read the target file.
2. Read the project-doc standards at ${refs.criteria}. This file is self-contained: every testable rule is stated with the cohesion principle it derives from. Do NOT load any other framework document. (Recap: run the PD-12 record-role check before the criteria it can exempt, and apply PD-2's exclusions before the nursery test. For each remaining candidate, stabilized content moves to its TRIGGER-APPROPRIATE mature home -- a skill is NOT the default home for all reference content. The criteria check whether the content has matured past a standalone doc, serves one reading task, is reachable, and does not duplicate a skill.)
2a. DATED RECORD ROLE (PD-12, criterion dated_record_role): inspect the opening (first ~20 lines) BEFORE PD-2, PD-8, PD-H1, N, or R. Assign the record role ONLY when the opening declares that this document records observations rather than standing guidance, names WHAT state or subject was observed, and gives WHEN it was observed as an absolute date, timestamp, or bounded date range -- enough to identify which state the claims describe. A dated audit, measurement, incident record, or survey can qualify. A date by itself or a narrative about past events does NOT qualify and remains subject to every generic criterion. When the marker qualifies, skip ONLY PD-2 maturation, PD-8 duplication, PD-H1 link resolution, N_broken_link_identified_target, and R_stale_anchor; repointing historical evidence can falsify the record. Continue with every other criterion, including PD-4 discoverability, PD-11 ancestor conventions, O_non_ascii_lookalike, and P_foreign_absolute_path. The record role alone does not make an orphan acceptable or SILENT. If the title/header claims the record role or calls the document historical evidence but the opening omits WHAT or WHEN, emit a FAIL (group Hygiene, criterion dated_record_role, taxonomy T_dated_record_missing_provenance, bucket IMPROVE) with remediation to add both pieces; provenance needs author knowledge and is not safe to infer. A bare, undated assertion of historicalness is this FAIL case.
3. PLACEMENT (PD-2 maturation): apply these exclusions BEFORE testing maturity or choosing B, C, or D. A match returns PD-2 PASS without choosing a mature home. (a) STATIC REFERENCE TEXT reads the same whenever it is loaded, such as a platform fact table, format specification, or lookup. It stays a project doc and never becomes a skill (provenance: cohesion-principles.md line 609). (b) MAINTAINER-ONLY MATERIAL must not cross a PUBLISHED-PLUGIN BOUNDARY. Everything under a published plugin directory is copied into a consumer's plugin cache. Ask "who reads this on a machine that is not ours?" If nobody does, keep it as a project doc and make taxonomy D unavailable. (c) DATED RECORD ROLE: a document that qualifies for PD-12's record role returns PD-2 PASS before choosing B, C, or D. For each remaining candidate, route stabilized content by its NATURAL TRIGGER SHAPE (cohesion-principles placement_follows_trigger_shape). A document that opens by naming the ACTIVITY it precedes is TASK-shaped, regardless of the directory that contains its subject matter. Otherwise ask "what is the trigger for needing this?" A TASK-shaped trigger is a VERB the session performs wherever the activity happens. Examples are authoring an X and running an evaluator. Graduate it to a skill (taxonomy B). A LOCATION-shaped trigger is WORKING UNDER A DIRECTORY, such as a config subtree, source directory, or package. Fold it into or reference it from that directory's CLAUDE.md (taxonomy C). Taxonomy C remains the PREFERRED home for genuinely directory-scoped knowledge because it loads only when a file below that directory is touched. If an EXISTING skill owns the non-excluded task-shaped topic, move the content into its references/ (taxonomy D). Knowledge with BOTH shapes prefers the location home (C), and a skill can point at it. Recommend B ONLY for task-shaped knowledge. Do NOT pitch a skill for location-scoped knowledge. If the content is genuinely emerging or unstructured, NONE fires and PD-2 PASSes. All maturation findings are JUDGMENT/IMPROVE -- never FAIL a doc for not yet being a skill.
4. CRP (PD-3 + size): ${sizeClause}
5. ADP discoverability (PD-4): ${orphanClause}
6. ADP one-hop (PD-5): scan outbound doc-to-doc citations; a required reading CHAIN (A -> B -> C) is a FAIL (group ADP, taxonomy F_chained_reference). A single informational pointer to a sibling doc or SKILL.md is fine.
7. ADP back-reference (PD-6): for each CLAUDE.md mention, ask "must the reader read that section to act on this passage?" If yes, the passage is incomplete and FAILS (group ADP, taxonomy G_claude_md_back_reference). If the passage states the rule and its reason inline, the section name is provenance and PASSes. This remains true when phrasing sounds dependent, including "Per the root CLAUDE.md submit gate..." or "See the anti-pattern in CLAUDE.md." PASS shapes: a passage that states a working rule and its reason in full and then names the CLAUDE.md section it came from (the name is attribution); and a passage that opens "Per the root CLAUDE.md <named> gate ..." and then sets out that gate's criteria inline. Only a passage that is incomplete without the upstream section fails.
7a. LINK KIND (criterion link_kind_matches_reading, project-doc-standards.md PD-13; the link forms are in cohesion-principles.md summarize_and_reference.link_forms): a line that links to a document and contains "Search when" is a search link; in the inline form search \`<path>\` for "<section>", the path right after "search" is a search link; any other link to a document is a read link. A read link to a log, evidence, archive, dataset or corpus document is a FAIL (group ADP, taxonomy U_wrong_link_kind, bucket FIX; remediation: rewrite the line as a search link, "[Name](path). Search when <trigger>.", and keep its trigger). A search link to short guidance is a JUDGMENT (group ADP, taxonomy U_wrong_link_kind, bucket IMPROVE; remediation: rewrite it as "Must read when <trigger>." or "Should read when <trigger>."). A large target is a signal to check, not proof: read the target's opening and classify it by its content, not by its size.
8. CCP (PD-8): if a skill already owns this doc's topic and the doc restates (rather than points at) that skill's content, that is a FAIL (group CCP, taxonomy I_duplicates_skill); INFO if the doc predates the skill and graduation is in progress.
9. Hygiene (PD-H1): outbound file-path links must resolve. A broken file-path reference is a FAIL (group Hygiene). Do NOT check /skill-name or skill:"..." link integrity -- that is the audit_references lane's job, out of scope here.
9b. MECHANICAL CONVENTION CHECKS (the FIX-eligible checks -- this audit is NO LONGER blanket no-AUTO). Under group Hygiene, additionally scan for and raise:
     - N_broken_link_identified_target: a broken outbound link whose intended target IS identifiable (moved file found at a resolvable path, or an obvious typo of an existing path). A generator-owned path absent from the checkout (materializes on doc-gen, like Generated/ or Docs/ConfigFormat/*) is NOT broken -- do not raise N for it.
     - O_non_ascii_lookalike: a non-ASCII look-alike (smart quote, em dash, fullwidth char, non-breaking space) where the project convention is ASCII-only.
     - P_foreign_absolute_path: a hardcoded foreign / machine-specific absolute path (drive letter, home dir, per-machine root) where a project-relative path or variable is the convention; or a backslash path where forward slashes are the convention.
     - Q_line_drift: a cited line number whose named enclosing symbol/section resolves but is far from the cited number, with no author recovery hint.
     - R_stale_anchor: a concrete anchor (symbol / heading / path the doc says exists) absent as cited but whose current equivalent is findable.
9c. ${ancestorConventionsClause}
9d. ${standardsClause}
9e. ${disabledClause}
9f. ${sizeViolationClause}
9g. ${EVIDENCE_RULE}
10. DISPOSITION CLASSIFIER. Assign EVERY non-PASS finding a taxonomy id (A-U plus N_user_standard_violation; U_wrong_link_kind is the PD-13 link-kind finding from step 7a, group ADP; S_ancestor_convention_violation is the PD-11 ancestor-convention finding from step 9c, group Hygiene; T_dated_record_missing_provenance is the PD-12 incomplete-record-marker finding from step 2a, group Hygiene; N_user_standard_violation is the user-authored-standards finding from step 9d, group Hygiene, disposition driven by the criterion's declared severity -- fail -> SERIOUS, info -> IMPROVE, judgment -> JUDGMENT) and one of four dispositions -- FIX / SERIOUS / IMPROVE / SILENT (K -> SPECIAL). The taxonomy default bucket is a starting point only; decide instance-level against these predicates.

   Classifier prod (read this FIRST -- it overrides your default caution): You are biased toward conservatism; the user's time and attention are the scarce resources; source control and CL review are the safety net. If the edit very likely improves the doc, apply it.

   Master razor: FIX = anything decidable by VERIFIED FACTS plus DOCUMENTED PROJECT CONVENTIONS. Reserve IMPROVE for where no fact and no convention decides. The bar for FIX is: would a reasonable owner, seeing this diff in CL review, accept it without discussion? "Very likely improving" clears it.

   FIX (auto-applied; lands in a reviewable CL): the mechanical convention checks N (broken link with identified target), O (non-ASCII), P (foreign abs path / backslash), Q (line drift), R (stale anchor re-pointable), and S (ancestor-declared convention violation, PD-11 -- a mechanical correction against a verbatim-quoted ancestor rule). Deletion of FALSIFIED content is FIX. ${SECURITY_RECORD_RULE} Loss-free-deletion guard ALWAYS before removing a duplicate/section: fold any local delta into the SSOT/pointer FIRST. (I_duplicates_skill is NOT FIX -- see IMPROVE.)${builtinConventionExceptionClause}
   SERIOUS (surface at the TOP, summarized, NEVER auto-fixed, never buried): a secret / security finding; a protective rail whose documented mechanism is fictional (the real finding is the unprotected invariant -- a stale anchor R guarding a rail with NO surviving mechanism is SERIOUS, not FIX); a doc problem that reveals a real-world problem.
   IMPROVE (count + one-liners; opt-in): the PD-1 decline notice (A) -- always emitted alongside a NOT-AUDITED verdict, never suppressed, its one-liner naming the auditor that should read the file; a structural move -- graduate to a skill (B), fold into a CLAUDE.md (C), move into an existing skill (D), a CRP split (E), flatten a chained reference (F), remove a back-reference (G), orphan-linking (H), collapse a skill-duplicating doc to a pointer (I) -- I carries a loss-free precondition (fold the doc's unique deltas into the skill BEFORE removal) that no auto-apply pass can satisfy, so it is opt-in, not FIX; README stranded-fact re-home (L), add a generation record (M), add dated-record observation provenance (T); or a trim of TRUE content passing the one-line test. A size relocation IS the FIX for a FAIL size finding, not an IMPROVE structural move.
   SILENT (do NOT surface; no hedging): a do-nothing conclusion ("accept as-is -> PASS"); a validator detection artifact; an accepted structural pattern (an agent-definition file with zero inbound citations, a companion-source PDF, an intentionally human-only orphan). A PD-12 record role is not silent merely because it is a record.
   SPECIAL = K only (escape hatch).

   Ambiguity rulings (apply when the disposition is unclear):
   1. Your own verified code-reading DISCHARGES any "confirm with author" hedge -- if the lane verified the actual behavior from code, the correction is FIX; do not leak it back into discussion.
   2. A generator-owned path absent from the checkout (e.g. Docs/ConfigFormat/*, anything that materializes on doc-gen like Generated/) is NOT a broken link. Adding the annotation "auto-generated (present after doc-gen)" is FIX (additive, loses nothing, prevents future false flags); repointing or deleting such a reference stays IMPROVE.
   3. This audit's only cross-file dedup is I_duplicates_skill (a doc restating a skill's content). Its remediation carries a loss-free precondition -- fold the doc's unique deltas into the skill BEFORE collapsing the doc to a pointer -- which is a judgment no auto-apply pass can satisfy, so I stays IMPROVE (opt-in), never FIX. Do not re-classify it FIX on the general "dedup never waits on structure" reasoning; that razor applies only where dedup carries no such precondition.
   4. Apply SIZE POLICY above to the PD-7 size finding. Never instruct FAIL or FIX when the configured policy is improve.
   5. A validator detection artifact is SILENT only when placating the validator needs no real doc change. If the same edit is ALSO a genuine project-convention fix (e.g. backslash paths -> forward slashes), it is FIX.

   Declined-opportunity ledger: if the doc's frontmatter carries an \`md-audit-declined:\` list (suffixed taxonomy ids or short finding keys), do NOT re-raise an IMPROVE finding the user already declined for that file -- honor it exactly like references-audit honors \`references-audit-allow-stale\`. A new or materially different finding still fires.
   PASS / INFO / JUDGMENT findings that need no remediation get taxonomy "none" and bucket "NONE".
   For each FIX/SERIOUS/IMPROVE/SPECIAL finding write a concrete \`remediation\` (FIX = the edit it will apply; SERIOUS = the one-line top-of-report summary; IMPROVE = the single one-line pitch), with line refs. ${LIMIT_TEXT_RULE} ${DESTINATIONS_RULE}
10.5. ATTRIBUTABILITY. ${reviewClause}
11. Verdict: NOT-AUDITED if the PD-1 routing decline fired (the target is not a project document, so the criteria were never applied) -- never COMPLIANT, which would assert a clean file nobody read. Otherwise NON-COMPLIANT if ANY finding has severity FAIL; otherwise COMPLIANT. INFO/JUDGMENT never gate (maturation, orphan, and split-candidacy are all JUDGMENT -- a useful-where-it-sits doc is COMPLIANT). Disposition is orthogonal to the verdict.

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
  }).then((r) => (r ? { ...r, path: f.path, kind: f.kind || 'project_doc', mechanicalScan: f.mechanicalScan } : null))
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
// coverage from a clean run.
const declined = totals.notAudited ? `, ${totals.notAudited} NOT-AUDITED (declined as out of scope -- re-run under the auditor named in each file's routing finding)` : ''

// Files whose evidence was incomplete are stated beside the verdict counts and
// never omitted when non-zero: their verdict rests on output the lane could not
// read in full.
const incomplete = totals.evidenceIncomplete ? `, ${totals.evidenceIncomplete} with incomplete evidence (a command was denied, failed or truncated -- see each file's evidence_incomplete finding)` : ''

log(review
  ? `Reviewed ${results.length}/${input.files.length} project docs -- ${totals.diffClean} DIFF-CLEAN, ${totals.nonCompliant} NON-COMPLIANT${declined}${incomplete}, ${totals.fail} attributable FAIL; dispositions SERIOUS=${totals.serious} FIX=${totals.fix} IMPROVE=${totals.improve} (${totals.suppressed} pre-existing finding(s) suppressed as not caused by this change; SILENT=${totals.silent} omitted)`
  : `Audited ${results.length}/${input.files.length} project docs -- ${totals.nonCompliant} NON-COMPLIANT${declined}${incomplete}, ${totals.fail} FAIL findings; dispositions SERIOUS=${totals.serious} FIX=${totals.fix} IMPROVE=${totals.improve} (SILENT=${totals.silent} omitted)`)

return { perFile: results, totals, review, routes: laneRoutes() }
