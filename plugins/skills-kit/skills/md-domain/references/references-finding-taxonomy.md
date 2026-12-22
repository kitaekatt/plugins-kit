# Finding Taxonomy and Remediation

Load this when you are interpreting a references-audit report and deciding how to fix each finding. The scanner's job is detection; the classification and remediation here is inference work -- that's why it lives in a skill, not in the script.

## YAML-transcription note

When authoring an audit-skill and transcribing category descriptions, detection signals, remediations, or examples from [references-finding-categories.md](references-finding-categories.md) (Must read when transcribing its categories) into the skill's YAML body (notably the `taxonomy:` list), any string containing backticks, asterisks, or square brackets must be double-quoted in YAML. A plain (unquoted) scalar that starts with a backtick fails to parse with `found character '\`' that cannot start any token`; one that only contains a backtick parses. For short text with internal backticks, use double-quoted strings and escape any internal `"` as `\"`. For longer remediation text spanning multiple sentences, prefer the YAML folded block scalar `>-` (which strips newlines) or literal block scalar `|-` (which preserves them). Example: the category A detection signal `WARNING '/example:old-name'` becomes `detection_signal: "WARNING '/example:old-name'"` in YAML, while a multi-sentence remediation becomes:

```yaml
default_remediation: >-
  Mechanical find/replace of the old name with the new name within
  the file. If the surrounding sentence describes old behavior, also
  update the prose so it matches the new skill.
```

## The disposition model (ratified four-disposition contract)

Every finding gets a taxonomy category (A-K) AND one of four dispositions. This is the ratified four-disposition contract. The authoritative spec is the four-disposition contract in [`audit-framework.md`](audit-framework.md); this doc applies it to references-audit findings.

```
report -> classify each finding -> disposition -> dispatch
                                        |
              +----------+----------+----------+----------+
              v          v          v          v          v
            FIX      SERIOUS     IMPROVE     SILENT     SPECIAL
       (auto-apply) (top of    (count +    (not       (K escape
                     report)   one-liners, surfaced)   hatch)
                                opt-in)
```

- **FIX** -- auto-applied; lands in a reviewable CL. Anything decidable by VERIFIED FACTS (does the ref resolve against the scanner's skill pool?) plus DOCUMENTED PROJECT CONVENTIONS (the `example:` / `proposed:` escape prefixes, code-fence masking, ASCII-only). The bar: would a reasonable owner accept this diff in CL review without discussion? "Very likely improving" clears it.
- **SERIOUS** -- surfaced at the TOP of the report, summarized, NEVER auto-fixed, never buried. A hard-dependency invocation to a genuinely-gone skill with no replacement and no mechanical escape: a live runtime-crash path with no surviving mechanism. The real finding is the unguarded invocation, not the doc drift.
- **IMPROVE** -- count + one-line pitches, discussion opt-in. Structural or judgment calls where no fact and no convention decides the fix.
- **SILENT** -- not surfaced at all, no hedging. Accepted structural patterns (an intentional personal-override shadow), do-nothing conclusions, findings the scanner already silenced via `references-audit-allow-stale`.
- **SPECIAL** -- category K only, the escape hatch.

Classifier prod (read this FIRST -- it overrides default caution): You are biased toward conservatism; the user's time and attention are the scarce resources; source control and CL review are the safety net. If the edit very likely improves the doc, apply it.

For each finding produced by the scanner (markdown or JSON output):

1. **Classify** into exactly one category A-J below. If none fit, classify as **K (unclassified)**.
2. **Assign a disposition** instance-level against the predicates above (the per-category default below is a starting point only).
3. **Dispatch**: FIX applies by definition (no decision); IMPROVE + SPECIAL go into ONE foreground Q&A round; SERIOUS is surfaced summarized at the top; SILENT is omitted. Do not block FIX on the IMPROVE conversation.
4. After remediation returns, re-run the audit. Iterate only on newly-surfaced findings.

Ambiguity rulings: (1) Your own verified reading (the ref does / does not resolve; the prose is / is not meta-descriptive) DISCHARGES any "confirm with author" hedge -- a decided FIX must not leak back into IMPROVE. (2) A false-positive/detection artifact that is ALSO a genuine convention fix (a real broken ref, not just scanner noise) is FIX, not SILENT. (3) A mechanical fix never waits on a larger structural relocation -- FIX the mechanical part now; the relocation stays a separate IMPROVE.

## Scanner-rule dispositions (default per rule, before taxonomy refines)

references-audit is a corpus-wide scanner with four rules. The taxonomy A-K below refines a `soft-ref` / `hard-dep` finding's disposition once the *why* is known; but each rule also has a sensible default, derived from the master razor:

| Rule | Severity | Default disposition | Rationale |
|---|---|---|---|
| `hard-dep` | FAIL (ERROR) | **FIX** if a mechanical re-point/prefix resolves it (known rename, `example:`/`proposed:` escape); **SERIOUS** if the invoked skill is genuinely gone with no replacement and no escape | A `skill: "..."` invocation is executable. When a mechanical fix decides it, that fix is FIX; when nothing resolves it, it is a live runtime-crash path with NO surviving mechanism -- the ratified SERIOUS predicate (a protective/functional mechanism that is fictional), surfaced at the top, never buried, never auto-fixed. |
| `soft-ref` | INFO (WARNING) | **FIX**, refined per taxonomy | A prose `/skill` ref is decidable against the verified skill pool + the documented escape-prefix / code-fence conventions; most categories (A known, C, E, F, G, I, J) are mechanical. Retired (B non-incidental), scope (D), and harness (H) refine to IMPROVE. |
| `name-mismatch` | INFO (WARNING) | **FIX** (align frontmatter `name:` and directory), else **IMPROVE** | A rename leftover is a consistency fix against the verified directory name -- decidable. But renaming changes the skill's resolvable identity: verify which side inbound refs actually use (loss-free guard) first; if inbound refs disagree on the canonical name, renaming would break real refs, so IMPROVE. |
| `shadowed` | INFO | **IMPROVE**, **SILENT** when intentional | The scanner cannot infer intent, and a precedence relationship is never auto-edited. An accidental shadow is worth one opt-in one-liner ("user skill X shadows project skill X -- intended?"); a confirmed intentional personal override is an accepted structural pattern -- SILENT. |

---

Categories A-K (detection signal, disposition, default remediation, examples): [references-finding-categories.md](references-finding-categories.md). Must read when classifying a scanner finding into a category.

---

The per-file FIX payload template and how to build it: [references-remediate-brief.md](references-remediate-brief.md). Must read when the FIX bucket is non-empty and you build remediation payloads.

---

## Foreground Q&A pattern (IMPROVE + SPECIAL)

Every IMPROVE and SPECIAL finding goes on the audit's review page (audit-lane-review-page.md, "Step 3 -- Render the review page") as an `Improvement` row; SILENT findings are omitted. Each row carries:

- The scanner's report line (file + line + ref) as `file`, `line` and `msg`.
- The category letter and rationale in `msg`.
- The inferred options (e.g. "delete section / rewrite clause / demote to backtick" for category B) and the exact change for the one you recommend, in `fix`.
- Your recommendation as `default`.

The user answers in one pass: "do the defaults", or decisions pasted from the page. Anti-pattern: per-finding round-trips. Anti-pattern: asking the user to gate the FIX bucket on the IMPROVE decisions -- the two are independent.
