# The audit lane

The ONE audit procedure, parameterized by artifact.

Load this together with exactly one standards doc, selected by the dispatch
table:

| Lane id | Standards doc | Discover / scan script | Detect / classify lane | Remediate lane |
|---|---|---|---|---|
| `audit_skill` | `../standards/skill-standards.md` | `scripts/discover_skill.py` | `workflow/skill-detect.js` | `workflow/skill-remediate.js` |
| `audit_claude_md` | `../standards/claude-md-standards.md` | `scripts/discover_claude_md.py` | `workflow/claude-md-detect.js` | `workflow/claude-md-remediate.js` |
| `audit_project_doc` | `../standards/project-doc-standards.md` | `scripts/discover_project_doc.py` | `workflow/project-doc-detect.js` | `workflow/project-doc-remediate.js` |
| `audit_references` | `../standards/references-standards.md` | `scripts/references_audit.py` | `workflow/references-classify.js` | `workflow/references-remediate.js` |

Script paths are relative to the skill root (`skills/md-domain/`). At runtime
prefix them with
`"${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/"`.

`audit_references` is the structural outlier -- a whole-corpus scanner rather
than a per-file auditor. Must read when running audit_references: [audit-lane-references-case.md](audit-lane-references-case.md), "The references-lane special case".
Everything else in this document applies to the three per-file lanes.

Lane parameters, lane models and fan-out bounds: [audit-lane-models.md](audit-lane-models.md). Must read when choosing or stating a lane's model, effort, or maxConcurrent.

Must read when auditing a whole repo with discover_all.py: [audit-lane-discover-all.md](audit-lane-discover-all.md).

## The pipeline

```
resolve (main loop)
  -> DETECT  (before-Q&A)  : 1 file inline | 2+ files via <artifact>-detect.js  -> structured findings
                             (review mode: ALWAYS via the workflow lane, any file count)
  -> render report (main loop)
  -> Q&A GATE (main loop)  : interactive decisions | inferred when non-interactive
  -> REMEDIATE (after-Q&A) : 1 file inline | 2+ files via <artifact>-remediate.js -> edits applied
                             (apply mode: check_content_loss.py snapshot before, check after; Step 5a)
  -> final summary + "re-run to verify"
```

**Invoking this lane authorizes the Workflow-tool calls described below.** The
lane's instructions are the opt-in; do not re-prompt the user for permission to
orchestrate.

Must read when running Step 1 (targets, flags, ancestors, resolve_standards.py): [audit-lane-resolve.md](audit-lane-resolve.md).

Must read when running Step 2 / 2a detection or staging a lane script: [audit-lane-detect.md](audit-lane-detect.md).

Must read when rendering findings or taking decisions (Steps 3-4): [audit-lane-review-page.md](audit-lane-review-page.md).

Must read when remediating, measuring content loss, or sizing a relocation to 0.8X (Steps 5-6): [audit-lane-remediate.md](audit-lane-remediate.md).

## Decision rules (verdict)

- **The file was DECLINED** (the shape test failed, so no criteria ran) ->
  `NOT-AUDITED`, in BOTH modes. Checked FIRST; overrides everything below.
- Any FAIL finding -> `NON-COMPLIANT`.
- Only PASS / INFO / JUDGMENT findings -> `COMPLIANT`.
- INFO findings are advisory improvements, not compliance failures, and do not
  escalate to FAIL on subsequent runs.
- **`COMPLIANT` is scoped to the document criteria that ran.** It asserts no
  FAIL among them -- not that the document is sufficient for review. No
  criterion assesses whether the subject's hazard surface is covered, so a
  thin-but-accurate file is COMPLIANT. When reporting a COMPLIANT verdict, say
  which it is: *no document-criteria failures; code-review coverage not
  assessed*. Same weaker-and-honest posture as `DIFF-CLEAN` below.
- **Review mode:** any *attributable* FAIL -> `NON-COMPLIANT`; otherwise
  `DIFF-CLEAN`. Non-attributable FAILs do not gate -- they predate the change --
  but a non-attributable SERIOUS is still reported above the verdict.

Must read when --review or --density is set: [audit-lane-review-mode.md](audit-lane-review-mode.md).

Must read when running audit_references: [audit-lane-references-case.md](audit-lane-references-case.md).

Must read when an audit runs unattended or through emit_audit_jobs.py: [audit-lane-unattended.md](audit-lane-unattended.md).

## Gotchas

- The mechanical validator is canonical for what it covers. Do not re-implement
  its checks in a lane; consume its JSON and present it under the Schema group.
  The cohesion judgment (CCP / CRP / ADP) is what the lane adds on top.
- Every over-threshold size is FAIL by default and makes the file NON-COMPLIANT; `size_violation: improve` makes it advisory with disposition IMPROVE.
  Route it to FIX and remediate to 0.8X or less by relocating content; do not
  downgrade it through CRP, an absent extraction candidate, or a declined
  improvement. A plan that cannot reach 0.8X states the shortfall and is not
  applied.
- Idempotency: criteria, taxonomy, and bucket assignments are fixed. The same
  input produces the same detected finding set and, in normal mode, the same
  verdict; do not re-rank or re-order findings session-to-session. The one
  model-judged step is review-mode suppression, per "Review mode" in
  audit-lane-review-mode.md (Must read when --review is set).
- Detection and remediation are ALWAYS separate passes, even in workflow mode.
  The Q&A gate sits between them and a background workflow cannot ask the user
  anything. This split is what makes a re-run reproduce the same findings.
- Do not reclassify findings the taxonomy has already settled. A classify lane's
  job is the category match plus judgment on OPTIONS within a category, not
  second-guessing the taxonomy.
- Review the FIX instructions as a set before remediating. When many share one
  defect (for example every size item says "cut to N" with no destination), the
  guidance that produced them is wrong: correct the guidance and re-detect. Do
  not override the findings one at a time, because the next run reproduces the
  defect and the overrides record nothing.
- A lane's self-report ("applied") is not a measurement. Lanes have reported
  edits that missed their targets, and pointers to files that do not exist. The
  acceptance evidence is the Step 5a check and the re-audit verdict.

## Anti-patterns

- **Audit and remediate in the same pass.** It seems efficient -- one call, fewer
  round trips. It is wrong: conflating the phases invalidates idempotency, lets
  the agent silently mutate the subject before the user has decided the
  IMPROVE/SPECIAL cases, and prevents a re-run from reproducing the findings.
  Instead: run detection to completion, render the verdict, gate, then remediate,
  then re-run to verify.
- **Per-finding user round-trips.** Batch every IMPROVE + SPECIAL finding into
  one foreground round. The cost of being wrong is one revert; the cost of
  friction is the user abandoning the audit.
- **Reporting a declined file as a pass.** A `NOT-AUDITED` file folded into the
  clean count is a fake gate -- the same failure as passing `--review` through to
  the references lane.

## Cross-references

- Where a fact lives (the placement spine) -- `../cohesion-principles.md`.
- Audit vocabulary and the four-disposition bucket model --
  `../audit-framework.md` and `../audit-framework.yaml`.
- Configuring which rules run and their thresholds -- `../configuring-standards.md`.
- Authoring an additive standards file -- `../authoring-standards.md`.
- Producing a compliant artifact instead of judging one -- `generation-lane.md`.
