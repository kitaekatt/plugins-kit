"""config_exclude.py -- the `exclude_paths:` config for the per-lane discover scripts.

discover_skill.py, discover_claude_md.py and discover_project_doc.py each drop
the files that the resolved `exclude_paths:` setting matches
(references/configuring-standards.md). This module loads that setting once
per run and reports a malformed layer the same way in every script.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(_PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_ROOT))

from skills_kit_lib.path_exclude import REASON, PathExcluder  # noqa: E402,F401


def load(project_root: Path, prog: str) -> PathExcluder | None:
    """The run's PathExcluder, or None after printing why the config failed.

    A caller that gets None exits 1: no discovery runs on a partial config.
    """
    from skills_kit_lib import standards_resolve

    try:
        patterns = standards_resolve.resolve_exclude_paths(project_root)
    except standards_resolve.StandardsConfigError as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return None
    return PathExcluder(patterns, project_root)


def record(excluder: PathExcluder, path: Path) -> dict:
    """The JSON record for one excluded file."""
    return {"skipped_file": excluder.relative(path), "reason": REASON}
