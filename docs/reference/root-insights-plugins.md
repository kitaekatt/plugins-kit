# Root CLAUDE.md insights: plugin content and boundaries

```yaml
insights:
  - id: code_review_cross_plugin_cohesion
    keywords: [code-review domain, git-code-review, p4-code-review, cross-plugin cohesion, bootstrap_lib.code_review, dec_13, domain not built, inter-plugin opportunity, surface not merge]
    summary: git-kit:git-code-review + p4-kit:p4-code-review are dec_13-justified doer-skills sharing one subject, but they are deliberately NOT merged into a domain -- the members live in different plugins, and plugin boundaries are hard boundaries for cohesion work. Recorded as an inter-plugin cohesion observation, not acted on.
    detail: |
      Both are technique-skills running the same pre-submit multi-agent review pipeline
      (identical reviewer roster, profiles, validators, submit-gate format); they differ only
      in VCS front-half (git ranges/auto-detect vs p4 changelist/shelving). The dec_13 merge
      criterion (2+ doers sharing a subject) is satisfied, and the VCS-neutral back-half
      (chunking + CLAUDE.md collection + submit-gate parsing) is ALREADY shared via
      plugins/bootstrap/bootstrap_lib/code_review/ (chunking.py + claude_mds.py). So a
      "needs a shared abstraction first" objection does not apply: that abstraction exists
      (bootstrap_lib.code_review). They are still NOT merged because:
      (1) the members are in separate plugins (git-kit, p4-kit) and a domain router cannot
      span plugins without relocating a member or spawning a new home plugin -- both barred by
      "Plugin boundaries are hard boundaries for cohesion work" in `plugins/CLAUDE.md`; (2) routing value is low
      -- git-vs-p4 is unambiguous from the workspace, so a natural-language front door adds
      little over the two already-auto-triggering skills. Correct cross-plugin sharing is the
      library both depend on (bootstrap_lib.code_review), which already exists. Do not
      re-investigate a code-review domain; the answer is "surface, don't merge."
    origin: Surfaced 2026-05-31 during the cohesion refactor -- after W2-proper, an Explore feasibility sweep found the shared lib already exists; user ruled cross-plugin relocation/new-plugin out of bounds for cohesion work.
    added: "2026-05-31"
  - id: never_hand_make_a_plugins_output
    keywords: [hand-create artifact, hand-place file, copy the file myself, plugin should generate it, refresh action, generated stub, index, report, prove the workflow, publish and run, skip the round trip, missing prerequisite, written not working, verify by running]
    summary: Never hand-create an artifact a plugin's workflow is supposed to produce. Build or fix the producing action, publish it, install it, and run it -- a hand-placed file cannot distinguish a working workflow from a broken one.
    detail: |
      Hand-making a plugin-owned output proves nothing about its workflow and can hide a
      broken action or missing prerequisite; verify the published plugin by running it, and
      treat the result as "written", not "working", until it does so.
      Full narrative: "Anti-pattern: hand-creating an artifact a plugin is supposed to
      produce" in the root CLAUDE.md Plugin System section.
    origin: "User directive 2026-08-08 -- on a task that moved a generated artifact onto the durable-project-data pattern, the user directed that the artifact be created by the published refresh workflow rather than copied into place by hand."
    added: "2026-08-08"
  - id: plugin_opinion_razor
    keywords: [workflow opinion, configurable with a default, opinionated stance, register, hardcoded assumption, branch name, durability roots, reviewer roster, cooldown constant, treat as noise, deliberate deviation, audit, OP-1, seam]
    summary: Every workflow opinion a plugin imposes is run through the razor's scenario test. One that passes must be configurable with a sensible default OR registered in plugins/CLAUDE.md as a deliberate stance; one that fails stays hardcoded. The finding is an untested opinion, or a passing one with neither, and the remediation is a config seam -- never prose telling the reader to tolerate it.
    detail: |
      A workflow opinion is an assumption about how the CONSUMER's team works
      (branch names, layout, VCS, review rosters, thresholds, cadences). Run each one
      through the scenario test: can you name one serious, or two distinct, realistic
      power-user scenarios in which the lack of a setting drives uninstalling or
      remedial action? PASSES -> configurable with a default, or registered as a
      deliberate stance in plugins/CLAUDE.md. FAILS -> it stays hardcoded and needs
      neither. The finding is an untested opinion, or a passing one with no seam and
      no register entry. Grep for
      "treat .* as noise", "does not apply to this repo", "deliberate deviation".
      Prefer DETECTING an observable fact over a config key; a key is for a genuine
      preference. Razor narrative: `plugins/CLAUDE.md`. Criteria OP-1..OP-7 and the
      audit procedure: `docs/reference/plugin-opinion-razor.md`. The task-kit worked
      case and its detection resolution:
      `docs/reference/plugin-opinion-razor-examples.md`, section "OP-6".
      Findings and verdicts: `docs/reference/plugin-opinion-razor-findings.md`. Search when checking whether a candidate opinion is already decided.
      md-domain's SR-4 reaches only part of OP-1 (markdown inside a skill's references/).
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
```
