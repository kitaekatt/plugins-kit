"""Confirm the policy command travels once per delivery identity and can be run as printed."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from task_system import orchestrate_policy

REPO = Path(__file__).resolve().parents[2]
REFERENCE = REPO / "plugins/task-kit/skills/task/references/work-and-hand-off.md"


@pytest.mark.parametrize("interpreter_path", ["Scripts/python.exe", "bin/python", "bin/python3"])
def test_notice_command_runs_the_awesome_kit_venv_in_each_layout(tmp_path, interpreter_path):
    shell = shutil.which("sh")
    if os.name == "nt" or shell is None:
        pytest.skip("the test uses a shell script stand-in for each interpreter layout")
    base = tmp_path / "data root"
    interpreter = base / "plugins-kit/awesome-kit/.venv" / interpreter_path
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n", encoding="utf-8")
    interpreter.chmod(0o755)
    project = tmp_path / "project root"
    plugin = tmp_path / "awesome kit"
    notice = orchestrate_policy.render_notice(project, "sonnet")
    command = notice.split("`")[1]

    result = subprocess.run(
        [shell, "-c", command],
        env={**os.environ, "CLAUDE_BOOTSTRAP_DATA_ROOT": str(base), "AWESOME_KIT_ROOT": str(plugin)},
        capture_output=True, text=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        str(plugin / "skills/orchestrate/scripts/orchestration_guidance.py"),
        "--self", "sonnet", "--project-root", str(project),
    ]


@pytest.mark.parametrize("reset", ["new_context", "refresh"])
def test_unsuccessful_stdout_delivery_cannot_suppress_the_notice(tmp_path, reset):
    def broken_stdout(notice):
        assert notice and "orchestration_guidance.py" in notice
        raise BrokenPipeError("the hook's consumer closed stdout")

    options = {"project_root": tmp_path / "project", "data_dir": tmp_path / "data", "self_ref": "sonnet",
               "session_id": "sess-one", "report_error": pytest.fail}
    emitted: list[str | None] = []
    orchestrate_policy.deliver_notice(emitted.append, **options)
    with pytest.raises(BrokenPipeError):
        orchestrate_policy.deliver_notice(broken_stdout, **{reset: True}, **options)
    orchestrate_policy.deliver_notice(emitted.append, **options)
    orchestrate_policy.deliver_notice(emitted.append, **options)

    assert len(emitted) == 3
    assert emitted[0] == emitted[1] and orchestrate_policy.NOTICE in emitted[1]
    assert emitted[2] is None


def test_new_context_restores_distinct_project_and_alias_pairs_without_held_tasks(tmp_path):
    emitted: list[str | None] = []
    options = {"data_dir": tmp_path / "data", "session_id": "sess-one", "report_error": pytest.fail}
    first = tmp_path / "project-a"
    second = tmp_path / "project-b"

    for project, alias in ((first, "sonnet"), (second, "sonnet"), (first, "opus"), (first, "sonnet")):
        orchestrate_policy.deliver_notice(emitted.append, project_root=project, self_ref=alias, **options)
    orchestrate_policy.deliver_notice(emitted.append, project_root=second, self_ref=None,
                                      new_context=True, has_work=False, **options)
    orchestrate_policy.deliver_notice(emitted.append, project_root=first, self_ref="sonnet", **options)

    first_notice, second_notice, opus_notice, repeat, restored, work_again = emitted
    assert repeat is None and work_again is None
    assert restored.splitlines() == [first_notice, opus_notice, second_notice]


def test_work_reference_lists_the_exact_initialization_block_once():
    normalized = " ".join(REFERENCE.read_text(encoding="utf-8").split())
    start = normalized.index("prints one initialization block")
    end = normalized.index("Invoke EVERY emitted Skill line", start)
    inventory = normalized[start:end]
    ordered_parts = (
        "`== task init ... ==`",
        "one `Skill(skill: \"<name>\")` line per",
        "`task_ref: <project-relative task path>`",
        "`task_root: <project root>`",
        "an optional orchestrate render notice",
        "optional `agent_hint: <type>`",
        "the closing",
    )
    positions = [inventory.index(part) for part in ordered_parts]
    assert positions == sorted(positions)
    assert normalized.count("with these exact lines, in order:") == 1


def test_work_reference_points_to_the_installed_orchestrate_skill_step():
    reference = REFERENCE.read_text(encoding="utf-8")
    task_skill = (REPO / "plugins/task-kit/skills/task/SKILL.md").read_text(encoding="utf-8")
    assert "`awesome-kit:orchestrate` step 2" in reference
    assert "references/work-and-hand-off.md#orchestrate-policy" in task_skill
    for text in (reference, task_skill):
        assert "plugins/awesome-kit/skills/orchestrate" not in text
