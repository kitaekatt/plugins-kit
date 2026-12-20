"""End-to-end tests for the task-system state ops (Step 4).

Covers the spec section 7.1 verbs ``work`` / ``update`` /
``close`` / ``reopen``: the validate gate on work (errors AND warnings
both block, spec 9), the remote-ref error, auto-init promotion, the
Skill(...)/agent_hint emission, update's explicit-ref upsert + field-edit
persistence (lists REPLACE; unknown extra fields round-trip; the write
persists even with findings), the minimal log.md rotation reading (one dated
entry appended, plan.md untouched), and close/reopen preconditions.

All fixtures build under pytest tmp_path -- the real repo's tmp/, dev/, and
~/.claude are never touched.
"""

import datetime
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from bootstrap_guard import _REEXEC_SKIP_ENV
from task_system import state_ops
from task_system.state_ops import StateOpError
from task_system.validate import validate_ref

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TASK_CLI = (
    _REPO_ROOT
    / "plugins"
    / "task-kit"
    / "skills"
    / "task"
    / "scripts"
    / "task.py"
)

SCAFFOLD_FILES = ("CLAUDE.md", "plan.md", "log.md", "task.yaml")
LOCAL = "testhost"
OTHER = "definitely-not-this-host"


def run_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    """Run task.py in a subprocess, hermetically (same pattern as Steps 2-3)."""
    env = os.environ.copy()
    env[_REEXEC_SKIP_ENV] = "1"
    env["PYTHONPATH"] = str(_REPO_ROOT / "plugins" / "skills-kit")
    data_root = cwd / ".plugin-data"
    # The test process deliberately skips plugin-venv re-exec; this marker
    # lets the CLI use a fixture-local redirected data root without claiming
    # the real machine's task-kit data directory.
    fake_python = data_root / "plugins-kit" / "task-kit" / ".venv" / "bin" / "python"
    fake_python.parent.mkdir(parents=True, exist_ok=True)
    fake_python.write_text("test-only provisioned interpreter marker\n", encoding="utf-8")
    env["CLAUDE_BOOTSTRAP_DATA_ROOT"] = str(data_root)
    return subprocess.run(
        [sys.executable, str(_TASK_CLI), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=env,
    )


PLAN_MD_SCAFFOLD = "# Plan\n\n```yaml\ntask_items:\n  items: []\n```\n"


def make_task(
    project_root: Path,
    rel: str,
    *,
    yaml_text: str | None = None,
    **fields,
) -> Path:
    """Create a task folder at <project_root>/<rel> with a hand-off layout."""
    folder = project_root / rel
    folder.mkdir(parents=True)
    if yaml_text is not None:
        (folder / "task.yaml").write_text(yaml_text, encoding="utf-8")
    else:
        block = {
            "_schema_version": "1",
            "type": "hand-off",
            "title": "A task",
            "status": "active",
        }
        block.update(fields)
        (folder / "task.yaml").write_text(
            yaml.safe_dump({"task": block}, sort_keys=False), encoding="utf-8"
        )
    (folder / "plan.md").write_text(PLAN_MD_SCAFFOLD, encoding="utf-8")
    for fname in ("CLAUDE.md", "log.md"):
        (folder / fname).write_text("placeholder\n", encoding="utf-8")
    return folder


def read_block(folder: Path) -> dict:
    data = yaml.safe_load((folder / "task.yaml").read_text(encoding="utf-8"))
    return data["task"]


class TestWorkLib:
    def test_pass_returns_task_details(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a")
        result = state_ops.work("tmp/a", tmp_path)
        assert result.canonical == "tmp/a"
        assert result.folder == folder.resolve()

    def test_pass_surfaces_skills_and_agent_hint(self, tmp_path):
        make_task(
            tmp_path,
            "tmp/a",
            skills_to_invoke=["home-domain", "md-read"],
            agent_hint="backend-developer",
        )
        result = state_ops.work("tmp/a", tmp_path)
        assert result.skills_to_invoke == (
            *state_ops.BASELINE_SKILLS,
            "home-domain",
            "md-read",
        )
        assert result.agent_hint == "backend-developer"

    def test_baseline_skills_emitted_when_task_declares_none(self, tmp_path):
        make_task(tmp_path, "tmp/a")
        result = state_ops.work("tmp/a", tmp_path)
        assert result.skills_to_invoke == state_ops.BASELINE_SKILLS

    def test_baseline_skill_declared_by_task_is_not_duplicated(self, tmp_path):
        baseline = state_ops.BASELINE_SKILLS[0]
        make_task(tmp_path, "tmp/a", skills_to_invoke=[baseline, "home-domain"])
        result = state_ops.work("tmp/a", tmp_path)
        assert result.skills_to_invoke == (*state_ops.BASELINE_SKILLS, "home-domain")

    def test_error_finding_blocks(self, tmp_path):
        make_task(tmp_path, "tmp/a", status="bogus")  # out of vocabulary
        with pytest.raises(StateOpError) as exc_info:
            state_ops.work("tmp/a", tmp_path)
        assert exc_info.value.errors

    def test_warning_only_finding_blocks(self, tmp_path):
        # A dangling depends_on entry is a warning -- warnings gate work too
        # (spec 9: errors AND warnings both block).
        make_task(tmp_path, "tmp/a", depends_on=["tmp/gone"])
        with pytest.raises(StateOpError) as exc_info:
            state_ops.work("tmp/a", tmp_path)
        assert exc_info.value.errors == []
        assert exc_info.value.warnings

    def test_remote_ref_errors(self, tmp_path):
        with pytest.raises(StateOpError, match="remote"):
            state_ops.work(
                "tmp/elsewhere",
                tmp_path,
                ref_host=OTHER,
                local_host=LOCAL,
            )

    def test_missing_folder_errors_and_creates_nothing(self, tmp_path):
        # A mistyped path must fail rather than scaffold an empty task the
        # session then "works".
        with pytest.raises(StateOpError, match="no task folder at"):
            state_ops.work("tmp/fresh-spike", tmp_path)
        assert not (tmp_path / "tmp" / "fresh-spike").exists()

    def test_auto_init_promotion_at_tmp_path(self, tmp_path):
        result = state_ops.work("tmp/fresh-spike", tmp_path, allow_init=True)
        assert result.initialized is True
        folder = tmp_path / "tmp" / "fresh-spike"
        for fname in SCAFFOLD_FILES:
            assert (folder / fname).is_file(), fname
        # The promoted task validates active (init's invariant).
        check = validate_ref("tmp/fresh-spike", tmp_path)
        assert check.classification == "active"
        assert check.clean

    def test_dev_tasks_promotion_inits_then_blocks_on_warning(
        self, tmp_path
    ):
        # Inside a git repo, the freshly-initialized dev/tasks folder is
        # dirty, so it carries the uncommitted warning -- work blocks, but
        # the promotion ran a real init and the folder is KEPT (the
        # documented Step 4 reading).
        subprocess.run(
            ["git", "init", "-q", str(tmp_path)],
            check=True,
            capture_output=True,
        )
        with pytest.raises(StateOpError) as exc_info:
            state_ops.work("dev/tasks/durable", tmp_path, allow_init=True)
        assert any("uncommitted" in w for w in exc_info.value.warnings)
        folder = tmp_path / "dev" / "tasks" / "durable"
        for fname in SCAFFOLD_FILES:
            assert (folder / fname).is_file(), fname

    def test_deferred_status_does_not_block_work(self, tmp_path):
        # deferred mirrors closed here deliberately: work has no status
        # precondition, only a validate-findings gate (module docstring).
        # A finding-free deferred task works the same as a finding-free
        # closed one -- no bespoke deferred refusal.
        make_task(tmp_path, "tmp/a", status="deferred")
        result = state_ops.work("tmp/a", tmp_path)
        assert result.canonical == "tmp/a"

    def test_dev_tasks_promotion_outside_git_succeeds(self, tmp_path):
        # Outside any git repo the script cannot verify VCS state (no git
        # dependency): validate emits only an advisory note, so promotion
        result = state_ops.work(
            "dev/tasks/durable", tmp_path, allow_init=True
        )
        assert result.initialized is True
        folder = tmp_path / "dev" / "tasks" / "durable"

    def test_unsafe_stub_cannot_auto_init(self, tmp_path):
        # init would rewrite "UPPER" to "upper" -- promotion refuses rather
        # than creating a folder at a different path than the ref named.
        with pytest.raises(StateOpError, match="auto-init"):
            state_ops.work("tmp/UPPER", tmp_path, allow_init=True)
        assert not (tmp_path / "tmp" / "UPPER").exists()
        assert not (tmp_path / "tmp" / "upper").exists()

    def test_bare_stub_matching_nothing_errors(self, tmp_path):
        with pytest.raises(StateOpError, match="matches no task folder"):
            state_ops.work("no-such-stub", tmp_path)


class TestUpdateLib:
    def test_upsert_inits_when_folder_absent(self, tmp_path):
        result = state_ops.update("tmp/fresh", tmp_path)
        assert result.initialized is True
        folder = tmp_path / "tmp" / "fresh"
        for fname in SCAFFOLD_FILES:
            assert (folder / fname).is_file(), fname
        assert result.validation.classification == "active"
        assert result.validation.clean

    def test_each_field_edit_persists(self, tmp_path):
        make_task(tmp_path, "tmp/dep")  # keep depends_on non-dangling
        folder = make_task(tmp_path, "tmp/a")
        state_ops.update(
            "tmp/a",
            tmp_path,
            status="closed",
            priority="P1",
            description="new words",
            depends_on=["tmp/dep"],
            blocked_by=["tmp/dep"],
            agent_hint="backend-developer",
            skills_to_invoke=["home-domain"],
        )
        block = read_block(folder)
        assert block["status"] == "closed"
        assert block["priority"] == "P1"
        assert block["description"] == "new words"
        assert block["depends_on"] == ["tmp/dep"]
        assert block["blocked_by"] == ["tmp/dep"]
        assert block["agent_hint"] == "backend-developer"
        assert block["skills_to_invoke"] == ["home-domain"]

    def test_list_valued_edits_replace_stored_list(self, tmp_path):
        make_task(tmp_path, "tmp/c")
        folder = make_task(
            tmp_path, "tmp/a", skills_to_invoke=["one", "two"]
        )
        state_ops.update(
            "tmp/a", tmp_path, depends_on=["tmp/c"], skills_to_invoke=["three"]
        )
        block = read_block(folder)
        assert block["depends_on"] == ["tmp/c"]  # not appended to anything
        assert block["skills_to_invoke"] == ["three"]  # REPLACED, not merged

    def test_unknown_extra_fields_survive_round_trip(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a", custom_field="keepme")
        # A root-level sibling of the task block also round-trips.
        data = yaml.safe_load(
            (folder / "task.yaml").read_text(encoding="utf-8")
        )
        data["extra_root"] = {"nested": 1}
        (folder / "task.yaml").write_text(
            yaml.safe_dump(data, sort_keys=False), encoding="utf-8"
        )
        state_ops.update("tmp/a", tmp_path, priority="P2")
        after = yaml.safe_load(
            (folder / "task.yaml").read_text(encoding="utf-8")
        )
        assert after["task"]["custom_field"] == "keepme"
        assert after["task"]["priority"] == "P2"
        assert after["extra_root"] == {"nested": 1}

    def test_log_md_gets_one_dated_entry_plan_md_untouched(self, tmp_path):
        # Pins the Step 4 rotation reading: the script's mechanical share is
        # ONE dated log.md entry per update recording the edits; plan.md is
        # left to the skill layer (untouched by the script).
        folder = make_task(tmp_path, "tmp/a")
        plan_before = (folder / "plan.md").read_text(encoding="utf-8")
        log_before = (folder / "log.md").read_text(encoding="utf-8")
        state_ops.update("tmp/a", tmp_path, priority="P1")
        assert (folder / "plan.md").read_text(encoding="utf-8") == plan_before
        log_after = (folder / "log.md").read_text(encoding="utf-8")
        assert log_after.startswith(log_before)
        added = log_after[len(log_before):]
        today = datetime.date.today().isoformat()
        assert re.fullmatch(
            rf"- {today} \d{{2}}:\d{{2}}: update: priority = 'P1'\n", added
        )

    def test_update_without_edits_logs_a_refresh_entry(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a")
        state_ops.update("tmp/a", tmp_path)
        log = (folder / "log.md").read_text(encoding="utf-8")
        today = datetime.date.today().isoformat()
        assert re.search(
            rf"- {today} \d{{2}}:\d{{2}}: update: refresh \(no field edits\)\n\Z", log
        )

    def test_warning_case_still_persists_the_edit(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a")
        result = state_ops.update(
            "tmp/a", tmp_path, depends_on=["tmp/gone"]
        )
        assert result.validation.warnings  # dangling depends_on
        assert result.validation.classification == "active"
        assert read_block(folder)["depends_on"] == ["tmp/gone"]

    def test_status_deferred_accepted(self, tmp_path):
        # deferred is a stored status like any other in the vocabulary --
        # update just writes it, and re-validation classifies it clean.
        folder = make_task(tmp_path, "tmp/a")
        result = state_ops.update("tmp/a", tmp_path, status="deferred")
        assert read_block(folder)["status"] == "deferred"
        assert result.validation.classification == "deferred"
        assert result.validation.clean

    def test_invalid_value_persists_fix_forward(self, tmp_path):
        # update is a write op; validate reports. A bad value persists and
        # surfaces as a finding (the fix-forward posture).
        folder = make_task(tmp_path, "tmp/a")
        result = state_ops.update("tmp/a", tmp_path, status="bogus")
        assert result.validation.classification == "invalid"
        assert result.validation.errors
        assert read_block(folder)["status"] == "bogus"

    def test_remote_ref_errors(self, tmp_path):
        with pytest.raises(StateOpError, match="remote"):
            state_ops.update(
                "tmp/elsewhere",
                tmp_path,
                ref_host=OTHER,
                local_host=LOCAL,
            )
        assert not (tmp_path / "tmp" / "elsewhere").exists()


class TestCloseLib:
    def test_active_to_closed_folder_kept(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a")
        canonical = state_ops.close("tmp/a", tmp_path)
        assert canonical == "tmp/a"
        assert read_block(folder)["status"] == "closed"
        for fname in SCAFFOLD_FILES:
            assert (folder / fname).is_file(), fname

    def test_non_active_status_errors(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a", status="closed")
        with pytest.raises(StateOpError, match="active"):
            state_ops.close("tmp/a", tmp_path)
        assert read_block(folder)["status"] == "closed"

    def test_deferred_status_errors_same_as_closed(self, tmp_path):
        # close's own precondition is unconditionally "status == active", so
        # a deferred task is already rejected the same generic way a closed
        # one is -- no special-casing needed for the new status.
        folder = make_task(tmp_path, "tmp/a", status="deferred")
        with pytest.raises(StateOpError, match="active"):
            state_ops.close("tmp/a", tmp_path)
        assert read_block(folder)["status"] == "deferred"

    def test_missing_folder_errors(self, tmp_path):
        with pytest.raises(StateOpError, match="no task folder"):
            state_ops.close("tmp/ghost", tmp_path)


class TestReopenLib:
    def test_closed_to_active(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a", status="closed")
        result = state_ops.reopen("tmp/a", tmp_path)
        assert read_block(folder)["status"] == "active"
        assert result.validation.classification == "active"
        assert result.validation.clean
        assert result.initialized is False

    def test_tmp_archived_to_active(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a", status="archived")
        result = state_ops.reopen("tmp/a", tmp_path)
        assert read_block(folder)["status"] == "active"
        assert result.validation.classification == "active"

    def test_deferred_to_active(self, tmp_path):
        # deferred -> active needs no dedicated branch: reopen never
        # inspects the prior stored status (module docstring).
        folder = make_task(tmp_path, "tmp/a", status="deferred")
        result = state_ops.reopen("tmp/a", tmp_path)
        assert read_block(folder)["status"] == "active"
        assert result.validation.classification == "active"
        assert result.validation.clean

    def test_missing_folder_errors(self, tmp_path):
        with pytest.raises(StateOpError, match="cannot be reopened"):
            state_ops.reopen("tmp/ghost", tmp_path)

    @pytest.mark.parametrize("location", ["tmp", "dev/tasks"])
    def test_parked_folder_is_restored_to_the_live_root(
        self, tmp_path, location
    ):
        # Both roots park: tmp always, dev/tasks when git ignores the folder.
        # reopen restores from either parking directory before writing.
        parked = tmp_path / location / "archived-tasks" / "a"
        make_task(tmp_path, f"{location}/archived-tasks/a", status="archived")
        assert parked.is_dir()

        result = state_ops.reopen(f"{location}/a", tmp_path)

        folder = tmp_path / location / "a"
        assert folder.is_dir()
        assert not parked.exists()
        assert read_block(folder)["status"] == "active"
        assert result.canonical == f"{location}/a"


class TestWorkCLI:
    def test_pass_emits_skill_lines_and_agent_hint(self, tmp_path):
        folder = make_task(
            tmp_path,
            "tmp/a",
            skills_to_invoke=["home-domain", "md-read"],
            agent_hint="backend-developer",
        )
        proc = run_cli(
            ["work", "tmp/a", "--root", str(tmp_path)],
            tmp_path,
        )
        assert proc.returncode == 0, proc.stderr
        lines = proc.stdout.splitlines()
        prefix = [
            "== task init -- invoke each of these now, one Skill call each ==",
            *[f'Skill(skill: "{s}")' for s in state_ops.BASELINE_SKILLS],
            'Skill(skill: "home-domain")',
            'Skill(skill: "md-read")',
            "task_ref: tmp/a",
            f"task_root: {tmp_path}",
        ]
        index = len(prefix)
        assert lines[:index] == prefix
        assert lines[index].startswith("If this context already holds an orchestrate render for")
        assert lines[index + 1] == "agent_hint: backend-developer"
        assert lines[index + 2:] == [
            "== then: start the work now, dispatched per orchestrate -- "
            "do not implement inline in the main context. Before sending a final reply, "
            "check the task's open items. If authorized work can proceed, report the completed phase "
            "in commentary and start the next action. End the turn when the task is closed "
            "(task.py close), the user asks you to pause or redirect, or all remaining "
            "in-scope work is blocked. See references/work-and-hand-off.md Step 3. ==",
        ]

    def test_error_finding_exits_nonzero_findings_on_stderr(self, tmp_path):
        make_task(tmp_path, "tmp/a", status="bogus")
        proc = run_cli(
            ["work", "tmp/a", "--root", str(tmp_path)],
            tmp_path,
        )
        assert proc.returncode != 0
        assert proc.stdout == ""
        assert "error:" in proc.stderr
    def test_warning_only_finding_exits_nonzero(self, tmp_path):
        make_task(tmp_path, "tmp/a", depends_on=["tmp/gone"])
        proc = run_cli(
            ["work", "tmp/a", "--root", str(tmp_path)],
            tmp_path,
        )
        assert proc.returncode != 0
        assert "warning:" in proc.stderr
    def test_missing_folder_exits_nonzero_and_creates_nothing(
        self, tmp_path
    ):
        proc = run_cli(
            ["work", "tmp/fresh-spike", "--root", str(tmp_path)],
            tmp_path,
        )
        assert proc.returncode != 0
        assert "no task folder at" in proc.stderr
        assert not (tmp_path / "tmp" / "fresh-spike").exists()

    def test_auto_init_promotion(self, tmp_path):
        proc = run_cli(
            [
                "work",
                "--init",
                "tmp/fresh-spike",
                "--root",
                str(tmp_path),
            ],
            tmp_path,
        )
        assert proc.returncode == 0, proc.stderr
        folder = tmp_path / "tmp" / "fresh-spike"
        for fname in SCAFFOLD_FILES:
            assert (folder / fname).is_file(), fname
    def test_bare_stub_matching_nothing_exits_nonzero(self, tmp_path):
        proc = run_cli(
            [
                "work",
                "no-such-stub",
                "--root",
                str(tmp_path),
            ],
            tmp_path,
        )
        assert proc.returncode != 0
        assert "matches no task folder" in proc.stderr


class TestUpdateCLI:
    def test_no_ref_is_rejected_by_argparse(self, tmp_path):
        proc = run_cli(
            ["update", "--priority", "P1", "--root", str(tmp_path)],
            tmp_path,
        )
        assert proc.returncode != 0
        assert "required" in proc.stderr

    def test_repeatable_flags_replace_stored_lists(self, tmp_path):
        make_task(tmp_path, "tmp/c")
        make_task(tmp_path, "tmp/d")
        folder = make_task(tmp_path, "tmp/a", depends_on=["tmp/old"])
        proc = run_cli(
            [
                "update",
                "tmp/a",
                "--depends-on",
                "tmp/c",
                "--depends-on",
                "tmp/d",
                "--skill-to-invoke",
                "home-domain",
                "--root",
                str(tmp_path),
            ],
            tmp_path,
        )
        assert proc.returncode == 0, proc.stderr
        block = read_block(folder)
        assert block["depends_on"] == ["tmp/c", "tmp/d"]
        assert block["skills_to_invoke"] == ["home-domain"]

    def test_warning_case_exits_nonzero_but_edit_persists(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a")
        proc = run_cli(
            [
                "update",
                "tmp/a",
                "--depends-on",
                "tmp/gone",
                "--root",
                str(tmp_path),
            ],
            tmp_path,
        )
        assert proc.returncode != 0
        assert proc.stdout.strip() == "active"
        assert "warning:" in proc.stderr
        assert read_block(folder)["depends_on"] == ["tmp/gone"]

    def test_upsert_init_via_cli(self, tmp_path):
        proc = run_cli(
            [
                "update",
                "tmp/fresh",
                "--priority",
                "P3",
                "--root",
                str(tmp_path),
            ],
            tmp_path,
        )
        assert proc.returncode == 0, proc.stderr
        folder = tmp_path / "tmp" / "fresh"
        assert folder.is_dir()
        assert read_block(folder)["priority"] == "P3"


class TestCloseReopenCLI:
    def test_close_prints_closed_id(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a")
        proc = run_cli(
            ["close", "tmp/a", "--root", str(tmp_path)],
            tmp_path,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == "closed: tmp/a"
        assert read_block(folder)["status"] == "closed"

    def test_close_non_active_exits_nonzero(self, tmp_path):
        make_task(tmp_path, "tmp/a", status="archived")
        proc = run_cli(
            ["close", "tmp/a", "--root", str(tmp_path)],
            tmp_path,
        )
        assert proc.returncode != 0
        assert "active" in proc.stderr

    def test_reopen_prints_classification(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a", status="closed")
        proc = run_cli(
            ["reopen", "tmp/a", "--root", str(tmp_path)],
            tmp_path,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == "active"
        assert read_block(folder)["status"] == "active"

    def test_reopen_from_deferred_prints_active(self, tmp_path):
        folder = make_task(tmp_path, "tmp/a", status="deferred")
        proc = run_cli(
            ["reopen", "tmp/a", "--root", str(tmp_path)],
            tmp_path,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == "active"
        assert read_block(folder)["status"] == "active"

    def test_reopen_missing_folder_exits_nonzero(self, tmp_path):
        proc = run_cli(
            ["reopen", "tmp/ghost", "--root", str(tmp_path)],
            tmp_path,
        )
        assert proc.returncode != 0
        assert "cannot be reopened" in proc.stderr
