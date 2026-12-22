# md-domain/ insights

Decision provenance for the md-domain skill itself -- why it is one skill rather
than two routers plus eight members. The canonical content lives in SKILL.md and
`references/`; this file records only the shape decisions.

The inherited provenance -- the numbered `dec_N` framework decisions and the
per-skill CLAUDE.md histories of the folded skills -- lives in
`references/provenance/`. Look there for WHY a contract, a rule id, or a standards
statement reads the way it does; look here for why the SKILL tree has this shape.

```yaml
claude_md:
  _schema_version: "1"
  scope:
    directory: plugins/skills-kit/skills/md-domain
    covers:
      - shape decisions about the md-domain skill itself (the fold, the dispatch table, the required lane fields)
      - where the inherited decision-provenance logs live
    excludes:
      - the standards content itself (lives in references/standards/)
      - the placement framework (lives in references/cohesion-principles.md)
      - the inherited dec_N framework decisions and folded-skill histories (live in references/provenance/)
  insights:
    - id: md_domain_fold
      keywords: [md-domain fold, maximal collapse, one front door, dissolved members, md-audit md-authoring retired, packaging razor applied, verb x artifact]
      summary: md-audit, md-authoring, and their member skills folded into this single domain-skill; cohesion-principles and content-authoring folded in as reference docs. The verb x artifact matrix survives as ONE dispatch table over two shared verb lanes and four per-artifact standards docs.
      detail: |
        Before the fold the matrix was expressed as topology: two router skills,
        four audit members, two authoring members, and a standalone placement
        skill. That topology carried a hand-maintained second copy of every
        standard (each audit member's criteria: block echoed a standards doc) and
        four near-identical copies of one audit procedure, and it made routing a
        prose-only concern -- the routers could co-load, and a member could be
        reached with no artifact classification at all.

        The fold applies cohesion-principles' skill_packaging_razor: step 1, the
        standards docs and the placement spine are static reference text that a
        hosting domain already triggers on, so they are reference docs of that
        domain, not skills; step 2, the remaining doers share one vocabulary and one
        change cadence, so they fold into one domain rather than staying separate.
        What survives is the matrix as DATA: one dispatch table (verb x artifact
        -> lane record), one audit procedure parameterized by artifact, one
        generation procedure parameterized by artifact, four standards docs each
        read in both directions.

        In the audit lane (references/lanes/audit-lane.md and its
        audit-lane-*.md parts), the fold left these traces. The one audit
        procedure replaces the four near-identical per-member procedures the
        folded audit skills each carried. Its rule ids and taxonomy ids are
        preserved verbatim from the folded members. `audit_references` preserves
        the folded references-audit behavior verbatim; only its location moved.
        The review-reducer invariants are preserved verbatim. The decline routing
        finding of the skill and claude-md lanes emits `taxonomy: "none"` --
        deliberately unlettered, so the folded taxonomy tables stay
        byte-identical to their pre-fold sources.

        Deliberate omissions: no /md-audit or /md-authoring aliases (clean break
        pending a separate alias decision), and no generate x references lane
        (cross-references are emergent, not authored).
      origin: |
        Settled decision 2 of the skills-kit improvement discussion (2026-07-28),
        following the two-agent accuracy audit of skills-kit 0.34.0; implemented
        as phase 3 of that plan.
      added: "2026-07-29"
    - id: lane_records_require_two_fields
      keywords: [required fields, invocation_phrasings, change_driver, router enforcement, registry integrity test, lane record invalid, phrasing coverage]
      summary: WHY the two required lane-record fields exist (the fields themselves and their floor are defined in references/operator-guide.md's "Lane records" section, the SSOT) -- they are the machine-checkable answers to the two risks that survive a fold into one skill.
      detail: |
        The audit found routing was enforced only by prose. Collapsing to one
        skill removes the co-loading failure mode structurally, but two risks
        survive a fold: a lane nobody can phrase their way into, and a lane whose
        content quietly accretes because no one declared what it changes with.
        The two required fields are the answers, and they are machine-checkable
        rather than aspirational.

        invocation_phrasings also feeds a judgment rule in the audit criteria --
        does the domain description cover each lane's declared phrasings -- so the
        description and the dispatch table cannot drift apart silently.

        The third enforcement leg is behavioral, not structural: every audit
        detect lane self-applies its artifact shape test when kind is absent and
        declines a non-matching file with NOT-AUDITED plus an IMPROVE routing
        finding. That generalizes the PD-1 decline contract from the project-doc
        lane to all of them; see references/lanes/audit-lane-detect.md.
      origin: |
        Settled decision 3 (required audit-checked fields on folded techniques,
        2026-07-28) plus the router-enforcement section of the phase-3 design.
      added: "2026-07-29"
    - id: references_layout_passes_via_the_index
      keywords: [refs-one-hop-deep, nested references, index.references, clustered layout, config override removed, one hop]
      summary: "md-domain's clustered `references/` layout (standards/, lanes/, skill-domain/, authoring-patterns/, provenance/) is not a deviation -- `refs-one-hop-deep` counts a nested reference as one hop when SKILL.md's `index.references[]` declares that file's own relative path or its containing directory, so the repo-level `refs-one-hop-deep: off` override was removed."
      detail: |
        The rule FAILed nested references directories because deeply nested files
        tend to be partially read, and unindexed ones become invisible to the
        reader. The amended predicate keys on the property that actually protects
        the load graph -- an explicit SKILL.md `index.references[]` entry for the
        file or its containing directory -- so the five meaning-carrying clusters
        pass on their own terms rather than by configuration. A nested file
        declared by neither still FAILs. Mechanism: skills_kit_lib/audit.py;
        catalog row: references/configuring-standards.md.
      origin: |
        Surface: the md-domain fold made this skill the only one in the repo
        failing its own plugin's audit (28 nested files), against the merge-gate
        convention, carried by a repo config override plus a recorded exception.
        Finding: the predicate was wrong, not the layout, because the load-graph
        property the rule protects is supplied by first-class SKILL.md index
        entries. Follow-up: none -- the amendment shipped with
        tests/skills-kit/test_refs_one_hop_deep_index.py and the config override
        was deleted in the same change.
      added: "2026-10-02"
    - id: contracts_preserved_verbatim_through_the_fold
      keywords: [golden corpus gate, verdict vocabulary, rule ids preserved, lane model routing, PD-1 decline, review reducer invariants, no behavior change]
      summary: The fold is a RELOCATION, not a behavior change. Rule and taxonomy ids, the verdict vocabulary, the PD-1 decline contract, the review-reducer invariants, and the lane model routing are all preserved verbatim so the golden corpus stays a meaningful gate.
      detail: |
        Preserved verbatim, deliberately: all rule and taxonomy ids (C-*, R-*,
        A-*, H-*, PD-*, CD-*, DD-*, and the per-lane letter taxonomies including
        the inconsistent ancestor-convention ids M_ / R_ / S_ -- unifying them is
        a flagged follow-up, not part of the fold); the verdict vocabulary
        COMPLIANT / NON-COMPLIANT / DIFF-CLEAN / NOT-AUDITED plus the references
        lane's AUTO / DISCUSS / SPECIAL buckets; the PD-1 decline contract on both
        triggers; the review-reducer invariants (NOT-AUDITED passes through
        relabel untouched and is counted apart from diffClean, fan-out threshold 1
        under review, the attributable/SERIOUS keep-rule); and the lane model routing
        (resolved from the lane_models slot; shipped defaults in skills_kit_lib/defaults/lane_models.yaml, amended 2026-10-02).

        Consequence for anyone editing this tree: a change that alters any of
        those is not a refactor. It needs its own decision and its own golden-
        corpus re-record.
      origin: |
        The contract-preservation list in the phase-3 design, gated by the golden
        corpus at tests/skills-kit/golden_corpus/ (mechanical goldens byte-compare;
        recorded lane verdicts re-run).
      added: "2026-07-29"
    - id: coverage_is_report_only_and_not_an_audit_lane
      keywords: [coverage verb, third verb, peer verb superseded, discovery phase, not an audit lane, not a density lens, report-only, GAPS-FOUND, COVERAGE-ASSESSED, code subject, ambient chain, no remediate workflow, registration is go-live, coverage_is_a_report_only_third_verb]
      summary: The coverage capability is REPORT-ONLY and has its own procedure (coverage_code_directory, own coverage-lane.md) -- it is not a fifth audit lane and not a --coverage flag. Three contract facts decide that; the report-only narrowing is what keeps a separate procedure cheap. The further claim that it is a PEER THIRD VERB is superseded (see the amendment at the end).
      detail: |
        Three shapes were considered: (A) a third verb with its own procedure,
        (B) a --coverage lens threaded through audit_claude_md exactly as
        --density is, (C) a fifth audit lane binding into audit-lane.md the way
        audit_references does.

        B is refuted by the NULL CASE. Density's subject is a file that by
        definition exists -- it is a lens over an already-enumerated CLAUDE.md.
        Coverage's canonical instance is a code subtree with NO CLAUDE.md at all,
        so a per-file lens never fires on precisely the case the capability
        exists to catch. discover_claude_md.py returns no subjects when no such
        file exists, and claude-md-detect.js rejects a non-CLAUDE basename as
        NOT-AUDITED, so a virtual-subject workaround is A or C behind a flag.

        C is refuted by three facts, each verified against source:
          - audit-lane.md:19-22 -- everything before the references section
            "applies to the three per-file lanes". audit_references is an
            explicitly carved-out outlier, not a general extension point.
          - audit-lane.md, Gotchas, the Idempotency bullet -- "The same input
            produces the same detected finding set and, in normal mode, the same
            verdict" is an audit INVARIANT. Coverage disclaims idempotency (candidate
            selection is a judgment over ~10^4 constructs), so it cannot be an
            audit lane without breaking a contract the audit family relies on.
          - test_domain_members_resolve.py::test_verdict_set_declared forces every
            audit_* lane but references to declare NOT-AUDITED + DIFF-CLEAN, and
            ::test_audit_lanes_bind_their_machinery forces every verb == "audit"
            record to bind a workflow_remediate. A third verb satisfies both by
            not matching them, rather than by exception.

        REPORT-ONLY is what keeps A cheap. With no remediation phase there is no
        coverage-remediate.js, the sonnet+low pin does not apply, and
        gen_workflow_js.py -- which assumes per-file edits and
        applied/skipped/failed results -- is not involved at all.

        One place coverage must NOT copy the audit lane: audit-lane-detect.md's "Step 2
        -- DETECT" section runs a single-file audit INLINE at the session model.
        A coverage run normally has exactly ONE subtree, so reusing that
        shortcut would put the COMMON case off-pin. The detect workflow is
        entered regardless of count.

        REGISTRATION WAS THE GO-LIVE SWITCH, and it has been thrown (2026-08-08).
        The verb was deliberately absent from SKILL.md's menu, dispatch table and
        lane registry until its assessment criteria were authored -- a menu entry
        for a verb that cannot assess anything is worse than no entry, the same
        reasoning that kept it off the menu when the analysis vocabulary shipped.
        Criteria landed as references/standards/coverage-standards.md; the lane
        record, menu entry, dispatch row and argument grammar landed with them,
        and SKILL.md's "None of the above reads your source tree" paragraph was
        deleted in the same commit because the entry falsifies it. The two
        contract tests that pinned the switch OFF were inverted in that commit --
        their failure at registration was the designed reminder, not a
        regression.
        GOLDEN CORPUS: NOT re-recorded, deliberately. The obligation recorded
        here anticipated new verdicts changing recorded expectations, but the
        corpus fixtures are markdown FILES and its expected-lanes files are
        per-artifact (claude-md, project-doc, references, skill). Coverage's
        subject is a code subtree plus its ambient chain, so it has no fixture
        shape in this corpus and adds no expectation to any existing one; no
        existing verdict changes meaning. Re-recording would have produced a
        no-op diff. Stated rather than skipped, because
        contracts_preserved_verbatim_through_the_fold requires the decision to
        be deliberate, not merely correct.

        AMENDMENT 2026-08-09 -- the PEER-VERB inference is superseded; the three
        contract facts are NOT. This record was formerly id
        `coverage_is_a_report_only_third_verb`, and its summary called coverage
        "a REPORT-ONLY third verb". The framework-vocabulary decision
        (references/provenance/skill-authoring-decisions.md,
        dec_20_audit_and_generation_vocabulary) leaves every verified fact above
        intact and overturns exactly one step of reasoning.

        What survives, verbatim and unweakened -- all three are arguments that
        coverage is not a fifth AUDIT lane, and the framework agrees with every
        one of them:
          - audit-lane.md:19-22 -- the pre-references material "applies to the
            three per-file lanes"; audit_references is a carved-out outlier, not
            a general extension point.
          - audit-lane.md, Gotchas, the Idempotency bullet -- idempotency is an
            audit INVARIANT, and coverage disclaims it.
          - test_domain_members_resolve.py::test_verdict_set_declared and
            ::test_audit_lanes_bind_their_machinery -- every audit_* lane but
            references must declare NOT-AUDITED + DIFF-CLEAN and bind a
            workflow_remediate; coverage satisfies both by not matching them.

        What is overturned is only the step FROM those facts TO "therefore a peer
        verb". "Not an audit" does not establish peer status. Under the framework
        the producing side is generation (and regeneration where the asset already
        exists), and coverage sits inside that family: it reads code, discovers
        facts, and proposes where they belong -- code introspection leading to fact
        discovery and documentation, which dec_20 places in generation/regeneration
        rather than audit. It is that family's DISCOVERY step, not a third peer.

        The report-only contract does not move an inch, and must not be read as
        moving. Coverage writes nothing (coverage-lane.md, "The pipeline" section
        intro, "Nothing is ever applied"; "Step 4 -- Report and stop", "Then
        STOP"; coverage-standards.md's `present-content-not-re-audited`
        criterion), which is precisely why it is discovery rather than
        generation proper. Re-homing it under the generation family is a FRAMING
        change; the mechanism that pins report-only is unchanged (no bound
        workflow_remediate, pinned at
        test_domain_members_resolve.py::test_analyze_lane_is_report_only).
      origin: |
        Surface: the coverage-lane spec argued "separate lane" from subject
        enumeration alone. Finding: an adversarial cross-check (gpt-5.6-sol,
        2026-08-08) refuted the fifth-audit-lane reading with the three contract
        facts above; the null-case argument against the lens survived. Follow-up:
        the criteria seam (coverage-detect.js refuses without refs.criteria) and
        the registration/go-live pairing above.
      added: "2026-08-08"
    - id: hierarchy_is_the_resolution_phase_over_a_tree
      keywords: [hierarchy verb, claude_md_tree, placement resolution, tree unit, report only, INPUTS-INCOMPLETE, computed verdict, sibling blindness, depth invisible per leaf, one home per fact, opt-in phase, RETIRED, lane deleted, shallowest_true_depth re-homed, provenance only, name collision, audit skill hierarchy, hierarchy selector survives, skill_hierarchy_report.py, not the retired one]
      summary: "RETIRED 2026-08-17 -- the lane, its two reference documents, its discover script, its workflow and its contract test are deleted; this record is provenance only. Both justifications for a tree-scale unit are supplied by parent composition in generation-parent-composition.md. `shallowest-true-depth` survived the delete, re-homed into cohesion-principles.md."
      detail: |
        WHY A NEW UNIT RATHER THAN A WIDER SELECTOR. Two properties of the
        existing lanes force it, and both are correct behaviour rather than
        defects to fix in place:
          - SIBLING BLINDNESS. A sibling's CLAUDE.md is not ambient for a
            subtree, so per-subtree coverage rightly re-reports a shared fact
            once per sibling. Only a pass whose subject is the whole tree can
            see both reporters at once and collapse them.
          - DEPTH IS INVISIBLE PER LEAF. Whether a fact belongs at the leaf or at
            a parent cannot be judged from inside the leaf's subject; the
            judgment belongs to a lane whose subject contains the parent.
        WHY NOT COVERAGE. coverage-standards.md's present-content-not-re-audited
        is fail-severity -- coverage judges ABSENT facts only. Hierarchy judges
        the PLACEMENT of present facts, so folding it in breaks coverage's own
        hardest boundary. WHY NOT AN AUDIT LANE. The audit criteria are
        per-document; every hierarchy criterion is a relation BETWEEN documents,
        and an audit has no artifact to render a verdict on when the input is a
        set of proposals.
        THE VERDICT IS COMPUTED, AND THAT IS THE WHOLE POINT. The false pass here
        is a resolution handed 10 of 18 leaf reports treating the other 8 as
        empty candidate sets. So the lane enumerates the leaves ITSELF (a
        caller-supplied list cannot notice what it already forgot), builds a
        per-leaf inventory, and decides the incomplete-input cases in
        hierarchy-detect.js BEFORE any agent dispatch. INPUTS-INCOMPLETE is
        deliberately NOT in the lane record's `verdicts` -- it is what the lane
        reports INSTEAD of a verdict -- and it is tallied apart from both
        affirmative verdicts, the same posture as coverage's DISCOVERY-FAILED
        and review mode's NOT-AUDITED.
        FOUR THINGS ARE DERIVED RATHER THAN TRUSTED, because a schema can require
        a list but cannot express these: the subtraction table (computed from the
        merged facts, so "emitted per source" is true by construction and the
        agent schema carries no subtractions field at all); input accounting
        (every candidate appears in exactly one of destination / rejection /
        unplaceable, checkable only because discover_hierarchy.py assigns each
        candidate a stable id); the downward-only disposition flip; and the
        verdict itself. The unplaceable item schema declares NO destination
        property, so an unplaceable fact cannot be quietly assigned to the root.
        REPORT-ONLY IS A HARD PROPERTY OF THE ENTRY POINT, for three reasons that
        each break concretely: the plan spans lanes with an ordering constraint
        (write the destination before subtracting the source, or a fact exists
        nowhere and nothing greps for an absence); it contains editorial
        rejections a user must overrule per item; and disposition re-judgment is
        a judgment call on the least stable quantity in the chain.
        SCOPE AS SHIPPED: the resolution over persisted reports. The pure
        chain-audit face (extracting facts from written prose with no reports) is
        the harder judgment problem and is not in this lane's contract -- a run
        with no reports and no documents reports INPUTS-INCOMPLETE rather than
        improvising one. The phase is OPT-IN: it is not wired as an implied first
        phase of tree-scale generation, and it changes nothing about CV-3,
        sibling reach, or reachability.
        ONE DESIGN TENSION RESOLVED HERE. The coverage candidate record gains
        `scope` and `sibling_overlap`, and both are OPTIONAL. Requiring coverage
        to emit `scope` would make it read a parent or a sibling -- a read outside
        its own subject, and the very judgment finding 2 above assigns to this
        lane. The fields exist so a judgment a CALLER already made survives into
        the persisted report; hierarchy makes the judgment itself when they are
        absent.

        AMENDMENT -- this record's PREMISE is superseded by
        `the_subject_is_one_directory_not_a_subtree`. Read that record first.
        Both justifications for a tree-scale unit rested on the coverage subject
        being a SUBTREE: sibling blindness (a subtree cannot see its siblings)
        and depth-invisible-per-leaf (a subtree cannot judge whether a fact
        belongs at its parent). Under the settled model a parent's composition
        reads every child CLAUDE.md directly, so the parent SEES both reporters
        and makes the depth judgment itself, with the documents in hand rather
        than from one-line proposals. Both properties this lane existed to
        supply are supplied by the pass that consumes them.
        The `scope` / `sibling_overlap` fields are RETIRED (read-only
        compatibility surface); the criterion that licensed a candidate to name
        an ancestor destination is rewritten as
        `fact-scoped-to-this-directory`, which forbids it. Nothing may
        reintroduce nomination from below.
        What is NOT overturned: the computed-verdict discipline and the
        report-only entry point are sound and worth preserving wherever the
        equivalent judgments live -- an affirmative verdict must still be
        computed from an inventory the pass builds itself rather than asserted,
        and a plan spanning an ordering constraint must still be presented rather
        than applied.
        STATUS: RETIRED 2026-08-17, by owner decision after reviewing the evidence
        above. Deleted: the lane record, the dispatch row, the greeting entry, the
        argument grammar (`hierarchy` verb, `--reports`), the `claude_md_tree`
        composition in audit-framework.yaml, both reference documents
        (hierarchy-standards.md, hierarchy-lane.md), scripts/discover_hierarchy.py,
        workflow/hierarchy-detect.js, and tests/skills-kit/test_hierarchy_lane_contract.py.
        The earlier reading -- "retiring it versus leaving it dormant is a cosmetic
        call that gates nothing" -- was overtaken by a front-door rewrite. Once the
        greeting is rebuilt around the surviving verbs, a lane whose criteria
        describe a retired model stops being dormant and becomes reachable, so the
        hazard this record already named (a caller getting a confident answer built
        on retired assumptions) turns live rather than latent.
        CARRIED OUT BEFORE THE DELETE, and not to be lost again:
          - `shallowest-true-depth` (HR-2), the one criterion hierarchy-standards.md
            itself said "remains sound IN SUBSTANCE", is re-homed as
            `shallowest_true_depth` in references/cohesion-principles.md under
            `principles_applied_to_placement`, carrying the wording test and the
            never-nominated-from-below rule.
            references/lanes/generation-parent-composition.md cites it there; that
            step previously cited hierarchy-standards.md:78-92,
            which would have become a dangling reference.
          - The computed-verdict discipline and the report-only entry point are
            sound independent of the retired model. They live on in the coverage
            lane (DISCOVERY-FAILED computed from a self-built inventory) and must
            not be regressed.
        NOT deleted: `walk_tree`. It lives in discover_coverage.py and
        discover_composition.py still consumes it; only discover_hierarchy.py's
        consumption went away. The two test classes that exercised it through the
        hierarchy module were re-pointed at discover_coverage.py rather than dropped.
        NOT THIS, and the name collision is a trap: `audit skill hierarchy` is a
        DIFFERENT capability that survives untouched. It is a selector on the
        audit_skill lane that renders an HTML report of the SKILL.md corpus,
        backed by scripts/skill_hierarchy_report.py and dispatched through
        scripts/report.py's `hierarchy` subcommand (REPORT_TYPES), documented in
        references/skill-domain/report-usage.md and scripts.md. What retired here
        is the `hierarchy` VERB over a claude_md_tree -- placement resolution
        across a CLAUDE.md tree. The two share only a word. references/operator-guide.md's
        Selector bullet (Argument grammar) advertising `roster` / `hierarchy` under `audit skill` is therefore
        CORRECT, not a dangling reference to this retirement; deleting it would
        remove the only advertisement of a working feature. Check scripts/ before
        concluding otherwise.
      origin: |
        Surface: tree-scale CLAUDE.md work was being done by hand-rolled merge
        plans, with the depth and de-duplication judgments living in a
        caller-side brief rather than in any lane. Finding: the two candidate
        analyses (merge/promotion resolution over proposals, and chain
        de-duplication over written documents) are ONE analysis, because a
        written fact is a candidate whose current location is its proposed
        destination -- and a real tree mid-work is mixed. Follow-up: the criteria
        seam (hierarchy-detect.js refuses without refs.criteria) and the
        computed-verdict refusal above.
      added: "2026-08-10"
    - id: the_subject_is_one_directory_not_a_subtree
      keywords: [non-recursive subject, direct code files, one directory, not a subtree, child claude.md as input, hoisting at the parent, no nomination from below, bottom-up order, regenerating commits to descendants, vcs ignore exclusion, task folder claude.md, scope in the sentence, fact-scoped-to-this-directory, promotion retired, unit mismatch]
      summary: A coverage subject is ONE DIRECTORY'S OWN DIRECT code files, never a subtree. A parent gets its content by reading its children's finished CLAUDE.md files and hoisting what a wording test licenses at its depth -- placement is never nominated from below. This SUPERSEDES the promotion machinery (`scope`, `sibling_overlap`, an assessment naming an ancestor destination).
      detail: |
        THE DEFECT THAT FORCED IT. Three components each defined "a code
        directory" differently, and nothing reconciled them: coverage's subject
        was a whole subtree RECURSIVELY (`discover_coverage.py <dir>` on a
        directory with 4 direct files reported 125); the hierarchy lane's leaf
        was a directory DIRECTLY holding code; and a campaign's hand-kept ledger
        used a third definition. So a directory holding code AND code-bearing
        descendants could not produce a per-leaf report without re-reading its
        subtree and duplicating every descendant's facts -- and any
        de-duplication downstream then compared facts against copies of
        themselves.

        THE RESOLUTION IS A NEW MODEL, NOT A PATCH TO EITHER UNIT. Both
        candidate patches were rejected. Narrowing the leaf definition left
        coverage still recursive. Making the subject non-recursive ALONE loses
        content, because a parent's own scope then has no source. The owner's
        model supplies the missing input: composing D reads D's direct code PLUS
        every child CLAUDE.md. That second input is what makes the non-recursive
        subject lossless rather than merely narrower, and it is the load-bearing
        part -- omit it and the model is strictly worse than what it replaced.

        WHY PLACEMENT MOVED TO THE PARENT. The retired criterion invited an
        assessment to name a destination above itself, which it cannot justify:
        it read only its own directory, so it cannot know whether the fact holds
        of code it never opened. Hoisting happens where the evidence is -- the
        parent, comparing documents it has actually read. A fact found in a
        child's document hoists when the wording test licenses it at the
        parent's depth, whether one child stated it or many. This also
        removes an inference the resolver was making from one-line facts without
        access to the evidence behind them.

        WORDING AND SHARED CAUSE ARE THE TESTS; THERE IS NO SEPARATE REPETITION
        TRIGGER. This record used to gate a hoist on repetition first and treat
        wording as a second check. That trigger was dropped by owner decision on 2026-08-12,
        because this same record already conceded the gap it left open: "a fact
        true of every child that only one child noticed never triggers at all"
        -- and that concession is the evidence the decision acts on, not a new
        observation. The failure direction the old trigger guarded against is
        still real and still governs the test: a fact in 2 of 20 children
        hoisted verbatim becomes ambient for 18 directories it does not govern.
        The resolution is that a hoisted fact must be WORDED so it is true as
        stated at its new depth, usually by naming its subjects ("Tools and
        stack-traces both ..."), and the children must share the cited cause
        behind that wording (`common_cause_gate` in
        `references/cohesion-principles.md`). Scope lives in the sentence, not
        in a separate mechanism, but the sentence alone is not sufficient. The
        escape clause -- it stays in the children when no such wording exists
        short of a list of exceptions -- protects the observed case of a
        mirrored-directory rule whose honest wording at the parent would
        enumerate fifteen exclusions.

        ORDERING IS A HARD DEPENDENCY, WITH TWO CONSEQUENCES THAT MUST BE STATED.
        Bottom-up: regenerating D commits to regenerating every descendant first.
        So a root regeneration is a whole-corpus operation -- there is no cheap
        root refresh -- and a STALE child document silently corrupts its parent.

        EXCLUSION IS BY THE PROJECT'S VCS, and it is not cosmetic. Reading every
        child CLAUDE.md unconditionally otherwise ingests documents that are not
        directory guidance at all: a task folder's CLAUDE.md is about a piece of
        WORK. Detecting what the VCS ignores answers that mechanically instead of
        asking, which is the preferred shape for an observable fact.

        COMPATIBILITY. `destination` is pinned to the subject directory --
        degenerate, kept so reports written before this model stay loadable.
        `scope` and `sibling_overlap` are read-only for the same reason and must
        not be emitted or reintroduced under another name.
      origin: |
        Surface: applying the coverage -> generation chain to a real corpus, a
        hierarchy run could not satisfy its own input inventory for any directory
        holding both code and code-bearing descendants. Finding: the two lanes
        disagreed about what a directory is, and the ledger supplied a third
        definition; the recursive subject was the root cause rather than the
        inventory check. Follow-up: `applies_to: code_subtree` and the lane id
        `coverage_code_subtree` were imprecise names for a single-directory
        subject, and the rename was deliberately not bundled with this change,
        because it touches the dispatch table, the framework registry, the lane
        records and their tests, and a partial rename is the worse failure. It
        landed as its own change: skills-kit 0.86.0 renamed `code_subtree` to
        `code_directory` and `coverage_code_subtree` to
        `coverage_code_directory`. The lane id is retired outright; the
        composition id keeps `code_subtree` as a deprecated `applies_to:` alias
        that `standards_resolve.py` normalises to `code_directory`; both
        spellings are rejected with `StandardsConfigError` for an authored set
        (skills-kit 0.87.0), because the coverage lane does not read the
        resolved `standards` map and accepting the file would ignore it. The files
        named for the OUTPUT (`coverage-lane.md`, `coverage-standards.md`,
        `discover_coverage.py`, `coverage-detect.js`) kept their names.
        `code_directory` is a near-neighbour of the CD "code-directory
        dimension" in `claude-md-standards.md`, which classifies a CLAUDE.md's
        KIND rather than naming a directory subject; do not conflate them.
      added: "2026-08-11"
    - id: verification_is_a_stage_not_a_prompt_clause
      keywords: [refutation stage, verifier, generator with no verifier, self-verification, verified absent unearned, truth not value, refutation posture, counterexample required, unreturned verification, verbatim quote, invented criterion, promotion gate, unshipped filter drifts]
      summary: Semantic criteria enforced by the agent that proposed the candidates are not enforced. Verification is a pipeline STAGE in fresh context, its scope is TRUTH ONLY, and it may delete a candidate only on a named counterexample -- all three are measured constraints, not preferences.
      detail: |
        THE DEFECT. The lane enforced every FORM property after the agent
        returned (subject identity, anchor membership, destination, the verdict
        rule) and every SEMANTIC property -- the truth of the fact included --
        only inside the proposing agent's own context. Advanced depth's
        "verification pass" was three lines of the batch prompt, executed by the
        agent that had just committed to the candidates, and the standards doc
        nonetheless stamped that output "verified absent". A generator with no
        verifier, advertising verifier-grade semantics.

        WHY A SELF-CHECK CANNOT SUBSTITUTE. The dominant real failure is a true
        observation carrying one over-reaching clause -- a universal quantifier,
        an ordering claim, an exclusivity claim -- and an agent does not go
        hunting counterexamples to the pattern it just abstracted. The mechanical
        layer cannot catch it either: a false universal is perfectly anchored, so
        isolationViolations and unanchored both read zero on a run full of them.

        THE SCOPE CONSTRAINT IS THE LOAD-BEARING PART, AND IT IS MEASURED. An
        improvised filter over a real corpus ran four checks; two tested TRUTH
        (universal quantifiers, ordering) and two re-judged ADMISSION VALUE
        (where the evidence lives, whether commentary at the site already carried
        it). Re-judged blind against these criteria alone, the truth checks
        largely held -- 33% and 50% of their rejections overturned -- while the
        value checks COLLAPSED, at 76% and 67%. Refutation is a posture that
        finds what it is pointed at: pointed at truth it corrects the record,
        pointed at value it manufactures rejections. So the stage deletes only
        for falsity, and every other criterion stays with the assessment, judged
        once. A future change that lets the verifier weigh whether a fact earns
        its cost is not an improvement, it is the measured failure.

        TWO REFUSALS, both pinned by tests, both cases where doing nothing is
        correct and doing something looks helpful:
          - A FALSIFIED verdict with no counterexample is DISCARDED and the
            candidate kept. A verdict that cannot point at the contradiction is
            not evidence, and deleting on it is the same unaccountable rejection
            the stage exists to replace.
          - A subject whose verification never returned KEEPS its candidates and
            says so. Silently dropping them would let an infrastructure failure
            read as a clean directory -- the confusion between "nobody checked"
            and "nothing found" that DISCOVERY-FAILED exists to prevent upstream.

        THE VERBATIM-QUOTE FIELD IS THE CHEAP GENERAL LESSON. Every verdict
        carries a verbatim quote from the criteria document for any rule it
        invoked. On the corpus run that motivated this work, one filter enforced
        a rule the criteria do not contain and that CV-1's own ADMIT example
        contradicts ("evidence outside the directory fails the evidence floor
        even when the fact is true"); it produced 25 rejections of which 19 were
        wrong, and 68 of 81 rejections overall were recorded under the filter's
        own vocabulary rather than any named criterion. Requiring the quote makes
        that separable from the record afterwards instead of only by re-reading a
        brief nobody kept. Apply it to any judging stage this plugin ships.

        THE THIRD INSTANCE OF THE UNSHIPPED-COMPONENT LESSON. Both corpus-scale
        runs had to build the promotion filter themselves because the plugin
        shipped none, and both drifted. This is the same failure the
        verbatim-criteria guardrail and the discovery scripts each fixed at their
        own seam: work that happens outside a shipped component detaches from the
        criteria, and the drift is invisible from inside a run. The filter was
        the last piece of the chain with no home.

        WHAT WAS CONSIDERED AND REJECTED. A typed `counterparts` field letting a
        fact cite evidence outside its subject was designed and NOT built. The
        argument for it was that CV-1 admits "a local obligation whose
        counterpart lives elsewhere" while anchor membership requires every
        citation to name a file in the subject, so the flagship class ships with
        anchors that do not support it. The tension is real in principle and its
        measured cost was ZERO: every rejection in that class was either the
        invented rule above or an unrelated failure, and a criteria-only gate
        admitted such facts on in-list anchors without difficulty. Do not
        rebuild it on the original argument; it needs new evidence.
      origin: |
        Surface: taking one root of a corpus run end to end through promotion
        yielded 8 survivors from 125 candidates, which read as a lane precision
        problem. Finding: a blind re-judgment of all 89 promoted candidates
        against the shipped criteria admitted 58% of the rejections, so the
        figure measured the lane composed with an improvised gate rather than the
        lane -- the true end-to-end yield was roughly six times the reported one.
        The defect ranking inverted: the unshipped gate was the largest error
        source, the missing verifier the second, and the evidence-model
        contradiction had no measured cost at all. Follow-up: the A/B against the
        in-prompt pass, and a second root end to end -- every number here comes
        from ONE root, which is a skills and tooling tree rather than the
        application code the corpus is mostly made of.
      added: "2026-08-24"
    - id: coverage_depth_asks_rather_than_defaults
      keywords: [basic advanced, analysis depth, intent gate, AskUserQuestion, extreme experience, default disclosure, verdict carries the mode, one dial not two]
      summary: Coverage depth is one dial with two operating points (basic / advanced). When the invocation expresses no depth the intent gate ASKS via AskUserQuestion rather than defaulting -- the rare case where prompting beats a sensible default, because both directions of a silent wrong choice are expensive and invisible.
      detail: |
        The dial moves READ DEPTH and PASS COUNT together: basic is a bounded
        sampled read with a single assessment pass; advanced reads every source
        file completely and adds an invariant-discovery pass before assessment
        and a verification pass after it. Depth and passes are genuinely two
        axes and were deliberately collapsed into one flag -- a caller wanting
        only recall or only precision still gets both, which is worse
        conceptually and better ergonomically.
        Calibration, not quality, names the levels: basic is what a Claude Code
        power user should expect from a routine invocation; advanced is "give me
        the full experience", the shape the generation method itself ran.
        WHY IT ASKS. Defaulting silently is wrong in both directions and the user
        cannot see either error as it happens: choosing advanced opts them into
        an extreme, expensive run they never requested, and choosing basic hands
        someone who wanted exhaustive treatment a bounded sample whose
        COVERAGE-ASSESSED they may read as "verified absent". A prompt costs real
        UX and is justified here by that asymmetry, not by a general preference
        for asking. An explicit flag still runs silently, and a non-interactive
        dispatch takes basic and DISCLOSES it in keyword form (defaults:
        depth=basic) -- disclosure being the fallback for the interactive case,
        since a disclosed default is correctable only after the expensive run.
        CONSEQUENCE FOR THE VERDICT. COVERAGE-ASSESSED means "not found within
        budget" under basic and "verified absent" under advanced, so the report
        must carry the mode; a verdict printed without it is ambiguous.
        AMENDMENT -- "a verification pass after it" was, when this record was
        written, three lines of the assessing agent's own batch prompt, and the
        word "verified" in the paragraph above was therefore unearned. See
        `verification_is_a_stage_not_a_prompt_clause`. The dial description
        stands; what changed is that the pass it names is a separate stage
        the lane runs (2026-08-24), and it can be absent even at advanced depth.
      origin: |
        Surface: authoring the criteria required settling evidence depth, which
        md-domain-coverage-gaps.md left as a blocking open question with unknown
        relative recall between the alternatives. Finding: the owner reframed
        depth as a parameter rather than a fixed criterion, then ruled that the
        gate should ask rather than default because the default risked opting a
        user into an extreme experience. Follow-up: an earlier "flag only,
        default basic" ruling is SUPERSEDED by this record -- the flag still
        wins, but silence prompts instead of defaulting.
      added: "2026-08-08"
    - id: author_and_generate_split_on_provenance
      keywords: [author verb, generate verb, input provenance, user supplied, coverage fed, re-checkable, four verbs, why generate is claude-md only, producing lane shared, auditable content]
      summary: AUTHOR and GENERATE are separate verbs distinguished by INPUT PROVENANCE, not by output. Author takes user-supplied content; generate takes analyze-produced coverage, so its claims carry evidence a later run can re-derive. That is also why generate is claude-md-only.
      detail: |
        The owner's distinction, and the reason it is not cosmetic: content the
        user feeds in is NOT inherently auditable -- there is no source to
        re-read -- while coverage produced by analysis is, because every
        candidate carries `file:line` anchors. So the two producing paths make
        different PROMISES about the document, even though they run the same five
        steps and answer to the same standards doc. A single `generate` verb
        covering both silently overstated the weaker case.
        CONSEQUENCE 1 -- `generate` is `claude-md`-only. Nothing analyzes a
        codebase and emits skill or project-doc candidates, so there is no
        coverage to generate those from; they are AUTHORED. The former
        generate_skill / generate_project_doc lanes were renamed rather than
        deleted, and "generate a new skill" is kept as an author_skill
        invocation_phrasing on purpose: a user's word is intent, not a lane
        selector. If an analysis is ever built for those artifacts they gain a
        generate lane; until then nothing may improvise a coverage input.
        CONSEQUENCE 2 -- one procedure, two verbs. generation-lane.md serves
        both, because splitting it would duplicate confirm/place/apply/shape/
        validate for a difference that lives entirely in the intake. Only the
        coverage intake and the regeneration gate are generate-specific.
        CONSEQUENCE 3 -- audit gains a second possible depth. An authored
        document can only be audited against its STANDARDS; a generated one can
        additionally be checked against its SOURCE. That deeper audit is NOT
        built -- the distinction is recorded in the standards, and a provenance
        verifier is a flagged follow-up, not a shipped capability. Do not read
        the verb split as implying it exists.
      origin: |
        Surface: the bare /md-domain greeting listed five audit entries and no
        producing entry, and a user who wanted to generate had nothing to point
        at. Finding: pursuing that gap, the owner rejected folding user-fed
        writing into `generate` on the ground that "the information being fed in
        is not inherently auditable, while coverage produced by analysis is".
        Follow-up: the audit-against-source depth in consequence 3.
      added: "2026-08-17"
    - id: producing_verbs_are_offered_not_footnoted
      keywords: [greeting, menu, generate not listed, deliberately omits, falsified, type-first menu, capability-first menu, verbs then targets, document types, do not re-collapse, discoverability]
      summary: The greeting names authoring and generation as first-class capabilities. An earlier revision omitted them on the reasoning that nobody arrives wanting to "run generate"; a user did, which falsified it. Do not re-collapse them into a footnote. The LAYOUT went type-first (2026-08-17) and then capability-first (0.57.1, same day) -- see the amendment; only the do-not-footnote rule is invariant.
      detail: |
        The retired text was a documented deliberate omission, which is why it
        survived: SKILL.md carried it under "Three things the greeting
        deliberately omits", reasoning that "nobody arrives wanting to run
        generate -- they arrive wanting a document written". A single
        counterexample refutes a claim of that shape, and one arrived. The
        producing verbs appear per artifact and references/operator-guide.md's
        bare-invocation greeting carries a do-not-re-collapse note pointing here.
        THE MENU WENT TYPE-FIRST, by owner direction: group by the DOCUMENT TYPE
        being worked on (skills / CLAUDE.md / project docs / across-all), then
        list what can be done to that type. The shape it replaced was verb-first
        and widest-first, which reads well only if you already know the verb set
        -- the exact thing a first-time user does not have.

        AMENDMENT 0.57.1 (2026-08-17, same day, owner-reviewed against the
        rendered menu) -- THE LAYOUT IS CAPABILITY-FIRST (0.57.1): one line per verb,
        then one line per target naming which verbs apply to it, then a short
        example list covering each verb and each target without attempting full
        coverage. Type-first was right to reject verb-first-and-widest-first, but
        it solved the wrong half: repeating the verbs under every type made the
        menu long and still never stated the verb SET anywhere, so a reader
        assembled it by induction across four groups. Naming the four verbs once,
        up front, is what actually gives a first-time reader the vocabulary
        type-first was reaching for.
        THREE THINGS THE CAPABILITY-FIRST SHAPE MUST KEEP, each load-bearing:
          - The per-target verb list, because the matrix is NOT full. `generate`
            is claude-md-only and `references` is audit-only; a bare target list
            implies a completeness that would generate wrong requests.
          - Regeneration as ONE sentence at the foot, not a menu entry. The owner
            ruled it "really just a short-cut for generate over a file that is
            already authored", and it is not a separate thing to pick -- but the
            never-deletes behaviour stays stated, because it is the safety catch
            on the only path that overwrites hand-written prose. (That catch was
            originally propose-markings-first; it is the Unverified-section
            sort, which protects the same prose without a pre-write gate.)
          - `author`, never `write`, as the verb word in examples (owner's
            alignment); "write" survives only inside plain descriptions.
        The canonical analysis names are COMPOSED (verb + artifact) rather
        than read off a right-hand column; references/operator-guide.md states that where the column
        pointer used to be.
        WHAT REMAINS DELIBERATELY OMITTED, and why these are not the same
        mistake: narrow selectors (a single file, `list`, `--density`) are
        refinements WITHIN a chosen verb, not entry points; review mode and the
        skill roster are withheld because offering them would MISROUTE -- review
        belongs to the code-review skills' front door, and an inventory renders
        no verdict so it is not an audit. Those are routing arguments, not
        rare-intent arguments, so the falsification above does not touch them.
      origin: |
        Surface: a user invoked /md-domain bare, saw no generate entry, and asked
        whether the skill was written correctly. Finding: the omission was
        deliberate and documented, and its stated rationale was false as written.
        Follow-up: the type-first menu shape, and the do-not-re-collapse note in
        SKILL.md.
      added: "2026-08-17"
    - id: analyze_is_the_verb_coverage_is_the_output
      keywords: [analyze verb, coverage noun, rename, coverage_code_directory, coverage_code_subtree, code_subtree, legacy identifier, named for output, no coverage verb, partial rename avoided]
      summary: The verb formerly called `coverage` is `analyze`; `coverage` is retained as the name of what it PRODUCES. Every file and id keeping the word coverage is named for the output, so no file rename was needed and none should be done later.
      detail: |
        The owner's framing: `analyze` describes what you DO to produce coverage,
        and coverage is the artifact. So the rename touches the dispatch surface
        only -- the verb token in the table, grammar, greeting and the lane
        record's `verb:` field. `coverage-lane.md`, `coverage-standards.md`,
        `discover_coverage.py` and `coverage-detect.js` keep their names because
        each is named for the output. (At the time of the verb change the lane id
        and the `code_subtree` composition were also left alone; both were
        renamed later, see below.)
        THAT CONTAINMENT WAS THE POINT. A sweeping rename would have touched the
        framework registry, the discover scripts, the workflow and their tests --
        and `the_subject_is_one_directory_not_a_subtree` already warns that a
        PARTIAL rename is the worse failure. Naming the files for the output
        makes the full rename unnecessary rather than merely deferred.
        The rename that was deferred at the time was a different one: `code_subtree`
        was imprecise for a single-directory subject. It landed separately as
        `code_directory` (lane id `coverage_code_directory`), recorded in
        `the_subject_is_one_directory_not_a_subtree`; the output-named files
        still keep their names.
      origin: |
        Surface: the verb `coverage` named a noun, which made "run coverage then
        generate" read as two nouns rather than a verb chain. Finding: the owner
        chose `analyze` as the verb and directed that coverage remain the output
        noun. Follow-up: none -- the file names are correct as they stand.
      added: "2026-08-17"
    - id: new_lane_records_extend_the_registry_test
      keywords: [new lane, dispatch table row, registry integrity, test_domain_members_resolve, lane roster, scalar axis check, three-phrasing minimum, generalize assertions]
      summary: Adding a lane record to md-domain's dispatch table requires extending tests/skills-kit/test_domain_members_resolve.py -- add the lane to the EXPECTED_LANES / GENERATE_LANES / ANALYZE_LANES rosters its assertions are driven by, and add the new dispatch-table row to test_markdown_table_matches_the_lane_records.
      detail: |
        Preserve every invariant the registry test enforces: the scalar subject
        axis, the three-phrasing minimum, a non-empty change driver, and bound
        path resolution. Add each lane to the verb-specific roster that applies.
      origin: Registry-test generalization, 2026-09-06.
      added: "2026-09-06"
    - id: regeneration_retention_authority
      keywords: [regeneration, retention authority, section 6.4, step 4 guard, unverifiable fact, loss-free deletion]
      summary: Regeneration retention is governed by claude-md-standards.md section 6.4; Step 4's summarize-and-reference guard applies on top of that authority.
      detail: |
        An earlier revision of the generation-lane paragraph said the preservation half of regeneration
        "is already carried by the summarize-and-reference rule and its loss-free-deletion
        guard in Step 4". That was too weak to carry the weight: those rules govern
        whether a RESTATEMENT loses value, not whether an unverifiable fact survives a
        rewrite at all. Section 6.4 is the authority; Step 4's guard still applies on
        top of it.
      origin: Generation-lane provenance relocated from the producing procedure during the SR-4 remediation.
      added: "2026-09-07"
    - id: tree_scale_generation_has_a_lane
      keywords: [tree-scale generation, fan-out machinery, single-document generation, generation lane, workflow lane]
      summary: Tree-scale generation has a dedicated lane because its runs require ordering and coordination; single-document generation still needs no lane.
      detail: |
        An earlier revision of the generation-lane paragraph stated that the verb "has no fan-out
        machinery and gains none: no Workflow lanes ... New generation machinery would be
        new scope." That was the correct call while the only known consumer was a
        single-document request; it was overturned deliberately once tree-scale
        generation became a real workload. Single-document generation is unaffected and
        still needs no lane.
      origin: Generation-lane provenance relocated from the producing procedure during the SR-4 remediation.
      added: "2026-09-07"
    - id: detect_lanes_take_a_configured_route_not_a_pinned_model
      keywords: [detect lane model, lane_models, lane_route, codex bridge, drop incompatible, luna, adapter seam, md-audit-evidence-pack, configurable model, in-process prompt build]
      summary: Lane model and effort come from the lane_models slot (see the lane_models convention in ../../CLAUDE.md); this supersedes the pinned detect-lane rule (2026-10-02).
      detail: |
        Mechanism: references/lanes/audit-lane-models.md, "Lane models". The design
        record for the md-audit-evidence-pack adapter seam lives in the
        plugins-kit repo's own planning tree
        (docs/planning/adapters/adapter-design.md), outside this plugin's
        shipped surface. The adapter is still enforced in emit_audit_jobs.py;
        detect lanes still never reach an adapter-admitted endpoint, because
        they run only core ids and codex harness entries (the codex route,
        2026-11-25).
        Rulings and scope answers: see the lane_models convention in ../../CLAUDE.md.
      origin: |
        Original (2026-09-06): audit-lane.md cited the adapter design record
        by a repo-root docs/planning path (OP-1); the pointer moved here.
        Amended 2026-10-02 by the user's rulings quoted in the lane_models
        convention of ../../CLAUDE.md, which replaced the pinned opus/high
        detect lanes with the lane_models slot.
      added: "2026-09-06"
      updated: "2026-10-02"
    - id: render_is_a_fifth_verb_with_one_command_lane
      keywords: [render verb, material command, fifth verb, command lane, not an audit, no fifth skill, routed through md-domain, skill as prompt text, render_skill, usage error outside verdicts, budget is the users]
      summary: The verb render is a fifth dispatch verb over the artifact skill. It has one lane (render_skill) that runs the material command and writes nothing. It is not an audit, checking a skill stays with `audit skill`, and the owner routed it through md-domain instead of a separate skill.
      detail: |
        The owner asked for a command that prints skills as prompt text, then ruled
        that it be routed through md-domain ("The skill should be routed through
        mf domain", the owner's typing of md-domain) rather than shipped as a fifth
        skill. So the roster stays four skills, the trigger description gained
        "rendering a skill prompt" within the 160-character rule, and the verb is a
        lane: a record in references/operator-guide.md's lanes block, a dispatch-table row, the
        argument grammar, the greeting and references/lanes/render-lane.md.
        Four facts decide the shape.
        - It is not an audit. Render judges nothing, so it has no standards doc, no
          NOT-AUDITED or DIFF-CLEAN verdict and no bound workflow, which is what the
          registry test requires of audit lanes only. The dispatch sentence says
          render loads its procedure alone.
        - The lane's verdicts are the command's four outcomes of a run, one to one
          with `skills_kit_lib.material.OUTCOMES`: RENDERED, REFUSED, UNAVAILABLE,
          OVER-BUDGET. Exit 2, a malformed command line, is deliberately outside
          them: it decides nothing about the skill, so the procedure tells Claude to
          correct the line and run again and reports no verdict.
        - Checking, validating and auditing a skill stay with `audit skill`. No
          render phrasing uses those words, and a REFUSED verdict that comes from a
          frontmatter failure points the user at the audit.
        - The budget is the user's. The command has no default and the procedure
          tells Claude to ask when a request names none.
        The command calls bootstrap's skill-material library through
        skills_kit_lib/material.py, the same binding the strict frontmatter mode
        uses. Tests that keep this shape from drifting compare the instruction text
        with the code: tests/skills-kit/test_md_domain_render_lane.py.
      origin: |
        Surface: the skills-kit command for the skill-material library needed a
        route a plain request reaches. Finding: the owner ruled it goes through
        md-domain, which forced the verb, lane and description changes above.
        Follow-up: none.
      added: "2026-09-30"
    - id: repeat_invoked_skills_are_technique_wrappers
      keywords: [technique-wrapper, repeat invocation, context duplication, skill fires repeatedly, stub skill, procedure in references, one-step technique, Stop hook nudge, skill body re-injected, CRP-fail split exception]
      summary: A skill expected to fire more than once per session declares skill-type technique-wrapper -- a short prose SKILL.md whose one numbered step reads a procedure document in references/ -- because each Skill call re-injects the whole body while a reference Read can be skipped when its text is already in context. skill-standards 3.3 holds the rule and its criterion; section 6 holds the type contract.
      detail: |
        Each Skill invocation appends the full SKILL.md to the context and
        nothing removes earlier copies, so a skill that hooks or nudges re-invoke
        costs its body once per firing. A reference is loaded by a Read the agent
        chooses to make and can skip. The first design kept ordered steps in the
        body and moved only consulted content out; the owner then asked for the
        technique itself to move, naming the result a technique-wrapper skill,
        and asked for it to be a type of its own ("call it technique-wrapper"),
        because the header technique-skill named a contract the file does not
        carry. The registry gained technique_wrapper (an
        optional block with a required `procedure` path) and three legacy rows
        (wrapper-ordered-step, wrapper-procedure-cited, wrapper-max-lines, the
        last tunable through the built-in wrapper_max_lines threshold). The stub
        is plain prose with one numbered step and no YAML contract block, at the
        owner's request ("skip the whole yaml structure thing"); audit takes the
        legacy-markdown route for it, so the missing block is judgment-required
        and never a FAIL. Body heuristics never score the type: only the
        declaration decides, because a short numbered stub that cites references/
        is also what an ordinary technique skill looks like.
        The cost, stated in 3.3: the procedure in a reference loses the schema's
        mechanical step validation (it is audited as a skill reference document,
        section 10), and the first firing pays one extra Read. 3.1's CRP-fail
        anti-pattern is not contradicted -- its cost model assumes one invocation.
        Not built: a mechanical criterion that flags a repeat-invoked skill whose
        body is not a wrapper. The criterion in 3.3 is judgment.
      origin: |
        Surface: presence-kit's Stop hook re-invoked the recap and afk skills
        across a session, and a count showed one copy of the skill body per
        invocation. Finding: the owner asked for repeat-invoked skills to hold
        minimal context, first as content-in-references, then as procedure-in-
        references, then as its own type. Follow-up: none; presence-kit's recap,
        afk and autonomous all declare the type.
      added: "2026-10-20"
    - id: example_verification_failure_modes_origin
      keywords: [example verification, verbatim examples, wrapper-script chain, cwd-dependent invocation, fix-up-redirectors, provenance]
      summary: The two worked failure modes in references/skill-domain/example-verification.md are real shipped bugs; this record holds their origin, relocated from that reference during the SR-4 remediation.
      detail: |
        The failure modes themselves (argument-passing through a wrapper-script
        chain, and an environment-resolution claim that depended on cwd) stay in
        references/skill-domain/example-verification.md. Only the incident origin
        and fix versions live here.
      origin: |
        Surfaced 2026-05-05 across two distinct unreal-kit fix-up-redirectors examples; both fixed in 0.9.3 / 0.9.4 respectively.
      added: "2026-12-18"
    - id: not_found_in_searched_roots_origin
      keywords: [does not exist, not found in searched roots, verify-cpp, disable-model-invocation, recurring defect class, references standards, provenance]
      summary: Why references-standards.md requires "not found in the roots searched" phrasing instead of "does not exist"; this record holds the incident origin, relocated from that standard during the SR-4 remediation.
      detail: |
        The rule itself (report only that a reference was not found in the
        roots searched, naming those roots) stays in
        references/standards/references-standards.md. Only the incident and the
        reason the phrasing is a standard live here.
      origin: |
        An audit once declared `/verify-cpp` fictional; the skill was real,
        living in a plugin and hidden from the session roster by
        `disable-model-invocation: true`. The tool later built to prevent that
        reproduced the same claim. This is a recurring defect class, so the
        phrasing is a standard rather than a style preference.
      added: "2026-12-18"
```

## configuring-standards.md: source of truth

The rule-id catalog and threshold table in `references/configuring-standards.md`
are generated; do not edit the marked region by hand. Their sources are
`skills_kit_lib/rule_catalog.py`, the built-in `THRESHOLDS` in
`skills_kit_lib/audit.py`, and the shipped
`../../skills_kit_lib/defaults/standards/SKILL-standards.md`,
`../../skills_kit_lib/defaults/standards/SKILL-legacy-standards.md` and
`../../skills_kit_lib/defaults/standards/CLAUDE-md-standards.md`.

## Skill hierarchy report history

The hierarchy renderer (`render_html(corpus)`) has sat in
`skills-kit/skills/md-domain/scripts/skill_hierarchy_report.py`, invoked via the
`hierarchy` subcommand, since skills-kit v0.7.0.

The `skill-report` slash command from 0.6.x has been retired -- both reports moved under the skill-audit lane (the `audit_skill` lane) because the namespace covers analysis broadly (single-skill audits, corpus-wide reports, future auto-fixes); skill-audit's own slash command was later collapsed into the `/md-audit` front door, and that front door dissolved in turn into `/md-domain audit skill` at the phase-3 restructure.

## When this taxonomy needs to grow

The taxonomy is categories A-K in `references/references-finding-categories.md`; "this taxonomy" and "here" below mean that document. A new category is added to that document in a follow-up.

If a finding lands in category K (unclassified) and the user's chosen strategy generalizes, propose a new category. Criteria for adding:

- The detection signal is recognizable from the scanner's report line plus the text immediately around the cited line.
- The remediation can be expressed as a default that applies to the majority of instances in the new category.
- The category is **mutually exclusive** with A-J. If a finding can fit two existing categories, refine the detection signal of one of them rather than adding a new one.

The taxonomy is closed-world only for the scanner's detection capabilities. As the scanner gains the ability to detect new kinds of staleness (e.g. broken file paths, dead URLs, orphaned references in `Skill: { name: ... }` blocks the regex does not match), new categories will be added here.
