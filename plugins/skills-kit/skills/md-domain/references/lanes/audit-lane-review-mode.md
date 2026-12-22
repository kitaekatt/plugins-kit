# Audit lane: review mode and the density lens

## Review mode

Normal mode audits a FILE. Review mode audits a CHANGE: same criteria, same
lanes, but findings the change did not cause are suppressed and nothing is
auto-applied. It exists to gate a submit / publish / handback, where a report
full of pre-existing findings would either bloat the change with unrelated
remediations or train the author to skim past the gate.

Must read when taking review-mode decisions: [audit-lane-review-page.md](audit-lane-review-page.md) (the ledger rule in Step 4).

Three behavioral differences in what is reported and applied (plus the execution rules below and that ledger rule):

1. **Attributability filter.** Each finding is marked `attributable` by the lane;
   the caller drops the ones the change did not cause. **SERIOUS always survives
   regardless** -- a secret or a violated invariant is not the author's doing and
   is still the most important thing on the page.
2. **Nothing is auto-applied.** FIX is demoted to a proposal at the Q&A gate.
   Mutually exclusive with `fast`, which would mean "propose instead of applying,
   but do not ask" -- i.e. nothing. Reject the combination rather than guessing.
3. **Verdict is `DIFF-CLEAN`, not `COMPLIANT`.** A weaker and more honest claim:
   *this change introduced no failure*, not *this file is clean*. A DIFF-CLEAN
   file may still carry a surviving SERIOUS.

Attributability is model-judged, not mechanical; what that means for a re-run
is stated under "Attributability is judgment, not arithmetic" in the limits
list below.

Also: the fan-out threshold drops to 1 (always the Workflow path).

Review-reducer invariants: `NOT-AUDITED` passes through
relabel untouched and is counted apart from `diffClean`; the fan-out threshold is
1 under review; the attributable/SERIOUS keep-rule holds.

**Not available on `audit_references`.** If `--review` reaches that lane, say so
and stop. Must read when `--review` reaches that lane: item 4 of [audit-lane-references-case.md](audit-lane-references-case.md).

### You materialize the pre-images; the workflow never does

skills-kit is VCS-agnostic and must stay that way -- do not teach a detect lane
about Perforce or git. Before calling the workflow, write each target's
pre-change content to a temp path and pass it as `preImagePath`:

- Perforce: `p4 print -q -o <tmp> //depot/path/FILE#have`
- git: `git show <base>:<path> > <tmp>`, base = `merge-base(HEAD, origin/main)`,
  with the diff spanning `base..worktree` so committed-but-unpushed work is
  INSIDE the change under review rather than part of its baseline.

Infer which from the local repo. Two cases that are easy to get wrong:

- **Adds have no pre-image.** Pass `preImagePath: null` and every finding is
  attributable, which is correct -- the whole file is new. `p4 diff` emits
  nothing for an add, so detect adds via `p4 opened` rather than concluding the
  diff is unavailable.
- **Moves need the source.** `p4 print //new/path#have` fails for a `move/add`;
  resolve the pre-image through the move source.

For a CHILD CLAUDE.md, also pass `parentPreImagePath` so cross-file duplication
the change introduced *in the parent* is not misattributed to the untouched child.

**If you cannot obtain a pre-image, do not silently fall back to a whole-file
audit.** Say the pre-image was unavailable and label the output as unfiltered, so
nobody mistakes a normal audit for a change-scoped gate.

Two limits worth stating rather than hiding:

- **Findings outside the audited file can escape.** Only the nominated file gets
  a pre-image (plus, for a child CLAUDE.md, its parent through
  `parentPreImagePath`); its members (`references/*.md`, scripts, a child
  CLAUDE.md) are read at their CURRENT state in both passes, so a change confined to one of them
  fires identically against the pre-image and reads as pre-existing.
- **Attributability is judgment, not arithmetic.** It rests on re-detection, so a
  pre-existing finding the pre-image check happens to miss can resurface as
  attributable. Generous structural matching mitigates this; nothing eliminates it.
  Criteria, taxonomy and bucket assignments are fixed so that detection is
  repeatable by design, but detection and suppression are both model-judged and
  neither is guaranteed identical between runs; no line-range anchor ties a
  finding to the edited hunks. `suppressedFindings` (the
  filtered findings, carried next to the `suppressed` count in each per-file
  result) is the diagnostic surface for that -- read it before treating a
  re-run's different finding set as a lane defect.

## The density lens (`audit_claude_md` only)

Runs only when `--density` (or equivalent prose intent) is given; never otherwise.
Applies the DD-1..DD-4 criteria from `../standards/claude-md-standards.md`.
Advisory only -- every finding is JUDGMENT, disposition IMPROVE, never FAIL, so a
density-only run is always COMPLIANT. If the flag arrives on any other lane, say
it does not apply there and continue without it.
