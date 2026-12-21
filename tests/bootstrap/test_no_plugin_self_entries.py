"""A shipped plugin must not declare itself in its own ``plugins[]``.

The plugin phase treats such an entry as "install and enable at user scope", so
it turned a project-only plugin back on for the whole machine on every pass.
Self-registration already keeps an undeclared plugin updated.
"""

import json
from pathlib import Path

import pytest

MANIFESTS = sorted(
    Path(__file__).resolve().parents[2].glob("plugins/*/bootstrap.json"))


@pytest.mark.parametrize("manifest", MANIFESTS, ids=lambda p: p.parent.name)
def test_manifest_does_not_declare_its_own_plugin(manifest):
    plugin_json = manifest.parent / ".claude-plugin" / "plugin.json"
    name = json.loads(plugin_json.read_text(encoding="utf-8"))["name"]
    entries = json.loads(manifest.read_text(encoding="utf-8")).get("plugins", [])
    refs = [entry.get("ref", "") for entry in entries]
    assert name not in [ref.split(":", 1)[-1] for ref in refs]
