# Audit lane: the references-lane special case

## The references-lane special case

`audit_references` differs from the three per-file lanes in five ways:

1. **Whole-corpus scanner, not a per-file auditor.** The subject is the corpus.
   Step 1 parses scope intent into `--scope skills|references|md|all` (comma-
   combinable, default `skills`) plus optional repeatable `--path PATH`, and step
   2 runs the scanner ONCE under the bootstrap interpreter (the scanner is
   stdlib-only; skills_kit_lib degrades gracefully without pyyaml):

   ```
   "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/references_audit.py" \
     --project-dir .claude/skills --user-dir $HOME/.claude/skills $ARGUMENTS
   ```

   `--sources project|all` picks which roots the scan REPORTS on; the default,
   `project`, scans only `--project-dir`. `--user-dir` and the installed plugins
   still feed the name pool, so a reference from a project file to a user-level
   or plugin skill resolves, but a broken reference inside a user-level or
   plugin skill is not reported. Pass `--sources all` to scan those roots as
   well, for an audit of the user's own skill tree. `--path` overrides both.

   Re-run with `--json` when remediation will follow, so the classify phase can
   consume structured findings. The scan itself is never fanned out.
2. **CLASSIFY, not DETECT.** Findings are grouped by containing file, then
   classified -- inline for one file, otherwise via
   `workflow/references-classify.js` with
   `args = { files:[{file, findings:[{severity,line,ref}]}], refs:{standardsDoc, taxonomyDoc}, laneModels, maxConcurrent? }`
   (`laneModels` = the `classify` entry from `resolve_standards.py`'s `lane_models`; absent throws).
   Same 2+ threshold, same `lane_models` route (family `classify`), no edits in the phase.
3. **AUTO / DISCUSS / SPECIAL lanes.** The lane retains the legacy lane names
   alongside the four-disposition model; they are the structural `remediations`
   lane keys, not per-finding dispositions: AUTO = the FIX categories applied in
   the REMEDIATE phase; DISCUSS = the SERIOUS (a `skill:` hard-dep invocation to a
   genuinely-gone skill with no surviving mechanism -- surfaced at the top, never
   auto-fixed) and IMPROVE categories, plus SILENT by default; SPECIAL = the `K`
   escape hatch.
4. **No `--review`, and no decline branch.** The lane does not implement review
   mode. `--review` on this lane is refused at the router;
   never pass it through and never let a whole-corpus scan be reported as a
   change-scoped gate. There is likewise no shape test to self-apply -- the
   scanner nominates its own subjects.
5. **No per-file COMPLIANT verdict.** The lane emits a scan summary plus the
   report contract; its gate is a merge gate (no ERRORs, i.e. broken hard
   dependencies, in a changelist submitted for merge; WARNINGs and INFOs are
   permissible but should be minimized).

Its findings go on the same review page as every other lane (Step 3): FIX as
`Content fix`, IMPROVE and SPECIAL as `Improvement`, each with the inferred
options in its `fix` text and your recommendation as its `default`. Do NOT
per-finding round-trip. Remediation fans out per file via
`workflow/references-remediate.js` (with the required `fixMode`, Step 5), and the scan is re-run afterwards to verify:
newly-surfaced findings are common (a backticked literal can reveal another
broken ref nearby that was previously masked).
