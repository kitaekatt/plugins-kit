# Project Document Standards

What a good **project document** looks like. A project document is a standalone
reference doc that is not a `SKILL.md`, not a `CLAUDE.md`, and not a skill
reference. The standards are organized by cohesion principle (Placement / CRP /
ADP / CCP) plus named roles and universal hygiene. Each criterion has a testable
rule and a severity (FAIL / JUDGMENT / INFO / PASS).

Both md-domain lanes read this doc: the **audit lane** applies the criteria to
detect violations, and the **generation lane** applies them in the opposite
direction to produce a compliant doc.

The placement principles these criteria derive from live in
[cohesion-principles](../cohesion-principles.md), specifically the
`project_reference_md` per-artifact role and the `skill_maturation_pipeline`.
When the two diverge, cohesion-principles wins; this file gets updated to match.

## What is a project document

A *project document* is a standalone reference doc that is:

- **NOT** a `SKILL.md` (audited by the skill lane),
- **NOT** a `CLAUDE.md` / `CLAUDE.local.md` (audited by the claude-md lane),
- **NOT** inside a `*/skills/*/references/` folder (those are skill references,
  audited by the skill lane under `skill-standards.md` section 10).

It lives at a project-level path -- `Docs/*.md`, `Docs/**/*.md.html` (Markdeep),
`.claude/docs/*.md`, `<subsystem>/docs/*.md` -- or is a README / design note /
hand-off plan (`plain_md`). `discover.py` classifies each candidate
`project_doc` / `skill_reference` / `other_claude_artifact` and computes the
mechanical signals the criteria use (effective lines, approx tokens, inbound
citation count).

These are the **generic** cohesion standards. They do NOT impose a specific
project's documentation-home policy (e.g. "design docs go in Docs/, agent
quick-refs go in .claude/docs/") -- that belongs in the project's own CLAUDE.md,
layered on top of these criteria.

## Placement (maturation / home)

Project references are the **escape-hatch / nursery** for still-emerging
content, not a permanent home. When content stabilizes it moves to its
**trigger-appropriate mature home** -- and a skill is **NOT** the default home
for all reference content. The placement question is: what is the natural
TRIGGER for needing this knowledge (cohesion-principles
`placement_follows_trigger_shape`)? A **task-shaped** trigger (a verb the
session performs) homes to a skill; a **location-shaped** trigger (knowledge
scoped to a directory) homes to that directory's CLAUDE.md -- the preferred home
for directory-scoped knowledge, since a CLAUDE.md auto-loads when any file
beneath it is touched, at zero session-wide context cost. The placement criteria
check whether the content has stabilized past the nursery stage and, if so,
route it by trigger shape.

### PD-1. Genuine project doc, not a mis-placed skill reference

**Rule:** the target is classified `project_doc` by discover.py. A file inside a
`*/skills/*/references/` folder is a skill reference, audited via
`/md-domain audit skill` (skill-standards.md section 10, which reads the
reference's own prose); a `CLAUDE.md` / `SKILL.md` is audited by its own lane.

**Test:** read discover.py `kind`. If `skill_reference` or
`other_claude_artifact`, emit one routing finding (taxonomy
A_misclassified_skill_ref) and skip the rest.

**Severity:** INFO (a routing note, not a defect in the file).

**Verdict:** `NOT-AUDITED` -- never `COMPLIANT`. Skipping the rest of the
criteria means this audit never read the file, so it cannot report a passing
verdict; a caller gating on one would read "audited, clean" where the truth is
"declined, not my department". The routing finding carries bucket IMPROVE (not
SILENT) so the decline is visible next to the verdict, and its `remediation`
names the auditor that should read the file.

### PD-2. Content earns its place as a project doc (maturation)

**Rule:** apply these exclusions before testing maturity or choosing a home. If
one applies, the document is not a maturation candidate, and PD-2 returns PASS:

- **Static reference text.** Content that reads the same whenever it is loaded
  is not a maturation candidate. Examples are a platform fact table, a format
  specification, and a lookup. It stays a project doc and never becomes a
  skill. This exclusion does not cover opinions or world knowledge (a style
  guide, lore) that have no location home and apply across tasks: those are
  invoked by the broad activity they inform, so they are task-shaped and route
  through branch 1 below. Provenance: `cohesion-principles.md`, the
  `skill_packaging_razor` step_1 `if_no` clause.
- **Maintainer-only material at a published-plugin boundary.** Everything under
  a published plugin directory is copied into a consumer's plugin cache. Ask,
  "Who reads this on a machine that is not ours?" If the answer is nobody, keep
  it as a project doc. Branch D cannot move it into a published skill's
  `references/`. Provenance: the plugin-cache publication boundary, which a
  repo that publishes plugins declares in an ancestor CLAUDE.md.
- **Dated record role.** A document that qualifies for PD-12's `record` role is
  not a maturation candidate; return PASS before choosing B, C, or D.

For all other documents, if the content has stabilized past the nursery stage,
route it to its trigger-appropriate mature home. Match the home to the natural
TRIGGER SHAPE (not "always a skill"):

1. **Graduate to a skill** (taxonomy B_graduate_to_skill) -- ONLY when the
   trigger is **task-shaped**: a VERB the session performs (authoring an X,
   running an evaluator, classifying a CL), needed wherever in the tree the
   activity happens, and the content fits a skill type (procedure -> technique;
   rule+counter -> discipline; lookup table -> reference; tool/API wrapper ->
   capability), or it is opinion / world knowledge with no location home that
   applies across tasks (a narrative style guide is invoked when writing player
   text, though the skill itself writes nothing). A skill is loaded by matching
   the session-wide skill list -- the right home for activity-triggered
   knowledge.
2. **Fold into / reference from a directory CLAUDE.md** (taxonomy
   C_fold_into_claude_md) -- the **preferred** home for **location-shaped**
   knowledge (scoped to a directory: a config subtree, source dirs, a package)
   and for small load-bearing tips. A directory CLAUDE.md auto-loads when any
   file beneath it is touched -- the exactly-right trigger for directory-scoped
   knowledge, at zero session-wide context cost. This is preferred over B/D when
   the trigger is location-shaped, **not** a lesser fallback.
3. **Move into an existing skill** (taxonomy D_move_into_existing_skill) -- an
   existing (task-shaped) skill already owns the topic; the content belongs in
   that skill's `references/`, not as a parallel project doc.

Knowledge with BOTH shapes: prefer the **location home**
(C_fold_into_claude_md); a skill may point at it via summarize-and-reference.

**Why:** `placement_follows_trigger_shape` + `skill_maturation_pipeline`. A
skill spends session-wide context budget and fires by description match; a
directory CLAUDE.md spends nothing until the session works under the directory,
then loads precisely. Matching the home to the trigger shape puts
directory-scoped knowledge where it costs nothing and loads exactly, and
reserves skills for activity-triggered knowledge. Skills-kit is NOT of the view
that all mature documentation graduates to a skill.

**Test:** apply the three exclusions first. If one matches, return PASS without
selecting B, C, or D. For the remaining document, ask "what is the natural
trigger for needing this?" A document that opens by naming the ACTIVITY it
precedes is task-shaped, regardless of the directory that contains its subject
matter. A verb -> task-shaped (skill, B). Working under a directory ->
location-shaped (directory CLAUDE.md, C). Do NOT recommend skill-graduation for
location-scoped knowledge. If the content is still genuinely unstructured /
emerging, no signal fires and the doc is correctly a project doc (PASS).

**Severity:** JUDGMENT (INFO-level). A project doc doing useful work where it
sits is COMPLIANT -- reaching the mature home is an opportunity, never a defect.

## CRP (single reading task)

CRP says: every reader who lands on the doc should need all of it.

PD-3 and PD-7 apply only to agent-read docs: a seed (a CLAUDE.md, an AGENTS.md,
a SKILL.md or a skill's reference doc) reaches the doc through read links in
markdown files, directly or through a chain of markdown docs (PD-13;
`discover_all.py` and `discover_project_doc.py` field `readReach`). A
non-markdown file (YAML, JSON, a script, settings) is never a seed or a link in
the chain. An unread doc
is audited only on request, and no size criterion applies to it.

### PD-3. Unitary reading task

**Rule:** all sections of the doc fire on the same sub-trigger. A doc bundling
content that fires on different sub-triggers (a setup guide + an API reference
table + a troubleshooting log) serves multiple reading tasks and should split,
each part landing at the scope whose readers all need it.

**Why CRP:** a reader who needs the setup guide does not need the
troubleshooting log; bundling them taxes every reader with content they did not
come for.

**Test:** enumerate the doc's sections; for each, judge whether it loads in the
same situation as the others. Size remediation is independent of the CRP
placement judgment below: every breached size threshold is a hard FAIL routed
to FIX.

**Severity:** JUDGMENT. Split (taxonomy E_crp_split) only when a CRP-passing
decomposition genuinely exists.

### PD-7 (CRP size limit). Body over threshold

**Rule:** effective lines > 500 or approx tokens > 3000 is a hard FAIL and
must be remediated to 0.8X or less. CRP may guide placement but cannot waive
the size failure.

**Test:** mechanical, from discover.py. Route the finding to FIX.

**Severity:** FAIL (taxonomy J_size_signal, disposition FIX). A large
single-task doc is still over the stated limit.

**Remedy (move-only):** relocate blocks to named destinations (an existing
file or a new one) and leave a pointer line for each, in a link form from
`summarize_and_reference.link_forms` in `../cohesion-principles.md`. Every
destination stays in the doc's directory scope: the doc's own directory or
below it, where the nearest CLAUDE.md at or above the destination's directory
is the same as the doc's (never a subdirectory with its own CLAUDE.md, a
sibling, a parent, or a CLAUDE.md, CLAUDE.local.md or AGENTS.md file). Size
never changes the directory: a destination over its own limit is its own PD-7
finding, and moving content to another directory is only the remedy of a
scoping finding with a cited cause, never part of a size plan. Removal is
limited to falsified, duplicated or default content; verified content is never
shortened or reworded to meet the target. When no relocation plan reaches
0.8X, the finding states the shortfall and stays open.

## ADP (load-graph direction + discoverability)

ADP says: file references run downward in load order, and the doc must be
reachable in the graph.

### PD-4. Discoverability (not an orphan)

**Rule:** a project doc is loaded on demand when a `CLAUDE.md` / `SKILL.md` /
sibling doc cites it by name. A doc with zero inbound citations is an orphan --
nothing in the agent load graph points to it, so it never loads for an agent.

**Why ADP:** an orphan is an unreachable node. For agent-facing docs this is a
dead edge.

**Test:** discover.py `inbound_citations == 0`.

**Severity:** JUDGMENT (taxonomy H_orphan). NEVER auto-FAIL: a project doc can
legitimately serve human readers who open it directly (a published design
record, a runbook, onboarding material). The audit surfaces the orphan; the user
decides among: add a CLAUDE.md pointer (make it agent-reachable), retire it
(dead), or accept it (intentionally human-only -> PASS).

### PD-5. One-hop-deep cross-references

**Rule:** a project doc may cite a sibling project doc or a SKILL.md by name
(informational pointer), but a cross-reference *chain* (A -> B -> C as a
required reading path) is prohibited -- readers tend to stop at the second hop.

**Why ADP:** deeper chains leave readers with partial content.

**Test:** scan outbound doc-to-doc citations; verify the cited doc is
understandable without requiring a further citation.

**Severity:** FAIL (taxonomy F_chained_reference) on chains deeper than one hop.

### PD-6. No back-reference into CLAUDE.md sections

**Rule:** a project doc is loaded AFTER the CLAUDE.md that cites it. It must not
cite CLAUDE.md *section content* as a dependency (that reverses load order). It
may name the CLAUDE.md as an orientation surface.

**Why ADP:** citing back into an upstream surface reverses the load direction;
the reference runs after CLAUDE.md and cannot depend on having re-read it.

**Test:** for each `CLAUDE.md` mention, ask "must the reader read that section to
act on this passage?" If yes, the passage is incomplete and fails. If the
passage states the rule and its reason inline, the section name is provenance
and passes. This is true even when the phrasing sounds dependent, such as "Per
the root CLAUDE.md submit gate..." or "See the anti-pattern in CLAUDE.md."

PASS shapes -- both name a CLAUDE.md section and both pass, because the reader
never has to go and read it:

- A passage that states a working rule and the reason behind it in full, then
  names the CLAUDE.md section the rule came from. The name is attribution.
- A passage that opens "Per the root CLAUDE.md <named> gate ..." and then sets
  out that gate's criteria inline. Dependent-sounding phrasing followed by a
  complete statement is still a complete statement.

**Severity:** FAIL (taxonomy G_claude_md_back_reference) on dependency
back-citations.

### PD-13. Link kind matches how the target is read

**Rule:** a line that links to a document uses one of the link forms in
[cohesion-principles](../cohesion-principles.md) `summarize_and_reference.link_forms`.
A line with "Search when" is a search link. The inline form
search `<path>` for "<section>" (for example: search `docs/DECISIONS.md` for
"Moments (5 Dec)") is also a search link, for that path only. Any other link is
a read link. A
read link puts its target in the agent-read group (PD-3 and PD-7 apply); a
search link does not.

**Why ADP:** the link kind is the edge type of the load graph. A read link to a
record loads the whole record for a fact that a search finds. A search link to
short guidance hides guidance that the reader needs whole.

**Test:** for each link to a document, classify the target by its content.

- A read link to a log, evidence, archive, dataset or corpus document is a FAIL
  (taxonomy U_wrong_link_kind, disposition FIX): rewrite the line as a search
  link and keep its trigger.
- A search link to short guidance is a JUDGMENT (taxonomy U_wrong_link_kind,
  disposition IMPROVE): rewrite the line as a read link.
- A large target is a signal to check, not proof. Classify the target by its
  content, not by its size.

## CCP (no duplication of skill content)

CCP/SSOT says: when a skill owns a topic, its `references/` is the single source
of truth.

### PD-8. No duplication of skill content

**Rule:** a project doc must not restate content that already lives in a skill.
When a skill exists for the doc's topic, the doc should collapse to a pointer
(`for X, invoke /skill-name`).

**Why CCP/SSOT:** two copies drift independently; the project doc and the skill
diverge.

**Test:** check whether a skill covers the doc's topic and whether the doc
restates (rather than points at) that skill's content.

**Severity:** FAIL (taxonomy I_duplicates_skill) on live parallel duplication.
INFO when the project ref predates the skill and graduation is in progress.
(FAIL is the compliance severity; the remediation disposition is IMPROVE --
opt-in -- because the loss-free precondition below is a judgment no auto-apply
pass can satisfy.)

## Named roles (README, generated artifacts, dated records)

Three per-artifact roles override the generic project-doc criteria.
`discover.py` computes the README and generated-artifact signals mechanically
(`role_hint`, `generated` / `generation_record`); the audit lane identifies the
`record` role from the opening marker defined by PD-12.

### PD-9. README is the derived human brief (readme_md role)

**Rule:** a README (`role_hint == "readme"`) is judged under the
cohesion-principles `readme_md` role, NOT the generic project-doc criteria.
Readers are humans and web crawlers; the agent-facing copy (CLAUDE.md / skill
graph) is the SSOT and README is the derived brief. Two consequences:

1. **Tolerated overlap:** identity/architecture overlap with the root CLAUDE.md
   at the identity-sentence grain is NOT a duplication finding (skip PD-8 for
   that overlap). INFO when the overlap grows past the brief grain into
   synchronized multi-section restatement.
2. **No stranded agent facts (FAIL):** every command, convention, or schema
   present in README must also be reachable through the CLAUDE.md / skill graph.
   Agents never load README; a README-only fact is invisible to every session.

**Also skipped for READMEs:** PD-2 maturation (a README never graduates to a
skill) and PD-4 orphan (a README is intentionally human-facing; zero inbound
citations is its normal state).

**Test:** for each command block / convention / schema in the README, verify the
fact (or its SSOT) is reachable from a CLAUDE.md or skill surface.

**Severity:** FAIL (taxonomy L_readme_stranded_fact) on stranded agent-relevant
facts; INFO on overlap past the identity-sentence grain.

### PD-10. Machine-emitted artifacts: provenance only (machine_emitted_artifact role)

**Rule:** a committed generated output (`generated == true` -- identified by a
generation-record sidecar like `<name>.params.json`, or an in-file generation
marker in the first ~20 lines) is exempt from ALL other criteria -- the
authored-doc criteria (PD-2 maturation, PD-3 CRP split, PD-4 orphan, PD-8
duplication, size limits) AND the hygiene criteria including PD-H1 link
resolution (a broken-looking string in generated output is the generator's
business; regenerating fixes it). One check applies: the generator or session
provenance is named -- which the identifying signal itself establishes.

**Minimum marker content:** an in-file generation marker qualifies as provenance
ONLY if it names the generator (tool, script, model, or session) or states the
regeneration command/recipe. A bare assertion of generated-ness (e.g. "this
document is generated analysis") does NOT qualify -- it asserts generated-ness
without establishing provenance. A generation-record sidecar always qualifies
(it is machine-readable by construction).

**The FAIL case:** a doc that *claims* to be generated (title/header says
"generated", user asserts it) but carries neither a sidecar nor a qualifying
in-file marker -- unverifiable provenance (taxonomy
M_generated_missing_provenance). This includes a bare generated-assertion with
no named generator. Remediation: add a machine-readable generation record (the
sidecar pattern -- a `<name>.params.json` recording exactly how to regenerate --
is the proven shape) or an explicit in-file marker naming the generator.

**Test:** mechanical, from discover.py `generated` / `generation_record`. When
`generation_record` is marker-type (in-file, not sidecar), the lane additionally
verifies the marker meets the minimum-content bar above -- a marker signal alone
does not end the check.

**Severity:** PASS with provenance (all other criteria skipped); FAIL (taxonomy
M_generated_missing_provenance) on claimed-generated without a signal, including
a signal that fails the minimum-content bar.

### PD-12. Dated records: observation provenance (record role)

**Rule:** an authored document whose opening (first ~20 lines) declares that it
records observations against a state at a stated time has the `record` role. A
dated audit, measurement, incident record, or survey can qualify. The role is
exempt only from criteria that assume live guidance: PD-2 maturation, PD-8
duplication, PD-H1 link resolution, and the mechanical
`N_broken_link_identified_target` and `R_stale_anchor` checks. Repointing or
replacing historical evidence can falsify the record. All other criteria still
apply, including PD-4 discoverability, PD-11 ancestor
conventions, and the ASCII (`O_non_ascii_lookalike`) and absolute-path
(`P_foreign_absolute_path`) checks.

**Minimum marker content:** an opening marker qualifies ONLY if it declares the
document to be a record rather than standing guidance, names WHAT state or
subject was observed, and gives WHEN it was observed as an absolute date,
timestamp, or bounded date range. The combination must let a reader identify
which state the claims describe. A date by itself or a narrative about past
events does NOT qualify.

**The FAIL case:** a doc that *claims* the `record` role (its title/header calls
it a record or historical evidence, or the user asserts the role) but its
opening marker omits WHAT was observed or WHEN -- unverifiable observation
provenance (taxonomy `T_dated_record_missing_provenance`). This includes a bare,
undated assertion of historicalness. Remediation: add an opening marker that
names both the observed subject/state and its absolute observation time.

**Test:** read the first ~20 lines before applying PD-2, PD-8, PD-H1, N, or R.
A qualifying marker assigns the `record` role: skip only those exempt criteria
and apply the rest. A claimed role with an incomplete marker fails. A document
that merely mentions a date or describes past events claims no role and remains
subject to every generic project-doc criterion.

**Severity:** PASS with a qualifying marker; FAIL (taxonomy
`T_dated_record_missing_provenance`) on a claimed `record` role without one.
Bucket IMPROVE, matching PD-10, because missing provenance requires author
knowledge and cannot be inferred safely for an automatic edit.

## Hygiene (universal)

### PD-H1. Outbound file links resolve

Every path-like reference in the doc (`see docs/X.md`, relative links) resolves
to a file that exists.

**Severity:** FAIL on broken file-path references.

### PD-H2. Cross-reference (skill-link) integrity is out of scope

Broken `/skill-name` and `skill: "..."` references are NOT checked here --
`/md-domain audit references` owns skill-link integrity. This audit checks doc-to-doc
one-hop discipline (PD-5) and file-path resolution (PD-H1) only. Do not
duplicate the references-audit scan.

### PD-11. Obeys ancestor-declared conventions

A convention EXPLICITLY declared in an ancestor CLAUDE.md (ASCII-only mandates,
"no absolute paths in shared files", stated formatting/structure rules) loads
ambient in any session that touches this doc, so it binds the doc too. Flag a
subject violation ONLY when the exact declared rule can be quoted VERBATIM from
an ancestor (mirror the code-review reviewer_a rule-extraction posture -- no
inferred conventions, no generic best-practice, no "spirit of" a rule). The
finding (group Hygiene, taxonomy `S_ancestor_convention_violation`, severity
FAIL) carries the verbatim ancestor rule quote + the source path of the ancestor
that declared it. Disposition FIX for a mechanical correction; SERIOUS when the
violation reveals a real-world problem the rule exists to prevent (e.g. a
committed secret an ancestor forbids).

**Scope:** fires only when ancestor CLAUDE.md files are supplied to the audit
(the `ancestorClaudeMdPaths` argument, nearest-ancestor first). A doc with no
ancestor CLAUDE.md, or a run that supplies no ancestor paths, emits no PD-11
findings.

**Ancestor-declared exceptions suppress the built-in universal conventions.**
The classifier also carries hardcoded universal-convention checks (a non-ASCII
look-alike O or a hardcoded absolute path P is a convention-violation FIX
unconditionally). Those are made **exception-aware** by the same ancestor
CLAUDE.md declarations PD-11 reads: when an ancestor **explicitly declares a
scoped exception** that covers the specific instance -- the right file scope AND
the right content kind, e.g. *"ASCII only, except developer names in the
contributors section may contain non-ASCII characters"* -- the built-in check
does NOT emit the FIX; it demotes to PASS/INFO citing the verbatim exception
quote + ancestor source path. The exception must be written down and actually
cover the instance (same verbatim posture as PD-11; no inferred or stretched
exceptions, and when in doubt the built-in check still fires). Precedence is
deliberate: PD-11 and the built-in check read the *same* declared rule +
exception, so they must yield one consistent outcome -- an exception that
silences PD-11 silences the built-in FIX too, and vice versa. This is the
contradiction the exception-awareness removes (PD-11 silent while the built-in
check fires on the same instance). When no ancestor paths are supplied, or no
exception is declared, the built-in checks behave exactly as before.

## Decision rules

- A PD-1 routing decline -> file is `NOT-AUDITED`, checked FIRST and
  overriding the two rules below; never `COMPLIANT`.
- Any FAIL finding (PD-5 chain, PD-6 back-reference, PD-8 live duplication, PD-9
  stranded agent facts in README, PD-10 unverifiable generation provenance,
  PD-12 unverifiable observation provenance, PD-H1 broken link, PD-11
  ancestor-convention violation, PD-13 read link to a record) -> file is
  NON-COMPLIANT.
- Only PASS / INFO / JUDGMENT findings, and no PD-1 decline -> file is
  COMPLIANT.
- JUDGMENT findings (PD-2 maturation, PD-3 split candidacy, PD-4 orphan, PD-13
  search link to guidance) and
  INFO findings are advisory; they do not escalate to FAIL on subsequent runs
  even if unaddressed.

## Audit direction

The audit lane applies the criteria above under these ids and severities. The
ids are contract surface: lane output, the finding taxonomy, and the recorded
goldens all key on them, so they are carried verbatim.

### Criteria ids

| Criterion id | Severity | PD rule(s) |
|---|---|---|
| `placement_not_in_skill_dir` | INFO | PD-1 |
| `placement_maturation` | JUDGMENT | PD-2 |
| `adp_discoverability` | JUDGMENT | PD-4 |
| `crp_unitary_reading_task` | JUDGMENT | PD-3 |
| `adp_one_hop_deep` | FAIL | PD-5 |
| `adp_no_claude_md_back_reference` | FAIL | PD-6 |
| `ccp_no_skill_content_duplication` | FAIL | PD-8 |
| `readme_role` | FAIL | PD-9 |
| `machine_emitted_artifact_provenance` | FAIL | PD-10 |
| `dated_record_role` | FAIL | PD-12 |
| `hygiene_thresholds` | FAIL (PD-H1, PD-7) | PD-7, PD-H1 |
| `mechanical_convention_hygiene` | INFO | taxonomy N-R |
| `ancestor_convention_conformance` | FAIL | PD-11 |
| `link_kind_matches_reading` | FAIL (read link to a record) / JUDGMENT (search link to guidance) | PD-13 |

### Taxonomy ids

| Taxonomy id | Bucket |
|---|---|
| `A_misclassified_skill_ref` | IMPROVE |
| `B_graduate_to_skill` | IMPROVE |
| `C_fold_into_claude_md` | IMPROVE |
| `D_move_into_existing_skill` | IMPROVE |
| `E_crp_split` | IMPROVE |
| `F_chained_reference` | IMPROVE |
| `G_claude_md_back_reference` | IMPROVE |
| `H_orphan` | IMPROVE |
| `I_duplicates_skill` | IMPROVE |
| `J_size_signal` | FIX |
| `L_readme_stranded_fact` | IMPROVE |
| `M_generated_missing_provenance` | IMPROVE |
| `N_broken_link_identified_target` | FIX |
| `O_non_ascii_lookalike` | FIX |
| `P_foreign_absolute_path` | FIX |
| `Q_line_drift` | FIX |
| `R_stale_anchor` | FIX |
| `S_ancestor_convention_violation` | FIX |
| `T_dated_record_missing_provenance` | IMPROVE |
| `U_wrong_link_kind` | FIX |
| `K_unclassified` | SPECIAL |
| `N_user_standard_violation` | SERIOUS |

`N_` is deliberately reused: `N_broken_link_identified_target` is this
artifact's own mechanical-link category, while `N_user_standard_violation` is
the cross-cutting user-standards category whose letter is shared verbatim across
the former md-audit members' taxonomies. The suffix disambiguates. Unifying the letter space is a
flagged follow-up, not a change to make here.

## Generation direction

There was never a project-doc authoring member: project documents are authored
directly against these standards plus the `project_reference_md` role in
[cohesion-principles](../cohesion-principles.md). The generation lane fills that
gap by reading this doc in the produce-compliant direction -- pick the home by
trigger shape before writing (PD-2), keep the doc to one reading task (PD-3),
give it an inbound citation from the owning CLAUDE.md or skill (PD-4), point at
skill-owned content instead of restating it (PD-8), and honor the named-role
rules when the artifact is a README (PD-9) or a committed generated output
(PD-10), or when it declares a dated record (PD-12).
