"""End the claims a subagent took when that subagent stops.

PostToolUse (Bash) inside a subagent: a worktrees.py take binds its claim to the
subagent's agent_id (holder.subagent). SubagentStop: each claim bound to that
agent_id ends through Lifecycle.end_claim, then maintenance is requested; the
closeout and safety checks still decide whether a tree is removed.

The lifecycle import is deferred, so a payload that names no take and no bound
subagent costs only a scan of the stored record files.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path
from typing import Any

from bootstrap_guard import data_dir

_OPERATORS = {";", "&&", "||", "|", "&", "(", ")"}
_CLAIM = re.compile(r'"claim":\s*"(c-[0-9a-f]+)"')


def take_agents(command: str) -> list[str]:
    """The --agent value of each worktrees.py take in one shell command."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    segment: list[str] = []
    agents: list[str] = []
    for token in [*lexer, ";"]:
        if token not in _OPERATORS:
            segment.append(token)
            continue
        agent = _take_agent(segment)
        if agent:
            agents.append(agent)
        segment = []
    return agents


def _take_agent(tokens: list[str]) -> str | None:
    scripts = [i for i, token in enumerate(tokens) if os.path.basename(token) == "worktrees.py"]
    if not scripts:
        return None
    rest = tokens[scripts[0] + 1:]
    words = iter(rest)
    command = None
    for token in words:
        if token == "--repo":
            next(words, None)
        elif not token.startswith("-"):
            command = token
            break
    if command != "take":
        return None
    for index, token in enumerate(rest):
        if token == "--agent" and index + 1 < len(rest):
            return rest[index + 1]
        if token.startswith("--agent="):
            return token.partition("=")[2]
    return None


def _states() -> list[Path]:
    root = data_dir("git-kit") / "worktrees"
    return sorted(p for p in root.glob("*") if (p / "namespace.json").is_file()) if root.is_dir() else []


def _holders(state: Path) -> list[dict[str, Any]]:
    holders = []
    for path in sorted((state / "records").glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue  # A concurrent save renamed it to the archive.
        if isinstance(record, dict) and isinstance(record.get("holder"), dict):
            holders.append(record["holder"])
    return holders


def _lifecycle(state: Path):
    from worktree_lifecycle import Lifecycle

    namespace = json.loads((state / "namespace.json").read_text(encoding="utf-8"))
    return Lifecycle(Path(namespace["source_clone"]))


def bind(subagent: str, agents: list[str], claims: list[str]) -> list[str]:
    """Record subagent on the claim each take made; returns the bound record IDs.

    A claim printed by take wins; without one, the unique --agent value names the claim.
    Zero matches means the take failed; nothing is bound.
    """
    from worktree_pool import _file_lock

    def wanted(held: dict[str, Any]) -> bool:
        return held.get("claim") in claims if claims else held.get("agent") in agents

    bound = []
    for state in _states():
        if not any(wanted(held) for held in _holders(state)):
            continue
        obj = _lifecycle(state)
        with _file_lock(obj.state / "claim.lock", blocking=True):
            matches = [r for r in obj.read_records() if r.get("holder") and wanted(r["holder"])]
            if not claims and len(matches) > len(set(agents)):
                raise ValueError(f"More than one live claim for take --agent {agents}; cannot bind subagent {subagent}")
            for record in matches:
                previous = record["holder"].get("subagent")
                if previous == subagent:
                    continue
                if previous:
                    raise ValueError(f"Claim {record['id']} is already bound to subagent {previous}")
                record["holder"]["subagent"] = subagent
                obj.save(record)
                bound.append(record["id"])
    return bound


def end(subagent: str) -> list[str]:
    """End each claim bound to subagent and request maintenance; returns the ended record IDs."""
    from worktree_pool import _file_lock

    ended = []
    for state in _states():
        if not any(held.get("subagent") == subagent for held in _holders(state)):
            continue
        obj = _lifecycle(state)
        with _file_lock(obj.state / "claim.lock", blocking=True):
            for record in obj.read_records():
                if (record.get("holder") or {}).get("subagent") == subagent:
                    obj.end_claim(record, f"Subagent {subagent} ended")
                    obj.save(record)
                    ended.append(record["id"])
        outcome = obj.request_maintenance()
        if outcome.get("outcome") == "failed":
            raise ValueError(f"Subagent {subagent} claims ended; maintenance request failed: {outcome['reason']}")
    return ended


def handle(payload: dict[str, Any]) -> list[str]:
    """One hook payload; a payload outside a subagent does nothing."""
    subagent = payload.get("agent_id")
    if not subagent:
        return []
    event = payload.get("hook_event_name")
    if event == "SubagentStop":
        return end(subagent)
    if event == "PostToolUse" and payload.get("tool_name") == "Bash":
        agents = take_agents((payload.get("tool_input") or {}).get("command") or "")
        if not agents:
            return []
        response = payload.get("tool_response")
        stdout = response.get("stdout", "") if isinstance(response, dict) else str(response or "")
        return bind(subagent, agents, _CLAIM.findall(stdout))
    return []
