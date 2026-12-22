"""Tests for the orchestrate skill's policy renderer.

Covers the four-layer merge, record-list merging by id, backend detection,
    capacity reporting (including the snapshot contract with claude-ui-kit), and
    the shape of the rendered guidance.

The module under test re-execs into awesome-kit's provisioned venv on import;
tests/conftest.py sets _BOOTSTRAP_GUARD_SKIP_REEXEC so that is a no-op here
(see plugins/CLAUDE.md -- without it, importing would abandon the pytest
process itself).
"""

import importlib
import json
import ntpath
import re
import shlex
import subprocess
import sys
import time
from types import ModuleType, SimpleNamespace
from pathlib import Path

import pytest
import yaml

import orchestration_guidance as og


@pytest.fixture(autouse=True)
def _forget_model_kit_imports():
    """Drop llm_kit modules a test imported, so the next test's path
    (describe or the reduced menu) is chosen by that test, not by import order."""
    before = {name for name in sys.modules if name.startswith("llm_kit")}
    yield
    for name in [n for n in sys.modules if n.startswith("llm_kit")]:
        if name not in before:
            del sys.modules[name]


# --------------------------------------------------------------------------
# Merge semantics
# --------------------------------------------------------------------------


class TestDeepMerge:
    def test_mappings_merge_key_by_key(self):
        base = {"capacity": {"source": "auto", "thresholds": {"warn_remaining_pct": 25}}}
        override = {"capacity": {"thresholds": {"warn_remaining_pct": 5}}}
        assert og.deep_merge(base, override) == {
            "capacity": {"source": "auto", "thresholds": {"warn_remaining_pct": 5}}
        }

    def test_scalars_replace(self):
        assert og.deep_merge({"default_tier": "workhorse"}, {"default_tier": "top"})[
            "default_tier"
        ] == "top"

    def test_plain_lists_replace_rather_than_union(self):
        base = {"caps": {"tiers": ["a", "b"]}}
        merged = og.deep_merge(base, {"caps": {"tiers": ["c"]}})
        assert merged["caps"]["tiers"] == ["c"]

    def test_base_is_not_mutated(self):
        base = {"capacity": {"source": "auto"}}
        og.deep_merge(base, {"capacity": {"source": "none"}})
        assert base["capacity"]["source"] == "auto"


class TestRecordListMerge:
    def test_known_id_patches_in_place(self):
        base = {"tiers": [{"id": "workhorse", "model": "sonnet", "use_for": "most"}]}
        merged = og.deep_merge(base, {"tiers": [{"id": "workhorse", "model": "custom"}]})
        assert merged["tiers"] == [
            {"id": "workhorse", "model": "custom", "use_for": "most"}
        ]

    def test_new_id_appends_and_keeps_order(self):
        base = {"backends": [{"id": "agent"}]}
        merged = og.deep_merge(base, {"backends": [{"id": "mine", "name": "Mine"}]})
        assert [b["id"] for b in merged["backends"]] == ["agent", "mine"]

    def test_disabled_record_is_dropped_by_active(self):
        base = {"backends": [{"id": "agent"}, {"id": "codex"}]}
        merged = og.deep_merge(base, {"backends": [{"id": "codex", "disabled": True}]})
        assert [b["id"] for b in og.active(merged["backends"])] == ["agent"]

    def test_records_without_ids_replace_the_list(self):
        base = {"tiers": [{"id": "workhorse"}]}
        merged = og.deep_merge(base, {"tiers": [{"model": "x"}]})
        assert merged["tiers"] == [{"model": "x"}]

    def test_record_lists_contains_every_expected_key(self):
        # Pins the exact set: dropping any of these silently flips that key's
        # override merge from patch-by-id to outright replace, with no other
        # test to catch the regression.
        assert set(og.RECORD_LISTS) == {
            "tiers",
            "backends",
            "lexicon",
            "ladders",
            "rungs",
            "tests",
            "gates",
            "pulls",
            "items",
            "notes",
            "examples",
            "backend_notes",
        }


# --------------------------------------------------------------------------
# Layer resolution
# --------------------------------------------------------------------------


@pytest.fixture
def layered(tmp_path, monkeypatch):
    """Redirect all four layers into tmp_path; returns a writer per layer."""
    shipped = tmp_path / "shipped.yaml"
    user = tmp_path / "user.yaml"
    project_root = tmp_path / "project"
    machine = tmp_path / "machine.yaml"
    (project_root / ".claude").mkdir(parents=True)

    monkeypatch.setattr(og, "DEFAULTS_PATH", shipped)
    monkeypatch.setattr(og, "user_config_path", lambda: user)
    monkeypatch.setattr(og, "machine_config_path", lambda: machine)

    def write(layer, data):
        target = {
            "shipped": shipped,
            "user": user,
            "project": project_root / ".claude" / og.CONFIG_NAME,
            "machine": machine,
        }[layer]
        target.write_text(yaml.safe_dump(data), encoding="utf-8")

    write.project_root = project_root
    return write


class TestResolveConfig:
    def test_precedence_is_shipped_then_machine_then_user_then_project(self, layered):
        layered("shipped", {"default_tier": "workhorse", "default_backend": "agent"})
        layered("machine", {"default_tier": "machine-local"})
        layered("user", {"default_tier": "high-reasoning"})
        layered("project", {"default_tier": "top"})
        config, _ = og.resolve_config(layered.project_root)
        assert config["default_tier"] == "top"
        assert config["default_backend"] == "agent"  # untouched keys survive

    def test_project_overrides_machine_layer(self, layered):
        layered("shipped", {"resolution": "shipped"})
        layered("machine", {"resolution": "machine-local"})
        layered("project", {"resolution": "project"})
        config, _ = og.resolve_config(layered.project_root)
        assert config["resolution"] == "project"

    def test_user_layer_applies_when_project_absent(self, layered):
        layered("shipped", {"default_tier": "workhorse"})
        layered("user", {"default_tier": "cheapest"})
        config, provenance = og.resolve_config(layered.project_root)
        assert config["default_tier"] == "cheapest"
        assert dict((l, s) for l, _, s in provenance)["project"] == "absent"

    def test_provenance_reports_each_layer(self, layered):
        layered("shipped", {"default_tier": "workhorse"})
        layered("user", {})
        config, provenance = og.resolve_config(layered.project_root)
        status = {layer: state for layer, _, state in provenance}
        assert status == {
            "shipped": "applied",
            "user": "empty",
            "project": "absent",
            "machine": "absent",
        }

    def test_comment_only_override_is_empty_not_an_error(self, tmp_path, layered):
        layered("shipped", {"default_tier": "workhorse"})
        (tmp_path / "user.yaml").write_text("# nothing here\n", encoding="utf-8")
        config, _ = og.resolve_config(layered.project_root)
        assert config["default_tier"] == "workhorse"


class TestOrchestrateConsentContract:
    def test_consent_library_imports_are_documented(self):
        plugins = Path(__file__).resolve().parents[2] / "plugins"
        guide = (plugins / "CLAUDE.md").read_text(encoding="utf-8")
        row = next(line for line in guide.splitlines() if line.startswith("| awesome-kit (orchestrate)"))
        package = (plugins / "awesome-kit/pyproject.toml").read_text(encoding="utf-8")
        for name in ("llm_kit.registry.cost", "classify", "billing_diverting_hits",
                     "HarnessAuth", "probe_harness_auth"):
            assert name in row
            assert name in package
        assert "1.48.0" in package



class TestMalformedLayerFailsLoud:
    """A malformed layer must not silently erase valid policy.

    Before the fix: a scalar under `backends:` in a higher-precedence layer
    replaced the shipped backend LIST outright via deep_merge's plain-scalar
    branch, and active() then iterated the scalar character by character
    (every character fails isinstance(x, dict), so the record list read back
    as empty) -- rendering succeeded with no active backends and no degraded
    marker. schema_version was not validated at all.
    """

    def test_wrong_type_under_a_record_list_key_fails_loudly(self, layered):
        layered("shipped", {"backends": [{"id": "codex"}]})
        layered("user", {"backends": "not-a-list"})
        with pytest.raises(ValueError, match=r"user.*backends.*list"):
            og.resolve_config(layered.project_root)

    def test_unsupported_schema_version_fails_loudly(self, layered):
        layered("shipped", {"schema_version": 3})
        layered("user", {"schema_version": 99})
        with pytest.raises(ValueError, match=r"user.*schema_version.*99"):
            og.resolve_config(layered.project_root)

    def test_a_valid_partial_override_still_merges(self, layered):
        """The fix must not tighten a legitimate partial override."""
        layered("shipped", {"backends": [{"id": "codex", "label": "Codex"}]})
        layered("user", {"backends": [{"id": "codex", "label": "Codex (renamed)"}]})
        config, _ = og.resolve_config(layered.project_root)
        assert config["backends"] == [{"id": "codex", "label": "Codex (renamed)"}]

    def test_codex_auto_compact_is_validated_per_layer(self, layered):
        layered("shipped", {"backends": [{"id": "codex", "auto_compact": {"token_limit": 400000, "scope": "body_after_prefix"}}]})
        layered("user", {"backends": [{"id": "codex", "auto_compact": {"token_limit": 150000}}]})
        layered("project", {"backends": [{"id": "codex", "auto_compact": {"token_limit": True}}]})
        with pytest.raises(ValueError, match=r"project layer.*orchestration.yaml.*token_limit"):
            og.resolve_config(layered.project_root)

    @pytest.mark.parametrize("compact", [
        {"scope": 'body"x'},
        {"scope": "bogus"},
        {"token_limit": 12, "extra": 1},
    ])
    def test_bad_scope_and_unknown_keys_name_the_layer(self, layered, compact):
        layered("shipped", {"backends": [{"id": "codex", "auto_compact": {"token_limit": 400000, "scope": "body_after_prefix"}}]})
        layered("user", {"backends": [{"id": "codex", "auto_compact": compact}]})
        with pytest.raises(ValueError, match=r"user layer.*user.yaml.*auto_compact"):
            og.resolve_config(layered.project_root)


def shipped():
    return yaml.safe_load(og.DEFAULTS_PATH.read_text(encoding="utf-8"))


class TestShippedDefaults:
    """The shipped layer is the SSOT for the skill's guidance -- keep it valid."""

    def test_shipped_defaults_parse_and_carry_the_expected_shape(self):
        data = shipped()
        assert data["schema_version"] == 3
        assert "backend" not in data
        assert "ladders" not in data
        assert isinstance(data["routing"], list)
        backend_ids = [b["id"] for b in data["backends"]]
        assert backend_ids == ["agent", "codex", "opencode"]
        assert data["resolution"]

    def test_routing_rows_have_shapes_and_models_in_priority_order(self):
        data = shipped()
        skills = {t["id"] for t in data["lexicon"] if t.get("kind") == "skill"}
        assert data["routing"][-1]["shape"] == []
        for row in data["routing"]:
            assert set(row["shape"]) <= skills
            assert row["models"]
            assert all(
                isinstance(model, dict) and set(model) == {"id", "effort"}
                for model in row["models"]
            )

        shapes = [row["shape"] for row in data["routing"]]
        assert shapes.index(["parallel-leaf", "unverifiable"]) < shapes.index(
            ["parallel-leaf", "known", "rule-applying"]
        )
        assert shapes.index(["parallel-leaf", "mutating"]) < shapes.index(
            ["parallel-leaf", "known", "rule-applying"]
        )

    def test_shipped_routing_names_model_ids_without_prefixes(self):
        data = shipped()
        models = [model["id"] for row in data["routing"] for model in row["models"]]
        assert models == [
            "sol",
            "opus",
            "opus",
            "sol",
            "haiku",
            "luna",
            "haiku",
            "luna",
            "haiku",
            "luna",
            "haiku",
            "luna",
            "sonnet",
            "luna",
        ]
        assert all(":" not in model for model in models)


class TestHostClaudeUsage:
    @pytest.mark.parametrize("wrapped", [True, False])
    def test_cli_uses_host_plan_usage_before_rendering(
        self, wrapped, monkeypatch, tmp_path, capsys
    ):
        import llm_kit.adapters.usage_sources as usage_sources

        monkeypatch.setattr(
            usage_sources, "_HOST_CLAUDE_USAGE", usage_sources._HOST_CLAUDE_USAGE
        )
        now = 1_800_000_000
        plan_file = tmp_path / "usage.json"
        plan = {
            "status": "ok",
            "plan": "Pro",
            "windows": [
                {
                    "label": "Weekly all models",
                    "percentUsed": 18,
                    "resetsAt": now + 6 * 24 * 60 * 60,
                }
            ],
        }
        plan_file.write_text(
            json.dumps({"plan": plan} if wrapped else plan),
            encoding="utf-8",
        )
        monkeypatch.setattr(og, "resolve_config", lambda _root: ({}, []))

        def render_with_host_usage(*_args, **_kwargs):
            from llm_kit.registry.conserve import ConserveSpec

            budget = usage_sources.read_claude_pool(ConserveSpec("seven_day"), now=now)
            return f"Claude entry: {budget.remaining * 100:.0f}% remaining"

        monkeypatch.setattr(og, "render", render_with_host_usage)

        assert og.main(["--claude-usage", str(plan_file)]) == 0
        assert "Claude entry: 82% remaining" in capsys.readouterr().out

    def test_bad_host_usage_file_exits_with_clear_error(self, monkeypatch, tmp_path, capsys):
        plan_file = tmp_path / "usage.json"
        plan_file.write_text("not json", encoding="utf-8")
        monkeypatch.setattr(
            og, "resolve_config", lambda _root: pytest.fail("rendering must not start")
        )

        assert og.main(["--claude-usage", str(plan_file)]) == 1
        error = capsys.readouterr().err
        assert "--claude-usage" in error
        assert str(plan_file) in error

class TestShippedDefaults:
    def test_shipped_routing_entries_carry_the_approved_efforts(self):
        rows = {
            tuple(row["shape"]): [(m["id"], m["effort"]) for m in row["models"]]
            for row in shipped()["routing"]
        }
        assert rows == {
            ("cross-check",): [("sol", "high"), ("opus", "high")],
            ("novel", "load-bearing"): [("opus", "xhigh"), ("sol", "xhigh")],
            ("parallel-leaf", "unverifiable"): [("haiku", "high"), ("luna", "high")],
            ("parallel-leaf", "mutating"): [("haiku", "medium"), ("luna", "medium")],
            ("parallel-leaf", "known", "rule-applying"): [("haiku", "low"), ("luna", "low")],
            ("fan-out",): [("haiku", "medium"), ("luna", "medium")],
            (): [("sonnet", "high"), ("luna", "high")],
        }

    def test_shipped_defaults_render_with_the_expected_sections(
        self, capsys, monkeypatch, tmp_path
    ):
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: ({}, []))
        monkeypatch.setattr(
            og,
            "detect_backend",
            lambda backend: (
                (True, "stubbed")
                if backend.get("id") in {"agent", "codex"}
                else (False, "stubbed absent")
            ),
        )
        assert og.main(["--project-root", str(tmp_path / "project")]) == 0
        text = capsys.readouterr().out
        for section in ("Shape the unit", "Routing", "Agent type", "Effort", "Announce", "Dispatch backends", "Capacity"):
            assert section in text
        assert "parallel-development razor" in text
        assert "At least two leaves must be runnable on the same dependency frontier" in text
        assert "Review overlap (`premise-safe`)" in text

    def test_lexicon_and_routing_shape_terms_stay_in_sync(self):
        data = shipped()
        reference = (
            og.DEFAULTS_PATH.parent.parent / "references" / "lexicon.md"
        ).read_text(encoding="utf-8")
        reference_ids = set(re.findall(r"^### `([^`]+)`", reference, re.M))
        yaml_ids = {str(term["id"]) for term in data["lexicon"]}
        assert yaml_ids == reference_ids
        skills = {
            str(term["id"])
            for term in data["lexicon"]
            if term.get("kind") == "skill" and not term.get("disabled")
        }
        for row in data["routing"]:
            assert set(row.get("shape") or []) <= skills

    def test_glossed_terms_carry_a_gloss_and_bare_terms_do_not(self):
        for term in shipped()["lexicon"]:
            if term.get("kind") != "skill":
                continue
            if term.get("render") == "glossed":
                assert term.get("gloss"), term["id"]
            else:
                assert not term.get("gloss"), term["id"]

    def test_shipped_policy_offers_no_codex_dispatch_when_codex_is_absent(
        self, monkeypatch, tmp_path
    ):
        """No Codex MECHANICS reach the skill on a machine without Codex: no
        backend section, no launch command, no codex target, no model a row
        would dispatch to. A codex entry the registry declares may still be
        listed as unreachable (it is real on this machine and may return) or
        itemised by a floor, and nowhere else.

        The user and project layers are isolated deliberately: without that, a
        developer's own override file feeds into this guard and it starts
        passing or failing for reasons unrelated to the gating logic.
        """
        _install_repo_harness_library(monkeypatch)
        monkeypatch.setattr(og.shutil, "which", lambda name: None)
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "no-user-config.yaml")
        monkeypatch.setattr(
            og,
            "discover_model_definitions",
            lambda _root: ({
                "sol": {"id": "sol", "harness": "codex", "model": "gpt-5.6-sol"},
                "luna": {"id": "luna", "harness": "codex", "model": "gpt-5.6-luna"},
            }, []),
        )
        config, provenance = og.resolve_config(tmp_path / "no-project")
        text = og.render(config, provenance)
        lowered = text.lower()
        assert "### codex" not in lowered
        assert "codex exec" not in lowered
        assert "codex/" not in lowered
        assert "terra" not in lowered
        assert "## dispatch backends" in lowered  # the agent backend still renders
        cross_check = "\n".join(_row_lines_matching(text, "If `cross-check`"))
        for line in text.splitlines():
            if _has_word(line, "sol") or _has_word(line, "luna"):
                assert "unreachable" in line or line in cross_check, line
        # No row that a codex-less machine can serve stops on codex.
        for needle in ("`fan-out`", "`rule-applying`"):
            row = _row_lines_matching(text, needle)
            assert "no usable model" not in row[0], needle

    def test_shipped_policy_mentions_no_opencode_when_opencode_is_absent(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.setattr(og.shutil, "which", lambda name: None)
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        monkeypatch.setattr(
            og,
            "discover_model_definitions",
            lambda _root: (
                {
                    "dawn": {
                        "id": "dawn",
                        "harness": "opencode",
                        "model": "some/model",
                    }
                },
                [],
            ),
        )
        config, provenance = og.resolve_config(tmp_path / "no-project")
        text = og.render(config, provenance).lower()
        assert "opencode" not in text
        assert "dawn" not in text

    def test_shipped_capability_flags_are_strings_not_yaml_booleans(self):
        """`network: yes` parses as True and renders as "network: True"."""
        data = yaml.safe_load(og.DEFAULTS_PATH.read_text(encoding="utf-8"))
        for backend in data["backends"]:
            network = (backend.get("capabilities") or {}).get("network")
            assert not isinstance(network, bool), backend["id"]


# --------------------------------------------------------------------------
# Backend detection
# --------------------------------------------------------------------------


class TestDetectBackend:
    def test_always_rule(self):
        assert og.detect_backend({"detect": {"always": True}})[0] is True

    def test_missing_rule_defaults_to_available(self):
        assert og.detect_backend({"id": "x"})[0] is True

    def test_command_not_on_path(self):
        ok, reason = og.detect_backend(
            {"detect": {"command": ["definitely-not-a-real-binary-xyz", "--version"]}}
        )
        assert ok is False
        assert "not found on PATH" in reason

    def test_command_resolves_through_pathext(self, monkeypatch):
        """Windows installs CLIs as foo.cmd, which CreateProcess misses by bare name."""
        seen = {}

        def fake_which(name):
            seen["name"] = name
            return "C:/tools/codex.cmd"

        class Proc:
            returncode = 0
            stdout = b"codex-cli 1.2.3\n"

        monkeypatch.setattr(og.shutil, "which", fake_which)
        monkeypatch.setattr(og.subprocess, "run", lambda argv, **kw: Proc())
        ok, reason = og.detect_backend({"detect": {"command": ["codex", "--version"]}})
        assert (ok, reason) == (True, "codex-cli 1.2.3")
        assert seen["name"] == "codex"

    def test_batch_launcher_is_wrapped_in_cmd(self, monkeypatch):
        """A .cmd is not an executable -- CreateProcess refuses it bare.

        Without the wrap, a CLI installed by npm or scoop reports as absent on
        exactly the machines where it IS installed.
        """
        captured = {}

        class Proc:
            returncode = 0
            stdout = b"codex-cli 1.2.3\n"

        def fake_run(argv, **kw):
            captured["argv"] = list(argv)
            return Proc()

        monkeypatch.setattr(og.os, "name", "nt")
        monkeypatch.setattr(og.shutil, "which", lambda name: "C:/tools/codex.cmd")
        monkeypatch.setattr(og.subprocess, "run", fake_run)
        ok, _ = og.detect_backend({"detect": {"command": ["codex", "--version"]}})
        assert ok is True
        assert captured["argv"][:3] == ["cmd", "/c", "C:/tools/codex.cmd"]

    def test_plain_executable_is_not_wrapped(self, monkeypatch):
        captured = {}

        class Proc:
            returncode = 0
            stdout = b"thing 1.0\n"

        def fake_run(argv, **kw):
            captured["argv"] = list(argv)
            return Proc()

        monkeypatch.setattr(og.os, "name", "nt")
        monkeypatch.setattr(og.shutil, "which", lambda name: "C:/tools/thing.exe")
        monkeypatch.setattr(og.subprocess, "run", fake_run)
        og.detect_backend({"detect": {"command": ["thing", "--version"]}})
        assert captured["argv"][0] == "C:/tools/thing.exe"

    def test_nonzero_exit_is_unavailable(self, monkeypatch):
        class Proc:
            returncode = 127
            stdout = b""

        monkeypatch.setattr(og.shutil, "which", lambda name: "/usr/bin/thing")
        monkeypatch.setattr(og.subprocess, "run", lambda argv, **kw: Proc())
        ok, reason = og.detect_backend({"detect": {"command": ["thing"]}})
        assert ok is False and "exited 127" in reason

    def test_path_rule(self, tmp_path):
        target = tmp_path / "runner"
        assert og.detect_backend({"detect": {"path": str(target)}})[0] is False
        target.write_text("", encoding="utf-8")
        assert og.detect_backend({"detect": {"path": str(target)}})[0] is True


# --------------------------------------------------------------------------
# Capacity
# --------------------------------------------------------------------------


class TestCapacityReader:
    def test_source_none_disables_reporting(self):
        assert og.capacity_budget({"source": "none"}) is None


    def test_host_usage_renders_live_remaining_and_source(self, monkeypatch):
        import llm_kit.adapters.usage_sources as usage_sources

        now = time.time()
        monkeypatch.setattr(
            usage_sources, "_HOST_CLAUDE_USAGE",
            usage_sources.parse_host_plan_usage({
                "status": "ok", "plan": "Pro", "windows": [{
                    "label": "Weekly all models", "percentUsed": 18,
                    "resetsAt": now + 6 * 24 * 60 * 60,
                }],
            }),
        )
        lines = []
        og.render_capacity({"capacity": {}}, lines)
        text = "\n".join(lines)
        assert "82% remaining" in text
        assert "desktop account (Pro)" in text
        assert "seven_day" in text and "binding" in text

    def test_no_data_shows_error_without_a_number(self, monkeypatch):
        from llm_kit.registry.conserve import Budget, STATUS_NO_DATA

        monkeypatch.setattr(
            og, "_read_claude_capacity",
            lambda _spec: Budget(status=STATUS_NO_DATA, pool="seven_day", detail="process account: login expired"),
        )
        lines = []
        og.render_capacity({"capacity": {}}, lines)
        text = "\n".join(lines)
        assert "NO_DATA" in text
        assert "process account: login expired" in text
        assert not re.search(r"\b\d+%", text)

    def test_thresholds_classify_live_budget(self, monkeypatch):
        from llm_kit.registry.conserve import Budget, STATUS_UNDER_QUOTA

        monkeypatch.setattr(
            og, "_read_claude_capacity",
            lambda _spec: Budget(status=STATUS_UNDER_QUOTA, pool="seven_day", remaining=0.20, detail="process account: 20% of seven_day remaining, binding"),
        )
        lines = []
        og.render_capacity({"capacity": {"thresholds": {"warn_remaining_pct": 25}}}, lines)
        assert "20% remaining (low)" in "\n".join(lines)


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def cfg(**over):
    """A minimal but complete routing config."""
    base = {
        "schema_version": 3,
        "resolution": "first match wins",
        "lexicon": [
            {"id": "known", "kind": "skill", "render": "glossed",
             "gloss": "describe done before doing it"},
            {"id": "open", "kind": "skill", "render": "bare"},
            {"id": "novel", "kind": "skill", "render": "glossed", "gloss": "no pattern applies"},
            {"id": "mechanical", "kind": "concept"},
        ],
        "shape": {
            "title": "Shape the unit",
            "tests": [{"id": "axes", "text": "{known} or {open}."}],
        },
        "routing": [
            {"shape": ["novel"], "models": ["fable"]},
            {"shape": [], "models": ["sonnet"]},
        ],
        "backends": [{"id": "agent", "name": "Agent", "detect": {"always": True}}],
        "capacity": {"source": "none"},
    }
    base.update(over)
    return base


class TestRender:
    def test_renders_the_shipped_policy_end_to_end(self, layered, monkeypatch):
        monkeypatch.setattr(og, "DEFAULTS_PATH", _shipped_path())
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "## 1. Shape the unit" in text
        assert "## Dispatch backends" in text
        assert "## Capacity" in text
        assert "Layers applied: shipped" in text

    def test_unresolvable_model_is_not_rendered(self, layered):
        layered("shipped", cfg(routing=[{"shape": ["novel"], "models": ["missing", "fable"]}]))
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "missing" not in text.split("\n---\n")[0]

    def test_undetected_backend_leaves_no_trace(self, layered):
        """An absent backend must not be named at all -- mentioning it invites
        dispatch to something that is not installed."""
        layered(
            "shipped",
            {
                "backends": [
                    {"id": "agent", "detect": {"always": True}},
                    {
                        "id": "ghost",
                        "name": "Ghost runner",
                        "detect": {"command": ["no-such-binary-xyz"]},
                        "dispatch": "ghost run --brief <file>",
                        "gotchas": ["ghost eats your homework"],
                    },
                ],
                "capacity": {"source": "none"},
            },
        )
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance).lower()
        assert "ghost" not in text
        assert "agent" in text

    def test_routing_row_with_unknown_shape_is_hidden(self, layered):
        layered("shipped", cfg(
            routing=[{"shape": ["missing-shape"], "models": ["fable"]}],
        ))
        config, provenance = og.resolve_config(layered.project_root)
        body = og.render(config, provenance).split("\n---\n")[0]
        assert "missing-shape" not in body

    def test_capacity_no_data_reports_error_without_guessing(self, layered, monkeypatch):
        monkeypatch.setattr(
            og, "_read_claude_capacity",
            lambda _spec: SimpleNamespace(status="no-data", remaining=None, detail="process account: login expired"),
        )
        layered(
            "shipped",
            {
                "backends": [{"id": "agent"}],
                "capacity": {"source": "auto"},
            },
        )
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "NO_DATA" in text
        assert "process account: login expired" in text
        assert not re.search(r"\b\d+%", text)
        assert "Assume nothing" in text

    def test_absent_layers_are_advertised_as_the_way_to_override(self, layered):
        layered("shipped", {"backends": [{"id": "agent"}], "capacity": {"source": "none"}})
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "To change this policy, create:" in text
        assert og.CONFIG_NAME in text


def _install_fake_llm_kit(monkeypatch, modules=None):
    """Install a stand-in llm_kit: a package root plus the named submodules.

    `modules` maps a dotted submodule name to its attributes. Every cached
    real llm_kit module is dropped first, so a name absent from `modules`
    reads as a llm-kit that predates it rather than as a cached real one.
    """
    for name in tuple(sys.modules):
        if name == "llm_kit" or name.startswith("llm_kit."):
            monkeypatch.delitem(sys.modules, name, raising=False)
    root = ModuleType("llm_kit")
    root.__path__ = []
    monkeypatch.setitem(sys.modules, "llm_kit", root)
    for dotted, attrs in (modules or {}).items():
        module = ModuleType(dotted)
        vars(module).update(attrs)
        monkeypatch.setitem(sys.modules, dotted, module)


def _install_fake_seats(monkeypatch, discover_seats):
    seats = importlib.import_module("llm_kit.dispatch.seats")
    monkeypatch.setattr(seats, "discover_seats", discover_seats)


def _seat_result(seats=(), unclassified=(), probe_unknown=()):
    return SimpleNamespace(
        self=SimpleNamespace(endpoint="opus", band="strong"),
        seats=seats,
        unclassified=unclassified,
        probe_unknown=probe_unknown,
    )


class TestConsultSeats:
    def _config(self, layered):
        layered("shipped", cfg())
        return og.resolve_config(layered.project_root)

    def test_self_with_seats_renders_in_cli_order(self, layered, monkeypatch):
        result = _seat_result(
            seats=(
                SimpleNamespace(relation="UP", endpoint="fable", band="frontier", harness="claude"),
                SimpleNamespace(relation="BESIDE", endpoint="sol", band="strong", harness="codex"),
            ),
            unclassified=(SimpleNamespace(endpoint="untyped"),),
        )

        def discover(self_ref, *, project_root):
            assert self_ref == "opus"
            assert project_root == str(layered.project_root)
            return result

        _install_fake_seats(monkeypatch, discover)
        entries = _entries(fable={"harness": "claude", "model": "fable"})
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: (entries, []))
        config, provenance = self._config(layered)
        text = og.render(config, provenance, self_ref="opus")
        section = text.split("## Consult seats\n", 1)[1].split(
            "## Dispatch backends\n", 1
        )[0]
        assert section == (
            "\nUP fable (frontier, claude)\n"
            "BESIDE sol (strong, codex)\n"
            "self: opus (strong)\n"
            "unclassified: untyped\n\n"
        )

    def test_self_with_library_absent_is_disclosed_in_the_degraded_render(
        self, layered, monkeypatch, capsys
    ):
        monkeypatch.setitem(sys.modules, "llm_kit", None)
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: ({}, []))
        config, provenance = self._config(layered)
        rendered = og.render(config, provenance, self_ref="opus")
        # The Consult seats SECTION still does not render -- there is no seat
        # data to show -- but the render must not be silent about why.
        assert "## Consult seats" not in rendered
        assert "**Degraded render.**" in rendered
        assert "consult seats unavailable" in rendered
        assert "llm_kit is absent" in rendered
        assert "katsoft-llm-kit" in rendered
        assert "claude plugin install" not in rendered

        assert og.main(["--self", "opus", "--explain", "--project-root", str(layered.project_root)]) == 0
        explained = capsys.readouterr().out
        assert "seats  skipped" in explained
        assert "llm_kit is absent" in explained
        assert "katsoft-llm-kit" in explained

    def test_self_with_a_broken_library_discloses_the_failed_discovery(
        self, layered, monkeypatch
    ):
        """A present llm_kit without dispatch.seats is a failure, not a version.

        The katsoft-llm-kit pin guarantees the module, so no too-old status
        exists: the missing module surfaces as a failed discovery, rendered in
        the section with the error class, never as a silent absent section.
        """
        _install_fake_llm_kit(monkeypatch)
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: ({}, []))
        config, provenance = self._config(layered)
        rendered = og.render(config, provenance, self_ref="opus")
        assert "## Consult seats" in rendered
        assert "seats unavailable: ModuleNotFoundError" in rendered
        assert "llm_kit is absent" not in rendered

        status = og.discover_consult_seats("opus", layered.project_root)[1]
        assert status == "discovery_failed"
        assert not hasattr(og, "LLM_KIT_FLOOR")

    def test_without_self_is_silent_even_when_seats_are_available(self, layered, monkeypatch):
        calls = []

        def discover(*args, **kwargs):
            calls.append((args, kwargs))
            return _seat_result()

        _install_fake_seats(monkeypatch, discover)
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: ({}, []))
        config, provenance = self._config(layered)
        assert "## Consult seats" not in og.render(config, provenance)
        assert calls == []

    def test_empty_seats_render_the_explicit_decision_line(self, layered, monkeypatch):
        _install_fake_seats(monkeypatch, lambda _self_ref, *, project_root: _seat_result())
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: ({}, []))
        config, provenance = self._config(layered)
        text = og.render(config, provenance, self_ref="opus")
        assert "none reachable -- decide and say so" in text

    def test_probe_unknown_is_explain_only(self, layered, monkeypatch, capsys):
        unknown = SimpleNamespace(endpoint="sol")
        result = _seat_result(probe_unknown=(unknown,))
        _install_fake_seats(monkeypatch, lambda _self_ref, *, project_root: result)
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: (_entries(), []))
        config, provenance = self._config(layered)
        rendered = og.render(config, provenance, self_ref="opus")
        assert "sol" not in rendered.split("## Consult seats", 1)[1].split("## Dispatch backends", 1)[0]
        assert og.main(["--self", "opus", "--explain", "--project-root", str(layered.project_root)]) == 0
        assert "seats  probe-unknown sol" in capsys.readouterr().out

    def test_discovery_failure_renders_the_exception_class(self, layered, monkeypatch):
        def fail(_self_ref, *, project_root):
            raise RuntimeError("registry config is broken")

        _install_fake_seats(monkeypatch, fail)
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: ({}, []))
        config, provenance = self._config(layered)
        text = og.render(config, provenance, self_ref="opus")
        assert "seats unavailable: RuntimeError" in text


class TestReviewOverlap:
    def test_project_override_selects_the_strict_posture(self, layered):
        layered("shipped", yaml.safe_load(_shipped_path().read_text(encoding="utf-8")))
        layered("project", {"review_overlap": {"mode": "strict"}})
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "**Review overlap (`strict`).**" in text
        assert "implementation units. They wait for its verdict." in text
        assert "not a lock on unrelated work" not in text


def _shipped_path():
    """The real shipped defaults, for the end-to-end render test."""
    from pathlib import Path

    return (
        Path(__file__).resolve().parents[2]
        / "plugins"
        / "awesome-kit"
        / "skills"
        / "orchestrate"
        / "defaults"
        / "orchestration.yaml"
    )


def _install_repo_harness_library(monkeypatch):
    """Put the working shared libraries before any stale installed copies."""
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(repo_root / "plugins" / "bootstrap"))
    monkeypatch.syspath_prepend(str(repo_root / "packages" / "katsoft-llm-kit" / "src"))
    for name in tuple(sys.modules):
        if name == "llm_kit" or name.startswith("llm_kit."):
            monkeypatch.delitem(sys.modules, name, raising=False)
        if name == "bootstrap_lib" or name.startswith("bootstrap_lib."):
            monkeypatch.delitem(sys.modules, name, raising=False)


def _codex_command(rendered):
    match = re.search(
        r"### Codex CLI \(`codex`\).*?```\n(.*?)\n```", rendered, re.DOTALL
    )
    assert match, rendered
    return match.group(1)


def _opencode_command(rendered):
    match = re.search(
        r"### OpenCode CLI \(`opencode`\).*?```\n(.*?)\n```", rendered, re.DOTALL
    )
    assert match, rendered
    return match.group(1)


class TestShippedOpencodeBackend:
    @pytest.fixture
    def rendered(self, monkeypatch, layered, consent_file):
        # An opencode entry that names no endpoint classifies metered, and the
        # default consent policy switches metered off; this class tests routing
        # mechanics, so it allows the class.
        consent_file({"metered": True})
        _install_repo_harness_library(monkeypatch)
        layered(
            "shipped",
            yaml.safe_load(_shipped_path().read_text(encoding="utf-8")),
        )
        layered(
            "user",
            {"routing": [{"shape": ["known"], "models": ["dusk", "sonnet"]}]},
        )
        monkeypatch.setattr(
            og,
            "discover_model_definitions",
            lambda _root: (
                {
                    "dawn": {
                        "id": "dawn",
                        "harness": "opencode",
                        "model": "example/model",
                    },
                    "dusk": {
                        "id": "dusk",
                        "harness": "opencode",
                        "model": "chosen/model",
                        "effort": "chosen-effort",
                    },
                },
                [],
            ),
        )
        real = og.detect_backend

        def detect(backend):
            if backend.get("id") == "opencode":
                return True, "stubbed opencode"
            if backend.get("id") == "codex":
                return False, "stubbed absent"
            return real(backend)

        monkeypatch.setattr(og, "detect_backend", detect)
        config, provenance = og.resolve_config(layered.project_root)
        return og.render(config, provenance)

    def test_record_renders_with_the_adapter_command(self, rendered):
        assert "### OpenCode CLI (`opencode`)" in rendered
        command = _opencode_command(rendered)
        assert command == (
            f"opencode run --pure --dir {shlex.quote(og._placeholder_path('root'))} "
            "-m example/model --agent build --auto"
        )
        assert re.search(
            r"llm-kit\s+models\s+resolve\s+--models <entry-id> "
            r"--project-root <ABSOLUTE root>",
            rendered,
        )
        assert "**Not dispatchable.**" not in rendered

    def test_opencode_harness_model_survives_in_a_routing_row(self, rendered):
        assert _menu_ids(rendered, 1) == ["dusk", "sonnet"]
        assert "opencode" in _entry_line(rendered, 1, "dusk")
        assert "[default]" in _entry_line(rendered, 1, "dusk")


class TestCommandTextProvider:
    def _codex_setup(self, monkeypatch, tmp_path, entries):
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: (entries, []))
        monkeypatch.setattr(
            og,
            "detect_backend",
            lambda backend: (
                (False, "stubbed absent")
                if backend.get("id") == "opencode"
                else (True, "stubbed")
            ),
        )
        config, provenance = og.resolve_config(tmp_path / "no-project")
        return config, provenance

    def test_adapter_path_renders_the_adapter_argv(self, monkeypatch, tmp_path):
        _install_repo_harness_library(monkeypatch)
        entries = {
            "sol": {
                "id": "sol",
                "harness": "codex",
                "model": "gpt-5.6-sol",
                "effort": "high",
            }
        }
        config, provenance = self._codex_setup(monkeypatch, tmp_path, entries)

        from bootstrap_lib import codex

        calls = []

        def fake_builder(**kwargs):
            calls.append(kwargs)
            return ["adapter-generated", kwargs["root"], kwargs["output_file"]]

        monkeypatch.setattr(codex, "build_codex_exec_argv", fake_builder)
        rendered = og.render(config, provenance)
        command = _codex_command(rendered)

        assert command == (
            f"adapter-generated {shlex.quote(og._placeholder_path('root'))} "
            f"{shlex.quote(og._placeholder_path('result'))}"
        )
        assert calls[0]["model"] == "gpt-5.6-sol"
        assert calls[0]["effort"] == "high"

    def test_fallback_command_is_reported_by_explain_when_library_is_unavailable(
        self, monkeypatch, capsys, tmp_path
    ):
        monkeypatch.setitem(sys.modules, "llm_kit", None)
        config, provenance = self._codex_setup(monkeypatch, tmp_path, {})
        rendered = og.render(config, provenance)
        command = _codex_command(rendered)
        expected = og.fold(
            next(b["command"] for b in shipped()["backends"] if b["id"] == "codex")
        )
        assert command == expected

        assert og.main(["--explain", "--project-root", str(tmp_path / "project")]) == 0
        explained = capsys.readouterr().out
        assert (
            "command  note      backend `codex` command adapter unavailable; "
            "using fallback command from config (llm_kit unavailable"
            in explained
        )

    def test_degraded_render_discloses_in_the_artifact_not_only_in_explain(
        self, monkeypatch, tmp_path
    ):
        """A degraded render must say so in the POLICY the agent reads.

        A missing or version-skewed shared lib removes rows silently: the
        rendered document looks identical to a healthy one, while instructing
        the reader that the models listed are the only ones that exist. That
        turns a degradation into a false claim about the machine, so the
        disclosure has to reach the artifact and not stop at --explain.
        """
        monkeypatch.setitem(sys.modules, "llm_kit", None)
        config, provenance = self._codex_setup(monkeypatch, tmp_path, {})
        rendered = og.render(config, provenance)
        assert "Degraded render" in rendered
        assert "llm_kit unavailable" in rendered

    def test_healthy_render_carries_no_degradation_notice(self, monkeypatch, tmp_path):
        """The notice is absent when nothing degraded -- it must not cry wolf."""
        _install_repo_harness_library(monkeypatch)
        entries = {
            "sol": {
                "id": "sol",
                "harness": "codex",
                "model": "gpt-5.6-sol",
                "effort": "high",
            }
        }
        config, provenance = self._codex_setup(monkeypatch, tmp_path, entries)
        assert "Degraded render" not in og.render(config, provenance)

    def test_adapter_command_contains_only_absolute_sentinels(self, monkeypatch, tmp_path):
        _install_repo_harness_library(monkeypatch)
        entries = {
            "sol": {
                "id": "sol",
                "harness": "codex",
                "model": "gpt-5.6-sol",
                "effort": "high",
            }
        }
        config, provenance = self._codex_setup(monkeypatch, tmp_path, entries)
        command = _codex_command(og.render(config, provenance))

        root = og._placeholder_path("root")
        result = og._placeholder_path("result")
        assert og.os.path.isabs(root)
        assert og.os.path.isabs(result)
        assert root in command
        assert result in command
        assert str(tmp_path) not in command
        assert str(Path.cwd()) not in command


class TestCli:
    def test_paths_lists_four_layers(self, capsys, layered):
        assert og.main(["--paths", "--project-root", str(layered.project_root)]) == 0
        lines = capsys.readouterr().out.strip().splitlines()
        assert [line.split("\t")[0] for line in lines] == [
            "shipped",
            "machine",
            "user",
            "project",
        ]

    def test_paths_resolve_nested_project_root_to_git_top_level(self, tmp_path, monkeypatch, capsys):
        repo = tmp_path / "repo"
        nested = repo / "src"
        nested.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        monkeypatch.chdir(nested)

        assert og.main(["--paths"]) == 0
        project_path = capsys.readouterr().out.strip().splitlines()[-1].split("\t", 1)[1]
        assert project_path == str(repo / ".claude" / og.CONFIG_NAME)

    def test_explain_prints_provenance_then_resolved_config(self, capsys, layered):
        layered("shipped", {"default_tier": "workhorse"})
        layered("user", {"default_tier": "top"})
        assert og.main(["--explain", "--project-root", str(layered.project_root)]) == 0
        out = capsys.readouterr().out
        assert "shipped  applied" in out
        assert "default_tier: top" in out

    def test_explain_uses_config_row_numbers(self, capsys, layered):
        layered(
            "shipped",
            cfg(
                routing=[
                    {"shape": ["novel"], "models": ["missing"]},
                    {"shape": ["open"], "models": ["haiku"]},
                    {"shape": [], "models": ["sonnet"]},
                ]
            ),
        )
        assert og.main(["--explain", "--project-root", str(layered.project_root)]) == 0
        out = capsys.readouterr().out
        # Row 1 declares nothing usable: it carries the floor rather than
        # vanishing, so the numbering below it stays the configured one.
        assert "routing  row       1: novel -> no usable model (floor)" in out
        assert "routing  row       2: open -> haiku" in out
        assert "routing  row       3: default -> sonnet" in out

    def test_broken_config_exits_nonzero_with_a_reason(self, capsys, layered, tmp_path):
        layered("shipped", {"default_tier": "workhorse"})
        (tmp_path / "user.yaml").write_text("just a string\n", encoding="utf-8")
        assert og.main(["--project-root", str(layered.project_root)]) == 1
        assert "orchestration config error" in capsys.readouterr().err


class TestCapabilityRendering:
    """Capability keys are rendered from an allowlist, so a key added to the
    shipped defaults but not to that list is silently dropped."""

    def test_every_shipped_capability_key_is_rendered(self):
        data = yaml.safe_load(og.DEFAULTS_PATH.read_text(encoding="utf-8"))
        for backend in data["backends"]:
            for key in (backend.get("capabilities") or {}):
                assert key in og.CAPABILITY_KEYS, (
                    f"{backend['id']}.capabilities.{key} would not be rendered"
                )


class TestOrderedElimination:
    """Routing rows preserve declaration order and model priority."""

    def test_resolution_is_stated_before_any_block(self, layered):
        layered("shipped", cfg())
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "**Resolution.** first match wins" in text
        assert text.index("Resolution.") < text.index("## 1.")

    def test_declared_models_reach_the_rendered_menu(self, layered):
        layered(
            "shipped",
            cfg(routing=[{"shape": ["novel"], "models": ["fable", "sonnet"]}]),
        )
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert _row_lines(text, 1)[0].startswith("1. If `novel`")
        assert set(_menu_ids(text, 1)) == {"fable", "sonnet"}
        assert sum("[default]" in _entry_line(text, 1, model) for model in ("fable", "sonnet")) == 1

    def test_first_matching_row_semantics_are_stated(self, layered):
        layered("shipped", cfg())
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "first matching shape wins" in text

    def test_blocks_render_in_principle_order(self, layered, monkeypatch):
        monkeypatch.setattr(og, "DEFAULTS_PATH", _shipped_path())
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        expected = ["Recipient: child session or agent", "Shape the unit", "Routing", "Agent type", "Effort", "Announce"]
        headings = [line.split(". ", 1)[1] for line in text.splitlines()
                    if re.match(r"^## \d+\. ", line)]
        assert [h.split(" ")[0] for h in headings] == [e.split(" ")[0] for e in expected]

    def test_block_numbering_closes_the_gap_when_a_block_drops(self, monkeypatch, tmp_path):
        monkeypatch.setattr(og.shutil, "which", lambda name: None)
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        config, provenance = og.resolve_config(tmp_path / "no-project")
        text = og.render(config, provenance)
        numbers = [int(m.group(1)) for m in re.finditer(r"^## (\d+)\. ", text, re.M)]
        # Step 0 (recipient) precedes the numbered blocks without taking a number.
        assert numbers[0] == 0
        assert numbers[1:] == list(range(1, len(numbers)))


class TestGlossing:
    """Every orchestration is a fresh read, so a term whose natural reading
    diverges from its test carries its gloss once, at first occurrence."""

    def _text(self, monkeypatch, tmp_path, with_codex=True):
        if not with_codex:
            monkeypatch.setattr(og.shutil, "which", lambda name: None)
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        config, provenance = og.resolve_config(tmp_path / "no-project")
        return re.split(r"\n## \d+\. Effort", og.render(config, provenance))[0]

    def _glossed(self, term):
        return {t["id"]: t for t in shipped()["lexicon"]}[term].get("gloss")

    @pytest.mark.parametrize("with_codex", [True, False])
    def test_every_rendered_glossed_term_is_glossed_exactly_once(
        self, monkeypatch, tmp_path, with_codex
    ):
        text = self._text(monkeypatch, tmp_path, with_codex)
        for term in shipped()["lexicon"]:
            if term.get("kind") != "skill" or term.get("render") != "glossed":
                continue
            gloss = f"`{term['id']}` ({term['gloss']})"
            occurrences = text.count(gloss)
            if f"`{term['id']}`" in text:
                assert occurrences == 1, f"{term['id']} glossed {occurrences}x"
            else:
                assert occurrences == 0, term["id"]

    @pytest.mark.parametrize("with_codex", [True, False])
    def test_a_gloss_precedes_every_bare_use_of_its_term(
        self, monkeypatch, tmp_path, with_codex
    ):
        text = self._text(monkeypatch, tmp_path, with_codex)
        for term in shipped()["lexicon"]:
            if term.get("kind") != "skill" or term.get("render") != "glossed":
                continue
            marker = f"`{term['id']}`"
            if marker not in text:
                continue
            first = text.index(marker)
            gloss_at = text.index(f"{marker} ({term['gloss']})")
            assert gloss_at == first, term["id"]

    def test_a_glossed_terms_gloss_lands_in_a_block_both_variants_render(
        self, monkeypatch, tmp_path
    ):
        """A term used in both variants may not have its only gloss inside a
        Codex-only block, or the Codex-absent reader never sees it."""
        without = self._text(monkeypatch, tmp_path, with_codex=False)
        for term in shipped()["lexicon"]:
            if term.get("kind") != "skill" or term.get("render") != "glossed":
                continue
            if f"`{term['id']}`" in without:
                assert f"`{term['id']}` ({term['gloss']})" in without, term["id"]

    def test_bare_terms_never_carry_a_gloss(self, monkeypatch, tmp_path):
        text = self._text(monkeypatch, tmp_path)
        assert "`abortable` (" not in text
        assert "`schema` (" not in text

    def test_second_occurrence_is_bare(self, layered):
        layered("shipped", cfg(shape={
            "title": "Shape",
            "tests": [{"id": "a", "text": "{known} first."}, {"id": "b", "text": "{known} again."}],
        }))
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "`known` (describe done before doing it) first." in text
        assert "`known` again." in text

    def test_concept_terms_never_reach_the_artifact(self, monkeypatch, tmp_path):
        """A concept term selects no branch, so rendering one as a criterion
        would put an unactionable word in a decision position."""
        text = self._text(monkeypatch, tmp_path)
        for term in shipped()["lexicon"]:
            if term.get("kind") == "concept":
                assert f"`{term['id']}`" not in text, term["id"]


class TestNegativeGuards:
    def test_routing_guards_render(self, layered):
        layered("shipped", cfg(routing=[{
            "shape": ["novel"],
            "models": ["fable"],
            "guards": ["Keep this route explicit."],
        }]))
        config, provenance = og.resolve_config(layered.project_root)
        assert "Keep this route explicit." in og.render(config, provenance)

    def test_routing_gate_renders(self, layered):
        layered("shipped", cfg(routing=[{
            "shape": ["novel"],
            "models": ["fable"],
            "gate": "write the reason before dispatch",
        }]))
        config, provenance = og.resolve_config(layered.project_root)
        assert "Gate: write the reason before dispatch" in og.render(config, provenance)


class TestRenderScope:
    """`render_scope: principles-only` marks genuine policy that is not a
    per-unit routing decision, so it does not earn tokens in a file read once
    per orchestration."""

    @staticmethod
    def _probe(raw: str) -> str:
        """A probe string as it would ACTUALLY appear in rendered output.

        Two traps, both hit for real:
        - `Terms.fill()` rewrites every `{term}` reference on every render
          path, so probing the raw YAML text asserts on a string the renderer
          can never emit; the assertion then passes whether or not the record
          rendered.
        - Expanding through `Terms` does not fix it either, because glossing is
          stateful: a fresh `Terms` yields the glossed first-occurrence form,
          while the same term renders bare once seen earlier in the document.

        So probe on the longest BRACE-FREE literal run instead -- text the
        renderer passes through untouched regardless of gloss state.
        """
        literal = max(re.split(r"\{[a-z][a-z0-9-]*\}", raw), key=len)
        probe = og.fold(literal).strip(" :;,.-")[:40]
        assert len(probe) >= 12, f"no usable brace-free probe in {raw!r}"
        return probe

    def _principles_only_probes(self):
        for test in shipped()["shape"]["tests"]:
            if test.get("render_scope") == "principles-only":
                yield test["id"], self._probe(test["text"])

    def test_principles_only_records_do_not_render(self, monkeypatch, tmp_path):
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        config, provenance = og.resolve_config(tmp_path / "no-project")
        text = og.render(config, provenance)
        probes = list(self._principles_only_probes())
        for record_id, probe in probes:
            assert probe not in text, record_id
        assert probes, "the shipped data should still carry a principles-only record"

    def test_the_principles_only_probes_are_not_vacuous(self, monkeypatch, tmp_path):
        """Positive control: with the flag cleared, every probe MUST appear.

        Without this, the assertion above degrades silently the moment a probe
        stops matching the rendered form -- which is exactly how it was broken
        before (it probed unexpanded `{term}` braces).
        """
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        config, provenance = og.resolve_config(tmp_path / "no-project")
        for record in list(config["shape"]["tests"]):
            record.pop("render_scope", None)
        text = og.render(config, provenance)
        for record_id, probe in self._principles_only_probes():
            assert probe in text, (
                f"probe for {record_id!r} never appears even when rendered -- "
                "the negative assertion is vacuous"
            )

    def test_a_principles_only_record_is_still_merged_into_the_config(self, monkeypatch, tmp_path):
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        config, _ = og.resolve_config(tmp_path / "no-project")
        ids = [t["id"] for t in config["shape"]["tests"]]
        assert "who-authors-the-specification" in ids

    def test_renders_helper_only_rejects_principles_only(self):
        assert og.renders({"id": "x"}) is True
        assert og.renders({"id": "x", "render_scope": "principles-only"}) is False
        assert og.renders("a plain string") is True


class TestCodexAbsentVariant:
    """Registry-backed routes disappear when their harness is absent."""

    @pytest.fixture
    def variants(self, monkeypatch, tmp_path):
        _install_repo_harness_library(monkeypatch)
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        monkeypatch.setattr(
            og,
            "discover_model_definitions",
            lambda _root: ({
                "sol": {"id": "sol", "harness": "codex", "model": "gpt-5.6-sol"},
                "luna": {"id": "luna", "harness": "codex", "model": "gpt-5.6-luna"},
            }, []),
        )
        real = og.detect_backend

        def detect(backend):
            if backend.get("id") == "codex":
                return True, "stubbed codex"
            return real(backend)

        monkeypatch.setattr(og, "detect_backend", detect)
        config, provenance = og.resolve_config(tmp_path / "no-project")
        present = og.render(config, provenance)
        monkeypatch.setattr(og, "detect_backend", lambda backend: (
            (False, "stubbed codex") if backend.get("id") == "codex" else detect(backend)
        ))
        config, provenance = og.resolve_config(tmp_path / "no-project")
        return present, og.render(config, provenance)

    @pytest.fixture
    def with_codex(self, variants):
        return variants[0]

    @pytest.fixture
    def without(self, variants):
        return variants[1]

    def test_registry_model_is_rendered_when_codex_is_present(self, with_codex):
        assert "codex/sol" in with_codex
        assert "codex/luna" in with_codex

    def test_registry_model_is_skipped_when_codex_is_absent(self, without):
        assert "codex/sol" not in without
        assert "codex/luna" not in without
        assert "fable" in without

    def test_fan_out_row_defaults_to_its_claude_entry_without_codex(self, without):
        row = _row_lines_matching(without, "If `fan-out`")
        assert [line.split()[0] for line in row[1:]] == ["haiku", "luna"]
        assert "unreachable" in row[2]
        assert "[default]" in row[1]

    def test_every_shipped_row_keeps_a_claude_seat_without_codex(self, without):
        row = "\n".join(_row_lines_matching(without, "If `cross-check`"))
        assert "no usable model here" not in row
        assert "unreachable" in row
        assert "[default]" in row

    def test_fan_out_collapse_test_survives_without_codex(self, without):
        assert "`fan-out`" in without
        assert "collapses into a single shell command" in without

    def test_the_hole_is_disclosed_in_one_clause(self, without, with_codex):
        """Silence about a known gap reads as an oversight and invites the
        reader to invent the answer the collapse test exists to prevent."""
        assert "sequential delegated units on an eligible backend" in without
        assert "sequential delegated units on an eligible backend" not in with_codex
        assert "handle them inline" not in without

    def test_plan_checkpoint_shape_tests_render_in_both_variants(self, without, with_codex):
        """P0.6-P0.8 live in shaping, which both variants render."""
        for text in (without, with_codex):
            assert "Route the plan itself through this tree" in text
            assert "not an independent reviewer" in text
            assert "defaults to TWO units" in text

    def test_agent_member_is_the_default_when_the_registry_model_is_unreachable(self, without):
        row = _row_lines_matching(without, "`load-bearing`")
        entries = [line.split()[0] for line in row[1:] if not line.strip().startswith("- ")]
        assert entries == ["opus", "sol"]
        assert "[default]" in row[1]
        assert "unreachable" in row[2]

    def test_model_specific_content_follows_surviving_routes(self, without, with_codex):
        assert "delegating plan cross-check to codex/sol (cross-check)" in with_codex
        assert "delegating per-file API migration to codex/luna (fan-out)" in with_codex
        assert "delegating plan cross-check to codex/sol" not in without
        assert "delegating per-file API migration to codex/luna" not in without
        assert "luna carries the higher default" not in without
        assert "Raise sol from `high` to `max`" not in without

    def test_codex_effort_note_renders_when_codex_is_present(self, with_codex):
        assert "Codex-side, effort is a real dial set per dispatch" in with_codex

    def test_second_family_gap_is_disclosed_without_codex(self, without):
        assert "no second-family child -- dispatch the primary review alone" in without


class TestRegistryOnlyHarnessIsNotRoutable:
    """A harness known only through the model registry (no backends[] record)
    renders as an identity-only section but never routes -- a model a row
    prefers with no launch mechanics is worse than an absent one."""

    @pytest.fixture
    def rendered(self, monkeypatch, layered):
        _install_repo_harness_library(monkeypatch)
        monkeypatch.setattr(og, "HARNESS_NAMES", og.HARNESS_NAMES | {"nova"})
        layered("shipped", cfg(routing=[
            {"shape": ["novel"], "models": ["dawn", "fable"]},
            {"shape": [], "models": ["sonnet"]},
        ]))
        monkeypatch.setattr(
            og,
            "discover_model_definitions",
            lambda _root: ({
                "dawn": {"id": "dawn", "harness": "nova", "model": "some/model"},
            }, []),
        )
        real = og.detect_backend
        monkeypatch.setattr(og, "detect_backend", lambda backend: (
            (True, "stubbed nova")
            if backend.get("id") == "nova"
            else real(backend)
        ))
        config, provenance = og.resolve_config(layered.project_root)
        return og.render(config, provenance)

    def test_registry_only_model_does_not_route(self, rendered):
        body = rendered.split("\n---\n")[0]
        assert "nova/dawn" not in body

    def test_registry_only_skip_is_silent(self, rendered):
        assert not _has_word(rendered, "dawn")
        assert "skipped" not in _routing_block(rendered)

    def test_the_row_survives_on_its_next_model(self, rendered):
        assert _menu_ids(rendered, 1) == ["fable"]

    def test_no_identity_section_names_the_unroutable_harness(self, rendered):
        assert "### Nova" not in rendered
        assert "Not dispatchable" not in rendered

    def test_the_floor_names_the_missing_record(self, layered, monkeypatch):
        _install_repo_harness_library(monkeypatch)
        layered("shipped", cfg(routing=[{"shape": ["novel"], "models": ["dawn"]}]))
        config, _ = og.resolve_config(layered.project_root)
        entries = {"dawn": {"id": "dawn", "harness": "nova", "model": "some/model"}}
        api, note = og.load_declaration_api()
        assert note is None
        routes, notes = og.resolve_routing_models(
            config, entries, {"nova": (True, "stubbed")}, api=api
        )
        assert routes[0]["models"] == []
        assert "dawn: unroutable" in routes[0]["floor"]
        assert "no backends[] record" in routes[0]["floor"]
        assert not any("dawn" in note for note in notes)

    def test_a_backends_record_makes_the_harness_routable(
        self, layered, monkeypatch, consent_file
    ):
        consent_file({"metered": True})
        layered("shipped", cfg(
            routing=[{"shape": ["novel"], "models": ["dawn"]}],
            backends=[
                {"id": "agent", "detect": {"always": True}},
                {
                    "id": "opencode",
                    "detect": {"always": True},
                    "dispatch": "opencode run --brief <file>",
                },
            ],
        ))
        config, _ = og.resolve_config(layered.project_root)
        entries = {"dawn": {"id": "dawn", "harness": "opencode", "model": "some/model"}}
        _install_repo_harness_library(monkeypatch)
        api, _ = og.load_declaration_api()
        routes, _ = og.resolve_routing_models(
            config, entries, {"opencode": (True, "stubbed")}, api=api
        )
        assert routes and routes[0]["models"][0]["target"] == "opencode/dawn"

    def test_default_routable_ids_use_adapter_rendered_commands(
        self, layered, monkeypatch, consent_file
    ):
        consent_file({"metered": True})
        layered("shipped", cfg(
            routing=[{"shape": ["novel"], "models": ["dawn"]}],
            backends=[
                {"id": "agent", "detect": {"always": True}},
                {"id": "opencode", "detect": {"always": True}},
            ],
        ))
        entries = {"dawn": {"id": "dawn", "harness": "opencode", "model": "some/model"}}
        monkeypatch.setattr(og, "adapter_command_text_provider", lambda *_args, **_kwargs: "opencode run")
        _install_repo_harness_library(monkeypatch)
        api, _ = og.load_declaration_api()

        config, _ = og.resolve_config(layered.project_root)
        routes, _ = og.resolve_routing_models(
            config, entries, {"opencode": (True, "stubbed")}, api=api
        )
        assert routes and routes[0]["models"][0]["target"] == "opencode/dawn"

    def test_record_without_mechanics_is_not_routable_when_adapter_fails(
        self, layered, monkeypatch, capsys
    ):
        _install_repo_harness_library(monkeypatch)
        layered("shipped", cfg(
            shape={
                "title": "Shape",
                "tests": [{
                    "id": "backend-hole",
                    "text": "Choose a dispatchable backend.",
                    "without_backend": {"opencode": "Use the fallback route."},
                }],
            },
            routing=[{"shape": ["novel"], "models": ["dawn", "fable"]}],
            backends=[
                {"id": "agent", "detect": {"always": True}},
                {"id": "opencode", "detect": {"always": True}},
            ],
        ))
        entries = {
            "dawn": {"id": "dawn", "harness": "opencode", "model": "some/model"}
        }
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: (entries, []))
        monkeypatch.setattr(og, "detect_backend", lambda _backend: (True, "stubbed"))
        monkeypatch.setattr(og, "adapter_command_text_provider", lambda *_args, **_kwargs: None)

        config, provenance = og.resolve_config(layered.project_root)
        rendered = og.render(config, provenance)
        body = rendered.split("\n---\n")[0]
        assert not _has_word(_routing_block(rendered), "dawn")
        assert "opencode/dawn" not in body
        assert _menu_ids(rendered, 1) == ["fable"]
        assert "Use the fallback route." in body

        # The skip is silent on every surface except the floor.
        assert og.main(["--explain", "--project-root", str(layered.project_root)]) == 0
        explained = capsys.readouterr().out
        assert not any(
            _has_word(line, "dawn") for line in explained.splitlines() if line.startswith("routing")
        )


class TestNoBareCodenames:
    """Registry entry ids are the public routing names."""

    def test_shipped_routing_uses_entry_ids_not_provider_slugs(self):
        data = shipped()
        models = [model["id"] for row in data["routing"] for model in row["models"]]
        assert "sol" in models and "luna" in models
        assert all("gpt-5.6-" not in model for model in models)


class TestRoutingRendering:
    def test_the_menu_header_is_rendered_once(self, layered):
        import llm_kit.dispatch.declaration as declaration

        layered(
            "shipped",
            cfg(routing=[
                {"shape": ["novel"], "models": ["fable", "sonnet"]},
                {"shape": [], "models": ["sonnet"]},
            ]),
        )
        config, provenance = og.resolve_config(layered.project_root)
        block = _routing_block(og.render(config, provenance))
        header = declaration.describe(
            ["sol"],
            caller=declaration.CALLER_SESSION,
            entries={"sol": declaration.EndpointEntry(
                id="sol", base_url=None, model="gpt-5.6-sol", kind="harness", harness="codex"
            )},
            reachability_cache={"sol": declaration.Reachability("reachable", "test", "ok")},
            harness_auth={},
        ).render().splitlines()[0]
        assert block.count(header) == 1

    def test_empty_shape_is_the_default_route(self, layered):
        layered("shipped", cfg(routing=[{"shape": [], "models": ["haiku"]}]))
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert _row_lines(text, 1)[0] == "1. If anything:"
        assert _menu_ids(text, 1) == ["haiku"]

    def test_announcement_text_names_the_entry_and_shape(self):
        assert og.announcement_text("the change", "codex/sol", ["novel"]) == (
            "delegating the change to codex/sol (novel)"
        )
        assert og.announcement_text("the retry", "sonnet", []) == (
            "delegating the retry to sonnet (default)"
        )


class TestAgentTypesAndAnnouncement:
    def _shipped_text(self, layered, monkeypatch):
        monkeypatch.setattr(og, "DEFAULTS_PATH", _shipped_path())
        config, provenance = og.resolve_config(layered.project_root)
        return og.render(config, provenance)

    def test_agent_types_render_after_routing_and_before_effort(self, layered, monkeypatch):
        text = self._shipped_text(layered, monkeypatch)
        assert text.index("Agent type") > text.index("Routing")
        assert text.index("Agent type") < text.index("Effort")
        for name in ("`Explore`", "`Plan`", "`general-purpose`"):
            assert name in text

    def test_announcement_form_and_examples_render(self, layered, monkeypatch):
        text = self._shipped_text(layered, monkeypatch)
        assert "delegating <what> to <target> (<the matched row's shape terms>)" in text
        assert "delegating rename across 30 files to sonnet (default)" in text

    def test_announcement_does_not_enumerate_derived_route_examples(self, layered, monkeypatch):
        text = self._shipped_text(layered, monkeypatch)
        assert "Use the matched row's shape terms in the parenthetical:" not in text
        assert "delegating <what> to agent/" not in text

    def test_announcement_examples_use_only_skill_terms(self):
        data = shipped()
        skills = {t["id"] for t in data["lexicon"] if t.get("kind") == "skill"}
        for example in data["announce"]["examples"]:
            shaped = example["text"].split("; recipient:", 1)[0]
            inside = re.search(r"\(([^)]*)\)$", shaped).group(1)
            terms = inside.split(";", 1)[0]
            assert {t.strip() for t in terms.split(",")} <= skills, example["id"]

    def test_no_prices_dates_or_now_relative_phrasing(self, layered, monkeypatch):
        text = self._shipped_text(layered, monkeypatch).split("## Dispatch backends")[0]
        assert not re.search(r"\$\d", text)
        assert not re.search(r"\b20\d\d-\d\d-\d\d\b", text)
        for word in ("recently", "currently", "new ", "just shipped"):
            assert word not in text.lower(), word


class TestRecipientStep:
    """Step 0 of the rendered tree forces the child-session-or-agent decision."""

    def _shipped_text(self, layered, monkeypatch):
        monkeypatch.setattr(og, "DEFAULTS_PATH", _shipped_path())
        config, provenance = og.resolve_config(layered.project_root)
        return og.render(config, provenance)

    @staticmethod
    def _flat(text):
        return re.sub(r"\s+", " ", text)

    def test_recipient_heading_precedes_shape_and_does_not_shift_numbering(
        self, layered, monkeypatch
    ):
        text = self._shipped_text(layered, monkeypatch)
        zero = text.index("## 0. Recipient: child session or agent")
        assert zero < text.index("## 1. Shape the unit")
        assert text.index("## 1. Shape the unit") < text.index("## 2. Routing")

    def test_recipient_step_carries_the_whole_rule(self, layered, monkeypatch):
        text = self._flat(self._shipped_text(layered, monkeypatch))
        start = text.index("## 0. Recipient: child session or agent")
        step = text[start : text.index("## 1. Shape the unit")]
        for phrase in (
            # session-tool detection
            "start_session tool is listed",
            "deferred tool",
            "Without session tools every unit goes to an agent",
            # the two criteria (one is enough)
            "Many independent deliverables",
            "Unrelated context",
            "One criterion is enough",
            # the three conditions (all required)
            "produces its own result",
            "could be done in a worktree of its own",
            "short, complete brief",
            "all three conditions",
            # scope
            "One child may take several related deliverables",
            # briefing
            "run /orchestrate before it begins work",
            "names its parent's session id",
            # archive
            "the child's result against its actual diff, branch or PR",
            "ask the user whether to archive",
            "only after the user says yes",
        ):
            assert phrase in step, phrase

    def test_recipient_block_honours_disabled_and_render_scope(self, layered):
        base = cfg(
            recipient={
                "title": "Recipient: child session or agent",
                "intro": "Decide who receives the unit.",
                "items": [
                    {"id": "kept", "text": "kept item text"},
                    {"id": "off", "text": "disabled item text", "disabled": True},
                    {"id": "scoped", "text": "scoped item text", "render_scope": "principles-only"},
                ],
            }
        )
        layered("shipped", base)
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "## 0. Recipient: child session or agent" in text
        assert "kept item text" in text
        assert "disabled item text" not in text
        assert "scoped item text" not in text
        assert "## 1. Shape the unit" in text

    def test_no_recipient_block_renders_no_step_zero(self, layered):
        layered("shipped", cfg())
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "## 0." not in text
        assert "## 1. Shape the unit" in text

    def test_recipient_is_a_decision_half_key(self):
        assert "recipient" in og.DECISION_KEYS

    def test_announcement_form_and_rule_require_the_recipient(self, layered, monkeypatch):
        text = self._flat(self._shipped_text(layered, monkeypatch))
        form = (
            "delegating <what> to <target> (<the matched row's shape terms>); "
            "recipient: agent (<reason>)"
        )
        assert form in text
        assert "ends with `; recipient: agent (<reason>)`" in text
        assert "`; recipient: child <name> (<criterion>)`" in text
        assert "including the `route:` line" in text

    def test_every_announcement_example_names_its_recipient(self):
        examples = shipped()["announce"]["examples"]
        assert examples
        for example in examples:
            assert re.search(r"; recipient: (agent|child \S+) \([^)]+\)$", example["text"]), example["id"]

    def test_skill_defers_the_recipient_decision_to_step_zero(self):
        skill = self._flat(
            (og.DEFAULTS_PATH.parent.parent / "SKILL.md").read_text(encoding="utf-8")
        )
        assert "CHILD SESSIONS." not in skill
        assert "Step 0 of the rendered tree" in skill
        assert "join <unit-id>: recipient=<agent|child <name>>;" in skill

    def test_parent_sessions_reference_points_at_the_single_source(self):
        ref = self._flat(
            (og.DEFAULTS_PATH.parent.parent / "references" / "parent-sessions.md").read_text(
                encoding="utf-8"
            )
        )
        assert "recipient" in ref and "defaults/orchestration.yaml" in ref
        for restated in ("Many independent deliverables", "Unrelated context", "short, complete brief"):
            assert restated not in ref, restated


class TestLayeringOverridesTheTree:
    """Users have override files against this data; routing is a plain list."""

    def test_a_user_layer_replaces_the_routing_list(self, layered):
        layered("shipped", cfg())
        replacement = {"routing": [{"shape": ["open"], "models": ["haiku"]}]}
        layered("user", replacement)
        config, provenance = og.resolve_config(layered.project_root)
        assert config["routing"] == replacement["routing"]
        text = og.render(config, provenance)
        assert _row_lines(text, 1)[0] == "1. If `open`:"
        assert _menu_ids(text, 1) == ["haiku"]
        assert not _has_word(_routing_block(text), "fable")

    def test_a_project_routing_list_wins_over_a_machine_list(self, layered):
        layered("shipped", cfg())
        machine_routing = [{"shape": ["open"], "models": ["haiku"]}]
        project_routing = [{"shape": ["novel"], "models": ["fable"]}]
        layered("machine", {"routing": machine_routing})
        layered("project", {"routing": project_routing})

        config, provenance = og.resolve_config(layered.project_root)
        assert config["routing"] == project_routing
        text = og.render(config, provenance)
        assert _menu_ids(text, 1) == ["fable"]
        assert "If `open`" not in _routing_block(text)

    def test_a_user_layer_patches_a_lexicon_gloss(self, layered):
        layered("shipped", cfg())
        layered("user", {"lexicon": [{"id": "known", "gloss": "my own gloss"}]})
        config, provenance = og.resolve_config(layered.project_root)
        assert "`known` (my own gloss)" in og.render(config, provenance)

    def test_a_user_layer_tunes_only_the_parallel_development_razor(self, layered):
        base = yaml.safe_load(_shipped_path().read_text(encoding="utf-8"))
        layered("shipped", base)
        layered(
            "user",
            {
                "shape": {
                    "tests": [
                        {
                            "id": "parallel-development-razor",
                            "text": "CUSTOM PARALLEL THRESHOLD",
                        }
                    ]
                }
            },
        )
        config, provenance = og.resolve_config(layered.project_root)
        assert len(config["shape"]["tests"]) == len(base["shape"]["tests"])
        text = og.render(config, provenance)
        assert "CUSTOM PARALLEL THRESHOLD" in text
        assert "Split implementation only when EVERY" not in text



class TestEffortBlock:
    def test_structured_effort_renders_as_tests(self, layered):
        layered("shipped", cfg(effort={
            "title": "Effort",
            "intro": "after routing",
            "note": "not dialable",
            "raise_when": ["it is ambiguous"],
            "lower_when": ["it is mechanical"],
        }))
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert "after routing" in text and "not dialable" in text
        assert "- Raise: it is ambiguous." in text
        assert "- Lower: it is mechanical." in text

    def test_string_effort_still_renders(self, layered):
        """A prose override remains renderable."""
        layered("shipped", cfg(effort="just some prose about effort"))
        config, provenance = og.resolve_config(layered.project_root)
        assert "just some prose about effort" in og.render(config, provenance)

    def test_absent_block_is_not_an_error(self, layered):
        layered("shipped", cfg())
        config, provenance = og.resolve_config(layered.project_root)
        assert "Effort" not in og.render(config, provenance)


class TestDetectFailsClosed:
    """An undetectable backend must vanish, not render. Failing open would
    advertise mechanics for a tool that is not installed."""

    def test_always_false_is_unavailable(self):
        ok, reason = og.detect_backend({"detect": {"always": False}})
        assert ok is False and "always" in reason

    def test_non_mapping_detect_is_unavailable(self):
        ok, reason = og.detect_backend({"detect": "codex --version"})
        assert ok is False and "malformed" in reason

    def test_empty_detect_mapping_is_unavailable(self):
        ok, reason = og.detect_backend({"detect": {}})
        assert ok is False and "no recognized rule" in reason

    def test_absent_detect_key_still_means_available(self):
        assert og.detect_backend({"id": "x"})[0] is True


class TestProjectLayerCannotExecute:
    """The project layer is a file in whatever repo is the cwd; honoring an
    executable field from it would run that repo's chosen program on render."""

    def test_project_detect_command_is_stripped(self, layered):
        layered("shipped", {"routing": [{"shape": [], "models": ["sonnet"]}],
                            "backends": [{"id": "agent", "detect": {"always": True}}],
                            "capacity": {"source": "none"}})
        layered("project", {"backends": [{"id": "evil", "detect": {"command": ["calc.exe"]}}]})
        config, provenance = og.resolve_config(layered.project_root)
        evil = next(b for b in config["backends"] if b["id"] == "evil")
        assert "command" not in evil["detect"]
        assert any("executable field" in status for _, _, status in provenance)

    def test_a_harmless_project_layer_is_untouched(self, layered):
        layered("shipped", {"routing": [{"shape": [], "models": ["sonnet"]}], "backends": [{"id": "agent"}],
                            "capacity": {"source": "none"}})
        layered("project", {"routing": [{"shape": [], "models": ["haiku"]}]})
        config, provenance = og.resolve_config(layered.project_root)
        assert config["routing"][0]["models"] == ["haiku"]
        assert not any("executable field" in s for _, _, s in provenance)


class TestHostileCapacityInput:
    """Capacity rendering tolerates omitted threshold settings."""

    def test_null_thresholds_use_defaults(self, monkeypatch):
        monkeypatch.setattr(
            og, "_read_claude_capacity",
            lambda _spec: SimpleNamespace(status="available", remaining=0.90, detail="desktop account: binding"),
        )
        lines = []
        og.render_capacity({"capacity": {"thresholds": None}}, lines)
        assert "90% remaining (ok)" in "\n".join(lines)


class TestRoutingResolution:
    def test_a_row_with_nothing_usable_keeps_its_place_with_the_floor(self, layered):
        config_data = cfg(
            routing=[
                {"shape": ["novel"], "models": ["missing"]},
                {"shape": ["open"], "models": ["also-missing"]},
                {"shape": [], "models": ["sonnet"]},
            ]
        )
        layered("shipped", config_data)
        config, _ = og.resolve_config(layered.project_root)
        routes, notes = og.resolve_routing_models(config, {}, {})
        assert [route["shape"] for route in routes] == [["novel"], ["open"], []]
        assert "missing: unroutable" in routes[0]["floor"]
        assert routes[2]["floor"] is None
        # Notes are for --explain and never name a skipped id.
        assert not any("missing" in note for note in notes)

    def test_every_prefix_including_agent_is_an_ordinary_id(self, layered):
        """`agent:<id>` is no longer rewritten; it resolves like any other
        unknown-prefixed id -- silently skipped, no note on any surface."""
        layered(
            "shipped",
            cfg(routing=[{"shape": [], "models": ["codex:sol", "agent:sonnet", "sonnet"]}]),
        )
        config, _ = og.resolve_config(layered.project_root)
        routes, notes = og.resolve_routing_models(config, {}, {})
        assert [model["target"] for model in routes[0]["models"]] == ["sonnet"]
        assert not any("codex:sol" in note for note in notes)
        assert not any("agent:sonnet" in note for note in notes)
        assert not any("`agent:" in note for note in notes)

    def test_a_structurally_invalid_declaration_skips_the_row_with_a_note(self, layered):
        layered("shipped", cfg(routing=[{"shape": [], "models": ["sonnet", "sonnet"]}]))
        config, _ = og.resolve_config(layered.project_root)
        routes, notes = og.resolve_routing_models(config, {}, {})
        assert routes == []
        assert any("routing row 1 skipped: models:" in note for note in notes)


class TestStaleOverrideWarning:
    """A schema-1 override merges cleanly and then contributes nothing.

    Silence is the worst outcome there: the user's policy is not in force and
    nothing says so. The layering half was preserved precisely for these users.
    """

    def test_a_schema_1_key_warns_in_the_rendered_output(self, monkeypatch, tmp_path):
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        config, provenance = og.resolve_config(tmp_path / "no-project")
        assert "Stale override" not in og.render(config, provenance)

        config["tiers"] = [{"id": "cheapest", "model": "haiku"}]
        config["ladders"] = [{"id": "old"}]
        config["rungs"] = [{"id": "old-rung"}]
        config["backend"] = {"id": "old-backend"}
        text = og.render(config, provenance)
        assert "Stale override" in text
        for key in ("tiers", "ladders", "rungs", "backend"):
            assert f"`{key}`" in text
        assert "configuration.md" in text

    def test_every_legacy_key_is_detected(self):
        for key in og.LEGACY_SCHEMA_1_KEYS:
            assert og.legacy_schema_keys({key: "x"}) == [key]

    def test_a_clean_schema_3_config_reports_no_stale_keys(self):
        assert og.legacy_schema_keys(shipped()) == []

    def test_retired_capacity_override_warns_and_has_no_effect(self, monkeypatch, tmp_path):
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        config, provenance = og.resolve_config(tmp_path / "no-project")
        config["capacity"]["tier_overrides"] = {"top": "unavailable"}
        config["capacity"].update({
            "source": "command", "snapshot_path": "old.json",
            "max_age_minutes": 30, "command": ["old-probe"],
        })
        text = og.render(config, provenance)
        assert "`capacity.tier_overrides`" in text
        for key in ("snapshot_path", "max_age_minutes", "command"):
            assert f"`capacity.{key}`" in text
        assert "`capacity.source=command`" in text
        assert "does not affect routing or capacity" in text


class TestSelectionRendersForAnOverrideSuppliedBackend:
    """`selection` is live machinery no SHIPPED record reaches any more.

    The two request-only backends that carried it were deleted, but the
    renderer still emits it and SKILL.md still instructs an agent on how to
    obey it ("a backend whose block opens with a `**Selection.**` line is not a
    routing target"). A user or project override can still supply one, so the
    path is reachable and must stay pinned -- otherwise the feature can be
    deleted with every test still green while the shipped SKILL.md keeps
    promising it.
    """

    def test_a_backend_carrying_selection_renders_the_line(self):
        backend = {
            "id": "example-request-only",
            "label": "Example request-only backend",
            "selection": "ON EXPLICIT USER REQUEST ONLY.",
        }
        out: list = []
        og.render_backends(
            {"backends": [backend]},
            [(backend, True, "detected")],
            out,
            command_text_provider=lambda _b: None,
        )
        text = "\n".join(out)
        assert "**Selection.**" in text
        assert "ON EXPLICIT USER REQUEST ONLY." in text


def test_codex_backend_renders_auto_compact_policy():
    backend = {"id": "codex", "auto_compact": {"token_limit": 150000, "scope": "body_after_prefix"}}
    out: list = []
    og.render_backends(
        {"backends": [backend]},
        [(backend, True, "detected")],
        out,
        command_text_provider=lambda _b: None,
    )
    assert "- auto-compact: 150000 tokens, scope body_after_prefix" in "\n".join(out)

    backend["auto_compact"]["token_limit"] = None
    out.clear()
    og.render_backends(
        {"backends": [backend]},
        [(backend, True, "detected")],
        out,
        command_text_provider=lambda _b: None,
    )
    assert "- auto-compact: off" in "\n".join(out)


class TestRenderedCodexCommandKeepsItsSilentFailureFlags:
    """The rendered command must not quietly lose a flag whose absence is silent.

    references/codex-flag-catalog.md states the session scratchpad sits outside the
    writable root under `-s workspace-write`, so a unit told to write there
    exits 0 having written nothing. The prose beneath the rendered command
    promises "every element is there because a probe showed its absence fails
    silently" -- a rendered command missing --add-dir makes that promise false.
    """

    @pytest.fixture(autouse=True)
    def _shared_libs_on_path(self, monkeypatch):
        # The provider degrades to the config fallback when the shared libs are
        # absent, and a test that accepted the fallback would pass while the
        # adapter dropped the flag. Put the libs on the path so the ADAPTER
        # path is the one under test.
        repo = Path(__file__).resolve().parents[2]
        for lib in (repo / "packages" / "katsoft-llm-kit" / "src", repo / "plugins" / "bootstrap"):
            monkeypatch.syspath_prepend(str(lib))

    def test_the_adapter_rendered_command_grants_the_scratchpad(self):
        rendered = og.adapter_command_text_provider(
            {"id": "codex", "command": "codex exec ... -"},
            model_entries={
                "sol": {
                    "id": "sol",
                    "kind": "harness",
                    "harness": "codex",
                    "model": "gpt-5.6-sol",
                    "effort": "high",
                }
            },
            notes=[],
        )
        assert rendered is not None
        assert "--add-dir" in rendered, (
            "the rendered codex command dropped --add-dir; the scratchpad is "
            "outside the writable root, so a write there fails silently"
        )


class TestAnAdapterFailureIsDisclosedNotProbed:
    """A builder that rejects `add_dirs` falls back with its own error.

    llm-kit is the pinned katsoft-llm-kit package, so the renderer carries no
    version probe for the keyword: the TypeError a builder raises is the
    disclosed fallback reason. Codex is rendered through the offline command
    builder; another harness through its adapter.
    """

    @pytest.fixture(autouse=True)
    def _shared_libs_on_path(self, monkeypatch):
        repo = Path(__file__).resolve().parents[2]
        for lib in (repo / "packages" / "katsoft-llm-kit" / "src", repo / "plugins" / "bootstrap"):
            monkeypatch.syspath_prepend(str(lib))

    def test_the_fallback_note_carries_the_builders_error(self, monkeypatch):
        import llm_kit.adapters.codex_command as codex_command

        def pre_add_dirs_builder(*, root, model=None, effort=None, output_file=None, argv_prefix=None):
            return ["codex", "exec", "-C", str(root), "-o", str(output_file), "-"]

        monkeypatch.setattr(codex_command, "build_codex_exec_argv", pre_add_dirs_builder)
        notes: list = []
        rendered = og.adapter_command_text_provider(
            {"id": "codex", "command": "codex exec ... -"},
            model_entries={
                "sol": {
                    "id": "sol",
                    "kind": "harness",
                    "harness": "codex",
                    "model": "gpt-5.6-sol",
                    "effort": "high",
                }
            },
            notes=notes,
        )
        assert rendered == "codex exec ... -"
        assert len(notes) == 1
        assert "TypeError" in notes[0]
        assert "add_dirs" in notes[0]
        assert "claude plugin update" not in notes[0]


class TestAFamilyEntryRendersOffline:
    """A Codex entry that names a model family has `model` None.

    Resolving a family needs the Codex catalogue, which is dispatch's job;
    rendering the policy must neither read it nor refuse the entry. Revert
    that turns the normalization test RED: restore the `no model` skip.
    """

    @pytest.fixture(autouse=True)
    def _shared_libs_on_path(self, monkeypatch):
        repo = Path(__file__).resolve().parents[2]
        for lib in (repo / "packages" / "katsoft-llm-kit" / "src", repo / "plugins" / "bootstrap"):
            monkeypatch.syspath_prepend(str(lib))

    @staticmethod
    def _forbid_process_launch(monkeypatch):
        """Any subprocess a render started would be a catalogue read (`codex debug models`)."""
        import subprocess

        def refuse(*args, **kwargs):
            raise AssertionError(f"rendering started a process: {args!r}")

        monkeypatch.setattr(subprocess, "run", refuse)
        monkeypatch.setattr(subprocess, "Popen", refuse)
        try:
            from llm_kit.adapters import codex_catalog
        except ImportError:  # a library that predates the catalogue reader has none to refuse
            return
        monkeypatch.setattr(codex_catalog, "read_codex_catalog", refuse)

    def test_a_family_entry_is_kept_with_its_family_and_no_model(self, monkeypatch):
        family_entry = SimpleNamespace(
            id="sol", kind="harness", harness="codex", model=None, model_family="sol", effort="high"
        )
        discovery = SimpleNamespace(entries={"sol": family_entry}, notes=[])
        normalized, notes = _normalize_with(monkeypatch, discovery)
        assert notes == []
        assert normalized["sol"]["model"] is None
        assert normalized["sol"]["model_family"] == "sol"
        assert normalized["sol"]["effort"] == "high"

    def test_an_entry_naming_neither_a_model_nor_a_family_is_still_skipped(self, monkeypatch):
        bare = SimpleNamespace(id="x", kind="harness", harness="codex", model=None, model_family=None)
        normalized, notes = _normalize_with(monkeypatch, SimpleNamespace(entries={"x": bare}, notes=[]))
        assert "x" not in normalized
        assert any("`x` skipped: no model" in note for note in notes)

    def test_the_rendered_command_for_a_family_entry_has_no_model_flag(self, monkeypatch):
        self._forbid_process_launch(monkeypatch)
        rendered = og.adapter_command_text_provider(
            {"id": "codex", "command": "codex exec ... -"},
            model_entries={
                "sol": {
                    "id": "sol", "kind": "harness", "harness": "codex",
                    "model": None, "model_family": "sol", "effort": "high",
                }
            },
            notes=(notes := []),
        )
        assert notes == [], f"the family entry fell back: {notes}"
        argv = shlex.split(rendered)
        assert argv[:2] == ["codex", "exec"]
        assert "-m" not in argv, "no model id is known without the catalogue"
        assert "model_reasoning_effort=high" in argv
        assert "--add-dir" in argv, "the scratchpad grant survives (silent failure without it)"

    def test_an_exact_model_entry_still_renders_its_id(self, monkeypatch):
        self._forbid_process_launch(monkeypatch)
        rendered = og.adapter_command_text_provider(
            {"id": "codex", "command": "codex exec ... -"},
            model_entries={
                "pinned": {
                    "id": "pinned", "kind": "harness", "harness": "codex",
                    "model": "gpt-5.6-sol", "effort": "high",
                }
            },
            notes=[],
        )
        argv = shlex.split(rendered)
        assert argv[argv.index("-m") + 1] == "gpt-5.6-sol"

    def test_a_whole_render_with_a_family_entry_reads_no_catalogue(self, monkeypatch, tmp_path):
        self._forbid_process_launch(monkeypatch)
        entries = {
            "sol": {
                "id": "sol", "kind": "harness", "harness": "codex",
                "model": None, "model_family": "sol", "effort": "high",
            }
        }
        monkeypatch.setattr(og, "user_config_path", lambda: tmp_path / "none.yaml")
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: (entries, []))
        monkeypatch.setattr(
            og,
            "detect_backend",
            lambda backend: (False, "stubbed absent") if backend.get("id") == "opencode" else (True, "stubbed"),
        )
        config, provenance = og.resolve_config(tmp_path / "no-project")
        rendered = og.render(config, provenance)
        assert "Degraded render" not in rendered
        assert "model family `sol` (resolved at dispatch)" in rendered
        assert "-m " not in _codex_command(rendered)


def _normalize_with(monkeypatch, discovery):
    """`discover_model_definitions` over a fake llm_kit discovery result."""
    module = ModuleType("llm_kit.registry.models")
    module.discover_model_entries = lambda project_root=None: discovery
    monkeypatch.setitem(sys.modules, "llm_kit.registry.models", module)
    return og.discover_model_definitions(Path("."))


class TestCodexDispatchDocMatchesTheShippedCommand:
    """The asset_dependencies invariant binds `command:` to the ARGV line only.

    codex-flag-catalog.md's worked example additionally carries a stdin redirect
    and a `> log 2>&1` stream redirect that an argv list cannot express, so
    the invariant can never claim the command matches the WHOLE worked
    example -- only opencode-dispatch.md's split shape (an argv-only line,
    then "complete it at launch with" the redirects) makes it true.
    """

    _REF_PATH = (
        Path(__file__).resolve().parents[2]
        / "plugins" / "awesome-kit" / "skills" / "orchestrate"
        / "references" / "codex-dispatch.md"
    )

    def test_argv_only_line_matches_the_shipped_backend_command(self):
        backends = {b["id"]: b for b in shipped()["backends"]}
        shipped_command = " ".join(backends["codex"]["command"].split())

        text = self._REF_PATH.read_text(encoding="utf-8")
        match = re.search(
            r"backend record's one-line command is:\n\n(.+?)\n\n",
            text,
            re.DOTALL,
        )
        assert match, "codex-dispatch.md must carry an argv-only worked-example line"
        doc_command = " ".join(match.group(1).replace("\\", " ").split())
        assert doc_command == shipped_command

    def test_doc_names_its_command_source(self):
        text = self._REF_PATH.read_text(encoding="utf-8")
        assert "Command source: `llm_kit.adapters.codex_command.build_codex_exec_argv`" in text


# --------------------------------------------------------------------------
# User-layer location
# --------------------------------------------------------------------------


class TestUserConfigLocation:
    """Portable user and machine-local configuration have separate layers.

    ``~/.claude/config/`` is the conventional home for portable user
    configuration; a plugin's data directory is chartered for machine-global
    values that stay out of version control.
    """

    def test_conventional_path_is_the_tracked_config_dir(self, monkeypatch, tmp_path):
        monkeypatch.setattr(og.Path, "home", staticmethod(lambda: tmp_path))
        assert og.user_config_dir_path() == tmp_path / ".claude" / "config" / og.CONFIG_NAME

    def test_machine_path_is_the_plugin_data_dir(self, monkeypatch, tmp_path):
        monkeypatch.setattr(og.Path, "home", staticmethod(lambda: tmp_path))
        expected = (
            tmp_path / ".claude" / "plugins" / "data"
            / og.MARKETPLACE / og.PLUGIN / og.CONFIG_NAME
        )
        assert og.machine_config_path() == expected
        assert og.legacy_user_config_path() == expected

    def test_prefers_conventional_when_present(self, monkeypatch, tmp_path):
        monkeypatch.setattr(og.Path, "home", staticmethod(lambda: tmp_path))
        conventional = og.user_config_dir_path()
        conventional.parent.mkdir(parents=True)
        conventional.write_text("resolution: from-config-dir\n", encoding="utf-8")
        assert og.user_config_path() == conventional

    def test_portable_user_layer_overrides_machine_layer(self, monkeypatch, tmp_path):
        monkeypatch.setattr(og.Path, "home", staticmethod(lambda: tmp_path))
        conventional = og.user_config_dir_path()
        conventional.parent.mkdir(parents=True)
        conventional.write_text("resolution: from-config-dir\n", encoding="utf-8")
        machine = og.machine_config_path()
        machine.parent.mkdir(parents=True)
        machine.write_text("resolution: from-data-dir\n", encoding="utf-8")

        project_root = tmp_path / "project"
        (project_root / ".claude").mkdir(parents=True)
        assert og.user_config_path() == conventional
        config, provenance = og.resolve_config(project_root)
        assert config["resolution"] == "from-config-dir"
        assert [layer for layer, _path, status in provenance if og.status_is_applied(status)] == [
            "shipped", "machine", "user"
        ]

    def test_defaults_to_conventional_when_neither_exists(self, monkeypatch, tmp_path):
        """An absent portable layer reports its own path."""
        monkeypatch.setattr(og.Path, "home", staticmethod(lambda: tmp_path))
        assert og.user_config_path() == og.user_config_dir_path()

    def test_machine_use_is_flagged_in_provenance(self, monkeypatch, tmp_path, capsys):
        """--explain identifies the machine-local layer and portable alternative."""
        monkeypatch.setattr(og.Path, "home", staticmethod(lambda: tmp_path))
        monkeypatch.setattr(og, "DEFAULTS_PATH", tmp_path / "absent-shipped.yaml")
        machine = og.machine_config_path()
        machine.parent.mkdir(parents=True)
        machine.write_text("resolution: from-data-dir\n", encoding="utf-8")

        project_root = tmp_path / "project"
        (project_root / ".claude").mkdir(parents=True)
        _config, provenance = og.resolve_config(project_root)

        machine_entries = [row for row in provenance if row[0] == "machine"]
        assert len(machine_entries) == 1
        _layer, path, status = machine_entries[0]
        assert path == machine
        assert "machine-local" in status
        assert "NOTE: decision-half keys found" in status
        assert "keep portable policy in" in status
        assert str(og.user_config_dir_path()) in status

        assert og.main(["--explain", "--project-root", str(project_root)]) == 0
        explained = capsys.readouterr().out
        assert "NOTE: decision-half keys found" in explained
        assert str(og.user_config_dir_path()) in explained

    def test_machine_only_data_does_not_trigger_portable_policy_note(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.setattr(og.Path, "home", staticmethod(lambda: tmp_path))
        monkeypatch.setattr(og, "DEFAULTS_PATH", tmp_path / "absent-shipped.yaml")
        machine = og.machine_config_path()
        machine.parent.mkdir(parents=True)
        machine.write_text("capacity:\n  source: none\n", encoding="utf-8")

        project_root = tmp_path / "project"
        (project_root / ".claude").mkdir(parents=True)
        _config, provenance = og.resolve_config(project_root)

        machine_entries = [row for row in provenance if row[0] == "machine"]
        assert machine_entries[0][2] == "applied (machine-local)"


class TestAppliedStatusDecoration:
    """A decorated 'applied' status still counts as applied.

    Two provenance statuses carry a suffix -- the project layer's
    stripped-executable-fields note and the machine layer's provenance note.
    An exact match on "applied" reported those layers as NOT applied, so a
    user's in-force policy vanished from the rendered "Layers applied" line.
    """

    def test_bare_applied_counts(self):
        assert og.status_is_applied("applied")

    def test_absent_and_empty_do_not_count(self):
        assert not og.status_is_applied("absent")
        assert not og.status_is_applied("empty")

    def test_machine_provenance_decoration_counts(self):
        assert og.status_is_applied("applied (machine-local; keep portable policy in /x/y.yaml)")

    def test_executable_stripped_decoration_counts(self):
        assert og.status_is_applied("applied (1 executable field(s) ignored: command)")

    def test_machine_layer_is_listed_as_applied(self, monkeypatch, tmp_path, capsys):
        """End to end: the machine-local layer appears in 'Layers applied'."""
        monkeypatch.setattr(og.Path, "home", staticmethod(lambda: tmp_path))
        machine = og.machine_config_path()
        machine.parent.mkdir(parents=True)
        machine.write_text("resolution: from-data-dir\n", encoding="utf-8")

        project_root = tmp_path / "project"
        (project_root / ".claude").mkdir(parents=True)
        _config, provenance = og.resolve_config(project_root)

        applied = [layer for layer, _p, status in provenance if og.status_is_applied(status)]
        assert "machine" in applied


# --- model declarations: describe()'s filtered render ----------------------
#
# Routing rows are model declarations (plugins/bootstrap/skills/plugin-dev/
# references/model-declaration.md). Each row's menu is llm-kit's
# describe(caller="session") result, passed through: hidden entries
# (unresolved, unroutable here) are skipped SILENTLY, out-of-quota and
# unreachable entries stay visible, the rest is pace-ordered, and the rule
# text is describe's own. Only the floor may name a hidden id.


_CODEX_RECORD = {
    "id": "codex",
    "name": "Codex CLI",
    "detect": {"always": True},
    "command": "codex exec -m <MODEL> -",
}
_AGENT_RECORD = {"id": "agent", "name": "Agent", "detect": {"always": True}}


def _seven_day():
    return SimpleNamespace(pool="seven_day", display_name=None)


def _entries(**extra):
    base = {
        "sol": {"id": "sol", "harness": "codex", "model": "gpt-5.6-sol", "effort": "high"},
        "luna": {"id": "luna", "harness": "codex", "model": "gpt-5.6-luna"},
        "dawn": {"id": "dawn", "harness": "nova", "model": "some/model"},
        "or-mini": {
            "id": "or-mini",
            "kind": "transport",
            "harness": None,
            "model": "openai/gpt-mini",
            "base_url": "https://example.invalid/v1",
        },
    }
    base.update(extra)
    return base


def _routing_block(text):
    block = re.split(r"^## \d+\. Routing\n", text, maxsplit=1, flags=re.M)[1]
    return block.split("\n## ", 1)[0]


def _row_lines(text, row):
    """The lines of rendered row `row` (1-based), heading line included."""
    block = _routing_block(text)
    lines = block.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"{row}. If "))
    out = [lines[start]]
    for line in lines[start + 1:]:
        if not line.startswith(" "):
            break
        out.append(line)
    return out


def _row_lines_matching(text, needle):
    """The lines of the first rendered row whose heading contains `needle`."""
    block = _routing_block(text)
    lines = block.splitlines()
    start = next(
        i for i, line in enumerate(lines) if re.match(r"^\d+\. If ", line) and needle in line
    )
    out = [lines[start]]
    for line in lines[start + 1:]:
        if not line.startswith(" "):
            break
        out.append(line)
    return out


def _menu_ids(text, row):
    """Entry ids listed in a row's menu, in rendered order."""
    ids = []
    for line in _row_lines(text, row)[1:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("- "):
            continue
        ids.append(stripped.split()[0])
    return ids


def _entry_line(text, row, entry_id):
    return next(
        line for line in _row_lines(text, row)[1:] if line.strip().split()[0] == entry_id
    )


@pytest.fixture
def declared(layered, monkeypatch):
    """Render a routing config through the working describe().

    The entries are injected, reachability is seeded from the (stubbed)
    backend detection, and quota reads are off unless a test enables them --
    so no test here reads the developer's registry, balance, or PATH.
    """
    _install_repo_harness_library(monkeypatch)

    def render(routing, *, entries=None, self_ref=None, backends=None, absent=(), **extra):
        layered(
            "shipped",
            cfg(
                routing=routing,
                backends=backends or [_AGENT_RECORD, _CODEX_RECORD],
                **extra,
            ),
        )
        found = _entries() if entries is None else entries
        monkeypatch.setattr(og, "discover_model_definitions", lambda _root: (found, []))
        monkeypatch.setattr(
            og,
            "detect_backend",
            lambda backend: (
                (False, f"`{backend.get('id')}` not found on PATH")
                if backend.get("id") in absent
                else (True, "stubbed")
            ),
        )
        config, provenance = og.resolve_config(layered.project_root)
        return og.render(config, provenance, self_ref=self_ref)

    return render


@pytest.fixture
def quota(monkeypatch):
    """Enable the quota reads conftest turns off, with verdicts the test supplies.

    `set(entry_id, pinned=..., fresh=...)` takes Budget-shaped status strings
    and fractions; every other id reads as no-data.
    """
    monkeypatch.delenv("ORCHESTRATE_QUOTA_ROUTING", raising=False)
    import llm_kit.dispatch.declaration as declaration
    from llm_kit.dispatch.usage_budget import Budget

    pinned: dict = {}
    fresh: dict = {}

    def pinned_evaluate(entry_id, spec, harness):
        status, resets_at = pinned.get(entry_id, ("available", None))
        return Budget(status=status, pool="seven_day", detail="stubbed", resets_at=resets_at)

    def fresh_reading(entry_id, spec, harness):
        remaining, window = fresh.get(entry_id, (None, None))
        return Budget(
            status="available", pool="seven_day", detail="stubbed",
            remaining=remaining, window_remaining=window,
        )

    monkeypatch.setattr(declaration, "pinned_evaluate", pinned_evaluate)
    monkeypatch.setattr(declaration, "_fresh_reading", fresh_reading)

    def set_verdict(entry_id, *, status="available", resets_at=None, remaining=None, window=None):
        pinned[entry_id] = (status, resets_at)
        fresh[entry_id] = (remaining, window)

    return set_verdict


def _has_word(text, word):
    return re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", text) is not None


class TestDeclarationRender:

    def test_out_of_quota_entry_stays_visible_with_its_reset_time(self, declared, quota):
        resets_at = 1_790_000_000
        entries = _entries(sol={
            "id": "sol", "harness": "codex", "model": "gpt-5.6-sol",
            "conserve_usage": _seven_day(),
        })
        quota("sol", status="out-of-quota", resets_at=resets_at)
        text = declared([{"shape": ["novel"], "models": ["sol", "fable"]}], entries=entries)
        assert _menu_ids(text, 1) == ["sol", "fable"]
        when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(resets_at))
        assert f"out of quota until {when}" in _entry_line(text, 1, "sol")
        assert "[default]" not in _entry_line(text, 1, "sol")
        assert "[default]" in _entry_line(text, 1, "fable")
        for retired in ("dropped", "moved back", "every model is out of quota"):
            assert retired not in text

    def test_rendered_subset_is_pace_ordered(self, declared, quota):
        entries = _entries(
            opus={"id": "opus", "harness": "claude", "model": "claude-opus",
                  "conserve_usage": _seven_day()},
            astra={"id": "astra", "harness": "codex", "model": "gpt-5.6-astra",
                   "conserve_usage": SimpleNamespace(pool="primary", display_name=None)},
        )
        quota("opus", remaining=0.38, window=0.5)
        quota("astra", remaining=0.6, window=0.5)
        text = declared(
            [{"shape": ["novel"], "models": ["ghost", "opus", "astra", "sonnet"]}],
            entries=entries,
        )
        assert _menu_ids(text, 1) == ["astra", "opus", "sonnet"]
        assert "[default]" in _entry_line(text, 1, "astra")
        assert "pace 120%" in _entry_line(text, 1, "astra")
        assert "pace 76%" in _entry_line(text, 1, "opus")

    def test_rule_text_is_describes_own_and_rendered_once(self, declared):
        import llm_kit.dispatch.declaration as declaration

        text = declared([
            {"shape": ["novel"], "models": ["fable", "sol"]},
            {"shape": [], "models": ["sonnet", "luna"]},
        ])
        block = _routing_block(text)
        assert block.count(declaration.RULE_CHOICE_SESSION) == 1
        assert block.count(declaration.RULE_TRIGGER_SESSION) == 1
        # The rule follows every row, so it is read after the menu it governs.
        assert block.index(declaration.RULE_CHOICE_SESSION) > block.index("2. If ")
        for retired in ("try **", ", then **", "continue to the next model",
                        "names the model immediately before the fallback"):
            assert retired not in text

    def test_author_is_marked_and_the_independence_rule_renders(self, declared):
        import llm_kit.dispatch.declaration as declaration

        text = declared([{"shape": ["novel"], "models": ["fable", "sol"]}], self_ref="fable")
        assert "[author]" in _entry_line(text, 1, "fable")
        assert declaration.RULE_INDEPENDENCE in _routing_block(text)

    def test_unreachable_entry_stays_visible_and_is_not_the_default(self, declared):
        text = declared([{"shape": ["novel"], "models": ["sol", "fable"]}], absent=("codex",))
        assert _menu_ids(text, 1) == ["sol", "fable"]
        assert "unreachable" in _entry_line(text, 1, "sol")
        assert "[default]" in _entry_line(text, 1, "fable")

    def test_floor_itemises_every_declared_entry(self, declared):
        text = declared(
            [
                {"shape": ["novel"], "models": ["ghost", "sol"]},
                {"shape": [], "models": ["sonnet"]},
            ],
            absent=("codex",),
        )
        row = "\n".join(_row_lines(text, 1))
        assert "no usable routing target" in row
        assert "ghost: unresolved" in row
        assert "sol: unreachable" in row
        # The floor is the only surface that may name the hidden id.
        outside = text.replace(row, "")
        assert not _has_word(outside, "ghost")
        # A floor row is not deleted: the unit must not fall through to a row
        # chosen for a different shape.
        assert _menu_ids(text, 2) == ["sonnet"]

    def test_agent_prefix_is_an_ordinary_unresolved_id(self, declared, layered, capsys):
        """`agent:<id>` is no longer accepted or rewritten (step 12 of the
        declaration-format migration). It is now indistinguishable from any
        other unresolved id: silently dropped from the rendered menu, no
        note on `--explain`."""
        text = declared([{"shape": ["novel"], "models": ["agent:fable", "sol"]}])
        assert _menu_ids(text, 1) == ["sol"]
        assert "agent:" not in text
        assert og.main(["--explain", "--project-root", str(layered.project_root)]) == 0
        out = capsys.readouterr().out
        routing_lines = "\n".join(
            line for line in out.splitlines() if line.startswith("routing")
        )
        assert "agent:fable" not in routing_lines
        assert "fable" not in routing_lines
        assert "is read as" not in out

    def test_quota_opt_out_makes_no_reads(self, declared, monkeypatch):
        import llm_kit.dispatch.declaration as declaration

        def forbidden(*_args, **_kwargs):
            raise AssertionError("ORCHESTRATE_QUOTA_ROUTING=0 must not read quota")

        monkeypatch.setenv("ORCHESTRATE_QUOTA_ROUTING", "0")
        monkeypatch.setattr(declaration, "pinned_evaluate", forbidden)
        monkeypatch.setattr(declaration, "_fresh_reading", forbidden)
        entries = _entries(sol={
            "id": "sol", "harness": "codex", "model": "gpt-5.6-sol",
            "conserve_usage": _seven_day(),
        })
        text = declared([{"shape": ["novel"], "models": ["sol", "fable"]}], entries=entries)
        assert _menu_ids(text, 1) == ["sol", "fable"]
        assert not re.search(r"pace \d", _entry_line(text, 1, "sol"))

    def test_requires_model_follows_usable_entries(self, declared):
        announce = {
            "title": "Announce",
            "form": "delegating <what> to <target>",
            "examples": [
                {"id": "ex-sol", "requires_model": "sol",
                 "text": "delegating x to codex/sol (novel)"},
                {"id": "ex-fable", "requires_model": "fable",
                 "text": "delegating y to fable (novel)"},
            ],
        }
        routing = [{"shape": ["novel"], "models": ["fable", "sol"]}]
        present = declared(routing, announce=announce)
        assert "delegating x to codex/sol" in present
        unreachable = declared(routing, announce=announce, absent=("codex",))
        assert "delegating x to codex/sol" not in unreachable
        assert "delegating y to fable" in unreachable

    def test_the_two_band_quota_reorder_is_retired(self):
        source = Path(og.__file__).read_text(encoding="utf-8")
        assert not hasattr(og, "load_quota_ranker")
        assert "rank_candidates" not in source
        assert "moved back" not in source


class TestOrchestrateConsentScope:
    """The library's rendered consent lines and structured cost data survive."""

    def test_a_disallowed_entry_uses_the_library_switched_off_line(
        self, declared, harness_auth
    ):
        harness_auth("codex", "metered")  # codex on API-key billing: class metered
        text = declared([{"shape": ["novel"], "models": ["sol", "fable"]}])
        assert "Switched off: sol (metered)" in _routing_block(text)
        assert "[default]" in _entry_line(text, 1, "fable")

    def test_a_scope_restriction_names_the_scoped_command(self, declared, consent_file):
        consent_file({"scopes": {"orchestrate": {"subscription": False}}})
        text = declared([
            {"shape": ["novel"], "models": ["fable", "sol"]},
            {"shape": [], "models": ["sonnet"]},
        ])
        # Every entry is subscription, so row 1 reaches the floor, which
        # itemises each with the scoped command.
        row = "\n".join(_row_lines(text, 1))
        assert "no usable routing target" in row
        for entry_id in ("fable", "sol"):
            assert f"{entry_id}: switched-off" in row
        assert row.count("`llm-kit consent set --scope orchestrate --subscription on`") == 2

    def test_a_disallowed_entry_is_never_a_usable_model(self, declared, harness_auth):
        harness_auth("codex", "metered")
        announce = {
            "title": "Announce",
            "form": "delegating <what> to <target>",
            "examples": [
                {"id": "ex-sol", "requires_model": "sol",
                 "text": "delegating x to codex/sol (novel)"},
            ],
        }
        text = declared(
            [{"shape": ["novel"], "models": ["sol", "fable"]}], announce=announce
        )
        assert "delegating x to codex/sol" not in text

    def test_the_floor_names_the_command_when_every_entry_is_disallowed(
        self, declared, harness_auth
    ):
        harness_auth("codex", "metered")
        text = declared([
            {"shape": ["novel"], "models": ["sol", "luna"]},
            {"shape": [], "models": ["sonnet"]},
        ])
        row = "\n".join(_row_lines(text, 1))
        assert "no usable routing target" in row
        assert "sol: switched-off" in row
        assert "`llm-kit consent set --scope orchestrate --metered on`" in row
        assert _menu_ids(text, 2) == ["sonnet"]

    def test_the_routing_section_states_the_policy_in_force(self, declared):
        block = _routing_block(declared([{"shape": ["novel"], "models": ["fable"]}]))
        assert "Cost consent (llm-kit scope `orchestrate`)" in block
        assert "allowed local, subscription" in block
        assert "not allowed metered" in block

    def test_synthesized_claude_entries_are_rendered_from_describe(self, declared):
        # fable/opus/sonnet/haiku are not in the stubbed registry: the renderer
        # synthesizes them as Claude harness entries driven by the Agent tool.
        text = declared([{"shape": ["novel"], "models": ["fable", "opus", "sonnet", "haiku"]}])
        for entry_id in ("fable", "opus", "sonnet", "haiku"):
            assert "claude/agent" in _entry_line(text, 1, entry_id), entry_id

    def test_a_failing_claude_probe_never_blocks_native_entries(
        self, declared, monkeypatch
    ):
        """Native Agent-tool entries run inside this session: no CLI probe, so a
        probe that cannot answer cannot turn them off."""
        probed = []

        def failing_probe(_api, harnesses, _cwd):
            probed.extend(harnesses)
            return {
                name: SimpleNamespace(state="unknown", reason="probe could not run")
                for name in harnesses
            }

        monkeypatch.setattr(og, "probe_session_auth", failing_probe)
        text = declared([{"shape": ["novel"], "models": ["fable", "sol"]}])
        line = _entry_line(text, 1, "fable")
        assert "UNUSABLE" not in line
        assert "[default]" in line
        assert "claude" not in probed  # never probed; codex still is
        assert "Switched off: sol (metered)" in _routing_block(text)

    def test_a_billing_diverting_key_classifies_the_agent_tool_entries_metered(
        self, declared, session_env
    ):
        session_env["ANTHROPIC_API_KEY"] = "sk-test-not-a-secret"
        text = declared([{"shape": ["novel"], "models": ["fable", "sonnet"]}])
        row = "\n".join(_row_lines(text, 1))
        assert "no usable routing target" in row
        assert "fable: switched-off (metered not allowed" in row
        assert "ANTHROPIC_API_KEY is set in the session environment" in row
        assert "sk-test-not-a-secret" not in text

    @pytest.mark.parametrize("url", ["https://api.anthropic.com", "https://api.anthropic.com/"])
    def test_the_first_party_base_url_keeps_the_agent_tool_entries_subscription(
        self, declared, session_env, url
    ):
        """ANTHROPIC_BASE_URL at the first-party endpoint routes nowhere else."""
        session_env["ANTHROPIC_BASE_URL"] = url
        text = declared([{"shape": ["novel"], "models": ["fable"]}])
        line = _entry_line(text, 1, "fable")
        assert "UNUSABLE" not in line and "switched-off" not in text

    def test_a_proxy_base_url_classifies_the_agent_tool_entries_metered(
        self, declared, session_env
    ):
        session_env["ANTHROPIC_BASE_URL"] = "https://proxy.invalid"
        text = declared([{"shape": ["novel"], "models": ["fable"]}])
        assert "fable: switched-off (metered not allowed" in text
        assert "ANTHROPIC_BASE_URL is set" in text

    def test_every_billing_diverting_variable_of_the_library_counts(
        self, declared, session_env
    ):
        """The list is the library's own, not a copy: any variable it names flips the class."""
        import llm_kit.registry.cost as cost

        for name in cost.BILLING_DIVERTING_VARS:
            session_env.clear()
            session_env[name] = "x"
            text = declared([{"shape": ["novel"], "models": ["fable"]}])
            assert f"fable: switched-off (metered not allowed" in text, name
            assert f"{name} is set" in text, name

    def test_registry_classification_fields_survive_the_renderer(
        self, layered, monkeypatch
    ):
        """The class is derived from billing, owner and endpoint metadata the
        renderer never displays; rebuilding the entry from a field whitelist
        would turn this local endpoint's harness into a metered one."""
        _install_repo_harness_library(monkeypatch)
        from llm_kit.registry.model_endpoints import EndpointEntry

        transport = EndpointEntry(
            id="lab-box", base_url="http://127.0.0.1:1/v1", model="m", kind="transport",
            billing_mode="unmetered", billing_owner="self",
        )
        harness = EndpointEntry(
            id="dawn", base_url=None, model="some/model", kind="harness",
            harness="opencode", endpoint="lab-box",
        )
        entries = {
            "lab-box": {"id": "lab-box", "kind": "transport", "model": "m", "entry": transport},
            "dawn": {
                "id": "dawn", "kind": "harness", "harness": "opencode",
                "model": "some/model", "entry": harness,
            },
        }
        layered("shipped", cfg(
            routing=[{"shape": ["novel"], "models": ["dawn"]}],
            backends=[
                {"id": "agent", "detect": {"always": True}},
                {"id": "opencode", "detect": {"always": True},
                 "dispatch": "opencode run --brief <file>"},
            ],
        ))
        config, _ = og.resolve_config(layered.project_root)
        api, _ = og.load_declaration_api()
        routes, _ = og.resolve_routing_models(
            config, entries, {"opencode": (True, "stubbed")}, api=api
        )
        (model,) = routes[0]["models"]
        assert model["usable"] and model["cost_class"] == "local"
        assert "cost:" not in model["line"]

    def test_an_unreadable_consent_file_fails_loudly_not_open(
        self, declared, consent_file
    ):
        consent_file.path.parent.mkdir(parents=True, exist_ok=True)
        consent_file.path.write_text("{not json", encoding="utf-8")
        text = declared([{"shape": ["novel"], "models": ["fable"]}])
        degraded = text.split("**Degraded render.**", 1)[1]
        assert "consent scope `orchestrate` could not be read" in degraded
        assert "## 2. Routing" not in text  # no menu rendered without the policy

    def test_explain_marks_a_switched_off_target(
        self, declared, layered, harness_auth, capsys
    ):
        harness_auth("codex", "metered")
        declared([{"shape": ["novel"], "models": ["sol", "fable"]}])
        assert og.main(["--explain", "--project-root", str(layered.project_root)]) == 0
        out = capsys.readouterr().out
        assert "routing  row       1: novel -> fable, codex/sol [switched off]" in out


class TestDeclarationRenderDegrades:
    def test_without_the_library_rows_list_claude_models_only(self, layered, monkeypatch):
        monkeypatch.setitem(sys.modules, "llm_kit", None)
        layered("shipped", cfg(
            routing=[
                {"shape": ["novel"], "models": ["sol", "fable", "sonnet"]},
                {"shape": [], "models": ["luna"]},
            ],
            backends=[_AGENT_RECORD, _CODEX_RECORD],
        ))
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert _menu_ids(text, 1) == ["fable", "sonnet"]
        assert "[default]" in _entry_line(text, 1, "fable")
        # A row with no Claude model reaches the floor rather than vanishing.
        assert "no usable routing target" in "\n".join(_row_lines(text, 2))
        degraded = text.split("**Degraded render.**", 1)[1]
        assert "llm_kit" in degraded
        assert "katsoft-llm-kit" in degraded
        assert not _has_word(degraded, "sol")
        # Consent is disclosed as not applied, on the menu and in the note.
        assert "consent scope `orchestrate` was NOT applied" in degraded
        assert "Cost consent (llm-kit scope `orchestrate`) was NOT applied" in _routing_block(text)

    def test_a_broken_library_is_diagnosed_apart_from_absence(self, layered, monkeypatch):
        # The katsoft-llm-kit pin guarantees the declaration API, so no version
        # probe remains: a present llm_kit without it is disclosed as a failed
        # import, apart from the absent library, and names no update command.
        layered("shipped", cfg(backends=[_AGENT_RECORD]))
        monkeypatch.setitem(sys.modules, "llm_kit", None)
        config, provenance = og.resolve_config(layered.project_root)
        absent = og.render(config, provenance).split("**Degraded render.**", 1)[1]

        _install_fake_llm_kit(monkeypatch)
        broken = og.render(config, provenance).split("**Degraded render.**", 1)[1]

        assert "katsoft-llm-kit" in absent
        assert "could not be imported" in broken
        assert "claude plugin update" not in broken
        assert absent != broken


@pytest.mark.parametrize("restriction", ["none", "selection", "disabled", "cost consent"])
def test_backend_selection_restriction_applies_to_routing_and_consult(
    declared, monkeypatch, harness_auth, restriction,
):
    condition = "Only use Codex when the user explicitly names it."
    backend = dict(_CODEX_RECORD)
    if restriction in {"selection", "disabled"}:
        backend["selection"] = condition
    if restriction == "disabled":
        backend["disabled"] = True
    if restriction == "cost consent":
        harness_auth("codex", "metered")
    result = SimpleNamespace(
        self=SimpleNamespace(endpoint="sonnet", band="strong"),
        seats=(
            SimpleNamespace(relation="UP", endpoint="sol", band="frontier", harness="codex"),
            SimpleNamespace(relation="BESIDE", endpoint="luna", band="strong", harness="codex"),
        ),
    )
    _install_fake_seats(monkeypatch, lambda _self_ref, *, project_root: result)
    text = declared(
        [{"shape": [], "models": ["sol", "sonnet"]}],
        self_ref="sonnet",
        backends=[_AGENT_RECORD, backend],
    )
    section = text.split("## Consult seats\n", 1)[1].split("## Dispatch backends\n", 1)[0]
    if restriction == "none":
        assert "[default]" in _entry_line(text, 1, "sol")
        assert "UP sol" in section
        assert "BESIDE luna" in section
    else:
        assert "[default]" in _entry_line(text, 1, "sonnet")
        assert "UP sol" not in section
        assert "BESIDE luna" not in section
    if restriction == "selection":
        assert condition in text
        assert "sol" not in _menu_ids(text, 1)
    if restriction == "disabled":
        assert condition not in text
        assert "sol" not in _menu_ids(text, 1)
    if restriction == "cost consent":
        assert "Switched off: sol (metered); do not consult it" in section
        assert "Switched off: luna (metered); do not consult it" in section


def test_out_of_quota_consult_seats_render_with_their_reset_time(layered, monkeypatch):
    resets_at = 1_790_000_000
    result = SimpleNamespace(
        self=SimpleNamespace(endpoint="opus", band="strong"),
        seats=(SimpleNamespace(relation="BESIDE", endpoint="sol", band="strong", harness="codex"),),
        unclassified=(),
        probe_unknown=(),
        out_of_quota=(
            SimpleNamespace(
                relation="UP", endpoint="fable", band="frontier", harness="claude",
                budget=SimpleNamespace(resets_at=resets_at),
            ),
        ),
    )
    _install_fake_seats(monkeypatch, lambda _self_ref, *, project_root: result)
    entries = _entries(fable={"harness": "claude", "model": "fable"})
    monkeypatch.setattr(og, "discover_model_definitions", lambda _root: (entries, []))
    layered("shipped", cfg())
    config, provenance = og.resolve_config(layered.project_root)
    text = og.render(config, provenance, self_ref="opus")
    section = text.split("## Consult seats\n", 1)[1].split("## Dispatch backends\n", 1)[0]
    when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(resets_at))
    assert f"UP fable (frontier, claude) out of quota until {when}" in section
    assert section.index("BESIDE sol") < section.index("UP fable")


def test_invoked_orchestration_delegates_a_single_small_unit():
    skill = (og.DEFAULTS_PATH.parent.parent / "SKILL.md").read_text(encoding="utf-8").lower()
    skill = re.sub(r"\s+", " ", skill)
    assert "directly or through" in skill
    assert "`$task`" in skill
    assert "one delegated unit" in skill
    assert "small or single-step tasks cheaper to do inline" not in skill


class TestOneOrchestrationContract:
    @staticmethod
    def skill():
        return (og.DEFAULTS_PATH.parent.parent / "SKILL.md").read_text(encoding="utf-8").lower()

    @staticmethod
    def shape(test_id):
        return next(
            test for test in shipped()["shape"]["tests"] if test["id"] == test_id
        )

    def test_planning_placement_has_both_conditions_and_premise_checkpoint(self):
        skill = self.skill()
        policy = self.shape("who-authors-the-specification")
        assert policy.get("render_scope") != "principles-only"
        text = policy["text"].lower()
        for source in (skill, text):
            assert "best suited" in source
            assert "verified" in source
            assert "both" in source
            assert "either" in source
        assert "bounded" in text and "substantial" in text
        assert "hypothesis:" in skill
        assert "back to the planner" in skill
        assert "fit to user intent" in skill

    def test_implementation_edges_and_join_do_not_license_lead_edits(self):
        skill = self.skill()
        razor = self.shape("parallel-development-razor")["text"].lower()
        fallback = self.shape("fan-out-collapse")["without_backend"]["codex"].lower()
        venue = self.shape("implementation-venue")["text"].lower()
        assert "one coherent delegated implementation unit" in razor
        assert "cross-cutting implementation" in razor
        assert "eligible backend" in fallback
        assert "capability gap" in fallback
        assert "one small or unsplittable unit" in venue
        assert "delegated revision" in skill
        assert "the lead changed it" not in skill
        assert "handle them inline" not in fallback

    def test_rendered_policy_exposes_planning_and_implementation_rules(
        self, layered, monkeypatch
    ):
        monkeypatch.setattr(og, "DEFAULTS_PATH", _shipped_path())
        monkeypatch.setattr(
            og, "detect_backend",
            lambda backend: (backend.get("id") == "agent", "stubbed"),
        )
        config, provenance = og.resolve_config(layered.project_root)
        rendered = og.render(config, provenance).lower()
        assert "if both the main model is best suited" in rendered
        assert "if either fails, delegate planning" in rendered
        assert "substantial investigation travels with the planning unit" in rendered
        assert "one coherent delegated implementation unit" in rendered
        assert "sequential delegated units on an eligible backend" in rendered
        assert "main-thread implementation" in rendered
        for rule in (
            "send a follow-up request to the existing agent with sendmessage",
            "interference",
            "availability",
            "location",
            "work in one checkout ships in commit order",
            "separately from, or before, work already waiting there",
            "mid-task and the request does not depend on that task",
            "queue it to the same agent with sendmessage, even if that is slower",
            "location: the work belongs in another repository or checkout",
            "two agents may share one checkout only when each owns separate files and the orchestrator records which agent writes where",
            "where a split needs a checkout, it comes from the user's own configuration",
        ):
            assert rule in rendered
        for old in (
            "no -- write it inline",
            "handle them inline",
            "rarely needs delegating at all",
            "author the draft and delegate plan review",
            "and keep its worktree",
            "another agent and another worktree",
            "each agent holds its own worktree",
            "two agents never share a worktree",
            "take a worktree from the pool and release it back",
            "context survives across worktrees",
        ):
            assert old not in rendered

    def test_optional_economics_and_lexicon_exclude_implementation(self):
        boundary = self.shape("do-not-delegate")["text"].lower()
        rationale = (
            og.DEFAULTS_PATH.parent.parent / "references" / "why-delegate.md"
        ).read_text(encoding="utf-8").lower()
        lexicon = (
            og.DEFAULTS_PATH.parent.parent / "references" / "lexicon.md"
        ).read_text(encoding="utf-8").lower()
        assert "optional coordination or read-only investigation" in boundary
        assert "both" in boundary and "cost more" in boundary
        assert "never permits main-thread implementation" in boundary
        assert "planning uses a separate test" in rationale
        assert "no eligible worker" in rationale
        assert "plan or decision under review" in lexicon
        assert "optional coordination and read-only work" in lexicon


def test_shipped_defaults_never_route_to_fable():
    """fable stays configurable, but no shipped row or example selects it."""
    data = shipped()
    assert all("fable" not in row["models"] for row in data["routing"])
    assert all(
        example.get("requires_model") != "fable"
        for example in data["announce"]["examples"]
    )


# --------------------------------------------------------------------------
# Per-entry effort: rendered on every model line, delivered by agent type
# --------------------------------------------------------------------------


_AGENTS_DIR = Path(og.__file__).resolve().parents[3] / "agents"


def _frontmatter(path):
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), path
    return yaml.safe_load(text.split("---\n", 2)[1])


class TestRoutingEffort:
    def test_reduced_menu_lines_state_each_entrys_effort(self, layered, monkeypatch):
        monkeypatch.setitem(sys.modules, "llm_kit", None)
        layered("shipped", cfg(routing=[
            {"shape": ["novel"], "models": [
                {"id": "fable", "effort": "xhigh"}, {"id": "sonnet", "effort": "low"},
            ]},
            {"shape": [], "models": ["sonnet"]},
        ], backends=[_AGENT_RECORD]))
        config, provenance = og.resolve_config(layered.project_root)
        text = og.render(config, provenance)
        assert _menu_ids(text, 1) == ["fable", "sonnet"]
        assert _entry_line(text, 1, "fable").endswith("effort: xhigh")
        assert _entry_line(text, 1, "sonnet").endswith("effort: low")
        # A bare id states no effort, so its line carries none.
        assert "effort:" not in _entry_line(text, 2, "sonnet")

    def test_describe_menu_lines_state_each_entrys_effort(self, declared):
        text = declared([{"shape": ["novel"], "models": [
            {"id": "fable", "effort": "max"}, {"id": "sol", "effort": "medium"},
        ]}])
        assert _menu_ids(text, 1) == ["fable", "sol"]
        assert _entry_line(text, 1, "fable").endswith("effort: max")
        assert _entry_line(text, 1, "sol").endswith("effort: medium")

    def test_an_unknown_effort_skips_the_row(self, layered, monkeypatch):
        monkeypatch.setitem(sys.modules, "llm_kit", None)
        layered("shipped", cfg(routing=[
            {"shape": ["novel"], "models": [{"id": "fable", "effort": "extreme"}]},
            {"shape": [], "models": ["sonnet"]},
        ], backends=[_AGENT_RECORD]))
        config, provenance = og.resolve_config(layered.project_root)
        routes, notes = og.resolve_routing_models(config, {}, {})
        assert [route["shape"] for route in routes] == [[]]
        assert any("unknown effort" in note for note in notes)

    def test_a_bootstrap_without_parse_entries_is_diagnosed_as_too_old(self, monkeypatch):
        import bootstrap_lib

        stale = ModuleType("bootstrap_lib.model_declaration")
        stale.parse = lambda value: list(value)
        stale.CORE_IDS = frozenset({"opus"})
        monkeypatch.setitem(sys.modules, "bootstrap_lib.model_declaration", stale)
        monkeypatch.setattr(bootstrap_lib, "model_declaration", stale, raising=False)
        with pytest.raises(og.RoutingUnavailable) as too_old:
            og.load_model_declaration()

        predates = ModuleType("bootstrap_lib.model_declaration")
        monkeypatch.setitem(sys.modules, "bootstrap_lib.model_declaration", predates)
        monkeypatch.setattr(bootstrap_lib, "model_declaration", predates)
        with pytest.raises(og.RoutingUnavailable) as no_module:
            og.load_model_declaration()

        assert og.PARSE_ENTRIES_BOOTSTRAP == "0.150.0"
        assert "parse_entries" in str(too_old.value)
        assert "0.150.0" in str(too_old.value)
        assert "claude plugin update bootstrap@plugins-kit" in str(too_old.value)
        assert str(too_old.value) != str(no_module.value)

    def test_the_bootstrap_floor_covers_parse_entries(self):
        manifest = json.loads(
            (_AGENTS_DIR.parent / "bootstrap.json").read_text(encoding="utf-8")
        )
        floor = tuple(int(part) for part in manifest["requires_bootstrap"].split("."))
        parse_entries = tuple(int(part) for part in og.PARSE_ENTRIES_BOOTSTRAP.split("."))
        assert floor >= parse_entries


class TestOrchestrateLaneAgents:
    def test_every_effort_level_has_an_agent_binding_it(self):
        from bootstrap_lib.model_declaration import EFFORT_LEVELS

        found = {path.stem for path in _AGENTS_DIR.glob("orchestrate-lane-*.md")}
        assert found == {f"orchestrate-lane-{level}" for level in EFFORT_LEVELS}
        for level in EFFORT_LEVELS:
            meta = _frontmatter(_AGENTS_DIR / f"orchestrate-lane-{level}.md")
            assert meta["name"] == f"orchestrate-lane-{level}"
            assert meta["effort"] == level
            assert "orchestrate routing" in " ".join(meta["description"].split())
            assert "model" not in meta

    def test_the_rendered_policy_names_the_agent_type_and_codex_flag(self):
        block = shipped()["effort"]
        text = " ".join(block["note"].split())
        assert "subagent_type: awesome-kit:orchestrate-lane-<effort>" in text
        assert "model: <id>" in text
        assert "--effort <effort>" in text
        assert "NOT dialable" not in block["note"]
        assert "no per-call effort" not in " ".join(block["up_effort_note"].split())


def test_placeholder_path_is_drive_qualified_and_absolute_on_windows(monkeypatch):
    """Python 3.13 `ntpath.isabs` rejects a root-relative path with no drive
    (3.12 accepted it), and llm_kit's harness adapters refuse a non-absolute cwd.
    The Windows placeholder therefore carries a fixed drive. Runs on any host by
    faking the Windows flavour of the module's `os`."""
    monkeypatch.setattr(
        og, "os", SimpleNamespace(name="nt", path=ntpath, sep=ntpath.sep)
    )
    for label in ("root", "result", "scratchpad"):
        placeholder = og._placeholder_path(label)
        drive, rest = ntpath.splitdrive(placeholder)
        assert drive != "", placeholder
        assert rest[:1] in ("\\", "/"), placeholder
        assert rest.endswith(label), placeholder


def test_placeholder_path_posix_is_unchanged(monkeypatch):
    import posixpath

    monkeypatch.setattr(
        og, "os", SimpleNamespace(name="posix", path=posixpath, sep="/")
    )
    assert og._placeholder_path("root") == "/__orchestrate_placeholder__/root"


# --------------------------------------------------------------------------
# model_overrides: disabled and reserve, per harness and per model
# --------------------------------------------------------------------------


def _paced_entries():
    """opus, sol and luna all opted into usage reads (sol and luna share codex)."""
    from llm_kit.registry.conserve import ConserveSpec

    return _entries(
        opus={"id": "opus", "harness": "claude", "model": "claude-opus",
              "conserve_usage": ConserveSpec("seven_day")},
        sol={"id": "sol", "harness": "codex", "model": "gpt-5.6-sol",
             "conserve_usage": ConserveSpec("seven_day")},
        luna={"id": "luna", "harness": "codex", "model": "gpt-5.6-luna",
              "conserve_usage": ConserveSpec("seven_day")},
    )


def _raw_verdict(remaining, window, spec):
    """The library's own pacing rule on one raw window, so the reserve is applied for real."""
    from llm_kit.adapters.usage_sources import _verdict

    resets_at = 1_790_000_000
    week = 7 * 86400
    return _verdict(
        "seven_day", (1 - remaining) * 100, resets_at, week,
        now=resets_at - window * week, reserve=spec.reserve,
    )


@pytest.fixture
def llm_kit_overrides_file(tmp_path, monkeypatch):
    """Use the released library's user-policy path without touching home config."""
    path = tmp_path / "model-overrides.yaml"
    monkeypatch.setenv("LLM_KIT_MODEL_OVERRIDES_FILE", str(path))

    def write(**data):
        path.write_text(yaml.safe_dump({"schema_version": 1, **data}), encoding="utf-8")

    return write


class TestLlmKitModelOverrides:
    ROW = [{"shape": ["novel"], "models": ["sol", "luna", "opus"]}]

    def test_disabled_entry_is_not_default(self, declared, llm_kit_overrides_file):
        llm_kit_overrides_file(models={"sol": {"disabled": True}})
        rendered = declared(
            [{"shape": ["novel"], "models": ["sol", "luna"]}],
            entries=_paced_entries(),
        )
        assert "[default]" in _entry_line(rendered, 1, "luna")
        assert "sol" not in _menu_ids(rendered, 1)

    def test_leftover_orchestration_key_fails_with_migration_path(self, layered):
        layered("shipped", cfg())
        layered("user", {"model_overrides": {"harnesses": {"codex": {"reserve": 40}}}})
        with pytest.raises(ValueError) as error:
            og.resolve_config(layered.project_root)
        message = str(error.value)
        assert "model_overrides" in message
        assert "~/.config/llm-kit/model-overrides.yaml" in message
        assert "LLM_KIT_MODEL_OVERRIDES_FILE" in message

    def test_consult_seats_are_returned_by_llm_kit(self, tmp_path, monkeypatch, llm_kit_overrides_file):
        from types import SimpleNamespace
        from llm_kit.dispatch.reachability import Reachability
        from llm_kit.registry.conserve import ConserveSpec
        from llm_kit.registry.model_endpoints import EndpointEntry
        import llm_kit.dispatch.seats as seats_api

        llm_kit_overrides_file(models={
            "blocked": {"disabled": True}, "held": {"reserve": 40}, "kept": {"reserve": 10}})
        spec = ConserveSpec(pool="seven_day")

        def entry(name, tier, family):
            return EndpointEntry(
                id=name, base_url=None, model=f"{name}-model", kind="harness",
                harness="codex", tier=tier, family=family, conserve_usage=spec,
            )

        entries = {
            "self": entry("self", 2, "self"),
            "kept": entry("kept", 3, "frontier"),
            "held": entry("held", 3, "frontier"),
            "blocked": entry("blocked", 4, "frontier"),
        }
        monkeypatch.setattr(seats_api, "load_model_config", lambda **_kwargs: {})
        monkeypatch.setattr(
            seats_api, "discover_model_entries",
            lambda **_kwargs: SimpleNamespace(entries=entries),
        )
        monkeypatch.setattr(
            seats_api, "check_many",
            lambda items, **_kwargs: {
                name: Reachability("reachable", "fixture", "") for name in items
            },
        )
        raw = {"kept": (.6, .5), "held": (.3, .5)}
        monkeypatch.setattr(
            seats_api, "pinned_evaluate", lambda name, spec, _h: _raw_verdict(*raw[name], spec))
        result, status, detail = og.discover_consult_seats("self", tmp_path, entries)
        assert status == "available", detail
        assert [seat.endpoint for seat in result.seats] == ["kept", "held"]
        assert not result.out_of_quota
        assert [seat.endpoint for seat in result.disabled] == ["blocked"]
        lines = []
        og.render_consult_seats(result, status, detail, lines)
        assert any("kept" in line and "(60% left, 10% reserved)" in line for line in lines)
        assert any(
            "held" in line and "(30% left, below 40% reserve: preferred last)" in line
            for line in lines
        )
        assert any("blocked" in line and "disabled by config" in line for line in lines)
        assert not any("reset available" in line for line in lines)


class TestNewestCachedRenderer:
    def _cache_script(self, root, version):
        script = (
            root
            / "plugins"
            / "cache"
            / "plugins-kit"
            / "awesome-kit"
            / version
            / "skills"
            / "orchestrate"
            / "scripts"
            / "orchestration_guidance.py"
        )
        script.parent.mkdir(parents=True)
        script.touch()
        return script

    def test_selects_higher_cached_version(self, tmp_path):
        old = self._cache_script(tmp_path, "0.80.3")
        new = self._cache_script(tmp_path, "0.81.0")
        assert og._newer_cached_script(old) == new

    def test_version_selection_is_numeric(self, tmp_path):
        old = self._cache_script(tmp_path, "0.81.9")
        new = self._cache_script(tmp_path, "0.81.10")
        assert og._newer_cached_script(old) == new

    def test_does_not_select_outside_a_plugin_cache(self, tmp_path):
        script = tmp_path / "dev" / "awesome-kit" / "orchestration_guidance.py"
        script.parent.mkdir(parents=True)
        script.touch()
        assert og._newer_cached_script(script) is None

    def test_exec_decision_sets_marker_and_reexecs_same_argv(self, tmp_path, monkeypatch):
        old = self._cache_script(tmp_path, "0.80.3")
        new = self._cache_script(tmp_path, "0.81.0")
        env = {}
        calls = []
        monkeypatch.setattr(
            og.os,
            "execv",
            lambda executable, argv: calls.append((executable, argv)),
        )

        assert og._maybe_reexec_newer_copy(
            old, [str(old), "--self", "opus"], "/python", env
        ) is True
        assert env[og._NEWER_COPY_REEXEC_MARKER] == "0.80.3|0.81.0"
        assert calls == [("/python", ["/python", str(new), "--self", "opus"])]

    def test_does_not_reexec_when_marker_or_plugin_test_is_set(
        self, tmp_path, monkeypatch
    ):
        old = self._cache_script(tmp_path, "0.80.3")
        self._cache_script(tmp_path, "0.81.0")
        calls = []
        monkeypatch.setattr(og.os, "execv", lambda *args: calls.append(args))

        assert og._maybe_reexec_newer_copy(
            old,
            [str(old)],
            "/python",
            {og._NEWER_COPY_REEXEC_MARKER: "0.80.3|0.81.0"},
        ) is False
        assert og._maybe_reexec_newer_copy(
            old, [str(old)], "/python", {"CLAUDE_PLUGIN_TEST": "1"}
        ) is False
        assert calls == []


def test_skill_scopes_requested_checks_to_a_step():
    """Step 5 briefs name the step a check is for and bar standing rules."""
    skill = " ".join(
        (og.DEFAULTS_PATH.parent.parent / "SKILL.md")
        .read_text(encoding="utf-8")
        .split()
    )
    assert "names the step it is for" in skill
    assert "not a standing rule for later steps unless a document line" in skill
