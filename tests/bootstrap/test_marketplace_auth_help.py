"""`auth_help` on a marketplaces[] entry: a hint appended to access failures.

A private marketplace the user cannot reach reports "add failed (...)" with no
hint at the project's own remedy. The optional per-entry `auth_help` string is
appended to the failure the user and agent see -- only when the cause is an
access cause (SSH auth, authentication failed, repository not found).
"""

import pytest

from bootstrap_lib import engine, marketplace_lifecycle
from bootstrap_lib.marketplace_lifecycle import LifecycleResult

HELP = "run /git-setup"
SSH = "git@github.com: Permission denied (publickey).\nfatal: Could not read from remote repository."
NOT_FOUND = "remote: Repository not found.\nfatal: repository 'https://github.com/acme/x.git/' not found"
AUTH = "fatal: Authentication failed for 'https://github.com/acme/x.git/'"
NETWORK = "ssh: Could not resolve host github.com"
DISK = "no space left on device"


class _Ctx:
    def __init__(self, manifest):
        self.manifest = manifest
        self.prefix = ""
        self.project_dir = None
        self.failures = []
        self.actions = []
        self.unusable_marketplaces = set()

    def action(self, message, display=None, detail=None):
        self.actions.append(message)

    def ok(self, message):
        pass

    def quiet(self, message):
        pass

    def fail(self, entry, display=None, detail=None, **failure):
        self.failures.append(dict(failure, _entry=entry))


def _entry(**extra):
    return {"name": "gated", "source": "git@github.com:acme/gated.git", **extra}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(marketplace_lifecycle, "_find_claude_cli",
                        lambda: "/usr/local/bin/claude")
    monkeypatch.setattr(marketplace_lifecycle, "load_pin_markers", lambda: {})
    monkeypatch.setattr(engine, "_pinned_marketplaces_this_run", set())


def _stub_add(monkeypatch, output):
    monkeypatch.setattr(marketplace_lifecycle, "check_marketplace_exists",
                        lambda name: LifecycleResult(False, name, "absent"))
    monkeypatch.setattr(
        marketplace_lifecycle, "add_marketplace",
        lambda url, name="": marketplace_lifecycle._cli_failure("add", name, output))


def _texts(failure):
    return [failure["_entry"], failure["message"],
            failure["user_msg"], failure["agent_msg"]]


class TestAddFailures:
    @pytest.mark.parametrize("output", [SSH, NOT_FOUND, AUTH])
    def test_access_failure_gets_the_hint_everywhere(self, monkeypatch, output):
        _stub_add(monkeypatch, output)
        ctx = _Ctx({"marketplaces": [_entry(auth_help=HELP)]})
        engine._phase_marketplaces(ctx)
        (failure,) = ctx.failures
        for text in _texts(failure):
            assert HELP in text

    @pytest.mark.parametrize("output", [NETWORK, DISK])
    def test_other_causes_get_no_hint(self, monkeypatch, output):
        _stub_add(monkeypatch, output)
        ctx = _Ctx({"marketplaces": [_entry(auth_help=HELP)]})
        engine._phase_marketplaces(ctx)
        (failure,) = ctx.failures
        for text in _texts(failure):
            assert HELP not in text

    def test_no_field_means_no_change(self, monkeypatch):
        _stub_add(monkeypatch, SSH)
        ctx = _Ctx({"marketplaces": [_entry()]})
        engine._phase_marketplaces(ctx)
        (failure,) = ctx.failures
        for text in _texts(failure):
            assert "run /" not in text

    def test_pinned_add_path_also_gets_the_hint(self, monkeypatch):
        _stub_add(monkeypatch, SSH)
        ctx = _Ctx({"marketplaces": [_entry(auth_help=HELP, pin="v1")]})
        engine._phase_marketplaces(ctx)
        (failure,) = ctx.failures
        assert HELP in failure["message"]


class TestRefreshFailures:
    def _run(self, monkeypatch, output):
        monkeypatch.setattr(marketplace_lifecycle, "check_marketplace_exists",
                            lambda name: LifecycleResult(True, name, "ok"))
        monkeypatch.setattr(marketplace_lifecycle, "check_marketplace_current",
                            lambda name: LifecycleResult(False, name, "stale"))
        monkeypatch.setattr(
            marketplace_lifecycle, "update_marketplace",
            lambda name="": marketplace_lifecycle._cli_failure("update", name, output))
        ctx = _Ctx({"marketplaces": [_entry(auth_help=HELP, alwaysUpdate=True)]})
        engine._phase_marketplaces(ctx)
        return ctx

    def test_access_failure_on_refresh_gets_the_hint(self, monkeypatch):
        (failure,) = self._run(monkeypatch, SSH).failures
        assert HELP in failure["message"]

    def test_network_failure_on_refresh_gets_none(self, monkeypatch):
        (failure,) = self._run(monkeypatch, NETWORK).failures
        assert HELP not in failure["message"]
