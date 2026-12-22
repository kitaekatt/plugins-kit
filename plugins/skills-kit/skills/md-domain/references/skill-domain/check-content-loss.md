# Remediation content-loss check

## Remediation content-loss check (scripts/check_content_loss.py)

**Purpose.** Measure what the audit lane's remediation phase deleted, broke or missed, so acceptance does not rest on a lane's own "applied" report. It is a stdlib-only lane entry point like the `discover_*.py` scripts, run by the audit procedure (`references/lanes/audit-lane-remediate.md`, Step 5a) around the edits, never as a skill-authoring CLI.

**Usage.** Run it under the bootstrap interpreter, from any directory:

```
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/check_content_loss.py" \
  snapshot --root R --out SNAP [--move SRC=DEST]... [--whole-file-move SRC=DEST]... \
  [--target PATH=lines:N|tokens:N|chars:N]... PATH...
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/check_content_loss.py" \
  check --root R --snapshot SNAP [--justify J.json] [--anchor-loss error|report] [--json]
```

`snapshot` runs before the first edit and `check` after the last. Exit 0 is clean, 1 means at least one error, 2 is a usage error.

**Errors.** `unaccounted_removal`, `move_incomplete`, `anchor_loss`, `destination_missing`, `pointer_missing`, `target_deleted`, `target_missed`, `dangling_pointer`, `justification_unverified`. The module docstring defines each one. There is no "modified" class: an in-place edit of a unit is an error until it is justified with `corrected:`.

**Gotchas.**

- A pre unit is accounted only by the same unit still in its file, a unit newly delivered to a declared destination, copies of a repeated unit divided between the two (each copy accounts once), or a justification bound to the unit id the check printed. Matching is exact on normalized text; there is no similarity acceptance. A justification cannot cover a unit it does not name, and a unit is justified once.
- A justification reason is exactly one of `falsified: <why>`, `default: <why>`, `corrected: <replacement text or post unit id>` (an in-place correction; the named unit must be new in the source file), `duplicate-of <path>:<line>` (exact unit equality within +-3 lines) or `restated-at <path>:<line>: <why>`. The script verifies `corrected:`, `duplicate-of` and `restated-at`; an unverified one is `justification_unverified`.
- `restated-at` is an operator attestation that a paraphrase lives at the cited place. The script checks only that the cited non-heading unit carries the same numbers with their units, the same negation words and the same operators. Attestations are listed apart under `reports.attested` so a reviewer can read each one.
- Remediation is incomplete until `check` exits 0, but exit 0 is not proof that nothing was lost. The check does not detect a change of unit order, or a change of meaning that keeps every unit's exact text. Units are keyed by heading path and exact text, so a heading rename, a unit moved under another heading in the same file, and a split unit each need a justification (`corrected:`). Case is significant, and fenced and indented code are compared exactly.
- The snapshot and the justify file belong in the session scratchpad, never in the project.
