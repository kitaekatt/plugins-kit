"""Run pytest tests/git-kit/test_worktree_closeout.py for Git Kit-only closeout."""

from pathlib import Path

import pytest

from test_worktree_lifecycle import deliver, git, holder, lifecycle
from worktree_lifecycle import Lifecycle
import worktree_safety as safety
from worktree_closeout import identify, register_resource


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
