"""The `bootstrap` CLI lever (plugins/bootstrap/scripts/bootstrap_cli.py).

Two contracts, and they are the reason this lever exists at all:

1. Asking "is a pass running?" must be READ-ONLY. A status probe that
   acquired the lock -- even briefly -- would clear a stale one and could make
   a genuine launcher stand down, so the probe reads the lock and never
   touches it.
2. `run` launches the hooks' own engine pass for the working directory. It
   must refuse a running pass, whose project scope may differ.
"""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from bootstrap_lib import proc_lock
from bootstrap_lib.records import EVENTS_FILENAME, WATCH_FILENAME, PassRecorder

SCRIPTS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "plugins", "bootstrap", "scripts",
)


def _load_cli():
    """Load the lever by path -- its dir is deliberately not on pythonpath."""
    spec = importlib.util.spec_from_file_location(
        "bootstrap_cli", os.path.join(SCRIPTS, "bootstrap_cli.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cli = _load_cli()


# --------------------------------------------------------------------------
# lock_holder: the read-only probe
# --------------------------------------------------------------------------

class TestLockHolder:

    def test_no_lock_file_reads_as_not_running(self, tmp_path):
        assert proc_lock.lock_holder(str(tmp_path)) is None

    def test_live_holder_is_reported_without_disturbing_the_lock(self, tmp_path):
        data_dir = str(tmp_path)
        with proc_lock.engine_lock(data_dir) as acquired:
            assert acquired
            info = proc_lock.lock_holder(data_dir)
            assert info is not None
            assert info["pid"] == os.getpid()
            # The probe must leave the lock exactly as it found it: a second
            # launcher still has to stand down afterwards.
            with proc_lock.engine_lock(data_dir) as second:
                assert second is False
            assert proc_lock.lock_holder(data_dir)["pid"] == os.getpid()

    def test_dead_holder_reads_as_not_running(self, tmp_path):
        lock = tmp_path / proc_lock.LOCK_FILENAME
        lock.write_text("%d\n%f\n" % (0x7FFFFFFF, time.time()))
        # A PID that cannot be alive must not wedge the CLI into reporting a
        # phantom pass -- the same staleness rule _try_acquire applies.
        assert proc_lock.lock_holder(str(tmp_path)) is None

    def test_live_pid_with_aged_lock_reads_as_not_running(self, tmp_path):
        """PID reuse: a recycled number must not wedge the report forever."""
        lock = tmp_path / proc_lock.LOCK_FILENAME
        stamp = time.time() - (proc_lock._STALE_AGE_SECONDS + 60)
        lock.write_text("%d\n%f\n" % (os.getpid(), stamp))
        os.utime(str(lock), (stamp, stamp))
        assert proc_lock.lock_holder(str(tmp_path)) is None

    def test_polling_the_lock_does_not_wedge_its_release(self, tmp_path):
        """A reader must never prevent the holder from releasing.

        On Windows an open handle makes the holder's release rename fail with
        a sharing violation. Giving up there leaves an ownerless lock file on
        disk, which is honored until the six-hour stale ceiling -- every
        bootstrap pass on the machine stands down until then. Observed
        directly: a tail polling lock_holder several times a second wedged the
        very pass it was watching.
        """
        data_dir = str(tmp_path)
        stop = threading.Event()

        def poll():
            while not stop.is_set():
                proc_lock.lock_holder(data_dir)

        reader = threading.Thread(target=poll)
        reader.start()
        try:
            for _ in range(40):
                with proc_lock.engine_lock(data_dir) as acquired:
                    assert acquired
                assert proc_lock.lock_holder(data_dir) is None, (
                    "the lock survived its holder while a reader was polling"
                )
        finally:
            stop.set()
            reader.join()

    def test_unparseable_lock_is_in_flight_then_stale(self, tmp_path):
        lock = tmp_path / proc_lock.LOCK_FILENAME
        lock.write_text("")
        info = proc_lock.lock_holder(str(tmp_path))
        assert info is not None and info["pid"] is None  # mid-claim
        aged = time.time() - (proc_lock._EMPTY_LOCK_GRACE_SECONDS + 5)
        os.utime(str(lock), (aged, aged))
        assert proc_lock.lock_holder(str(tmp_path)) is None


# --------------------------------------------------------------------------
# status
# --------------------------------------------------------------------------

class TestStatus:

    @pytest.fixture
    def data_root(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        monkeypatch.delenv("BOOTSTRAP_MARKETPLACE", raising=False)
        (tmp_path / "mkt-a" / "bootstrap").mkdir(parents=True)
        return tmp_path

    def test_reports_idle(self, data_root, capsys):
        assert cli.cmd_status(_args(json=False)) == 0
        assert "no bootstrap pass is running" in capsys.readouterr().out

    def test_reports_running_and_then_waits_for_it(
            self, data_root, monkeypatch, capsys):
        """The bare command BLOCKS on a running pass -- the whole point.

        Answering "yes, one is running" and exiting leaves the asker to poll
        by hand, and strands them a second before the pass they care about
        finishes.
        """
        followed = []
        monkeypatch.setattr(cli, "follow", lambda d: followed.append(d) or 0)
        with proc_lock.engine_lock(str(data_root / "mkt-a" / "bootstrap")):
            assert cli.cmd_status(_args(json=False)) == 0
        out = capsys.readouterr().out
        assert "RUNNING" in out and str(os.getpid()) in out
        assert followed == [str(data_root / "mkt-a" / "bootstrap")]

    def test_idle_does_not_block(self, data_root, monkeypatch, capsys):
        monkeypatch.setattr(cli, "follow", lambda d: pytest.fail(
            "nothing is running; there is nothing to wait for"))
        assert cli.cmd_status(_args(json=False)) == 0
        capsys.readouterr()

    def test_json_never_blocks(self, data_root, monkeypatch, capsys):
        """The scripting form must return even while a pass is in flight."""
        monkeypatch.setattr(cli, "follow", lambda d: pytest.fail(
            "--json is the non-blocking probe"))
        with proc_lock.engine_lock(str(data_root / "mkt-a" / "bootstrap")):
            assert cli.cmd_status(_args(json=True)) == 0
        assert json.loads(capsys.readouterr().out)[0]["running"] is True

    def test_several_running_marketplaces_are_not_interleaved(
            self, data_root, monkeypatch, capsys):
        (data_root / "mkt-b" / "bootstrap").mkdir(parents=True)
        monkeypatch.setattr(cli, "follow", lambda d: pytest.fail(
            "two engines' lines would be attributed to the wrong one"))
        with proc_lock.engine_lock(str(data_root / "mkt-a" / "bootstrap")):
            with proc_lock.engine_lock(str(data_root / "mkt-b" / "bootstrap")):
                assert cli.cmd_status(_args(json=False)) == 0
        assert "BOOTSTRAP_MARKETPLACE" in capsys.readouterr().out

    def test_json_is_machine_readable(self, data_root, capsys):
        assert cli.cmd_status(_args(json=True)) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload == [{"marketplace": "mkt-a", "running": False}]

    def test_idle_still_exits_zero(self, data_root, capsys):
        """Both answers are correct answers; neither is an error."""
        assert cli.cmd_status(_args(json=True)) == 0
        capsys.readouterr()

    def test_every_marketplace_is_reported(self, data_root, capsys):
        (data_root / "mkt-b" / "bootstrap").mkdir(parents=True)
        cli.cmd_status(_args(json=True))
        payload = json.loads(capsys.readouterr().out)
        assert {r["marketplace"] for r in payload} == {"mkt-a", "mkt-b"}

    def test_prints_the_running_interpreter(self, data_root, capsys):
        """D3, discoverability channel 7: `bootstrap status` names the
        interpreter THIS lever runs under, so an author reading its output can
        tell which Python answered "no bootstrap pass is running"."""
        assert cli.cmd_status(_args(json=False)) == 0
        out = capsys.readouterr().out
        expected = (sys.executable.replace("\\", "/")
                    if os.name == "nt" else sys.executable)
        assert ("BOOTSTRAP_PYTHON=%s" % expected) in out


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------

class TestRun:

    @pytest.fixture(autouse=True)
    def no_real_data_root(self, tmp_path_factory, monkeypatch):
        """Belt and braces for the leak the fixture above describes.

        Every test in this class gets a redirected data root by default, so
        forgetting one cannot write into the developer's real
        ~/.claude/plugins/data. A test that wants its own still sets it.
        """
        monkeypatch.setenv(
            "CLAUDE_BOOTSTRAP_DATA_ROOT",
            str(tmp_path_factory.mktemp("default-data-root")))

    def _held_lock_run(self, tmp_path, monkeypatch, release_after):
        """Run `bootstrap run` while another pass holds the lock.

        The holder releases after `release_after` seconds (None: never).
        Returns (exit code, launches); each launch records whether the lock was held.
        """
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        monkeypatch.setenv("BOOTSTRAP_MARKETPLACE", "mkt-a")
        data_dir = tmp_path / "mkt-a" / "bootstrap"
        data_dir.mkdir(parents=True)
        monkeypatch.setattr(cli, "find_plugin_root", lambda m, f="": "/plug")
        monkeypatch.setattr(cli, "follow", lambda d: pytest.fail("attached"))
        monkeypatch.setattr(cli, "LOCK_CHECK_INTERVAL", 0.05)
        monkeypatch.setattr(cli, "FINAL_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(cli, "POLL_INTERVAL", 0.0)
        monkeypatch.setattr(cli, "RUN_WAIT_SECONDS", 0.5 if release_after is None else 30.0)
        launches = []

        def fake_popen(cmd, **kw):
            launches.append(proc_lock.lock_holder(str(data_dir)) is not None)
            return _ExitedProcess()

        monkeypatch.setattr(cli.subprocess, "Popen", fake_popen)
        acquired, release = threading.Event(), threading.Event()

        def hold():
            with proc_lock.engine_lock(str(data_dir)):
                acquired.set()
                release.wait(release_after if release_after is not None else 5)

        holder_thread = threading.Thread(target=hold)
        holder_thread.start()
        acquired.wait(5)
        try:
            rc = cli.cmd_run(_args(plugin_root="", forward=[]))
        finally:
            release.set()
            holder_thread.join(5)
        return rc, launches

    def test_waits_for_a_running_pass_then_runs_its_own(
            self, tmp_path, monkeypatch, capsys):
        """A held lock means wait, not fail: worktree setup ran into a
        SessionStart pass and failed with exit 2 (user, 2026-11-23: "If
        bootstrap is blocked it should wait for it to free up")."""
        rc, launches = self._held_lock_run(tmp_path, monkeypatch, release_after=0.3)
        assert rc == 0
        assert launches == [False], "one own pass, started only after the lock cleared"
        assert "waiting" in capsys.readouterr().err

    def test_gives_up_loudly_when_the_pass_never_finishes(
            self, tmp_path, monkeypatch, capsys):
        rc, launches = self._held_lock_run(tmp_path, monkeypatch, release_after=None)
        assert rc == 2
        assert launches == [], "a second engine must never be spawned beside a live one"
        assert "still running after" in capsys.readouterr().err

    def test_engine_flags_pass_through(self, tmp_path, monkeypatch, capsys):
        """`bootstrap run --verbose` is the spelling the help advertises.

        Neither nargs="*" nor argparse.REMAINDER carries a LEADING dash-token
        into a subparser's first positional, so this exact invocation once
        died with "unrecognized arguments: --verbose".
        """
        # REDIRECT THE DATA ROOT, always. `run` now creates the watch marker
        # (and its parent directory) rather than only reading, so a test that
        # names a marketplace without redirecting the root writes into the
        # developer's real ~/.claude/plugins/data.
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        monkeypatch.setattr(cli, "marketplaces", lambda: ["mkt-a"])
        monkeypatch.setattr(cli, "holder", lambda d: None)
        monkeypatch.setattr(cli, "find_plugin_root", lambda m, f="": "/plug")
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            seen["stdin"] = kw.get("stdin")
            return _ExitedProcess()

        monkeypatch.setattr(cli.subprocess, "Popen", fake_run)
        monkeypatch.setattr(cli, "FINAL_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(cli, "POLL_INTERVAL", 0.0)
        monkeypatch.delenv("BOOTSTRAP_PYTHON", raising=False)
        assert cli.main(["run", "--verbose"]) == 0
        capsys.readouterr()
        cmd = seen["cmd"]
        assert cmd[-3:] == ["--console", "--exit-status", "--verbose"]
        # The hooks' own entry point, under the interpreter codex-hook uses.
        assert cmd[0] == cli._bootstrap_engine_python()
        assert os.path.normpath(cmd[1]) == os.path.normpath(
            "/plug/engine/bootstrap_engine.py")
        assert cmd[cmd.index("--project-dir") + 1] == os.getcwd()
        assert cmd[cmd.index("--project-key") + 1] == "_global_"
        assert "--console" in cmd and "--exit-status" in cmd
        # A pass's commands must never read the caller's terminal.
        assert seen["stdin"] is cli.subprocess.DEVNULL

    def _captured_run_cmd(self, tmp_path, monkeypatch, capsys, argv):
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        monkeypatch.setattr(cli, "marketplaces", lambda: ["mkt-a"])
        monkeypatch.setattr(cli, "holder", lambda d: None)
        monkeypatch.setattr(cli, "find_plugin_root", lambda m, f="": "/plug")
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            return _ExitedProcess()

        monkeypatch.setattr(cli.subprocess, "Popen", fake_run)
        monkeypatch.setattr(cli, "FINAL_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(cli, "POLL_INTERVAL", 0.0)
        assert cli.main(argv) == 0
        out = capsys.readouterr().out
        return seen["cmd"], out

    def test_project_only_reaches_the_engine_as_the_project_run_kind(
            self, tmp_path, monkeypatch, capsys):
        cmd, out = self._captured_run_cmd(
            tmp_path, monkeypatch, capsys, ["run", "--project-only", "--verbose"])
        assert cmd[cmd.index("--run-kind") + 1] == "project"
        # Pass-through flags still reach the engine beside the new flag.
        assert "--verbose" in cmd
        assert "--console" in cmd and "--exit-status" in cmd
        assert "--project-only" not in cmd
        # Only the project layers are named as candidates.
        assert str(Path.home() / ".claude" / "bootstrap.json") not in out
        assert "Project-only pass" in out

    def test_a_plain_run_names_no_run_kind(self, tmp_path, monkeypatch, capsys):
        cmd, _out = self._captured_run_cmd(tmp_path, monkeypatch, capsys, ["run"])
        assert "--run-kind" not in cmd

    def test_unknown_flag_without_run_is_still_an_error(self, capsys):
        with pytest.raises(SystemExit):
            cli.main(["--nonsense"])
        assert "unrecognized" in capsys.readouterr().err

    def test_losing_the_lock_race_waits_for_the_winner_then_runs(
            self, tmp_path, monkeypatch, capsys):
        """The up-front lock check is not the last word.

        Another launcher can take the lock after the up-front check, so the
        engine we launched stands down with exit 2. `run` waits for the
        winner and launches its own pass again; it never attaches.
        """
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        monkeypatch.setenv("BOOTSTRAP_MARKETPLACE", "mkt-a")
        data_dir = tmp_path / "mkt-a" / "bootstrap"
        data_dir.mkdir(parents=True)
        monkeypatch.setattr(cli, "find_plugin_root", lambda m, f="": "/plug")
        monkeypatch.setattr(cli, "follow", lambda d: pytest.fail("attached"))

        monkeypatch.setattr(cli, "FINAL_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(cli, "POLL_INTERVAL", 0.0)
        monkeypatch.setattr(cli, "LOCK_CHECK_INTERVAL", 0.05)
        launches = []
        winner = proc_lock.engine_lock(str(data_dir))

        def racing_engine(cmd, **kw):
            process = _ExitedProcess()
            launches.append(proc_lock.lock_holder(str(data_dir)) is not None)
            if len(launches) == 1:
                # Stand in for the launcher that won: it holds the lock by
                # the time the engine we launched has given up, and finishes
                # a moment later.
                assert winner.__enter__() is True
                threading.Timer(0.2, winner.__exit__, (None, None, None)).start()
                process.returncode = 2
            return process

        monkeypatch.setattr(cli.subprocess, "Popen", racing_engine)
        assert cli.cmd_run(_args(plugin_root="", forward=[])) == 0
        assert launches == [False, False], "relaunched only after the winner finished"
        capsys.readouterr()

    def test_an_engine_exit_2_with_no_lock_held_is_returned_once(
            self, tmp_path, monkeypatch, capsys):
        """Exit 2 is also a usage error (a bad forwarded flag), not only a
        stand-down: with no other pass holding the lock, run returns it
        instead of relaunching."""
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        monkeypatch.setenv("BOOTSTRAP_MARKETPLACE", "mkt-a")
        (tmp_path / "mkt-a" / "bootstrap").mkdir(parents=True)
        monkeypatch.setattr(cli, "find_plugin_root", lambda m, f="": "/plug")
        monkeypatch.setattr(cli, "FINAL_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(cli, "POLL_INTERVAL", 0.0)
        launches = []

        def usage_error(cmd, **kw):
            launches.append(cmd)
            if len(launches) > 3:
                pytest.fail("relaunched a usage error")
            process = _ExitedProcess()
            process.returncode = 2
            return process

        monkeypatch.setattr(cli.subprocess, "Popen", usage_error)
        assert cli.cmd_run(_args(plugin_root="", forward=["--bogus"])) == 2
        assert len(launches) == 1
        capsys.readouterr()

    def test_streams_the_pass_it_launched(
            self, tmp_path, monkeypatch, capsys):
        """A launched pass must stream too, not only an attached one.

        The console engine prints its verdict and its failures and nothing
        else, so a clean three-minute pass showed five lines of shell preamble
        and exited -- indistinguishable, from the terminal, from bootstrap
        having done nothing.
        """
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        monkeypatch.setenv("BOOTSTRAP_MARKETPLACE", "mkt-a")
        data_dir = tmp_path / "mkt-a" / "bootstrap"
        data_dir.mkdir(parents=True)
        events = data_dir / EVENTS_FILENAME
        events.write_text(_event(seq=0, text="from an earlier pass") + "\n")
        monkeypatch.setattr(cli, "find_plugin_root", lambda m, f="": "/plug")
        monkeypatch.setattr(cli, "FINAL_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(cli, "POLL_INTERVAL", 0.0)

        def engine_that_records(cmd, **kw):
            with open(str(events), "a") as f:
                f.write(_event(seq=1, text="uv: ok") + "\n")
                f.write(json.dumps({"kind": "emit", "pass": "p1",
                                    "system_message": "the verdict"}) + "\n")
            return _ExitedProcess()

        monkeypatch.setattr(cli.subprocess, "Popen", engine_that_records)
        assert cli.cmd_run(_args(plugin_root="", forward=[])) == 0
        out = capsys.readouterr().out
        assert "uv: ok" in out
        assert "from an earlier pass" not in out
        # The child prints the verdict to this same terminal; printing it
        # again from the event stream would double it.
        assert "the verdict" not in out

    def test_refuses_to_guess_between_marketplaces(
            self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path))
        monkeypatch.delenv("BOOTSTRAP_MARKETPLACE", raising=False)
        for name in ("mkt-a", "mkt-b"):
            (tmp_path / name / "bootstrap").mkdir(parents=True)
        assert cli.cmd_run(_args(plugin_root="", forward=[])) == 2
        assert "BOOTSTRAP_MARKETPLACE" in capsys.readouterr().err


# --------------------------------------------------------------------------
# follow / rendering
# --------------------------------------------------------------------------

class TestPluginRootResolution:

    def test_explicit_override_outranks_the_installed_cache(
            self, tmp_path, monkeypatch):
        """Otherwise `run` silently launches the installed engine.

        Observed: with BOOTSTRAP_PLUGIN_ROOT pointing at a dev checkout, the
        pass ran the cached version's wrapper while reporting the dev tree's
        name -- so a fix under test never executed and the run looked like it
        had.
        """
        root = tmp_path / "devtree"
        (root / "hooks" / "sessionstart").mkdir(parents=True)
        (root / "hooks" / "sessionstart" / "session-bootstrap.sh").write_text("")
        monkeypatch.setenv("BOOTSTRAP_PLUGIN_ROOT", str(root))
        assert cli.find_plugin_root("plugins-kit") == str(root)

    def test_a_bogus_override_falls_back_to_discovery(
            self, tmp_path, monkeypatch):
        """An override naming no plugin tree must not disable resolution."""
        bogus = tmp_path / "nope"
        monkeypatch.setenv("BOOTSTRAP_PLUGIN_ROOT", str(bogus))
        fallback = tmp_path / "fallback"
        (fallback / "hooks" / "sessionstart").mkdir(parents=True)
        (fallback / "hooks" / "sessionstart" / "session-bootstrap.sh").write_text("")
        # Resolution continues: whatever comes back is a real plugin tree
        # (this machine's installed cache, or the supplied fallback), never
        # the path that does not exist.
        resolved = cli.find_plugin_root("plugins-kit", str(fallback))
        assert resolved != str(bogus)
        assert cli._is_plugin_root(resolved)

    def test_versions_sort_numerically(self):
        """0.98.1 must not outrank 0.104.0 -- that runs a superseded engine."""
        assert cli._version_key("0.104.0") > cli._version_key("0.98.1")


class TestFollow:

    def test_streams_a_running_pass_until_its_lock_clears(
            self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(cli, "FINAL_GRACE_SECONDS", 0.2)
        monkeypatch.setattr(cli, "POLL_INTERVAL", 0.02)
        data_dir = str(tmp_path)
        events = tmp_path / EVENTS_FILENAME
        # Output that predates the attach belongs to an earlier pass and must
        # not be replayed.
        events.write_text(_event(seq=0, text="from a previous pass") + "\n")

        released = threading.Event()

        holding = threading.Event()
        watch = tmp_path / WATCH_FILENAME

        def hold():
            with proc_lock.engine_lock(data_dir):
                holding.set()
                # The watch marker is follow()'s attach, observably: it writes
                # it before recording its start offset. Waiting on it (rather
                # than on a sleep sized for an idle machine) is what makes the
                # assertion below about STREAMING and not about a replay of
                # the file's existing tail.
                _poll_until(watch.exists)
                with open(str(events), "a") as f:
                    f.write(_event(seq=1, text="uv: ok") + "\n")
                    f.flush()
            released.set()

        worker = threading.Thread(target=hold)
        worker.start()
        assert holding.wait(10.0), "worker never acquired the lock"
        assert cli.follow(data_dir) == 0
        worker.join()
        assert released.is_set()

        out = capsys.readouterr().out
        assert "uv: ok" in out
        assert "from a previous pass" not in out
        assert "finished" in out

    def test_watch_marker_is_removed_afterwards(self, tmp_path, monkeypatch):
        monkeypatch.setattr(cli, "FINAL_GRACE_SECONDS", 0.0)
        monkeypatch.setattr(cli, "POLL_INTERVAL", 0.01)
        cli.follow(str(tmp_path))
        # Left behind, it would make every future pass flush per second for a
        # reader who has gone.
        assert not (tmp_path / WATCH_FILENAME).exists()

    def test_partial_final_line_is_not_printed_twice(self, tmp_path, capsys):
        events = tmp_path / EVENTS_FILENAME
        complete = _event(seq=1, text="first")
        events.write_text(complete + "\n" + '{"seq": 2, "te')
        offset = cli._drain(str(events), 0)
        assert "first" in capsys.readouterr().out
        with open(str(events), "a") as f:
            f.write('xt": "second", "kind": "check"}\n')
        cli._drain(str(events), offset)
        out = capsys.readouterr().out
        assert "second" in out
        assert "first" not in out

    def test_rotation_mid_tail_restarts_rather_than_going_silent(
            self, tmp_path, capsys):
        events = tmp_path / EVENTS_FILENAME
        events.write_text(_event(seq=1, text="before rotation") + "\n")
        offset = cli._drain(str(events), 0)
        capsys.readouterr()
        events.write_text(_event(seq=1, text="after rotation") + "\n")
        cli._drain(str(events), offset)
        assert "after rotation" in capsys.readouterr().out

    def test_emit_records_render_as_the_verdict(self):
        rendered = cli._render(json.dumps(
            {"kind": "emit", "system_message": "bootstrap complete"}))
        assert "bootstrap complete" in rendered

    def test_unparseable_line_is_skipped(self):
        assert cli._render("not json at all") is None


# --------------------------------------------------------------------------
# the recorder's watched-flush, which is what makes a tail live at all
# --------------------------------------------------------------------------

class TestWatchedFlush:

    def test_unwatched_pass_still_writes_only_at_exit(self, tmp_path):
        recorder = PassRecorder(str(tmp_path), autoflush=False)
        for i in range(50):
            recorder.record_entry("ok", "entry %d" % i)
        assert not (tmp_path / EVENTS_FILENAME).exists()

    def test_watched_pass_flushes_as_it_goes(self, tmp_path):
        recorder = PassRecorder(str(tmp_path), autoflush=False)
        (tmp_path / WATCH_FILENAME).write_text("1")
        recorder.record_entry("ok", "visible mid-pass")
        assert (tmp_path / EVENTS_FILENAME).exists()

    def test_flushes_are_throttled(self, tmp_path):
        recorder = PassRecorder(str(tmp_path), autoflush=False)
        (tmp_path / WATCH_FILENAME).write_text("1")
        recorder.record_entry("ok", "first")
        size = (tmp_path / EVENTS_FILENAME).stat().st_size
        for i in range(20):
            recorder.record_entry("ok", "burst %d" % i)
        assert (tmp_path / EVENTS_FILENAME).stat().st_size == size


# --------------------------------------------------------------------------

class _ExitedProcess:
    """A Popen stand-in that has already exited cleanly."""

    returncode = 0

    def poll(self):
        return 0


def _poll_until(predicate, timeout=10.0):
    """Wait on a causal observable, never on a duration."""
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition never became true"
        time.sleep(0.005)


def _args(**kw):
    kw.setdefault("json", False)
    kw.setdefault("plugin_root", "")
    kw.setdefault("forward", [])
    return type("Args", (), kw)()


def _event(seq, text):
    return json.dumps({
        "pass": "p1", "seq": seq, "ts": "2026-09-11T17:00:0%dZ" % (seq % 10),
        "kind": "check", "sev": "ok", "section": "tools", "text": text,
    })


# --------------------------------------------------------------------------
# reset
# --------------------------------------------------------------------------

class TestReset:
    """`bootstrap reset` -- the cooldown lever, reachable from the CLI.

    The verb OWNS no reset logic: it delegates to bootstrap-reset-cooldown.sh,
    which is the single place that knows how a cooldown stamp is keyed and
    which files go with it. So what is worth pinning is that the delegation
    happens, that flags survive it, and that the end-to-end effect is a stamp
    that is gone.
    """

    @pytest.fixture
    def plugin_root(self):
        # The repo's own bootstrap tree -- find_plugin_root accepts it via the
        # fallback the shim normally supplies.
        return os.path.dirname(SCRIPTS)

    def test_removes_the_cooldown_stamp(self, tmp_path, monkeypatch, plugin_root):
        """End to end, through the real shell lever, on a redirected data root."""
        project = tmp_path / "proj"
        project.mkdir()
        cooldowns = tmp_path / "data" / "mkt-a" / "bootstrap" / "cooldowns"
        cooldowns.mkdir(parents=True)
        # The hook hashes the shell's logical $PWD, which under Git Bash on
        # Windows is the POSIX spelling of the directory, not str(project).
        from bootstrap_lib.tool_check import resolve_bash
        shell_pwd = subprocess.run(
            [resolve_bash(), "-c", 'cd "$1" && pwd', "_", str(project)],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        key = hashlib.sha1(shell_pwd.encode()).hexdigest()
        stamp = cooldowns / ("last_run_epoch.%s" % key)
        stamp.write_text("123\n")

        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path / "data"))
        monkeypatch.delenv("BOOTSTRAP_MARKETPLACE", raising=False)
        rc = cli.main(["--plugin-root", plugin_root,
                       "reset", "--project", str(project)])

        assert rc == 0
        assert not stamp.exists(), "the cooldown stamp must be gone"

    def test_flags_pass_through(self, tmp_path, monkeypatch):
        """`--all`, `--status` and friends belong to the lever, not to argparse."""
        import bootstrap_lib.tool_check as tool_check
        monkeypatch.setattr(tool_check, "resolve_bash", lambda: "/resolved/bash")
        monkeypatch.setattr(cli, "find_reset_script", lambda f="": "/plug/reset.sh")
        seen = {}

        def fake_call(cmd, **kw):
            seen["cmd"] = cmd
            return 0

        monkeypatch.setattr(cli.subprocess, "call", fake_call)
        assert cli.main(["reset", "--all", "--clear-alerts"]) == 0
        # The resolved bash, never a bare name: Windows process creation
        # searches System32 first, where WSL's launcher lives.
        assert seen["cmd"] == ["/resolved/bash", "/plug/reset.sh", "--all", "--clear-alerts"]

    def test_no_bash_fails_loudly_instead_of_running_a_bare_name(self, monkeypatch, capsys):
        import bootstrap_lib.tool_check as tool_check
        monkeypatch.setattr(tool_check, "resolve_bash", lambda: None)
        monkeypatch.setattr(cli, "find_reset_script", lambda f="": "/plug/reset.sh")
        calls = []
        monkeypatch.setattr(cli.subprocess, "call", lambda *a, **k: calls.append(a) or 0)
        assert cli.main(["reset", "--all"]) == 127
        assert calls == []
        assert "no bash found" in capsys.readouterr().err

    def test_help_reaches_the_lever_rather_than_argparse(self, monkeypatch):
        """The advertised flags live in the delegate's help, so -h must reach it."""
        monkeypatch.setattr(cli, "find_reset_script", lambda f="": "/plug/reset.sh")
        seen = {}

        def fake_call(cmd, **kw):
            seen["cmd"] = cmd
            return 0

        monkeypatch.setattr(cli.subprocess, "call", fake_call)
        assert cli.main(["reset", "--help"]) == 0
        assert seen["cmd"][-1] == "--help"

    def test_no_plugin_tree_is_an_error_not_a_silent_success(
            self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(cli, "find_reset_script", lambda f="": "")
        assert cli.main(["reset"]) == 2
        assert "no bootstrap plugin tree" in capsys.readouterr().err

    def test_exit_code_is_the_levers_own(self, monkeypatch):
        monkeypatch.setattr(cli, "find_reset_script", lambda f="": "/plug/reset.sh")
        monkeypatch.setattr(cli.subprocess, "call", lambda cmd, **kw: 2)
        assert cli.main(["reset", "--project", "/nope"]) == 2


# --------------------------------------------------------------------------
# BOOTSTRAP_PROJECT_PYTHON: `status`'s new line and the `python` subcommand
#
# _resolve_project_python is a stdlib-only inline of interpreter_env's
# normative resolution rule (interface-v3.md section 1), steps 2 ($VIRTUAL_ENV)
# and 4 (walk-up to a project .venv) plus the step-5 fallback. Every test here
# isolates HOME so the walk-up's "stop at $HOME" boundary and the step-5
# standalone-path fallback can never read or touch the real machine's home.
# --------------------------------------------------------------------------

class TestProjectPython:

    @pytest.fixture(autouse=True)
    def isolated_home(self, tmp_path_factory, monkeypatch):
        home = tmp_path_factory.mktemp("home")
        monkeypatch.setenv("HOME", str(home))
        if os.name == "nt":
            # Windows expanduser("~") consults USERPROFILE, not HOME; the
            # inlined _cli_home falls back to expanduser when HOME does not
            # name an existing dir, so both must be redirected together.
            monkeypatch.setenv("USERPROFILE", str(home))
        monkeypatch.delenv("VIRTUAL_ENV", raising=False)
        monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)
        monkeypatch.delenv("BOOTSTRAP_PYTHON", raising=False)
        return home

    @staticmethod
    def _make_venv(dir_path):
        """A minimal real-enough venv: pyvenv.cfg plus one interpreter file."""
        dir_path.mkdir(parents=True, exist_ok=True)
        (dir_path / "pyvenv.cfg").write_text("home = /usr\n")
        if os.name == "nt":
            interp = dir_path / "Scripts" / "python.exe"
        else:
            interp = dir_path / "bin" / "python"
        interp.parent.mkdir(parents=True, exist_ok=True)
        interp.write_text("#!/bin/sh\n")
        if os.name != "nt":
            interp.chmod(0o755)
        return interp

    def _expected(self, path):
        return cli._cli_shell_path(str(path), os.name == "nt")

    # T5d: status prints the project value for a temp cwd with a .venv, and
    # falls back without one.
    # Revert that turns this RED: delete the added
    #   print("BOOTSTRAP_PROJECT_PYTHON=%s" % _resolve_project_python()[0])
    # line from cmd_status -- both tests below then fail on a missing
    # substring (confirmed: restored afterward).
    def test_status_prints_the_project_venv_for_the_cwd(
            self, tmp_path, monkeypatch, capsys):
        project = tmp_path / "proj"
        interp = self._make_venv(project / ".venv")
        monkeypatch.chdir(project)
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path / "data"))
        monkeypatch.delenv("BOOTSTRAP_MARKETPLACE", raising=False)
        assert cli.cmd_status(_args(json=False)) == 0
        out = capsys.readouterr().out
        assert ("BOOTSTRAP_PROJECT_PYTHON=%s" % self._expected(interp)) in out

    def test_status_falls_back_to_the_engine_without_a_venv(
            self, tmp_path, monkeypatch, capsys):
        project = tmp_path / "proj"
        project.mkdir()
        monkeypatch.chdir(project)
        monkeypatch.setenv("CLAUDE_BOOTSTRAP_DATA_ROOT", str(tmp_path / "data"))
        monkeypatch.delenv("BOOTSTRAP_MARKETPLACE", raising=False)
        monkeypatch.setenv("BOOTSTRAP_PYTHON", "/engine/python")
        assert cli.cmd_status(_args(json=False)) == 0
        out = capsys.readouterr().out
        assert "BOOTSTRAP_PROJECT_PYTHON=/engine/python" in out

    # T5e: `bootstrap python` prints the project default.
    # Revert that turns this RED: in cmd_python, change the non-engine branch
    # to `print(_bootstrap_python_value())` (same as --engine) -- the test
    # then sees the running interpreter instead of the project .venv path and
    # fails (confirmed: restored afterward).
    def test_python_subcommand_prints_the_project_default(
            self, tmp_path, monkeypatch, capsys):
        project = tmp_path / "proj"
        interp = self._make_venv(project / ".venv")
        monkeypatch.chdir(project)
        assert cli.main(["python"]) == 0
        assert capsys.readouterr().out.strip() == self._expected(interp)

    # T5f: `bootstrap python --engine` prints the engine interpreter.
    # Revert that turns this RED: in cmd_python, change `if args.engine:` to
    # always take the `_resolve_project_python()[0]` branch -- the test then
    # sees the project .venv path instead of sys.executable and fails
    # (confirmed: restored afterward).
    def test_engine_flag_prints_the_running_interpreter(
            self, tmp_path, monkeypatch, capsys):
        project = tmp_path / "proj"
        self._make_venv(project / ".venv")  # present, but --engine bypasses it
        monkeypatch.chdir(project)
        assert cli.main(["python", "--engine"]) == 0
        expected = (sys.executable.replace("\\", "/")
                    if os.name == "nt" else sys.executable)
        assert capsys.readouterr().out.strip() == expected

    # VIRTUAL_ENV precedence: step 2 beats step 4 even when both qualify.
    # Revert that turns this RED: in _resolve_project_python, delete the
    # `if virtual_env:` block (step 2) so resolution falls straight to the
    # walk-up -- the test then gets the project's own .venv instead of the
    # activated one and fails (confirmed: restored afterward).
    def test_virtual_env_outranks_the_walked_up_venv(
            self, tmp_path, monkeypatch, capsys):
        project = tmp_path / "proj"
        self._make_venv(project / ".venv")
        activated = self._make_venv(tmp_path / "activated")
        monkeypatch.chdir(project)
        monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "activated"))
        assert cli.main(["python"]) == 0
        assert capsys.readouterr().out.strip() == self._expected(activated)


# --------------------------------------------------------------------------
# Console encoding: a cp1252 console must not crash the streamed output
# --------------------------------------------------------------------------

class TestUnencodableConsole:

    def _cp1252_streams(self, monkeypatch):
        import io
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        monkeypatch.setattr(sys, "stdout", out)
        monkeypatch.setattr(sys, "stderr", err)
        return out, err

    def test_drain_survives_unencodable_character(self, tmp_path, monkeypatch):
        out, _err = self._cp1252_streams(monkeypatch)
        events = tmp_path / "events.jsonl"
        events.write_text(
            json.dumps({"event": "note", "message": "\u2718 failed"}) + "\n",
            encoding="utf-8")
        monkeypatch.setattr(cli, "_render", lambda line, verdict=True: "x \u2718 y")
        cli._harden_stdio()
        cli._drain(str(events), 0)  # raised UnicodeEncodeError before the fix
        out.flush()
        assert b"x ? y" in out.buffer.getvalue()

    def test_main_hardens_stdio_before_any_output(self, monkeypatch):
        calls = []
        monkeypatch.setattr(cli, "_harden_stdio", lambda: calls.append(1))
        with pytest.raises(SystemExit):
            cli.main(["--help"])
        assert calls == [1]

    def test_stderr_write_survives_unencodable_character(self, monkeypatch):
        _out, err = self._cp1252_streams(monkeypatch)
        cli._harden_stdio()
        sys.stderr.write("bad \u2718\n")
        sys.stderr.flush()
        assert b"bad ?" in err.buffer.getvalue()
