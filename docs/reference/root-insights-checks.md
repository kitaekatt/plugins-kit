# Root CLAUDE.md insights: tests and checks

```yaml
insights:
  - id: suite_green_is_host_dependent
    keywords: [full suite green, pre-existing failure, is this my regression, baseline, arm64, apple silicon, amd64, detect_arch, platform.machine, host arch, faked current_os, monkeypatch, worktree baseline, test isolation, passes on my machine]
    summary: "\"The full suite is green\" is a per-HOST claim, not a repo fact. Establish a baseline at the merge-base on YOUR machine before treating any failure as your regression -- and when mocking the platform, mock the ARCH too, not just the OS."
    detail: |
      Rules: a test that fakes one platform axis fakes every axis the code reads;
      baseline at the merge-base on your machine before calling a failure yours.
      Worked case (arm64 detect_arch) and the diagnosis steps:
      docs/reference/testing.md, "A green suite is a per-host claim".
    origin: "2026-09-01 -- a session investigating seven standing failures found five were an arm64 artifact and one a POSIX-vs-Windows path artifact; only one (awesome-kit missing an openai declaration) was a real gap. The root CLAUDE.md had asserted the suite was green, which is why a worktree baseline had to be built by hand to trust anything."
    added: "2026-09-01"
  - id: a_check_must_be_shown_to_fail
    keywords: [test passes with the fix reverted, tautological test, vacuous test, revert-check, does this test anything, green for the wrong reason, prove the test fails, counterfactual, which test would fail, runtime assertion not enough, derive_short]
    summary: A test written alongside a fix can assert something that was already true. Revert the fix and watch the named test go RED before believing it -- a green run is not evidence the test exercises the fix.
    detail: |
      Three vacuous tests shipped in one task before the pattern was named
      (bootstrap-display-rule5, 2026-09-08): two called `_append_detail` directly with
      hand-written strings, asserting only that it honours an explicit `display=` label
      (pinned elsewhere, and silent about the production call sites the fix changed);
      one precedence test used a fixture identifier the claim glob `**/*.md` never
      matches, so the claim it was meant to outrank was never made.
      The live demonstration is the part that generalizes: reverting a production
      display site to a bare append left the RUNTIME test green, because `derive_short`
      cut the log line at a separator that happened to sit before the path. The rendered
      text was clean for a reason unrelated to the fix; only the AST guard over the
      source went red. So a passing runtime assertion is not evidence about the source.
      The counterfactual is the only reliable signal, and it is cheap. This is also why
      the task-level communication protocol asks which test would FAIL if the fix were
      reverted -- naming it forces the check to be run rather than assumed.
      Worked examples and the second shape: docs/reference/vacuous-checks.md.
    origin: "2026-09-08 -- bootstrap-display-rule5 shipped three tests that passed with their fix reverted; the third was caught only when a reviewer asked what the fixture actually claimed."
    added: "2026-09-08"
  - id: guard_cannot_see_its_own_subject
    keywords: [drift guard, byte-identity check, generated artifact, compare A to B, both move together, regenerate and it stays green, guard stops guarding, assert the property, detector on the rendered bytes, consistency check, test_skill_drift, banner]
    summary: A guard comparing a generated artifact to its generator is green whenever the two agree, so it cannot protect any property that regeneration would remove from BOTH sides. Assert such a property directly against the real detector.
    detail: |
      `tests/bootstrap/code_review/test_skill_drift.py` asserts that every rendered
      code-review file (each path in `targets()`) is byte-identical to what
      `gen_code_review_skills.py` renders. That stops the two kits drifting and stops a hand-edit. It does NOT
      protect the machine-emitted banner: dropping `BANNER` from the template and
      regenerating leaves both sides matching and the check green, while the property
      that made those files safe to exclude from review is gone.
      The remedy is to assert the PROPERTY against the real detectors rather than the
      artifact against its source -- `detect_machine_emitted` on every rendered path,
      and `detect_signature_bytes` on the rendered BYTES, because the pre-commit guard
      reads blobs as bytes and a banner only the text detector finds would exempt a path
      with nothing to exempt.
      The general test, applicable to any A-vs-B check: ask what happens when A and B
      move together. If the answer is "it stays green", it is a consistency check and
      something else must carry the property. Companion to a_check_must_be_shown_to_fail;
      both shapes: docs/reference/vacuous-checks.md.
    origin: "2026-09-08 -- found while shipping the generated-skills machine-emitted exclusion in bootstrap-display-rule5; the drift guard would have gone on passing with the banner removed."
    added: "2026-09-08"
  - id: pin_the_producer_not_the_spelling
    keywords: [hardcoded literal, pinned spelling, brittle test, expected string, anchored allowlist, anchor text, migration reds tests, re-typed constant, second source of truth, constants-only assertion, test_skill_drift, launcher string, form changes, distinctive stable anchor]
    summary: A check that asserts a hardcoded spelling of the thing it guards must be edited by every change to that spelling. Assert against the generator or constant that PRODUCES the spelling, and re-type only the property a constants-only assertion cannot protect.
    detail: |
      Inverse of a_check_must_be_shown_to_fail: that insight is a check that cannot
      fail, this one is a check that fails for a reason that is not a defect.
      Operative rule: derive what is incidental from the producer; re-type only the
      property the producer cannot vouch for; choose an allowlist anchor for being
      DISTINCTIVE and STABLE, not merely present.
      Worked example: docs/reference/vacuous-checks-shape-4-pinned-spelling.md.
    origin: "2026-10-01 -- the plugin-root variable migration; four tests went red on spelling alone."
    added: "2026-10-01"
  - id: widening_a_validator_without_its_consumer
    keywords: [widen validator, applies_to, standards_resolve, coverage-detect.js, silent no-op, loud error became silent, stale excuse, named deviation, delete the caveat, consumer ignores input, accepted but ignored, audit_skill, hand join]
    summary: Widening what a validator admits without widening what its consumer honours turns a loud error into a silent no-op, and deleting the "stale excuse" paragraph removes the only warning. Check every consumer of the validated value, and every sentence the excuse bounded, in the same change.
    detail: |
      Operative: on widening an accepted-values list, open each consumer and confirm it
      acts on the new input; before deleting a deviation note, grep the promises it
      qualified. Run the md-domain audit AND a hand join across sites -- each caught
      what the other missed. Worked case and the three-site anchors:
      docs/reference/vacuous-checks-shapes-5-10.md, "Shape 9".
    origin: "2026-10-02 -- skills-kit 0.86.0 (ebefd8b5) widened applies_to to admit code_directory; coverage-detect.js ignores the resolved standards map, so authored criteria validated and were silently dropped."
    added: "2026-10-02"
  - id: a_survey_is_an_artifact_not_evidence
    keywords: [survey, enumeration, earlier agent pass, brief, established premise, derived artifact treated as source, re-derive before briefing, measuring instrument, offender list, leave as prose, universal claim, sync_to_data, plugin-root-variable-sites, premise marking, report contradictions]
    summary: An enumeration produced by an earlier agent pass is a map, not a measurement. Re-derive a claim before a brief rests on it, and prefer a measuring instrument -- a guard run over the real files -- to an enumeration, because the guard's offender list cannot be stale.
    detail: |
      Worked case (2026-10-01): a read-only survey listed about 110 `${CLAUDE_PLUGIN_ROOT}`
      sites and classified them; its claims then went into implementation briefs as
      "established", and two were wrong. (1) A "leave these as prose" list disagreed
      with the files: two lines carried genuinely runnable commands, and the migration
      unit migrated them and reported the contradiction instead of complying --
      complying would have shipped two broken sites. (2) The universal claim "no
      plugin syncs `scripts/` into its data dir" is false: plugins/claude-ui-kit/bootstrap.json
      declares `sync_to_data` with src `scripts`. It reached a draft of the root insight
      claude_plugin_root_not_in_bash and docs/reference/plugin-root-variable-sites.md
      before an md-domain review lane caught it.
      Both errors share one cause: a derived artifact treated as a source. The survey
      was careful and useful; the defect was in its consumption. A universal claim
      ("no plugin ...") is checked by one grep over the real files, so run it.
      Second-order: both errors were caught DOWNSTREAM by units told to verify premises
      and report contradictions. That premise-marking discipline is why neither shipped,
      so keep marking premises "established" only when the briefing agent itself
      measured them.
    origin: "2026-10-01 -- plugin-root variable migration; a survey's classification and one universal claim were briefed as established and were wrong."
    added: "2026-10-01"
```
