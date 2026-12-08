# Root CLAUDE.md insights

The full insight records of the root CLAUDE.md. CLAUDE.md lists each insight's id
and summary under `## Insights`, so the reminder stays loaded in every session;
this file holds the keywords, detail, gotchas, origin and dates. When you add or
change an insight, update its record here and its index line there.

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
  - id: bootstrap_json_for_deps
    keywords: [bootstrap.json, plugin dependencies, venv, pyyaml, uv, no manual install, dependency manifest]
    summary: Plugin Python dependencies are declared in bootstrap.json + pyproject.toml and installed by the bootstrap engine using uv. Do not create a venv or install packages by hand.
    detail: |
      Venv lives at ~/.claude/plugins/data/<marketplace>/<plugin>/.venv/. Rules: the
      pyproject.toml + check_imports and no-manual-install conventions below.
    origin: User directive 2026-04-28 during YAML contract refactor; existing pattern in unreal-kit/bootstrap.json + p4-kit/bootstrap.json.
    added: "2026-04-28"
  - id: never_run_bootstrap_hook_directly
    keywords: [bootstrap hook, sessionstart, force update, plugin refresh, install update, session-bootstrap.sh, run hook directly, force a pass, anti-pattern, superseded]
    summary: "Do NOT hand-invoke session-bootstrap.sh or bootstrap_engine.py to force a pass on a WEDGED or under-diagnosis machine. Reset the cooldown and let the next real session run it. Post-update convergence on a HEALTHY machine (the bootstrap skill's `manual_convergence` fact: `bootstrap run`, which runs the SessionStart engine pass exempt from both skip gates) is the one sanctioned manual run."
    detail: |
      The former guidance told you to invoke plugins/bootstrap/hooks/sessionstart/session-bootstrap.sh
      directly to force a refresh. Treat that as retracted.
      See "Anti-pattern: repairing a wedged machine by hand".
    origin: "User directive 2026-07-27, superseding the 2026-04-28 directive. The original guidance was followed during a 'not cached' investigation and destroyed the failing state before it could be diagnosed."
    added: "2026-07-27"
  - id: bootstrap_cooldown_reset
    keywords: [cooldown, bootstrap not running, force bootstrap, plugin update not applying, last_run_epoch, bootstrap-reset-cooldown, silent skip, no bootstrap log]
    summary: Bootstrap throttles itself per-project via a cooldown file; clear it with bootstrap-reset-cooldown.sh when bootstrap appears to be ignoring you.
    detail: |
      Symptoms: a published update doesn't take effect, a bootstrap.json change isn't applied,
      or a plugin's bootstrap.log is stale. Reset with
      `bash plugins/bootstrap/scripts/bootstrap-reset-cooldown.sh` (`--all`, `--status`).
      The cooldown is the only run throttle and the right tool 99% of the time. Commands and
      guardrails: the "Bootstrap" section above; mechanics: the /bootstrap skill.
    origin: User directive 2026-05-05 -- documentation gap surfaced when a unreal-kit publish appeared not to apply.
    added: "2026-05-05"
  - id: cooldown_registry_invalidation
    keywords: [cooldown bypass, installed_plugins.json, known_marketplaces.json, stale shared_libs, version bump not applied, mtime, -nt, registry change, single-pass convergence, fewer reloads, reload-plugins vs restart, when to reload, when to restart, hooks need restart myth, SessionStart re-fire, script content live, registration reload, session-id guard, last_session_id, claude --resume, resume skips bootstrap, two skip gates, Layer 1, Layer 2]
    summary: BOTH session-bootstrap.sh skip gates -- the Layer-1 session-id guard AND the Layer-2 per-project cooldown -- auto-bypass when installed_plugins.json/known_marketplaces.json is newer than their stamp, so a plugin update re-arms a real pass on the next session (fresh OR `claude --resume`, which reuses the session_id) without a manual reset. Layered-bootstrap.json edits still need a manual reset.
    detail: |
      Both gates bypass when installed_plugins.json/known_marketplaces.json is newer (mtime)
      than their stamp; a skip never refreshes the stamp, so the bypass stays armed until a
      pass actually re-provisions. Manual bootstrap-reset-cooldown (clears BOTH gates) is
      needed only for a LAYERED bootstrap.json edit, which touches no registry file.
      See "Reload vs restart" in Development Workflow for the reload/restart rule.
      Full mechanics, the convergence sweep, the reload-nag (_reload_advice), and the
      probe method:
      plugins/bootstrap/skills/bootstrap/references/plugin-reload-lifecycle.md and the
      /bootstrap skill's update_lifecycle fact. Companion to bootstrap_cooldown_reset.
    origin: "Feedback report 2026-05-31 -- openrouter-kit 0.1.5 -> 0.2.0 publish left a consumer's _shared_libs stale because the cooldown blocked the resync across restarts. Implemented Part 1 (registry-change bypass) + Part 2 (convergence sweep)."
    added: "2026-05-31"
  - id: single_session_update_protocol
    keywords: [harvest, single-session update, engine_ran_version, harvest_launched_version, two restarts, bootstrap-display.sh, UserPromptSubmit, installPath, claude --resume, advise restart, provisioning done, update converged, anomaly, harvest no-op, script invocation, stamps.py]
    summary: Bootstrap converges its OWN version updates in ONE session via the "harvest" -- the UserPromptSubmit hook launches the already-fetched engine version in-session instead of waiting for a second restart. Provisioning is done when the engine_ran_version stamp == the installed version; a restart is then needed only to load updated plugin CODE, not for provisioning.
    detail: |
      Advising the user: provisioning is complete the moment engine_ran_version == installed
      (harvest OR restart); the SessionStart "restart to load it" nag is moot once caught up --
      a restart then only reloads plugin CODE. Anomaly (surface, don't claim success):
      engine_ran_version staying BEHIND installed after a restart + a prompt means the new
      engine isn't running (check bootstrap.log + harvest_launched_version); installed never
      advancing means the fetch didn't happen. INHERENT caveat: a bootstrap-mechanism fix
      can't use that mechanism to adopt itself -- that one transition needs a manual
      bootstrap-reset-cooldown + an extra restart. Full operational guide (mechanism, state
      files, healthy flow, anomaly checklist):
      plugins/bootstrap/skills/bootstrap/references/plugin-reload-lifecycle.md and the
      /bootstrap skill's update_lifecycle fact.
    origin: "Built + hardened 2026-06-27: single-session protocol added (0.22.0), then live testing on this machine exposed two real bugs only live/script testing could catch -- the --resume session-guard skip (fixed 0.24.0) and the harvest's script-path import failure that meant it had NEVER fired in production (fixed 0.25.0). Verified end-to-end converging 0.26.0 hands-off."
    added: "2026-06-27"
  - id: registry_v2_empty
    keywords: [installed_plugins.json, empty registry, registry v2, "plugins {}", fresh machine, deleted plugins dir, provisions nothing, rescue, sessionstart missed, sessionstart-rescue, cache fallback, discover_cache_plugins, enabledPlugins, empty inventory, dev-tree synthesize, harvest blind, new machine test]
    summary: Claude Code registry v2 keeps installed_plugins.json PERMANENTLY EMPTY ({"version":2,"plugins":{}}) for marketplace installs -- enablement lives in settings enabledPlugins, code in the cache layout. Everything that read the registry needed a cache-scan fallback (bootstrap 0.47.0) and a SessionStart that races the fresh-machine plugin sync is caught by the UserPromptSubmit rescue (0.46.0).
    detail: |
      Engine-side fixes (rescue 0.46.0, cache-scan fallback 0.47.0) are owned by the bootstrap
      skill references (engine-internals.md, plugin-reload-lifecycle.md) -- consult those for
      mechanics. The REPO-specific residue to remember here:
      - dev-tree.py must SYNTHESIZE entries for repo plugins the registry doesn't record,
        or dev-tree mode loads nothing on a v2 machine (claudx's own synthetic registry
        does the same job for the same reason). It rewrites install paths and versions
        in the installed-plugin registry; it does not generate repository artifacts.
      - awesome-kit's generate.py needed the same cache fallback (awesome-kit 0.10.0,
        merge_cache_fallback) or the poster renders empty.
      - Claude Code still WRITES enabledPlugins to the live ~/.claude/settings.json on
        `claude plugin install` -- check `git diff` before assuming settings.json's committed
        state matches the live file.
    origin: "Live fresh-machine testing 2026-07-16 (this machine, wiped ~/.claude/plugins repeatedly); fixed in bootstrap 0.46.0 (rescue) + 0.47.0 (cache fallback) + dev-tree.py synthesis."
    added: "2026-07-16"
  - id: host_python_via_plugin_venv
    keywords: [host-side python, plugin venv, uv run python, ModuleNotFoundError, foreign cwd, project root, pyyaml, skill examples]
    summary: SKILL.md examples that invoke host-side Python never use `uv run python`, which resolves the venv from the cwd. The default form launches the script under `"${BOOTSTRAP_PYTHON:?...}"` and lets it re-exec into its plugin venv; for a script without a re-exec guard, name the plugin-venv interpreter under `${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}`, never the bare `~/.claude/plugins/data` path.
    detail: |
      Explicit plugin-venv interpreter, for a script without a re-exec guard
      (version-independent, resolves from any cwd). The base is
      "${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}" (bash/zsh
      syntax; expand it first in PowerShell or cmd), because the variable is
      set only in a claudx session, where the production venv under
      ~/.claude/plugins/data holds the installed release, not the working copy:
        Windows:     <base>/<marketplace>/<plugin>/.venv/Scripts/python.exe
        macOS/Linux: <base>/<marketplace>/<plugin>/.venv/bin/python
      Variable forms: "Python interpreter variables" above. Re-exec rule:
      plugins/bootstrap/skills/bootstrap/references/python-interpreter.md.
    origin: "Surfaced 2026-05-05 in unreal-kit fix-up-redirectors -- broke Phase 2 with ModuleNotFoundError: yaml. Fixed in 0.9.4."
    added: "2026-05-05"
  - id: manifest_changes_need_version_bump
    keywords: [bootstrap.json, manifest change, version bump, cache key, silent divergence, download recipe, dead config, install path, installPath]
    summary: Edits to bootstrap.json (or any per-plugin manifest) need a version bump to reach consumers, same rule as code changes -- the engine reads each plugin's bootstrap.json from its cached installPath.
    detail: |
      The bootstrap engine's per-plugin loop reads `bootstrap.json` from the plugin's
      `installPath` recorded in `~/.claude/plugins/installed_plugins.json`. That installPath
      is the cache directory (`~/.claude/plugins/cache/<mkt>/<plugin>/<version>/`), keyed on
      version. Adding a new tool, a `download:` block, a new venv import, etc. to bootstrap.json
      without bumping the plugin version means consumers still see the OLD bootstrap.json
      from their cache. The added manifest content is structurally invisible until a version
      bump triggers a cache refresh. Same "burned version" failure mode as code changes
      (CLAUDE.md gotcha 3). Surfaced when the tool-resolution redesign added jq's download
      recipe to bootstrap.json on dev without bumping bootstrap's version -- master and dev
      both showed v0.10.14 with completely different bootstrap.json content. Recovery: bump
      to a fresh version (e.g. 0.10.14 -> 0.11.0) and republish.
    origin: "Surfaced 2026-05-27 while smoke-testing the tool-resolution redesign via claudx (--plugin-dir all dev plugins). jq/gh never got download-recorded because the engine was reading the cached 0.10.14 bootstrap.json which had no download: block."
    added: "2026-05-27"
  - id: plugin_dir_doesnt_test_cross_plugin
    keywords: [--plugin-dir, claudx, claude-plugin-test, claude_plugin_test.py, smoke test, cross-plugin, bootstrap testing, installPath, dev tree, cache, layered manifests, synthetic registry, CLAUDE_BOOTSTRAP_DATA_ROOT, dev-tree superseded]
    summary: "BARE --plugin-dir still cannot exercise manifest content -- the engine's per-plugin loop reads each plugin's bootstrap.json from its cached installPath. The REMEDY changed: claudx runs scripts/claude_plugin_test.py, which closes the gap with a synthetic dev-layout registry plus a redirected data root, so it validates manifests without touching machine-global state."
    detail: |
      THE UNDERLYING FACT IS UNCHANGED. `--plugin-dir <dev tree>` only overrides Claude
      Code's loading of that plugin's hooks/skills. The bootstrap engine's per-plugin loop
      iterates `installed_plugins.json` and reads each plugin's bootstrap.json from its
      cached installPath, so a BARE --plugin-dir session exercises dev engine CODE against
      PUBLISHED manifests.
      Remedy: claudx; see "Pre-publish validation (default)".
    origin: Surfaced 2026-05-27 -- the claudx smoke test couldn't validate jq's added download recipe because the engine kept reading the cached bootstrap.json.
    added: "2026-05-27"
    updated: "2026-09-20"
  - id: code_review_cross_plugin_cohesion
    keywords: [code-review domain, git-code-review, p4-code-review, cross-plugin cohesion, bootstrap_lib.code_review, dec_13, domain not built, inter-plugin opportunity, surface not merge]
    summary: git-kit:git-code-review + p4-kit:p4-code-review are dec_13-justified doer-skills sharing one subject, but they are deliberately NOT merged into a domain -- the members live in different plugins, and plugin boundaries are hard boundaries for cohesion work. Recorded as an inter-plugin cohesion observation, not acted on.
    detail: |
      Both are technique-skills running the same pre-submit multi-agent review pipeline
      (identical reviewer roster, profiles, validators, submit-gate format); they differ only
      in VCS front-half (git ranges/auto-detect vs p4 changelist/shelving). The dec_13 merge
      criterion (2+ doers sharing a subject) is satisfied, and the VCS-neutral back-half
      (chunking + CLAUDE.md collection + submit-gate parsing) is ALREADY shared via
      plugins/bootstrap/bootstrap_lib/code_review/ (chunking.py + claude_mds.py). So the old
      "needs a shared abstraction first" blocker is gone. They are still NOT merged because:
      (1) the members are in separate plugins (git-kit, p4-kit) and a domain router cannot
      span plugins without relocating a member or spawning a new home plugin -- both barred by
      "Plugin boundaries are hard boundaries for cohesion work" in `plugins/CLAUDE.md`; (2) routing value is low
      -- git-vs-p4 is unambiguous from the workspace, so a natural-language front door adds
      little over the two already-auto-triggering skills. Correct cross-plugin sharing is the
      library both depend on (bootstrap_lib.code_review), which already exists. Do not
      re-investigate a code-review domain; the answer is "surface, don't merge."
    origin: Surfaced 2026-05-31 during the cohesion refactor -- after W2-proper, an Explore feasibility sweep found the shared lib already exists; user ruled cross-plugin relocation/new-plugin out of bounds for cohesion work.
    added: "2026-05-31"
  - id: orchestrate_yaml_capabilities_are_not_a_duplicate
    keywords: [orchestration.yaml, capabilities block, codex capabilities, adapter advertisement, CODEX_CAPABILITIES, guidance-migration, retire the yaml block, duplicate source of truth, xhigh, CODEX_EFFORT_MENU, display contract, direct dispatch vs completion seam, do not build, refuted]
    summary: orchestration.yaml's per-backend `capabilities:` block is NOT a stale copy of llm-scripting-kit's adapter advertisement -- they describe different code paths answering to different validators. Deriving the rendered codex effort menu from the advertisement would ERASE xhigh. Do not re-propose retiring the block.
    detail: |
      Operative: do not re-propose merging orchestration.yaml's capabilities block into
      llm-scripting-kit's adapter advertisement as a duplicate. Details:
      docs/reference/orchestrate-codex-boundaries.md.
    origin: "2026-09-01 -- the guidance-migration item of the llm-invoke task was investigated (codex/sol, adversarial brief) and returned DO-NOT-BUILD; the decisive claims were re-verified by hand against harness_adapters.py and adapter_capabilities.py. No code changed."
    added: "2026-09-01"
  - id: never_hand_repair_a_wedge
    keywords: [hand repair, manual fix, wedged machine, not cached, snapshot first, evidence destroyed, converges nobody, console not read-only, anti-pattern, ship the repair, diagnostic of last resort]
    summary: Never unwedge a machine by hand. A wedge is a specification for a repair that ships -- hand-fixing it converges nobody and destroys the only evidence of the defect. Snapshot the state first, then write the repair into bootstrap or bootstrap-stuck-fix.
    detail: |
      See "Anti-pattern: repairing a wedged machine by hand" in the Bootstrap section above.
    origin: "User directive 2026-07-27 after nine plugins reported 'not cached' and the engine was run by hand to clear it -- the machine recovered, the root cause became unrecoverable, and no fix shipped to any other machine."
    added: "2026-07-27"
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
      `tests/bootstrap/code_review/test_skill_drift.py` asserts the ten rendered
      code-review skill files are byte-identical to what `gen_code_review_skills.py`
      renders. That stops the two kits drifting and stops a hand-edit. It does NOT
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
      Worked example: docs/reference/vacuous-checks.md, "Shape 4".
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
      docs/reference/vacuous-checks.md, "Shape 9".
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
  - id: never_hand_make_a_plugins_output
    keywords: [hand-create artifact, hand-place file, copy the file myself, plugin should generate it, refresh action, generated stub, index, report, prove the workflow, publish and run, skip the round trip, missing prerequisite, written not working, verify by running]
    summary: Never hand-create an artifact a plugin's workflow is supposed to produce. Build or fix the producing action, publish it, install it, and run it -- a hand-placed file cannot distinguish a working workflow from a broken one.
    detail: |
      Hand-making a plugin-owned output proves nothing about its workflow and can hide a
      broken action or missing prerequisite; verify the published plugin by running it, and
      treat the result as "written", not "working", until it does so.
      Full narrative: "Anti-pattern: hand-creating an artifact a plugin is supposed to
      produce" in the Plugin System section above.
    origin: "User directive 2026-08-08 -- on a task that moved a generated artifact onto the durable-project-data pattern, the user directed that the artifact be created by the published refresh workflow rather than copied into place by hand."
    added: "2026-08-08"
  - id: plugin_opinion_razor
    keywords: [workflow opinion, configurable with a default, opinionated stance, register, hardcoded assumption, branch name, durability roots, reviewer roster, cooldown constant, treat as noise, deliberate deviation, audit, OP-1, seam]
    summary: Every workflow opinion a plugin imposes must be configurable with a sensible default OR registered in CLAUDE.md as a deliberate stance. Anything else is a finding, and the remediation is a config seam -- never prose telling the reader to tolerate it.
    detail: |
      A workflow opinion is an assumption about how the CONSUMER's team works
      (branch names, layout, VCS, review rosters, thresholds, cadences). An opinion
      neither configurable nor registered is a finding by construction. Grep for
      "treat .* as noise", "does not apply to this repo", "deliberate deviation".
      Prefer DETECTING an observable fact over a config key; a key is for a genuine
      preference. Razor narrative: `plugins/CLAUDE.md`. Criteria OP-1..OP-7, the
      task-kit worked case and its detection resolution, the findings table and the
      audit procedure: `docs/reference/plugin-opinion-razor.md`. md-domain's SR-4
      reaches only part of OP-1 (markdown inside a skill's references/).
    origin: "2026-08-08 -- user direction after the orchestrate skill was found shipping plugins-kit build machinery; generalized from that instance into a razor with a register, on the expectation that the repo will be audited against it."
    added: "2026-08-08"
  - id: no_build_machinery_in_published_plugins
    keywords: [published plugin, ships to consumers, other developers, build artifact, fingerprint, baseline, design doc, generator plumbing, maintainer only, who reads this off our machine, plugin cache, accretion, colocation]
    summary: Everything under plugins/<name>/ is copied to a consumer's plugin cache. Keep plugins-kit build machinery out -- ask "who reads this on a machine that is not ours", and if the answer is nobody, it belongs in docs/, scripts/, or a task folder.
    detail: |
      Three shapes to refuse in a shipped plugin: a GENERATED baseline or fingerprint
      (its header typically tells the reader to regenerate it with a scripts/ tool that
      does not exist in their install -- actively misleading); a DESIGN doc recording
      derivation rounds, drift checks and remaining work (our development history, not
      guidance); and BUILD PLUMBING embedded in a reference a consumer reads for
      guidance, which is the hardest to see because the file legitimately ships.
      The failure is incremental, not a decision: maintainer material rarely arrives as
      a new file, it accretes inside an existing shipped reference, so the file can
      double in size without anyone choosing to publish the additions. Be especially
      alert when a build step colocates its inputs with the artifact for convenience --
      that colocation IS a publishing decision, and the reason for it (e.g. a guard that
      polices one directory) usually outlives its own justification.
      md-domain reaches PART of this: a skill's references/*.md is claimed and audited
      by the audit_skill lane, whose SR-4 (reader fit) criterion flags maintainer-only
      material (skill-standards.md section 10). It is one judgment criterion over one
      MARKDOWN document. It cannot see a non-markdown artifact at all -- the
      decision-fingerprint.txt that motivated this insight is invisible to every lane --
      and it reads nothing outside a skills tree. Do not treat a clean audit as
      discharging this.
    origin: "2026-08-08 -- user pointed out that awesome-kit is published and used by other developers while the orchestrate skill was shipping decision-fingerprint.txt, orchestrate-2.0-design.md, and a tier-principles.md that compile-principles step 1 had grown from 642 to 1,065 lines with generator emits blocks."
    added: "2026-08-08"
  - id: never_unstage_another_sessions_work
    keywords: [git reset, git restore --staged, git rm --cached, unstage, shared index, scope my commit, staged set must be exactly my files, another session, concurrent staging, git commit -- paths, index has no reflog, narrow exception, stale re-add, superseded by HEAD]
    summary: Never unstage a file you did not stage, outside one narrow mechanically-checkable exception. Use `git commit -F <msg> -- <your paths>` to scope a commit without touching a shared index -- the index has no history, so undoing someone's staging destroys the only record of their decision.
    detail: |
      See "Anti-pattern: unstaging another session's work to scope your own commit" in
      Development Workflow; the second worked example is in
      `docs/reference/shared-tree-git-discipline.md`.
    origin: "2026-08-08 -- a unreal-kit stub staged as 588,614 deletions was `git restore --staged`-ed to scope an orchestrate commit; it was a deliberate `git rm --cached` paired with a staged .gitignore change, and putting it back required inferring that intent by hand."
    added: "2026-08-08"
  - id: never_create_or_switch_branches
    keywords: [branch, git checkout, git switch, feature branch, create a branch, scope a review, cherry-pick branch, shared working tree, concurrent session, stranded commits, worktree, stay on dev]
    summary: Stay on dev -- never create a branch or move the checked-out branch. The working tree is shared with concurrent agent sessions, so a branch switch silently redirects THEIR commits onto your branch.
    detail: |
      See "Anti-pattern: creating a branch, or switching the one that is checked out" in
      Development Workflow; the worked example is in `docs/reference/shared-tree-git-discipline.md`.
    origin: "2026-08-08 -- a review-bootstrap-cli branch was created off origin/master to scope a code review; a concurrent session then committed twice onto it, stranding both commits on a master-based throwaway branch that git branch --contains showed existed nowhere else."
    added: "2026-08-08"
  - id: orchestrate_routing_deferred_evidence
    keywords: [routing, unmeasured assumption, deferred evidence, evidence gaps, orchestration.yaml, tier-principles, orchestrate-2.0, benchmark, pool consumption, fan-out]
    summary: The routing policy in orchestration.yaml rests on seven UNMEASURED assumptions, recorded as a dated ledger in docs/planning/orchestrate/deferred-evidence-experiments.md -- read it before changing a routing row on the strength of an assumption it lists.
    detail: |
      The ledger names each gap (codex capability benchmarks, fable pool
      consumption, multi_agent_v2 scope, usage telemetry, agent-type
      effectiveness, the P0.3 volume threshold, Claude-side fan-out) and the
      experiment that would close it. It replaced section 7 of the deleted
      tier-principles.md (commit 4cb4d96c) and is maintainer material, which
      is why it lives under docs/planning/ rather than in the shipped skill.
      orchestration.yaml is hand-written config.
    origin: "2026-09-04 -- task orchestrate-2.0 could not be retired because its declared durable output had been deleted with the generated policy; the ledger was reconstructed into docs/planning/."
    added: "2026-09-04"
  - id: codex_dispatch_is_silent_on_failure
    keywords: [codex, codex exec, sandbox, workspace-write, windows.sandbox, absolute -C, add-dir, exit 0, no approval channel, permission spam, danger-full-access, reads unrestricted, bootstrap_lib.codex, CodexCliBackend, run_cli_streaming, discovery vs execution, does orchestrate use llm-scripting-kit, who invokes codex, two paths to codex]
    summary: Every way a codex dispatch can be misconfigured fails SILENTLY at exit 0, so codex machinery is built to refuse bad input rather than trust it. There are TWO paths to codex -- the completion seam (CodexCliBackend) and orchestrate rendering a `codex exec` argv for the agent to run -- and orchestrate does not call the seam, but it DOES reach `llm_kit.adapters.codex_command` (the one owner of codex command construction, which `bootstrap_lib.codex` aliases) through CodexAdapter.
    detail: |
      Operative: judge a codex dispatch by its `-o` output file, not its exit status.
      Details: docs/reference/orchestrate-codex-boundaries.md.
    origin: "2026-08-10 -- empirical probing of codex-cli 0.146.0 while adding codex as a work backend; the shipped policy had hardcoded network-on, no windows.sandbox, and framed the missing approval flag as a mere gotcha."
    added: "2026-08-10"
  - id: stale_editable_self_install
    keywords: [editable install, __editable__ pth, venv runs old code, stale pth, plugin version change, silently old release, site-packages, venv_check, scan_editable_installs, own package not shared lib, fixed, detected and remediated]
    summary: RESOLVED. A plugin venv's editable self-install .pth used to keep pointing at the previous version's cache dir, so a plugin's OWN venv could silently execute a superseded release. bootstrap's venv_check now detects it on the recorded path and re-syncs; the durable lesson is the detection ARGUMENT, not an open defect.
    detail: |
      When the symptom is the right answer from the wrong source, test the wiring, not
      the behaviour. Never hand-clear a stale .pth. Fixed:
      venv_check.scan_editable_installs, pinned by tests/bootstrap/test_venv_check.py.
    origin: "2026-08-10 -- found while verifying that a published bootstrap_lib.codex resolved from the INSTALLED copy; llm-scripting-kit's own venv was resolving its superseded 0.6.1 cache dir. (A first reading blamed a second repo clone, because the recorded path spelled ~/.claude through a Windows drive path to the claude-settings checkout; that is the same directory through the symlink, so compare paths with realpath before concluding the root moved.) RESOLVED 2026-08-21: two live bootstrap passes (bootstrap 0.86.0 -> 0.86.1, content-pipeline-kit 0.12.0 -> 0.13.0) each named the stale .pth and re-synced, both resulting .pth files were confirmed to point at the 0.86.1 and 0.13.0 cache dirs, and venv_check plus its tests were read to confirm both shapes are covered rather than only the two that happened to fire."
    added: "2026-08-10"
    updated: "2026-08-21"
  - id: bootstrap_python_interpreter_variables
    keywords: [BOOTSTRAP_PYTHON, BOOTSTRAP_PROJECT_PYTHON, python, python3, py, interpreter, bare python, uv run python, project_python, interpreter_env, python_interpreter, requires_bootstrap, python not found, default vs forced]
    summary: Every Python call site outside plugins-kit's own maintainer commands invokes Python through `BOOTSTRAP_PYTHON` / `BOOTSTRAP_PROJECT_PYTHON`, never bare `python`/`python3`/`py` and never `uv run python` -- the engine exports both every pass, the SessionStart hook writes both into every Claude session before any skip gate, and shell integration keeps `BOOTSTRAP_PROJECT_PYTHON` current per directory in a terminal.
    detail: |
      Call-site forms and default-vs-forced: "Python interpreter variables" above.
      Contract, visibility table, per-shell forms, opt-outs and the per-session cd
      gotcha: plugins/bootstrap/skills/bootstrap/references/python-interpreter.md.
      Guard: tests/repo-scripts/test_python_invocation_standard.py.
    origin: "2026-09-16 -- BOOTSTRAP_PYTHON / BOOTSTRAP_PROJECT_PYTHON shipped for every Python call site, on every OS, superseding an engine-process-only draft that never landed on this file."
    added: "2026-09-16"
  - id: claude_plugin_root_not_in_bash
    keywords: [CLAUDE_PLUGIN_ROOT, unset in Bash, /scripts/x.py, <PLUGIN>_ROOT, plugin_root_env_var_name, CLAUDE_ENV_FILE, gate-skipped session, hooks.json command, preload, CLAUDE_PLUGIN_DATA, sync_to_data]
    summary: "`CLAUDE_PLUGIN_ROOT` is substituted by Claude Code in three surfaces (a hooks.json `command:`, a skill `!` preload, a plugin skill's markdown body and `allowed-tools` Bash rules) and is UNSET in the Bash tool's environment, so a command an agent types or copies from any other document runs it as `/scripts/x.py`. There, an agent-typed command anchors on the bootstrap-exported `<PLUGIN>_ROOT` with a `:?` guard instead."
    detail: |
      Mechanism: `plugins/CLAUDE.md`, "Three surfaces expand `${CLAUDE_PLUGIN_ROOT}`";
      the preload rule: plugins/bootstrap/skills/bootstrap/references/python-interpreter.md,
      "Skill preload commands". Site survey, classes, and the rejected anchors
      (never `CLAUDE_PLUGIN_DATA`; the data dir anchors a venv interpreter, not a
      script): docs/reference/plugin-root-variable-sites.md. Guard:
      tests/repo-scripts/test_claude_plugin_root_expansion.py.
    origin: "2026-10-01 -- measured while finding that agent-typed commands in skills and references used ${CLAUDE_PLUGIN_ROOT}; the complementary correction to the Plugin System 'Variable expansion' bullet."
    added: "2026-10-01"
  - id: windows_spawn_no_detached_process
    keywords: [DETACHED_PROCESS, CREATE_NO_WINDOW, creationflags, console window, popup, terminal window spam, OpenConsole, background process, detached spawn, Windows]
    summary: "On Windows, detach a background child with CREATE_NO_WINDOW (plus CREATE_NEW_PROCESS_GROUP), never DETACHED_PROCESS. A DETACHED_PROCESS child has no console, so every console program it starts gets a new VISIBLE console window."
    detail: |
      The two flags are mutually exclusive; combining them leaves DETACHED_PROCESS in
      effect. CREATE_NO_WINDOW gives the child its own hidden console, which is already
      independent of the parent's, so detachment intent is kept. Rationale and
      measurement: plugins/bootstrap/bootstrap_lib/harvest.py (the comment above its
      creationflags). Guard for llm_kit.jobs.supervisor._spawn_options:
      katsoft-libs tests/llm-kit/test_job_supervisor.py::test_spawned_console_programs_get_no_visible_window,
      which asserts a grandchild has no visible console window.
    origin: "2026-10-24 -- llm_kit.jobs.supervisor spawned with DETACHED_PROCESS and a test run opened dozens of terminal windows (the venv interpreter launcher of each grandchild); bootstrap's harvest had hit the same trap earlier. Fixed in katsoft-llm-kit 1.7.1."
    added: "2026-10-24"
```
