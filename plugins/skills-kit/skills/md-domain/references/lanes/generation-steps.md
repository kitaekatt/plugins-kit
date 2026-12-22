# The five-step producing procedure

### Step 1 -- Confirm the artifact

Confirm which of the four artifacts this is, and that the content belongs there.
The four boundaries:

- **skill** -- a SKILL.md: a contract for a capability the agent invokes. If the
  content is really project-convention knowledge, it belongs in a co-located
  CLAUDE.md; if it is reference body text, it belongs in a skill's `references/`.
- **claude-md** -- a CLAUDE.md carrying a `claude_md:` block (scope, insights,
  optional conventions / glossary). **BRANCH:** if the target sits INSIDE a
  directory of code / YAML / CSV -- a per-directory review-notes file rather than
  a project-root or docs CLAUDE.md -- it is a **code-directory CLAUDE.md**. It
  carries review intelligence, NOT a `claude_md:` schema block. Follow the
  code-directory section of `../standards/claude-md-standards.md` (the shapes,
  the high-value observation kinds, the anchoring and path discipline, the value
  gate); steps 3-5 below apply only in their code-directory form. Step 5 still
  runs the validator on it (default rules only; there is no contract block to
  check).
- **project-doc** -- a standalone project document outside the skill tree and
  outside the CLAUDE.md hierarchy (a design record, a reference doc under
  `docs/` or `.claude/docs/`, a README).
- **references** -- not generated. Must read when the request is to fix or add a reference: `generation-lane.md` ("There is no `author_references` lane").

Before generating a NEW skill, apply the two-step **skill_packaging_razor** from
`../cohesion-principles.md`: step 1, does the content EXECUTE a process or pull
dynamic information, or is it static knowledge routed by trigger shape (a
location home goes in that directory's CLAUDE.md; opinions and world knowledge
with no location home that apply across tasks stay a skill)? Step 2, fold into an existing domain if BOTH the vocabulary-reachability
test and the CCP cadence test pass. Do not default a technique to standalone.

Expected: a confirmed artifact type -- or a handoff to the lane that owns the
content.

### Step 2 -- Resolve placement

Read `../cohesion-principles.md` and apply the placement algorithm (CCP change
cadence -> CRP reader set -> ADP load order -> frequency) plus
`placement_follows_trigger_shape` (a TASK-shaped trigger, a verb the session
performs, points at a skill; a LOCATION-shaped trigger, knowledge scoped to a
directory, points at that directory's CLAUDE.md and never graduates to a skill).
Do not re-derive placement from memory.

Per artifact this answers:

- **skill** -- which skill owns this, and does it belong in the SKILL.md body or
  in a `references/` doc (the CRP L2 -> L3 test).
- **claude-md** -- WHICH CLAUDE.md in the load graph (root / subsystem /
  directory / `.local`).
- **project-doc** -- whether a project doc is the right home at all, or the
  content should graduate to a skill, fold into a directory CLAUDE.md, or move
  into an existing skill's `references/`. Project references are the escape-hatch
  and nursery for still-emerging content, not a permanent home. When a project
  doc IS correct, this step also fixes where it sits and which CLAUDE.md or
  SKILL.md will cite it, so it is not born an orphan.

**PRE-RESOLVED PLACEMENT.** When a placement decision arrives already resolved --
an audit remediation naming the destination, a coverage candidate's
`destination` field, an orchestrator directive -- follow it. Do not re-invoke the
placement framework for it; invoke it only for content without a resolved
placement.

Expected: one target file, justified by the placement algorithm (or accepted as
pre-resolved).

### Step 3 -- Apply the artifact's standards doc in the producing direction

Read the bound standards doc and write to it. Each rule is stated as
Rule / Why / Test / Severity; the generation direction is "satisfy the Rule",
the audit direction is "run the Test". Same document, one SSOT, no second
hand-maintained copy.

- **skill** -- pick the type, then satisfy that type's contract: the required
  floor blocks, the conditionally-required blocks whose criteria fire, and none
  of the prohibited ones. Frontmatter with an activation trigger; a description
  under 160 characters in directive form with an exclusion clause; the YAML
  contract block under the type's root key. Schemas are floors -- add
  load-bearing structured keys beyond the floor freely, but do not declare a
  "recommended" pattern (only required, conditionally required, prohibited).
- **claude-md** -- write or extend the `claude_md:` block: `scope.covers` plus
  `scope.excludes` (the exclusion clause is load-bearing and strongly expected; the schema marks it optional, so omitting it is an authoring-quality finding, not a FAIL), then
  records as `insights` and/or `conventions`. An insight record carries
  `id` / `keywords` (>= 3) / `summary` / `detail` / `origin` / `added`; a
  convention record carries `rule` / `keywords` / `why`. The floor is >= 1 record
  across the insights + conventions UNION, so a conventions-only CLAUDE.md is
  valid; an empty block is not. For a **code-directory** file, follow the
  code-directory standards instead: one of the documented shapes, high-value
  observation kinds only, symbol anchors in preference to line numbers, no
  machine-specific absolute paths, and the value gate applied to every entry.
- **project-doc** -- satisfy the PD rules directly: a single reading task (CRP);
  forward-only load-graph edges; cross-references one hop deep, never chained; no
  back-references into CLAUDE.md sections by name (an orientation mention is
  fine, a content dependency is not); pointers to skill-owned content rather than
  restatement (the owning skill's `references/` stays SSOT); and an inbound
  citation from the CLAUDE.md or SKILL.md that should load it, so it is
  discoverable. For a **README**, the named role applies: the agent-facing copy
  (CLAUDE.md / skill graph) is the SSOT and the README is the derived human
  brief -- never strand a command, convention, or schema there that is not also
  reachable through the agent load graph. For a **generated artifact**, the
  single applicable rule is provenance: name the generator or the generation
  record.

Expected: a body satisfying every rule in the bound standards doc.

### Step 4 -- Shape the content

Apply `../authoring-patterns/content-authoring.md` -- the three content-form
surfaces (YAML frontmatter / markdown text / embedded YAML) and the framework for
choosing between them. Default to structured YAML for LLM-facing content; use
prose only when the content is naturally narrative (an identity sentence, an
orientation paragraph) or when hierarchy carries no meaning. Structure asserts
what prose cannot: a list of records asserts every entry is genuinely of that
kind.

Deeper shape references in the same cluster, loaded on demand:
`three-surfaces.md`, `area-ownership.md`, `area-config.md`,
`actions-pattern.md`, `query-tool-pattern.md`.

Match the surrounding file's existing format and SSOT: extend an existing record
rather than duplicating one. Summarize-and-reference -- a fact lives in one place
and is referenced from elsewhere; an inline reminder is acceptable only when the
referenced fact fits about a dozen tokens, and the loss-free-deletion guard
applies before collapsing any duplicate.

Expected: records in the file's native shape, no duplication.

### Step 5 -- Validate

- **skill and claude-md** -- run the mechanical validator via the plugin venv, on
  every CLAUDE.md including a code-directory one (`--config` applies the
  resolved thresholds and disabled rules):

  ```
  (cd "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}" && <venvPython> -m skills_kit_lib.audit <path> --config)
  ```

  Resolve every FAIL (an unresolved markdown link, an unclosed fence, an
  oversized import, keywords under 3, a forbidden key indicating mixed-type
  drift) before considering the work done. Zero FAILs is well-formed. A file with
  no `claude_md:` block is validated against the default rules; absence of the
  block is never a FAIL, and a code-directory CLAUDE.md carries none by design.
- **project-doc** -- no mechanical validator exists. Self-check against the
  standards doc's Test column: does every outbound file path resolve, is there at
  least one inbound citation, is every cross-reference one hop, does the body
  serve one reading task.
- **All artifacts** -- when the work was substantial, the honest verification is
  the audit lane on the same artifact (`/md-domain audit <artifact> <path>`).
  Generation and auditing read the same standards doc, so a clean audit is the
  proof the generation landed.

Expected: 0 FAILs on the target, or a stated reason a JUDGMENT row is accepted.
