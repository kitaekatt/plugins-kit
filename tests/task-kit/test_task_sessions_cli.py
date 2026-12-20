"""The working-session CLI: ``work`` registers and publishes, ``sessions`` lists / releases / publishes, and
``list`` / ``show`` / ``status`` display a task's registrations.

Every test runs the real ``task.py`` as a subprocess beneath a stand-in Claude process (``sessions_cli_support``),
against a real git repository with a bare remote. Each guard was shown to fail with its protection reverted; the
revert is named in the test's docstring.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from git_remote_support import git
from sessions_cli_support import HOST, TASK_CLI, Rig, codex_wrap, tree_digest

import task_session_start as hook
from task_system import orchestrate_policy, session_publish, sessions_cli
from task_system.sessions_config import SessionsConfigError, load_sessions_config

SID_A = "aaaaaaaa-0000-4000-8000-000000000001"
SID_B = "bbbbbbbb-0000-4000-8000-000000000002"
SID_C = "cccccccc-0000-4000-8000-000000000003"
FOREIGN_FILE = """\
_schema_version: 1
host: otherhost
machine: 0123456789abcdef
os_instance: linux
sessions:
- session_id: ffffffff-0000-4000-8000-00000000000f
  harness: claude-code
  task: alpha
  checkout: elsewhere
  registered_at: '{registered}'
  process:
    pid: 4242
    created: 1.5
    recorded_at: '{registered}'
"""


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig-empty"))


@pytest.fixture
def rig(tmp_path):
    built = Rig(tmp_path)
    yield built
    built.close()


@pytest.fixture
def alpha(rig):
    rig.add_task("alpha")
    return rig


def work(rig: Rig, harness, ref: str = "dev/tasks/alpha"):
    return rig.cli(harness, ["work", ref])


def session_lines(result) -> list[str]:
    return [line for line in result.stderr.splitlines() if line.startswith("session: ")]


def write_foreign(rig: Rig, hours_ago: int = 3) -> None:
    import datetime

    registered = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours_ago)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    path = rig.tasks / ".sessions" / "otherhost.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(FOREIGN_FILE.format(registered=registered), encoding="utf-8")


# -- work: register and publish ------------------------------------------------------------------------------


def test_work_registers_the_session_and_publishes_the_record(alpha):
    """Revert: drop the register_for_work call in _cmd_work -> no record, no commit, no push (red)."""
    rig = alpha
    harness = rig.harness(SID_A)
    rig.transcript(SID_A)

    result = work(rig, harness)

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("== task init -- invoke each of these now")
    assert session_lines(result) == [f"session: registered {HOST} on dev/tasks/alpha (session aaaaaaaa); published"]
    [record] = rig.records()
    assert record["session_id"] == SID_A and record["task"] == "alpha" and record["checkout"] == "project"
    assert record["transcript_path"] == f"~/.claude/projects/-rig-project/{SID_A}.jsonl"
    assert record["process"]["pid"] == harness.pid
    assert rig.remote_text(f".sessions/{HOST}.yaml") == rig.session_file().read_text(encoding="utf-8")
    assert git(rig.tasks, "status", "--porcelain").stdout == ""
    assert rig.local_files() == [], "the registration lives in git alone; the data directory holds locks only"


def test_work_and_session_start_deliver_policy_notice_once_per_context(alpha):
    rig = alpha
    rig.add_task("beta")
    harness = rig.harness(SID_A)
    notice = orchestrate_policy.NOTICE

    def work_as(ref, *flags):
        result = rig.cli(harness, ["work", f"dev/tasks/{ref}", *flags])
        assert result.returncode == 0, result.stderr
        return result.stdout

    def context(source):
        emitted: list[str] = []
        hook.run(json.dumps({"source": source, "session_id": SID_A, "cwd": str(rig.project),
                             "model": "claude-sonnet-4-6"}), rig.env(), data_dir=rig.data_dir,
                 emit=emitted.append, context_only=source == "resume")
        (raw,) = emitted
        return json.loads(raw)["hookSpecificOutput"]["additionalContext"]

    assert work_as("alpha", "--self", "sonnet").count(notice) == 1
    assert notice not in work_as("beta", "--self", "sonnet")
    for source in ("startup", "compact", "resume"):
        text = context(source)
        assert text.count(notice) == 1
        assert "dev/tasks/alpha" in text and "dev/tasks/beta" in text
        assert notice not in work_as("beta", "--self", "sonnet")
    assert notice in work_as("beta", "--self", "opus")
    refresh = work_as("beta", "--self", "sonnet", "--refresh-policy")
    assert orchestrate_policy.REFRESH_NOTICE in refresh and notice not in refresh
    assert notice not in work_as("beta", "--self", "sonnet")
    assert notice not in work_as("beta", "--self", "opus")


def _run_policy_hook(rig: Rig, source: str, cwd: Path, **fields: str) -> str:
    standalone = rig.home / ".local/share/python-standalone/python/bin/python3"
    standalone.parent.mkdir(parents=True, exist_ok=True)
    if not standalone.exists():
        standalone.symlink_to(rig.python)
    script = TASK_CLI.parents[3] / "hooks/sessionstart/session-start.sh"
    args = ["bash", str(script)]
    if source == "resume":
        args.append("--context-only")
    payload = {"source": source, "session_id": SID_A, "cwd": str(cwd), **fields}
    env = rig.env({"CLAUDE_PROJECT_DIR": str(rig.project)})
    env.pop("_BOOTSTRAP_GUARD_SKIP_REEXEC", None)
    env.pop("_BOOTSTRAP_GUARD_VENV_REEXEC", None)
    result = subprocess.run(args, input=json.dumps(payload), capture_output=True, text=True, check=True,
                            env=env)
    log = rig.data_dir / "sessions/session-start-hook.log"
    assert not log.exists(), log.read_text(encoding="utf-8") if log.exists() else ""
    assert result.stdout, result.stderr
    return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]


@pytest.mark.skipif(os.name == "nt", reason="exercises the POSIX hook with linked task roots")
@pytest.mark.parametrize("record", [True, False])
def test_compact_restores_each_project_notice_without_launch_project_records(alpha, record):
    rig = alpha
    if not record:
        rig.set_config(f"sessions:\n  host: {HOST}\n  record: false\n")
    harness = rig.harness(SID_A)
    physical = rig.base / "private tasks"
    rig.tasks.rename(physical)
    projects = [rig.base / "project b", rig.base / "project c"]
    for project in projects:
        (project / "dev").mkdir(parents=True)
        (project / "dev/tasks").symlink_to(physical, target_is_directory=True)
        args = [str(rig.python), str(TASK_CLI), "work", "dev/tasks/alpha",
                "--self", "sonnet", "--root", str(project)]
        first = harness.run(shlex.join(args))
        assert first.returncode == 0, first.stderr
        assert first.stdout.count("orchestration_guidance.py") == 1
        assert "orchestration_guidance.py" not in harness.run(shlex.join(args)).stdout
    assert (physical / ".sessions").exists() == record

    context = _run_policy_hook(rig, "compact", projects[0], model="claude-opus-4-6")
    assert context.count("orchestration_guidance.py") == len(projects)
    assert context.count("--self opus") == len(projects)
    for project in projects:
        assert context.count(f"--project-root {shlex.quote(str(project.resolve()))}") == 1


@pytest.mark.skipif(os.name == "nt", reason="exercises the POSIX hook and its printed shell command")
@pytest.mark.parametrize("source", ["compact", "resume"])
def test_model_less_hook_command_uses_work_alias_and_records_delivery(alpha, source, monkeypatch):
    rig = alpha
    rig.add_task("beta")
    monkeypatch.delenv("ORCHESTRATE_SELF", raising=False)
    harness = rig.harness(SID_A)
    result = rig.cli(harness, ["work", "dev/tasks/alpha", "--self", "sonnet"])
    assert result.returncode == 0, result.stderr
    assert "orchestration_guidance.py" in result.stdout

    context = _run_policy_hook(rig, source, rig.project)
    (command,) = [part for part in context.split("`") if "orchestration_guidance.py" in part]
    interpreter = rig.data_root / "plugins-kit/awesome-kit/.venv/bin/python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n", encoding="utf-8")
    interpreter.chmod(0o755)
    render = subprocess.run(["sh", "-c", command], env=rig.env({"AWESOME_KIT_ROOT": str(rig.base)}),
                            capture_output=True, text=True)
    assert render.returncode == 0, render.stderr
    assert render.stdout.splitlines()[1:] == ["--self", "sonnet", "--project-root", str(rig.project.resolve())]
    result = rig.cli(harness, ["work", "dev/tasks/beta", "--self", "sonnet"])
    assert result.returncode == 0, result.stderr
    assert "orchestration_guidance.py" not in result.stdout


def test_first_work_notice_allows_reuse_of_a_standalone_render(alpha):
    result = alpha.cli(alpha.harness(SID_A), ["work", "dev/tasks/alpha", "--self", "sonnet"])
    assert result.returncode == 0, result.stderr
    expected = (f"If this context already holds an orchestrate render for {alpha.project.resolve()} "
                "and sonnet, reuse it; otherwise run: ")
    assert expected in result.stdout


def test_work_stdout_and_exit_code_are_what_they_were_without_registration(alpha):
    """Revert: print the session lines to stdout instead of stderr -> the stdout comparison fails (red)."""
    rig = alpha
    plain = rig.plain(["work", "dev/tasks/alpha"])
    registered = work(rig, rig.harness(SID_A))
    refused = work(rig, rig.harness(SID_B, extra_env={"TASK_KIT_AGENT_DEPTH": "1"}))

    assert plain.returncode == registered.returncode == refused.returncode == 0
    assert plain.stdout == registered.stdout == refused.stdout
    assert plain.stdout.count(orchestrate_policy.NOTICE) == 1
    assert plain.stderr == ""
    assert session_lines(registered) and session_lines(refused)


def test_nothing_is_registered_or_printed_outside_a_claude_code_subprocess(alpha):
    rig = alpha

    result = rig.plain(["work", "dev/tasks/alpha"])

    assert result.returncode == 0 and result.stderr == ""
    assert not (rig.tasks / ".sessions").exists()
    assert not (rig.data_dir / "sessions").exists()


def test_a_blocked_work_registers_nothing(alpha):
    """Revert: register before state_ops.work (the gate) -> the blocked task is still registered (red)."""
    rig = alpha
    (rig.tasks / "alpha" / "task.yaml").write_text(
        (rig.tasks / "alpha" / "task.yaml").read_text(encoding="utf-8") + "\n", encoding="utf-8")
    (rig.tasks / "alpha" / "plan.md").write_text("changed but uncommitted\n", encoding="utf-8")  # validate warns
    harness = rig.harness(SID_A)

    result = work(rig, harness)

    assert result.returncode == 1 and "validate blocks work" in result.stderr
    assert result.stdout == "" and session_lines(result) == []
    assert not (rig.tasks / ".sessions").exists()


def test_a_missing_task_folder_registers_nothing(alpha):
    rig = alpha

    result = work(rig, rig.harness(SID_A), "dev/tasks/no-such-task")

    assert result.returncode == 1 and session_lines(result) == []
    assert not (rig.tasks / ".sessions").exists()


def test_a_task_under_tmp_registers_locally_and_never_touches_git(rig):
    """Revert: publish for a tmp root too -> the line names a repository, not 'local only' (red)."""
    rig.add_task("scratch", "tmp")
    harness = rig.harness(SID_A)

    result = work(rig, harness, "tmp/scratch")

    assert result.returncode == 0, result.stderr
    assert session_lines(result) == [
        f"session: registered {HOST} on tmp/scratch (session aaaaaaaa); local only: tmp is machine-local"]
    assert (rig.project / "tmp" / ".sessions" / f"{HOST}.yaml").is_file()
    assert not (rig.tasks / ".sessions").exists()
    assert git(rig.remote, "log", "--oneline", "-3").stdout.count("\n") == 1  # the seed commit only


def test_a_non_publishable_durable_root_reports_the_refusal_and_work_still_works(alpha):
    """Revert: remove the preflight call -> the record is written although git ignores it (red)."""
    rig = alpha
    (rig.tasks / ".git" / "info" / "exclude").write_text(".sessions/\n", encoding="utf-8")
    harness = rig.harness(SID_A)

    result = work(rig, harness)

    assert result.returncode == 0 and result.stdout.startswith("== task init")
    [line] = session_lines(result)
    assert line.startswith("session: not registered: git ignores .sessions/ in ")
    assert not (rig.tasks / ".sessions").exists()
    assert rig.local_files() == []


def test_a_durable_root_without_an_upstream_is_refused_the_same_way(alpha):
    rig = alpha
    git(rig.tasks, "branch", "--unset-upstream")

    result = work(rig, rig.harness(SID_A))

    assert result.returncode == 0
    [line] = session_lines(result)
    assert line.startswith("session: not registered: ") and "upstream" in line
    assert not (rig.tasks / ".sessions").exists()


def test_offline_the_record_is_committed_and_the_line_says_it_is_unpublished(alpha):
    """Revert: skip the publish call -> the record stays an uncommitted edit and git status is dirty (red)."""
    rig = alpha
    good_url = rig.go_offline()
    harness = rig.harness(SID_A)

    result = work(rig, harness)

    assert result.returncode == 0 and result.stdout.startswith("== task init")
    [line] = session_lines(result)
    assert line.startswith(f"session: registered {HOST} on dev/tasks/alpha (session aaaaaaaa); "
                           "committed; not published: fetch failed: ")
    assert session_publish.CANNOT_SEE in line
    rel = f".sessions/{HOST}.yaml"
    assert git(rig.tasks, "status", "--porcelain", "--", rel).stdout == ""
    assert git(rig.tasks, "log", "-1", "--format=%s", "--", rel).stdout.strip() == f"task-kit sessions: {HOST}"
    assert not rig.remote_has(rel)

    rig.go_online(good_url)
    drained = rig.cli(harness, ["sessions", "publish"])
    assert drained.returncode == 0, drained.stdout + drained.stderr
    assert "published" in drained.stdout
    assert rig.remote_has(rel)


def test_sessions_publish_exits_nonzero_while_the_record_cannot_be_published(alpha):
    rig = alpha
    rig.go_offline()
    harness = rig.harness(SID_A)
    work(rig, harness)

    result = rig.cli(harness, ["sessions", "publish"])

    assert result.returncode == 1 and "not published: fetch failed" in result.stdout


def test_sessions_publish_with_nothing_pending_succeeds(alpha):
    rig = alpha
    harness = rig.harness(SID_A)
    work(rig, harness)

    result = rig.cli(harness, ["sessions", "publish"])

    assert result.returncode == 0 and "nothing to publish" in result.stdout


def test_a_dashboard_run_never_registers(alpha):
    """Revert: remove the in_dashboard_run check -> the run registers and commits (red)."""
    rig = alpha

    result = work(rig, rig.harness(SID_A, extra_env={"TASK_KIT_AGENT_DEPTH": "1"}))

    assert result.returncode == 0
    [line] = session_lines(result)
    assert line.startswith("session: not registered: this is a dashboard run")
    assert not (rig.tasks / ".sessions").exists()


def test_sessions_record_false_registers_nothing(alpha):
    """Revert: ignore the config -> the record is written (red)."""
    rig = alpha
    rig.set_config(f"sessions:\n  host: {HOST}\n  record: false\n")

    result = work(rig, rig.harness(SID_A))

    assert result.returncode == 0
    assert session_lines(result) == [
        "session: not registered: sessions.record is false; this session has NOT claimed the task"]
    assert not (rig.tasks / ".sessions").exists()


def test_an_unusable_sessions_config_is_reported_not_swallowed(alpha):
    rig = alpha
    rig.set_config("sessions:\n  recrod: false\n")

    result = work(rig, rig.harness(SID_A))

    assert result.returncode == 0
    [line] = session_lines(result)
    assert line.startswith("session: not registered: ") and "unknown sessions keys ['recrod']" in line


def test_an_unidentifiable_harness_process_is_reported(alpha):
    rig = alpha
    harness = rig.harness(SID_A)

    result = harness.run("env -u CLAUDE_PID " + rig.command(["work", "dev/tasks/alpha"]))

    assert result.returncode == 0
    [line] = session_lines(result)
    assert line.startswith("session: not registered: CLAUDE_PID is not set")
    assert line.endswith("; this session has NOT claimed the task")
    assert not (rig.tasks / ".sessions").exists()


# -- work: a Codex session -----------------------------------------------------------------------------------


def test_work_in_codex_registers_the_codex_thread_and_says_so(alpha):
    """Revert: register_for_work's early return on a missing CLAUDE_CODE_SESSION_ID -> no line, no record (red)."""
    rig = alpha
    codex = rig.codex_harness(SID_C)

    result = work(rig, codex)

    assert result.returncode == 0, result.stderr
    assert session_lines(result) == [
        f"session: registered {HOST} on dev/tasks/alpha (Codex thread cccccccc); published"]
    [record] = rig.records()
    assert record["session_id"] == SID_C and record["harness"] == "codex"
    assert record["process"]["pid"] == codex.pid
    assert record["transcript_path"] == f"~/.codex/sessions/2026/12/01/rollout-2026-12-01T13-03-37-{SID_C}.jsonl"
    assert rig.remote_text(f".sessions/{HOST}.yaml") == rig.session_file().read_text(encoding="utf-8")


def test_a_codex_registration_is_released_by_its_own_thread(alpha):
    rig = alpha
    codex = rig.codex_harness(SID_C)
    work(rig, codex)

    released = rig.cli(codex, ["sessions", "release", "dev/tasks/alpha"])

    assert released.returncode == 0, released.stderr
    assert rig.records() == []


def test_codex_without_a_codex_process_is_reported_not_silent(alpha):
    """The reported bug's shape when no harness process can be found: a line, never silence."""
    rig = alpha

    result = rig.plain(["work", "dev/tasks/alpha"], extra_env={"CODEX_THREAD_ID": SID_C})

    assert result.returncode == 0
    [line] = session_lines(result)
    assert line.startswith("session: not registered: CODEX_THREAD_ID is set but no ancestor process is named codex")
    assert line.endswith("; this session has NOT claimed the task")
    assert not (rig.tasks / ".sessions").exists()


def test_codex_started_from_a_claude_tool_command_registers_codex_the_nearer_harness(alpha):
    """Both harnesses' variables are set; the nearer harness process is the caller."""
    rig = alpha
    claude = rig.harness(SID_A)
    rig.codex_transcript(SID_C)

    result = claude.run(f"CODEX_THREAD_ID={SID_C} " + codex_wrap(rig.codex, rig.command(["work", "dev/tasks/alpha"])))

    assert result.returncode == 0, result.stderr
    [record] = rig.records()
    assert record["session_id"] == SID_C and record["harness"] == "codex"
    assert record["process"]["pid"] != claude.pid


def test_the_session_line_comes_before_the_instruction_to_start(alpha):
    """Revert: register after _emit_work -> the start directive precedes the session line (red)."""
    rig = alpha
    codex = rig.codex_harness(SID_C)

    result = codex.run(rig.command(["work", "dev/tasks/alpha"]) + " 2>&1")

    lines = result.stdout.splitlines()
    session_at = next(i for i, line in enumerate(lines) if line.startswith("session: "))
    start_at = next(i for i, line in enumerate(lines) if line.startswith("== task init"))
    assert session_at < start_at


# -- work: several registrations -----------------------------------------------------------------------------


def test_a_running_session_on_the_same_task_is_reported_and_both_show(alpha):
    rig = alpha
    first = rig.harness(SID_A)
    work(rig, first)

    second = work(rig, rig.harness(SID_B))

    lines = session_lines(second)
    assert lines[0].startswith(f"session: registered {HOST} on dev/tasks/alpha (session bbbbbbbb)")
    assert lines[1] == f"session: also working this task: {HOST} running <1m (session aaaaaaaa)"
    assert {r["session_id"] for r in rig.records()} == {SID_A, SID_B}


def test_a_second_task_names_the_first_the_session_still_holds(alpha):
    rig = alpha
    rig.add_task("beta")
    harness = rig.harness(SID_A)
    work(rig, harness)

    result = work(rig, harness, "dev/tasks/beta")

    assert "session: this session also holds alpha" in session_lines(result)
    assert {r["task"] for r in rig.records()} == {"alpha", "beta"}


def test_a_not_running_registration_by_another_session_is_kept_and_the_release_command_is_named(alpha):
    """The takeover policy REFUSES (sessions.not_running_takeover_policy); work reports the kept record.

    Revert: drop the kept_not_running lines -> the release command is never named (red).
    """
    rig = alpha
    first = rig.harness(SID_A)
    work(rig, first)
    first.close()

    result = work(rig, rig.harness(SID_B))

    assert result.returncode == 0
    lines = session_lines(result)
    assert lines[0].startswith(f"session: registered {HOST} on dev/tasks/alpha (session bbbbbbbb)")
    kept = [line for line in lines if line.startswith("session: kept: ")]
    assert len(kept) == 1
    assert "its process is not running" in kept[0] and "task sessions release dev/tasks/alpha --all-local" in kept[0]
    assert {r["session_id"] for r in rig.records()} == {SID_A, SID_B}


def test_work_again_in_the_same_session_refreshes_instead_of_duplicating(alpha):
    rig = alpha
    harness = rig.harness(SID_A)
    work(rig, harness)

    result = work(rig, harness)

    assert session_lines(result)[0].startswith(f"session: refreshed {HOST} on dev/tasks/alpha (session aaaaaaaa)")
    assert len(rig.records()) == 1


# -- sessions release ----------------------------------------------------------------------------------------


def test_handoff_without_a_checker_removes_the_registration_and_publishes(alpha):
    rig = alpha
    harness = rig.harness(SID_A)
    work(rig, harness)
    assert len(rig.records()) == 1

    result = rig.cli(harness, ["sessions", "handoff", "dev/tasks/alpha"])

    assert result.returncode == 0, result.stderr
    assert result.stdout == (f"session: released {HOST} from dev/tasks/alpha "
                             "(1 registration: session aaaaaaaa); published\n")
    assert rig.records() == []
    assert yaml.safe_load(rig.remote_text(f".sessions/{HOST}.yaml"))["sessions"] == []
    assert rig.local_files() == []


@pytest.mark.parametrize("outcome", [
    "unavailable", "pending", "dirty-task", "unpushed-task", "local-remote", "loopback-remote",
    "local-task-remote", "loopback-task-remote", "wrong-owner", "complete",
])
def test_handoff_waits_for_the_git_kit_finish_check(alpha, outcome):
    rig = alpha
    git(rig.project, "init", "-q")
    url = {
        "local-remote": str(rig.remote),
        "loopback-remote": "ssh://git@[::1]/afterplay.git",
    }.get(outcome, "https://example.invalid/afterplay.git")
    git(rig.project, "remote", "add", "origin", url)
    config = rig.project / ".claude/bootstrap.json"
    config.parent.mkdir()
    config.write_text('{"task_kit":{"pre_handoff":"git-kit"}}', encoding="utf-8")
    claude = rig.home / ".claude"
    plugins = claude / "plugins"
    install = plugins / "cache/plugins-kit/git-kit/0.67.2"
    checker = install / "scripts/worktrees.py"
    checker.parent.mkdir(parents=True)
    (install / "bootstrap.json").write_text("{}", encoding="utf-8")
    registry = {"git-kit@plugins-kit": [{"installPath": str(install), "version": "0.67.2"}]}
    (plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": registry}), encoding="utf-8")
    selector = ["--task", "dev/tasks/alpha"]
    proof = ["--handoff-ref", "origin/continue-alpha", "--handoff-sha", "a" * 40]
    checker_output = json.dumps({"outcome": outcome, "worktrees": []})
    checker.write_text(
        "import sys\nfrom pathlib import Path\n"
        f"assert sys.argv[1:] == {['finish', *selector, *proof, '--repo', str(rig.project)]!r}\n"
        f"assert {SID_A!r} in Path({str(rig.session_file())!r}).read_text()\n"
        + ("sys.exit('Git Kit: private local files remain')\n" if outcome == "unavailable" else
           f"print({checker_output!r})\n"),
        encoding="utf-8",
    )
    ssh = rig.base / "fixture_ssh.py"
    ssh.write_text(
        "import os, shlex, sys\n"
        "assert len(sys.argv) == 3 and sys.argv[1] == 'git@example.invalid'\n"
        "command, path = shlex.split(sys.argv[2])\n"
        "assert command in {'git-upload-pack', 'git-receive-pack'} and path == '/tasks.git'\n"
        f"os.execvp('git', ['git', command.removeprefix('git-'), {str(rig.remote)!r}])\n",
        encoding="utf-8",
    )
    environment = {
        "CLAUDE_CONFIG_DIR": str(claude),
        "BOOTSTRAP_PYTHON": sys.executable,
        "GIT_SSH_COMMAND": shlex.join([sys.executable, str(ssh)]),
        "GIT_SSH_VARIANT": "simple",
    }
    start_session = rig.codex_harness if outcome == "wrong-owner" else rig.harness
    harness = start_session(SID_A, extra_env=environment)
    assert work(rig, harness).returncode == 0
    before = rig.remote_text(f".sessions/{HOST}.yaml")
    if outcome in {"dirty-task", "unpushed-task"}:
        context = rig.tasks / "alpha/context.txt"
        context.write_text("The next session needs this.\n", encoding="utf-8")
        if outcome == "unpushed-task":
            git(rig.tasks, "add", "--", "alpha/context.txt")
            git(rig.tasks, "commit", "-m", "Add continuation context")
    if outcome != "local-task-remote":
        task_remote = ("git@localhost:/tasks.git" if outcome == "loopback-task-remote" else
                       "ssh://git@example.invalid/tasks.git")
        git(rig.tasks, "remote", "set-url", "origin", task_remote)

    if outcome == "wrong-owner":
        rig.codex_transcript(SID_B)
        harness.clear(SID_B)
    result = rig.cli(harness, ["sessions", "handoff", "alpha", *proof])

    if outcome != "complete":
        expected = {
            "unavailable": "private local files remain",
            "pending": "did not complete closeout",
            "dirty-task": "uncommitted changes",
            "unpushed-task": "differs from the published folder",
            "local-remote": "needs a network remote",
            "loopback-remote": "needs a network remote",
            "local-task-remote": "task repository upstream needs a network remote",
            "loopback-task-remote": "task repository upstream needs a network remote",
            "wrong-owner": "no registration for this session",
        }[outcome]
        assert result.returncode == 1 and expected in result.stderr
        assert [record["session_id"] for record in rig.records()] == [SID_A]
        assert rig.remote_text(f".sessions/{HOST}.yaml") == before
    else:
        assert result.returncode == 0, result.stderr
        assert rig.records() == []
        assert yaml.safe_load(rig.remote_text(f".sessions/{HOST}.yaml"))["sessions"] == []


def test_release_removes_only_the_callers_registration(alpha):
    rig = alpha
    first, second = rig.harness(SID_A), rig.harness(SID_B)
    work(rig, first)
    work(rig, second)

    rig.cli(first, ["sessions", "release", "dev/tasks/alpha"])

    assert [r["session_id"] for r in rig.records()] == [SID_B]


def test_release_with_nothing_registered_says_so_and_succeeds(alpha):
    rig = alpha
    harness = rig.harness(SID_A)

    result = rig.cli(harness, ["sessions", "release", "dev/tasks/alpha"])

    assert result.returncode == 0
    assert result.stdout.startswith(f"session: nothing to release for dev/tasks/alpha on {HOST}")


def test_release_all_local_removes_every_local_registration_from_a_plain_shell(alpha):
    """Revert: pass all_local=False in release_command -> the plain shell has no identity and exits 1 (red)."""
    rig = alpha
    first, second = rig.harness(SID_A), rig.harness(SID_B)
    work(rig, first)
    work(rig, second)
    first.close()
    second.close()

    result = rig.plain(["sessions", "release", "dev/tasks/alpha", "--all-local"])

    assert result.returncode == 0, result.stderr
    assert "released" in result.stdout and "(2 registrations: " in result.stdout and "published" in result.stdout
    assert rig.records() == []
    assert yaml.safe_load(rig.remote_text(f".sessions/{HOST}.yaml"))["sessions"] == []


def test_release_without_all_local_outside_a_session_names_the_flag(alpha):
    rig = alpha
    harness = rig.harness(SID_A)
    work(rig, harness)

    result = rig.plain(["sessions", "release", "dev/tasks/alpha"])

    assert result.returncode == 1 and "--all-local" in result.stderr and result.stdout == ""
    assert len(rig.records()) == 1


def test_release_on_a_closed_task_still_removes_the_registration(alpha):
    rig = alpha
    harness = rig.harness(SID_A)
    work(rig, harness)
    assert rig.cli(harness, ["close", "dev/tasks/alpha"]).returncode == 0

    result = rig.cli(harness, ["sessions", "release", "dev/tasks/alpha"])

    assert result.returncode == 0 and rig.records() == []


def test_release_offline_still_releases_locally_and_says_what_is_pending(alpha):
    rig = alpha
    harness = rig.harness(SID_A)
    work(rig, harness)
    rig.go_offline()

    result = rig.cli(harness, ["sessions", "release", "dev/tasks/alpha"])

    assert result.returncode == 0 and "committed; not published: fetch failed" in result.stdout
    assert rig.records() == []


# -- list / show / status display ----------------------------------------------------------------------------


def test_list_show_and_status_display_running_not_running_and_unverified(alpha):
    """Revert (each): drop working_suffix in _format_list_line / the working: lines in show / the sessions: block
    in status / the _attach_sessions call in collect_listing -> the matching assertion fails (red)."""
    rig = alpha
    write_foreign(rig, hours_ago=3)
    live = rig.harness(SID_A)
    work(rig, live)
    gone = rig.harness(SID_B)
    work(rig, gone)
    gone.close()

    listed = rig.plain(["list"])
    shown = rig.plain(["show", "dev/tasks/alpha"])
    status = rig.plain(["status", "dev/tasks/alpha"])

    assert listed.returncode == shown.returncode == status.returncode == 0
    task_line = next(line for line in listed.stdout.splitlines() if "| dev/tasks/alpha |" in line)
    cells = [cell.strip() for cell in task_line.strip("|").split("|")]
    # Session column: each registered session by name (no transcript title, so its 8-character id).
    assert cells[2] == "aaaaaaaa, bbbbbbbb, ffffffff"
    assert cells[3] == "dev/tasks/alpha"
    working = [line for line in shown.stdout.splitlines() if line.startswith("working: ")]
    assert len(working) == 3
    assert working[0].startswith(f"working: {HOST} running (project, session aaaaaaaa, since ")
    assert working[1].startswith(f"working: {HOST} not running (project, session bbbbbbbb, since ")
    assert working[2].startswith("working: otherhost unverified (elsewhere, session ffffffff, since ")
    assert "sessions:\n" in status.stdout
    block = status.stdout.split("sessions:\n", 1)[1].splitlines()[:3]
    assert [line.strip().split(" ")[:2] for line in block] == [[HOST, "running"], [HOST, "not"], ["otherhost", "unverified"]]


def test_show_and_status_without_registrations(alpha):
    rig = alpha

    shown = rig.plain(["show", "dev/tasks/alpha"])
    status = rig.plain(["status", "dev/tasks/alpha"])
    listed = rig.plain(["list"])

    assert shown.stdout.splitlines()[-1] == "working: -"
    assert "sessions: none" in status.stdout.splitlines()
    assert "[working" not in listed.stdout
    assert listed.stderr == ""


def test_list_json_and_yaml_carry_sessions_per_task(alpha):
    """Revert: drop the sessions key in _view_dict -> KeyError (red)."""
    rig = alpha
    write_foreign(rig)
    harness = rig.harness(SID_A)
    work(rig, harness)

    as_json = json.loads(rig.plain(["list", "--format", "json"]).stdout)
    as_yaml = yaml.safe_load(rig.plain(["list", "--format", "yaml"]).stdout)

    [task] = as_json["tasks"]
    states = {(s["host"], s["state"]) for s in task["sessions"]}
    assert states == {(HOST, "running"), ("otherhost", "unverified")}
    mine = next(s for s in task["sessions"] if s["host"] == HOST)
    assert mine["session_id"] == SID_A and mine["checkout"] == "project" and mine["this_machine"] is True
    assert as_yaml["tasks"][0]["sessions"] == task["sessions"]


def test_a_task_without_a_sessions_directory_costs_no_machine_lookup(alpha, monkeypatch):
    rig = alpha

    def fail(*args, **kwargs):
        raise AssertionError("the machine must not be identified when no .sessions directory exists")

    monkeypatch.setattr(sessions_cli.machine_module, "current", fail)
    reader = sessions_cli.SessionReader()

    assert reader.records_for(rig.project, "dev/tasks", "alpha") == ()
    assert reader.notes == []


def test_sessions_lists_states_and_pending_files(alpha):
    rig = alpha
    write_foreign(rig)
    live = rig.harness(SID_A)
    work(rig, live)
    rig.go_offline()
    work(rig, rig.harness(SID_B))

    text = rig.cli(live, ["sessions"])
    as_json = json.loads(rig.cli(live, ["sessions", "list", "--format", "json"]).stdout)

    assert text.returncode == 0
    assert text.stdout.splitlines()[0] == f"Working sessions (this machine: {HOST}):"
    assert any(f"dev/tasks/alpha  {HOST} running (project, " in line for line in text.stdout.splitlines())
    assert any("otherhost unverified (registered 3h ago)" in line for line in text.stdout.splitlines())
    assert "Pending publication" in text.stdout and f".sessions/{HOST}.yaml" in text.stdout
    assert {(s["task"], s["host"], s["state"]) for s in as_json["sessions"]} == {
        ("dev/tasks/alpha", HOST, "running"), ("dev/tasks/alpha", "otherhost", "unverified")}
    assert as_json["pending"][0]["files"] == [f".sessions/{HOST}.yaml"]


def test_sessions_root_flag_works_before_and_after_the_subcommand(alpha, tmp_path):
    """Revert: drop default=argparse.SUPPRESS from `sessions list --root` -> the parent's --root is overwritten by
    the subparser default and the listing reads the current directory instead (red)."""
    rig = alpha
    harness = rig.harness(SID_A)
    work(rig, harness)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([str(rig.python), str(TASK_CLI), *args], capture_output=True, text=True,
                              cwd=elsewhere, env=rig.env())

    before = run("sessions", "--root", str(rig.project), "list")
    after = run("sessions", "list", "--root", str(rig.project))
    bare = run("sessions", "--root", str(rig.project))

    for done in (before, after, bare):
        assert done.returncode == 0, done.stderr
        assert "dev/tasks/alpha" in done.stdout and "running" in done.stdout


# -- read verbs never write ----------------------------------------------------------------------------------


def test_the_read_verbs_leave_every_byte_alone(alpha):
    """Revert: have list_command call session_publish.publish -> the repository lock file appears (red)."""
    rig = alpha
    write_foreign(rig)
    live, gone = rig.harness(SID_A), rig.harness(SID_B)
    work(rig, live)
    work(rig, gone)
    gone.close()
    before = tree_digest(rig.project, rig.data_root, rig.remote)

    for args in (["list"], ["list", "--format", "json"], ["show", "dev/tasks/alpha"], ["status", "dev/tasks/alpha"],
                 ["sessions"], ["sessions", "list", "--format", "json"]):
        done = rig.cli(live, args)
        assert done.returncode == 0, (args, done.stderr)

    assert tree_digest(rig.project, rig.data_root, rig.remote) == before


# -- units ---------------------------------------------------------------------------------------------------


def test_the_sessions_config_defaults_and_refusals(tmp_path):
    path = tmp_path / "task.local.yaml"
    assert load_sessions_config(path).record is True and load_sessions_config(path).host is None
    path.write_text("project_directories: ['/x']\ndashboard: {}\n", encoding="utf-8")
    assert load_sessions_config(path).record is True
    path.write_text("sessions:\n  record: false\n  host: Box-1\n", encoding="utf-8")
    config = load_sessions_config(path)
    assert config.record is False and config.host == "Box-1"
    for bad in ("sessions: [1]\n", "sessions:\n  record: 'no'\n", "sessions:\n  host: 3\n", "sessions:\n  speed: 1\n"):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(SessionsConfigError):
            load_sessions_config(path)


def test_age_formatting():
    import datetime

    now = datetime.datetime(2026, 10, 21, 12, 0, 0, tzinfo=datetime.timezone.utc)
    assert sessions_cli.format_age("2026-10-21T11:59:30Z", now) == "<1m"
    assert sessions_cli.format_age("2026-10-21T11:55:00Z", now) == "5m"
    assert sessions_cli.format_age("2026-10-21T09:00:00Z", now) == "3h"
    assert sessions_cli.format_age("2026-10-19T12:00:00Z", now) == "2d"
    assert sessions_cli.format_age("garbage", now) == "?"
