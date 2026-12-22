# Audit lane: unattended runs

## Unattended runs: the acceptance contract

When the lane runs INTERACTIVELY, you read each finding and judge it. When it
runs UNATTENDED -- dispatched to a job runner with nobody watching -- nothing
reads the output before it is recorded as an accepted result. A finding that
cites a criterion id that does not exist, or a line past the end of the audited
file, is then indistinguishable from a real one.

`scripts/check_project_doc_audit.py` is the acceptance check for that case. It
reads an `audit_project_doc` report as JSON on stdin and exits 0 only if every
finding is GROUNDED: the criterion id and taxonomy id appear in the standards
document, the bucket matches the one that document assigns to that taxonomy id,
and the line is inside the audited file.

```
check_project_doc_audit.py <subject-path> <repo-root> [--standards PATH]
```

It is stdlib-only, so it runs under whatever interpreter the runner has, and it
reads stdin rather than a file so it cannot pass on an artifact an earlier
attempt left behind. `--standards` points it at a configured standards document;
without it, the shipped `references/standards/project-doc-standards.md` is used.

**It checks grounding, not truth.** A grounded finding can still be wrong about
the document, and deciding that stays the reader's job. The floor it raises is
that a finding which cannot even cite correctly is rejected mechanically -- a
failure mode that is invisible in an unattended run, because nothing reads the
output before it is recorded. It is not the only such failure mode, and passing
this check is not evidence that an audit was good. Do not extend it into judging
finding QUALITY: an exit code that depends on a model's opinion is no longer
falsifiable, which is the property the check exists to preserve.

When an unattended run also applies remediation (`fixMode` = `apply`), grounding
is not the whole acceptance. The run is accepted only if, in addition,
`scripts/check_content_loss.py` exits 0 on the remediated tree, and no
file whose detection reported `evidenceIncomplete` is recorded as a clean
acceptance. The first condition replaces the lane's own "applied" report with a
measurement; the second keeps a file whose evidence was cut short from reading as
compliant. Neither condition judges the quality of a finding.

Must read when applying remediation unattended: [audit-lane-remediate.md](audit-lane-remediate.md) (the content-loss check, Step 5a).

The valid ids are parsed from the standards document at run time. Do not restate
them in a caller's own checker -- a frozen copy drifts silently, and the first
symptom is a CORRECT finding being rejected for citing an id the copy never
learned about.

### Batch-emitting unattended runs with emit_audit_jobs.py

`scripts/emit_audit_jobs.py` turns the acceptance contract above into an llm-kit
job file, one job per doc:

```
emit_audit_jobs.py <subject-dir> [--repo-root PATH] [--standards PATH]
    [--report-dir PATH] [--max-parallel N] [--limit N] [--out PATH|-]
```

There is no per-invocation model flag. Each job's models come from the
`audit_job` family of the `lane_models` slot (shipped default luna high, then
sonnet low). Must read when changing the slot: [audit-lane-models.md](audit-lane-models.md), "Lane models".
Every job carries `models: [ids]` in slot order. A job without the evidence pack
also carries `model_efforts: {id: effort}`; llm-kit >= 0.1.9 delivers each
selected entry's effort. A job with the pack attached sends the measured effort
in `options.extras.reasoning_effort` instead. Exit codes: 0 emitted; 2 subject is not a directory; 3 the
emitted document holds non-ASCII text; 4 a mixed admitted/non-admitted list, or
an evidence-pack list whose slot effort differs from the measured effort; 5
standards unavailable; 6 the `audit_job` slot cannot be resolved or imported; 7 a job carries
`model_efforts` and the `llm-kit` launcher on PATH (resolved to its plugin
root's `.claude-plugin/plugin.json`) is missing, unreadable, or below 0.1.9,
in which case nothing is written.

`subject_dir` is a directory, not a single file -- the script discovers every
`project_doc` under it (via `discover_project_doc.py`) and emits one job per
doc, each wired to `check_project_doc_audit.py` as its acceptance command.

Run the emitted file with llm-kit exactly as the script's own stderr line
prints it, `JOB_KIT_REPORT_DIR` included:

```
JOB_KIT_REPORT_DIR=<repo-root>/reports llm-kit jobs run <job-file>
```

`JOB_KIT_REPORT_DIR` is not optional. The contract script writes each accepted
report to `$JOB_KIT_REPORT_DIR/<job>.<run>.<attempt>.json`, defaulting to `.` --
the process's own working directory -- when the variable is unset, which
scatters report files wherever llm-kit happened to be invoked from.

Every emitted job sets `workspace.isolate: false`. llm-kit passes the attempt
workspace as the contract's cwd, so a `contract.directory` is dead once a
workspace resolves. Isolating into a worktree would also hand the audit a
committed snapshot instead of the working tree it exists to check -- the wrong
subject when the point is auditing uncommitted state.

The emitted job file is a machine-emitted artifact, not authored content, so it
belongs under `tmp/` and is not committed alongside this reference. Committing
it would trip md-domain's own project-doc standards criterion PD-10
(`machine_emitted_artifact_provenance`) against md-domain's own output.

The report shape each job must produce is not restated here -- see "Unattended
runs: the acceptance contract" above; `check_project_doc_audit.py` is its
single source of truth.
