# Model-task adapters

This is the provisional reference for building adapters in plugins-kit. It is
based on one admitted adapter, the md-audit evidence pack for the local
qwen3.8-27b endpoint, and one negative transfer of that idea to md-domain code
directory generation. Those two results establish a working method, not a
general theory. Amend this reference when another model-task pair supplies
contrary evidence.

The detailed md-audit measurements are in
[adapter measurements](../planning/adapters/adapter-measurements.md). Search when you need a figure behind this guidance.
The design history is in the
[adapter design record](../planning/adapters/adapter-design.md). Search when you need a decision behind this guidance.
[Negative-results catalog](adapters-negative-results.md). Search when
considering a candidate adapter, before spending a run on it.

## Definition

An adapter is task-specific context attached to one model, endpoint, or measured
capability tier doing one task so that it produces better results. Selection has
two independent axes:

1. **Model axis:** the model, endpoint, or capability tier for which the
   intervention was measured.
2. **Task axis:** the exact task whose output and admission criteria the
   intervention serves.

The unadapted model's task prompt remains the control. In particular, an adapter
for a weaker or local model does not leak into the prompt of a stronger model
that did not need it.

An adapter is not:

- a task-wide prompt correction; if every model needs the change, fix the task
  prompt;
- a model-agnostic tool;
- a sampling parameter or repeated-sampling policy; or
- a fine-tune.

A deterministic prepass can produce adapter content, as the md-audit evidence
pack does. The prepass is not the adapter by itself: the measured artifact also
includes the resulting content, its framing, and its location in the prompt.

## Ground rule: corpus independence

Corpus independence is an eligibility rule, not another score. An adapter may
use context computed at request time from the subject artifact and its
repository, generic instructions, and material in the task's own standards.
It may not encode information learned from the evaluation corpus.

Disallowed inputs include ground truth, reviewer verdicts, per-file results,
confirmed-finding exemplars mined from the corpus, frequency-ranked checklists,
negative rules distilled from dismissals, file-specific hints, and calibration
fitted on the corpus. A candidate using any of them is **disqualified**. Do not
run it and describe the outcome as a measured loss; it was never an eligible
adapter. Proxy ground truth is an instrument for scoring, not an input to the
artifact.

Corpus-independent construction does not prove corpus robustness. It merely
makes that claim possible to test on a repository that did not shape the
candidate. The md-audit pack's held-out result is recorded in the measurement
record: search `../planning/adapters/adapter-measurements.md` for "Measurement results".

## Empirical admission bar

An adapter begins as a hypothesis. Admit it only after a comparison under the
same task, corpus, request configuration, scoring instrument, and model
selection:

- run the unadapted control at least twice;
- run the candidate at least twice;
- name the metric, scoring instrument, corpus, and sample size;
- preserve the exact prompt framing, position, request configuration, and
  artifact digest for each arm; and
- record added tokens and extra model calls beside the quality result.

Never admit from `n=1`. Use the controls' own inter-arm spread as the first
noise estimate. A between-condition delta smaller than that spread is not a
detectable effect on this instrument. The experiment applied this rule in both
directions: it retracted an apparent generation cost increase and declined a
correct reference-resolution fix whose score did not separate from the
unchanged pack.

Admission is limited to the measured model-task pair and request configuration.
A result for md-audit does not admit the same artifact for generation, another
md-domain lane, a differently configured endpoint, or a model presumed to sit
in the same tier. A tier selector is justified only by measurements that support
the tier as the unit of admission.

## Adapter artifact contract

Every candidate and admitted adapter should leave a record with this shape:

```yaml
adapter:
  identity:
    model_selector: model id, endpoint id, or measured capability tier
    task_id: stable task identifier
  content:
    provenance: request-time, generic, or standards-derived sources
    payload: exact generated or static context
  prompt_position:
    insertion_point: position relative to task instructions, subject, and schema
    wrapper: exact text framing the payload
  cost:
    added_tokens: measured input or total token delta
    extra_calls: model calls added per task unit
  admission_measurement:
    metric: named quality metric and scoring instrument
    sample_size: number of task units and independent arms
    control_runs_without_adapter: 2 or more
    candidate_runs_with_adapter: 2 or more
    request_configuration: exact measured configuration
    comparison: same task and conditions with and without the adapter
  application_rule:
    admitted_model_task_pairs: only pairs supported by the measurement
    behavior_when_unconfigured: adapter absent
```

Eligible payload shapes include generic or standards-derived guidance and
examples, a required scan plan, deterministic structural facts computed from
the current request, an excerpt of the applicable standards, or a decomposition
plan. This is an open list. Provenance and admission, not resemblance to the
first evidence pack, decide whether a future shape is an adapter.

Content, wrapper, prompt position, and request configuration are part of the
measured stimulus. They are not incidental implementation details. Record token
and call cost because the configuration with the highest quality score need not
be the right default; that distinction decided the shipped md-audit profile.

## Ownership and enforcement seam

In plugins-kit, the **task skill owns an adapter end to end**. It owns the
builder or static content, model-task admission lookup, prompt insertion,
measured request configuration, and tests. It enforces the decision at the
emitter that materializes the final prompt or job, where both selection axes
are present.

The shipped example is md-domain's
[`emit_audit_jobs.py`](../../plugins/skills-kit/skills/md-domain/scripts/emit_audit_jobs.py).
It attaches the evidence pack when every preferred endpoint is admitted,
attaches nothing when none is admitted, and rejects a mixed admitted and
non-admitted preference list. Choosing one prompt before a downstream runner
resolves a mixed list would necessarily be wrong for one possible endpoint.

The rejected seam split responsibility in two: the task skill would declare a
condition and each caller would be expected to consume it. No test saw both
sides of that contract. A caller could forget the declaration and still return
a plausible report at the lower control score, with no failure to expose the
omission. Ownership at the emitter turns selection into construction rather
than convention.

Endpoint admission is local configuration with an empty default. Endpoint ids
vary by user and fleet; committing them would both misroute other installations
and publish machine-identifying data. An endpoint's presence in the admitted set
is a claim that the adapter was measured for that endpoint and task. An
unconfigured run must behave exactly as though the adapter does not exist. The
key and mixed-list behavior are documented in
[Configuring md-domain standards](../../plugins/skills-kit/skills/md-domain/references/configuring-standards.md#adapters).

This seam is complete only while it covers every route that can emit the task.
If another lane gains configurable model routing, it becomes another emission
path and must either pass through the same enforcement point or enforce the same
rule itself with an end-to-end test.

## Best practices (as of 2026-09-07)

[Adapter best practices](adapters-best-practices.md). Must read when diagnosing, measuring, admitting, or shipping an adapter.
