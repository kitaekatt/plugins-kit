# Adapter concept -- design record

This is the historical design record for the md-audit adapter. Current guidance is in the [model-task adapter reference](../../reference/adapters.md). [Negative-results catalog](../../reference/adapters-negative-results.md). Search when considering an adapter candidate, to check it was not already closed.

Status: ADMITTED and IMPLEMENTED for one model-task pair. The `md-audit`
EVIDENCE PACK, in its compact form at a single call, is the standard
configuration for the local qwen3.8-27b endpoint auditing markdown. The owner
made that call on 2026-09-04 against the measurement in [adapter-measurements.md](adapter-measurements.md) ("Outcome"), and
the seam is settled in "Seam" below. No adapter is admitted for any other
model or task.

## Definition

An adapter is task-specific context attached to one model (or model class) doing
one task so that model produces better results. It is attached only for that
model. Selection therefore has two axes: the model or capability tier, and the
task.

The strong model's prompt is unchanged. An adapter is a targeted context-shaping
intervention for the model whose performance it is intended to improve, not a
general rewrite of the task.

## What an adapter is not

- A general prompt improvement. If every model needs it, put it in the task's
  own prompt.
- A model-agnostic tool.
- Sampling parameters.
- A fine-tune.

## Evidence and the empirical bar

The motivating evidence is a 2026-09-04 measurement: on a markdown audit (one
artifact plus its md-domain standards document, returning JSON findings with
rule ids), qwen3.8-27b served locally by NInfer used model-default sampling,
reasoning_effort xhigh, and max_tokens 60000. It returned one completion per
request. Delivery is therefore not the target gap; quality is.

Adapters are hypotheses, never assumptions. A candidate is admitted only after
measurement records its metric, sample size, cost, and two control runs without
the adapter. A single run, including n=1, never admits an adapter. The measured
model-task pair is the only pair to which that adapter may be applied.

## Candidate attachment seams

The candidates considered were (the choice is recorded under "Seam" below):

1. `awesome-kit` `orchestrate`, at brief-authoring time, keyed by the routed
   model. This can shape the brief before dispatch, but its ownership and timing
   must be tested with the first adapter.
2. The `llm-scripting-kit` model-endpoint registry entry, represented by
   [`plugins/llm-scripting-kit/lib/llm_scripting_kit/model_endpoints.py`](../../../plugins/llm-scripting-kit/lib/llm_scripting_kit/model_endpoints.py). A
   per-endpoint context is task-agnostic, so it cannot select the required task
   axis by itself; endpoint context alone is the wrong axis.
3. The task skill itself, such as `md-domain`, shipping a per-tier variant.
   This keeps task knowledge near the task, but may make model-specific shaping
   less reusable.

The seam these were decided in favour of is recorded under "Seam" below.

## Adapter artifact contract

[Adapter artifact contract and evidence pack](adapter-artifact-contract.md). Should read when changing the adapter artifact shape, the corpus-independence ground rule, or the evidence pack rows.

### Known defect carried from the prototype

`_resolve_path` in `evidence_pack.py` parses a reference with `urlsplit` BEFORE
stripping a trailing `:<line>` citation. A scheme may legally contain dots, so a
bare filename with a line number -- `helper.py:1`, `notes.txt:9` -- parses as
the scheme `helper.py` and is reported `external` instead of being resolved
against the repository. A citation carrying any directory component
(`scripts/helper.py:42`) is unaffected, because the slash rules out a scheme.

It is NOT fixed, and that is a MEASURED decision (2026-09-04 screen) rather than a deferral.

The fix is small. Stripping the trailing line number before parsing is
sufficient on its own: the token then carries no colon, so the existing scheme
test behaves correctly, and `mailto:` and host-with-port forms keep working. The
deleted `v2` profile also required `://` for a scheme, which is unnecessary and
would have broken those forms.

It is also correct. On the 21-file screen, five files carry a misparsed
citation and four produce a different pack once fixed. The changed rows move
references such as `shop.gd:47` and `list-plans.js:58` from `external` to
`exists` against the real file, so the unfixed pack does not merely omit those
references -- it states something false about them.

It does not pay. Two screen arms with the fix (2026-09-04, same corpus, same
ground truth of 106 pairs, same engine and request configuration) scored recall
0.330 and 0.321 at precision 0.921 and 0.944, for F1 0.486 and 0.479. The
adopted configuration's two arms scored recall 0.377 and 0.311 at precision
0.976 and 0.971, for F1 0.544 and 0.471. The fixed mean is F1 0.483 against
0.508, and the difference between the means is smaller than the spread between
the adopted configuration's own two arms, so the honest reading is no
detectable effect rather than a regression. ADP, the family those references
feed, did not move: 2 and 1 exact before, 1 and 2 after.

So the pack keeps a known-false row rather than taking an unmeasurable change
to the measured stimulus. Revisit only alongside a change that has its own
reason to re-measure; do not fix it on correctness grounds alone, because that
argument was tested on 2026-09-04 and did not hold.

## Anti-patterns

- Leak adapter text into the strong model's prompt. That changes the control and
  taxes a model that did not need the intervention.
- Call a task-wide prompt defect an adapter. Fix the task prompt for every model.
- Adopt an adapter on n=1 or on a result with no twice-run control.
- Apply an adapter to a model that was not measured to need it.

## Measurement results

[Adapter measurements](adapter-measurements.md). Search when you need a 2026-09-04 corpus A/B figure, the adopted-configuration F1/token table, a closed single-call lever, or the sampling and tool-loop findings.

## Seam

The seam question is settled, and none of the three candidates above won it.

The adapter is owned END TO END by the task skill, `md-domain`, and enforced in
`plugins/skills-kit/skills/md-domain/scripts/emit_audit_jobs.py` -- the emitter that materialises
an audit prompt into a job file. That script already receives the endpoint
names and already writes an `endpoint_preference` list into every job, so the
model axis was an input it held all along. The record's premise that the task
skill cannot know the model was false in the shipped code.

The pack builder lives beside it at `plugins/skills-kit/skills/md-domain/scripts/evidence_pack.py`
with `build_pack(repo_root, rel_path, compact=True, max_chars=24000)`. It is the
prototype's compact profile, ported byte-for-byte; the eight experiment profiles
that lost or were disqualified are not shipped.

Enforcement is by construction rather than by convention. `emit_audit_jobs.py`
attaches the pack when EVERY preferred endpoint is admitted, attaches nothing
when none is, and FAILS the emit when the list mixes the two -- job-kit resolves
that list at run time, so a pack chosen at emit time against a mixed list is
wrong for whichever endpoint it did not choose. Admission is per measured pair,
which is stricter than a model-tier test: an endpoint id in that set is a claim
that this adapter was measured for that endpoint on this task.

The admitted set is CONFIGURATION, not a shipped list, and its default is empty.
Endpoint ids differ per user and per fleet, so a fixed list would make the
adapter dead for anyone whose endpoints are named differently and would put a
machine-identifying name in a public repository. The set is read through
skills-kit's existing layered config as
`adapters: {md-audit-evidence-pack: {admitted_endpoints: [...]}}`
(`skills_kit_lib/standards_resolve.py`); an unconfigured run admits nothing and
therefore behaves exactly as if the adapter did not exist.

The rejected alternative was a split: the task skill DECLARES the condition and
the caller enforces it. A cross-check rejected it as a two-sided contract with
no test that sees both sides -- nothing obliges a caller to read the
declaration, and a caller that forgets produces a plausible report at the lower
score with no error for anyone to notice.

The wrapper line introducing the pack in the prompt is part of the measured
stimulus. The 2026-09-04 figures were produced with that exact framing and no
code fence, so rewording it changes the prompt the measurement was taken
against.

One dependency, worth naming because it is invisible from the emitter.
Enforcement holds because the `workflow/*-detect.js` lanes build their
prompts in process and hard-pin a frontier model, so no admitted endpoint ever
reaches them. That pinning is documented in `plugins/skills-kit/skills/md-domain/references/lanes/audit-lane.md`
under "Model pinning". The day a lane gains a configurable model, that lane
becomes a second path to an audit prompt and this enforcement no longer covers
every caller.
