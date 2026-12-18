"""PostToolUse and SubagentStop hook: bind and end subagent claims (worktree_subagent)."""

from __future__ import annotations

import json
import sys

# The lifecycle imports pydantic, which only the git-kit venv holds. Re-exec
# before stdin is read, so the re-executed process still gets the payload.
from bootstrap_guard import reexec_under_plugin_venv  # noqa: E402

reexec_under_plugin_venv("git-kit")

from worktree_subagent import handle  # noqa: E402


def main() -> int:
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        raise ValueError("git-kit agent hook input must be a JSON object")
    handle(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
