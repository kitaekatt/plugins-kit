# References Finding Categories

## Categories

### A. Renamed skill (1:1 replacement exists)

- **Detection signal.** WARNING `/example:old-name` (or ERROR `skill: "example:old-name"`); a current skill `/example:new-name` clearly covers the same responsibility (confirmable from upstream CHANGELOG, the new skill's description, or an explicit "renamed from" line).
- **Disposition.** FIX when the 1:1 mapping is known (decidable against the skill pool + a "renamed from" fact). IMPROVE otherwise -- offer the best-guess new name as a one-liner once for the whole audit ("I see refs to `/example:old-name`. Best guess `/example:new-name`. Apply?"). A name in a whole-document historical artifact follows category B sub-case 4 instead.
- **Default remediation.** Mechanical find/replace of the old name with the new name within the file. If the surrounding sentence describes old behavior, also update the prose so it matches the new skill.
- **Example.**
  ```
  - references using this prefix are not flagged as /skill-deps
  + references using this prefix are not flagged as /references-audit
  ```

### B. Retired/deleted skill (no replacement)

- **Detection signal.** WARNING `/example:old-name`; no current skill covers the responsibility. The reference is often the subject of a whole section or paragraph.
- **Disposition.** IMPROVE by default -- the delete-vs-rephrase sub-case (delete the section, demote to backtick, or add to `references-audit-allow-stale`) is a structural judgment that protects surrounding true content; the loss-free-deletion guard applies. FIX only in the purely-incidental sub-case (2 below): a broken clause whose removal loses nothing is falsified-content deletion.
- **Default remediation.** Four sub-cases, picked by structural context:
  1. Reference is the **subject of a whole section/paragraph** -> delete the section.
  2. Reference is an **incidental clause** (e.g. "similar to the old skill") -> delete the clause, keep the surrounding sentence.
  3. Reference is **historical context inside a doc that mixes live and stale names** (e.g. "previously known as ...") -> demote to backticked literal (`` `old-name` ``).
  4. **The whole document is a historical artifact** (rollout summary, design plan recording past intent, postmortem) where consistent backtick-demotion would either be noise or destroy the historical record -> add the legacy names to the file's `references-audit-allow-stale` YAML frontmatter and write an editor's note at the top explaining current state. Leave the slash refs in place. This preserves typography parity with the doc's other still-live references and keeps the audit honest: a *new* broken ref in the same doc still fires. In such a document this sub-case also applies to renamed and merged names (categories A and C).
- **Example.** dialog-domain referenced the deleted `dialog-experiments` skill; the whole "External Analysis Tools" section was removed. **Example (allow-stale).** A rollout summary describing 2026-Q1 work lists `/plan`, `/preflight`, `/swarm submit` in a single bullet. `/plan` was later merged into `/designer-plan-domain`; the others still resolve. Demoting just `/plan` would produce inconsistent typography; adding `plan, designer-plan` to the file's `references-audit-allow-stale` plus a one-line editor's note silences the audit without rewriting the historical record.

### C. Merged skill (subskill folded into parent)

- **Detection signal.** WARNING `/example:parent-sub`; a current skill `/example:parent` exists; release notes or SKILL.md document the merge.
- **Disposition.** FIX. A prose rewrite (`/example:parent-sub` -> `/example:parent sub`) and a dispatch-alias-table demote-to-backtick are both mechanical convention fixes decidable from the documented merge -- the table sub-case just applies a different remediation (backtick the literal instead of converting to the dispatch form). A name in a whole-document historical artifact follows category B sub-case 4 instead.
- **Default remediation.**
  - In prose: rewrite the slash form (e.g. `/example:parent-sub`) to the new dispatch form (`/example:parent sub`).
  - In dispatch alias tables / synonyms lists: keep the literal name in backticks (e.g. `` `parent-sub` ``), not as a slash reference. The skill code may still accept the legacy literal as a synonym; the reference shouldn't look like a callable skill.
- **Example.**
  ```
  - Via /playtest preflight (or the legacy /playtest-preflight) for standalone validation
  + Via /playtest preflight (or the legacy `playtest-preflight` argument) for standalone validation
  ```

### D. Scope-violating cross-reference (project <-> personal)

- **Detection signal.** WARNING `/example:ref-name`; the referenced skill **exists** but in the opposite scope (project skill referencing a personal skill, or a shipped plugin skill referencing a project-only skill). The scanner resolves refs against the project, user and plugin roots together, so it reports a cross-scope ref as missing only where the referenced skill's root is absent or not searched (for example a personal skill missing from the scanning machine's --user-dir). A clean scan on the author's machine does not prove there are no cross-scope refs.
- **Disposition.** IMPROVE by default -- deleting a cross-scope reference may drop true comparison content, so the removal is a structural judgment (loss-free guard). FIX only when the cross-reference is an incidental, purely-misleading "vs ..." mention whose removal loses nothing.
- **Default remediation.**
  - **Project / plugin -> personal:** delete the cross-reference. A shipped skill cannot assume the reader has the personal skill installed.
  - **Personal -> project:** usually fine; only flag if the personal skill is meant to be portable.
- **Example.** project-scoped `claude-feedback` SKILL.md had a "Key Differences vs /example:retro" section; `/example:retro` is a personal skill, so the section was deleted entirely.

### E. Compound-adjective false positive

- **Detection signal.** WARNING `/example:word-foo`; the literal text contains `X-/Y-thing` (compound adjective with embedded slash) or other prose where a slash appears as punctuation, not as a skill reference.
- **Disposition.** FIX (a false positive; rewording loses nothing).
- **Default remediation.** Reword the prose to eliminate the slash. Preserve technical meaning -- the rewrite is "express the same idea differently", not "escape the scanner".
- **Example.**
  ```
  - 'Slack file downloads are bot-/user-token-gated.'
  + 'Slack file downloads are gated by bot or user token scopes.'
  ```

### F. Non-skill CLI flag false positive

- **Detection signal.** WARNING `/example:flag-name`; surrounding text is a shell or CLI invocation (binary name + flags). Common with MSBuild, `devenv`, `cl.exe`, the linker, and other Windows-native tools.
- **Disposition.** FIX (a false positive; fencing loses nothing).
- **Default remediation.** Wrap the whole command in a fenced code block (```` ``` ````), or backtick a single slash-token inline (`` `/flag` ``). The scanner masks both fenced regions and inline code spans, so refs inside them produce no findings.
- **Example.**
  ```
  - Run: devenv /debugexe "...exe" /minidump "...dmp"
  + Run:
  +
  + ```
  + devenv /debugexe "...exe" /minidump "...dmp"
  + ```
  ```

### G. XML / template placeholder false positive

- **Detection signal.** WARNING `/example:tag-name`; surrounding text contains XML or HTML closing tags (such as `</example:foo>`) or template placeholders inside angle brackets.
- **Disposition.** FIX (a false positive; fencing loses nothing).
- **Default remediation.** Same as F -- wrap the XML or template example in a fenced code block. Same scanner masking applies.

### H. Harness transcript false positive

- **Detection signal.** Many WARNINGs in the same file or directory; references match Claude-harness vocabulary (`/example:command-args`, `/example:system-reminder`, `/example:task-id`, `/example:tool-use-id`, `/example:command-name`, `/example:command-message`, etc.).
- **Disposition.** IMPROVE -- a batch config decision. Recommend the `--ignore-dir` wrapper flag ONCE for the whole batch as a one-liner; it edits the invocation wrapper (out of the scanned files), so the user confirms the mechanism and location.
- **Default remediation.** Add the directory to the scanner's `--ignore-dir` flag in the project's invocation wrapper. If the transcripts are project-specific, also commit the wrapper invocation (or document the recommended flags in the host project's CLAUDE.md).
- **Example.** Adding `--ignore-dir 'ClaudeFeedback'` removes ~30 spurious warnings from a session-log archive in one config entry, with no per-file edits.

### I. Illustrative example in a design doc

- **Detection signal.** WARNING `/example:foo` **or** ERROR `skill: "example:foo"`; the surrounding sentence is describing skill-reference syntax in the abstract -- the doc is *about* references, not *making* one.
- **Disposition.** FIX when the surrounding sentence is clearly meta-descriptive ("a `/example:skill-name` reference looks like...") -- your verified reading of the prose discharges the hedge. IMPROVE when the reference sits inside a live procedure or playbook (it could be a real, currently-broken instruction rather than an example).
- **Default remediation.** Add the `example:` prefix to the slash-form, and likewise to any `skill: "..."` hard-dep literal. Both are documented escape prefixes that the scanner ignores.
- **Example.**
  ```
  - soft references (/name in documentation text that mislead)
  + soft references (/example:name in documentation text that mislead)
  ```

### J. Forward-looking / proposed skill

- **Detection signal.** WARNING `/example:foo`; no current skill named `foo`; surrounding prose frames it as "planned", "future", "we should build", "today: <legacy approach>".
- **Disposition.** FIX when the prose explicitly cues "planned" / "future" / "proposed". IMPROVE if it's ambiguous (could be a real ref to a deleted skill rather than an aspirational plan).
- **Default remediation.** Add the `proposed:` prefix to the slash-form (a documented escape prefix). Optionally append a one-line "(planned, not built)" note if the context isn't already explicit.

### K. Unclassified / special case

- **Detection signal.** None of A-J fit cleanly after a deliberate attempt.
- **Disposition.** SPECIAL.
- **Default remediation.** Surface the finding to the user with: the report line, what you tried to match, why none of A-J fit. The user decides the strategy.

## When this taxonomy needs to grow

A new category is added to this document in a follow-up.

If a finding lands in category K (unclassified) and the user's chosen strategy generalizes, propose a new category. Criteria for adding:

- The detection signal is recognizable from the scanner's report line plus the text immediately around the cited line.
- The remediation can be expressed as a default that applies to the majority of instances in the new category.
- The category is **mutually exclusive** with A-J. If a finding can fit two existing categories, refine the detection signal of one of them rather than adding a new one.

The taxonomy is closed-world only for the scanner's detection capabilities. As the scanner gains the ability to detect new kinds of staleness (e.g. broken file paths, dead URLs, orphaned references in `Skill: { name: ... }` blocks the regex does not match), new categories will be added here.
