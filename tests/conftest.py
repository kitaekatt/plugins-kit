"""Shared fixtures for plugins-kit test suite."""

import atexit
import json
import os
import shutil
import sys
import tempfile

import pytest

# Bytecode isolation: give this process a fresh, empty bytecode cache so no run
# can reuse .pyc files written by an earlier run. Python and pytest's
# assertion rewriter both validate a cached .pyc by source mtime (whole seconds)
# plus source size, so a source edited to the same length within the same
# second -- a revert-to-red check does exactly that -- silently runs stale
# bytecode. Both honour sys.pycache_prefix when set at runtime. Under xdist each
# worker imports this file and gets its own directory. An explicit
# PYTHONPYCACHEPREFIX (or -X pycache_prefix) is respected and left in place.
# See docs/reference/testing.md, "Bytecode isolation".
if sys.pycache_prefix is None:
    _PYCACHE_DIR = tempfile.mkdtemp(prefix="plugins-kit-pycache-")
    sys.pycache_prefix = _PYCACHE_DIR
    atexit.register(shutil.rmtree, _PYCACHE_DIR, ignore_errors=True)

BOOTSTRAP_ROOT = os.path.normpath(
    os.path.join(os.path.dirname(__file__), os.pardir, "plugins", "bootstrap")
)

# Resolved at import time, BEFORE any test can monkeypatch HOME, so the guard
# below always targets the developer's REAL settings file regardless of what a
# test does to the environment.
_REAL_USER_SETTINGS = os.path.join(os.path.expanduser("~"), ".claude", "settings.json")

# Same reasoning, and deliberately resolved BOTH ways: on Windows
# expanduser("~") follows USERPROFILE while the writers may follow $HOME, and
# the guard has to watch whichever one a leak actually lands in.
_REAL_RC_FILES = sorted({
    os.path.join(h, name)
    for h in {os.path.expanduser("~"), os.environ.get("HOME") or ""}
    if h and os.path.isdir(h)
    for name in (".bashrc", ".zshrc")
})

# Bound at import time for the same reason, one layer deeper: tests swap
# sys.modules["winreg"] for a fake, and they do it with the SHARED monkeypatch
# fixture -- whose undo runs after the guard's teardown, not before. A plain
# `import winreg` in the guard would therefore get the test's fake and explode
# on its signature. Holding the real module here is immune to that.
try:
    import winreg as _real_winreg
except ImportError:  # non-Windows
    _real_winreg = None


# The three guards below snapshot MACHINE-GLOBAL state (the real settings.json,
# the real shell rc files, HKCU\Environment) -- state that is not redirected by
# the HOME isolation everything else in this suite relies on, and that is
# therefore shared by every pytest-xdist worker process simultaneously.
#
# Running them in N workers at once is wrong in both directions: a genuine leak
# in worker A is seen by all N guards, so N-1 innocent tests fail alongside the
# real culprit; and N processes racing to restore the same file can write back
# bytes another worker has already superseded. Under xdist they therefore run in
# exactly ONE worker.
#
# What that costs, stated plainly rather than glossed: under `-n`, a leak
# originating in gw1..gwN is NOT detected. Leak detection is only complete in a
# serial run. Run the suite serially when the question is "is anything leaking";
# use `-n` for the routine TDD loop, where the guards' job is to catch a leak
# you just introduced in the file you are working on -- which lands in whichever
# worker happens to hold it, so treat `-n` as reduced, not absent, coverage.
#
# These guards cost 0.137ms per test (measured, 2026-08-09), i.e. ~0.6s across
# the full ~4,400-test suite. They are NOT a performance problem and must not be
# weakened for speed -- this gate exists purely for parallel correctness.
_XDIST_WORKER = os.environ.get("PYTEST_XDIST_WORKER")
_GUARDS_ACTIVE = _XDIST_WORKER in (None, "gw0")


def _real_documents_dirs():
    """The developer's REAL Documents directories, resolved at import time.

    Both the registry's ``User Shell Folders\\Personal`` (OneDrive-redirected
    Documents live there) and the plain ``<home>/Documents`` are watched, for
    the same reason _REAL_RC_FILES resolves home both ways.
    """
    dirs = set()
    for h in {os.path.expanduser("~"), os.environ.get("HOME") or ""}:
        if h and os.path.isdir(h):
            dirs.add(os.path.join(h, "Documents"))
    if sys.platform == "win32" and _real_winreg is not None:
        try:
            with _real_winreg.OpenKey(
                _real_winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                value, _type = _real_winreg.QueryValueEx(key, "Personal")
                dirs.add(os.path.expandvars(value))
        except OSError:
            pass
    return sorted(d for d in dirs if os.path.isdir(d))


# PowerShell profiles bootstrap's shell integration may append to (existing
# profiles only, by contract -- this guard is the backstop for that contract).
_REAL_PS_PROFILES = sorted({
    os.path.join(d, sub, "profile.ps1")
    for d in _real_documents_dirs()
    for sub in ("WindowsPowerShell", "PowerShell")
})


@pytest.fixture(autouse=True)
def _skip_shell_integration(monkeypatch):
    """Default-deny bootstrap's interpreter-name persistence and shell hooks.

    Sets ``BOOTSTRAP_SKIP_SHELL_INTEGRATION=1`` (the exact name is
    ``interpreter_env.ISOLATION_ENV``) for every test in every worker. The
    engine's ``_process_interpreter_env`` and ``shell_hook.ensure`` honour it by
    performing no rc-file, PowerShell-profile, or registry mutation and no
    ``BOOTSTRAP_PYTHON`` persistence. An ENVIRONMENT variable rather than a
    monkeypatched Python default, because engine subprocess tests inherit the
    environment and inherit nothing that was monkeypatched in-process.
    A test that exercises persistence opts in with ``monkeypatch.delenv``.
    """
    monkeypatch.setenv("BOOTSTRAP_SKIP_SHELL_INTEGRATION", "1")


@pytest.fixture(autouse=True)
def _isolated_model_overrides(monkeypatch, tmp_path):
    """No test reads the developer's own llm-kit usage policy.

    ``describe()`` and ``discover_seats()`` read ``~/.config/llm-kit/model-overrides.yaml``
    on every call; a file the installed library cannot parse would fail unrelated tests.
    A test that needs a policy sets ``LLM_KIT_MODEL_OVERRIDES_FILE`` itself.
    """
    monkeypatch.setenv("LLM_KIT_MODEL_OVERRIDES_FILE", str(tmp_path / "model-overrides.yaml"))


@pytest.fixture(autouse=True)
def _skip_registry_writes(monkeypatch):
    """Default-deny the Windows registry writer for every test, in every worker.

    Deliberately split out of _guard_real_user_path: that fixture's snapshot is
    gated to a single worker (see above), but this default-deny must stay active
    everywhere, because it is what stops the leak in the first place rather than
    merely detecting it.
    """
    monkeypatch.setenv("BOOTSTRAP_SKIP_REGISTRY", "1")


_BOOTSTRAP_PYTHON_VARS = ("BOOTSTRAP_PYTHON", "BOOTSTRAP_PROJECT_PYTHON")


@pytest.fixture(autouse=True)
def _isolate_bootstrap_python_vars(monkeypatch):
    """Start every test without the engine's interpreter names, and leak none.

    engine._main exports these into os.environ
    (bootstrap_lib.interpreter_env). Tests drive it in-process, so
    without this a value set by one test is inherited by every later test --
    and by every engine subprocess they spawn.

    The explicit pop after the yield is load-bearing: monkeypatch.delenv on a
    name that is absent records nothing to undo, so a value a test sets would
    otherwise survive teardown. This fixture tears down BEFORE monkeypatch
    (it depends on it), so monkeypatch then restores any value the developer's
    shell had exported.
    """
    for name in _BOOTSTRAP_PYTHON_VARS:
        monkeypatch.delenv(name, raising=False)
    yield
    for name in _BOOTSTRAP_PYTHON_VARS:
        os.environ.pop(name, None)


@pytest.fixture(autouse=True)
def _guard_real_user_settings():
    """Regression guard: no test may mutate the real ~/.claude/settings.json.

    A bootstrap engine run that is NOT HOME-isolated discovers the developer's
    real ~/.claude/plugins/installed_plugins.json, iterates the enabled plugins,
    and runs claude-ui-kit's install_statusline.py against the real
    ~/.claude/settings.json -- rewriting its statusLine to a pytest temp path.
    This fixture snapshots the file around every test; if a test changed it, the
    fixture restores the original bytes and fails, so the leak is caught at its
    source instead of silently corrupting the user's live config.
    """
    if not _GUARDS_ACTIVE:
        yield
        return
    try:
        before = open(_REAL_USER_SETTINGS, "rb").read()
    except OSError:
        before = None
    yield
    try:
        after = open(_REAL_USER_SETTINGS, "rb").read()
    except OSError:
        after = None
    if before != after:
        if before is not None:
            with open(_REAL_USER_SETTINGS, "wb") as f:
                f.write(before)
        pytest.fail(
            f"test mutated the real {_REAL_USER_SETTINGS} -- a bootstrap engine "
            f"run was not HOME-isolated and leaked into the developer's home "
            f"(restored). Isolate HOME for every engine invocation in this test."
        )


@pytest.fixture(autouse=True)
def _guard_real_shell_rc():
    """Regression guard: no test may mutate the developer's real shell rc files.

    path_check.add_path_to_shell_config appends `export PATH=...` to ~/.bashrc
    (and ~/.zshrc on macOS). It used to locate them with expanduser("~"), which
    on Windows reads USERPROFILE and ignores HOME -- so every HOME-isolated
    engine test wrote its fixture path_entries into the developer's REAL
    ~/.bashrc. One machine carried three dead exports (/from/user,
    /from/project, /from/local -- straight out of
    test_engine_personal.py::test_priority_project_local_wins) before anyone
    looked.

    The writer now honors $HOME on Windows; this is the backstop that keeps the
    bug from recurring through some other rc writer. Mirrors
    _guard_real_user_settings and _guard_real_user_path: snapshot, restore on
    change, fail at the source.
    """
    if not _GUARDS_ACTIVE:
        yield
        return
    watched = _REAL_RC_FILES + _REAL_PS_PROFILES
    before = {}
    for path in watched:
        try:
            before[path] = open(path, "rb").read()
        except OSError:
            before[path] = None
    yield
    for path in watched:
        try:
            after = open(path, "rb").read()
        except OSError:
            after = None
        if after == before[path]:
            continue
        if before[path] is None:
            os.remove(path)
        else:
            with open(path, "wb") as f:
                f.write(before[path])
        pytest.fail(
            f"test mutated the real {path} -- a shell-rc writer resolved the "
            f"developer's home instead of the test's HOME (restored). On "
            f"Windows expanduser('~') follows USERPROFILE, not HOME: resolve "
            f"the home directory through path_check._home()."
        )


def _read_windows_user_path():
    """(value, type) of HKCU\\Environment Path, or None off Windows / unset."""
    if sys.platform != "win32" or _real_winreg is None:
        return None
    try:
        with _real_winreg.OpenKey(
            _real_winreg.HKEY_CURRENT_USER, "Environment"
        ) as key:
            return _real_winreg.QueryValueEx(key, "Path")
    except OSError:
        return None


def _describe_path_change(before, after):
    """Describe the ordered entry and metadata changes in a registry PATH."""
    before_value = before[0] if before is not None else None
    after_value = after[0] if after is not None else None
    before_entries = [entry for entry in (before_value or "").split(";") if entry]
    after_entries = [entry for entry in (after_value or "").split(";") if entry]
    added = [entry for entry in after_entries if entry not in before_entries]
    removed = [entry for entry in before_entries if entry not in after_entries]

    lines = []
    if before is None and after is not None:
        lines.append("Path value was created.")
    elif before is not None and after is None:
        lines.append("Path value was deleted.")
    elif before is not None and after is not None and before[1] != after[1]:
        lines.append(f"Path value type changed from {before[1]} to {after[1]}.")

    lines.append("ADDED:")
    lines.extend(f"  {entry}" for entry in added)
    if not added:
        lines.append("  (none)")
    lines.append("REMOVED:")
    lines.extend(f"  {entry}" for entry in removed)
    if not removed:
        lines.append("  (none)")
    return "\n".join(lines)


@pytest.fixture(autouse=True)
def _guard_real_user_path():
    """Regression guard: no test may mutate the real Windows User PATH.

    The registry is GLOBAL state -- it ignores the HOME/USERPROFILE redirection
    every other isolation in this suite relies on. So an engine run under a tmp
    HOME still resolves the REAL HKCU\\Environment, and check_path_entry happily
    appends `<tmp_home>\\.local\\share\\python-standalone\\python` to the
    developer's actual PATH. Permanently. Once per run. Those entries are unique
    (a fresh tmp dir each time), so nothing ever collapses them -- one machine
    had accumulated 27 dead pytest paths before this guard existed.

    Two layers, because the first one is only as good as the person who
    remembers it:

      * BOOTSTRAP_SKIP_REGISTRY is set for EVERY test (default-deny), by the
        _skip_registry_writes fixture above -- deliberately a separate fixture so
        it stays active in every xdist worker while the snapshot below does not.
        The writers honor it; the handful of tests that exercise the write path
        delenv it themselves and mock winreg, which still works.
      * The snapshot below is the backstop that makes THIS bug structurally
        unable to recur: it catches a writer that ignores the env var, or a test
        that opts out and forgets to mock winreg. On a leak it restores the
        original value and fails at the source, rather than letting the damage
        silently outlive the run. Under `-n` it runs in one worker only; see the
        _GUARDS_ACTIVE comment above for what that costs.

    Scope, stated plainly so nobody infers more than it delivers: the snapshot
    watches HKCU\\Environment "Path" and nothing else. font_check writes
    HKCU\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Fonts and consults no
    env var, so NEITHER layer covers it -- it is simply not exercised against
    the real registry today (its win32 path is skipped, and install_font's tests
    stub register_fonts out). Widen the snapshot if that ever changes.

    Mirrors _guard_real_user_settings; see its docstring for the same shape
    applied to ~/.claude/settings.json.
    """
    if not _GUARDS_ACTIVE:
        yield
        return
    before = _read_windows_user_path()
    yield
    after = _read_windows_user_path()
    if before == after:
        return
    with _real_winreg.OpenKey(
        _real_winreg.HKEY_CURRENT_USER, "Environment", 0,
        _real_winreg.KEY_READ | _real_winreg.KEY_WRITE,
    ) as key:
        if before is None:
            # There was no Path value at all and the test CREATED one --
            # _add_path_to_windows_registry has its own FileNotFoundError
            # fallback that does exactly that. Restoring here means DELETING
            # it: writing back an empty string would leave behind a value that
            # never existed, which is its own (quieter) form of the leak.
            _real_winreg.DeleteValue(key, "Path")
        else:
            value, value_type = before
            _real_winreg.SetValueEx(key, "Path", 0, value_type, value)
    worker = os.environ.get("PYTEST_XDIST_WORKER") or "main"
    pytest.fail(
        "test mutated the real Windows User PATH (HKCU\\Environment) -- the "
        "registry ignores HOME isolation, so this leaks a permanent, "
        "never-deduplicated entry into the developer's PATH (restored). Set "
        "BOOTSTRAP_SKIP_REGISTRY for any engine invocation in this test, or "
        "mock winreg if the test is exercising the write path itself.\n"
        f"Worker: {worker}\n"
        f"{_describe_path_change(before, after)}\n"
        "Note: under -n, this guard runs only in gw0, so the writer may be a "
        "test running concurrently in another worker; an added entry containing "
        "a pytest tmp path (for example, ...popen-gwN\\test_name0...) names the "
        "writer."
    )


@pytest.fixture
def bootstrap_root():
    """Path to the bootstrap plugin root."""
    return BOOTSTRAP_ROOT


@pytest.fixture
def data_dir(tmp_path):
    """Temporary data directory for bootstrap operations."""
    d = tmp_path / "data"
    d.mkdir()
    return str(d)


@pytest.fixture
def empty_executable_path(tmp_path, monkeypatch):
    """Point PATH at an empty directory for missing-tool branch tests."""
    d = tmp_path / "empty-path"
    d.mkdir()
    monkeypatch.setenv("PATH", str(d))
    return d


@pytest.fixture
def default_p4_config_names(monkeypatch):
    """Clear P4CONFIG so vcs_ignore falls back to its conventional marker names.

    _p4_config_above honours P4CONFIG when it is set -- Perforce's own
    mechanism, and correct in production. A test that writes a `.p4config`
    marker is therefore asserting the FALLBACK list, so it must not inherit a
    P4CONFIG naming some other file: on a machine that exports one, the marker
    the test just wrote is never looked for and the tree reads as no-VCS.
    """
    monkeypatch.delenv("P4CONFIG", raising=False)


@pytest.fixture
def defaults_dir():
    """Path to bootstrap defaults directory."""
    return os.path.join(BOOTSTRAP_ROOT, "defaults")


@pytest.fixture
def manifest_file(tmp_path):
    """Write a bootstrap.json manifest to a temp dir and return its path."""

    def _write(manifest: dict) -> str:
        path = tmp_path / "bootstrap.json"
        path.write_text(json.dumps(manifest))
        return str(path)

    return _write


@pytest.fixture
def fake_plugin_root(tmp_path):
    """Create a fake plugin root directory with optional bootstrap.json."""

    def _create(name="test-plugin", manifest=None):
        root = tmp_path / "plugins" / name
        root.mkdir(parents=True)
        if manifest is not None:
            (root / "bootstrap.json").write_text(json.dumps(manifest))
        return str(root)

    return _create


@pytest.fixture
def fake_registry(tmp_path):
    """Create a fake installed_plugins.json registry."""

    def _create(plugins_dict):
        registry_path = tmp_path / "plugins" / "installed_plugins.json"
        registry_path.parent.mkdir(parents=True, exist_ok=True)
        registry_path.write_text(json.dumps({"plugins": plugins_dict}))
        return str(registry_path)

    return _create
