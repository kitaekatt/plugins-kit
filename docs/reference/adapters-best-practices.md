# Model-task adapter best practices (as of 2026-09-07)

These are priors from one successful application and one negative
transfer. Keep the headings stable enough for later experiments to confirm,
narrow, or replace them.

### Read the task's output admission criteria first

Ask whether the task would accept the information the adapter plans to supply.
The generation transfer failed this test structurally. Audit criteria required
mechanical lookups that the local model skipped, so supplying those facts paid.
Generation's
[`coverage-standards.md`](../../plugins/skills-kit/skills/md-domain/references/standards/coverage-standards.md)
criterion `absent-fact-earns-ambient-cost` admits only facts a straightforward
local reading does not reveal and explicitly rejects a file inventory. Files,
import graph, dependencies, and entry points computed by the generation pack
were therefore inadmissible by
construction. Prompt tuning could not make those sections become good output.

Read the criteria before building the prepass, not after measuring its prose.
For the full negative result,
search `adapters-negative-results.md` for "Generation-lane evidence-pack transfer".

### Diagnose an adapter-shaped gap

Start from repeated misses and identify what information or presentation the
affected model lacks. The md-audit diagnosis found that misses clustered around
repository facts absent from the single-shot prompt: ancestor duplication,
code-claim verification, and mechanical checks. That supported a deterministic
evidence pack. It did not support a generic instruction to try harder.

If the defect is shared by every model, repair the task prompt. If the gain comes
from repeated sampling, expose a sampling choice. If tools are essential, use a
tool-capable execution path. Call the intervention an adapter only when the gap
is specific to one model-task selection and context can address it. For the
diagnosis behind the first pack,
search `../planning/adapters/adapter-measurements.md` for "Measurement results".

### Establish within-condition noise before comparing conditions

Run identical controls before interpreting a candidate delta. Two md-audit arms
of the same condition agreed on only about half of their true pairs, and the two
generation controls differed by 17,605 reasoning tokens. A single comparison
can therefore suggest a large benefit or cost that disappears on repetition.

Treat the inter-arm spread as a noise floor, report both arms rather than only
their mean, and use more repetitions or a stronger instrument when the proposed
effect does not clear it. This is why two controls and two candidate arms are
the minimum admission evidence.

### Freeze and fingerprint the measured stimulus

Correctness is necessary but does not by itself authorize changing an admitted
artifact. A real path-resolution defect in the md-audit pack was fixed correctly
and measured twice, yet its mean F1 differed from the admitted pack by less than
the admitted pack's own arm-to-arm spread. The fix was not shipped. The evidence
and decision are preserved in the design record:
search `../planning/adapters/adapter-design.md` for "Known defect carried from the prototype".

Hash generated content, preserve the exact wrapper, and treat changes to
content, framing, position, or request configuration as new stimuli. Batch a
correctness repair only with a change that has its own reason to remeasure when
the repair itself has no detectable benefit.

### Record quality and total cost together

Choose the operational profile from quality and cost, not quality alone. On the
md-audit screen, the admitted single-call pack moved F1 from 0.36 to 0.51 for
1.1x the control tokens. Higher-scoring repeated-sample and tool-using rows cost
2.1x to 4.4x. The single-call profile became the default even though it did not
have the highest raw F1. For the compact comparison,
search `../planning/adapters/adapter-measurements.md` for "Outcome".

Measure cost in the unit the execution actually consumes. Concurrent wall time
against one server was not comparable in this experiment, so the adoption
decision used tokens and calls.

### Test sampling before adding prompt machinery

Check whether independent completions vary more than prompt variants before
building more context machinery. The largest recall gain in md-audit came from
the union of independent samples, not from another prompt section. That is a
useful diagnosis even when repeated sampling is not the default.

Do not silently convert this finding into a doubled run. Re-auditing was already
available to callers, while a built-in two-sample default would charge every run
2.1x. Keep one call as the measured default and let the caller buy more recall
when a particular run warrants it.

### Treat completeness as a testable adapter obligation

For an evidence adapter intended to replace repository lookups, a miss caused by
an absent fact is an adapter defect, not automatically a model limit. Run the
same brief through a read-only tool-using harness. Compile facts the tool loop
needed but the adapter omitted into the next candidate, then remeasure it.

Completeness does not mean including every fact the harness touched. The
transcript-mined variants showed that some evidence was already present but
unused, and more rows could dilute attention. The harness identifies candidate
gaps; admission criteria and repeated measurements still decide what enters the
artifact.
Search `adapters-negative-results-pack-screens.md` for "Transcript-mined lookup packs".

### Validate on an untuned corpus before claiming corpus robustness

The ground rule prevents direct corpus leakage, but design choices can still fit
the corpus that suggested them. Repeat the control and candidate on an untuned
repository before claiming the effect is corpus-robust. The compact md-audit
pack replicated on a held-out repository; an expanded cross-file variant did
not produce the same net advantage there. Neither result broadens admission to
another task or model.

### Enforce selection at one prompt-emission seam

Put model-task selection where the final prompt or job is materialized and give
that component end-to-end ownership. Test admitted, unadmitted, and mixed model
selections there. Inventory every other route capable of emitting the same task;
a bypass invalidates the enforcement claim.

Avoid declaration-only APIs that depend on every caller remembering to inspect
and honor a flag. Their failure mode is silent quality regression rather than a
useful error.

### Verify the published path end to end

An adapter is not done when its builder works or its source is published. Run a
real task through the published artifacts, routing layer, final emitter,
transport, response validator, and admission configuration. Assert that the
adapter actually attached and that the accepted result came from the intended
endpoint.

The first such md-audit run exposed three independent integration failures that
unit and prototype measurements had not:

1. A hidden routing floor required one harness's control id, so transport and
   alternate harness endpoints were unroutable. The repair expressed the safety
   requirement as an effect each backend could guarantee.
2. The emitted job told a toolless transport to open three files even though the
   measured prompt had inlined them. The repair made the production payload
   match the measured execution shape.
3. The job omitted the measured request configuration, so a 4,096-token default
   was consumed by reasoning before any answer. The repair carried the admitted
   configuration through the job.

Also verify that local admission configuration exists. The first shipped
version had an empty default as intended, but no local configuration admitted
the target endpoint, so merely inspecting published source did not prove the
adapter had ever attached.

### Keep endpoint admission local and empty by default

Do not commit hostnames, fleet endpoint ids, or local routing names. Ship the
configuration schema and an empty admitted set. A user or fleet configuration
can then bind the measured model-task claim to its local endpoint name, while an
unconfigured installation retains the exact control behavior.

Fail loudly when one emitted job mixes admitted and unadmitted endpoints. An
adapter selected before runtime routing cannot be correct for both.

### Ship only the admitted profile

Keep losing, disqualified, and diagnostic variants in the experiment rather
than in production switches. Shipping them enlarges the support surface and
invites an unmeasured combination to become a de facto configuration. The
md-audit implementation retained the compact winning builder and left the
experimental profiles behind; the closed variants and their lessons are
cataloged separately.
[Adapter experiments that did not pay](adapters-negative-results.md). Search when proposing a variant that may already have been closed.

When a future variant wins, replace or version the admitted artifact together
with its measurement record. Do not accumulate a menu of profiles whose names
outlive the evidence that distinguished them.
