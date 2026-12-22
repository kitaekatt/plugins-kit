# Single-call evidence-pack screens that did not pay

[Adapter experiments that did not pay](adapters-negative-results.md). Search when you need the verdict meanings or source conventions these entries use.

## Pack position: system tail versus user head

**Tried.** The verbose v1 pack was moved from the user-head condition to the
tail of the system prompt, leaving its content unchanged.

**Observed.** Both screen conditions reached recall 0.321. The system-tail arm
had precision 0.895; there was no recall gain to promote. This was a position
screen, not a comparison between different pack contents.

**Takeaway.** Do not reopen prompt position by merely swapping these two
locations. Position is part of a stimulus and a genuinely different framing
may still be tested, but this exact system-tail move supplied no detectable
benefit.

Source: experiment `ledger.md`, initial variant table, `v1p system-tail`; also summarized: search `../planning/adapters/adapter-measurements.md` for "Measurement results".

## Verbose v1 payload

**Tried.** The original verbose evidence pack retained resolved-OK reference
rows and longer section text. The compact successor collapsed those routine
rows and attached criterion ids directly to sections.

**Observed.** The verbose full arms reached recall 0.323 and 0.318 at precision
0.877 and 0.875. The compact pack was 36 percent smaller and remained within
the same noisy quality range. The owner selected the compact pack for the
admitted single-call profile.

**Takeaway.** More explanatory payload is not a free improvement. When two
forms are indistinguishable on quality, prefer the smaller measured stimulus
and do not restore verbose rows without a new reason to measure them.

Source: experiment `ledger.md`, initial variant table and 2026-09-03 20:40
verdict; adoption is recorded:
search `../planning/adapters/adapter-measurements.md` for "Outcome".

## The v2 profile

**Tried.** V2 combined corrected path semantics, deterministic claim checks,
one primary criterion id per row, and per-section budgets within a
12,000-character total. It also removed routine `exists` rows.

**Observed.** Its screen scored recall 0.255 and precision 0.900, against the
compact arm's 0.377 and 0.976. Budget cuts removed measurement and ancestor
rows that had fed correct CRP findings: that family fell from 15 exact pairs to
10, while deterministic CD checks did not recover the loss.

**Takeaway.** The bundle lost because evidence was budgeted by section before
the model saw it. Correcter labels and deterministic checks did not compensate
for dropping useful rows. Do not resurrect v2 as a bundle; isolate any future
correctness change and treat it as a new stimulus.

Source: experiment `ledger.md`, initial `v2` row, and `log.md` heading
"2026-09-03 19:08 -- v2 lost"; summary in
search `../planning/adapters/adapter-measurements.md` for "Measurement results".

## Expanded evidence pack at 24k

**Tried.** V4 added path labels, cross-file duplication rows, and deterministic
CD checks to the compact base, removed section budgets, and kept only a global
24,000-character cap.

**Observed.** The screen scored recall 0.321 and precision 0.919, within the
compact arms' recall range of 0.311 to 0.377 and below their roughly 0.97
precision. Its target CCP family improved to 6 exact pairs from 2 and 3, but
CRP, Hygiene, and Placement gave back the gain as the median pack grew from
about 7.5k to 13k characters.

**Takeaway.** A section can improve its target family while making the full
artifact no better. Judge the whole output, not the local row count; added
evidence can dilute attention paid to the admitted base.

Source: experiment `ledger.md`, `v4 (24k cap)` row.

## Expanded evidence pack at 40k

**Tried.** The same v4 content was allowed a 40,000-character global cap so
truncated cross-file and CD rows could enter the prompt.

**Observed.** Recall was 0.330 versus 0.321 at 24k, while precision fell from
0.919 to 0.814. More evidence rows produced more findings, not more true
findings; the approximately one-point recall difference was inside the much
larger arm-to-arm variance already observed.

**Takeaway.** Raising the cap did not repair the expanded pack. A larger pack
needs a targeted omission hypothesis, not the assumption that untruncated
evidence will be used.

Source: experiment `ledger.md`, `v4 (40k cap)` row; summary in
search `../planning/adapters/adapter-measurements.md` for "Measurement results".

## Cross-file-only expansion (v4c)

**Tried.** V4c kept only the v4 section that worked locally: cross-file
duplication rows, about 1.5k characters on top of the compact pack.

**Observed.** Against control, v4c gained 11.9 recall points and lost 1.0
precision point on corpus A, then gained 5.1 recall and 9.2 precision points on
held-out corpus B. Against the compact pack itself, however, it was +3.3 recall
and -3.2 precision on A, then -1.4 recall and -5.8 precision on B. The CCP
family gain replicated; the net advantage did not.

**Takeaway.** V4c is a measured family trade, not a better default. Do not
promote a targeted-family win into an overall adapter claim, especially when
the held-out corpus reverses the net result.

Source: experiment `ledger.md`, headings "v4c FULL CONFIRM" and "corpus B FINAL
instrument"; the corpus A result is summarized:
search `../planning/adapters/adapter-measurements.md` for "Measurement results".

## Complete unranked standards checklist

**Tried.** V3s appended every applicable canonical rule id and its standards
gist, in standards order and without corpus-derived ranking: 76 ids for
CLAUDE.md, 41 for skills, and 45 for project docs.

**Observed.** The screen scored recall 0.311 and precision 0.868. That supplied
no recall gain over the compact arms, reduced precision by about 10 points, and
left CD at one exact pair.

**Takeaway.** Input-side enumeration does not make this model traverse every
rule. A complete checklist is eligible under the ground rule, but completeness
of instructions is not evidence of completeness of attention.

Source: experiment `ledger.md`, 2026-09-03 23:50 entry and `v3s (legal
checklist)` row; summary in
search `../planning/adapters/adapter-measurements.md` for "Measurement results".

## System demand for every-family coverage

**Tried.** The compact pack gained a qwen-only system instruction demanding an
every-family review and spelling out CD distinctions.

**Observed.** Its screen scored recall 0.283 and precision 0.882, below both
compact recall arms, and returned zero exact ADP pairs.

**Takeaway.** A stronger demand for breadth does not create the missing scan
behavior. Do not substitute imperative wording for evidence that the requested
coverage increased.

Source: experiment `ledger.md`, `compact + qwen SYSTEM instruction` row;
summary in
search `../planning/adapters/adapter-measurements.md` for "Measurement results".

## Medium reasoning effort

**Tried.** The compact pack ran at medium rather than xhigh reasoning effort,
with the rest of the request configuration unchanged.

**Observed.** Recall fell to 0.245, 7 to 13 points below the two compact arms,
at precision 0.963. Median completion tokens fell from 12,535 to 6,973, and one
of 21 responses was empty.

**Takeaway.** The lower request cost came from doing less of the coverage task.
Medium effort is not an equivalent cheaper profile for this admitted
model-task pair.

Source: experiment `ledger.md`, `compact @ MEDIUM effort` row; summary in
search `../planning/adapters/adapter-measurements.md` for "Measurement results".

## Corpus-derived learnings pack (v3)

**Tried.** V3 assembled dismissed-finding rules, confirmed exemplars, and a
frequency-ranked checklist from reviewed corpus results. A follow-on v3e would
have retained exemplars and ranking without the negative rules; a calibrated
postfilter was also proposed.

**Observed.** These artifacts use ground truth, reviewer verdicts, or per-file
outcomes as adapter input. The corpus-independence ground rule therefore
reclassified v3 as DISQUALIFIED, discarded v3e before a run, and disqualified
the calibrated postfilter. V3 had already produced a screen score, but that
score is not an eligible adapter comparison and is not its verdict.

**Takeaway.** V3 was disqualified, not lost on measurement. Do not re-run it on
the same or a different corpus in an attempt to reverse a score: its provenance
makes the candidate ineligible before scoring.

Source: experiment `plan.md`, "Ground rules", and `ledger.md` ground-rule entry
dated 2026-09-03 23:45; repository statement:
[Adapter ground rule](../planning/adapters/adapter-artifact-contract.md#adapter-ground-rule). Should read when judging whether an adapter candidate is eligible.

## Negative rules distilled from dismissals

**Tried.** Five prohibition-style rules mined from reviewer dismissals were
included inside v3 to suppress known false-positive habits.

**Observed.** They suppressed reporting across families: the screen returned
27 findings versus 53 for compact, left 7 files with no findings, and dropped
CRP exact pairs from 15 to 3. Alias citation behavior improved, but recall
collapsed. The rules are also corpus-derived and thus independently
disqualified by the ground rule.

**Takeaway.** This lever is doubly closed. Its measured behavior is wrong for a
recall-limited model, and its provenance makes it ineligible regardless of
that behavior. Neither a prompt rewrite nor another corpus repairs the second
failure.

Source: experiment `log.md` heading "2026-09-03 20:03 -- v3 lost" and
`ledger.md` initial `v3` row; eligibility:
[Adapter ground rule](../planning/adapters/adapter-artifact-contract.md#adapter-ground-rule). Should read when judging whether an adapter candidate is eligible.

## Transcript-mined lookup packs

The transcript study found 18 residual exact pairs that tool-using agents found
and every compact arm missed. Eleven were addressable by another request-time
lookup, while three were already carried by the compact pack and simply went
unused. Two corpus-independent packs tested whether precomputing the additional
lookups would close that gap.

Source for both variants: experiment `ledger.md` heading "transcript-mined-pack"
and `log.md` entries from 2026-09-04 12:10 through 13:56; durable conclusion:
search `../planning/adapters/adapter-measurements.md` for "Outcome".

### V5: path contexts and topic owners

**Tried.** V5 added dual-context path-resolution rows and topic-owner sentence
pairs to the compact pack.

**Observed.** Its two screens scored recall 0.255 and 0.302 at precision 0.871
and 0.914. Both arms were below the compact arms on recall and precision.

**Takeaway.** The sentence-pair expansion repeated v4's dilution pattern.
Precomputing tool lookups did not make the model use them in a single call.

### V5p: path contexts alone

**Tried.** V5p removed topic owners and retained only the path contexts.

**Observed.** Its two arms scored recall 0.321 and 0.302 at precision 1.000 and
0.941, for mean recall 0.311 versus 0.344 for compact. Its target ADP family
scored 0 and 2 exact pairs versus compact's 2 and 1.

**Takeaway.** Paths alone were neutral, including on their target family. Once
the compact pack is present, evidence use rather than evidence presence is the
binding limitation for this lookup family.
