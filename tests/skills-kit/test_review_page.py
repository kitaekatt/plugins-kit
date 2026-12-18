"""Tests for md-domain's scripts/review_page.py: the standard audit review page.

Behaviors pinned: every finding must carry a valid default decision (the page
exists so the user can say "do the defaults"); a Serious finding's default is
the auditor's recommendation, any of its decisions, and it must carry a
one-line 'why' for it; the built page embeds the data
safely and shows the proposed change without expanding anything; resolve
returns every default, and applies the page's copied decisions over them.

Loaded via importlib under a unique module name (md-domain's scripts directory
ships many sibling scripts). Run:

    uv run --extra dev pytest tests/skills-kit/test_review_page.py -q
"""

import copy
import importlib.util
import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = (
    REPO_ROOT / "plugins" / "skills-kit" / "skills" / "md-domain" / "scripts" / "review_page.py"
)
_spec = importlib.util.spec_from_file_location("md_review_page_tool", TOOL_PATH)
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)


def _data():
    return {
        "audit_id": "demo-2026-12-18",
        "title": "Demo audit review",
        "headline": "2 of 3 files fail",
        "lede": "Nothing has been changed.",
        "files": {"CLAUDE.md": {"lane": "CLAUDE.md", "verdict": "NON-COMPLIANT", "lines": 250, "tokens": 4000}},
        "rows": [
            {"id": "1", "lane": "CLAUDE.md", "file": "CLAUDE.md", "line": 4, "kind": "Content fix",
             "crit": "stale_fact", "msg": "Says 73 lines; the file has 76.", "fix": "Drop the count.",
             "dest": [], "target": None, "short": False, "default": "apply"},
            {"id": "2", "lane": "CLAUDE.md", "file": "CLAUDE.md", "line": None, "kind": "Size relocation",
             "crit": "crp_size_signal", "msg": "250 lines, limit 200.", "fix": "Move X to docs/x.md.",
             "dest": ["docs/x.md"], "target": {"lines": 160}, "short": True, "default": "skip"},
            {"id": "3", "lane": "Skill", "file": "s/SKILL.md", "line": 9, "kind": "Serious",
             "crit": "secret_in_doc", "msg": "A token </script> is written in the doc.", "fix": "",
             "dest": [], "target": None, "short": False, "default": "discuss",
             "why": "Rotating the token needs its owner, so talk it through first."},
        ],
    }


def test_every_finding_needs_a_default():
    data = _data()
    del data["rows"][0]["default"]
    with pytest.raises(rp.ReviewDataError, match="needs a 'default'"):
        rp.validate(data)


@pytest.mark.parametrize(
    "row, change, message",
    [
        (0, {"default": "propose"}, "not one of"),
        (2, {"default": "apply"}, "needs the proposed change"),
        (2, {"why": ""}, "one-line 'why'"),
        (2, {"why": "Line one.\nLine two."}, "one-line 'why'"),
        (0, {"default": "apply", "fix": ""}, "needs the proposed change"),
        (1, {"default": "apply"}, "never applied"),
        (0, {"short": True}, "only a size relocation"),
    ],
)
def test_invalid_defaults_are_refused(row, change, message):
    data = _data()
    data["rows"][row].update(change)
    with pytest.raises(rp.ReviewDataError, match=message):
        rp.validate(data)


def test_serious_needs_a_why():
    data = _data()
    del data["rows"][2]["why"]
    with pytest.raises(rp.ReviewDataError, match="one-line 'why'"):
        rp.validate(data)


def test_serious_default_may_be_apply_and_do_the_defaults_takes_it():
    data = _data()
    data["rows"][2].update(default="apply", fix="Replace the token with ${TOKEN}.",
                           why="The token is live; removing it is the only safe state.")
    assert rp.validate(data) is data
    assert rp.resolve(data, None)["3"] == "apply"


def test_duplicate_ids_are_refused():
    data = _data()
    data["rows"][1]["id"] = "1"
    with pytest.raises(rp.ReviewDataError, match="duplicate id"):
        rp.validate(data)


def test_build_embeds_data_and_shows_the_change_unexpanded(tmp_path):
    page = rp.build(_data(), tmp_path)
    text = page.read_text(encoding="utf-8")
    assert "__REVIEW_DATA__" not in text and "__TITLE__" not in text
    assert "<title>Demo audit review</title>" in text
    block = re.search(r'<script id="review-data" type="application/json">(.*?)</script>', text, re.S)
    assert block, "the data block must survive a '</script>' inside a finding"
    embedded = json.loads(block.group(1))
    assert embedded["rows"][2]["msg"] == "A token </script> is written in the doc."
    assert embedded["rows"][2]["why"] == "Rotating the token needs its owner, so talk it through first."
    assert embedded["options"] == rp.OPTIONS
    assert "<details" not in text, "the proposed change must show without expanding"
    assert "do the defaults" in text


def test_built_page_is_ascii(tmp_path):
    text = rp.build(_data(), tmp_path).read_text(encoding="utf-8")
    assert text.isascii()


def test_resolve_with_no_decisions_takes_every_default():
    assert rp.resolve(_data(), None) == {"1": "apply", "2": "not executable", "3": "discuss"}


def test_resolve_applies_copied_decisions_over_defaults():
    copied = {"audit": "demo-2026-12-18", "totals": {},
              "changedFromRecommended": {"1": {"decision": "skip"}, "3": {"decision": "handled", "note": "rotated"}}}
    assert rp.resolve(_data(), copied) == {"1": "skip", "2": "not executable", "3": "handled"}


def test_resolve_refuses_decisions_for_another_audit_or_unknown_ids():
    with pytest.raises(rp.ReviewDataError, match="not 'demo"):
        rp.resolve(_data(), {"audit": "other", "changedFromRecommended": {}})
    with pytest.raises(rp.ReviewDataError, match="unknown finding id"):
        rp.resolve(_data(), {"audit": "demo-2026-12-18", "changedFromRecommended": {"9": {"decision": "skip"}}})
    with pytest.raises(rp.ReviewDataError, match="not one of"):
        rp.resolve(_data(), {"audit": "demo-2026-12-18", "changedFromRecommended": {"1": {"decision": "handled"}}})


def test_cli_exit_codes(tmp_path, capsys):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(_data()), encoding="utf-8")
    assert rp.main(["build", "--data", str(good), "--out", str(tmp_path / "out")]) == 0
    bad_data = copy.deepcopy(_data())
    del bad_data["rows"][0]["default"]
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(bad_data), encoding="utf-8")
    assert rp.main(["build", "--data", str(bad), "--out", str(tmp_path / "out2")]) == 1
    assert "needs a 'default'" in capsys.readouterr().err
    assert not (tmp_path / "out2").exists()
