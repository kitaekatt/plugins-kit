"""Claude-first plugin-root CLI for the opt-in lifecycle."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from worktree_config import read_object
from worktree_lifecycle import Lifecycle, claim_for_agent, configure_repository
from worktree_pool import remote_url
from worktree_safety import process_identity
import worktree_closeout as closeout
import worktrees as wt


def lifecycle_off(repo: Path) -> bool:
    """Check hook applicability before validating enabled lifecycle settings."""
    try:
        repo = wt.project_root(repo)
        remote_url(repo)
    except (ValueError, subprocess.CalledProcessError):
        return True
    raw = read_object(repo / ".claude/bootstrap.json").get("git_kit", {}).get("worktrees")
    return raw is None or (isinstance(raw, dict) and raw.get("enabled", False) is False)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    agent_help = "Claim ID, unique among live claims (for example the task name)"
    configure = commands.add_parser("configure")
    mode = configure.add_mutually_exclusive_group(required=True)
    mode.add_argument("--propose", action="store_true")
    mode.add_argument("--apply", type=Path, metavar="APPROVED_JSON")
    take = commands.add_parser("take")
    take.add_argument("--agent", required=True, help=agent_help)
    take.add_argument("--session", required=True)
    take.add_argument("--task")
    take.add_argument("--work-id")
    take.add_argument("--purpose", default="development", choices=closeout.PURPOSES)
    take.add_argument("--wait", type=int, metavar="SECONDS",
                      help="Wait for a prepared spare (default: 120 in stable pools, 0 otherwise)")
    adopt = commands.add_parser("adopt")
    adopt.add_argument("--id", required=True)
    adopt.add_argument("--agent", required=True, help=agent_help)
    adopt.add_argument("--session", required=True)
    for command in (take, adopt):
        holder = command.add_mutually_exclusive_group()
        holder.add_argument("--holder-pid", type=int, help="Explicit fallback when no Claude session ancestor exists")
        holder.add_argument("--holder-executable", metavar="NAME", help="Use the nearest live ancestor with this executable basename")
    parked = commands.add_parser("parked")
    scope = parked.add_mutually_exclusive_group()
    scope.add_argument("--session")
    scope.add_argument("--task")
    close = commands.add_parser("check-task-close")
    close.add_argument("--task", required=True)
    close.add_argument("--task-ref", help="Also match this canonical task ref")
    close.add_argument("--json", action="store_true")
    discard = commands.add_parser("discard")
    discard.add_argument("--id", required=True)
    discard_mode = discard.add_mutually_exclusive_group(required=True)
    discard_mode.add_argument("--propose", action="store_true")
    discard_mode.add_argument("--apply", type=Path, metavar="APPROVED_JSON")
    discard.add_argument("--force", action="store_true", help="Grants no discard authority")
    release = commands.add_parser("release")
    named = release.add_mutually_exclusive_group(required=True)
    named.add_argument("--claim")
    named.add_argument("--agent", help="the take --agent value")
    prepare = commands.add_parser("prepare-finish", help="Record the expected delivery before publishing")
    prepare.add_argument("--work-id", required=True)
    prepare.add_argument("--ref", required=True)
    prepare.add_argument("--sha", required=True)
    prepare.add_argument("--claim", required=True)
    reconcile_finish = commands.add_parser("reconcile-finish", help="Check delivery and retry the prepared group")
    reconcile_finish.add_argument("--work-id", required=True)
    finish = commands.add_parser("finish", help="Close eligible worktrees and preserve their commits")
    selection = finish.add_mutually_exclusive_group(required=True)
    selection.add_argument("--work-id")
    selection.add_argument("--task")
    selection.add_argument("--id")
    finish.add_argument("--handoff-ref")
    finish.add_argument("--handoff-sha")
    finish.add_argument("--claim", help="Token of the current checkout claim")
    renew = commands.add_parser("renew", help="Renew an unexpired claim")
    renew.add_argument("--claim", required=True)
    commands.add_parser("identify", help="Read the claim for this checkout")
    resource = commands.add_parser("register-resource", help="Record an exact preview resource receipt")
    resource.add_argument("--claim", required=True)
    resource.add_argument("--name", required=True)
    resource.add_argument("--receipt", required=True)
    schedule = commands.add_parser("schedule", help="Manage periodic maintenance on macOS")
    schedule.add_argument("action", choices=("install", "status", "remove"))
    schedule.add_argument("--interval", type=int)
    reap = commands.add_parser("reap-aged", help="Below the disk floor only: list (or --apply: retire) linked worktrees "
                               "older than --min-hours that no live process or live claim holder uses. Run by hand "
                               "from a Claude session, never from the schedule.")
    reap.add_argument("--min-hours", type=int, default=72)
    reap.add_argument("--apply", action="store_true")
    status = commands.add_parser("status")
    status.add_argument("--json", action="store_true")
    commands.add_parser("config", help="Read effective lifecycle settings")
    commands.add_parser("list", help="Alias for status")
    for name in ("new", "remove"):
        legacy = commands.add_parser(name, help="Refuse raw lifecycle mutation")
        legacy.add_argument("legacy_arguments", nargs=argparse.REMAINDER)
    pool = commands.add_parser("pool", help="Compatibility aliases for maintenance and status")
    pool.add_argument("pool_command", choices=["refill", "status"])
    pool.add_argument("--background", action="store_true")
    pool.add_argument("--log", action="store_true")
    pool.add_argument("--quiet-if-off", action="store_true")
    maintenance = commands.add_parser("maintenance", help=argparse.SUPPRESS)
    maintenance.add_argument("--closeouts-only", action="store_true")
    migration_help = ("Inventory or apply legacy worktree cutover; exit Claude sessions whose cwd or open files "
                      "are inside candidate worktrees. Sessions elsewhere are reported as ignored_claude_processes; "
                      "uncertain process evidence blocks migration.")
    migrate = commands.add_parser("migrate", help=migration_help, description=migration_help)
    migration_mode = migrate.add_mutually_exclusive_group(required=True)
    migration_mode.add_argument("--inventory", action="store_true")
    migration_mode.add_argument("--apply", action="store_true")
    migrate.add_argument("--clone", action="append", type=Path, default=[], help="Include another source clone outside discovered locations")
    for child in commands.choices.values():
        child.add_argument("--repo", type=Path, default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    obj = None
    try:
        if args.command == "configure":
            result = configure_repository(args.repo, read_object(args.apply) if args.apply else None)
            if args.apply:
                try:
                    result["maintenance"] = Lifecycle(args.repo).request_maintenance()
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    # Upstream can still hold the settings this apply replaces
                    # (for example legacy ones). The file is written; report why
                    # no maintenance pass started.
                    detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc)
                    result["maintenance"] = {"outcome": "failed", "reason": detail}
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "pool" and args.quiet_if_off and lifecycle_off(args.repo):
            return 0
        if args.command == "check-task-close" and lifecycle_off(args.repo):
            print(json.dumps({"allowed": True, "parked": []}))
            return 0
        if args.command == "identify" and lifecycle_off(args.repo):
            print(json.dumps({"outcome": "unmanaged"}))
            return 0
        obj = Lifecycle(args.repo)
        if args.command in {"new", "remove"}:
            raise ValueError("Raw lifecycle mutation is unavailable; configure --propose, then take --agent --session or release --claim; legacy worktrees require migration")
        if args.command == "take":
            result = obj.take(args.agent, args.session, args.task,
                              process=process_identity(args.holder_pid) if args.holder_pid is not None else None,
                              holder_executable=args.holder_executable,
                              wait_seconds=args.wait,
                              work_id=args.work_id, purpose=args.purpose,
                              progress=lambda message: print(f"git-kit worktrees: {message}", file=sys.stderr, flush=True))
        elif args.command == "adopt":
            result = obj.adopt(args.id, args.agent, args.session,
                               process=process_identity(args.holder_pid) if args.holder_pid is not None else None,
                               holder_executable=args.holder_executable)
        elif args.command == "parked":
            result = obj.parked(session=args.session, task=args.task)
        elif args.command == "check-task-close":
            result = obj.check_task_close(args.task, args.task_ref)
            result.pop("maintenance", None)
        elif args.command == "discard":
            result = obj.discard(args.id, approved=read_object(args.apply) if args.apply else None, force=args.force)
        elif args.command == "release":
            result = obj.release(args.claim or claim_for_agent(obj, args.agent))
        elif args.command == "prepare-finish":
            result = obj.prepare_finish(args.work_id, args.ref, args.sha, args.claim)
        elif args.command == "reconcile-finish":
            result = obj.reconcile_finish(args.work_id)
        elif args.command == "finish":
            result = obj.finish(work_id=args.work_id, task=args.task, checkout=args.id,
                                handoff_ref=args.handoff_ref, handoff_sha=args.handoff_sha, claim=args.claim)
        elif args.command == "renew":
            result = closeout.renew(obj, args.claim)
        elif args.command == "identify":
            result = closeout.identify(obj, args.repo)
        elif args.command == "register-resource":
            receipt = json.loads(args.receipt)
            if not isinstance(receipt, dict):
                raise ValueError("Resource receipt must be a JSON object")
            result = closeout.register_resource(obj, args.repo, args.claim, args.name, receipt)
        elif args.command == "schedule":
            from worktree_schedule import schedule

            result = schedule(obj, args.action, interval_seconds=args.interval)
        elif args.command == "reap-aged":
            from worktree_age import reap_aged

            if args.min_hours < 1:
                raise ValueError("--min-hours must be at least 1")
            result = reap_aged(obj, args.min_hours, apply=args.apply)
            if any(row.get("state") == "blocked" for row in result["worktrees"]):
                result["outcome"] = "failed"
        elif args.command == "migrate":
            result = obj.migrate(apply=args.apply, clones=args.clone)
        elif args.command in {"status", "list", "config"}:
            result = obj.status()
        elif args.command == "pool":
            if args.pool_command == "status":
                result = obj.status()
            elif args.background:
                result = obj.request_maintenance()
            else:
                result = obj.maintain()
        else:
            result = obj.maintain(closeouts_only=args.closeouts_only)
        print(json.dumps(result, indent=2))
        if args.command == "take":
            # The JSON path is easy to miss in a long object; end on one plain line.
            print(f"git-kit worktrees: worktree path: {result['path']}", file=sys.stderr, flush=True)
        return 2 if result.get("outcome") in {"failed", "pending"} else 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        if obj is not None and args.command in {"new", "remove"}:
            detail = f"{detail}; maintenance: {json.dumps(obj.request_maintenance())}"
        if args.command == "check-task-close":
            print(json.dumps({"allowed": False, "parked": [], "error": detail}))
        print(f"git-kit worktrees: {detail}", file=sys.stderr)
        return 4 if "READY_POOL_EMPTY" in str(detail) else 2
