"""Durable completion and expiry for opt-in worktree groups."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from worktree_config import check_delivery_ref, read_object
from worktree_paths import path_identity, registration_matches
from worktree_pool import _file_lock
import worktree_safety as safety
import worktrees as wt

if TYPE_CHECKING:
    from worktree_config import Pool
    from worktree_lifecycle import Lifecycle

TERMINAL = {"removed", "retired-duplicate"}
PURPOSES = ("development", "preview", "scratch")
RETRY_SECONDS = 900


def claim_policy(hours: int | None, work_id: str | None, purpose: str) -> dict[str, Any] | None:
    if hours is None:
        if work_id is not None or purpose != "development":
            raise ValueError("Set pool.closeout_hours before taking a managed closeout claim")
        return None
    if purpose not in PURPOSES:
        raise ValueError(f"Unknown worktree purpose: {purpose}")
    if purpose == "preview" and work_id is None:
        raise ValueError("A preview requires its delivery's --work-id")
    work_id = work_id or f"work-{uuid.uuid4().hex}"
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", work_id):
        raise ValueError("Work ID must contain letters, numbers, periods, underscores, or hyphens")
    return {"work_id": work_id, "purpose": purpose, "expires_at": time.time() + hours * 3600,
            "generation": uuid.uuid4().hex}


def _intents(obj: Lifecycle) -> list[dict[str, Any]]:
    return [read_object(p) for p in sorted((obj.state / "closeouts").glob("*.json"))]


def _journal(obj: Lifecycle, work_id: str) -> Path:
    key = hashlib.sha256(work_id.encode()).hexdigest()
    return obj.state / "closeouts" / f"{key}.json"


def check_group_open(obj: Lifecycle, work_id: str) -> None:
    if any(row["work_id"] == work_id and not row.get("complete") for row in _intents(obj)):
        raise ValueError(f"Work {work_id} has pending closeout; use a new work ID for new work")


def check_adoptable(obj: Lifecycle, record: dict[str, Any]) -> None:
    if policy := record.get("closeout"):
        check_group_open(obj, policy["work_id"])
        if _close_requested(record, time.time()):
            raise ValueError("This checkout is finishing or expired; use its recovery ref after closeout")
        if policy.get("resources"):
            raise ValueError("Finish the preview with its registered resources before taking a new claim")


def _target(ref: str, sha: str) -> dict[str, str]:
    check_delivery_ref(ref)
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", sha) or any(c in ref for c in "*?["):
        raise ValueError("Closeout requires an exact remote branch and full commit SHA")
    remote, branch = ref.split("/", 1)
    return {"remote": remote, "ref": f"refs/heads/{branch}", "sha": sha}


def _remote_head(repo: Path, target: dict[str, str]) -> str | None:
    _check_remote(repo, target)
    advertised = _remote_git(repo, "ls-remote", "--refs", "--", target["remote"], target["ref"])
    rows = [line.split() for line in advertised.splitlines()]
    return next((oid for oid, ref in rows if ref == target["ref"]), None)


def _remote_git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, encoding="utf-8", check=True, timeout=30,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    ).stdout


def _check_remote(repo: Path, target: dict[str, str]) -> None:
    if target["remote"] not in wt.git(repo, "remote").splitlines():
        raise ValueError("Closeout requires a configured Git remote name")
    wt.git(repo, "check-ref-format", target["ref"])


def _check_delivery_target(obj: Lifecycle, target: dict[str, str]) -> None:
    settings = obj.clone_upstream(obj.source())
    short_ref = f"{target['remote']}/{target['ref'].removeprefix('refs/heads/')}"
    upstream = settings.upstream_ref.removeprefix("refs/remotes/")
    approved = [upstream, *obj.delivery_refs(settings.config.pool)]
    if not any(fnmatch.fnmatchcase(short_ref, pattern) for pattern in approved):
        raise ValueError(f"{short_ref} is not a configured delivery branch")


def _contains(repo: Path, head: str, base: str) -> bool:
    if head == base:
        return True
    result = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", base, head],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return result.returncode == 0


def _delivered(repo: Path, target: dict[str, str]) -> bool:
    head = _remote_head(repo, target)
    if head is None:
        return False
    if _contains(repo, head, target["sha"]):
        return True
    try:
        wt.git(repo, "cat-file", "-e", f"{head}^{{commit}}")
        return False
    except subprocess.CalledProcessError:
        pass
    # A later push from another clone may have advanced the advertised tip.
    # Refresh the objects without changing a ref or a concurrently used FETCH_HEAD.
    _remote_git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "--", target["remote"], target["ref"])
    return _contains(repo, head, target["sha"])


def _members(obj: Lifecycle, *, work_id: str | None, task: str | None,
             checkout: str | None) -> list[dict[str, Any]]:
    records = obj.read_records()
    if task is not None:
        slug = task.removeprefix("dev/tasks/")
        selected = [r for r in records if r.get("task") in {slug, f"dev/tasks/{slug}"}]
    elif checkout is not None:
        selected = [r for r in records if r["id"] == checkout]
    else:
        selected = [r for r in records if r.get("closeout", {}).get("work_id") == work_id]
    if not selected and task is None:
        # Finished members leave the live records for the archive.
        finished = ([obj.lookup(checkout)] if checkout is not None else
                    [r for r in obj.read_archive() if r.get("closeout", {}).get("work_id") == work_id])
        if not any(finished):
            raise ValueError(f"No closeout worktrees registered for {checkout or work_id}")
    selected = [r for r in selected if r["state"] not in TERMINAL]
    if any(not r.get("closeout") for r in selected):
        raise ValueError("Matching task has legacy worktrees; account for those before closeout")
    return selected


def _members_key(obj: Lifecycle, selected: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [{"id": r["id"], "generation": r["closeout"]["generation"],
             "head": wt.git(obj.record_path(r), "rev-parse", "HEAD")} for r in selected]


def _generations(members: list[dict[str, str]]) -> set[tuple[str, str]]:
    return {(item["id"], item["generation"]) for item in members}


def _holder_active(holder: dict[str, Any]) -> bool:
    from worktree_migration import claude_command

    if claude_command(holder.get("executable", ""), holder.get("command")):
        return safety.holder_state(holder) != "dead"
    # For an explicitly supplied non-Claude PID, the PID and start time are
    # the lease's owner evidence. The path/process sweep still runs separately.
    return safety.process_state(holder) != "dead"


def _authorize(selected: list[dict[str, Any]], claim: str | None, *, delivery: bool = False) -> None:
    owner = None
    if claim is not None:
        elected = next((r for r in selected if r["closeout"]["claim"] == claim), None)
        if elected is None or (delivery and elected["closeout"]["purpose"] != "development"):
            raise ValueError("Use the current matching claim token")
        owner = elected["closeout"]["session"]
    for record in selected:
        holder = record.get("holder")
        if not holder or holder["session"] == owner or not _holder_active(holder):
            continue
        caller_session = os.environ.get("CODEX_THREAD_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID")
        if not claim and not delivery and caller_session == holder["session"] and safety.caller_chain(holder):
            continue
        raise ValueError(f"Checkout {record['id']} has a live or uncertain holder; confirm its current claim")


def prepare(obj: Lifecycle, work_id: str, ref: str, sha: str, claim: str) -> dict[str, Any]:
    """Journal delivery before publication. A verified remote ref gates cleanup."""
    from worktree_lifecycle import atomic_json

    obj.initialize()
    target = _target(ref, sha)
    _check_remote(obj.repo, target)
    _check_delivery_target(obj, target)
    wt.git(obj.repo, "cat-file", "-e", f"{sha}^{{commit}}")
    with _file_lock(obj.state / "claim.lock", blocking=True):
        members = _members(obj, work_id=work_id, task=None, checkout=None)
        if not members:
            raise ValueError(f"No closeout worktrees registered for {work_id}")
        _authorize(members, claim, delivery=True)
        journal = _journal(obj, work_id)
        snapshots = _members_key(obj, members)
        if any(record["closeout"]["purpose"] == "development" and not _contains(obj.repo, sha, member["head"])
               for record, member in zip(members, snapshots, strict=True)):
            raise ValueError("The delivery SHA must contain every development checkout in the work group")
        intent = {"work_id": work_id, "target": target, "members": snapshots}
        current = read_object(journal)
        if current and not current.get("complete"):
            saved = current["target"]
            same_destination = (target["remote"], target["ref"]) == (saved["remote"], saved["ref"])
            if snapshots == current["members"] and target == saved:
                return current
            if (not same_destination or _generations(snapshots) != _generations(current["members"])
                    or current.get("observed") or _delivered(obj.repo, saved)):
                raise ValueError(f"Work {work_id} already has a different delivery closeout")
        atomic_json(journal, intent)
    return intent


def _close_requested(record: dict[str, Any], now: float) -> bool:
    policy = record["closeout"]
    return bool(policy.get("requested") or policy["expires_at"] <= now)


def _blocked(obj: Lifecycle, record: dict[str, Any], blockers: list[str]) -> dict[str, Any]:
    policy = record["closeout"]
    now = time.time()
    policy.setdefault("blocked_since", now)
    policy.update(blockers=blockers, next_check=now + RETRY_SECONDS)
    obj.save(record)
    return {"id": record["id"], "state": "pending", "blockers": blockers,
            "next_check": policy["next_check"], "escalate": now - policy["blocked_since"] >= 86400}


def _resource_closeout(obj: Lifecycle, record: dict[str, Any], commands: list[list[str]]) -> None:
    policy = record["closeout"]
    resources = policy.get("resources", {})
    if policy.get("resources_closed") or policy["purpose"] != "preview":
        return
    if not commands:
        if resources:
            raise ValueError("No before_finish handler for the registered resources")
        return
    env = {**os.environ, "GIT_KIT_WORKTREE_PATH": record["path"],
           "GIT_KIT_WORKTREE_ID": record["id"],
           "GIT_KIT_WORKTREE_CLAIM": policy["claim"],
           "GIT_KIT_WORKTREE_RESOURCES": json.dumps(resources)}
    for argv in commands:
        checked = subprocess.run(argv, cwd=obj.repo, env=env, stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True, timeout=60, check=False)
        if checked.returncode:
            raise ValueError(f"Preview closeout failed: {checked.stderr.strip()[:500] or checked.stdout.strip()[:500]}")
    policy["resources_closed"] = True
    obj.save(record)


def _reclaim(obj: Lifecycle, record: dict[str, Any]) -> dict[str, Any]:
    """Caller holds the claim lock across the last safety check and removal."""
    policy = record["closeout"]
    path = obj.record_path(record)
    source = Path(record["repo"]["source_clone"])
    absent = not path.exists() and not any(registration_matches(entry, path) for entry in wt.records(source))
    if policy.get("removing") and absent:
        if wt.git(source, "rev-parse", policy["recovery"]) != policy["head"]:
            return _blocked(obj, record, ["recovery ref does not resolve to the original HEAD"])
        return _record_removed(obj, record)
    worker = record.get("worker")
    if worker and safety.process_state(worker) != "dead":
        return _blocked(obj, record, ["live or uncertain lifecycle worker"])
    if absent:
        # Removed outside git-kit: nothing is left to inspect. Pin the last known work.
        policy["recovery"] = _pin_absent(source, record)
        return _record_removed(obj, record)
    holder = record.get("holder")
    if not policy.get("requested") and holder and _holder_active(holder):
        return _blocked(obj, record, ["expired lease still has a live or uncertain holder"])
    identity = path_identity(path)
    if any(other["id"] != record["id"] and other["state"] not in TERMINAL
           and path_identity(Path(other["path"])) == identity for other in obj.read_records()):
        return _blocked(obj, record, ["checkout path has another active lifecycle record"])
    settings = obj.record_upstream(record)
    config = settings.config.pool
    if config.closeout_hours is None:
        return _blocked(obj, record, ["automatic closeout is disabled in the source repository"])
    registrations = wt.records(source)
    registration = next((entry for entry in registrations if registration_matches(entry, path)), None)
    if registration is None or registration is registrations[0] or "locked" in registration:
        return _blocked(obj, record, ["checkout requires an unlocked linked Git worktree"])
    head = wt.git(path, "rev-parse", "HEAD")
    if policy.get("delivery_head", head) != head:
        return _blocked(obj, record, ["HEAD changed after delivery was prepared"])
    portable = policy.get("portable")
    if portable and (not _contains(source, portable["sha"], head) or not _delivered(source, portable)):
        return _blocked(obj, record, ["checkout HEAD is outside the verified hand-off revision"])
    _resource_closeout(obj, record, settings.config.before_finish)
    ownerless = {**record, "holder": None}
    declared = obj.declared_outputs(config)
    # Preview data without rebuildable status is covered by the ordinary ignored-file check.
    # This operation never copies unknown files or uses forced worktree removal.
    evidence = safety.inspect(ownerless, settings.commit, declared, config.rebuildable, recovered_head=head)
    if not evidence["safe"]:
        return _blocked(obj, record, evidence["blockers"])
    pin = f"refs/git-kit/recovery/{record['id']}/{head}"
    wt.git(source, "update-ref", pin, head)
    if wt.git(source, "rev-parse", pin) != head:
        return _blocked(obj, record, ["recovery ref does not resolve to the original HEAD"])
    policy.update(recovery=pin, head=head, removing=True)
    obj.save(record)
    evidence = safety.inspect(ownerless, settings.commit, declared, config.rebuildable, recovered_head=head)
    if evidence["head"] != head or not evidence["safe"]:
        return _blocked(obj, record, evidence["blockers"] or ["HEAD changed after pinning"])
    safety.remove_outputs(path, evidence["reproducible"])
    wt.git(source, "worktree", "remove", str(path))
    return _record_removed(obj, record)


def _commit(source: Path, ref: str) -> str | None:
    try:
        return wt.git(source, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 1:
            return None  # --quiet --verify: the ref or object does not exist.
        raise


def _pin_absent(source: Path, record: dict[str, Any]) -> str | None:
    """Recovery ref for a checkout already gone: its branch tip, else its recorded HEAD, else none."""
    branch = record.get("branch")
    head = (_commit(source, f"refs/heads/{branch}") if branch else None) or (
        _commit(source, record["head"]) if record.get("head") else None)
    if head is None:
        return None
    pin = f"refs/git-kit/recovery/{record['id']}/{head}"
    wt.git(source, "update-ref", pin, head)
    return pin


def _record_removed(obj: Lifecycle, record: dict[str, Any]) -> dict[str, Any]:
    policy = record["closeout"]
    record.update(state="removed", holder=None, worker=None, waiting=None, error=None)
    for key in ("blockers", "next_check", "blocked_since", "removing"):
        policy.pop(key, None)
    obj.transition(record, "closeout", "complete")
    return {"id": record["id"], "state": "removed", "recovery": policy["recovery"]}


def run_due(obj: Lifecycle, config: Pool, *, only: set[str] | None = None,
            delivery: str | None = None) -> list[dict[str, Any]]:
    from worktree_lifecycle import atomic_json

    if config.closeout_hours is None:
        return []
    result = []
    now = time.time()
    with _file_lock(obj.state / "claim.lock", blocking=True):
        records = {r["id"]: r for r in obj.read_records() if r.get("closeout")}
        if delivery is not None:
            journals = [_journal(obj, delivery)]
        else:
            journals = sorted((obj.state / "closeouts").glob("*.json")) if only is None else []
        for journal in journals:
            intent = read_object(journal)
            if intent.get("complete"):
                continue
            for item in intent["members"]:
                if item["id"] not in records:  # A finished member is in the archive.
                    found = obj.lookup(item["id"])
                    if found and found.get("closeout"):
                        records[item["id"]] = found
            selected = [records[item["id"]] for item in intent["members"]
                        if item["id"] in records and records[item["id"]]["closeout"]["generation"] == item["generation"]]
            if len(selected) != len(intent["members"]):
                result.append({"work_id": intent["work_id"], "state": "pending",
                               "blockers": ["a recorded checkout or its generation changed"]})
                continue
            pending = [r for r in selected if r["state"] not in TERMINAL]
            if not pending:
                atomic_json(journal, {**intent, "complete": True})
                continue
            target = intent["target"]
            try:
                _check_delivery_target(obj, target)
                delivered = bool(intent.get("observed")) or _delivered(obj.repo, target)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                result.append({"work_id": intent["work_id"], "state": "pending", "blockers": [str(exc)]})
                continue
            if delivered:
                if not intent.get("observed"):
                    atomic_json(journal, {**intent, "observed": True})
                heads = {item["id"]: item["head"] for item in intent["members"]}
                for record in pending:
                    if record["closeout"].get("requested") in {"finish", "handoff"}:
                        continue
                    record["closeout"]["requested"] = "delivery"
                    record["closeout"]["delivery_head"] = heads[record["id"]]
                    obj.save(record)
        for record in records.values():
            if record["state"] in TERMINAL or (only is not None and record["id"] not in only):
                continue
            if not _close_requested(record, now):
                continue
            if only is None and record["closeout"].get("next_check", 0) > now:
                continue
            try:
                result.append(_reclaim(obj, record))
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
                result.append(_blocked(obj, record, [detail]))
    return result


def reconcile_delivery(obj: Lifecycle, work_id: str) -> dict[str, Any]:
    obj.initialize()
    config = obj.clone_upstream(obj.source()).config.pool
    intent = read_object(_journal(obj, work_id))
    if not intent:
        raise ValueError(f"No delivery intent recorded for {work_id}")
    selected = {member["id"] for member in intent["members"]}
    results = run_due(obj, config, only=selected, delivery=work_id)
    records = {item["id"]: obj.lookup(item["id"]) for item in intent["members"]}
    pending = [item["id"] for item in intent["members"] if records[item["id"]] is None
               or records[item["id"]].get("closeout", {}).get("generation") != item["generation"]
               or records[item["id"]]["state"] not in TERMINAL]
    return {"outcome": "pending" if pending else "complete", "work_id": work_id,
            "pending": pending, "worktrees": results}


def finish(obj: Lifecycle, *, work_id: str | None = None, task: str | None = None,
           checkout: str | None = None, handoff_ref: str | None = None,
           handoff_sha: str | None = None, claim: str | None = None) -> dict[str, Any]:
    obj.initialize()
    config = obj.clone_upstream(obj.source()).config.pool
    if config.closeout_hours is None:
        raise ValueError("Set pool.closeout_hours before using finish")
    if bool(handoff_ref) != bool(handoff_sha):
        raise ValueError("Hand-off requires both --handoff-ref and --handoff-sha")
    portable = None
    if handoff_ref and handoff_sha:
        portable = _target(handoff_ref, handoff_sha)
        if not _delivered(obj.repo, portable):
            raise ValueError("Hand-off revision is not reachable from the advertised remote branch tip")
    with _file_lock(obj.state / "claim.lock", blocking=True):
        records = _members(obj, work_id=work_id, task=task, checkout=checkout)
        if records:
            if checkout is not None and claim is None:
                raise ValueError("Finish by ID requires the exact checkout's --claim token")
            _authorize(records, claim)
        if portable and any(not _contains(obj.repo, portable["sha"], wt.git(obj.record_path(r), "rev-parse", "HEAD"))
                            for r in records):
            raise ValueError("A checkout contains work outside the portable hand-off revision")
        for record in records:
            policy = record["closeout"]
            policy.pop("delivery_head", None)
            if portable:
                policy["portable"] = portable
            else:
                policy.pop("portable", None)
            policy["requested"] = "handoff" if portable else "finish"
            obj.save(record)
    results = run_due(obj, config, only={r["id"] for r in records})
    return {"outcome": "pending" if any(r["state"] == "pending" for r in results) else "complete",
            "worktrees": results}


def _claimed_checkout(obj: Lifecycle, checkout: Path) -> dict[str, Any] | None:
    identity = path_identity(Path(wt.git(checkout, "rev-parse", "--show-toplevel")))
    return next((record for record in obj.read_records() if record.get("holder")
                 and record.get("closeout") and path_identity(Path(record["path"])) == identity), None)


def opted_in(obj: Lifecycle) -> bool:
    """This user has started the lifecycle for this repository: initialized it or begun migrating to it.

    Repository settings enable the lifecycle for every clone, but each user opts in by taking a
    checkout or migrating. Until then no claim can exist, so read-only checks have nothing to find.
    """
    return (obj.state / "namespace.json").exists() or (obj.state / "migration.json").exists()


def identify(obj: Lifecycle, checkout: Path) -> dict[str, Any]:
    # A push hook runs this for everyone who pushes. A user who never opted in has no claim, and
    # legacy worktrees under their namespace are theirs to keep, not a reason to refuse the push.
    if not opted_in(obj):
        return {"outcome": "unmanaged"}
    obj.gate()
    record = _claimed_checkout(obj, checkout)
    if record is None:
        return {"outcome": "unmanaged"}
    policy = record["closeout"]
    if _close_requested(record, time.time()):
        raise ValueError("This checkout claim is finishing or expired")
    return {"outcome": "managed", "id": record["id"], "claim": record["holder"]["claim"],
            "work_id": policy["work_id"], "purpose": policy["purpose"]}


def register_resource(obj: Lifecycle, checkout: Path, claim: str, name: str, receipt: dict[str, Any]) -> dict[str, Any]:
    obj.gate()
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name):
        raise ValueError("Resource name must contain lowercase letters, numbers, or hyphens")
    with _file_lock(obj.state / "claim.lock", blocking=True):
        record = _claimed_checkout(obj, checkout)
        if not record or record["holder"]["claim"] != claim:
            raise ValueError("Preview resource registration requires the current claim for this checkout")
        policy = record["closeout"]
        if policy["purpose"] != "preview" or policy.get("removing"):
            raise ValueError("Resource registration requires a preview checkout whose removal has not begun")
        resources = policy.setdefault("resources", {})
        if name in resources and resources[name] != receipt:
            raise ValueError("Resource receipt changed; register a new resource name for the new assignment")
        if name not in resources:
            policy.pop("resources_closed", None)
        resources[name] = receipt
        obj.save(record)
    return {"outcome": "registered", "id": record["id"]}


def renew(obj: Lifecycle, claim: str) -> dict[str, Any]:
    obj.gate()
    with _file_lock(obj.state / "claim.lock", blocking=True):
        record = next((r for r in obj.read_records() if (r.get("holder") or {}).get("claim") == claim), None)
        hours = obj.settings.config.pool.closeout_hours
        if not record or not record.get("closeout") or hours is None:
            raise ValueError("An active closeout claim is required to renew")
        policy = record["closeout"]
        if _close_requested(record, time.time()):
            raise ValueError("An expired or finishing claim cannot be renewed")
        policy["expires_at"] = time.time() + hours * 3600
        obj.save(record)
    return {"id": record["id"], "expires_at": policy["expires_at"]}
