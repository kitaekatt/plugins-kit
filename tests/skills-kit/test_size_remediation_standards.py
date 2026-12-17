"""Size remediation in the standards docs is move-only.

A size FAIL is remediated by relocating content (each block to a named
destination, a pointer left behind); content the standards keep inline is never
removed for size; a plan that cannot reach the target reports a shortfall and
the finding stays open. The thresholds, the 0.8X target and the FAIL -> FIX
routing are unchanged.

Why: a measured audit run applied 210 CLAUDE.md size FIXes as cuts -- 64 of 87
size items named no destination -- because R-3 licensed "compress the file in
place" and the detect prompt said "cut to". These tests pin the standards side;
the prompt side is pinned in test_lane_prompt_helper.py and the generator check.

Run: uv run --extra dev pytest tests/skills-kit/test_size_remediation_standards.py
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
STANDARDS = REPO_ROOT / "plugins" / "skills-kit" / "skills" / "md-domain" / "references" / "standards"
CLAUDE_MD = (STANDARDS / "claude-md-standards.md").read_text(encoding="utf-8")
PROJECT_DOC = (STANDARDS / "project-doc-standards.md").read_text(encoding="utf-8")
SKILL = (STANDARDS / "skill-standards.md").read_text(encoding="utf-8")

# "compress ... in place", "compressed or restructured", "condense" -- any
# wording that licenses shrinking verified content to meet a size target.
LOSSY = re.compile(r"compress|condens", re.IGNORECASE)


GEN_PATH = REPO_ROOT / "plugins" / "skills-kit" / "scripts" / "gen_workflow_js.py"


def _gen():
    spec = importlib.util.spec_from_file_location("gen_workflow_js_size_rule", GEN_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _section(text: str, start: str, end: str) -> str:
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


def _row(text: str, row_id: str) -> str:
    (line,) = [ln for ln in text.splitlines() if ln.startswith(f"| `{row_id}` |")]
    return line


R3 = _section(CLAUDE_MD, "#### R-3.", "#### R-4.")
R4 = _section(CLAUDE_MD, "#### R-4.", "### 2.3")
PD7 = _section(PROJECT_DOC, "### PD-7", "## ADP")
SKILL_31 = _section(SKILL, "### 3.1 CRP is the test", "**CRP-pass split:**")
SKILL_102_SIZE = _section(SKILL, "- **Size** -- the SKILL.md size rule", "### 10.3")

SIZE_TEXTS = {
    "R-3": R3,
    "crp_size_signal": _row(CLAUDE_MD, "crp_size_signal"),
    "F_hygiene_threshold": _row(CLAUDE_MD, "F_hygiene_threshold"),
    "PD-7": PD7,
    "skill 3.1": SKILL_31,
    "skill 10.2": SKILL_102_SIZE,
    "J_hygiene_threshold": _row(SKILL, "J_hygiene_threshold"),
}


@pytest.mark.parametrize("name", sorted(SIZE_TEXTS))
def test_size_text_never_licenses_lossy_compression(name: str) -> None:
    assert not LOSSY.search(SIZE_TEXTS[name]), (name, LOSSY.search(SIZE_TEXTS[name]))


def test_no_skill_standards_text_licenses_compressing_in_place() -> None:
    # 3.1's operational rule is restated in section 1's worked instance, the
    # type-contract table and the authoring order; none may keep the old remedy.
    assert not re.search(r"compress\w*[^.\n]*in place", SKILL, re.IGNORECASE)


@pytest.mark.parametrize("name", ["R-3", "PD-7", "skill 3.1", "skill 10.2"])
def test_size_rule_is_move_only_with_a_shortfall(name: str) -> None:
    text = SIZE_TEXTS[name]
    assert re.search(r"relocat", text, re.IGNORECASE), name
    assert "shortfall" in text, name


@pytest.mark.parametrize("name, needles", [
    ("R-3", ["500 lines", "3000 tokens", "200 effective lines", "60 effective lines", "0.8X", "FIX",
             "Never downgrade an overage to INFO, JUDGMENT, IMPROVE or SILENT"]),
    ("PD-7", ["> 500", "> 3000", "0.8X", "FAIL", "FIX"]),
    ("skill 3.1", [">500 lines / >3000 tokens", "0.8X", "hard FAIL"]),
])
def test_thresholds_and_routing_are_unchanged(name: str, needles: list[str]) -> None:
    for needle in needles:
        assert needle in SIZE_TEXTS[name], (name, needle)


def test_r4_move_last_content_is_prioritized_not_banned() -> None:
    # R-4 content is never removed for size; it moves only after every other
    # movable block, keeps a one-line guardrail inline, and never goes to a
    # defects log. R-4 must not contain the never-move wording ("never removed or moved").
    assert "never removed to meet a size target" in R4
    assert "after every other movable block" in R4
    assert "one line" in R4
    assert "defects" in R4  # a durable hazard never goes to a defects sidecar
    assert "never removed or moved" not in R4


def test_r3_remedy_defers_to_the_r4_priority() -> None:
    assert "never moves for size" not in R3
    assert "after every other movable block" in R3
    assert "reaches 0.8X by relocation" in R3


def test_size_relocation_rule_text_states_the_move_last_priority() -> None:
    # Assert the producer (the generator constant), not a re-typed copy.
    text = _gen().SIZE_RELOCATION_RULE_TEXT
    assert "after every other movable block" in text
    assert "never removed for size" in text
    assert "one line" in text
    assert "defects" in text
    assert "never moved for size" not in text
    assert "protected content" not in text
    assert "by relocation" in text
