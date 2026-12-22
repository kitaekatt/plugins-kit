# Adapter experiments that did not pay

This catalog records adapter candidates and operating profiles that should not
be rediscovered as fresh ideas. Read it with the
[model-task adapter reference](adapters.md), which defines the ground rule and
the empirical admission bar. "Did not pay" has four distinct meanings here:
a measured quality loss or null result, a cost rejection despite a quality
gain, disqualification before measurement, or an integration assumption that
failed end to end. Each entry names which one applies.

[Adapter measurements](../planning/adapters/adapter-measurements.md). Search when you need the durable md-audit comparison tables behind an entry. Screen-only details in `adapters-negative-results-pack-screens.md` cite
the dated headings or variant rows in the experiment task
record's `ledger.md`; the generation and integration evidence cites its
`plan.md`, `log.md`, or `CLAUDE.md`. Those task files are named without their
machine-local location because this repository is public.

## Generation-lane evidence-pack transfer

**Tried.** The audit pack's shape was transferred to md-domain generation on
one code directory. A deterministic prepass supplied files, the internal import
graph, external dependencies, and entry points. Two unchanged controls and two
pack arms used the same request configuration.

**Observed.** The control arms used 6,926 and 24,531 reasoning tokens; the pack
arms used 15,711 and 22,147. Their means were 15,728 and 18,929, a 3,200-token
between-condition gap against the control condition's own 17,605-token spread.
There was no detectable cost effect. The earlier single-pair statement that the
pack "roughly doubled" cost was RETRACTED when the second control ran. A weak
eight-fact presence check likewise scored 3.5/8 for control and 4.0/8 for the
pack, inside the observed noise; every arm missed the same four facts.

Those arms are supporting evidence, not the verdict. The generation standard
[`absent-fact-earns-ambient-cost`](../../plugins/skills-kit/skills/md-domain/references/standards/coverage-standards.md)
admits only a fact that a straightforward reading of the local mistake site
does not reveal, and its example rejects a file inventory by name. The pack's
files, import graph, external dependencies, and entry points are all
recoverable from that reading. They were inadmissible output by construction,
so the model was right to omit them.

**Takeaway.** The audit and generation tasks have different information
economies. Audit rewards mechanical lookups that the model otherwise skips;
generation charges ambient-document space only for facts local reading does
not reveal. More arms or different framing cannot make the transferred
sections admissible. Close this pack shape for generation without generalizing
the result to other adapter shapes.

Source: experiment task record, `plan.md` Accomplished entry dated 2026-09-05,
`log.md` repeated-arm entry dated 2026-09-05, and `CLAUDE.md` "Where we are
today".

[Single-call evidence-pack screens](adapters-negative-results-pack-screens.md). Search when proposing a change to the md-audit evidence pack's content, size, position, reasoning effort, checklist, or precomputed lookup rows.

## Reference-resolution fix

**Tried.** The pack's path resolver was corrected to strip a trailing line
number before URL parsing. The old order falsely classified bare references
such as `helper.py:1` as external.

**Observed.** Five of 21 screen files contained an affected citation and four
packs changed; the repaired rows resolved against real files. Two corrected
arms scored F1 0.486 and 0.479, mean 0.483, against the admitted arms' mean
0.508. The 0.025 difference between means was smaller than the admitted
condition's own 0.073 arm spread, and the target ADP family did not move.

**Takeaway.** The fix is correct and measured, but it was not shipped because
it had no detectable task effect and would change the admitted stimulus. Batch
it only with a change that has an independent reason to remeasure; do not call
the result a regression or reopen it on correctness alone.

Source:
[Known defect carried from the prototype](../planning/adapters/adapter-design.md#known-defect-carried-from-the-prototype).

## Repeated sampling as the default

**Tried.** Independent compact-pack completions were unioned instead of making
one request per file.

**Observed.** On the adoption screen, the union of two samples reached F1 0.59
at 2.1x control tokens, compared with F1 0.51 at 1.1x for the single-call pack.
Sampling improved quality; it was not a null result.

**Takeaway.** Built-in repeated sampling was rejected on operating cost, not
quality. Re-auditing remains a caller-selected way to buy recall for a specific
run, but it is not the adapter's default and should not be smuggled in as prompt
machinery.

Source: [Outcome](../planning/adapters/adapter-measurements.md#outcome).

## Tool-using harness profiles

**Tried.** The local qwen3.8-27b endpoint ran the same audit through a read-only
tool loop, both without the pack and with it; the pack-plus-tools condition was
also unioned across two samples.

**Observed.** The no-pack tool row reached F1 0.51 at 2.4x control tokens, the
single pack-plus-tools row reached 0.52 at 2.2x, and its two-sample union reached
0.62 at 4.4x, the highest measured qwen score. For context, the non-tool
two-sample pack also scored higher than the default, F1 0.59 at 2.1x. These
profiles improved quality; they did not fail the quality comparison.

**Takeaway.** This is a cost rejection, not a quality rejection. The admitted
single-call pack bought most of the useful gain for 1.1x control tokens and
kept precision near 0.97; every higher-scoring row cost 2.1x to 4.4x. Use a
tool-capable path when the run warrants that cost, but do not describe it as a
free completion of the evidence pack.

Source: [Outcome](../planning/adapters/adapter-measurements.md#outcome).

## Published-source inspection as completion evidence

**Tried.** After the adapter was implemented and published, its source,
builder, unit coverage, and emitted job were inspected as evidence that the
feature was complete. A real audit was then run through the published emitter,
routing layer, transport, and response check.

**Observed.** The end-to-end run exposed three independent blockers. A hidden
routing floor required one harness-specific control and excluded transport
endpoints; the emitted prompt told a toolless transport to open three files
that the measured prompt had inlined; and the job omitted the measured request
configuration, so a 4,096-token default was consumed by reasoning before an
answer. Local admission configuration was also absent, so the pack had not
attached merely because its source existed.

**Takeaway.** Published source is not evidence that an adapter runs. Verify the
published path through selection, emission, routing, transport, response
validation, and local admission; each layer can preserve plausible-looking
source while defeating the measured configuration.

Source: experiment task record, `CLAUDE.md` "Where we are today" and `plan.md`
Accomplished entry dated 2026-09-05.

## What was not ruled out

This section is deliberately separate from the closed catalog. Each item below
was deferred or proposed without a measurement. None is evidence of a win, but
none may be called a measured loss.

### Per-rule-family decomposition

Separate calls using the correct md-audit families were deferred without an
arm. The required partition is CCP, CRP, ADP, Hygiene, and CD; the earlier
pilot's partition was not the proposed experiment. This remains a multi-call
candidate to compare with ordinary sampling at equal request count.

Source: experiment `plan.md`, `decomposition-adapter` item, and
search `../planning/adapters/adapter-measurements.md` for "Measurement results".

### Standards trimming

A smaller standards payload was proposed, but the density estimates were
unverified and no control/candidate arms ran. Trimming remains an unmeasured
hypothesis; the complete-checklist loss does not answer it because adding an
index and removing standards content are different stimuli.

Source: experiment `plan.md`, `standards-trim-adapter` item.

### Inverted suppression-signals pack

After the generation transfer failed, the task record proposed inverting the
prepass: compute what is already ambient or already stated near the relevant
site, and supply suppression signals serving
`already-ambient-suppressed`. No pack was built and no arm ran.

This is not the rejected content inventory in reverse wording. It targets
duplicate-candidate suppression rather than trying to insert cheaply
recoverable facts. Its eligibility and usefulness still need to be established
before admission.

Source: experiment `CLAUDE.md` "Where we want to get to" and `plan.md`
`generation-adapter-databench` item; criterion in
[coverage standards](../../plugins/skills-kit/skills/md-domain/references/standards/coverage-standards.md).
