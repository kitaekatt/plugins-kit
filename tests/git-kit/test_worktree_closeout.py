"""Run pytest tests/git-kit/test_worktree_closeout.py for Git Kit-only closeout."""

from pathlib import Path
import os
import re
import time

import pytest

from test_worktree_lifecycle import deliver, git, holder, lifecycle
from worktree_lifecycle import Lifecycle
import worktree_safety as safety
import worktree_age
from worktree_closeout import identify, register_resource, renew


@pytest.fixture
def closeouts(lifecycle, monkeypatch):
    settings = lifecycle.settings.raw
    settings["pool"].update(size=2, closeout_hours=24)
    deliver(lifecycle, settings)
    obj = Lifecycle(lifecycle.repo)
    monkeypatch.setattr(safety, "path_processes", lambda *_args, **_kwargs: [])
    obj.maintain()
    return obj


def local_commit(path, text):
    (Path(path) / "lock.txt").write_text(text, encoding="utf-8")
    git(path, "commit", "-qam", text)
    return git(path, "rev-parse", "HEAD")


def backdate_checkout(path: Path, hours: int) -> None:
    admin = Path(git(path, "rev-parse", "--absolute-git-dir"))
    log = admin / "logs/HEAD"
    first, *rest = log.read_text(encoding="utf-8").splitlines()
    earlier = int(time.time()) - hours * 3600
    event, separator, message = first.partition("\t")
    event, count = re.subn(r" \d+ ([+-]\d{4})$", rf" {earlier} \1", event, count=1)
    assert count == 1
    log.write_text("\n".join((event + separator + message, *rest)) + "\n", encoding="utf-8")


def test_checkout_max_age_retires_legacy_and_renewed_claims(closeouts, tmp_path, monkeypatch):
    obj = closeouts
    settings = obj.settings.raw
    settings["pool"]["max_checkout_hours"] = 168
    deliver(obj, settings)
    obj = Lifecycle(obj.repo)

    legacy = tmp_path / "legacy"
    young = tmp_path / "young"
    for path in (legacy, young):
        git(obj.repo, "worktree", "add", "--detach", str(path), "HEAD")
    backdate_checkout(young, 169)
    git(obj.repo, "worktree", "lock", str(legacy))
    legacy_head = local_commit(legacy, "legacy private patch")
    (legacy / "local.secret").write_text("expired preview", encoding="utf-8")

    claimed = obj.take("renewed", "session", process=holder())
    claimed_path = Path(claimed["path"])
    claimed_head = local_commit(claimed_path, "recent activity and committed work")
    renew(obj, claimed["claim"])
    (claimed_path / "uncommitted.txt").write_text("expired scratch file", encoding="utf-8")
    old_admin = {Path(git(path, "rev-parse", "--absolute-git-dir")) for path in (legacy, claimed_path)}
    real_birth = worktree_age.checkout_created_at
    expired_at = time.time() - 169 * 3600
    monkeypatch.setattr(worktree_age, "checkout_created_at",
                        lambda admin: expired_at if admin in old_admin else real_birth(admin))

    result = obj.maintain(closeouts_only=True)["age_retirement"]
    removed = {row["head"]: row["recovery"] for row in result if row["state"] == "removed"}
    assert set(removed) == {legacy_head, claimed_head}
    assert not legacy.exists() and not claimed_path.exists()
    assert young.is_dir() and obj.repo.is_dir()
    assert obj.get(claimed["id"])["state"] == "removed"
    for head, ref in removed.items():
        assert git(obj.repo, "rev-parse", ref) == head


def test_checkout_max_age_requires_explicit_opt_in(closeouts, tmp_path, monkeypatch):
    legacy = tmp_path / "legacy"
    git(closeouts.repo, "worktree", "add", "--detach", str(legacy), "HEAD")
    monkeypatch.setattr(worktree_age, "checkout_created_at", lambda _: time.time() - 169 * 3600)
    result = closeouts.maintain(closeouts_only=True)
    assert "age_retirement" not in result
    assert legacy.is_dir()


def test_checkout_max_age_recovers_record_after_removal_interrupts(closeouts, monkeypatch):
    settings = closeouts.settings.raw
    settings["pool"]["max_checkout_hours"] = 168
    deliver(closeouts, settings)
    obj = Lifecycle(closeouts.repo)
    checkout = obj.take("interrupted", "session", process=holder())
    path = Path(checkout["path"])
    head = local_commit(path, "checkpoint")
    old_admin = Path(git(path, "rev-parse", "--absolute-git-dir"))
    real_birth = worktree_age.checkout_created_at
    expired_at = time.time() - 169 * 3600
    monkeypatch.setattr(worktree_age, "checkout_created_at",
                        lambda admin: expired_at if admin == old_admin else real_birth(admin))
    finish = worktree_age._finish

    def interrupted(*_args):
        raise OSError("interrupted record write")

    monkeypatch.setattr(worktree_age, "_finish", interrupted)
    assert obj.maintain(closeouts_only=True)["age_retirement"][0]["state"] == "blocked"
    assert not path.exists()
    assert obj.get(checkout["id"])["state"] != "removed"
    monkeypatch.setattr(worktree_age, "_finish", finish)
    removed, = obj.maintain(closeouts_only=True)["age_retirement"]
    assert removed["state"] == "removed"
    assert git(obj.repo, "rev-parse", removed["recovery"]) == head
    assert obj.get(checkout["id"])["state"] == "removed"


def test_checkout_max_age_preserves_replacement_at_same_head(closeouts, tmp_path, monkeypatch):
    settings = closeouts.settings.raw
    settings["pool"]["max_checkout_hours"] = 168
    deliver(closeouts, settings)
    obj = Lifecycle(closeouts.repo)
    claim = obj.take("replaced", "session", process=holder())
    path = Path(claim["path"])
    head = git(path, "rev-parse", "HEAD")
    old_admin = Path(git(path, "rev-parse", "--absolute-git-dir"))
    expired_at = time.time() - 169 * 3600
    real_birth = worktree_age.checkout_created_at
    monkeypatch.setattr(worktree_age, "checkout_created_at",
                        lambda admin: expired_at if admin == old_admin else real_birth(admin))
    moved = tmp_path / "moved-old"

    def replace(*_args):
        git(obj.repo, "worktree", "move", str(path), str(moved))
        git(obj.repo, "worktree", "add", "--detach", str(path), head)

    monkeypatch.setattr(worktree_age, "_resource_closeout", replace)
    retired, = obj.maintain(closeouts_only=True)["age_retirement"]
    assert retired["state"] == "blocked"
    assert path.is_dir() and moved.is_dir()


@pytest.mark.parametrize("nested_source", ["same repository", "other repository", "unavailable"])
def test_checkout_max_age_preserves_nested_young_registration(closeouts, tmp_path, monkeypatch, nested_source):
    settings = closeouts.settings.raw
    settings["pool"]["max_checkout_hours"] = 168
    deliver(closeouts, settings)
    obj = Lifecycle(closeouts.repo)
    outer = tmp_path / "outer"
    inner = outer / "inner"
    git(obj.repo, "worktree", "add", "--detach", str(outer), "HEAD")
    source = obj.repo
    if nested_source != "same repository":
        source = tmp_path / "another-clone"
        git(obj.repo, "clone", "--local", str(obj.repo), str(source))
    git(source, "worktree", "add", "--detach", str(inner), "HEAD")
    if nested_source == "unavailable":
        source.rename(tmp_path / "offline-clone")
    old_admin = Path(git(outer, "rev-parse", "--absolute-git-dir"))
    expired_at = time.time() - 169 * 3600
    real_birth = worktree_age.checkout_created_at
    monkeypatch.setattr(worktree_age, "checkout_created_at",
                        lambda admin: expired_at if admin == old_admin else real_birth(admin))
    retired, = obj.maintain(closeouts_only=True)["age_retirement"]
    assert retired["state"] == "blocked"
    expected = "another registered worktree" if nested_source == "same repository" else "nested Git checkout"
    assert expected in retired["reason"]
    assert outer.is_dir() and inner.is_dir()


def test_delivery_crash_reconciles_two_checkouts_and_keeps_preview_commit(closeouts):
    obj = closeouts
    preview = obj.take("preview", "session", work_id="release", purpose="preview", process=holder())
    release = obj.take("release", "session", work_id="release", process=holder())
    preview_head = local_commit(preview["path"], "preview only")
    release_head = local_commit(release["path"], "shipped from separate checkout")
    git(Path(release["path"]), "push", "origin", "HEAD:review-copy")
    with pytest.raises(ValueError, match="not a configured delivery branch"):
        obj.prepare_finish("release", "origin/review-copy", release_head, release["claim"])
    obj.prepare_finish("release", "origin/main", release_head, release["claim"])
    assert obj.reconcile_finish("release")["outcome"] == "pending"
    obj.maintain()
    assert Path(preview["path"]).is_dir()
    git(Path(release["path"]), "push", "origin", "HEAD:main")
    # There is no finish call after the push, and the next pass has no caller state.
    Lifecycle(obj.repo).maintain(closeouts_only=True)
    for claimed in (release, preview):
        assert not Path(claimed["path"]).exists()
    assert obj.reconcile_finish("release")["outcome"] == "complete"
    recovered = obj.get(preview["id"])["closeout"]["recovery"]
    assert git(obj.repo, "rev-parse", recovered) == preview_head
    assert git(obj.repo, "show", f"{recovered}:lock.txt") == "preview only"


def test_expiry_retries_live_checkout_and_reaps_without_owner(closeouts, monkeypatch):
    obj = closeouts
    checkout = obj.take("forgotten", "session", process=holder())
    head = local_commit(checkout["path"], "unpublished")
    record = obj.get(checkout["id"])
    record["closeout"]["expires_at"] = 0
    obj.save(record)
    obj.maintain()
    assert Path(checkout["path"]).is_dir()
    assert "expired lease still has a live or uncertain holder" in obj.get(checkout["id"])["closeout"]["blockers"]
    record = obj.get(checkout["id"])
    record["closeout"]["next_check"] = 0
    saved_claim = record["holder"]
    original_process_state = safety.process_state
    monkeypatch.setattr(safety, "process_state",
                        lambda identity: "dead" if identity == saved_claim else original_process_state(identity))
    obj.save(record)
    monkeypatch.setattr(safety, "path_processes", lambda *_a, **_kw: ["live test process"])
    obj.maintain()
    assert Path(checkout["path"]).is_dir()
    assert "live test process" in obj.get(checkout["id"])["closeout"]["blockers"]
    monkeypatch.setattr(safety, "path_processes", lambda *_a, **_kw: [])
    record = obj.get(checkout["id"])
    record["closeout"]["next_check"] = 0
    obj.save(record)
    obj.maintain()
    assert not Path(checkout["path"]).exists()
    assert git(obj.repo, "rev-parse", obj.get(checkout["id"])["closeout"]["recovery"]) == head


def test_retry_replaces_only_an_unpublished_delivery(closeouts):
    obj = closeouts
    release = obj.take("release", "session", work_id="release", process=holder())
    path = Path(release["path"])
    failed = local_commit(path, "failed gates")
    obj.prepare_finish("release", "origin/main", failed, release["claim"])
    repaired = local_commit(path, "fixed gates")
    intent = obj.prepare_finish("release", "origin/main", repaired, release["claim"])
    assert intent["target"]["sha"] == repaired
    git(path, "push", "origin", f"{failed}:main")
    assert obj.reconcile_finish("release")["outcome"] == "pending"
    assert path.is_dir()
    git(path, "push", "origin", "HEAD:main")
    local_commit(path, "later work")
    latest = git(path, "rev-parse", "HEAD")
    with pytest.raises(ValueError, match="different delivery closeout"):
        obj.prepare_finish("release", "origin/main", latest, release["claim"])
    assert obj.reconcile_finish("release")["outcome"] == "pending"
    assert path.is_dir()


def test_retry_from_separate_publisher_replaces_the_exact_sha(closeouts, tmp_path):
    obj = closeouts
    release = obj.take("release", "session", work_id="release", process=holder())
    path = Path(release["path"])
    publisher = tmp_path / "publisher"
    git(obj.repo, "worktree", "add", "--detach", str(publisher), local_commit(path, "release work"))
    failed = local_commit(publisher, "failed publication")
    obj.prepare_finish("release", "origin/main", failed, release["claim"])
    repaired = local_commit(publisher, "repaired publication")
    retry = obj.prepare_finish("release", "origin/main", repaired, release["claim"])
    assert retry["target"]["sha"] == repaired
    git(publisher, "push", "origin", f"{failed}:main")
    assert obj.reconcile_finish("release")["outcome"] == "pending"
    assert path.is_dir()
    git(publisher, "push", "origin", "HEAD:main")
    assert obj.reconcile_finish("release")["outcome"] == "complete"
    assert not path.exists()


def test_partial_delivery_keeps_all_development_members(closeouts):
    obj = closeouts
    delivered = obj.take("first", "session", work_id="release", process=holder())
    pending = obj.take("second", "session", work_id="release", process=holder())
    delivered_head = local_commit(delivered["path"], "first part")
    local_commit(pending["path"], "another part")
    with pytest.raises(ValueError, match="every development checkout"):
        obj.prepare_finish("release", "origin/main", delivered_head, delivered["claim"])
    assert Path(delivered["path"]).is_dir()
    assert Path(pending["path"]).is_dir()


def test_task_finish_preserves_another_thread_using_the_same_holder_process(closeouts, monkeypatch):
    obj = closeouts
    first = obj.take("first", "thread-one", "dev/tasks/shared", process=holder())
    second = obj.take("second", "thread-two", "dev/tasks/shared", process=holder())
    monkeypatch.setenv("CODEX_THREAD_ID", "thread-one")
    monkeypatch.setattr(safety, "caller_chain", lambda identity: [identity])
    with pytest.raises(ValueError, match="live or uncertain holder"):
        obj.finish(task="dev/tasks/shared")
    assert Path(first["path"]).is_dir()
    assert Path(second["path"]).is_dir()


def test_delivery_blocks_changed_head_and_preserves_dirty_files(closeouts):
    obj = closeouts
    preview = obj.take("preview", "session", work_id="release", purpose="preview", process=holder())
    release = obj.take("release", "session", work_id="release", process=holder())
    release_head = local_commit(release["path"], "approved")
    obj.prepare_finish("release", "origin/main", release_head, release["claim"])
    local_commit(preview["path"], "preview changed after approval")
    memo = Path(preview["path"]) / "local-note"
    memo.write_text("preserve me", encoding="utf-8")
    git(Path(release["path"]), "push", "origin", "HEAD:main")
    obj.maintain()
    assert not Path(release["path"]).exists()
    assert memo.read_text(encoding="utf-8") == "preserve me"
    assert obj.get(preview["id"])["closeout"]["blockers"] == ["HEAD changed after delivery was prepared"]
    result = obj.finish(checkout=preview["id"], claim=preview["claim"])
    assert result["outcome"] == "pending"
    assert "uncommitted files (including untracked)" in result["worktrees"][0]["blockers"]
    assert memo.read_text(encoding="utf-8") == "preserve me"


def test_expiry_preserves_claude_session_resumed_under_a_new_pid(closeouts, monkeypatch):
    obj = closeouts
    checkout = obj.take("resumed", "session", process=holder())
    record = obj.get(checkout["id"])
    record["closeout"]["expires_at"] = 0
    record["holder"].update(executable="/bin/claude", command="claude --resume session")
    obj.save(record)
    monkeypatch.setattr(safety, "process_state", lambda _holder: "dead")
    monkeypatch.setattr(safety, "holder_state", lambda _holder: "live")
    obj.maintain(closeouts_only=True)
    assert Path(checkout["path"]).is_dir()
    assert "live or uncertain holder" in obj.get(checkout["id"])["closeout"]["blockers"][0]


def test_registration_requires_matching_claim_and_finish_refuses_unknown_group(closeouts):
    obj = closeouts
    checkout = obj.take("preview", "session", work_id="release", purpose="preview", process=holder())
    path = Path(checkout["path"])
    preview = Lifecycle(path)
    claim = identify(preview, path)
    assert claim["id"] == checkout["id"]
    assert claim["purpose"] == "preview"
    with pytest.raises(ValueError, match="current claim"):
        register_resource(preview, path, "c-previous", "preview", {"slot": "A"})
    assert register_resource(preview, path, claim["claim"], "preview", {"slot": "A"})["outcome"] == "registered"
    with pytest.raises(ValueError, match="No closeout worktrees"):
        obj.finish(work_id="wrong-id")
    with pytest.raises(ValueError, match="current matching claim"):
        obj.finish(checkout=checkout["id"], claim="c-previous")
    result = obj.finish(work_id="release", claim=claim["claim"])
    assert result["outcome"] == "pending"
    assert Path(checkout["path"]).is_dir()
    assert register_resource(preview, path, claim["claim"], "replacement", {"slot": "B"})["outcome"] == "registered"
    with pytest.raises(ValueError, match="receipt changed"):
        register_resource(preview, path, claim["claim"], "replacement", {"slot": "C"})


def test_identify_matches_case_alias_of_registered_checkout(closeouts):
    obj = closeouts
    checkout = obj.take("scratch", "session", purpose="scratch", process=holder())
    path = Path(git(checkout["path"], "rev-parse", "--show-toplevel"))
    alias = path.with_name(path.name.swapcase())
    if not alias.exists() or not alias.samefile(path):
        pytest.skip("Requires a case-insensitive filesystem")
    record = obj.get(checkout["id"])
    record["path"] = str(alias)
    obj.save(record)
    claim = identify(Lifecycle(path), path)
    assert claim["outcome"] == "managed"
    assert claim["id"] == checkout["id"]
    assert claim["claim"] == checkout["claim"]


def test_identify_is_unmanaged_for_a_user_who_never_opted_in(lifecycle):
    obj = lifecycle
    # A legacy worktree folder from before the lifecycle, never migrated.
    (obj.namespace / "old-checkout").mkdir(parents=True)
    with pytest.raises(ValueError, match="Legacy namespace requires migration"):
        obj.gate()
    assert identify(obj, obj.repo) == {"outcome": "unmanaged"}
    assert not (obj.state / "namespace.json").exists()


def test_identify_still_refuses_an_unfinished_migration(lifecycle):
    obj = lifecycle
    obj.state.mkdir(parents=True, exist_ok=True)
    (obj.state / "migration.json").write_text('{"phase": "moving"}', encoding="utf-8")
    with pytest.raises(ValueError, match="Legacy migration is incomplete"):
        identify(obj, obj.repo)


def test_reap_aged_refuses_while_disk_is_above_floor(closeouts, tmp_path, monkeypatch, capsys):
    import worktree_cli
    import worktree_lifecycle as lc
    old = tmp_path / "old"
    git(closeouts.repo, "worktree", "add", "--detach", str(old), "HEAD")
    monkeypatch.setattr(worktree_age, "checkout_created_at", lambda _: time.time() - 100 * 3600)
    monkeypatch.setattr(lc.Lifecycle, "disk", lambda self: {"free_percent": 40.0, "floor_percent": 10})
    assert worktree_cli.main(["--repo", str(closeouts.repo), "reap-aged", "--apply"]) == 2
    assert "REAP_ABOVE_FLOOR: free 40.0% > floor 10%" in capsys.readouterr().err
    assert old.is_dir()


def test_reap_aged_lists_then_retires_only_unheld_trees_past_min_age(closeouts, tmp_path, monkeypatch):
    import worktree_lifecycle as lc
    obj = closeouts
    monkeypatch.setattr(lc.Lifecycle, "disk", lambda self: {"free_percent": 5.0, "floor_percent": 10})
    old, young, busy = tmp_path / "old", tmp_path / "young", tmp_path / "busy"
    for path in (old, young, busy):
        git(obj.repo, "worktree", "add", "--detach", str(path), "HEAD")
    old_head = local_commit(old, "work left behind")
    claimed = obj.take("live-holder", "session", process=holder())
    held = Path(claimed["path"])
    aged = {Path(git(path, "rev-parse", "--absolute-git-dir")) for path in (old, busy, held)}
    real_birth, birth = worktree_age.checkout_created_at, time.time() - 73 * 3600
    monkeypatch.setattr(worktree_age, "checkout_created_at",
                        lambda admin: birth if admin in aged else real_birth(admin))
    monkeypatch.setattr(safety, "path_processes",
                        lambda path, **_: ["pid 1 cwd"] if Path(path) == busy else [])

    listed = {Path(row["path"]): row for row in worktree_age.reap_aged(obj, 72, apply=False)["worktrees"]}
    assert set(listed) == {old, busy, held}
    assert listed[old]["blockers"] == [] and listed[old]["size_bytes"] > 0 and listed[old]["age_hours"] >= 72
    assert listed[busy]["blockers"] == ["pid 1 cwd"]
    assert any("holder is live" in blocker for blocker in listed[held]["blockers"])
    assert all(path.is_dir() for path in (old, young, busy, held))

    applied = {Path(row["path"]): row for row in worktree_age.reap_aged(obj, 72, apply=True)["worktrees"]}
    assert applied[old]["state"] == "removed" and not old.exists()
    assert git(obj.repo, "rev-parse", applied[old]["recovery"]) == old_head
    assert list((obj.state / "age-retirements").glob("*.json"))
    assert applied[busy]["state"] == applied[held]["state"] == "skipped"
    assert young.is_dir() and busy.is_dir() and held.is_dir()
    assert obj.get(claimed["id"])["state"] not in {"removed"}


def backdate_tree(path: Path, hours: int) -> None:
    """Make the checkout and its Git admin directory look unchanged for ``hours``."""
    old = time.time() - hours * 3600 - 60
    gitdir = Path(git(path, "rev-parse", "--absolute-git-dir"))
    for target in [path, *path.rglob("*"), gitdir, *gitdir.rglob("*")]:
        os.utime(target, (old, old), follow_symlinks=False)


@pytest.mark.parametrize("dirty", [False, True])
def test_idle_closeout_claim_of_a_live_session_is_finished(closeouts, dirty):
    """A live session's idle closeout claim gets finish; the safety checks still decide removal."""
    obj = closeouts
    checkout = obj.take("idle", "session", process=holder())
    path = Path(checkout["path"])
    head = local_commit(path, "unpublished")
    if dirty:
        (path / "draft.txt").write_text("keep me", encoding="utf-8")
    backdate_tree(path, obj.settings.config.pool.idle_claim_hours)
    obj.maintain()
    record = obj.get(checkout["id"])
    assert record["closeout"]["requested"] == "finish"
    if dirty:
        assert (path / "draft.txt").read_text(encoding="utf-8") == "keep me"
        assert "uncommitted files (including untracked)" in record["closeout"]["blockers"]
    else:
        assert not path.exists()
        assert record["state"] == "removed"
        assert git(obj.repo, "rev-parse", record["closeout"]["recovery"]) == head


def test_expired_closeout_record_without_checkout_or_registration_is_removed(closeouts):
    """A closeout record whose checkout was removed outside git-kit reconciles to removed; its work is pinned."""
    obj = closeouts
    checkout = obj.take("gone", "session", process=holder())
    path = Path(checkout["path"])
    head = local_commit(path, "unpublished")
    record = obj.get(checkout["id"])
    record.update(state="parked", holder=None, last_holder=record["holder"])
    record["closeout"]["expires_at"] = 0
    obj.save(record)
    git(obj.repo, "worktree", "remove", "--force", str(path))
    obj.maintain()
    record = obj.get(checkout["id"])
    assert record["state"] == "removed"
    assert git(obj.repo, "rev-parse", record["closeout"]["recovery"]) == head
