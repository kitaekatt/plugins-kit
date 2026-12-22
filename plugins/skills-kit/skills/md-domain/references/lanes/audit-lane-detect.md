# Audit lane: Steps 2 and 2a (detect and decline)

### Step 2 -- DETECT (before-Q&A)

Choose execution mode by file count; the threshold equalizes the Workflow tool's
per-run overhead.

- **ONE file (non-review)** -- audit inline in the main loop.
- **TWO OR MORE files, or ANY count in review mode** -- call the Workflow tool
  with the script
  `"${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/workflow/<artifact>-detect.js"`
  (passed as described in "Passing a lane script to the Workflow tool" below)
  and `args = { files:[{path, ...artifact signals, ancestorClaudeMdPaths, standardsPaths, preImagePath}], disabledCriteria, sizeViolation, review, refs, laneModels, maxConcurrent? }`
  (`laneModels` = the family's entry from `resolve_standards.py`'s `lane_models`).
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
  (`../references-finding-taxonomy.md` -- the disposition model, with a Must
  read pointer to `../references-finding-categories.md` for the A-K detection
  signals and remediation defaults; standardsDoc is the fallback when absent).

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
the Workflow call.

Do not nest lane scripts: no nested `workflow({scriptPath})` call inside a
script, and no inlined multi-script driver. Run each lane as its own top-level
Workflow call, staged as above, with the
args built from the prior stage's output embedded through `--args-file` -- the
route this procedure already takes:
DETECT returns `{ perFile, totals, review }`, the Q&A gate decides, and Step 5
builds the REMEDIATE call's `args` from the decided findings, so the two stages
never share a script.

**REVIEW MODE OVERRIDE: the threshold is 1.** Always use the Workflow path, even
for a single file. A review-mode verdict gates a submit, so it must not depend on
whatever model the session happens to be running; only the lane takes its model +
effort from `lane_models` and enforces the schema. Never run a review-mode detect
inline as a gate; the only inline case is the labelled advisory run described
under the fallback below.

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
finding.** This generalizes the PD-1 contract to the three per-file lanes (`audit_references` has no decline branch).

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
  `artifact_shape_not_claude_md`) -- deliberately unlettered. Its bucket is
  IMPROVE although its severity is INFO, because it carries a remediation.

The verdict rule:

- **`NOT-AUDITED` is checked FIRST and overrides everything else**, in BOTH
  modes. A verdict is a claim about criteria that were applied, and none were.
- `NOT-AUDITED` is **not a passing verdict** and is **never folded into the
  COMPLIANT / DIFF-CLEAN counts**. A caller gating on those must be able to tell
  "clean" from "nobody read it".
- The review reducer passes `NOT-AUDITED` through relabel UNTOUCHED and counts it
  APART from `diffClean`.
