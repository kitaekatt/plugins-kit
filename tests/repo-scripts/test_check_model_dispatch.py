"""Tests for the live model-dispatch checker without launching a model."""

import importlib.util
from pathlib import Path

import pytest
import yaml


_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_model_dispatch.py"
_SPEC = importlib.util.spec_from_file_location("check_model_dispatch", _SCRIPT)
_CHECKER = importlib.util.module_from_spec(_SPEC)
assert _SPEC.loader is not None
_SPEC.loader.exec_module(_CHECKER)


def _write_policy(tmp_path, policy):
    path = tmp_path / "orchestration.yaml"
    path.write_text(yaml.safe_dump(policy, sort_keys=False), encoding="utf-8")
    return path


def test_routing_rows_are_read_and_names_are_classified(tmp_path):
    policy = {
        "routing": [
            {"shape": ["cross-check"], "models": ["fable", "sol"]},
            {"shape": [], "models": ["sonnet"]},
        ],
        "backends": [],
    }
    probes = _CHECKER.collect_probes(
        policy,
        tmp_path / "orchestration.yaml",
        model_entries={
            "sol": {
                "harness": "codex",
                "model": "gpt-5.6-sol",
                "effort": "high",
            }
        },
    )

    routing = [probe for probe in probes if probe.is_routing]
    assert [(probe.kind, probe.value) for probe in routing] == [
        ("claude-model", "fable"),
        ("codex-model", "gpt-5.6-sol"),
        ("claude-model", "sonnet"),
    ]
    assert routing[0].extra == "entry=fable"
    assert routing[1].extra == "entry=sol, effort=high"
    assert "routing[row=1].models[1]" in routing[1].where
    assert all("ladders" not in probe.where for probe in routing)


def test_agent_prefix_is_no_longer_accepted(tmp_path):
    """The deprecated `agent:<id>` prefix (declaration-format migration step
    12) is not stripped -- it is an ordinary unresolved id, exactly like any
    other unrecognized prefix such as `codex:<id>`."""
    policy = {
        "routing": [{"shape": [], "models": ["agent:fable", "sol"]}],
        "backends": [],
    }
    probes = _CHECKER.collect_probes(
        policy,
        tmp_path / "orchestration.yaml",
        model_entries={"sol": {"harness": "codex", "model": "gpt-5.6-sol"}},
    )

    routing = [probe for probe in probes if probe.is_routing]
    assert [(probe.kind, probe.value) for probe in routing] == [
        ("unresolved-model", "agent:fable"),
        ("codex-model", "gpt-5.6-sol"),
    ]
    assert "no harness model entry named `agent:fable`" in routing[0].extra


def test_hardcoded_backend_command_model_is_still_collected(tmp_path, monkeypatch):
    monkeypatch.setattr(_CHECKER, "collect_config_keys", lambda _path: {})
    policy = {
        "routing": [{"shape": [], "models": ["fable"]}],
        "backends": [
            {"id": "codex", "command": "codex exec -m gpt-5.6-sol -"},
        ],
    }
    probes = _CHECKER.collect_probes(
        policy,
        tmp_path / "orchestration.yaml",
        model_entries={},
    )

    backend_models = [probe for probe in probes if not probe.is_routing]
    assert [(probe.kind, probe.value) for probe in backend_models] == [
        ("codex-model", "gpt-5.6-sol"),
    ]


def test_unresolved_name_is_reported_and_changes_exit_code(
    tmp_path, monkeypatch, capsys
):
    policy_path = _write_policy(
        tmp_path,
        {"routing": [{"shape": [], "models": ["missing-model"]}], "backends": []},
    )
    monkeypatch.setattr(
        _CHECKER,
        "_load_harness_models",
        lambda _root: ({}, ["llm_scripting_kit unavailable; harness model rows skipped"]),
    )
    monkeypatch.setattr(_CHECKER, "collect_config_keys", lambda _path: {})

    assert _CHECKER.main(["--policy", str(policy_path)]) == 2

    output = capsys.readouterr().out
    assert "missing-model" in output
    assert "could not be resolved" in output
    assert "llm_scripting_kit unavailable" in output
    assert "NO VALIDATION" in output
    assert "PASS" not in output


def test_list_performs_no_dispatch(tmp_path, monkeypatch, capsys):
    policy_path = _write_policy(
        tmp_path,
        {
            "routing": [{"shape": [], "models": ["fable", "sol"]}],
            "backends": [],
        },
    )
    monkeypatch.setattr(
        _CHECKER,
        "collect_config_keys",
        lambda _path: {},
    )
    monkeypatch.setattr(
        _CHECKER,
        "_load_harness_models",
        lambda _root: ({"sol": {"harness": "codex", "model": "gpt-5.6-sol"}}, []),
    )

    def fail_if_called(*_args, **_kwargs):
        pytest.fail("--list dispatched a probe")

    for name in (
        "probe_claude_model",
        "probe_codex_model",
        "probe_opencode_model",
        "probe_codex_config_key",
    ):
        monkeypatch.setattr(_CHECKER, name, fail_if_called)

    assert _CHECKER.main(["--policy", str(policy_path), "--list"]) == 0

    output = capsys.readouterr().out
    assert "claude-model fable" in output
    assert "codex-model gpt-5.6-sol" in output
    assert "entry=sol" in output
    assert "no dispatch performed" in output


def test_core_ids_are_read_without_a_prefix(tmp_path):
    """Routing rows are model declarations: a core id names a Claude model
    directly, and the checker probes it through `claude -p`."""
    policy = {
        "routing": [
            {"shape": ["cross-check"], "models": ["fable", "sol"]},
            {"shape": [], "models": ["sonnet"]},
        ],
        "backends": [],
    }
    probes = _CHECKER.collect_probes(
        policy,
        tmp_path / "orchestration.yaml",
        model_entries={"sol": {"harness": "codex", "model": "gpt-5.6-sol"}},
    )
    routing = [probe for probe in probes if probe.is_routing]
    assert [(probe.kind, probe.value) for probe in routing] == [
        ("claude-model", "fable"),
        ("codex-model", "gpt-5.6-sol"),
        ("claude-model", "sonnet"),
    ]
    assert routing[0].extra == "entry=fable"


def test_core_ids_come_from_the_declaration_validator():
    """One core set: the checker restates no Agent-tool alias list."""
    from bootstrap_lib.model_declaration import CORE_IDS

    source = _SCRIPT.read_text(encoding="utf-8")
    assert "AGENT_MODEL_NAMES" not in source
    assert _CHECKER.CORE_IDS == CORE_IDS


def test_the_shipped_policy_needs_no_harness_lookup_for_claude_rows(tmp_path):
    """A registry that carries claude harness entries must not turn a core id
    into an unsupported-harness failure."""
    policy = {"routing": [{"shape": [], "models": ["opus"]}], "backends": []}
    probes = _CHECKER.collect_probes(
        policy,
        tmp_path / "orchestration.yaml",
        model_entries={"opus": {"harness": "claude", "model": "claude-opus"}},
    )
    assert [(probe.kind, probe.value) for probe in probes if probe.is_routing] == [
        ("claude-model", "opus"),
    ]


@pytest.mark.parametrize("key", ["model_context_window", "model_auto_compact_token_limit"])
def test_token_count_keys_use_an_integer_probe_value(key):
    value = _CHECKER.CONFIG_PROBE_VALUES[key]
    assert int(value) > 0


def test_backend_model_placeholder_is_not_collected(tmp_path, monkeypatch):
    monkeypatch.setattr(_CHECKER, "collect_config_keys", lambda _path: {})
    policy = {
        "routing": [{"shape": [], "models": ["fable"]}],
        "backends": [
            {"id": "alpha", "command": "alpha run -m <MODEL> -"},
            {"id": "beta", "command": "beta run -m <MODEL> -m pinned-id -"},
        ],
    }
    probes = _CHECKER.collect_probes(
        policy,
        tmp_path / "orchestration.yaml",
        model_entries={},
    )

    backend_models = [probe for probe in probes if not probe.is_routing]
    assert [probe.value for probe in backend_models] == ["pinned-id"]


def test_effort_entries_are_read_and_the_row_effort_wins(tmp_path):
    policy = {
        "routing": [
            {"shape": [], "models": [{"id": "sonnet", "effort": "high"}, {"id": "sol", "effort": "low"}]},
        ],
        "backends": [],
    }
    probes = _CHECKER.collect_probes(
        policy,
        tmp_path / "orchestration.yaml",
        model_entries={"sol": {"harness": "codex", "model": "gpt-5.6-sol", "effort": "high"}},
    )
    routing = [probe for probe in probes if probe.is_routing]
    assert [(probe.kind, probe.value, probe.effort) for probe in routing] == [
        ("claude-model", "sonnet", "high"),
        ("codex-model", "gpt-5.6-sol", "low"),
    ]


def test_the_shipped_policy_resolves_every_routing_entry():
    policy_path = (
        Path(__file__).resolve().parents[2]
        / "plugins/awesome-kit/skills/orchestrate/defaults/orchestration.yaml"
    )
    policy = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
    from llm_kit.registry.models import DEFAULT_MODEL_CONFIG

    entries = DEFAULT_MODEL_CONFIG["endpoints"]
    probes = _CHECKER.collect_probes(policy, policy_path, model_entries=entries)
    unresolved = [
        (probe.where, probe.extra) for probe in probes
        if probe.is_routing and probe.kind == "unresolved-model"
    ]
    assert unresolved == []


def test_a_family_entry_is_probed_by_the_model_its_catalogue_resolves(tmp_path, monkeypatch):
    """A shipped entry names a family (`model` None); the probe dispatches the resolved id."""
    seen = []

    def resolve(entry_id, record, effort):
        seen.append((entry_id, record, effort))
        return "gpt-9.2-sol"

    monkeypatch.setattr(_CHECKER, "_resolve_family_entry", resolve)
    record = {"harness": "codex", "model": None, "model_family": "sol", "entry": object()}
    policy = {"routing": [{"shape": [], "models": [{"id": "sol", "effort": "xhigh"}]}], "backends": []}
    probes = _CHECKER.collect_probes(
        policy,
        tmp_path / "orchestration.yaml",
        model_entries={"sol": record},
    )
    (probe,) = [p for p in probes if p.is_routing]
    assert (probe.kind, probe.value, probe.effort) == ("codex-model", "gpt-9.2-sol", "xhigh")
    assert seen == [("sol", record, "xhigh")], "the row's effort is the one the model must accept"


def test_a_family_that_does_not_resolve_is_an_unresolved_name_with_the_reason(tmp_path, monkeypatch):
    def resolve(entry_id, record, effort):
        raise RuntimeError("catalog-stale: the cache is 3 days old")

    monkeypatch.setattr(_CHECKER, "_resolve_family_entry", resolve)
    policy = {"routing": [{"shape": [], "models": ["sol"]}], "backends": []}
    probes = _CHECKER.collect_probes(
        policy,
        tmp_path / "orchestration.yaml",
        model_entries={"sol": {"harness": "codex", "model": None, "model_family": "sol"}},
    )
    (probe,) = [p for p in probes if p.is_routing]
    assert probe.kind == "unresolved-model"
    assert "catalog-stale" in probe.extra


def test_a_bad_config_key_in_the_flag_catalog_is_caught(tmp_path, monkeypatch, capsys):
    """The `-c` keys live in several codex-*.md references, not only codex-dispatch.md."""
    references = tmp_path / "references"
    references.mkdir()
    (references / "codex-flag-catalog.md").write_text(
        "  -c no_such_config_key=<value>\n", encoding="utf-8"
    )
    monkeypatch.setattr(_CHECKER, "ORCHESTRATE", tmp_path)
    policy_path = _write_policy(tmp_path, {"routing": [], "backends": []})
    monkeypatch.setattr(_CHECKER, "backend_available", lambda _name: True)
    monkeypatch.setattr(
        _CHECKER,
        "probe_codex_config_key",
        lambda key: (False, f"unknown configuration field `{key}`"),
    )

    assert _CHECKER.main(["--policy", str(policy_path)]) == 1

    assert "no_such_config_key" in capsys.readouterr().out
