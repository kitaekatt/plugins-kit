# Adapter measurements -- md-audit evidence pack

Measurement record for the md-audit adapter described in the
[adapter design record](adapter-design.md).

## Measurement results

Why an evidence pack: the diagnosis of the motivating 59-file audit showed the
local model's misses concentrated in facts absent from a single-shot prompt.
It found 1 of 25 ancestor-duplication cases, confirmed 0 of 23 code claims,
missed 30 of 38 mechanical-hygiene cases, and cited paths and line anchors it
could not resolve. The cloud auditors ran with a read-only filesystem, and
their outputs cited repository facts absent from their brief. The pack
pre-computes those facts deterministically and supplies them to the local
model only, at zero extra model calls.

The instrument matches pairs exactly by `(file, canonical rule)` against
reviewer-confirmed proxy ground truth, and reports recall and precision. Corpus
A has 53 files and 198 ground-truth pairs. Each condition has two independent
arms:

- Control: recall 0.237 / 0.217, precision 0.839 / 0.843 (means 0.227 / 0.841).
- Compact evidence pack: recall 0.328 / 0.298, precision 0.844 / 0.881
  (+8.6 recall points, +2.2 precision points over control means).
- Compact pack plus cross-file duplication rows (v4c): recall 0.338 / 0.354,
  precision 0.848 / 0.814 (+11.9 recall points, -1.0 precision point over
  control means). This is the best single-call adapter. Its cross-file
  duplication (CCP) family was 8/8, versus 5/5 for the pack and 1 for control.

Corpus B is held out: 22 files (8 CLAUDE.md, 6 SKILL.md, and 8 project docs)
with 69 folded ground-truth pairs. Its ground truth used two cloud workers,
cloud review lanes, and review of the local model's findings, folding in true
local findings the cloud missed. Cloud workers reached recall 0.68 and 0.76,
with precision 0.86-0.87. On B, control recall was 0.261 / 0.246 and precision
0.750 / 0.654; the compact pack reached recall 0.319 / 0.304 and precision
0.710 / 0.955 (+5.8 recall points, +13.1 precision points over control means).
The pack gain replicates on an untuned repository. v4c has not run on B.

Closed single-call levers, all corpus-independent unless noted: pack position
(system tail versus user head) made no difference; v2 (path-semantics fix,
deterministic claim checks, and per-section budgets) lost because budgets
dropped rows that fed wins; a bigger 40k pack left recall flat and reduced
precision by 10 points; the standards' complete rule list as an unranked
checklist gave no gain; a system demand for every-family coverage scored below
the pack; medium reasoning effort reduced recall by 7-13 points; negative rules
collapsed recall and are also disqualified by the ground rule.

Completeness is the adapter's responsibility. A miss caused by a fact the
pack did not carry is a pack defect, not a model limit: the pack must remove
the need for tool calls. The check is a harness run with read-only tools over
the same brief -- anything the tool loop looks up that the pack did not carry
gets compiled into the next pack version.

The dominant effect is sample variance, not prompt content. Two arms of the
same condition agree on only about half their true pairs. With the pack, the
union of two independent samples gives recall 0.404-0.439 on A and 0.406 on B,
at precision 0.78-0.82; four samples give recall 0.50 on A and 0.58 on B, at
precision 0.67-0.80. Requiring two votes of four gives recall 0.37 at precision
0.91. The server produces one completion per request (n=1), so k samples cost
k requests. This has zero implementation complexity and is an adoption cost
decision for the owner.

A further seam candidate, considered and not chosen: a job specification
(job-kit) that declares the
files and generators a unit needs, materialized into the query by the runner
per endpoint kind -- inlined for a transport endpoint, listed as readable for a
harness endpoint. The completeness guarantee then lives in the job file.

The next measurements, if the loop continues, are v4c on corpus B; a harness
check of the pack's no-tool-calls guarantee; and a per-family decomposition
(multi-call) compared with sampling at equal request count. Then the generation
lane (analyze plus generate claude-md) may begin, gated on accepted audit
quality. Admission covers only the
measured qwen3.8-27b / md-audit pair, and the generation lane is not admitted
by it.

## Outcome

The owner adopted the compact evidence pack at a SINGLE call as the standard
configuration for this model-task pair. Recorded here so the reasoning survives
the experiment.

The deciding view was a single-number one. F1 over exact pairs, on a 21-file
screen with 106 ground-truth pairs, alongside the token cost of producing it.
Cost is stated in tokens rather than wall clock because two of the arms ran
concurrently against one server, which makes their elapsed times meaningless.

| Arm | Recall | Precision | F1 | Tokens | vs control |
|---|---|---|---|---|---|
| Bare control | 0.227 | 0.841 | 0.36 | 759k | 1.0x |
| Compact pack, one call | 0.344 | 0.974 | 0.51 | 815k | 1.1x |
| Compact pack, union of two samples | 0.425 | 0.978 | 0.59 | 1.63M | 2.1x |
| Tool-using harness, no pack | 0.387 | 0.759 | 0.51 | 1.79M | 2.4x |
| Tool-using harness plus pack | 0.382 | 0.827 | 0.52 | 1.67M | 2.2x |
| Tool-using harness plus pack, two samples | 0.491 | 0.825 | 0.62 | 3.34M | 4.4x |

The adopted row is the second. It buys 15 points of F1 over the bare control
for 7 percent more tokens, and it is the only row whose precision stays near
0.97. Every higher-scoring row costs at least twice the control and gives up
15 precision points or more.

Three findings behind the table are worth keeping.

**Sampling beats prompt content, and it is not free.** Two arms of one condition
agree on roughly half their true pairs, so the union of two samples is the
largest single gain available. It was NOT built into the driver. Re-auditing is
already possible whenever a caller wants that recall, so a k-loop would spend
double on every audit to serve the minority of cases that want it. The default
is one call; a second audit is the caller's decision, taken per run.

**Tools are where the strong models get their lead, and the pack recovers only
part of it.** Cloud auditors given a read-only filesystem reach recall 0.68 to
0.81. The local model given the same tool loop reaches 0.387, and its precision
falls to 0.759 because a tool loop invents findings the pack does not. Adding
the pack to the tool loop raises precision to 0.825 and CUTS its tool calls
from about 300 to 215 over 21 files, because the model stops hunting for context
it was already given. The pack makes the tool path cheaper; it does not make it
worth 2.2x.

**One family resists the pack.** Code-directory findings fall from 11 exact in
the tool loop to 5 with the pack present, the only family where a tool loop
beats the pack outright. That is the standing candidate for the next pack
version under the completeness rule above.

A separate hypothesis was closed against this table: mining the strong models'
actual tool calls and precomputing those lookups into the pack. Two variants
were built, one carrying path contexts and topic owners and one carrying paths
alone. The first lost on both screen arms and the second was neutral. The bound
was visible in the mining itself, which found only 11 of 18 residual misses
addressable by any additional lookup, and 3 already carried by the pack and unused.
Precomputing more context does not raise single-call recall.
