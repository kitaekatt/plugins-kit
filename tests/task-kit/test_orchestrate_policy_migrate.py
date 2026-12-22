from __future__ import annotations

import importlib.util
from pathlib import Path
import sys


SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "plugins/task-kit/skills/task/scripts/migrate_orchestrate_policy.py"
)
SPEC = importlib.util.spec_from_file_location("migrate_orchestrate_policy", SCRIPT)
assert SPEC and SPEC.loader
migration = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = migration
SPEC.loader.exec_module(migration)


def make_task(root: Path, name: str, claude_md: str | None) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "task.yaml").write_text("id: example\n", encoding="utf-8")
    if claude_md is not None:
        (folder / "CLAUDE.md").write_text(claude_md, encoding="utf-8")
    return folder


def test_apply_inserts_the_routing_rule_once(tmp_path):
    folder = make_task(
        tmp_path,
        "with-section",
        "# Task\n\n### Sub-agent orchestration -- main-context preservation\n\n- Existing user rule.\n",
    )
    path = folder / "CLAUDE.md"

    first = migration.migrate([tmp_path], apply=True)
    after_first = path.read_text(encoding="utf-8")
    second = migration.migrate([tmp_path], apply=True)

    assert first.files_changed == 1
    assert "- Existing user rule." in after_first
    assert after_first.count(migration.ROUTING_RULE) == 1
    assert second.files_changed == 0
    assert path.read_text(encoding="utf-8") == after_first


def test_file_without_orchestration_section_is_unchanged(tmp_path):
    folder = make_task(tmp_path, "no-section", "# Task\n\n## Other rules\n\nKeep this.\n")
    path = folder / "CLAUDE.md"
    before = path.read_bytes()

    result = migration.migrate([tmp_path], apply=True)

    assert result.files_changed == 0
    assert path.read_bytes() == before


def test_migration_skips_fenced_example_and_edits_the_real_heading(tmp_path):
    content = (
        "# Task\n\n```markdown\n"
        "### Sub-agent orchestration -- main-context preservation\n"
        "example stays untouched\n```\n\n"
        "### Sub-agent orchestration -- main-context preservation\n\n"
        "Live section.\n"
    )
    folder = make_task(tmp_path, "fenced", content)
    path = folder / "CLAUDE.md"

    result = migration.migrate([tmp_path], apply=True)

    updated = path.read_text(encoding="utf-8")
    fenced, live = updated.split("```\n\n", 1)
    assert result.files_changed == 1
    assert migration.ROUTING_RULE not in fenced
    assert f"- {migration.ROUTING_RULE}" in live


def test_fenced_copy_of_routing_rule_does_not_suppress_live_rule(tmp_path):
    content = (
        "# Task\n\n### Sub-agent orchestration -- main-context preservation\n\n"
        "```markdown\n- " + migration.ROUTING_RULE + "\n```\n\nLive section text.\n"
    )
    folder = make_task(tmp_path, "fenced-rule", content)
    path = folder / "CLAUDE.md"

    result = migration.migrate([tmp_path], apply=True)

    updated = path.read_text(encoding="utf-8")
    assert result.files_changed == 1
    assert updated.count(f"- {migration.ROUTING_RULE}") == 2
    assert updated.index(f"- {migration.ROUTING_RULE}") < updated.rindex(f"- {migration.ROUTING_RULE}")


def test_reports_pinned_policy_line_without_editing_it(tmp_path):
    original = (
        "# Task\n\n"
        "### Sub-agent orchestration -- main-context preservation\n\n"
        "Use the codex sol model [default] for implementation.\n"
    )
    folder = make_task(tmp_path, "pinned", original)
    path = folder / "CLAUDE.md"

    result = migration.migrate([tmp_path], apply=False)

    assert result.files_changed == 1
    assert len(result.pinned_lines) == 1
    assert result.pinned_lines[0].path == path
    assert result.pinned_lines[0].line_number == 5
    assert result.pinned_lines[0].text == "Use the codex sol model [default] for implementation."
    assert path.read_text(encoding="utf-8") == original


def test_migration_rule_matches_the_task_template_and_generated_scaffold(tmp_path):
    from task_system import init

    template = (
        Path(__file__).resolve().parents[2]
        / "plugins/task-kit/skills/task/references/handoff-claude-md.md"
    ).read_text(encoding="utf-8")
    example = (
        Path(__file__).resolve().parents[2]
        / "plugins/task-kit/skills/task/references/example-claude-md.md"
    ).read_text(encoding="utf-8")
    line = f"- {migration.ROUTING_RULE}"
    assert line in template
    assert line in example
    assert line in init._CLAUDE_MD_TEMPLATE
    folder = init.init_task("policy scaffold", tmp_path, dest="tmp")
    scaffold = (folder / "CLAUDE.md").read_text(encoding="utf-8")
    assert line in scaffold
    assert "quote the user's routing rulings here" not in scaffold
    assert "routing defaults: see task-kit" not in scaffold
    assert "When authoring this section" not in scaffold
