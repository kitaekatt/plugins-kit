"""Contract pins for the coverage verb's detect lane and procedure.

Coverage is the discovery phase of generation -- still REPORT-ONLY, still not an
audit lane. Several of its
properties are load-bearing in a way that is invisible at a glance, and each has
a specific way of silently regressing:

  * It must never emit COMPLIANT / NON-COMPLIANT. Those belong to the document
    lanes and answer a different question; conflating them is the exact misread
    the whole capability exists to correct.
  * It must take its model and effort from args.laneModels and never inherit
    them. A coverage run normally has ONE subject, and the audit lane's
    single-subject shortcut runs inline at whatever model the session happens to
    be on -- so a lane without a route silently drops tier in the common case
    rather than the rare one.
  * It must have NO remediate lane. Report-only is what keeps the discovery phase
    cheap; a remediate lane would drag in the remediate route and the generator,
    which assumes per-file edits and applied/skipped/failed results.
  * It must REFUSE to run when the authored criteria path is missing rather than
    improvising. An invented predicate reproduces the hazard sweep two
    adversarial reviews rejected -- and it would look like it was working.

Workflow lane assertions are text-level because the script uses top-level
`return` and runtime-injected `agent()` / `parallel()`. The Python generator's
ownership guard loads its actual remediation registry and targets.
"""

import importlib.util
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MD_DOMAIN = REPO_ROOT / "plugins" / "skills-kit" / "skills" / "md-domain"
DETECT = MD_DOMAIN / "workflow" / "coverage-detect.js"
LANE = MD_DOMAIN / "references" / "lanes" / "coverage-lane.md"
DISCOVER = MD_DOMAIN / "scripts" / "discover_coverage.py"
STANDARDS = MD_DOMAIN / "references" / "standards" / "coverage-standards.md"


def _detect() -> str:
    return DETECT.read_text(encoding="utf-8")


def _lane() -> str:
    return LANE.read_text(encoding="utf-8")


def _lane_prompt_body() -> str:
    """Just the batch brief builder, excluding the file header.

    Several contract phrases appear in BOTH the header comment and the prompt;
    asserting over the whole file cannot tell the two apart. The builder is
    `batchPrompt`: it states the shared rules once and fences the per-subject
    material after them. It ends where batch construction begins.
    """
    src = _detect()
    return src[src.index("const batchPrompt"):src.index("const hasUnknownExtensions")]


class TestArtifactsExist:
    def test_detect_lane_exists(self):
        assert DETECT.is_file()

    def test_procedure_exists(self):
        assert LANE.is_file()

    def test_discover_script_exists(self):
        assert DISCOVER.is_file()

    def test_no_remediate_lane(self):
        """Report-only: a remediate lane would be fictitious and costly."""
        assert not (MD_DOMAIN / "workflow" / "coverage-remediate.js").exists()

    def test_generator_does_not_own_a_coverage_lane(self):
        """Mechanical coverage prose does not register a remediation lane."""
        path = REPO_ROOT / "plugins" / "skills-kit" / "scripts" / "gen_workflow_js.py"
        spec = importlib.util.spec_from_file_location("coverage_contract_generator", path)
        assert spec is not None and spec.loader is not None
        generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generator)

        # main() checks and writes the targets derived from REMEDIATE_FRAGMENTS.
        targets = generator.remediate_targets()
        # The CURRENT lane id: asserting the retired spelling would pass
        # vacuously now that it no longer exists anywhere.
        assert "coverage_code_directory" not in generator.REMEDIATE_FRAGMENTS
        assert "coverage_code_directory" not in targets
        assert all(target.name != "coverage-remediate.js" for target in targets.values())
        expected = {
            "audit_claude_md": MD_DOMAIN / "workflow" / "claude-md-remediate.js",
            "audit_skill": MD_DOMAIN / "workflow" / "skill-remediate.js",
            "audit_references": MD_DOMAIN / "workflow" / "references-remediate.js",
            "audit_project_doc": MD_DOMAIN / "workflow" / "project-doc-remediate.js",
        }
        assert set(generator.REMEDIATE_FRAGMENTS) == set(expected)
        assert targets == expected


class TestVerdictVocabulary:
    def test_declares_only_the_two_coverage_verdicts(self):
        src = _detect()
        assert "'GAPS-FOUND'" in src
        assert "'COVERAGE-ASSESSED'" in src

    def test_never_emits_document_compliance_verdicts(self):
        """A CLAUDE.md can be COMPLIANT while its subtree is GAPS-FOUND."""
        src = _detect()
        # The words may appear in prose forbidding them; they must never appear
        # as an emittable enum value.
        assert "'COMPLIANT'" not in src
        assert "'NON-COMPLIANT'" not in src
        assert "'DIFF-CLEAN'" not in src
        assert "'NOT-AUDITED'" not in src

    def test_schema_enum_is_exactly_the_two_verdicts(self):
        src = _detect()
        assert "enum: ['GAPS-FOUND', 'COVERAGE-ASSESSED']" in src

    def test_verdict_is_derived_not_trusted(self):
        """The schema cannot express GAPS-FOUND iff candidates is non-empty.

        Without derivation a schema-valid response can carry GAPS-FOUND with
        zero candidates and contradict the lane's own decision rules.
        """
        src = _detect()
        # `placed` is the candidate list AFTER anchor-membership rejection and
        # the derived-destination pass. The verdict must derive from what
        # SURVIVED validation, not from what arrived -- otherwise a subject whose
        # every candidate was rejected still reports GAPS-FOUND over evidence
        # that was thrown away.
        assert "placed.length ? 'GAPS-FOUND' : 'COVERAGE-ASSESSED'" in src
        assert "verdict: derived" in src


class TestModelRouting:
    """Runtime behaviour is pinned by test_lane_route_dispatch.py."""

    def test_no_pinned_model_literal(self):
        src = _detect()
        assert "model: '" not in src
        assert "effort: '" not in src

    def test_both_dispatches_go_through_the_lane_route(self):
        src = _detect()
        assert "laneAgent(batchLabel(b, i), batchPrompt(b)" in src
        assert "laneAgent(`verify ${r.root}`, verifyPrompt(" in src

    def test_lane_documents_the_single_subject_trap(self):
        """The reason the pin matters more here than in the document lanes."""
        text = _lane().lower()
        assert "regardless of subject count" in text


class TestCriteriaWiring:
    def test_detect_refuses_without_criteria(self):
        """The throw must be INSIDE the guard, not merely present somewhere."""
        src = _detect()
        guard = re.search(
            r"if \(typeof criteriaPath !== 'string'.*?\n\}",
            src, re.S,
        )
        assert guard, "no criteriaPath type guard found"
        assert "throw new Error" in guard.group(0)

    def test_guard_rejects_truthy_non_paths(self):
        """`true` is truthy and names no document; it must not pass."""
        src = _detect()
        assert "typeof criteriaPath !== 'string'" in src
        assert "criteriaPath.trim() === ''" in src

    def test_guard_precedes_any_agent_dispatch(self):
        """A refusal after fan-out would have already spent the tokens."""
        src = _detect()
        assert src.index("throw new Error") < src.index("laneAgent(batchLabel(b, i), batchPrompt")

    def test_refusal_names_the_rejected_design(self):
        """The guard exists to prevent improvising, not merely to be tidy."""
        src = _detect()
        assert "hazard sweep" in src

    def test_lane_marks_step_three_as_filled(self):
        text = _lane()
        assert "### Step 3 -- Assess" in text
        assert "references/standards/coverage-standards.md" in text
        assert "ABSOLUTE path" in text
        assert "refs.criteria" in text
        assert "[SEAM]" not in text


class TestReportOnlyPosture:
    def test_lane_declares_no_qa_gate_and_no_remediation(self):
        text = _lane().lower()
        assert "no q&a gate and no remediation" in text

    def test_idempotency_is_not_claimed(self):
        assert "idempotency is not claimed" in _lane().lower()

    def test_ceiling_is_enforced_in_the_schema_not_only_requested(self):
        """A prompt asking for <= N does not stop a schema-valid N+1."""
        src = _detect()
        assert "maxItems: ceiling" in src

    def test_ceiling_hit_is_announced_in_the_returned_data(self):
        """Announcement must survive a lane that forgets to mention it."""
        src = _detect()
        assert "results are capped, not complete" in src
        assert re.search(r"notes\.push\([^)]*ceiling", src, re.S)

    def test_notes_is_required_so_truncation_cannot_validate_silently(self):
        src = _detect()
        assert "'ceilingReached', 'notes'" in src

    def test_result_is_described_as_a_sample(self):
        assert "SAMPLE" in _lane() or "sample" in _lane().lower()


class TestAnalysisDepth:
    def test_lane_prompts_when_depth_is_unspecified(self):
        text = _lane()
        assert "analysis depth" in text.lower()
        assert "AskUserQuestion" in text
        assert "defaults: depth=basic" in text

    def test_detect_applies_both_depth_contracts(self):
        src = _detect()
        assert "input.depth" in src
        assert "bounded, sampled read and one assessment pass" in src
        assert "invariant-discovery pass" in src
        assert "verification pass" in src

    def test_detect_returns_the_depth_with_the_verdict(self):
        src = _detect()
        assert "verdict: derived, depth" in src
        # perSubject carries the REFUTATION stage's output, not the reducer's --
        # the two differ exactly when verification falsified something, and
        # returning the pre-verification set would hand the caller candidates the
        # lane had already refuted.
        assert "return { perSubject: verifiedResults, totals, ceiling, depth, batchSize" in src


class TestScopeCorrection:
    def test_detect_prompt_forbids_returning_a_defect_list(self):
        """Assert on the PROMPT body, not the header comment.

        Both phrases also appear in the file header, so a whole-file substring
        check passes even if the prompt stops saying it.
        """
        prompt = _lane_prompt_body()
        assert "not a code-review tool" in prompt
        assert "defect list" in prompt
        assert "You are NOT reviewing this code" in prompt

    def test_severe_deficiency_carve_out_is_present_and_bounded(self):
        src = _detect()
        assert "severeDeficiency" in src
        assert "FOSSILIZE" in src or "fossilize" in src.lower()

    def test_lane_retires_the_old_remediation_routing(self):
        """The spec once routed code-fix -> make-loud -> document."""
        assert "retired" in _lane().lower()


class TestSubjectContract:
    def test_takes_subjects_and_returns_per_subject(self):
        src = _detect()
        assert "input.subjects" in src
        assert "perSubject" in src

    def test_consumes_the_chain_rather_than_deriving_it(self):
        """Behavioural, not a comment.

        The previous version asserted the presence of a comment saying not to
        recompute, which passes against an implementation that recomputes anyway.
        """
        src = _detect()
        assert "s.ambientClaudeMdPaths" in src
        for forbidden in ("readFileSync", "existsSync", "readdir", "path.resolve"):
            assert forbidden not in src, f"lane derives the chain itself: {forbidden}"

    def test_uncovered_tally_reads_the_input_not_the_agent_result(self):
        """The chain size is an INPUT fact.

        Reading it off the agent result made every subtree count as uncovered,
        because the schema has no such field. Pin the SOURCE, not the name.
        """
        src = _detect()
        built = re.search(r"chainSizeByRoot = new Map\((.*?)\n\)", src, re.S)
        assert built, "chainSizeByRoot is not built from a Map literal"
        assert "subjects.map" in built.group(1)
        assert "results" not in built.group(1)
        assert "ambientChainSize" not in src

    def test_empty_ambient_chain_is_the_finding_not_an_error(self):
        src = _detect()
        assert "not an error and not a skip" in src


class TestConversionContractCarriage:
    """CV-4 and CV-7 must be carried by the SCHEMA, not merely asked for.

    Both criteria were once satisfiable at assessment time and dropped before a
    reader saw them: the candidate schema sets additionalProperties:false and
    declared no classification field, so CV-4's "and the classification is
    reported" had nowhere to land; and CV-7 is fail-severity on the evidence
    floor while `anchors` was merely optional. A criterion the schema cannot
    carry is a criterion a run can satisfy on paper and omit in fact.
    """

    def _candidate_schema_block(self) -> str:
        src = _detect()
        start = src.index("candidates: {")
        return src[start:src.index("notes: { type: 'array'", start)]

    def test_candidate_schema_declares_the_tier_field(self):
        """additionalProperties:false means it must be DECLARED, not smuggled."""
        block = self._candidate_schema_block()
        assert "additionalProperties: false" in block
        assert re.search(r"\btier:\s*\{", block), "no tier property on the candidate schema"

    def test_tier_is_an_enum_of_exactly_the_two_conversion_values(self):
        block = self._candidate_schema_block()
        assert (
            "tier: { type: 'string', enum: ['FINDING-CONVERTIBLE', 'CONTEXT-ONLY'] }"
            in block
        )

    def test_tier_and_anchors_are_required_on_every_candidate(self):
        block = self._candidate_schema_block()
        required = re.search(r"required: \[([^\]]*)\]", block)
        assert required, "candidate schema declares no required list"
        names = {n.strip().strip("'") for n in required.group(1).split(",")}
        assert {"fact", "destination", "why", "tier", "anchors"} <= names

    def test_anchors_requires_at_least_one_citation(self):
        """An empty array satisfies a bare `required` while citing nothing."""
        block = self._candidate_schema_block()
        anchors = re.search(r"anchors: \{[^}]*\}", block)
        assert anchors, "no anchors property on the candidate schema"
        assert "minItems: 1" in anchors.group(0)

    def test_prompt_asks_for_both_in_the_criteria_own_words(self):
        prompt = _lane_prompt_body()
        assert "TIER (CV-4)" in prompt
        assert "FINDING-CONVERTIBLE" in prompt and "CONTEXT-ONLY" in prompt
        assert "EVIDENCE (CV-7)" in prompt
        assert "anchors" in prompt

    def test_reducer_preserves_the_candidate_objects(self):
        """The reducer must not rebuild candidates and drop the new fields."""
        src = _detect()
        assert "const incoming = r.candidates || []" in src
        assert "const candidates = incoming.filter(" in src
        assert (
            "return { ...r, candidates: placed, verdict: derived, depth, notes, "
            "codeFiles: undefined }"
        ) in src

    def test_totals_report_the_tier_split(self):
        """CV-4 requires the classification to be REPORTED, not just recorded."""
        src = _detect()
        assert "c.tier === 'FINDING-CONVERTIBLE'" in src
        assert "c.tier === 'CONTEXT-ONLY'" in src
        assert "findingConvertible: 0" in src and "contextOnly: 0" in src

    def test_summary_line_surfaces_the_tier_split_and_the_evidence_floor(self):
        src = _detect()
        assert "${tierNote}" in src
        assert "${evidenceNote}" in src
        assert "FINDING-CONVERTIBLE, ${totals.contextOnly} CONTEXT-ONLY" in src
        assert "CV-7 evidence floor breached" in src

    def test_report_template_renders_tier_and_evidence_per_candidate(self):
        """The only point a human reads a candidate."""
        text = _lane()
        assert "[<FINDING-CONVERTIBLE | CONTEXT-ONLY>]" in text
        assert "evidence: <file:line>" in text

    def test_standards_still_require_both(self):
        """If the criteria stop requiring them, the schema pins above are stale."""
        text = STANDARDS.read_text(encoding="utf-8")
        assert "id: candidate-tier-classified" in text
        assert "classified finding-convertible or" in text
        assert "id: evidence-floor" in text
        assert "cites a file and line observed in source" in text


class TestDiscoveryFailureRefusal:
    """Structural enforcement: an unrecognized-extension subtree with zero
    recognized code files must never be dispatched to assessment as though it
    were a clean COVERAGE-ASSESSED pass -- it was never read. See
    discover_coverage.py's unknownExtensions and coverage-lane.md's decision
    rule ("Never emit COVERAGE-ASSESSED when codeFiles is empty and
    unknownExtensions is non-empty").
    """

    def test_detect_never_dispatches_a_discovery_failure_to_the_agent(self):
        """A PARTITION now, not a branch inside a per-subject thunk.

        Batching made the distinction load-bearing: a discovery failure decided
        inside the thunk would still occupy a slot in a batch. The subject is
        partitioned out BEFORE the batches are cut, so it reaches `preDecided`
        and is rejoined to the results after fan-out instead of consuming an
        assessment slot.
        """
        src = _detect()
        assert "hasNoCodeFiles(s) && hasUnknownExtensions(s)" in src
        assert "preDecided.push(discoveryFailure(s))" in src
        assert (
            src.index("preDecided.push(discoveryFailure(s))")
            < src.index("dispatchable.slice(i, i + batchSize)")
            < src.index("laneAgent(batchLabel(b, i), batchPrompt")
        )
        assert "preDecided.concat(" in src

    def test_discovery_failure_is_also_derivable_from_transcribed_counts(self):
        """subjectsFile mode cannot see the subject fields.

        The lane never reads the file, so the pre-dispatch partition above has
        nothing to test in that mode. The SAME rule is applied in the reducer to
        the counts the agent transcribed out of the record -- so the decision
        stays mechanical and stays here, and only the transcription is trusted.
        """
        src = _detect()
        assert "r.assessedFileCount === 0 && r.unknownExtensionCount > 0" in src
        assert "verdict: 'DISCOVERY-FAILED'" in src

    def test_discovery_failure_verdict_is_not_one_of_the_two_coverage_verdicts(self):
        src = _detect()
        assert "'DISCOVERY-FAILED'" in src

    def test_discovery_failed_subject_is_passed_through_not_rederived(self):
        """It must skip the candidates.length ? GAPS-FOUND : COVERAGE-ASSESSED
        derivation entirely -- deriving over it would read as COVERAGE-ASSESSED."""
        src = _detect()
        guard = src.index(
            "if (r.verdict === 'DISCOVERY-FAILED' || r.verdict === 'BATCH-INCOMPLETE') {"
        )
        derive = src.index("placed.length ? 'GAPS-FOUND' : 'COVERAGE-ASSESSED'")
        assert guard < derive

    def test_discovery_failed_is_tallied_apart_from_both_verdicts(self):
        src = _detect()
        assert "acc.discoveryFailed" in src

    def test_lane_states_the_refusal_rule(self):
        text = _lane().lower()
        assert "never emit `coverage-assessed`" in text
        assert "discovery failure" in text

    def test_lane_step_two_surfaces_unknown_extensions_alongside_exclusions(self):
        text = _lane()
        assert "unknownExtensions" in text
        assert "same standing as the" in text.lower()

    def test_report_template_includes_unknown_extensions(self):
        text = _lane()
        assert "Unknown extensions:" in text


class TestCoverageRegisteredWithCriteria:
    """Registration and its criteria binding are one atomic go-live contract."""

    def test_skill_md_advertises_the_analyze_invocation(self):
        """The VERB is `analyze`; `coverage` survives only as the output noun."""
        skill_md = (MD_DOMAIN / "references" / "operator-guide.md").read_text(encoding="utf-8")
        assert "/md-domain analyze" in skill_md
        assert "/md-domain coverage" not in skill_md, (
            "`coverage` is the output of `analyze`, not a dispatch verb -- a "
            "`/md-domain coverage` example would advertise a verb that does not exist"
        )

    def test_skill_md_registers_coverage_code_directory(self):
        skill_md = (MD_DOMAIN / "references" / "operator-guide.md").read_text(encoding="utf-8")
        assert "coverage_code_directory" in skill_md

    def test_source_tree_disclaimer_is_absent(self):
        skill_md = (MD_DOMAIN / "SKILL.md").read_text(encoding="utf-8")
        assert "None of the above reads your source tree" not in skill_md

    def test_coverage_standards_exist(self):
        assert STANDARDS.is_file()

    def test_lane_record_binds_coverage_standards(self):
        skill_md = (MD_DOMAIN / "references" / "operator-guide.md").read_text(encoding="utf-8")
        record = skill_md.split("- id: coverage_code_directory", 1)[1]
        assert "standards: references/standards/coverage-standards.md" in record


class TestCodeDirectoryAppliesTo:
    """An authored set naming `code_directory` (or its alias) fails loudly.

    The coverage lane never reads the resolved `standards` map, so accepting the
    file would validate it and then ignore it.
    """

    @staticmethod
    def _resolve_with(tmp_path, monkeypatch, applies_to):
        from skills_kit_lib.standards_resolve import resolve

        config_dir = tmp_path / "config"
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config_dir))
        layer = config_dir / "skills-kit"
        layer.mkdir(parents=True)
        body = (
            "# Code standards\n\n```yaml\nstandards_set:\n"
            "  identity: Optional standards for one code directory.\n"
            f"  applies_to: {applies_to}\n"
            "  criteria:\n"
            "    - id: some-code-opinion\n"
            "      statement: A directory's code is described once.\n"
            "      severity: fail\n"
            "      keywords: [code directory, opinion, example]\n"
            "```\n"
        )
        (layer / "code-standards.md").write_text(body, encoding="utf-8")
        return resolve(None)

    @pytest.mark.parametrize("spelling", ["code_directory", "code_subtree"])
    def test_authored_code_directory_set_is_rejected(
        self, tmp_path, monkeypatch, spelling
    ):
        from skills_kit_lib.standards_resolve import StandardsConfigError

        with pytest.raises(StandardsConfigError) as exc:
            self._resolve_with(tmp_path, monkeypatch, spelling)
        msg = str(exc.value)
        # Names the offending file, the normalised id (so the alias gets the
        # same message), why, and the supported alternative.
        assert "code-standards.md" in msg
        assert "'code_directory'" in msg
        assert "coverage lane does not apply" in msg
        assert "rules:" in msg


class TestOutsideCounterpartStands:
    """A fact CV-1 admits but the refuter cannot check must not be killed.

    CV-1 deliberately admits a local obligation whose counterpart lives outside
    the subject, while CV-7 requires every anchor to name a file in the subject's
    own direct list. The refutation stage is handed that direct list and told it
    is exhaustive -- so it is structurally unable to check exactly the class of
    fact the criteria invite. Measured on the second root, that produced the
    single UNSOUND kill of 49: an apparent contradiction that only resolved by
    reading a base class outside the subject.

    The rule is that the list bounds what may be CONTRADICTED, not what a fact
    may depend on. It is pinned in three places because each is read by a
    different reader, and dropping any one of them restores the defect.
    """

    def test_refuter_prompt_says_an_unlisted_dependency_is_not_a_contradiction(self):
        src = _detect()
        prompt = src[src.index('const verifyPrompt'):]
        assert 'is not a contradiction' in prompt
        assert 'bounds what you may CONTRADICT' in prompt
        assert 'not falsified the fact and it STANDS.' in prompt

    def test_refuter_prompt_guards_the_polarity_of_that_rule(self):
        """The sparing rule must not become a licence to spare anything.

        Outside code can hypothetically reconcile almost any contradiction -- an
        override, a patch, a caller-side guard -- so a rule phrased only as
        'if resolving it needs an unlisted file, it STANDS' lets a refuter
        rationalise STANDS for a fact a listed file contradicts on its own
        lines. The guard ties the sparing to the FACT's own declared outside
        dependency, which CV-7 requires the fact to name.
        """
        src = _detect()
        prompt = src[src.index('const verifyPrompt'):]
        assert 'This cuts one way only.' in prompt
        assert 'the fact ITSELF depends on an' in prompt
        assert 'that fact is FALSIFIED.' in prompt

    def test_refuter_prompt_names_the_own_anchor_tell(self):
        """The rule has to be applicable at the moment of citing a line.

        The one unsound kill cited the candidate's OWN anchor as the
        contradiction -- a re-reading of the fact's evidence, not a second file
        contradicting it -- and it dissolved on reading a base class outside the
        subject. A refuter that reads an out-of-subject definition as
        absent-therefore-false is the exact failure, so the brief says so at the
        point of citation rather than only as a general principle.
        """
        src = _detect()
        prompt = src[src.index('const verifyPrompt'):]
        assert "candidate's OWN anchors" in prompt
        assert 'CANNOT refute the fact from' in prompt
        assert 'is not in my file list' in prompt
        # The own-anchor case is routed through the DEPENDENCE test, not a
        # possibility test: "an outside definition could exist" would spare
        # nearly every fact, since nearly every file extends something.
        assert 'put that line through the dependence test' in prompt
        assert 'MIGHT exist is not a reason to' in prompt

    def test_cv7_states_how_an_outside_counterpart_is_anchored(self):
        cv7 = STANDARDS.read_text(encoding='utf-8')
        assert 'ANCHORED AT ITS' in cv7
        assert 'LOCAL END' in cv7
        assert 'no field for an outside citation' in cv7

    def test_lane_procedure_states_the_bound_on_the_exhaustive_list(self):
        lane = _lane()
        assert 'bounds what may be CONTRADICTED, not what a fact may' in lane
        assert 'the candidate STANDS' in lane
        assert "counterexample is the candidate's own anchor" in lane
        assert 'The one-way guard above is unchanged' in lane

    def test_cv7_covers_the_own_anchor_case(self):
        cv7 = STANDARDS.read_text(encoding='utf-8')
        assert "the candidate's own anchor" in cv7


class TestCriteriaAreConfigurableById:
    """The coverage criteria are disableable by id, default ON.

    These are TEXT assertions over the lane and the workflow, which is all a
    Python test can reach: every coverage criterion is `enforcement: judgment`,
    so no mechanical code path evaluates one. The resolver-and-CLI half of the
    seam is pinned behaviourally in tests/skills-kit/test_standards_resolve.py
    (test_coverage_criterion_id_is_a_configurable_knob and
    test_resolve_cli_reports_a_disabled_coverage_criterion), and whether a
    disabled criterion actually changes an assessment is observable only by
    dispatching the lane.
    """

    def test_every_criterion_id_is_registered_as_configurable(self):
        """The ids in the standards doc are exactly what the resolver accepts."""
        spec = importlib.util.spec_from_file_location(
            "rule_catalog_for_coverage",
            REPO_ROOT / "plugins" / "skills-kit" / "skills_kit_lib" / "rule_catalog.py",
        )
        rule_catalog = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rule_catalog)

        text = STANDARDS.read_text(encoding="utf-8")
        block = text.split("standards_set:", 1)[1].split("\n```", 1)[0]
        ids = re.findall(r"^\s*- id: (\S+)\s*$", block, flags=re.MULTILINE)
        assert len(ids) == 8, f"expected the eight coverage criteria, got {ids}"

        configurable = set(rule_catalog.optional_rule_ids())
        missing = [rid for rid in ids if rid not in configurable]
        assert not missing, f"coverage criteria with no config knob: {missing}"

    def test_detect_reads_disabled_criteria_from_its_args(self):
        src = _detect()
        assert "const disabledCriteria = input.disabledCriteria" in src
        # Required, not defaulted: an absent list must not read as "none".
        assert "Array.isArray(input.disabledCriteria) ? input.disabledCriteria : []" not in src
        assert src.index("requires args.disabledCriteria") < src.index("laneAgent(batchLabel")

    def test_disabled_clause_reaches_the_assessment_prompt(self):
        prompt = _lane_prompt_body()
        assert "${disabledClause}" in prompt

    def test_an_empty_list_applies_every_criterion(self):
        """Default ON: the empty branch tells the agent to apply them all."""
        src = _detect()
        assert "No criteria were disabled for this run" in src
        assert "apply every criterion in the document normally" in src

    def test_disabled_clause_suppresses_rather_than_merely_notes(self):
        src = _detect()
        assert "Do NOT apply a criterion whose" in src
        assert "propose a candidate the criterion would have suppressed" in src

    def test_disabled_ids_are_reported_not_applied_silently(self):
        src = _detect()
        assert r"Report each id you were given here in \`notes\`" in src

    def test_structural_rules_are_never_disableable(self):
        src = _detect()
        assert (
            "subject identity, anchor membership, the destination rule, the "
            "candidate ceiling -- are never switched off by this list"
        ) in src

    def test_lane_resolves_the_standards_config_once_per_run(self):
        lane = _lane()
        assert "scripts/resolve_standards.py" in lane
        assert "ONCE per run (not per subject), resolve the configurable standards" in lane
        assert "A non-zero exit means STOP" in lane

    def test_lane_threads_the_resolved_list_into_the_dispatch(self):
        lane = _lane()
        assert "`disabledCriteria` from Step 1" in lane
        assert "The key is REQUIRED" in lane
        assert "omitting the key makes\nthe workflow throw" in lane
        assert "Omitting the key applies" not in lane

    def test_lane_binds_any_carrier_to_the_same_disabled_list(self):
        lane = _lane()
        assert "The same rule holds for ANY carrier.** A subagent" in lane

    def test_standards_doc_describes_the_seam_not_a_stance(self):
        text = STANDARDS.read_text(encoding="utf-8")
        assert "configurable\nwith the opinionated default on" in text
        assert "already-ambient-suppressed: off" in text
        # The retired claims: the criterion had no seam, and the opinion was
        # registered as a deliberate stance. Both are false once the knob exists.
        assert "no supported seam" not in text
        assert "no supported\nway to disable the criterion" not in text
        assert "deliberate stance" not in text
