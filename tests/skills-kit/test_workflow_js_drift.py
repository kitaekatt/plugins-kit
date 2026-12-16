"""Drift test for the workflow JS canonical template (arch-review S4).

The md-domain remediate lanes (skill-remediate.js / claude-md-remediate.js /
project-doc-remediate.js / references-remediate.js, all under
plugins/skills-kit/skills/md-domain/workflow/) are generated from the canonical
template + per-lane fragments in plugins/skills-kit/scripts/gen_workflow_js.py.
This test asserts the shipped files are byte-identical to the rendered template,
and that the detect/classify lanes still carry the shared skeleton chunks
verbatim -- the bootstrap_guard-style guard against copy-paste drift.

To change a remediate lane: edit the template/fragments in gen_workflow_js.py,
run `uv run python plugins/skills-kit/scripts/gen_workflow_js.py`, commit both.
"""

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
GEN_PATH = REPO_ROOT / "plugins" / "skills-kit" / "scripts" / "gen_workflow_js.py"

_spec = importlib.util.spec_from_file_location("gen_workflow_js", GEN_PATH)
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


class TestRemediateTemplateDrift:
    def test_every_remediate_js_matches_rendered_template(self):
        for lane, path in gen.remediate_targets().items():
            rendered = gen.render_remediate(lane)
            on_disk = path.read_text(encoding="utf-8")
            assert on_disk == rendered, (
                f"{path} drifted from the canonical template in "
                f"gen_workflow_js.py -- edit the template/fragments and "
                f"regenerate (do not hand-edit the .js)"
            )

    def test_lane_roster_is_the_four_md_domain_lanes(self):
        assert set(gen.remediate_targets()) == {
            "audit_skill",
            "audit_claude_md",
            "audit_project_doc",
            "audit_references",
        }

    def test_targets_exist(self):
        for path in gen.remediate_targets().values():
            assert path.is_file(), f"missing workflow script: {path}"


class TestDetectClassifySharedSkeleton:
    def test_shared_chunks_present_verbatim(self):
        problems = gen.check_shared_chunks()
        assert problems == [], "\n".join(problems)

    def test_claimed_mechanical_scan_reaches_all_three_detect_lanes(self):
        for path in gen.SHARED_CHUNK_TARGETS:
            if path.name not in {
                "claude-md-detect.js",
                "skill-detect.js",
                "project-doc-detect.js",
            }:
                continue
            text = path.read_text(encoding="utf-8")
            assert "mechanicalPreamble(f)" in text
            assert "mechanicalCheckPhrases" in text
            assert "mechanicalScan: f.mechanicalScan" in text
            assert "Mechanical scan: absent for this file" in text
            assert "none (no mechanical coverage for this file)" in text
            assert "phrases[id] || id" in text
            assert "Diagnostics (failed checks are uncovered)" in text
            assert "A listed hit is a located observation, not a verdict" in text
            assert "judge it against this lane's governing standards" in text
            assert "return it through the lane's normal finding schema only when a rule forbids it" in text
            assert "stay silent otherwise" in text
            assert "Never invent a hit for a covered file/check pair" in text
            assert "remains this lane's responsibility" in text
            assert "does not audit the file" in text

    def test_generator_requires_specialist_adjudication_of_mechanical_hits(self):
        chunk = gen.DETECT_MECHANICAL_CHUNK
        assert "A listed hit is a located observation, not a verdict" in chunk
        assert "judge it against this lane's governing standards" in chunk
        assert "return it through the lane's normal finding schema only when a rule forbids it" in chunk
        assert "stay silent otherwise" in chunk
        assert "Never invent a hit for a covered file/check pair" in chunk
        assert "remains this lane's responsibility" in chunk


class TestCheckMode:
    def test_check_mode_passes_on_clean_tree(self):
        assert gen.check_remediate() == []

    def test_every_workflow_script_is_ascii(self):
        assert gen.check_ascii_only() == []

    def test_a_non_ascii_byte_is_flagged(self, tmp_path, monkeypatch):
        (tmp_path / "x.js").write_bytes("a \u2014 b\n".encode("utf-8"))
        monkeypatch.setattr(gen, "WORKFLOW_DIR", tmp_path)
        assert len(gen.check_ascii_only()) == 1


class TestNoAccidentalTaggedTemplates:
    """A backtick inside a prompt template literal makes the lane UNRUNNABLE.

    The prose in these lanes quotes field names, and a writer reaching for
    markdown backticks (``the `why` field``) inside a template literal ends the
    template early. The result parses in node as a TAGGED TEMPLATE on an
    undefined identifier, so `node --check` passes and review-by-reading passes,
    while the Workflow tool's parser rejects the script outright and the lane
    dispatches zero agents. coverage-detect.js shipped that way in skills-kit
    0.47.0 and was caught only by a real dispatch (fixed 0.47.1).

    The detectable shape is the WRITER'S mistake, not the parse result: a
    markdown-style backtick-quoted bare word outside a comment. Ordinary
    template code never contains one -- an interpolation starts `${`, and a
    template's own closing backtick is not preceded by one on the same side.
    Quoting a field name in prompt prose is the only way this appears, and it
    is always wrong there: use plain quotes instead.
    """

    WORKFLOW_DIR = (
        REPO_ROOT / "plugins" / "skills-kit" / "skills" / "md-domain" / "workflow"
    )
    TAGGED = __import__("re").compile(r"`[A-Za-z_$][A-Za-z0-9_$.]*`")

    def _strip_comments(self, text: str) -> str:
        out, in_block = [], False
        for line in text.splitlines():
            stripped = line.lstrip()
            if in_block:
                if "*/" in line:
                    in_block = False
                out.append("")
                continue
            if stripped.startswith("//"):
                out.append("")
                continue
            if stripped.startswith("/*"):
                in_block = "*/" not in line
                out.append("")
                continue
            out.append(line)
        return "\n".join(out)

    def test_no_workflow_script_has_a_tagged_template(self):
        offenders = []
        for path in sorted(self.WORKFLOW_DIR.glob("*.js")):
            body = self._strip_comments(path.read_text(encoding="utf-8"))
            for n, line in enumerate(body.splitlines(), start=1):
                if self.TAGGED.search(line):
                    offenders.append(f"{path.name}:{n}: {line.strip()}")
        assert offenders == [], (
            "unescaped backtick inside a template literal -- the lane will not "
            "parse in the Workflow tool even though node accepts it:\n"
            + "\n".join(offenders)
        )


class TestDetectTotalsChunkIsNotDeadCode:
    """DETECT_TOTALS_CHUNK was defined in gen_workflow_js.py but rendered nowhere
    and pinned nowhere -- every SHARED_CHUNK_TARGETS entry actually uses
    DETECT_REVIEW_TOTALS_CHUNK. A generator-level constant with no consumer is
    dead code; it must not exist."""

    def test_detect_totals_chunk_constant_is_gone(self):
        assert not hasattr(gen, "DETECT_TOTALS_CHUNK")

    def test_detect_totals_chunk_text_appears_in_no_workflow_script(self):
        # Distinctive terminal accumulator shape unique to the removed chunk
        # (DETECT_REVIEW_TOTALS_CHUNK's accumulator carries diffClean/notAudited/
        # suppressed too, so this substring cannot false-positive on it).
        needle = "fix: 0, serious: 0, improve: 0, silent: 0, special: 0, fail: 0, nonCompliant: 0 }"
        workflow_dir = REPO_ROOT / "plugins" / "skills-kit" / "skills" / "md-domain" / "workflow"
        offenders = [
            p.name for p in sorted(workflow_dir.glob("*.js"))
            if needle in p.read_text(encoding="utf-8")
        ]
        assert offenders == []


class TestLaneRouteChunk:
    """No md-domain workflow script pins a model. Each takes args.laneModels and
    dispatches through the shared LANE_ROUTE_CHUNK, whose core-id list is
    rendered from bootstrap_lib.model_declaration.CORE_IDS. Runtime behaviour is
    pinned by test_lane_route_dispatch.py; these are the generator-side checks."""

    def test_no_model_literal_in_any_workflow_script(self):
        assert gen.check_no_model_literals() == []

    def test_check_shared_chunks_covers_model_literals(self):
        assert gen.check_shared_chunks() == []

    def test_a_pinned_literal_is_caught(self, tmp_path, monkeypatch):
        (tmp_path / "x-detect.js").write_text(
            "agent(p, {\n  model: 'opus',\n})\n", encoding="utf-8")
        monkeypatch.setattr(gen, "WORKFLOW_DIR", tmp_path)
        problems = gen.check_no_model_literals()
        assert len(problems) == 1 and "x-detect.js:2" in problems[0]

    def test_every_dispatching_script_carries_the_chunk(self):
        hand_written = set(gen.lane_route_targets())
        generated = set(gen.remediate_targets().values())
        assert hand_written.isdisjoint(generated)
        assert {p.name for p in hand_written | generated} == {
            p.name for p in gen.WORKFLOW_DIR.glob("*.js")}
        for lane in gen.remediate_targets():
            assert gen.LANE_ROUTE_CHUNK in gen.render_remediate(lane), lane

    def test_chunk_core_ids_are_rendered_from_the_producer(self):
        assert gen.LANE_CORE_IDS == tuple(sorted(gen.model_declaration.CORE_IDS))
        rendered = ", ".join(f"'{i}'" for i in gen.LANE_CORE_IDS)
        assert f"const LANE_CORE_IDS = [{rendered}]" in gen.LANE_ROUTE_CHUNK

    def test_splice_replaces_a_stale_region(self):
        stale = (
            "head\n" + gen.LANE_ROUTE_BEGIN + "\nold body\n"
            + gen.LANE_ROUTE_END + "\ntail\n"
        )
        assert gen.splice_lane_route(stale) == "head\n" + gen.LANE_ROUTE_CHUNK + "tail\n"

    @pytest.mark.parametrize("count", [0, 2])
    def test_splice_refuses_zero_or_several_regions(self, count):
        region = gen.LANE_ROUTE_BEGIN + "\nx\n" + gen.LANE_ROUTE_END + "\n"
        with pytest.raises(ValueError, match="exactly one lane-route region"):
            gen.splice_lane_route("a\n" + region * count)


class TestReviewTotalsChunkCarriesSuppressedFindings:
    """Review mode used to report `suppressed` as a bare count and drop the
    filtered findings, so an unstable suppression (a different pre-existing
    finding surfacing on each re-run of an unchanged file) could not be
    diagnosed. DETECT_REVIEW_TOTALS_CHUNK must carry the filtered findings
    themselves (`suppressedFindings`) next to the count in each per-file
    result -- the count stays for compatibility."""

    def test_chunk_source_declares_suppressed_findings(self):
        assert "suppressedFindings" in gen.DETECT_REVIEW_TOTALS_CHUNK

    def test_suppressed_findings_is_the_filtered_findings_not_a_recount(self):
        # The filtered set (findings.length - kept.length are dropped) must be
        # the actual dropped findings, not merely their count restated.
        chunk = gen.DETECT_REVIEW_TOTALS_CHUNK
        assert "r.findings.filter(isKept)" in chunk
        assert "suppressedFindings:" in chunk

    def test_the_three_detect_lanes_carry_it_verbatim(self):
        for lane, path in {
            "claude-md-detect.js": gen.MD_DOMAIN / "workflow" / "claude-md-detect.js",
            "skill-detect.js": gen.MD_DOMAIN / "workflow" / "skill-detect.js",
            "project-doc-detect.js": gen.MD_DOMAIN / "workflow" / "project-doc-detect.js",
        }.items():
            text = path.read_text(encoding="utf-8")
            assert "suppressedFindings" in text, lane


class TestLabelKeysAreNotTruncated:
    """An agent() label must identify its item: a basename label collides when
    many items share it ("fix:CLAUDE.md" for every CLAUDE.md in a repo)."""

    def test_shipped_scripts_carry_full_item_keys(self):
        assert gen.check_label_keys() == []

    @pytest.mark.parametrize("expr", [
        "`fix:${f.path.split(/[\\\\/]/).pop()}`",
        "`audit:${f.path.split(/[\\\\/]/).slice(-2).join('/')}`",
        "'generate:' + root.split('/').pop()",
        "`x:${f.path.split('/')[2]}`",
    ])
    def test_truncating_label_is_flagged(self, expr):
        text = f"  laneAgent(k, p, {{\n    label: {expr},\n    phase: 'X',\n  }})\n"
        problems = gen.label_key_problems_in_text("synthetic.js", text)
        assert len(problems) == 1 and problems[0].startswith("synthetic.js:2:")

    def test_continuation_line_truncation_is_flagged(self):
        text = "label: (a ? 'x:' : 'y:') +\n  t.r.root.split('/').pop(),\n"
        assert len(gen.label_key_problems_in_text("s.js", text)) == 1

    def test_full_path_label_passes(self):
        text = "label: `fix:${f.path.replace(/\\\\/g, '/')}`,\n"
        assert gen.label_key_problems_in_text("s.js", text) == []


class TestRemediateWriteRules:
    """Every shipped remediate lane prompt carries the write-set, no-Write and
    no-unlisted-edit clauses. The check reads the clause constants the template
    renders, so it pins the producer rather than a spelling."""

    def test_shipped_remediate_scripts_carry_every_clause(self):
        assert gen.check_remediate_write_rules() == []

    @pytest.mark.parametrize("clause", [
        "REMEDIATE_WRITE_SET_CLAUSE", "REMEDIATE_NO_WRITE_CLAUSE",
        "REMEDIATE_NO_UNLISTED_EDIT_CLAUSE"])
    def test_a_script_missing_a_clause_is_flagged(self, clause):
        lane = "audit_claude_md"
        text = gen.render_remediate(lane).replace(getattr(gen, clause), "")
        problems = gen.remediate_write_rule_problems("synthetic.js", text)
        assert len(problems) == 1 and clause in problems[0]

    def test_a_clause_outside_the_lane_prompt_does_not_count(self):
        text = gen.render_remediate("audit_claude_md")
        start = text.index("function lanePrompt(")
        body_end = text.index("\n}", start)
        lane_prompt = text[start:body_end]
        # Move the rules out of the prompt into a comment above it.
        stripped = text.replace(lane_prompt, lane_prompt.replace("${WRITE_RULES}", ""))
        assert gen.remediate_write_rule_problems("synthetic.js", stripped)


class TestDetectSizeIsRelocationNotCut:
    """A detect prompt states a size target reached by relocation. The cut
    phrasing produced bare deletions (64 of 87 size items in a measured run)."""

    def test_shipped_detect_scripts_pass(self):
        assert gen.check_detect_size_phrasing() == []

    @pytest.mark.parametrize("phrase", [
        "const lineCut = `cut to at most ${n} lines`",
        "Target: over 60 lines -> Cut to 48 lines",
        "cut it to at most ~2400 tokens",
    ])
    def test_cut_phrasing_is_flagged(self, phrase):
        problems = gen.detect_size_phrasing_problems("x-detect.js", "a\n" + phrase + "\n")
        assert len(problems) == 1 and problems[0].startswith("x-detect.js:2:")

    def test_relocation_phrasing_passes(self):
        text = "reduce to at most 48 lines by relocating\nthe shortcut to a file\n"
        assert gen.detect_size_phrasing_problems("x-detect.js", text) == []

    def test_a_size_detect_script_must_interpolate_the_rules(self, tmp_path, monkeypatch):
        src = (gen.WORKFLOW_DIR / "skill-detect.js").read_text(encoding="utf-8")
        target = tmp_path / "skill-detect.js"
        target.write_text(src.replace("${EVIDENCE_RULE}", ""), encoding="utf-8")
        problems = gen.detect_rule_use_problems(target)
        assert len(problems) == 1 and "EVIDENCE_RULE" in problems[0]
