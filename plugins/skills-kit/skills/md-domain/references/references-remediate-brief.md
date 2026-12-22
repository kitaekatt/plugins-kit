# References Remediate Brief

## Background-agent brief template

When the FIX bucket is non-empty, its edits are applied in the REMEDIATE phase, never during classification. For a single affected file the main agent applies them inline with Edit; for two or more files they are handed to `workflow/references-remediate.js` lanes (one per file), with the run's resolved `fixMode` as a required arg (`lanes/audit-lane-remediate.md`, Step 5). The per-finding brief below is fully self-contained -- the executor does not reclassify, it applies. Use this template to build each lane's payload:

> **Task: apply references-audit FIX edits.**
>
> Audit-references identified N broken cross-references in this project. The classification and remediation has been done already; your job is to apply the listed edits exactly as specified. Do not reclassify; do not invent new fixes; do not touch files outside the list.
>
> **Per-finding payload** (one block per fix):
>
> - File: `<absolute or project-relative path>`
> - Line: `<1-indexed line number from the scanner>`
> - Category: `<A | B (incidental clause) | C | D (incidental) | E | F | G | I | J>`
> - Bucket: `FIX`
> - Decision: `apply`
> - Before (exact text to match): `<single-line or short snippet>`
> - After (exact replacement): `<single-line or short snippet>`
>
> **Authority and constraints**:
>
> - You may modify any file in the per-finding list. Honor the host project's version-control gate (e.g. `p4 edit` on Perforce projects, `git add` on git) before editing.
> - You may NOT submit, push, or otherwise publish the changes.
> - You may NOT touch files outside the per-finding list.
> - If a finding's "Before" text does not match the file (file changed since classification), skip that finding and surface it back. Do not guess a replacement.
>
> **Return contract**:
>
> 1. The list of findings successfully applied (file + line + category).
> 2. The list of findings skipped, each with the reason.
> 3. Any newly-noticed issues that fall outside the brief (do not act on them).
>
> Return this as a short structured report. The main agent will re-run references-audit after you return and reconcile any remaining findings.

The main agent constructs the per-finding payload by:

- Reading the JSON output from `references_audit.py --json`.
- For each FIX before/after finding, computing the **exact before-text** by reading the cited file at the cited line.
- Computing the **after-text** per the category's default remediation in [references-finding-categories.md](references-finding-categories.md). Must read when computing an after-text.
- Bundling the payloads per file, one `workflow/references-remediate.js` lane per file when two or more files have fixes.

This keeps inference (classification, remediation strategy) on the main agent and execution (apply edits) in the REMEDIATE phase -- inline for a single file, one `workflow/references-remediate.js` lane per file for two or more. The remediate lanes are cheap to parallelize against the foreground IMPROVE/SPECIAL conversation. SERIOUS findings are surfaced summarized at the top of the report and are handed to a remediation lane only per the user's answer, never in non-interactive mode. Must read when the user has answered a SERIOUS finding: [lanes/audit-lane-remediate.md](lanes/audit-lane-remediate.md).
