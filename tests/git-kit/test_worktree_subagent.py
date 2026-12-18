"""A claim taken inside a subagent ends when that subagent stops.

Run: uv run --extra dev pytest tests/git-kit/test_worktree_subagent.py -q
Trigger: changes to worktree_subagent.py, worktree_agent_hooks.py, end_claim or hooks.json.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from test_worktree_closeout import closeouts, local_commit  # noqa: F401  (fixture)
from test_worktree_lifecycle import git, holder, lifecycle  # noqa: F401  (fixture)
import worktree_safety as safety
from worktree_subagent import handle, take_agents

TAKE = '"${BOOTSTRAP_PYTHON}" "${GIT_KIT_ROOT}/scripts/worktrees.py" take --agent {agent} --session s'
HOOKS = Path(__file__).parents[2] / "plugins/git-kit/hooks/hooks.json"


def took(subagent, agent, result):
    """The PostToolUse payload of a Bash take that ran inside a subagent."""
    return {"hook_event_name": "PostToolUse", "agent_id": subagent, "agent_type": "general-purpose",
            "tool_name": "Bash", "tool_input": {"command": TAKE.replace("{agent}", agent)},
            "tool_response": {"stdout": json.dumps(result, indent=2), "stderr": ""}}


def run_registered(event, payload):
    """Run the hook command hooks.json registers for event, as Claude Code would."""
    entry = json.loads(HOOKS.read_text(encoding="utf-8"))["hooks"][event][0]
    command = entry["hooks"][0]["command"].replace("${CLAUDE_PLUGIN_ROOT}", str(HOOKS.parents[1]))
    subprocess.run(command, shell=True, text=True, capture_output=True, input=json.dumps(payload),
                   env={**os.environ, "BOOTSTRAP_PYTHON": sys.executable}, check=True)


def stopped(subagent):
    return {"hook_event_name": "SubagentStop", "agent_id": subagent, "agent_transcript_path": "/dev/null"}


def test_subagent_stop_finishes_only_its_own_closeout_claim(closeouts, lifecycle):  # noqa: F811
    obj = closeouts
    mine = obj.take("a1", "session", process=holder())
    other = obj.take("a2", "session", process=holder())
    head = local_commit(Path(mine["path"]), "unpublished")
    handle(took("sub-1", "a1", mine))
    handle(took("sub-2", "a2", other))
    assert obj.get(mine["id"])["holder"]["subagent"] == "sub-1"
    requests = lifecycle.requests  # The fixture records each maintenance request.
    requests.clear()

    handle(stopped("sub-1"))
    record = obj.get(mine["id"])
    assert record["closeout"]["requested"] == "finish"
    assert requests, "SubagentStop must request maintenance"
    assert not obj.get(other["id"])["closeout"].get("requested")

    # Maintenance, not the hook, removes the tree; safety pins the unpublished commit.
    obj.maintain()
    record = obj.get(mine["id"])
    assert record["state"] == "removed" and not Path(mine["path"]).exists()
    assert git(obj.repo, "rev-parse", record["closeout"]["recovery"]) == head
    assert Path(other["path"]).is_dir()


def test_subagent_stop_parks_its_plain_claim(lifecycle, monkeypatch):  # noqa: F811
    obj = lifecycle
    monkeypatch.setattr(safety, "path_processes", lambda *_args, **_kwargs: [])
    obj.maintain()
    mine = obj.take("plain", "session", process=holder())
    # A take whose output was not captured still binds by its unique --agent value.
    handle(took("sub-9", "plain", "no json here"))
    handle(stopped("sub-9"))
    record = obj.get(mine["id"])
    assert record["state"] == "parked" and record["holder"] is None
    assert record["last_claim"] == mine["claim"]
    assert Path(mine["path"]).is_dir()


def test_take_outside_a_subagent_is_not_bound(closeouts):  # noqa: F811
    obj = closeouts
    mine = obj.take("main", "session", process=holder())
    payload = took("unused", "main", mine)
    del payload["agent_id"]
    run_registered("PostToolUse", payload)
    assert "subagent" not in obj.get(mine["id"])["holder"]
    run_registered("SubagentStop", stopped("unknown-subagent"))
    assert not obj.get(mine["id"])["closeout"].get("requested")


@pytest.mark.parametrize(("command", "agents"), [
    (TAKE.replace("{agent}", "x1"), ["x1"]),
    ("cd /r && python3 scripts/worktrees.py --repo /r take --agent=x2 --session s", ["x2"]),
    ("python3 worktrees.py status --agent x3", []),
    ("echo take --agent x4", []),
    ("git status", []),
])
def test_take_agents_reads_the_agent_of_each_take(command, agents):
    assert take_agents(command) == agents


def test_hooks_register_post_tool_use_and_subagent_stop():
    hooks = json.loads(HOOKS.read_text(encoding="utf-8"))["hooks"]
    for event, matcher in (("PostToolUse", "Bash"), ("SubagentStop", None)):
        entries = hooks[event]
        assert any(entry.get("matcher") == matcher and any("worktree_agent_hooks.py" in hook["command"]
                   for hook in entry["hooks"]) for entry in entries), event
