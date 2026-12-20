# Adapter artifact contract and evidence pack

Artifact contract for the md-audit adapter described in the
[adapter design record](adapter-design.md).

## Adapter artifact contract

```yaml
adapter:
  identity:
    model_selector: model id or capability tier measured for this adapter
    task_id: stable identifier for the task
  content:
    - compact generic or standards-derived rule-id checklist
    - generic or standards-derived examples of correctly cited findings
    - required scan-plan step
    - pre-computed structural facts supplied as data
    - standards excerpt trimmed to applicable rules
    - decomposition into per-rule-family calls
  prompt_position: explicit insertion point relative to task instructions and artifact
  cost:
    added_tokens: recorded count
    extra_calls: recorded count
  admission_measurement:
    metric: named quality metric
    sample_size: n
    control_runs_without_adapter: 2
    comparison: same task and conditions with and without the adapter
  application_rule: apply only to the measured model-task pair
```

The content and prompt position are part of the artifact, not an implementation
detail. Cost includes added tokens and extra calls. The admission record must
show the result against both control runs and preserve the cost of the
intervention.

### Adapter ground rule

An adapter is corpus-independent and may not encode information from the corpus.
Allowed context is computed at request time from the artifact and its repository,
generic instructions, a sampling strategy, and material from the standards
document itself. Disallowed context includes ground-truth, reviewer verdicts, or
per-file results: mined exemplars, frequency-ranked checklists, negative rules
distilled from dismissals, and calibration fitted on the corpus. A learnings pack
built from reviewed findings is disqualified, not measured as a loss.

### First concrete content: the md-audit EVIDENCE PACK

The first adapter is the `md-audit` EVIDENCE PACK. It is deterministic,
produced by a prepass, and inserted after the audited file and before the
response schema for the local model only. It adds zero model calls. Each row
carries the exact criterion ids it serves: `placement_not_in_skill_dir`,
`placement_maturation`, `adp_discoverability`, `crp_unitary_reading_task`,
`adp_one_hop_deep`, `adp_no_claude_md_back_reference`,
`ccp_no_skill_content_duplication`, `readme_role`,
`machine_emitted_artifact_provenance`, `hygiene_thresholds`,
`mechanical_convention_hygiene`, or `ancestor_convention_conformance`.

The pack contains identity (artifact routed by PATH, role, direct code files,
and whether the code-directory dimension applies); measurements (lines, bytes,
heading tree, and largest-section share); references (every link, backticked
path, and path:line citation resolved as exists, missing, or directory, with
the actual target line quoted); ancestors (the CLAUDE.md chain, duplicate
candidates at >= 0.85 similarity quoted with both line numbers, and
ancestor-declared conventions quoted verbatim); claim evidence (identifiers
named next to verbs such as "lives", "defines", "exports", or "reads"
grepped in the named file, with NOT FOUND stated plainly); and mechanical
checks (non-ASCII characters, machine-specific absolute paths, temporal
deixis, dead line citations, and the mechanical contract-check verdicts).
It closes with: "Evidence rows are facts, not findings. A row with no rule
violation is not a finding."

Each audit row records the pack's sha256 and size so a result is reproducible.
