"""Tests for the durable Codex dispatch cache."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
from types import ModuleType, SimpleNamespace

# bootstrap_lib is a shared library linked onto awesome-kit's provisioned venv
# via a .pth file; a bare pytest run has no such link, so the repo checkout's
# copy is put on sys.path directly, mirroring test_orchestration_guidance.py's
# TestRenderedCodexCommandKeepsItsSilentFailureFlags fixture.
_REPO_ROOT = Path(__file__).resolve().parents[2]
_BOOTSTRAP_DIR = str(_REPO_ROOT / "plugins" / "bootstrap")
if _BOOTSTRAP_DIR not in sys.path:
    sys.path.insert(0, _BOOTSTRAP_DIR)

# dispatch.py imports llm_kit.adapters.codex_command (the katsoft-llm-kit package
# in awesome-kit's provisioned venv) at module load; a source checkout has no
# installed package, so its source root is put on the path directly.
_KIT_SRC = str(_REPO_ROOT / "packages" / "katsoft-llm-kit" / "src")
if _KIT_SRC not in sys.path:
    sys.path.append(_KIT_SRC)

import importlib.util

import pytest

import dispatch
from bootstrap_guard import _REEXEC_GUARD_ENV


def _real_model_resolution_available() -> bool:
    """Whether the importable llm_kit ships model resolution (katsoft-llm-kit 2.0.0)."""
    try:
        return importlib.util.find_spec("llm_kit.dispatch.model_resolution") is not None
    except ImportError:
        return False


# Evaluated before the autouse registry stub replaces llm_kit in sys.modules.
REAL_MODEL_RESOLUTION = _real_model_resolution_available()

# The stand-in Codex catalogue the stubbed resolver reads: the newest listed
# member of each family and each model's effort menu. Synthetic by design: no
# test pins an id from a real catalogue.
FAMILY_CATALOGUE = {"sol": "gpt-9.2-sol", "luna": "gpt-9-luna"}
MODEL_MENUS = {
    "gpt-9.2-sol": ("low", "medium", "high", "xhigh", "ultra"),
    "gpt-9-luna": ("low", "medium", "high"),
}


class FakeModelResolutionError(Exception):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def _install_model_resolution(monkeypatch) -> ModuleType:
    """Stand in for llm_kit.dispatch.model_resolution over FAMILY_CATALOGUE.

    Mirrors the contract dispatch relies on: an exact entry keeps its model, a
    family entry takes the catalogue's newest member, and an effort the model's
    menu lacks raises ModelResolutionError. Every call is recorded.
    """
    module = ModuleType("llm_kit.dispatch.model_resolution")
    module.calls = []
    module.ModelResolutionError = FakeModelResolutionError

    def resolve_entry(entry, *, effort=None, project_root=None, cwd=None, **kwargs):
        module.calls.append({"entry": entry, "effort": effort, "cwd": cwd, "project_root": project_root})
        family = getattr(entry, "model_family", None)
        model = getattr(entry, "model", None)
        if family is not None:
            if family not in FAMILY_CATALOGUE:
                raise FakeModelResolutionError("family-unknown", f"no listed member of family {family!r}")
            model = FAMILY_CATALOGUE[family]
        menu = MODEL_MENUS.get(model)
        if effort is not None and menu is not None and effort not in menu:
            raise FakeModelResolutionError(
                "effort-unsupported",
                f"model {model!r} does not accept effort {effort!r}; accepted efforts: {'|'.join(menu)}",
            )
        return SimpleNamespace(model=model, model_family=family, effort=effort, efforts=menu)

    module.resolve_entry = resolve_entry
    monkeypatch.setitem(sys.modules, "llm_kit.dispatch.model_resolution", module)
    return module


def _install_registry(monkeypatch, entries=None, *, omit_discover=False, omit_registry=False):
    """Install a stand-in llm_kit exposing the model registry dispatch reads.

    The registry lives in llm_kit.registry.models; `omit_discover` leaves that
    module without discover_model_entries and `omit_registry` leaves the
    module out, the two shapes of a broken llm-kit install.
    """
    module = ModuleType("llm_kit.registry.models")
    found = entries if entries is not None else {
        "sol": SimpleNamespace(kind="harness", harness="codex", model="gpt-5.6-sol", effort="high"),
        "luna": SimpleNamespace(kind="harness", harness="codex", model="gpt-5.6-luna", effort="medium"),
        "fable": SimpleNamespace(kind="harness", harness="claude", model="fable", effort=None),
        "or-mini": SimpleNamespace(kind="transport", harness=None, model="openai/gpt-mini", effort=None),
    }
    if not omit_discover:
        module.discover_model_entries = lambda project_root=None: SimpleNamespace(
            entries=found, notes=[]
        )
    monkeypatch.setitem(sys.modules, "llm_kit.registry.models", None if omit_registry else module)
    _install_model_resolution(monkeypatch)


@pytest.fixture(autouse=True)
def model_registry(monkeypatch):
    """Every dispatch resolves --model through this registry unless a test swaps it."""
    _install_registry(monkeypatch)


# The real preflight launches `codex sandbox`; saved before the autouse stub
# below replaces it, so the preflight tests can still call it.
_REAL_PREFLIGHT = getattr(dispatch, "_preflight", None)


@pytest.fixture(autouse=True)
def preflight_calls(monkeypatch):
    """Stub the sandbox preflight: it finds no blocked root and records the argv it checked."""
    calls: list[list[str]] = []

    def fake(run_argv, env, *, no_commit=False):
        calls.append(list(run_argv))
        return []

    monkeypatch.setattr(dispatch, "_preflight", fake, raising=False)
    return calls


def _brief(tmp_path: Path, text: bytes = b"do the unit\n", name: str = "brief.md") -> Path:
    path = tmp_path / name
    path.write_bytes(text)
    return path


def _run_args(tmp_path: Path, brief: Path, cache: Path, *extra: str) -> list[str]:
    return [
        "--label",
        "unit",
        "--brief",
        str(brief),
        "--model",
        "sol",
        "--effort",
        "high",
        "--cwd",
        str(tmp_path),
        "--cache-dir",
        str(cache),
        *extra,
    ]


def test_auto_compact_policy_ignores_disabled_codex_flag(tmp_path, monkeypatch):
    import orchestration_guidance as guidance

    user = tmp_path / "user.yaml"
    user.write_text(
        "schema_version: 3\nbackends:\n  - id: codex\n    disabled: true\n",
        encoding="utf-8",
    )

    def paths(project_root):
        return [
            ("shipped", guidance.DEFAULTS_PATH),
            ("machine", tmp_path / "absent-machine.yaml"),
            ("user", user),
            ("project", tmp_path / "absent-project.yaml"),
        ]

    monkeypatch.setattr(guidance, "layer_paths", paths)
    config, _ = guidance.resolve_config(tmp_path)
    assert dispatch._auto_compact_policy(config) == (400000, "body_after_prefix")


def test_print_only_uses_layered_auto_compact_policy(tmp_path, monkeypatch, capsys):
    import orchestration_guidance as guidance

    brief = _brief(tmp_path)
    cache = tmp_path / "cache"
    policy = tmp_path / "user.yaml"

    def paths(project_root):
        return [
            ("shipped", guidance.DEFAULTS_PATH),
            ("machine", tmp_path / "absent-machine.yaml"),
            ("user", policy),
            ("project", tmp_path / "absent-project.yaml"),
        ]

    monkeypatch.setattr(guidance, "layer_paths", paths)
    args = _run_args(tmp_path, brief, cache, "--print-only")
    assert dispatch.main(args) == 0
    output = capsys.readouterr().out
    assert "-c model_auto_compact_token_limit=400000" in output
    assert '-c \'model_auto_compact_token_limit_scope="body_after_prefix"\'' in output

    policy.write_text(
        "schema_version: 3\nbackends:\n  - id: codex\n    auto_compact:\n      token_limit: 150000\n",
        encoding="utf-8",
    )
    assert dispatch.main(args) == 0
    output = capsys.readouterr().out
    assert "-c model_auto_compact_token_limit=150000" in output
    assert '-c \'model_auto_compact_token_limit_scope="body_after_prefix"\'' in output

    policy.write_text(
        "schema_version: 3\nbackends:\n  - id: codex\n    auto_compact:\n      token_limit: null\n",
        encoding="utf-8",
    )
    assert dispatch.main(_run_args(tmp_path, brief, cache, "--print-only", "--no-cache")) == 0
    output = capsys.readouterr().out
    assert "model_auto_compact_token_limit" not in output
    assert "model_auto_compact_token_limit_scope" not in output

    policy.write_text(
        "schema_version: 3\nbackends:\n  - id: codex\n    auto_compact:\n      token_limit: 0\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as exit_info:
        dispatch.main(_run_args(tmp_path, brief, cache, "--print-only", "--no-cache"))
    assert exit_info.value.code == 2
    assert "user layer" in capsys.readouterr().err

    policy.write_text(
        "schema_version: 3\nbackends:\n  - id: codex\n    auto_compact:\n      token_limit: 1\n      scope: ' ' \n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as exit_info:
        dispatch.main(_run_args(tmp_path, brief, cache, "--print-only", "--no-cache"))
    assert exit_info.value.code == 2
    assert "auto_compact.scope" in capsys.readouterr().err

    policy.write_text(
        'schema_version: 3\nbackends:\n  - id: codex\n    auto_compact:\n      scope: \'body"x\'\n',
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as exit_info:
        dispatch.main(_run_args(tmp_path, brief, cache, "--print-only", "--no-cache"))
    assert exit_info.value.code == 2
    error = capsys.readouterr().err
    assert "user layer" in error and str(policy) in error

    policy.write_text(
        "schema_version: 3\nbackends:\n  - id: codex\n    auto_compact:\n      token_limit: 150000\n",
        encoding="utf-8",
    )
    project_policy = tmp_path / "project.yaml"
    project_policy.write_text(
        "schema_version: 3\nbackends:\n  - id: codex\n    auto_compact:\n      token_limit: true\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        guidance, "layer_paths",
        lambda project_root: [
            ("shipped", guidance.DEFAULTS_PATH),
            ("machine", tmp_path / "absent-machine.yaml"),
            ("user", policy),
            ("project", project_policy),
        ],
    )
    with pytest.raises(SystemExit) as exit_info:
        dispatch.main(_run_args(tmp_path, brief, cache, "--print-only", "--no-cache"))
    assert exit_info.value.code == 2
    error = capsys.readouterr().err
    assert "project layer" in error and str(project_policy) in error

    base = ("m", "e", "s", tmp_path, [], b"b", False)
    assert dispatch._cache_key(*base, 150000, "body_after_prefix") != dispatch._cache_key(
        *base, 400000, "body_after_prefix"
    )


@pytest.mark.skipif(os.name != "nt", reason="requires Windows on-disk path casing")
def test_windows_wrong_case_roots_are_canonical_in_argv_and_cache(tmp_path, monkeypatch, capsys):
    root = tmp_path / "MixedCaseWorkspace"
    extra = tmp_path / "MixedCaseScratch"
    root.mkdir()
    extra.mkdir()
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        Path(argv[argv.index("-o") + 1]).write_text("result\n", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    canonical_root = root.resolve()
    canonical_extra = extra.resolve()
    assert dispatch.main(_run_args(
        Path(str(root).swapcase()), brief, cache,
        "--add-dir", str(extra).swapcase(),
    )) == 0
    entry = Path(capsys.readouterr().out.splitlines()[0])
    argv, kwargs = calls[0]
    assert argv[argv.index("-C") + 1] == str(canonical_root)
    assert argv[argv.index("--add-dir") + 1] == str(canonical_extra)
    assert kwargs["cwd"] == str(canonical_root)
    meta = json.loads((entry / "meta.json").read_text(encoding="utf-8"))
    assert meta["cwd"] == str(canonical_root)
    assert meta["add_dirs"] == [str(canonical_extra)]
    assert dispatch.main(_run_args(root, brief, cache, "--add-dir", str(extra))) == 0
    assert "CACHE HIT" in capsys.readouterr().out
    assert len(calls) == 1


def test_cache_miss_writes_entry_and_cache_hit_skips_codex(tmp_path, monkeypatch, capsys):
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"
    calls: list[dict[str, object]] = []

    def fake_run(argv, **kwargs):
        calls.append({"argv": argv, **kwargs})
        Path(argv[argv.index("-o") + 1]).write_text("result\n", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    assert dispatch.main(_run_args(tmp_path, brief, cache)) == 0
    first_output = capsys.readouterr()
    entry = Path(first_output.out.splitlines()[0])
    assert (entry / "brief.md").read_bytes() == brief.read_bytes()
    assert (entry / "result.md").read_text(encoding="utf-8") == "result\n"
    assert len(calls) == 1

    assert dispatch.main(_run_args(tmp_path, brief, cache)) == 0
    second_output = capsys.readouterr()
    assert f"CACHE HIT {entry}" in second_output.out
    assert str(entry / "result.md") in second_output.out
    assert len(calls) == 1


def test_cache_key_changes_with_brief_and_options(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    first = _brief(tmp_path, b"one\n", "first.md")
    second = _brief(tmp_path, b"two\n", "second.md")
    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        Path(argv[argv.index("-o") + 1]).write_text("result\n", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    assert dispatch.main(_run_args(tmp_path, first, cache)) == 0
    assert dispatch.main(_run_args(tmp_path, second, cache)) == 0
    assert dispatch.main(_run_args(tmp_path, second, cache, "--effort", "medium")) == 0
    assert len(calls) == 3


def test_cache_key_changes_with_cwd_and_add_dirs(tmp_path, monkeypatch):
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"
    other_cwd = tmp_path / "other"
    other_cwd.mkdir()
    calls = 0

    def fake_run(argv, **kwargs):
        nonlocal calls
        calls += 1
        Path(argv[argv.index("-o") + 1]).write_text("result\n", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    assert dispatch.main(_run_args(tmp_path, brief, cache)) == 0
    different_cwd = _run_args(other_cwd, brief, cache)
    assert dispatch.main(different_cwd) == 0
    assert dispatch.main(_run_args(tmp_path, brief, cache, "--add-dir", str(other_cwd))) == 0
    assert calls == 3


def test_no_commit_changes_cache_key(tmp_path, monkeypatch):
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"
    calls = 0

    def fake_run(argv, **kwargs):
        nonlocal calls
        calls += 1
        Path(argv[argv.index("-o") + 1]).write_text("result\n", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    assert dispatch.main(_run_args(tmp_path, brief, cache)) == 0
    assert dispatch.main(_run_args(tmp_path, brief, cache, "--no-commit")) == 0
    assert calls == 2


def test_no_cache_forces_a_new_run(tmp_path, monkeypatch, capsys):
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"
    calls = 0

    def fake_run(argv, **kwargs):
        nonlocal calls
        calls += 1
        Path(argv[argv.index("-o") + 1]).write_text("result\n", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    assert dispatch.main(_run_args(tmp_path, brief, cache)) == 0
    capsys.readouterr()
    assert dispatch.main(_run_args(tmp_path, brief, cache, "--no-cache")) == 0
    assert calls == 2


def test_sweep_removes_old_entries_keeps_new_and_excludes_current(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    old = cache / "20260101-010101-old-entry"
    unrelated = cache / "old-entry"
    new = cache / "new-entry"
    current = cache / "current-entry"
    for entry in (old, unrelated, new, current):
        entry.mkdir()
    (old / "meta.json").write_text("{}", encoding="utf-8")
    old_time = time.time() - (8 * 86400)
    for entry in (old, unrelated, new, current):
        os.utime(entry, (old_time, old_time))
    os.utime(new, None)
    assert dispatch._sweep(cache, 7, current) == (1, 2)
    assert not old.exists()
    assert unrelated.exists()
    assert new.exists()
    assert current.exists()


def test_print_only_emits_exact_codex_argv_without_launch(tmp_path, monkeypatch, capsys):
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    monkeypatch.setattr(dispatch.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError()))
    assert dispatch.main(_run_args(tmp_path, brief, cache, "--add-dir", str(tmp_path), "--print-only")) == 0
    output = capsys.readouterr().out.splitlines()
    entry = output[0]
    assert entry.startswith(str(cache) + os.sep)
    assert output[1].startswith("ARGV codex exec -s workspace-write ")
    assert "-c sandbox_workspace_write.network_access=true" in output[1]
    assert "-m gpt-5.6-sol" in output[1]
    assert "-c model_reasoning_effort=high" in output[1]
    assert f"-C {shlex.quote(str(tmp_path))}" in output[1]
    assert f"--add-dir {shlex.quote(str(tmp_path))}" in output[1]
    assert output[1].endswith("--skip-git-repo-check --color never -")
    assert not Path(entry).exists()


def test_print_only_refuses_disallowed_metered_codex(tmp_path, monkeypatch, capsys,
                                                   consent_file, harness_auth) -> None:
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"
    harness_auth("codex", "metered")
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    args = _run_args(tmp_path, brief, cache, "--print-only")
    consent_file({"scopes": {"orchestrate": {"metered": True}}})
    assert dispatch.main(args) == 0
    assert "ARGV codex exec" in capsys.readouterr().out

    consent_file({"scopes": {"orchestrate": {"metered": False}}})
    assert dispatch.main(args) == dispatch.EXIT_REFUSED
    captured = capsys.readouterr()
    assert not captured.out
    assert "orchestrate" in captured.err and "does not allow metered" in captured.err


def test_print_only_adds_windows_sandbox_config(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    monkeypatch.setattr(
        dispatch.codex_lib, "os", SimpleNamespace(name="nt", path=os.path, environ=os.environ)
    )
    argv_line = shlex.join(
        dispatch._argv(
            model="gpt-5.6-sol",
            effort="high",
            sandbox="workspace-write",
            cwd=tmp_path,
            add_dirs=[],
            result=tmp_path / "result.md",
        )
    )
    assert "-c 'windows.sandbox=\"unelevated\"'" in argv_line


def test_print_only_omits_windows_sandbox_config_on_posix(tmp_path, monkeypatch, capsys):
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    # Rebind the module's os, not os.name itself: pathlib reads the real
    # os.name and cannot build a Path once it says "posix" on Windows.
    monkeypatch.setattr(
        dispatch.codex_lib, "os", SimpleNamespace(name="posix", path=os.path, environ=os.environ)
    )
    assert dispatch.main(_run_args(tmp_path, brief, cache, "--print-only")) == 0
    argv_line = capsys.readouterr().out.splitlines()[1]
    assert "windows.sandbox" not in argv_line


def test_list_output_has_one_line_per_valid_entry(tmp_path, monkeypatch, capsys):
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"

    def fake_run(argv, **kwargs):
        Path(argv[argv.index("-o") + 1]).write_text("abc", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    assert dispatch.main(_run_args(tmp_path, brief, cache)) == 0
    capsys.readouterr()
    assert dispatch.main(["--list", "--cache-dir", str(cache)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    timestamp, label, model, exit_code, result_size, entry, result = lines[0].split()
    assert timestamp[:8].isdigit() and len(timestamp) == 15
    assert (label, model, exit_code, result_size) == ("unit", "gpt-5.6-sol", "0", "3")
    assert Path(entry).is_absolute()
    assert Path(result) == Path(entry) / "result.md"
    meta = json.loads(next(cache.glob("*/meta.json")).read_text(encoding="utf-8"))
    assert meta["cache_source"] == "explicit"


def test_list_missing_cache_is_empty_and_read_only(tmp_path, capsys):
    cache = tmp_path / "missing-cache"

    assert dispatch.main(["--list", "--cache-dir", str(cache)]) == 0
    assert capsys.readouterr().out == ""
    assert not cache.exists()


def test_corrupt_object_meta_is_skipped_by_hit_and_list(tmp_path, capsys):
    cache = tmp_path / "cache"
    entry = cache / "20260101-010101-null-meta"
    entry.mkdir(parents=True)
    (entry / "meta.json").write_text("null", encoding="utf-8")
    (entry / "result.md").write_text("result", encoding="utf-8")
    assert dispatch._cache_hit(cache, "key", tmp_path, []) is None
    dispatch._list_entries(cache)
    assert capsys.readouterr().out == ""


def test_cache_hit_rejects_context_mismatch_in_metadata(tmp_path):
    cache = tmp_path / "cache"
    entry = cache / "20260101-010101-context"
    entry.mkdir(parents=True)
    brief = b"brief\n"
    key = dispatch._cache_key("model", "high", "workspace-write", tmp_path, [], brief)
    (entry / "meta.json").write_text(
        json.dumps({"key": key, "cwd": str(tmp_path / "wrong"), "add_dirs": []}),
        encoding="utf-8",
    )
    (entry / "result.md").write_text("result", encoding="utf-8")
    assert dispatch._cache_hit(cache, key, tmp_path, []) is None


def test_windows_cmd_launcher_argv_begins_with_cmd_slash_c(tmp_path, monkeypatch):
    """dispatch.py must consume the shared llm_kit.adapters.codex_command builder.

    A resolved codex.cmd launcher (an npm/scoop install) is not directly
    executable by CreateProcess, so the shared builder wraps it in `cmd /c`.
    A hand-rolled argv starting with the bare string "codex" cannot express
    this at all -- this pins that dispatch renders through the shared
    resolver rather than its own copy.
    """
    resolved_cmd = str(tmp_path / "codex.cmd")
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("cmd", "/c", resolved_cmd))
    argv = dispatch._argv(
        model="gpt-5.6-sol",
        effort="high",
        sandbox="workspace-write",
        cwd=tmp_path,
        add_dirs=[],
        result=tmp_path / "result.md",
    )
    assert argv[:3] == ["cmd", "/c", resolved_cmd]


def test_dispatch_no_longer_hardcodes_a_bare_codex_argv_head():
    """The hand-rolled second implementation is gone, argv head and all."""
    source = Path(dispatch.__file__).read_text(encoding="utf-8")
    assert '"codex",' not in source
    assert "'codex',\n" not in source


def test_cache_hit_replays_the_recorded_nonzero_exit_code(tmp_path, monkeypatch, capsys):
    """A hit is judged by the -o file (codex exits 0 on silent failure -- see
    the comment in _cache_hit, which this test must not require changing),
    but the RETURN VALUE must replay the recorded status. Before the fix, a
    failed dispatch (exit 3) replayed as a successful cache hit (exit 0).
    """
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"

    def fake_run(argv, **kwargs):
        Path(argv[argv.index("-o") + 1]).write_text("partial result\n", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 3)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    assert dispatch.main(_run_args(tmp_path, brief, cache)) == 3
    capsys.readouterr()

    assert dispatch.main(_run_args(tmp_path, brief, cache)) == 3
    assert "CACHE HIT" in capsys.readouterr().out


def test_list_accepts_cwd_and_finds_what_a_dispatch_from_that_cwd_cached(tmp_path, monkeypatch, capsys):
    """--list accepts --cwd. Without it, a listing run from anywhere but
    the dispatch's own cwd cannot see that dispatch's entries.
    """
    brief = _brief(tmp_path)
    project = tmp_path / "project"
    (project / "tmp").mkdir(parents=True)

    def fake_run(argv, **kwargs):
        Path(argv[argv.index("-o") + 1]).write_text("result\n", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    assert dispatch.main(
        ["--label", "unit", "--brief", str(brief), "--model", "sol", "--cwd", str(project)]
    ) == 0
    capsys.readouterr()

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert dispatch.main(["--list", "--cwd", str(project)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1


# --- --model is a model-declaration id (orchestrate routing names it) ------


def _print_only(tmp_path, capsys, *extra):
    brief = _brief(tmp_path)
    args = [
        "--label", "unit", "--brief", str(brief), "--cwd", str(tmp_path),
        "--cache-dir", str(tmp_path / "cache"), "--print-only", *extra,
    ]
    code = dispatch.main(args)
    return code, capsys.readouterr()


def test_model_is_an_entry_id_resolved_to_its_codex_model(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    code, captured = _print_only(tmp_path, capsys, "--model", "luna")
    assert code == 0
    argv = captured.out.splitlines()[1]
    assert "-m gpt-5.6-luna" in argv
    # With no --effort, the entry's own default effort applies.
    assert "-c model_reasoning_effort=medium" in argv


def test_an_explicit_effort_wins_over_the_entry_default(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    code, captured = _print_only(tmp_path, capsys, "--model", "luna", "--effort", "low")
    assert code == 0
    assert "-c model_reasoning_effort=low" in captured.out.splitlines()[1]


def test_disabled_backend_refuses_even_explicit_dispatch(tmp_path, monkeypatch, capsys, consent_file, harness_auth):
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    harness_auth("codex", "metered")
    consent_file({"scopes": {"orchestrate": {"metered": True}}})
    config = tmp_path / ".claude" / "orchestration.yaml"
    config.parent.mkdir()
    selection = "backends:\n  - id: codex\n    selection: Only on explicit request.\n"
    config.write_text(selection, encoding="utf-8")
    code, captured = _print_only(tmp_path, capsys, "--model", "sol")
    assert code == 0 and "ARGV" in captured.out

    config.write_text(selection + "    disabled: true\n", encoding="utf-8")
    code, captured = _print_only(tmp_path, capsys, "--model", "sol")
    assert code == dispatch.EXIT_REFUSED
    assert "codex" in captured.err and "disabled" in captured.err
    assert not captured.out


def test_dispatch_policy_uses_git_root_for_nested_cwd_and_falls_back_outside_repo(
    tmp_path, monkeypatch, capsys, consent_file, harness_auth
):
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    harness_auth("codex", "metered")
    consent_file({"scopes": {"orchestrate": {"metered": True}}})

    repo = tmp_path / "repo"
    nested = repo / "src"
    nested.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    policy = repo / ".claude" / "orchestration.yaml"
    policy.parent.mkdir()
    policy.write_text("backends:\n  - id: codex\n    disabled: true\n", encoding="utf-8")

    code = dispatch.main(_run_args(nested, _brief(nested), nested / "cache", "--print-only"))
    captured = capsys.readouterr()
    assert code == dispatch.EXIT_REFUSED
    assert "codex" in captured.err and "disabled" in captured.err
    assert not captured.out

    outside = tmp_path / "outside"
    outside.mkdir()
    outside_policy = outside / ".claude" / "orchestration.yaml"
    outside_policy.parent.mkdir()
    outside_policy.write_text("backends:\n  - id: codex\n    disabled: true\n", encoding="utf-8")
    code = dispatch.main(_run_args(outside, _brief(outside), outside / "cache", "--print-only"))
    captured = capsys.readouterr()
    assert code == dispatch.EXIT_REFUSED
    assert "codex" in captured.err and "disabled" in captured.err
    assert not captured.out


# --- a family entry resolves to a concrete model when a unit is dispatched ----


def _family_registry(monkeypatch, **overrides):
    """Register shipped-style entries: a family names no model id (`model` None)."""
    entries = {
        "sol": SimpleNamespace(
            kind="harness", harness="codex", model=None, model_family="sol", effort="high"
        ),
        "luna": SimpleNamespace(
            kind="harness", harness="codex", model=None, model_family="luna", effort=None
        ),
        **overrides,
    }
    _install_registry(monkeypatch, entries)
    return sys.modules["llm_kit.dispatch.model_resolution"]


def test_a_family_entry_dispatches_the_model_the_catalogue_resolves(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    resolution = _family_registry(monkeypatch)
    code, captured = _print_only(tmp_path, capsys, "--model", "sol")
    assert code == 0
    argv = shlex.split(captured.out.splitlines()[1], posix=True)
    assert argv[argv.index("-m") + 1] == FAMILY_CATALOGUE["sol"]
    assert "sol" not in argv  # the alias is never passed as a model id
    (call,) = resolution.calls
    assert call["entry"].model_family == "sol"
    assert call["cwd"] == tmp_path, "the catalogue is read in the unit's own --cwd"


@pytest.mark.parametrize(
    "extra, entry_id, expected",
    [
        ((), "sol", "high"),                       # the entry's own effort
        (("--effort", "low"), "sol", "low"),       # the CLI wins
        ((), "luna", dispatch.DEFAULT_EFFORT),     # no entry effort: the default
    ],
)
def test_the_effort_checked_against_the_model_is_the_one_dispatched(
    tmp_path, monkeypatch, capsys, extra, entry_id, expected
):
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    resolution = _family_registry(monkeypatch)
    code, captured = _print_only(tmp_path, capsys, "--model", entry_id, *extra)
    assert code == 0
    (call,) = resolution.calls
    assert call["effort"] == expected
    assert f"-c model_reasoning_effort={expected}" in captured.out.splitlines()[1]


def test_an_effort_the_resolved_model_lacks_refuses_with_its_reason(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    _family_registry(monkeypatch)
    code, captured = _print_only(tmp_path, capsys, "--model", "luna", "--effort", "ultra")
    assert code == dispatch.EXIT_REFUSED
    assert "effort-unsupported" in captured.err and "gpt-9-luna" in captured.err
    assert "ARGV" not in captured.out, "nothing is built, and no effort is lowered"
    assert not (tmp_path / "cache").exists() or not any((tmp_path / "cache").iterdir())


def test_a_family_with_no_listed_member_refuses_instead_of_guessing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    _family_registry(
        monkeypatch,
        ghost=SimpleNamespace(
            kind="harness", harness="codex", model=None, model_family="ghost", effort=None
        ),
    )
    code, captured = _print_only(tmp_path, capsys, "--model", "ghost")
    assert code == dispatch.EXIT_REFUSED
    assert "family-unknown" in captured.err


def test_an_llm_kit_without_model_resolution_is_refused_by_name(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "llm_kit.dispatch.model_resolution", None)
    code, captured = _print_only(tmp_path, capsys, "--model", "sol")
    assert code == dispatch.EXIT_REFUSED
    assert "llm_kit.dispatch.model_resolution" in captured.err
    assert "katsoft-llm-kit>=2.0,<3" in captured.err


@pytest.mark.skipif(
    not REAL_MODEL_RESOLUTION, reason="needs katsoft-llm-kit 2.0.0 (llm_kit.dispatch.model_resolution)"
)
def test_a_family_entry_resolves_through_the_real_library_against_a_fixture_catalogue(
    tmp_path, monkeypatch, capsys
):
    """No stub: llm_kit's own resolver over a synthetic catalogue, no live codex.

    The catalogue lists two sol generations; dispatch must take the newer, and
    must read it in the unit's --cwd.
    """
    from datetime import datetime, timezone

    for name in tuple(sys.modules):
        if name == "llm_kit" or name.startswith("llm_kit."):
            monkeypatch.delitem(sys.modules, name, raising=False)
    from llm_kit.adapters import codex_catalog
    from llm_kit.registry import models as registry
    from llm_kit.registry.model_endpoints import EndpointEntry
    from llm_kit.registry.model_family import CatalogModel, CatalogSnapshot

    entry = EndpointEntry(
        id="sol", base_url=None, model=None, kind="harness", harness="codex",
        effort="high", model_family="sol",
    )
    monkeypatch.setattr(registry, "discover_model_entries", lambda project_root=None: {"sol": entry})
    menu = ("low", "medium", "high", "xhigh")
    read_in: list = []

    def fixture_catalogue(cwd, *, env=None, **kwargs):
        read_in.append(Path(cwd))
        return CatalogSnapshot(
            models=(
                CatalogModel("gpt-7.1-sol", "list", menu, "medium", None),
                CatalogModel("gpt-7.3-sol", "list", menu, "medium", None),
                CatalogModel("gpt-8-luna", "list", menu, "medium", None),
            ),
            client_version="0.0.0-test",
            fetched_at=datetime.now(timezone.utc),
            codex_home=tmp_path / "codex-home",
            cwd=Path(cwd),
        )

    monkeypatch.setattr(codex_catalog, "read_codex_catalog", fixture_catalogue)
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    code, captured = _print_only(tmp_path, capsys, "--model", "sol")
    assert code == 0, captured.err
    argv = shlex.split(captured.out.splitlines()[1], posix=True)
    assert argv[argv.index("-m") + 1] == "gpt-7.3-sol"
    assert read_in == [tmp_path]

    code, captured = _print_only(tmp_path, capsys, "--model", "sol", "--effort", "ultra")
    assert code == dispatch.EXIT_REFUSED
    assert "effort-unsupported" in captured.err and "gpt-7.3-sol" in captured.err


def test_there_is_no_hardcoded_default_model(tmp_path, capsys):
    assert not hasattr(dispatch, "DEFAULT_MODEL")
    with pytest.raises(SystemExit) as exited:
        _print_only(tmp_path, capsys)
    assert exited.value.code == 2
    assert "--model" in capsys.readouterr().err


@pytest.mark.parametrize("entry_id", ["fable", "or-mini", "gpt-5.6-sol", "ghost"])
def test_an_id_without_a_codex_entry_is_refused(tmp_path, capsys, entry_id):
    with pytest.raises(SystemExit) as exited:
        _print_only(tmp_path, capsys, "--model", entry_id)
    assert exited.value.code == 2
    err = capsys.readouterr().err
    assert entry_id in err
    assert "luna, sol" in err


def test_an_absent_model_library_refuses_and_names_the_package(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "llm_kit", None)
    code, captured = _print_only(tmp_path, capsys, "--model", "sol")
    assert code == dispatch.EXIT_REFUSED
    assert "katsoft-llm-kit" in captured.err
    assert "claude plugin install" not in captured.err
    assert not (tmp_path / "cache").exists() or not any((tmp_path / "cache").iterdir())


@pytest.mark.parametrize("shape", ["registry_without_discover", "registry_module_missing"])
def test_a_present_but_broken_model_library_fails_loudly_not_as_a_refusal(
    tmp_path, monkeypatch, capsys, shape
):
    # The katsoft-llm-kit pin in pyproject.toml guarantees the registry API, so
    # dispatch probes only for absence: a present llm_kit that lacks the
    # registry surfaces as the import or attribute error it is, never as an
    # exit-3 "too old" refusal.
    _install_registry(
        monkeypatch,
        omit_discover=shape == "registry_without_discover",
        omit_registry=shape == "registry_module_missing",
    )
    with pytest.raises((AttributeError, ImportError)):
        _print_only(tmp_path, capsys, "--model", "sol")
    assert not hasattr(dispatch, "LLM_KIT_FLOOR")


def test_list_needs_no_model_library(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "llm_kit", None)
    assert dispatch.main(["--list", "--cache-dir", str(tmp_path / "none")]) == 0


# --- the canonical Codex builder, imported directly --------------------------

import ast  # noqa: E402
import subprocess  # noqa: E402
import textwrap  # noqa: E402


def test_dispatch_imports_the_canonical_codex_module_not_bootstrap_lib():
    assert dispatch.codex_lib.__name__ == "llm_kit.adapters.codex_command"
    tree = ast.parse(Path(dispatch.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not {name for name in imported if name.split(".")[0] == "bootstrap_lib"}


def _run_dispatch(tmp_path, *, llm_kit_tree=None, absent=False):
    """Run dispatch.py in a fresh interpreter whose llm_kit is the given tree or absent."""
    prelude = textwrap.dedent("""
        import runpy, sys
        class Absent:
            def find_spec(self, name, path=None, target=None):
                if name == "llm_kit":
                    raise ModuleNotFoundError("No module named 'llm_kit'", name="llm_kit")
        if {absent!r}:
            sys.meta_path.insert(0, Absent())
        sys.argv = [{script!r}, "--list"]
        runpy.run_path({script!r}, run_name="__main__")
    """).format(absent=absent, script=dispatch.__file__)
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path),
           "_BOOTSTRAP_GUARD_SKIP_REEXEC": "1"}
    if llm_kit_tree is not None:
        env["PYTHONPATH"] = str(llm_kit_tree)
    return subprocess.run([sys.executable, "-c", prelude], capture_output=True, text=True, env=env)


def test_an_llm_kit_that_predates_the_codex_module_is_refused_by_name(tmp_path):
    """The katsoft-llm-kit 1.2 shape: llm_kit imports, codex_command does not exist."""
    package = tmp_path / "old" / "llm_kit"
    (package / "adapters").mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "adapters" / "__init__.py").write_text("", encoding="utf-8")
    proc = _run_dispatch(tmp_path, llm_kit_tree=tmp_path / "old")
    assert proc.returncode == dispatch.EXIT_BOOTSTRAP_MISSING, proc.stderr
    assert "predates llm_kit.adapters.codex_command" in proc.stderr
    assert "katsoft-llm-kit>=2.0,<3" in proc.stderr
    assert "ARGV" not in proc.stdout           # nothing was built or run


def test_an_absent_llm_kit_is_refused_as_unprovisioned(tmp_path):
    proc = _run_dispatch(tmp_path, absent=True)
    assert proc.returncode == dispatch.EXIT_BOOTSTRAP_MISSING, proc.stderr
    assert "has not provisioned" in proc.stderr and "missing: llm_kit" in proc.stderr
    assert "predates" not in proc.stderr


def test_dispatched_session_runs_no_bootstrap_pass(tmp_path, monkeypatch, capsys):
    """A dispatched Codex session starts in a scratch directory; BOOTSTRAP_NO_PASS
    stops its bootstrap hook from provisioning that directory as a project."""
    parent_env = dict(os.environ)
    parent_env.pop("BOOTSTRAP_NO_PASS", None)
    parent_env.update([(_REEXEC_GUARD_ENV, sys.executable)])
    monkeypatch.setattr(os, "environ", parent_env)
    brief = _brief(tmp_path)
    calls: list[dict[str, object]] = []

    def fake_run(argv, **kwargs):
        calls.append(kwargs)
        Path(argv[argv.index("-o") + 1]).write_text("result\n", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    assert dispatch.main(_run_args(tmp_path, brief, tmp_path / "cache")) == 0
    assert calls[0]["env"]["BOOTSTRAP_NO_PASS"] == "1"
    assert calls[0]["env"]["PATH"] == os.environ["PATH"]
    assert _REEXEC_GUARD_ENV not in calls[0]["env"]
    assert os.environ[_REEXEC_GUARD_ENV] == sys.executable


def test_global_fallback_cache_is_resolved_through_symlinks(tmp_path, monkeypatch, capsys):
    # codex cannot open its -o file through a symlinked ancestor (a relative
    # symlink such as ~/.claude -> Dev/claude-settings fails with ENOTDIR), so
    # the global fallback must reach codex as its realpath, like --cache-dir.
    real = tmp_path / "real-home"
    (real / "agent-cache").mkdir(parents=True)
    link = tmp_path / "link-home"
    link.symlink_to(Path("real-home"))
    monkeypatch.setattr(dispatch, "DEFAULT_GLOBAL_CACHE", link / "agent-cache")
    monkeypatch.setattr(dispatch.codex_lib, "resolve_cli", lambda name: ("codex",))
    cwd = tmp_path / "no-tmp-here"
    cwd.mkdir()
    args = ["--label", "unit", "--brief", str(_brief(tmp_path)), "--model", "sol",
            "--cwd", str(cwd), "--print-only"]
    assert dispatch.main(args) == 0
    output = capsys.readouterr().out.splitlines()
    resolved = (real / "agent-cache").resolve()
    assert output[0].startswith(str(resolved) + os.sep)
    assert f"-o {Path(output[0]) / 'result.md'} " in output[1]
    assert str(link) not in output[1]


def test_list_reads_the_resolved_global_fallback(tmp_path, monkeypatch):
    real = tmp_path / "real-home"
    real.mkdir()
    link = tmp_path / "link-home"
    link.symlink_to(real)
    monkeypatch.setattr(dispatch, "DEFAULT_GLOBAL_CACHE", link / "agent-cache")
    cwd = tmp_path / "no-tmp-here"
    cwd.mkdir()
    assert dispatch._cache_location(cwd, None) == (real.resolve() / "agent-cache", "global fallback")


# --- Sandbox preflight -------------------------------------------------------


def _launch_recorder(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        Path(argv[argv.index("-o") + 1]).write_text("result\n", encoding="utf-8")
        return dispatch.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    return calls


def test_preflight_checks_the_exact_argv_it_then_launches(tmp_path, monkeypatch, preflight_calls):
    launches = _launch_recorder(monkeypatch)
    assert dispatch.main(_run_args(tmp_path, _brief(tmp_path), tmp_path / "cache")) == 0
    assert preflight_calls == launches
    assert len(launches) == 1


@pytest.mark.parametrize(
    "os_name, flags, narrowed",
    [("nt", ("--no-commit",), True), ("nt", (), False), ("posix", ("--no-commit",), False)],
)
def test_only_a_windows_no_commit_launch_empties_the_configured_writable_roots(
    tmp_path, monkeypatch, capsys, os_name, flags, narrowed
):
    # On Windows, large configured writable_roots stall the sandbox before the
    # unit runs a command. A unit that does not commit needs only -C and --add-dir.
    # Elsewhere there is no stall, and a unit can need the roots (tool caches).
    # Rebind the module's os, not os.name: pathlib reads the real os.name.
    monkeypatch.setattr(
        dispatch, "os", SimpleNamespace(name=os_name, path=os.path, environ=os.environ)
    )
    override = "sandbox_workspace_write.writable_roots=[]"
    launches = _launch_recorder(monkeypatch)
    probed: list[list[str]] = []
    monkeypatch.setattr(dispatch, "_preflight", _REAL_PREFLIGHT)
    monkeypatch.setattr(dispatch, "_git_dirs", lambda _root, _env: [])
    monkeypatch.setattr(
        dispatch, "_probe",
        lambda prefix, sandbox, configs, cwd, targets, env: probed.append(list(configs)) or [],
    )
    add_dir = tmp_path / "extra"
    add_dir.mkdir()
    args = _run_args(tmp_path, _brief(tmp_path), tmp_path / "cache", "--add-dir", str(add_dir), *flags)

    assert dispatch.main([*args, "--print-only"]) == 0
    assert (override in capsys.readouterr().out) is narrowed
    assert dispatch.main(args) == 0
    assert [override in configs for configs in probed] == [narrowed, narrowed]
    assert [override in argv for argv in launches] == [narrowed]


def test_a_blocked_root_stops_the_dispatch_before_codex_launches(tmp_path, monkeypatch, capsys):
    launches = _launch_recorder(monkeypatch)
    git_dir = tmp_path / "repo" / ".git" / "worktrees" / "wt"
    monkeypatch.setattr(
        dispatch,
        "_preflight",
        lambda run_argv, env, *, no_commit=False: [dispatch.Blocked(git_dir, "git dir", "PermissionError: Operation not permitted")],
    )
    cache = tmp_path / "cache"
    code = dispatch.main(_run_args(tmp_path, _brief(tmp_path), cache))
    captured = capsys.readouterr()
    assert code == dispatch.EXIT_PREFLIGHT
    assert launches == []
    assert str(git_dir) in captured.err
    assert "codex-sandbox-roots" in captured.err
    assert "never a per-call flag" in captured.err
    assert not any(path.is_dir() for path in cache.iterdir())


def test_no_commit_skips_blocked_git_dir_but_still_checks_workspace_and_add_dirs(
    tmp_path, monkeypatch, capsys
):
    launches = _launch_recorder(monkeypatch)
    git_dir = tmp_path / ".git"
    monkeypatch.setattr(
        dispatch,
        "_preflight",
        lambda run_argv, env, *, no_commit=False: (
            [] if no_commit else [dispatch.Blocked(git_dir, "git dir (a commit writes here)", "PermissionError")]
        ),
    )
    brief = _brief(tmp_path)
    cache = tmp_path / "cache"

    assert dispatch.main(_run_args(tmp_path, brief, cache)) == dispatch.EXIT_PREFLIGHT
    refused = capsys.readouterr()
    assert launches == []
    assert str(git_dir) in refused.err

    assert dispatch.main(_run_args(tmp_path, brief, cache, "--no-commit")) == 0
    capsys.readouterr()
    assert len(launches) == 1


def test_real_preflight_no_commit_omits_git_dirs_but_probes_other_roots(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    add_dir = tmp_path / "extra"
    root.mkdir()
    add_dir.mkdir()
    git_dir = root / ".git"
    monkeypatch.setattr(dispatch, "_git_dirs", lambda _root, _env: [(git_dir, "git dir")])
    probes = []

    def probe(prefix, sandbox, configs, cwd, targets, env):
        probes.append((cwd, [path for path, _role in targets]))
        if any(path == git_dir for path, _role in targets):
            return [dispatch.Blocked(git_dir, "git dir", "PermissionError")]
        return []

    monkeypatch.setattr(dispatch, "_probe", probe)
    argv = _exec_argv(root, "workspace-write", [add_dir])
    assert _REAL_PREFLIGHT(argv, {}, no_commit=False)
    probes.clear()
    assert _REAL_PREFLIGHT(argv, {}, no_commit=True) == []
    assert probes == [(root, [root]), (add_dir, [add_dir])]


_REAL_CODEX = shutil.which("codex") is not None and sys.platform in ("darwin", "linux")


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _exec_argv(root: Path, sandbox: str, add_dirs=(), extra_config=()) -> list[str]:
    return dispatch.codex_lib.build_codex_exec_argv(
        root=root, model="m", effort="high", output_file=root / "result.md",
        add_dirs=list(add_dirs), sandbox=sandbox, extra_config=list(extra_config),
    )


@pytest.mark.skipif(not _REAL_CODEX, reason="needs the Codex CLI and its Seatbelt or Landlock sandbox")
def test_real_preflight_reports_a_worktree_git_dir_that_is_not_a_writable_root(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-q", cwd=repo)
    _git("commit", "-q", "--allow-empty", "-m", "init", cwd=repo)
    worktree = tmp_path / "wt"
    _git("worktree", "add", "-q", "--detach", str(worktree), cwd=repo)
    worktree = worktree.resolve()
    git_dir = Path(_git("rev-parse", "--path-format=absolute", "--git-dir", cwd=worktree)).resolve()

    blocked = _REAL_PREFLIGHT(_exec_argv(worktree, "workspace-write"), dict(os.environ))

    paths = {item.path for item in blocked}
    assert git_dir in paths
    assert worktree not in paths

    # The same worktree passes once its git dir is a configured writable root.
    # Codex keeps a worktree's own git dir read-only even under a writable
    # parent .git; only that exact directory as a root opens it.
    as_root = f"sandbox_workspace_write.writable_roots=[{json.dumps(str(git_dir))}]"
    assert _REAL_PREFLIGHT(_exec_argv(worktree, "workspace-write", extra_config=[as_root]), dict(os.environ)) == []


@pytest.mark.skipif(not _REAL_CODEX, reason="needs the Codex CLI and its Seatbelt or Landlock sandbox")
def test_real_preflight_probes_the_root_and_each_add_dir_in_the_launch_mode(tmp_path):
    sandbox, expect_blocked = "workspace-write", False
    root = (tmp_path / "root")
    extra = (tmp_path / "extra")
    root.mkdir()
    extra.mkdir()
    root, extra = root.resolve(), extra.resolve()

    blocked = _REAL_PREFLIGHT(_exec_argv(root, sandbox, [extra]), dict(os.environ))

    paths = {item.path for item in blocked}
    assert paths == ({root, extra} if expect_blocked else set())
    assert list(root.iterdir()) == [] and list(extra.iterdir()) == []


# --- Preflight probe argument: one line, no cmd.exe metacharacters ------------
#
# A Windows .cmd launcher (npm or scoop codex) runs its argv through cmd.exe,
# which ends the command line at the first line break and rewrites % ! & | ^ < >.
# The expected set is spelled out here, independent of dispatch.py's constant.

_CMD_UNSAFE = "&|^<>%!\r\n"
_REAL_RUN = subprocess.run


def _captured_probe_argv(monkeypatch, tmp_path, prefix=("codex",), targets=None):
    """Run dispatch._probe against a fake subprocess and return the argv it launched."""
    seen: list[list[str]] = []
    paths = targets if targets is not None else [tmp_path]

    def fake_run(argv, **kwargs):
        seen.append(list(argv))
        out = json.dumps({str(path): None for path in paths})
        return dispatch.subprocess.CompletedProcess(argv, 0, stdout=out + "\n", stderr="")

    monkeypatch.setattr(dispatch, "_run_bounded", fake_run)
    dispatch._probe(list(prefix), "workspace-write", [], tmp_path, [(path, "-C root") for path in paths], {})
    assert len(seen) == 1
    return seen[0]


def test_probe_arguments_after_the_separator_are_one_line_without_cmd_metacharacters(tmp_path, monkeypatch):
    argv = _captured_probe_argv(monkeypatch, tmp_path)
    tail = argv[argv.index("--") + 1 :]
    assert tail[:3] == [sys.executable, "-I", "-c"]
    for argument in tail:
        bad = [c for c in _CMD_UNSAFE if c in argument]
        assert not bad, f"preflight argument {argument[:60]!r} carries {bad!r}"


def test_probe_argument_round_trips_and_reports_writable_dirs_as_null(tmp_path, monkeypatch):
    argv = _captured_probe_argv(monkeypatch, tmp_path)
    script = argv[argv.index("--") + 4]
    writable_a, writable_b = tmp_path / "a", tmp_path / "b"
    writable_a.mkdir()
    writable_b.mkdir()
    missing = tmp_path / "missing"
    proc = _REAL_RUN(
        [sys.executable, "-I", "-c", script, str(writable_a), str(writable_b), str(missing)],
        capture_output=True, text=True, check=True,
    )
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result[str(writable_a)] is None and result[str(writable_b)] is None
    assert result[str(missing)].startswith("FileNotFoundError")
    assert list(writable_a.iterdir()) == [] and list(writable_b.iterdir()) == []


@pytest.mark.parametrize("bad", ["print(1)\nprint(2)", "print('50%')", "print(1)&print(2)", "a!b"])
def test_a_probe_argument_with_a_newline_or_metacharacter_fails_loudly_before_launch(
    tmp_path, monkeypatch, bad
):
    monkeypatch.setattr(dispatch, "_PROBE_ARGUMENT", bad)

    def fail_run(*args, **kwargs):
        raise AssertionError("codex must not be launched")

    monkeypatch.setattr(dispatch, "_run_bounded", fail_run)
    with pytest.raises(dispatch.PreflightError) as caught:
        dispatch._probe(["codex"], "workspace-write", [], tmp_path, [(tmp_path, "-C root")], {})
    assert "single line" in str(caught.value) and repr(bad[:20])[1:-1][:5] in str(caught.value)


def test_a_target_path_with_a_cmd_metacharacter_is_refused_only_behind_a_cmd_launcher(tmp_path, monkeypatch):
    odd = tmp_path / "R&D"
    odd.mkdir()
    cmd_prefix = ["cmd", "/c", r"C:\scoop\codex.CMD"]
    monkeypatch.setattr(dispatch, "_run_bounded", lambda *a, **k: pytest.fail("launched"))
    with pytest.raises(dispatch.PreflightError, match="R&D"):
        dispatch._probe(cmd_prefix, "workspace-write", [], tmp_path, [(odd, "-C root")], {})
    # A direct launcher (macOS, Linux) re-parses nothing, so the same path probes fine.
    argv = _captured_probe_argv(monkeypatch, tmp_path, prefix=("codex",), targets=[odd])
    assert str(odd) in argv


# --- Preflight: read-only skips the probe; every probe subprocess is bounded --


def test_a_read_only_dispatch_runs_no_writability_probe(tmp_path, monkeypatch):
    # A read-only unit writes nothing, so a writability probe of its roots is
    # meaningless: it can only refuse the unit or, as observed, hang.
    launches = _launch_recorder(monkeypatch)
    monkeypatch.setattr(dispatch, "_preflight", _REAL_PREFLIGHT)
    monkeypatch.setattr(dispatch, "_probe", lambda *a, **k: pytest.fail("read-only dispatch probed a root"))
    monkeypatch.setattr(dispatch, "_git_dirs", lambda *a, **k: pytest.fail("read-only dispatch ran git"))
    code = dispatch.main(_run_args(tmp_path, _brief(tmp_path), tmp_path / "cache", "--sandbox", "read-only"))
    assert code == 0
    assert len(launches) == 1


def test_a_workspace_write_dispatch_still_probes_its_roots(tmp_path, monkeypatch):
    probes = []
    monkeypatch.setattr(dispatch, "_probe", lambda *a, **k: probes.append(a[3]) or [])
    argv = _exec_argv(tmp_path, "workspace-write")
    assert _REAL_PREFLIGHT(argv, {}, no_commit=True) == []
    assert probes == [tmp_path]


_HANG_SCRIPT = """\
import subprocess, sys, time
# Stands in for cmd.exe -> codex -> python: a child that outlives its parent's kill
# and keeps a heartbeat file growing for as long as it lives.
subprocess.Popen([sys.executable, "-c", (
    "import sys, time\\n"
    "for _ in range(600):\\n"
    "    open(sys.argv[1], 'a').write('x')\\n"
    "    time.sleep(0.1)\\n"
), sys.argv[1]])
time.sleep(30)
"""


def _heartbeat_stops(path: Path) -> bool:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        before = path.stat().st_size
        time.sleep(0.6)
        if path.stat().st_size == before:
            return True
    return False


def test_a_probe_that_exceeds_the_timeout_raises_and_leaves_no_child_alive(tmp_path, monkeypatch):
    heartbeat = tmp_path / "heartbeat"
    heartbeat.write_text("")
    script = tmp_path / "hang.py"
    script.write_text(_HANG_SCRIPT, encoding="utf-8")
    monkeypatch.setattr(dispatch, "_PREFLIGHT_TIMEOUT_S", 2.0)
    # argv = prefix + ["sandbox", ...]; the fake launcher ignores everything after its path
    # except the heartbeat file, so the heartbeat path is the last prefix element.
    prefix = [sys.executable, str(script), str(heartbeat)]
    started = time.monotonic()
    with pytest.raises(dispatch.PreflightError) as caught:
        dispatch._probe(prefix, "workspace-write", [], tmp_path, [(tmp_path, "-C root")], {})
    assert time.monotonic() - started < 20
    message = str(caught.value)
    assert "timed out after 2" in message
    assert "hang.py" in message
    assert heartbeat.stat().st_size > 0, "the grandchild never started, so the test proves nothing"
    assert _heartbeat_stops(heartbeat), "a grandchild of the timed-out probe is still running"


def test_git_dirs_runs_git_under_the_preflight_timeout(tmp_path, monkeypatch):
    seen = {}

    def fake(argv, *, cwd, env, timeout):
        seen["argv"], seen["timeout"] = list(argv), timeout
        return subprocess.CompletedProcess(argv, 128, stdout="", stderr="fatal: not a git repository")

    monkeypatch.setattr(dispatch, "_run_bounded", fake)
    assert dispatch._git_dirs(tmp_path, {}) == []
    assert seen["argv"][0] == "git"
    assert seen["timeout"] == dispatch._PREFLIGHT_TIMEOUT_S
