"""`https_fallback` on a marketplaces[] entry: opt-in SSH-to-HTTPS fallback.

When an add or alwaysUpdate refresh of a GitHub SSH source fails with the SSH
auth cause and `gh` is logged in, the engine sets up the gh credential helper,
adds one owner-scoped insteadOf rewrite to the global git config, and retries
once. No real gh, git or network is used: `_run_tool` is replaced.
"""

import types

import pytest

from bootstrap_lib import engine, marketplace_lifecycle as ml
from bootstrap_lib.marketplace_lifecycle import LifecycleResult

SSH = "git@github.com: Permission denied (publickey).\nfatal: Could not read from remote repository."
HOSTKEY = "Host key verification failed.\nfatal: Could not read from remote repository."
NOT_FOUND = "remote: Repository not found."
NETWORK = "ssh: Could not resolve host github.com"
SOURCE = "git@github.com:acme/gated.git"
KEY = "url.https://github.com/acme/.insteadOf"
OKLINE = ("marketplace gated: SSH unavailable; using HTTPS with the gh login "
          "for github.com/acme/")


class _Ctx:
    def __init__(self, manifest):
        self.manifest = manifest
        self.prefix = ""
        self.project_dir = None
        self.failures, self.actions, self.oks = [], [], []
        self.unusable_marketplaces = set()

    def action(self, message, display=None, detail=None):
        self.actions.append(message)

    def ok(self, message):
        self.oks.append(message)

    def quiet(self, message):
        pass

    def fail(self, entry, display=None, detail=None, **failure):
        self.failures.append(dict(failure, _entry=entry))


class _Tools:
    """Fake gh/git. `config` holds the global insteadOf values per key."""

    def __init__(self, logged_in=True, config=None):
        self.logged_in = logged_in
        self.config = {k: list(v) for k, v in (config or {}).items()}
        self.calls = []

    def __call__(self, args, timeout=60):
        self.calls.append(list(args))
        if args[:3] == ["gh", "auth", "status"]:
            return (0, "ok") if self.logged_in else (1, "not logged in")
        if args[:3] == ["gh", "auth", "setup-git"]:
            return 0, ""
        if args[:2] == ["git", "config"]:
            if "--get-all" in args:
                values = self.config.get(args[-1], [])
                return (0, "\n".join(values)) if values else (1, "")
            if "--add" in args:
                self.config.setdefault(args[-2], []).append(args[-1])
                return 0, ""
        raise AssertionError(f"unexpected call {args}")

    @property
    def wrote_config(self):
        return any("--add" in c for c in self.calls)


def _entry(**extra):
    return {"name": "gated", "source": SOURCE, "https_fallback": True, **extra}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(ml, "_find_claude_cli", lambda: "/usr/local/bin/claude")
    monkeypatch.setattr(ml, "load_pin_markers", lambda: {})
    monkeypatch.setattr(engine, "_pinned_marketplaces_this_run", set())
    monkeypatch.setattr(ml.shutil, "which",
                        lambda name, *a, **k: "/usr/bin/" + name)


def _tools(monkeypatch, **kw):
    tools = _Tools(**kw)
    monkeypatch.setattr(ml, "_run_tool", tools)
    return tools


def _add_outputs(monkeypatch, outputs):
    """add_marketplace fails/succeeds per call; outputs: list of text or None."""
    seq = list(outputs)
    seen = []
    monkeypatch.setattr(ml, "check_marketplace_exists",
                        lambda name: LifecycleResult(False, name, "absent"))

    def add(url, name=""):
        seen.append(url)
        out = seq.pop(0)
        if out is None:
            return LifecycleResult(True, name, "added")
        return ml._cli_failure("add", name, out)

    monkeypatch.setattr(ml, "add_marketplace", add)
    return seen


def _run(manifest_entry):
    ctx = _Ctx({"marketplaces": [manifest_entry]})
    engine._phase_marketplaces(ctx)
    return ctx


class TestAdd:
    def test_ssh_ok_touches_nothing(self, monkeypatch):
        tools = _tools(monkeypatch)
        _add_outputs(monkeypatch, [None])
        ctx = _run(_entry())
        assert tools.calls == [] and not ctx.failures

    @pytest.mark.parametrize("output", [SSH, HOSTKEY])
    def test_ssh_failure_with_gh_retries_over_https(self, monkeypatch, output):
        tools = _tools(monkeypatch)
        seen = _add_outputs(monkeypatch, [output, None])
        ctx = _run(_entry())
        assert not ctx.failures
        assert len(seen) == 2
        assert ["gh", "auth", "setup-git", "--hostname", "github.com"] in tools.calls
        assert tools.config == {KEY: ["git@github.com:acme/"]}
        assert OKLINE in ctx.actions
        assert any("added" in a for a in ctx.actions)

    def test_ssh_url_style_gets_ssh_prefix(self, monkeypatch):
        tools = _tools(monkeypatch)
        _add_outputs(monkeypatch, [SSH, None])
        _run(_entry(source="ssh://git@github.com/acme/gated"))
        assert tools.config == {KEY: ["ssh://git@github.com/acme/"]}

    def test_existing_rewrite_not_duplicated(self, monkeypatch):
        tools = _tools(monkeypatch, config={KEY: ["git@github.com:acme/"]})
        _add_outputs(monkeypatch, [SSH, None])
        ctx = _run(_entry())
        assert not ctx.failures
        assert not tools.wrote_config
        assert tools.config[KEY] == ["git@github.com:acme/"]

    def test_other_value_is_kept_and_ours_added(self, monkeypatch):
        tools = _tools(monkeypatch, config={KEY: ["ssh://git@github.com/acme/"]})
        _add_outputs(monkeypatch, [SSH, None])
        _run(_entry())
        assert tools.config[KEY] == ["ssh://git@github.com/acme/",
                                     "git@github.com:acme/"]

    def test_gh_not_logged_in_is_plain_failure_with_auth_help(self, monkeypatch):
        tools = _tools(monkeypatch, logged_in=False)
        seen = _add_outputs(monkeypatch, [SSH])
        ctx = _run(_entry(auth_help="run /git-setup"))
        (failure,) = ctx.failures
        assert "run /git-setup" in failure["message"]
        assert len(seen) == 1 and not tools.wrote_config
        assert all(c[:3] != ["gh", "auth", "setup-git"] for c in tools.calls)

    def test_gh_missing_is_plain_failure(self, monkeypatch):
        tools = _tools(monkeypatch)
        monkeypatch.setattr(ml.shutil, "which", lambda *a, **k: None)
        seen = _add_outputs(monkeypatch, [SSH])
        ctx = _run(_entry(auth_help="run /git-setup"))
        (failure,) = ctx.failures
        assert "run /git-setup" in failure["message"]
        assert len(seen) == 1 and tools.calls == []

    def test_retry_failure_reports_the_failure_once(self, monkeypatch):
        _tools(monkeypatch)
        seen = _add_outputs(monkeypatch, [SSH, SSH])
        ctx = _run(_entry(auth_help="run /git-setup"))
        assert len(seen) == 2 and len(ctx.failures) == 1
        assert "run /git-setup" in ctx.failures[0]["message"]
        assert OKLINE not in ctx.actions

    @pytest.mark.parametrize("output", [NOT_FOUND, NETWORK])
    def test_other_causes_change_nothing(self, monkeypatch, output):
        tools = _tools(monkeypatch)
        seen = _add_outputs(monkeypatch, [output])
        ctx = _run(_entry())
        assert len(ctx.failures) == 1 and len(seen) == 1 and tools.calls == []

    @pytest.mark.parametrize("extra", [{"https_fallback": False}, {"https_fallback": None}])
    def test_field_false_or_absent_changes_nothing(self, monkeypatch, extra):
        tools = _tools(monkeypatch)
        _add_outputs(monkeypatch, [SSH])
        ctx = _run(_entry(**extra))
        assert len(ctx.failures) == 1 and tools.calls == []

    def test_field_absent_changes_nothing(self, monkeypatch):
        tools = _tools(monkeypatch)
        _add_outputs(monkeypatch, [SSH])
        entry = _entry()
        del entry["https_fallback"]
        ctx = _run(entry)
        assert len(ctx.failures) == 1 and tools.calls == []

    @pytest.mark.parametrize("source", [
        "https://github.com/acme/gated.git",
        "git@gitlab.com:acme/gated.git",
        "git@github.com:gated.git",
    ])
    def test_non_github_ssh_source_changes_nothing(self, monkeypatch, source):
        tools = _tools(monkeypatch)
        seen = _add_outputs(monkeypatch, [SSH])
        ctx = _run(_entry(source=source))
        assert len(ctx.failures) == 1 and len(seen) == 1 and tools.calls == []

    def test_pinned_add_path_also_falls_back(self, monkeypatch):
        tools = _tools(monkeypatch)
        seen = _add_outputs(monkeypatch, [SSH, None])
        monkeypatch.setattr(ml, "apply_marketplace_pin",
                            lambda name, pin: types.SimpleNamespace(
                                passed=True, status="pinned", sha="abcdef0123"))
        ctx = _run(_entry(pin="v1"))
        assert not ctx.failures and len(seen) == 2
        assert tools.config == {KEY: ["git@github.com:acme/"]}


class TestRefresh:
    def _run(self, monkeypatch, outputs, **kw):
        tools = _tools(monkeypatch, **kw)
        seq = list(outputs)
        monkeypatch.setattr(ml, "check_marketplace_exists",
                            lambda name: LifecycleResult(True, name, "ok"))
        monkeypatch.setattr(ml, "check_marketplace_current",
                            lambda name: LifecycleResult(False, name, "stale"))
        calls = []

        def update(name=""):
            calls.append(name)
            out = seq.pop(0)
            if out is None:
                return LifecycleResult(True, name, "updated")
            return ml._cli_failure("update", name, out)

        monkeypatch.setattr(ml, "update_marketplace", update)
        ctx = _run(_entry(alwaysUpdate=True, auth_help="run /git-setup"))
        return ctx, tools, calls

    def test_refresh_falls_back_and_retries(self, monkeypatch):
        ctx, tools, calls = self._run(monkeypatch, [SSH, None])
        assert not ctx.failures and len(calls) == 2
        assert tools.config == {KEY: ["git@github.com:acme/"]}
        assert OKLINE in ctx.actions
        assert any("updated (alwaysUpdate)" in o for o in ctx.oks)

    def test_refresh_without_gh_login_is_plain_failure(self, monkeypatch):
        ctx, tools, calls = self._run(monkeypatch, [SSH], logged_in=False)
        (failure,) = ctx.failures
        assert "run /git-setup" in failure["message"]
        assert len(calls) == 1 and not tools.wrote_config

    def test_refresh_non_ssh_cause_changes_nothing(self, monkeypatch):
        ctx, tools, calls = self._run(monkeypatch, [NETWORK])
        assert len(ctx.failures) == 1 and tools.calls == []


class TestSourceParsing:
    @pytest.mark.parametrize("source,expected", [
        ("git@github.com:SpryFox/spryfox-plugins.git",
         ("SpryFox", "git@github.com:SpryFox/")),
        ("git@github.com:acme/x", ("acme", "git@github.com:acme/")),
        ("ssh://git@github.com/acme/x.git", ("acme", "ssh://git@github.com/acme/")),
        ("https://github.com/acme/x.git", None),
        ("git@github.com:acme/sub/x.git", None),
        ("", None),
        (None, None),
    ])
    def test_github_ssh_source(self, source, expected):
        assert ml.github_ssh_source(source) == expected


class TestUnpinRefresh:
    def test_unpin_update_falls_back_and_retries(self, monkeypatch):
        tools = _tools(monkeypatch)
        monkeypatch.setattr(ml, "load_pin_markers", lambda: {"gated": {}})
        monkeypatch.setattr(ml, "release_marketplace_pin",
                            lambda name: LifecycleResult(True, name, "released"))
        seq = [SSH, None]
        calls = []

        def update(name=""):
            calls.append(name)
            out = seq.pop(0)
            if out is None:
                return LifecycleResult(True, name, "updated")
            return ml._cli_failure("update", name, out)

        monkeypatch.setattr(ml, "update_marketplace", update)
        ctx = _run(_entry(auth_help="run /git-setup"))
        assert not ctx.failures and len(calls) == 2
        assert tools.config == {KEY: ["git@github.com:acme/"]}
        assert OKLINE in ctx.actions
