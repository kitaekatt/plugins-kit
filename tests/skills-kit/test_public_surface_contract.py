"""Guard for skills-kit's public-surface listing (contract/public-surface.json).

docs/reference/deprecation-policy.md: a public name resolves and a removed name
stays removed. skills-kit is not a PyPI package, so it ships no deprecation
shims; the window checks only bind a deprecated entry if one is ever listed.

Run: uv run pytest tests/skills-kit/test_public_surface_contract.py
Trigger: any change to contract/public-surface.json, a shim, or the plugin version.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import json
import re
import warnings
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "skills-kit"
CONTRACT = json.loads((PLUGIN / "contract" / "public-surface.json").read_text(encoding="utf-8"))
ENTRIES = CONTRACT["entries"]
VERSION = tuple(
    int(p) for p in json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"].split(".")
)

#: A listed name is a dotted module.name, optionally followed by the parameters
#: of a call shape, `f(a, b)`, or a mapping key, `M["k"]`.
_SUFFIX = re.compile(r"^(?P<base>[\w.]+)(?:\((?P<params>[^)]*)\)|\[\"(?P<key>[^\"]+)\"\])?$")


def _parts(entry_name: str) -> re.Match:
    m = _SUFFIX.match(entry_name)
    assert m, f"unparseable contract name: {entry_name}"
    return m


def _resolve(dotted: str):
    module_name, _, attr = dotted.rpartition(".")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return getattr(importlib.import_module(module_name), attr)


def test_contract_entries_are_well_formed():
    names = [e["name"] for e in ENTRIES]
    assert len(names) == len(set(names)), "duplicate contract entries"
    for e in ENTRIES:
        assert e["status"] in {"public", "deprecated", "removed"}, e
        assert e["name"].startswith(CONTRACT["package"] + "."), e
        _parts(e["name"])
        if e["status"] == "deprecated":
            assert e.get("since") and e.get("remove_after") and e.get("replacement"), e
        if e["status"] == "removed":
            assert e.get("since") and e.get("replacement"), e


@pytest.mark.parametrize("entry", [e for e in ENTRIES if e["status"] in {"public", "deprecated"}],
                         ids=lambda e: e["name"])
def test_listed_name_still_resolves(entry):
    assert _resolve(_parts(entry["name"])["base"]) is not None, (
        f"{entry['name']} is listed {entry['status']} but no longer resolves. Removing a public name updates every "
        "caller in the same change and records the entry as removed (docs/reference/deprecation-policy.md)."
    )


@pytest.mark.parametrize("entry", [e for e in ENTRIES if e["status"] == "removed"], ids=lambda e: e["name"])
def test_removed_names_stay_removed(entry):
    """A removed name no longer resolves; a removed call shape's parameters are
    gone from the signature; a removed mapping key raises KeyError."""
    m = _parts(entry["name"])
    if m["params"] is not None:
        params = set(inspect.signature(_resolve(m["base"])).parameters)
        gone = {p.strip() for p in m["params"].split(",") if p.strip()}
        assert not gone & params, f"{entry['name']} is listed removed but takes {sorted(gone & params)}"
    elif m["key"] is not None:
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            with pytest.raises(KeyError):
                _resolve(m["base"])[m["key"]]
    else:
        with pytest.raises(AttributeError):
            _resolve(m["base"])


def test_deprecated_entries_are_inside_their_window():
    for e in ENTRIES:
        if e["status"] != "deprecated":
            continue
        since = tuple(int(p) for p in e["since"].split("."))
        remove_after = tuple(int(p) for p in e["remove_after"].split("."))
        assert since <= VERSION, f"{e['name']} is deprecated since {e['since']}, which is ahead of the plugin version"
        assert VERSION < remove_after, (
            f"{e['name']} outlived remove_after {e['remove_after']}: delete the shim and record the name as removed."
        )
        # Two minor versions after the deprecating release (deprecation-policy.md, rule 2).
        assert (remove_after[0], remove_after[1]) == (since[0], since[1] + 2), e


@pytest.mark.parametrize("module_name", sorted({
    _parts(e["name"])["base"].rpartition(".")[0] for e in ENTRIES
}))
def test_every_deprecation_warning_in_a_listed_module_is_listed(module_name):
    """Derived from the code: a module that emits DeprecationWarning has a
    deprecated entry for it. A listed module with no deprecated entry emits none."""
    module = importlib.import_module(module_name)
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    warns = [node for node in ast.walk(tree)
             if isinstance(node, ast.Name) and node.id == "DeprecationWarning"]
    deprecated = [e for e in ENTRIES if e["status"] == "deprecated"
                  and _parts(e["name"])["base"].rpartition(".")[0] == module_name]
    assert bool(warns) == bool(deprecated), (
        f"{module_name}: {len(warns)} DeprecationWarning use(s), {len(deprecated)} deprecated entr(y/ies)"
    )
