// md-domain audit_claude_md lane -- DETECT workflow (before-Q&A phase).
//
// Fan-out detection + classification, one lane per target CLAUDE.md file. Each
// lane reads the file (and its parent, for child role), loads the SINGLE
// self-contained audit-criteria doc, applies the role-to-criteria map,
// runs the mechanical validator (default rules always, schema rows when a
// claude_md: block is present), and classifies every finding
// into the taxonomy + a remediation bucket. Cache efficiency: each fan-out lane
// is an isolated context whose prompt prefix is NOT shared across siblings (the
// Workflow tool re-creates per-lane cache beyond a fixed harness shell), so the
// lane loads exactly ONE criteria doc -- the upstream content-allocation
// framework is the derivation, not the operative rules, and is intentionally not
// read here. Pure detection -- NO file is modified here (the skill's
// `audit_then_self_remediate` anti-pattern keeps detection and remediation in
// separate phases). Returns structured per-file findings for the main loop to
// render and dispatch.
//
// Invoked by the md-domain SKILL.md (audit_claude_md lane) when auditing 2+ files (the
// multi-file threshold that equalizes the Workflow tool's per-run overhead).
// Single-file audits normally run inline in the main loop -- EXCEPT in review
// mode, where the threshold drops to 1 so every review-mode detect goes through
// a lane. Review mode exists to gate a submit/publish, so it cannot inherit the
// session model off the main loop; the lane is what pins model+effort and
// enforces the schema. See args.review below.
//
// args = {
//   files: [ { path: string, role: "root"|"ancestor"|"child"|"local",
//              parentPath: string|null, kind?: string } ],
//     (kind is the caller's artifact classification. "claude-md" -> apply the
//     criteria; any OTHER explicit value -> decline with NOT-AUDITED; ABSENT ->
//     the lane self-applies the CLAUDE.md / CLAUDE.local.md / active AGENTS.md basename shape test
//     and declines on a non-match. See the decline contract in
//     references/lanes/audit-lane-detect.md step 2a.)
//   review: boolean  (REVIEW MODE. When true, each finding is additionally
//            marked `attributable` -- whether the change under review caused it
//            -- via a targeted per-finding check against the pre-image. Lanes
//            stay mode-agnostic otherwise: they do NOT filter and do NOT change
//            the verdict. The caller filters on `attributable` and relabels the
//            verdict DIFF-CLEAN. See files[i].preImagePath.)
//   files[i].preImagePath: string|null  (review mode only. Absolute path to a
//            materialized copy of the file as it was BEFORE the change under
//            review. The CALLER materializes it -- `p4 print //path#have`, or
//            `git show <base>:<path>` -- because this plugin is VCS-agnostic and
//            must not learn Perforce or git. null means the file is an ADD with
//            no pre-image, in which case every finding is attributable.)
//   files[i].parentPreImagePath: string|null  (review mode, child role only.
//            Pre-image of the parent CLAUDE.md, needed so cross-file duplication
//            the change itself introduced in the PARENT is not misattributed to
//            the untouched child. null -> judge B against the current parent.)
//   files[i].ancestorClaudeMdPaths: string[]|undefined  (H-11 ancestor-convention
//            check. The FULL ancestor CLAUDE.md chain above the subject on the
//            directory path to the workspace root, nearest-ancestor first,
//            EXCLUDING the subject itself. Deliberately INCLUDES the parent that
//            parentPath names (the two overlap on the nearest ancestor -- they
//            drive different criteria: parentPath -> B textual duplication,
//            ancestorClaudeMdPaths -> H-11 declared-convention conformance -- so
//            no dedup is needed). When present and non-empty the lane reads these
//            files, extracts EXPLICITLY declared conventions, and checks the
//            subject against them under criterion H-11 (group Hygiene, taxonomy
//            R_ancestor_convention_violation). When absent/empty NO H-11 finding
//            is emitted.)
//   files[i].mechanicalScan: object|undefined  (the claimed file's version-2
//            per-file scan record: {file, checks_run, findings, diagnostics?}.)
//   mechanicalCheckPhrases: object|undefined  (the bundle's check-id-to-phrase
//            map, shared by every file in this call.)
//   files[i].dimension: "code-directory" | "classic"  (from discover_claude_md.py; when
//            "code-directory" the lane also loads refs.codeDirFilter and runs the
//            CD-* insight-validation criteria. Absent/"classic" -> classic only.)
//   density: boolean  (opt-in density lens. When true, every lane also loads
//            refs.densityCriteria and runs the DD-1..DD-4 lens, emitting findings
//            under group "Density" -- all JUDGMENT, disposition IMPROVE, never FAIL.
//            Absent/false -> the lens does not run and the doc is not loaded.)
//
// Per-finding disposition (FIX / SERIOUS / IMPROVE / SILENT; K -> SPECIAL) is
// assigned instance-level by the step-8 classifier, not fixed by the taxonomy
// default. Report contract for the main loop: SERIOUS summarized at the top,
// FIX as an applied count (lands in the remediation CL), IMPROVE as a count +
// one-line pitches (opt-in discussion), SILENT omitted entirely, no hedging.
//   refs:  { criteria: <abs path to references/standards/claude-md-standards.md>,
//            codeDirFilter: <abs path to references/standards/claude-md-standards.md (section 3, the code-directory dimension)>,
//            densityCriteria: <abs path to references/standards/claude-md-standards.md (section 4, the density lens)>  (only used when density is true),
//            pluginRoot: <abs path to plugins/skills-kit (parent of skills_kit_lib)>,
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
// The mechanical validator (runs on every file; default rules always, schema rows
// only with a claude_md: block) is invoked as a module:
//   (cd <pluginRoot> && <venvPython> -m skills_kit_lib.audit <file> --json --config)
//   --config makes audit.py honor the resolved standards config (drop disabled
//   mechanical rows, overlay thresholds); disabled ids also arrive as
//   args.disabledCriteria (required) and standards files per-file as
//   files[i].standardsPaths.

export const meta = {
  name: 'md-domain-claude-md-detect',
  description: 'Fan-out CLAUDE.md audit: read + apply CCP/CRP/ADP criteria + schema-validate + classify, one lane per file (detection only, no edits)',
  phases: [{ title: 'Audit', detail: 'one lane per CLAUDE.md file' }],
}

const FILE_FINDINGS_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    path: { type: 'string' },
    role: { type: 'string', enum: ['root', 'ancestor', 'child', 'local'] },
    lines: { type: 'integer' },
    approx_tokens: { type: 'integer' },
    has_schema_block: { type: 'boolean' },
    parent_available: { type: 'boolean', description: 'true if a parent CLAUDE.md was read (child role); false/irrelevant otherwise' },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          group: { type: 'string', enum: ['CCP', 'CRP', 'ADP', 'Hygiene', 'Schema', 'CodeDir', 'Density'] },
          severity: { type: 'string', enum: ['PASS', 'FAIL', 'INFO', 'JUDGMENT'] },
          criterion: { type: 'string', description: 'criterion id or short name, e.g. ccp_cross_file_duplication' },
          message: { type: 'string' },
          line: { type: ['integer', 'null'], description: 'line number in the file, or null' },
          taxonomy: {
            type: 'string',
            enum: ['A_wrong_role_content', 'B_ccp_cross_file_duplication', 'C_crp_split_candidate', 'D_adp_forward_dependency', 'E_schema_failure', 'F_hygiene_threshold', 'G_descendant_role_mismatch', 'H_stale_anchor', 'H2_inverted_absence', 'I_claim_drift', 'I2_line_drift', 'J_low_value_insight', 'K_unclassified', 'L_verbose_in_place', 'M_extract_to_reference', 'N_intra_file_redundancy', 'O_low_value_verbose', 'P_stale_factual_claim', 'Q_skill_content_duplication', 'R_ancestor_convention_violation', 'U_wrong_link_kind', 'N_user_standard_violation', 'none'],
            description: 'canonical suffixed taxonomy id (see the taxonomy table in references/standards/claude-md-standards.md); "none" for PASS/INFO/JUDGMENT that need no remediation, and for the artifact-shape decline finding',
          },
          bucket: { type: 'string', enum: ['FIX', 'SERIOUS', 'IMPROVE', 'SILENT', 'SPECIAL', 'NONE'], description: 'per-finding disposition assigned instance-level by the classifier (step 8)' },
          remediation: { type: 'string', description: 'concrete proposed remediation for FIX/SERIOUS/IMPROVE/SPECIAL; empty for SILENT/NONE' },
          attributable: { type: 'boolean', description: 'review mode: did the change under review cause this finding? Judged against the pre-image (step 8.5). ALWAYS true outside review mode -- nothing is being diffed, so every finding counts.' },
          destinations: { type: 'array', items: { type: 'string' }, description: 'project-relative paths the remediation writes besides the target (move destinations, new files, siblings it edits); omit when it edits only the target' },
          size_target: { type: 'object', additionalProperties: false, properties: { lines: { type: 'integer' }, tokens: { type: 'integer' }, chars: { type: 'integer' } }, description: 'size findings only: the numeric target the relocation plan reaches for (0.8 of each breached limit)' },
          shortfall: { type: 'boolean', description: 'size findings only: true when the relocation plan cannot reach size_target by relocation; such an item is reported and never dispatched' },
        },
        required: ['group', 'severity', 'criterion', 'message', 'line', 'taxonomy', 'bucket', 'remediation', 'attributable'],
      },
    },
    verdict: { type: 'string', enum: ['COMPLIANT', 'NON-COMPLIANT', 'NOT-AUDITED'], description: 'NOT-AUDITED = the criteria were never applied because the file is not a CLAUDE.md / CLAUDE.local.md (the artifact-shape decline). It is NOT a passing verdict and must never be reported as one.' },
  },
  // has_schema_block and parent_available are declared but intentionally NOT
  // required: the prompt never instructs the model how to derive either one,
  // and no consumer reads them (grepped plugins/ and tests/ before dropping --
  // only golden_corpus fixture JSON carries recorded values, which stay valid
  // once the field is merely optional). Forcing an unexplained boolean makes
  // the model fabricate a value with no instruction to ground it.
  required: ['path', 'role', 'lines', 'approx_tokens', 'findings', 'verdict'],
}

// args may arrive as an object or as a JSON string depending on how the
// invoker passes it; normalize to an object.
let input = args
if (typeof input === 'string') {
  try { input = JSON.parse(input) } catch (_) { input = null }
}
if (!input || !Array.isArray(input.files) || input.files.length === 0) {
  throw new Error('claude-md-detect.js requires args.files = [{path, role, parentPath}]')
}
const refs = input.refs || {}
const density = input.density === true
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

// Same check as discover_claude_md.py's HAS_SCHEMA_BLOCK -- a declared
// claude_md: contract block forces classic regardless of what the caller
// classified. f.dimension is a CALLER-SUPPLIED HINT, not a fact: three
// independent implementations of this decision (this lane trusting
// f.dimension unvalidated, discover_claude_md.classify_dimension, and
// evidence_pack's own now-retired regex) used to disagree, and a stale or
// hand-set f.dimension could reach this lane with no local check at all. See
// md-domain/CLAUDE.md for the observed defect this closes.
const CLAUDE_MD_CONTRACT_BLOCK_RE = /^\s*claude_md:\s*$/m

function lanePrompt(f) {
  // The decline contract (audit-lane-detect.md step 2a), generalized from PD-1. The
  // decline instruction must be reachable BOTH when the caller classified the
  // file (own-lane path: discover_claude_md.py ran) AND when no kind was supplied
  // (review-mode subject-lens call). Asserting "genuine CLAUDE.md" on a kind-less
  // call re-opens the fake gate: the lane gets told to audit a file its criteria
  // exclude, and DIFF-CLEAN comes back for a file nobody meaningfully read.
  const declineInstruction = `Emit exactly ONE finding: group "Schema", criterion "artifact_shape_not_claude_md", severity INFO, taxonomy "none", bucket IMPROVE (this is the one INFO finding that is NOT bucket NONE -- it is a routing conclusion carrying a remediation, not a finding against the file), message naming the correct lane (a \`SKILL.md\` -> \`/md-domain audit skill\`; a project document, including a skill's own references/*.md -> \`/md-domain audit project-doc\`) and stating plainly that THIS FILE WAS NOT AUDITED, with a \`remediation\` naming the lane to re-run it under. Verdict NOT-AUDITED. Do NOT apply the other criteria and do NOT edit anything. The finding is deliberately NOT SILENT: it is the caller's only signal that nothing read this file, and suppressing it next to a passing verdict is what makes a declined file read as an audited one. It is never suppressed in either mode; in review mode set \`attributable: true\` on it and skip the attributability check entirely.`
  const routingClause = f.kind && f.kind !== 'claude-md'
    ? `NOTE: the caller classified this target as \`${f.kind}\`, NOT a CLAUDE.md. ${declineInstruction}`
    : f.kind === 'claude-md'
      ? `This is a genuine CLAUDE.md -- apply all the criteria below.`
      : `No \`kind\` signal was provided (typical for a review-mode subject-lens call, where the caller does not classify). Run the artifact-shape test YOURSELF FIRST: this lane audits files whose BASENAME is \`CLAUDE.md\` or \`CLAUDE.local.md\`, or \`AGENTS.md\` in a directory that has NO \`CLAUDE.md\` (an active AGENTS.md is an instruction file exactly like CLAUDE.md; an AGENTS.md beside a CLAUDE.md is shadowed and is NOT audited). A \`SKILL.md\`, a \`references/*.md\` under a skill, or any other standalone document is NOT one -- if the basename is neither: ${declineInstruction} Otherwise treat it as a genuine CLAUDE.md and apply all the criteria below.`

  const densityClause = density
    ? `The OPT-IN density lens is requested. After the checks above, ALSO read the density criteria at ${refs.densityCriteria} and run the DD-1..DD-4 lens. Overriding rule: density != deletion -- every finding must route the tokens somewhere (tighten in place / extract to a named reference / merge a duplicate); if you cannot name the destination, do not raise the finding. DD-1 density_in_place (over-worded but correctly-placed section -> taxonomy L_verbose_in_place, tighten IN PLACE, honor carve-outs for teaching examples / load-bearing nuance / labeled safety rails); DD-2 extract_to_reference (self-contained on-demand block taxing every reader -> taxonomy M_extract_to_reference, move to a reference + leave a one-line pointer; distinct from A wrong-scope and finer than C whole-file split); DD-3 intra_file_redundancy (same fact repeated within THIS file -> taxonomy N_intra_file_redundancy; NOT B, which is across the role chain); DD-4 value_earns_tokens (classic-file generalization of the CD-5 value filter -> taxonomy O_low_value_verbose; do NOT run on a code-directory file, where CD-5/J already owns value). Emit ALL density findings under group "Density", severity JUDGMENT, disposition IMPROVE -- the density lens is the opt-in improvement lens (trims of true content passing the one-line test / structural moves), it NEVER produces FAIL and never changes the verdict. Each remediation names the destination (tighten | extract->ref | merge) and an approximate token-savings figure.`
    : `The density lens was not requested; do NOT load or apply the density criteria, and emit no Density-group findings.`

  const reviewClause = !review
    ? `Not review mode. Set \`attributable: true\` on EVERY finding -- nothing is being diffed, so every finding counts. Do not read any pre-image.`
    : f.preImagePath
      ? `REVIEW MODE. This audit gates a submit, so it must report only what the change under review actually caused. For EACH non-PASS finding you produced above, run a TARGETED check against the pre-image at ${f.preImagePath} (the file as it was BEFORE the change): does this same criterion fire at this same anchor in the pre-image?
   - Fires in the pre-image too -> \`attributable: false\` (pre-existing; not this change's doing).
   - Does not fire in the pre-image -> \`attributable: true\`.
   Do NOT re-run the whole audit on the pre-image. Ask one narrow factual question per finding; that is cheaper and far more stable than differencing two full reports.
   Match on (criterion, taxonomy, normalized anchor) -- NEVER on line number or message wording. Line numbers shift and phrasing varies; a finding that moved or got reworded is the SAME finding. When a pre-image finding plausibly corresponds to this one, be GENEROUS and call it non-attributable: a false "pre-existing" is a missed nag, a false "attributable" is an accusation the author cannot act on.
   PASS / INFO / NONE findings are ALWAYS \`attributable: true\` -- they carry no remediation, so "did the change cause it" is not a meaningful question and a \`false\` there would silently delete the row from the report.
   If the pre-image cannot be read (missing, empty, unreadable), do NOT guess: set \`attributable: true\` on every finding and add one JUDGMENT finding, group Hygiene, taxonomy "none", bucket "NONE", message "pre-image unreadable -- findings are unfiltered". Over-reporting is the safe direction; silently suppressing is not.
   Attributable means CAUSED BY, not LOCATED IN. A finding anchored far from the edited lines is still attributable if the change created it -- e.g. the change adds a rule that now duplicates one 200 lines up, and the B finding anchors on the older copy. Judge causation, not proximity.
   You still report EVERY finding with its real disposition. Do NOT drop, downgrade, or re-bucket anything based on attributability -- the caller filters. ${f.parentPreImagePath ? `For the CCP cross-file (B) check specifically, judge duplication against the PARENT PRE-IMAGE at ${f.parentPreImagePath}, not the current parent -- otherwise duplication this same change introduced in the parent gets misattributed to this untouched child.` : ''}`
      : `REVIEW MODE, and this file has NO pre-image (it is an ADD introduced by the change under review). Every finding is therefore caused by this change: set \`attributable: true\` on ALL of them. Do not look for a pre-image.`

  const parentClause = f.role === 'child' && f.parentPath
    ? `This is a CHILD file. Also Read its parent CLAUDE.md at ${f.parentPath} so you can run the CCP cross-file duplication check (a rule restated from the parent is a FAIL, taxonomy B, disposition FIX under the loss-free-deletion guard + summarize-and-reference rule).`
    : `No parent read is required for role=${f.role}.`

  const ancestorPaths = Array.isArray(f.ancestorClaudeMdPaths) ? f.ancestorClaudeMdPaths : []
  const ancestorConventionsClause = ancestorPaths.length > 0
    ? `H-11 ANCESTOR-DECLARED CONVENTIONS. Read each ancestor CLAUDE.md, nearest-ancestor first: ${ancestorPaths.map((p) => `"${p}"`).join(', ')}. These load ambient in any session that touches the subject, so a convention they EXPLICITLY declare (ASCII-only mandates, "no absolute paths in shared files", stated formatting/structure rules) binds the subject file too. For each such convention, check whether the subject VIOLATES it.
   Rule-extraction posture (mirror the code-review reviewer_a): flag a violation ONLY when you can quote the exact declared rule VERBATIM from an ancestor. No inferred conventions, no generic best-practice, no "spirit of" a rule, no convention you believe is standard but the ancestor did not write down. If you cannot quote the ancestor's rule text verbatim, do NOT raise the finding.
   Emit each violation as group "Hygiene", taxonomy R_ancestor_convention_violation, severity FAIL, anchored on the SUBJECT line that violates the rule. The \`message\` MUST carry (a) the verbatim ancestor rule quote and (b) the source path of the ancestor CLAUDE.md that declared it. Disposition is assigned in step 8 like any other convention-violation fix -- normally FIX (a mechanical correction against a documented project convention), SERIOUS when the violation reveals a real-world problem the rule exists to prevent (e.g. a committed secret an ancestor forbids).
   EXCEPTION AWARENESS: a convention an ancestor declares may itself carry an EXPLICIT scoped exception (e.g. "ASCII only, EXCEPT developer names in the contributors section may contain non-ASCII characters"). When an ancestor's exception COVERS the specific instance -- right file scope AND right content kind -- that instance is NOT a violation: do NOT emit the R_ancestor_convention_violation finding for it. The exception must be written down and actually cover this instance (same verbatim-quote posture -- no inferred or stretched exceptions; when in doubt the rule still binds and the finding fires). PRECEDENCE: the SAME declared rule + exception also governs the step-8 built-in universal-convention FIX (non-ASCII / hardcoded-path); an exception that silences THIS H-11 finding silences that built-in FIX too, and vice versa -- the two must never contradict on a given instance.
   Note: the nearest ancestor may be the same file as the parent read above; that is fine -- the B check reads it for duplication, this check reads it for declared conventions.`
    : `No ancestor CLAUDE.md paths were supplied; do NOT run the H-11 ancestor-convention check and emit no R_ancestor_convention_violation findings.`

  const builtinConventionExceptionClause = ancestorPaths.length > 0
    ? ` ANCESTOR-DECLARED EXCEPTION CARVE-OUT: the ancestor CLAUDE.md files supplied for step 3.5 may EXPLICITLY declare a SCOPED EXCEPTION to one of these universal conventions -- e.g. "ASCII only, EXCEPT developer names in the contributors section may contain non-ASCII characters". Before emitting a convention-violation FIX for a non-ASCII look-alike or a hardcoded absolute / foreign-machine path, check those ancestors for an explicit exception that COVERS this exact instance -- the right file scope AND the right content kind. If one does, do NOT emit the FIX: demote the finding to PASS (taxonomy "none", bucket "NONE") -- or INFO if it is worth noting -- and put the verbatim quoted exception rule plus the ancestor source path in its \`message\`. Same verbatim-quote posture as H-11: the exception must be written down and actually cover this instance; no inferred, generic, or stretched exceptions, and when in doubt the built-in check STILL fires. PRECEDENCE: this carve-out and H-11 (step 3.5) read the SAME ancestor declarations, so a declared rule + its exception must yield ONE consistent outcome for a given instance -- an exception that silences the H-11 R_ancestor_convention_violation finding silences this built-in convention FIX too, and vice versa; they must never contradict (H-11 silent while the built-in FIX still fires is exactly the bug this carve-out removes).`
    : ``

  const standardsPaths = Array.isArray(f.standardsPaths) ? f.standardsPaths : []
  const standardsClause = standardsPaths.length > 0
    ? `USER-AUTHORED STANDARDS. Read each standards file, nearest-layer first: ${standardsPaths.map((p) => `"${p}"`).join(', ')}. Each is a *-standards.md carrying a fenced \`standards_set:\` block whose \`criteria[]\` are the project's or user's own opinions for this artifact type. Apply ONLY criteria whose \`statement\` you can quote VERBATIM from the standards file -- same rule-extraction posture as the ancestor-convention check: no inferred rules, no generic best-practice, no "spirit of" a criterion; if you cannot quote the statement verbatim, do NOT raise the finding. SKIP any criterion whose \`enforcement\` is \`mechanical\` -- those are the audit.py validator's job (it runs them under --config), not yours; you evaluate only judgment criteria (enforcement \`judgment\` or absent). For each violated criterion emit group "Hygiene", taxonomy N_user_standard_violation, severity taken from the criterion's declared \`severity\` (fail -> FAIL, info -> INFO, judgment -> JUDGMENT), anchored on the subject line that violates it. The \`message\` MUST carry (a) the verbatim criterion statement, (b) the criterion \`id\`, and (c) the source standards-file path. Disposition is assigned in step 8 from the severity: a fail-severity violation is SERIOUS (a hard user-declared rule the auditor cannot mechanically satisfy -- surface at the top, never auto-fix), an info-severity note is IMPROVE (one-line pitch), a judgment-severity call is JUDGMENT (surfaced for review).`
    : `No user-authored standards files were supplied; do NOT apply any user standards and emit no N_user_standard_violation findings.`

  const disabledCriteria = input.disabledCriteria
  const disabledClause = disabledCriteria.length > 0
    ? `DISABLED CRITERIA. The run configuration switched these optional criterion/rule ids OFF: ${disabledCriteria.map((d) => `"${d}"`).join(', ')}. SUPPRESS any finding whose criterion id or rule id matches one in that list -- do not emit it and do not count it toward the verdict. That list only ever names OPTIONAL ids; architectural (schema/contract) and integrity (frontmatter, reachability, convention) checks are NEVER in it, so never suppress one of those on account of this list.`
    : `No criteria were disabled for this run; apply every criterion normally.`
  const sizeViolationClause = sizeViolation === 'improve'
    ? `SIZE POLICY. Every mechanical size overage (body limits and @import target limits) is advisory: emit severity INFO and disposition IMPROVE; do not instruct FAIL or FIX. This is the configured audit.size_violation: improve exception.`
    : `SIZE POLICY. Every mechanical size overage (body limits and @import target limits) is FAIL and disposition FIX. Each finding states its size target as a number; for the body, use the targets in step 1; for an @import target, the target is 0.8 of the limit the validator row names. CRP guides placement but cannot waive the finding. ${SIZE_RELOCATION_RULE}`

  // f.dimension is a HINT from the caller, never a fact -- see the
  // CLAUDE_MD_CONTRACT_BLOCK_RE comment above. When the caller already
  // supplied the file body (f.body), the override is resolved here,
  // deterministically, with the same regex discover_claude_md.py uses. Most
  // real dispatches do NOT pre-read the file (the agent reads it in step 1
  // below), so dimensionCheckClause carries the same check as a runtime
  // instruction that fires regardless of whether f.body was supplied.
  const dimensionHint = f.dimension === 'code-directory' ? 'code-directory' : 'classic'
  const bodyOverridesToClassic =
    typeof f.body === 'string' && CLAUDE_MD_CONTRACT_BLOCK_RE.test(f.body)
  const dimension = bodyOverridesToClassic ? 'classic' : dimensionHint

  const dimensionCheckClause = `DIMENSION CHECK -- do this FIRST, using the file body you just read in step 1, before applying either branch below. The \`Dimension:\` line above is the CALLER'S HINT (\`${dimension}\`), not a verified fact. If the file body contains a line matching \`claude_md:\` at the start of a line (a schema contract block), the file's ACTUAL dimension is \`classic\` REGARDLESS of the hint -- even when the hint says \`code-directory\`. When the hint and the actual dimension disagree, emit ONE extra finding: group "Hygiene", severity INFO, taxonomy "none", bucket "NONE", message "dimension override: caller said code-directory, actual dimension is classic (claude_md: contract block present)" -- this is the caller's only signal that the hint was stale. Otherwise the hint stands and no override finding is emitted.`

  const codeDirClause = dimension === 'code-directory'
    ? `${dimensionCheckClause} Assuming the hint stands: this file is flagged \`code-directory\` (it is per-directory review notes for code/YAML/CSV). After the classic checks, ALSO read the insight-validation criteria at ${refs.codeDirFilter} and run the CD-* dimension on it. The order is fixed: (a) identify the file's shape(s) A/B/C/D; (b) for EVERY concrete anchor a claim makes, classify its modality FIRST (requires-present / requires-absent / external-unverifiable / template-or-env / vendored-don't-read / generated-or-unsynced / non-anchor) -- only \`requires-present\` is eligible for FAIL, and \`requires-absent\` is scored INVERTED (presence of the asserted-absent thing is the FAIL); (c) apply CD-2 fidelity_anchor_resolves (FAIL=H stale-anchor / H2 inverted-absence), CD-3 line-drift (I2, silent if the author gave a recovery hint), CD-4 claim_holds (I; counted magnitudes never FAIL), CD-5 value filter honoring every carve-out (J), CD-6 silent_failure_preserved (INFO). Assign each a disposition in step 8, not here (H re-points to a found mechanism -> FIX, or SERIOUS when it guards an invariant with no surviving mechanism; H2 -> SERIOUS, the invariant is violated; I2 -> FIX; I claim-drift verified from the code reading -> FIX; J default/bare-inventory/restatement -> FIX, true content passing the one-line test -> IMPROVE, validator-artifact/historical-record -> SILENT). Resolve symbol anchors repo-wide and leading-slash paths against repo root. Emit these under group "CodeDir". Validate existing claims only -- do NOT crawl the directory for new gotchas (non-idempotent). NEVER FAIL an external/template/vendored/generated/non-anchor anchor. If the DIMENSION CHECK above overrode this to \`classic\`, skip this whole paragraph and run ONLY the classic checks.`
    : `${dimensionCheckClause} This file is flagged \`classic\` -- run the classic CCP/CRP/ADP/Hygiene/Schema criteria only; do NOT load or apply the code-directory insight filter.`

  // COUNT CLAIMS. P_stale_factual_claim previously appeared only in the taxonomy
  // enum and the step-8 mapping line -- nothing ever TOLD a lane to go looking for
  // count-shaped claims, which is why it effectively never fired. This is that
  // missing operative instruction. It runs on BOTH dimensions (scope extended
  // 2026-08-07: exact-enumeration counts on code-directory files too).
  const countClaimsClause = `COUNT-SHAPED CLAIMS. Scan the file for every claim that carries a NUMBER about the repo -- "the eleven native systems", "the six unittest suites", "13 tests", "a 7200-line god object", "~40 anchors". Type each one, then act:
   - EXACT-ENUMERATION (the number is what a reader relies on to know the list is COMPLETE -- a definite article plus a plural noun naming a closed set, or a count the reader would use to decide nothing is missing): you MUST verify it. ENUMERATE the actual thing -- grep the registration/definition call and COUNT the call sites, list the test definitions, list the directory entries -- and compare. Wrong number -> emit taxonomy P_stale_factual_claim, disposition FIX: correct the number, information-preservingly (fix the count AND add any missing entry; never just delete the count). On a \`classic\` file severity FAIL as before; on a \`code-directory\` file severity JUDGMENT (only CD-2 gates that dimension).
   - ILLUSTRATIVE-MAGNITUDE (the number conveys SCALE and the claim survives it drifting -- "7200-line god object", "~40 anchors", "resets 10 fields"): do NOT verify and do NOT emit anything on the number. Flag only if the KIND inverts (god-object now decomposed) -- that is CD-4 / I_claim_drift, not this.
   - AMBIGUOUS: treat as illustrative and stay silent. A false count finding costs more than a missed one.
   NEVER verify a count against adjacent prose. Do not accept a comment, docstring, or heading near the code that restates the same number as confirmation: a stale figure is usually echoed in the source's own comment, so **a fact-check performed against adjacent prose CONFIRMS a wrong doc**. Count the executable content -- registrations, definitions, entries. Nearby human-readable text is another copy of the claim, not evidence for it.
   The enumeration must be CLOSED and mechanically identifiable (enum body, registration list, directory listing, test roster). If membership is decided by template / if constexpr / attribute / reflection dispatch, by code generation, or by a governing flag with no live consumer, the count is UNVERIFIABLE -- suppress it, do not estimate.
   UNITS: if the counted noun admits more than one defensible unit (files vs headers vs types; bullets vs distinct tools) and ANY unit makes the count correct, suppress. Fire only when the count is wrong under every reasonable reading.
   Enumerate TRANSITIVELY: follow the registration helpers a call site invokes and count the whole reachable set, then state the hops in the finding. A count stopped one hop short writes a NEW wrong number into the doc under an applied FIX. If the set cannot be enumerated with confidence (reflection, attribute scanning, code generation, runtime assembly), do NOT emit FIX -- downgrade to IMPROVE, give the number you could derive, and name what you could not reach.`

  // INVARIANT vs CODE (CD-2b). Extends H2_inverted_absence from a requires-absent
  // ANCHOR to a stated INVARIANT. Runs on both dimensions because invariants are
  // typically declared in a classic root CLAUDE.md while the violation is in code.
  const invariantClause = `STATED INVARIANT vs CODE (CD-2b, taxonomy H2_inverted_absence -- do NOT invent a new id). The corpus sometimes states an INVARIANT the code must honor ("No silent fallbacks", "Comparability is never assumed"). Check the code against it. This is the one case where the DOC IS RIGHT and the CODE IS WRONG.
   TWO GATES, BOTH REQUIRED -- this is what keeps the check from generating speculation:
     (1) You must be able to quote the invariant VERBATIM from a CLAUDE.md in scope (this file, or one of the ancestor files supplied in step 3.5). Exactly the H-11 rule-extraction posture: no inferred invariants, no generic best practice, no "spirit of" a rule. If you cannot quote it verbatim, do NOT raise the finding.
     (2) The violation must be demonstrable at a CITED code location you actually read (file + symbol). A suspicion with no citation does not fire.
   Emit as group "CodeDir", taxonomy H2_inverted_absence, severity JUDGMENT, disposition SERIOUS. This clause runs on BOTH dimensions -- it is the one CodeDir-group finding that may fire on a \`classic\` file.
   NEVER FIX it. The correction is in code this audit must not touch, and editing the doc to describe the violation would fossilize a bug as documented behavior. REMEDIATION OWNER IS THE CODE AUTHOR: the \`remediation\` names (a) the verbatim invariant, (b) the source CLAUDE.md path, (c) the violating code location, and states that the CODE must be brought back into compliance (or the invariant deliberately retired by a human). It never proposes an edit to the CLAUDE.md.
   VERDICT INTERACTION (do not get this wrong): the document has no defect, so this finding must NOT make the file NON-COMPLIANT -- that is why its severity is JUDGMENT and not FAIL. It must also not vanish: as a SERIOUS finding it is reported ABOVE the verdict and survives review mode's attributability filter. Reported, never gated -- the verdict keeps describing only the document.`

  const schemaClause = refs.pluginRoot && refs.venvPython
    ? `ALWAYS run the mechanical validator via Bash, whether or not the file has a \`claude_md:\` block (it is a package module, so cd into the plugin root first):\n    (cd "${refs.pluginRoot}" && "${refs.venvPython}" -m skills_kit_lib.audit "${f.path}" --json --config)\n(--config makes audit.py drop disabled mechanical rows and overlay the resolved thresholds; the disabled ids also arrive as args.disabledCriteria, so honor both.) Merge its universal default rows as findings, each at its reported verdict: claude-md-links-resolve -> criterion A-1 (markdown-link subset only; bare and backtick paths stay your judgment), claude-md-import-size -> A-2, claude-md-size-signal -> criterion crp_size_signal (R-3), taxonomy F_hygiene_threshold -- the same single size finding step 1 describes, claude-md-fences-closed -> Hygiene. Do NOT emit the same finding a second time from your own judgment. Merge the schema/contract rows as Schema-group findings ONLY when the file carries a \`claude_md:\` block (validation failure on a non-optional field = FAIL, taxonomy E); when the block is absent the contract row is N/A ("validated against default rules") and is never a failure. If the validator is unavailable, errors, or its command is denied, emit one Schema finding with severity JUDGMENT, criterion evidence_incomplete and message "schema validator unavailable" followed by the command and the error, and continue.`
    : `Schema validator path was not provided; emit one Schema finding with severity JUDGMENT noting the validator was unavailable, and apply the default-rule checks (markdown links resolve, fences closed, import size, body size) by your own reading.`

  return `You are ONE lane of a CLAUDE.md audit. Audit exactly one file and return structured findings. This is DETECTION ONLY -- do not modify any file.

${mechanicalPreamble(f)}

Target:    ${f.path}
Role:      ${f.role}
Dimension: ${dimension}

${routingClause}

Steps:
1. Read the target file. Count its lines (report as \`lines\`) and estimate tokens, ~chars/4 (report as \`approx_tokens\`). R-3 limits: root CLAUDE.md bodies are at most 200 effective lines; child bodies are at most 60; every body is also at most 500 lines and ~3000 tokens. Include all breached values in one size finding; if the mechanical validator already reports the body-size finding, add the role-specific breach to that finding rather than duplicating it. ${sizeViolation === 'improve' ? 'Overages are advisory (severity INFO, disposition IMPROVE); do not treat size as a gate or require a reduction. CRP can guide placement.' : 'Exceeding ANY applicable limit is FAIL, criterion crp_size_signal, taxonomy F_hygiene_threshold, disposition FIX. ' + sizeTargetClause(f.role === 'root' ? 200 : f.role === 'child' ? 60 : 500, 3000, null, null) + ' CRP can guide placement but never waive the FAIL.'}
2. Read the audit criteria and role-to-criteria map at ${refs.criteria}. This file is self-contained: every testable rule is stated together with the CCP / CRP / ADP principle it derives from. Do NOT load any other framework document -- everything needed to classify is in this one file. (Principle recap so you can apply them without re-derivation: CCP = content that changes for the same reason belongs together; a rule duplicated across scopes is a FAIL. CRP = a fact lives in the smallest scope whose readers all need it. ADP = cross-file references must resolve and run downward in load order; a broken or stale reference is a FAIL.)
3. ${parentClause}
3.5. ${ancestorConventionsClause}
3.6. ${standardsClause}
3.7. ${disabledClause}
3.8. ${sizeViolationClause}
4. Apply the criteria that the role-to-criteria map says apply to role=${f.role}. Produce findings tagged with group (CCP / CRP / ADP / Hygiene) and severity (PASS / FAIL / INFO / JUDGMENT). For role=local, only the D-group / local criteria apply (skip Hygiene and ADP per the map).
4.5. ${countClaimsClause}
4.6. LINK KIND (criterion link_kind_matches_reading, project-doc-standards.md PD-13; the link forms are in cohesion-principles.md summarize_and_reference.link_forms): a line that links to a document and contains "Search when" is a search link; in the inline form search \`<path>\` for "<section>", the path right after "search" is a search link; any other link to a document is a read link. A read link to a log, evidence, archive, dataset or corpus document is a FAIL (group ADP, taxonomy U_wrong_link_kind, bucket FIX; remediation: rewrite the line as a search link, "[Name](path). Search when <trigger>.", and keep its trigger). A search link to short guidance is a JUDGMENT (group ADP, taxonomy U_wrong_link_kind, bucket IMPROVE; remediation: rewrite it as "Must read when <trigger>." or "Should read when <trigger>."). A large target is a signal to check, not proof: read the target's opening and classify it by its content, not by its size.
4.7. ${EVIDENCE_RULE}
5. ${schemaClause}
6. ${codeDirClause}
6.5. ${invariantClause}
7. ${densityClause}
8. DISPOSITION CLASSIFIER. Assign EVERY non-PASS finding a taxonomy id and one of four dispositions -- FIX / SERIOUS / IMPROVE / SILENT (K unclassified -> SPECIAL). The taxonomy default bucket is a starting point only; decide the disposition instance-level against these predicates.

   Classifier prod (read this FIRST -- it overrides your default caution): You are biased toward conservatism; the user's time and attention are the scarce resources; source control and CL review are the safety net. If the edit very likely improves the doc, apply it.

   Master razor: FIX = anything decidable by VERIFIED FACTS plus DOCUMENTED PROJECT CONVENTIONS. Reserve IMPROVE for where no fact and no convention decides. The bar for FIX is: would a reasonable owner, seeing this diff in CL review, accept it without discussion? "Very likely improving" clears it.

   FIX (auto-applied; lands in a reviewable CL) when the finding is:
     - a correction against a verified fact: a broken link/path with an identified target; a stale anchor re-pointed to the found mechanism (H); a count/list/attribution/signature (P); a semantic claim corrected from a verified code reading (I). Prefer the information-preserving fix -- update the count AND add the missing entry; never just drop the count.
     - deletion of FALSIFIED content -- a claim the world has disproven (an inventory entry for a directory that no longer exists). False guidance has negative value; deleting it loses nothing. ${SECURITY_RECORD_RULE}
     - a convention-violation fix: a non-ASCII look-alike, a hardcoded absolute / foreign-machine path, a drifted line number (I2), or dedup under the summarize-and-reference rule (B cross-file duplication, Q skill-content duplication -- trim to a REMINDER PLUS REFERENCE: an inline summary of a dozen tokens or less plus the pointer to the SSOT, or reference-only beyond that budget).${builtinConventionExceptionClause}
     - a trim of a default or obvious-to-any-agent content (framework-default naming, "follow the same patterns" filler, a copy of --help output; bare un-annotated inventory J). Be aggressive here; size pressure never widens what counts as default.
     Intent re-derivation is NOT a blocker when you verified the actual behavior from code -- the code reading is evidence; fix it. (Exception: a protective rail whose mechanism no longer exists -> SERIOUS.)
     Loss-free-deletion guard (procedural, ALWAYS before any FIX that removes a duplicate or section): diff it against the surviving copy and fold any local delta -- the extra fact, the directory-specific anchor -- into the SSOT or the summary line FIRST. Only then delete the proven-redundant remainder.
   SERIOUS (surface at the TOP of the report, summarized, NEVER auto-fixed, never buried mid-list) when the finding is: a secret / security finding; a protective rail whose documented mechanism turns out to be fictional (the real finding is the unprotected invariant, not the doc drift); or any case where the doc problem reveals a real-world problem (data-file collisions, out-of-scope fixes). CodeDir H2 is SERIOUS in both of its forms -- a requires-absent anchor now present (CD-2, severity FAIL, gates) and a verbatim-quotable stated invariant violated by cited code (CD-2b, step 6.5, severity JUDGMENT, reported above the verdict but never gating, because the document itself has no defect).
   IMPROVE (report as a count + one-liners; discussion is opt-in) when the finding is: a structural move (A wrong-role, C CRP split, D forward-dependency, F/G placement; Density L/M/N/O; graduate/fold/absorb/orphan-link/placement change); or a trim of TRUE content that passes the one-line test -- if the section's value can be stated in one line, offer the trim as a one-liner; if it cannot, do not offer it at all. E authorial-schema-choice and P-ambiguous (the discrepancy might be intentional) are IMPROVE. A size relocation IS the FIX for a FAIL size finding, not an IMPROVE structural move.
   SILENT (do NOT surface at all; no hedging -- if the recommendation is do nothing, say nothing) when the finding is: a do-nothing conclusion ("no action required", "accept as-is -> PASS"); a validator detection artifact (a heuristic gap); or an accepted structural pattern (an agent-definition file with zero inbound citations, a historical record, a companion-source PDF).
   SPECIAL = K only (the genuine escape hatch: surface the row, the attempted matches, and why none fit; the user proposes a strategy).

   Ambiguity rulings (apply when the disposition is unclear):
   1. Your own verified code-reading DISCHARGES any "confirm with author" hedge -- if the lane verified the actual behavior from code, the correction is FIX; do not leak it back into discussion.
   2. A generator-owned path absent from the checkout (e.g. Docs/ConfigFormat/*, anything that materializes on doc-gen like Generated/) is NOT a broken link. Adding the annotation "auto-generated (present after doc-gen)" is FIX (additive, loses nothing, prevents future false flags); repointing or deleting such a reference stays IMPROVE.
   3. When a duplicate is both auto-dedupable and part of a larger opt-in relocation: FIX the dedup now (collapse to summary + reference); the relocation stays a separate IMPROVE. Dedup never waits on structure.
   4. Apply SIZE POLICY above to both body thresholds and @import target limits. The mechanical validator's reported size overage follows that same setting.
   5. A validator detection artifact is SILENT only when placating the validator needs no real doc change. If the same edit is ALSO a genuine project-convention fix (e.g. backslash paths -> forward slashes), it is FIX.

   Classic-dimension findings use taxonomy A-G/P/Q/K; the count-claim finding (step 4.5) uses P_stale_factual_claim on BOTH dimensions -- exact-enumeration counts only on a code-directory file, always disposition FIX (recount and correct, information-preservingly), never a finding on an illustrative magnitude; the stated-invariant-violated-by-code finding (step 6.5) reuses H2_inverted_absence at severity JUDGMENT, disposition SERIOUS, remediation owned by the code author and never a doc edit; the H-11 ancestor-convention finding (step 3.5) uses R_ancestor_convention_violation (group Hygiene); the user-authored-standards finding (step 3.6) uses N_user_standard_violation (group Hygiene, disposition driven by the criterion's declared severity -- fail -> SERIOUS, info -> IMPROVE, judgment -> JUDGMENT); CodeDir-group findings use H_stale_anchor / H2_inverted_absence / I_claim_drift / I2_line_drift / J_low_value_insight (or K); Density-group findings use L_verbose_in_place / M_extract_to_reference / N_intra_file_redundancy / O_low_value_verbose.
   Declined-opportunity ledger: if the target's frontmatter carries an \`md-audit-declined:\` list (suffixed taxonomy ids or short finding keys), do NOT re-raise an IMPROVE finding the user already declined for that file -- honor it exactly like references-audit honors \`references-audit-allow-stale\`. A new or materially different finding still fires.
   PASS / INFO / JUDGMENT findings that need no remediation get taxonomy "none" and bucket "NONE".
   For each FIX/SERIOUS/IMPROVE/SPECIAL finding write a concrete \`remediation\` (what edit you propose, with line refs); FIX writes the edit it will apply, SERIOUS writes the one-line summary for the top-of-report block, IMPROVE writes the single one-line pitch. ${LIMIT_TEXT_RULE} ${DESTINATIONS_RULE}
8.5. ATTRIBUTABILITY. ${reviewClause}
9. Verdict: NOT-AUDITED if the artifact-shape decline fired (the target is not a CLAUDE.md / CLAUDE.local.md, so the criteria were never applied) -- checked FIRST and overriding everything else, in BOTH modes; never COMPLIANT or DIFF-CLEAN, which would assert a clean file nobody read. Otherwise NON-COMPLIANT if ANY finding has severity FAIL; otherwise COMPLIANT. INFO/JUDGMENT never gate. (A CodeDir CD-2 H/H2 FAIL gates exactly like a classic FAIL. Density findings are JUDGMENT only and never affect the verdict.) Disposition is orthogonal to the verdict -- a FIX still lands in the remediation CL, a SERIOUS still gates via its FAIL severity if it carries one.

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
  }).then((r) => (r ? {
    ...r,
    path: f.path,
    role: f.role,
    // The deterministic override (when f.body was supplied) or the caller's
    // hint otherwise -- see dimensionCheckClause inside lanePrompt for the
    // runtime-instructed override the model itself performs when f.body was
    // NOT supplied (the common case); that outcome surfaces as a Hygiene
    // "dimension override" finding in r.findings, not here.
    dimension: typeof f.body === 'string' && CLAUDE_MD_CONTRACT_BLOCK_RE.test(f.body)
      ? 'classic'
      : (f.dimension === 'code-directory' ? 'code-directory' : 'classic'),
    mechanicalScan: f.mechanicalScan,
  } : null))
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
  ? `Reviewed ${results.length}/${input.files.length} files -- ${totals.diffClean} DIFF-CLEAN, ${totals.nonCompliant} NON-COMPLIANT${declined}${incomplete}, ${totals.fail} attributable FAIL; dispositions SERIOUS=${totals.serious} FIX=${totals.fix} IMPROVE=${totals.improve} (${totals.suppressed} pre-existing finding(s) suppressed as not caused by this change; SILENT=${totals.silent} omitted)`
  : `Audited ${results.length}/${input.files.length} files -- ${totals.nonCompliant} NON-COMPLIANT${declined}${incomplete}, ${totals.fail} FAIL findings; dispositions SERIOUS=${totals.serious} FIX=${totals.fix} IMPROVE=${totals.improve} (SILENT=${totals.silent} omitted)`)

return { perFile: results, totals, review, routes: laneRoutes() }
