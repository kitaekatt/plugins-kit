# Audit lane: Steps 3 and 4 (review page and Q&A gate)

### Step 3 -- Render the review page

Every audit with findings renders them on ONE review page built from a fixed
template, so the page always looks the same and every finding carries a
recommended decision. Do not print the findings in chat; the chat gets only
the summary below and the page's link. With zero findings there is no page:
report the verdicts in chat.

1. **Write the review data** to
   `<project>/.local-data/plugins-kit/skills-kit/md-audit-review/<audit_id>/review.json`
   (project-ephemeral data; `<audit_id>` is the project name plus the date,
   for example `ozy-2026-12-17`):

   ```json
   {"audit_id": "...", "title": "...", "headline": "<N> of <M> files fail the markdown audit",
    "lede": "<what was audited, when; that nothing has been changed>",
    "files": {"<path>": {"lane": "CLAUDE.md|Skill|Project doc|References", "verdict": "<verdict>", "lines": 0, "tokens": 0}},
    "rows": [{"id": "1", "lane": "...", "file": "<path>", "line": 12, "kind": "Serious|Content fix|Size relocation|Improvement",
              "crit": "<criterion id>", "msg": "<the finding>", "fix": "<the exact proposed change>",
              "dest": ["<new or changed file>"], "target": {"lines": 160, "tokens": 2400}, "short": false,
              "default": "<decision>", "why": "<one-line reason for the default>"}]}
   ```

   Kinds: SERIOUS -> `Serious`; FIX -> `Size relocation` for a size
   relocation, else `Content fix`; IMPROVE and SPECIAL -> `Improvement`.
   SILENT findings are not rows. `short` is true only for a size relocation
   that cannot reach its target (a shortfall). `fix` holds the exact
   before/after text or relocation plan, never a summary of it: the page shows
   it without expanding anything. `why` is one line saying why the `default`
   is the right decision; the page shows it on the row. It is required on a
   Serious row and optional on the others.

2. **Give every row a `default`**, the decision you recommend:

   | Kind | Allowed decisions | Default |
   |---|---|---|
   | Serious | apply / handled / discuss | the decision you recommend, with its `why`: form an opinion; the user disagrees by changing the row |
   | Content fix | apply / skip / discuss | `apply` |
   | Size relocation | apply / propose / skip / discuss | `apply`; `skip` when `short` |
   | Improvement | apply / skip / discuss | the taxonomy's `default_remediation` read against the file content |

   In review mode, or when `fixMode` is `propose`, nothing is auto-applied
   whatever the default says; the defaults are what the user accepts with
   "do the defaults".

3. **Build the page** with
   `"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/review_page.py" build --data <review.json> --out <that directory>`.
   It refuses data where a row has no valid default, or a Serious row has no
   one-line `why` (exit 1, the row named):
   fix the data and run it again, never hand-edit the page.

4. **Show it.** When the session has a tool that creates an artifact from a
   file, create one from the built `index.html` and give its link. Otherwise
   give the absolute path of `index.html`.

5. **Chat summary**, after the link, in this order, no hedging: SERIOUS count
   with a one-line summary each and its recommended decision (never buried); FIX count PENDING (counted
   apart: `<S> not executable (shortfall)`; in review mode or `fixMode` =
   `propose`, `<N> proposed`); IMPROVE count. Omit a zero count. End with the
   question: "Do the defaults, or paste your decisions from the page?"

The per-file criteria rows (`[PASS|FAIL|INFO|JUDGMENT] <criterion>`) and the
compliance verdict (`<P> PASS / <F> FAIL / <I> INFO / <J> JUDGMENT-REQUIRED`,
`Verdict: COMPLIANT | NON-COMPLIANT | DIFF-CLEAN | NOT-AUDITED`) still decide
each file's verdict; the verdict goes in the page's `files` map.

### Step 4 -- Q&A GATE

The review page is the question. Ask nothing else per finding.

- **If `non_interactive` is FALSE (the default):** wait for the user's answer
  to the Step 3 question. "Do the defaults" (or an equivalent yes) takes every
  row's `default`. Pasted decisions from the page's "Copy decisions for
  Claude" button change only the rows they list; their notes are
  instructions for those rows. Either way, get the final decision per row with
  `"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/review_page.py" resolve --data <review.json> [--decisions -]` and
  act on that output, not on a reading of the page. A row decided `discuss`
  is discussed before Step 5 touches it; `handled` and `skip` leave it
  alone; `propose` puts it in the Step 6 summary as a proposal.
  **In review mode**, an applied decision covers only this change. Review-mode
  declines write NOTHING to the `md-audit-declined:` ledger -- that ledger is
  IMPROVE-scoped and per-file-permanent, whereas a review decline usually means
  "not in this change", and once the change lands the finding is in the next
  pre-image and stops being attributable anyway. Offer an explicit "never flag
  this again for this file" only if the user asks, and only then write the
  ledger. **Outside review mode**, an Improvement decided `skip` is recorded in
  the target's `md-audit-declined:` frontmatter so a re-audit does not re-pitch
  it.
  The page's size-relocation choices (apply all / skip all / propose only)
  replace the separate scale question: a shortfall is never applied under any
  choice, and choosing `propose` for every relocation runs Step 5 with
  `fixMode` = `propose` for them.
- **If `non_interactive` is TRUE:** still build the page, then take every
  row's default without asking (not when `fixMode` is `propose`), except a
  Serious row: with no user answer it is surfaced with its recommended
  decision and left open, never applied. List in the final summary every
  decision taken, so the user can see and reverse it. FIX findings need no user
  decision: each takes its row's default (`apply`), except a shortfall, which is
  never applied and stays open; SILENT findings are never surfaced. FAIL findings are still
  gated by the verdict; non-interactive changes only how the *decisions* are
  obtained, never the audit contract.

For the skill lane's wrong-skill-type category, this is where `classify.py` runs
to confirm the suggestion before any type change.
