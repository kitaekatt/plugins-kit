"""The SKILL.md body-size threshold is an independent hard failure."""

from skills_kit_lib.audit import THRESHOLDS, check_universal, mechanical_criteria
from skills_kit_lib.markdown_heuristics import parse_body, parse_frontmatter


HEADER = (
    "---\n"
    "name: example-skill\n"
    "description: Use when doing X. Do NOT use for Y.\n"
    "skill-type: technique-skill\n"
    "---\n\n"
    "# Example\n\n"
)


def _row(results):
    return next(r for r in results if "body size limit" in r.row)


def _make(tmp_path, *, words: int, references: bool):
    skill_dir = tmp_path / "skill"
    skill_dir.mkdir()
    if references:
        (skill_dir / "references").mkdir()
    body_text = HEADER + " ".join(f"word{i}" for i in range(words)) + "\n"
    fm = parse_frontmatter(body_text)
    body = parse_body(body_text)
    criteria, defaults = mechanical_criteria("skill_md", None)
    return check_universal(fm, body, skill_dir, {**THRESHOLDS, **defaults}, skill_criteria=criteria)


def test_small_body_is_na(tmp_path):
    row = _row(_make(tmp_path, words=50, references=False))
    assert row.verdict == "n/a", f"got {row.verdict}: {row.note}"


def test_large_body_with_references_still_fails(tmp_path):
    # A references/ directory cannot waive the body size threshold.
    row = _row(_make(tmp_path, words=2600, references=True))
    assert row.verdict == "fail", f"got {row.verdict}: {row.note}"
    assert "FIX" in row.note


def test_large_body_without_references_fails(tmp_path):
    row = _row(_make(tmp_path, words=2600, references=False))
    assert row.verdict == "fail", f"got {row.verdict}: {row.note}"
