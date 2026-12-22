# Audit lane: Steps 5 and 6 (remediate, measure, summarize)

### Step 5 -- REMEDIATE (after-Q&A)

Assemble per-file remediation lists from the decided findings (FIX = apply;
IMPROVE/SPECIAL = per decision; SERIOUS = per the user's answer, never in
non-interactive mode; drop skips). Choose
mode by how many FILES carry remediation work.

**Propose-only (`fixMode` = `propose`).** The audit makes NO edit, in either mode
below: it reports each FIX finding, and each IMPROVE/SPECIAL item with an
apply decision, as a proposal -- file, line, criterion, and the concrete
instruction -- in Step 6, and stops. Enforcement differs by mode. TWO OR MORE
files: pass `fixMode: "propose"` in the Workflow `args`; the
`workflow/<artifact>-remediate.js` script then returns the items as proposals
and dispatches no agent. ONE file: no script runs, so this instruction is the
only guard -- do not call Edit, and report the proposals as above.

`fixMode` is a REQUIRED Workflow arg in both values. A remediate script called
without it, or with anything other than `apply` or `propose`, throws before it
dispatches a lane; it never assumes `apply`.

- **ONE file** -- apply inline with Edit (never when `fixMode` is `propose`).
  The inline path follows the same write rules as a lane: write only the target
  and the item's `destinations`; never Write over an existing file (Edit only;
  Write is for a destination that does not exist yet); move a block by writing it
  to the destination, reading the destination back, and only then replacing the
  block with its pointer; never apply a shortfall item; edit nothing an item does
  not name.
- **TWO OR MORE files** -- call the Workflow tool with the script
  `"${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/workflow/<artifact>-remediate.js"`
  (passed as in "Passing a lane script to the Workflow tool", Step 2)
  and `args = { fixMode, projectRoot, laneModels, maxConcurrent?, perFile:[{path, remediations:[{criterion, taxonomy, bucket, line, instruction, decision, destinations?, size_target?, shortfall?}]}] }`
  (`laneModels` = the family's entry from `resolve_standards.py`'s `lane_models`).
  Carry `destinations`, `size_target` and `shortfall` verbatim from the findings;
  `projectRoot` is required so a relative destination resolves. A lane writes
  only its target and its destinations. Lanes whose write sets (target plus
  destinations) intersect run in separate sequential waves, so one writer per
  file still holds. The script returns a `summary` with `missing` (a requested
  file whose lane returned nothing: report it, never drop it), `notExecuted`
  (shortfall items, never dispatched) and `waves`.

Remediation lanes do not classify -- they apply edits from the decided list.
Carry exact before/after text for a before/after FIX; a lane records "failed"
(not a guess) when the before-text no longer matches.

### Step 5a -- Measure the remediation (apply mode)

Both paths (the workflow and the inline one) run `scripts/check_content_loss.py`
around the edits. It measures what a lane's "applied" cannot: lost content,
undelivered moves, missing pointers and missed size targets. A lane's own report
is not a measurement. It does not run when `fixMode` is `propose`.

Before the FIRST edit, snapshot:

```
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/check_content_loss.py" \
  snapshot --root <projectRoot> --out <session scratchpad>/loss-snapshot.json \
  --move <source>=<destination>... --whole-file-move <source>=<destination>... \
  --target <path>=lines:<N>|tokens:<N>|chars:<N>... <every target and destination path>
```

Name every target and every destination, one `--move` per declared source and
destination pair, one `--target` per size FIX (the 0.8X number, in the unit the
limit uses), and one `--whole-file-move` per whole file the plan relocates. After
the last lane finishes, run `check --root <projectRoot> --snapshot <snapshot>
[--justify <justify file>]` with the same interpreter and script path.

A source with a `--target` is a size source, and every move out of it is part
of a size plan. `snapshot` refuses (exit 2, writing nothing) each such move
whose destination is outside the source's directory scope (claude-md-standards.md
R-3, project-doc-standards.md PD-7, skill-standards.md 3.1), naming the move,
the reason and the rule; the remediate workflows refuse an out-of-scope size
item the same way before they dispatch a lane. Never answer a refusal by
choosing another directory: fix the plan inside the scope, or state the
shortfall. A scoping relocation out of a file that also carries a size FIX runs
in its own snapshot, apply and check round, with no `--target` on that source,
before the size round.

Remediation is incomplete until `check` exits 0. Exit 0 is not proof that nothing
was lost. The check does not detect a change of unit order, or a change of meaning
that keeps every unit's exact text. Units are keyed by heading path and exact text,
so a heading rename, a unit moved under another heading in the same file, and a
split unit each need a justification (`corrected:`). Case is significant, and
fenced and indented code are compared exactly. The gate blocks on the errors it can
detect; for the rest, read the diff -- the re-audit checks the standards, not what was lost. For each error, restore the
lost content (or finish the move), then re-run `check`. An in-place edit is an
error too, until it is justified. A unit that was changed or removed on purpose is
justified in a justify file: one entry per unit id the check printed, with a reason
that is exactly one of `falsified: <why>`, `default: <why>`,
`corrected: <replacement text or post unit id>` (an in-place correction; the
replacement must be new in the source file), `duplicate-of <path>:<line>` (exact
unit equality within 3 lines) or `restated-at <path>:<line>: <why>` (a paraphrase
you attest lives there). The script verifies the last three mechanically; an
unverified reason is `justification_unverified`. A `restated-at` entry is an
attestation, not a measurement: the check lists it apart under `reports.attested`,
and Step 6 shows those entries for review. Read the unit before justifying it;
never justify a unit unread, and never justify the whole list to get a clean exit.
The snapshot and the justify file live in the session scratchpad, never in the
project.

### Size remediation target (0.8 of the limit)

When a remediation reduces a file, or a set of files that shares one total,
by relocating content because its size is over a limit X (lines, tokens or
characters: a threshold whose breach is a FAIL, such as `import_max_lines` or
`wrapper_max_lines`, or a harness limit such as Claude Code's total for the
instruction files it loads), the reduction brings the size to 0.8X or less.
Stopping just under X is an incomplete remediation: the next small
addition crosses X again, and the audit repeats to relocate a few lines.

- A size finding states the target number (0.8X), the current size, and a
  relocation plan: each block, its destination inside the source's directory
  scope, and its pointer. Size never changes the directory, and a full
  destination never selects another one. Content leaves
  the file by moving; it is removed only when falsified, duplicated (the
  surviving copy cited) or default, and content the standards keep inline is
  never removed to meet a target.
- When the relocations the audit can name do not reach 0.8X, the finding says so
  and gives the shortfall. A shortfall plan is reported, not applied: the remediate
  script returns it in `notExecuted` and dispatches no lane for it, and the finding
  stays open. It does not present a reduction that stops just under X as complete.
- Step 5a measures the outcome: a file that misses its target is incomplete even
  when it is below the FAIL threshold.
- Every size threshold breach is FAIL by default and routes to FIX; `size_violation: improve` makes it advisory with disposition IMPROVE, including R-3,
  PD-7 (agent-read documents only), skill-standards 3.1 and skill reference documents (skill-standards 10.2). Remediation targets 0.8X or less. CRP can
  guide placement, but cannot waive the threshold.
- A harness limit reaches the audit only through the request or the
  harness message that names it. Carry X and the files it totals into the
  findings, because a detect lane reads one file and cannot see a total.

### Step 6 -- Final summary

When `fixMode` is `propose`, nothing was edited: render each FIX finding and
each IMPROVE/SPECIAL item as a PROPOSAL (with its exact before/after text or
instruction) instead of "applied per file", and omit the re-run reminder and the
modified-file scope below -- no file changed, so a re-run reproduces the same
verdict. Otherwise:

Render: FIX applied per file, IMPROVE decisions (including inferred ones),
SERIOUS decisions taken and those still open, any failures. Report the MEASURED
numbers from the Step 5a check (pre and post sizes, each target met or missed;
a `target_missed` file is incomplete even below the threshold, and every
`restated-at` attestation listed for review), the script's
`summary.missing` (a lane that returned nothing), `notExecuted` (shortfall items,
still open) and every file marked `evidenceIncomplete` by detection: such a file
is never reported as a clean acceptance, whatever its verdict says. In
non-interactive mode this summary also lists every default taken and every
size relocation, with its destinations. Remind the user that
re-running the audit should now reproduce a clean (or reduced-FAIL) verdict --
detection and remediation are separate passes, so the re-run IS the verification
step. Scope the verification re-run to the files remediation actually MODIFIED;
results for untouched files stand, and re-auditing them wastes runs.
