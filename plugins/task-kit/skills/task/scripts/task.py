"""task.py -- the task-system CLI entry point (spec section 7).

One entry point with verb subcommands. The CLI exposes 16 verbs:
``init``, ``list``, ``show``, ``status``, ``validate``,
``work``, ``update``, ``items``, ``close``, ``reopen``,
``archive``, ``delete``, ``move``, ``review``, ``sessions``, and ``answers``.

Conventions (spec 7.1): exit 0 on success, non-zero on failure/block;
findings print to stderr. ``validate`` exits 0 iff there are no errors AND no
warnings; the classification prints to stdout. Advisory ``note:`` lines
(the document-size approaching-budget / dominant-section / session-diary
signals) also print to stderr but are NOT findings -- they never affect the
exit code. ``init`` prints the created
folder path to stdout on success; on failure the reason/findings go to
stderr (and no partial folder is left behind).

Read-op conventions (Step 3):
- ``list`` prints stable, parseable task lines in two default sections:
  ``Open tasks:`` (active/blocked) and ``Deferred tasks:`` (purposefully put
  on hold, intended to be resumed later). By default, a local closed task is
  skipped after reading its task.yaml status; ``--status closed`` validates
  and lists it. Each task line
  is ``id  status  priority  last_update  title`` (two-space separated;
  absent fields ``-``; ``last_update`` is the latest ISO date in dated
  ``log.md`` entries). Explicit ``--status`` prints only matching task lines.
  A task hidden until a later date (``task.hidden_until``) is left out; with
  ``--include-hidden`` its line ends ``(hidden until YYYY-MM-DD)``.
  Discovery notes go to stderr. Exit 0 even when empty.
- ``show <ref>`` prints the selected task.yaml fields, then one ``working:``
  line per working-session registration of the task (``working: -`` without
  any); non-zero with a reason on stderr when the ref is unresolvable or the
  folder is not readable locally (archived / orphaned / remote).
- ``status <ref>`` is the spec's one INFERENCE verb (spec 7.1): a background
  agent summarizes the task. The script side implemented here is the
  SUBSTRATE ONLY -- classification + findings + the raw material
  (task.yaml fields, document paths, the parsed task_items). The
  summarization itself is dispatched by the skill layer (Step 6), not by
  this script.
- ``items <ref>`` enumerates the task's open items (the plan.md
  ``task_items`` unit; design/task-items-design.md section 8): one parseable
  line per item -- ``id  state  priority  title`` (two-space separated,
  absent priority ``-``), sorted by priority then block order;
  ``--state``/``--priority`` filter.
  Findings about the block go to stderr as notes (validate is the gate that
  reports them as findings); exit 0 even when empty. Non-zero with a reason
  only when the ref is unresolvable or the folder is not readable locally
  (archived / orphaned / remote) -- matching ``show``.

State-op conventions (Step 4):
- ``work <ref>`` exits non-zero when no folder exists at the ref (a mistyped
  path must fail, not scaffold a task -- ``--init`` opts into the explicit
  promotion), when validate blocks (ANY error or warning), when the ref is
  remote, or when an opted-in auto-init fails -- findings to stderr. On pass it
  prints to stdout a single
  initialization block: a ``== task init ... ==`` header, one
  ``Skill(skill: "<name>")`` line per merged skill
  (``state_ops.BASELINE_SKILLS`` then the task's own ``skills_to_invoke``,
  deduped), an ``agent_hint: <name>`` dispatch hint line when present, and
  a closing ``== then: start ... ==`` directive (the skill layer acts on
  these; the script only emits them). After the gate passes, inside a Claude
  Code subprocess, ``work`` also registers the calling session as working the
  task and publishes the record (see ``sessions`` below); that changes neither
  stdout nor the exit code -- it adds ``session:`` lines on stderr.
- ``update <ref>`` applies the explicit ref. Prints the
  re-validation classification to stdout and findings to stderr; exits 0 iff
  there are no findings -- but the field edits persist regardless (update is
  a write op; validate reports). List-valued flags (``--depends-on``,
  ``--blocked-by``, ``--skill-to-invoke``, ``--durable-output``) are
  repeatable and REPLACE the stored list (no append/remove micro-ops in v1).
  ``--hidden-until YYYY-MM-DD`` hides the task from list/review until that
  date; ``--hidden-until none`` removes the field; a bad date exits non-zero
  before anything is written.
  ``--durable-output`` declares a document that OUTLIVES the task, by its
  path in the owning repo; archive verifies each declaration still resolves
  outside the folder it is about to park or delete.
- ``close <ref>`` prints ``closed: <id>``; ``reopen <ref>`` prints the
  re-validation classification (exit 0 iff no findings, like ``update``).

Working-session conventions:
- A registration lasts from ``work`` until hand-off or explicit release.
  Harness exit, crash and resume do not end it.
  The record lives in ``<task root>/.sessions/<host id>.yaml`` and is committed
  and pushed with the tasks' own repository. ``list``, ``show``, ``status``
  and ``sessions`` only READ it (offline, no writes).
- ``sessions [list] [--scope project|all] [--format text|json]`` lists the
  registrations with their state (``running`` / ``not running`` on the machine
  that wrote them, ``unverified`` on any other) and this machine's pending
  files. ``sessions release <ref> [--all-local]`` removes this machine's
  registration of the caller's session (every local one with ``--all-local``)
  and publishes. ``sessions handoff <ref>`` runs the project's configured
  hand-off check before release. ``sessions publish`` publishes pending files.
- ``list`` appends `` [working: <host> <state> <age>; ...]`` to a task line that
  has registrations and gains ``sessions`` per task in ``--format json|yaml``.
- ``~/.claude/task.local.yaml`` ``sessions:`` takes ``record`` (false turns
  recording off) and ``host`` (replaces the derived host id).
- ``~/.claude/task.local.yaml`` ``manage:`` takes ``commit`` (false stops
  ``task-kit manage`` mutations from committing the task files they write).

Location-op conventions (Step 5):
- ``archive <ref>`` prints ``archived: <id>`` plus the closure-policy
  disposition. tmp -> folder moved to tmp/archived-tasks/<stub>. Non-tmp:
  version control is the record; in a git repo the final state is committed,
  the folder deleted, and the removal committed (never removing the folder
  before its final state is committed); outside a git repo NO git command
  runs -- the final state is recorded, the folder kept, and submission via
  the workspace's VCS (e.g. p4) plus the finishing delete are left to the
  agent/user; where git ignores EVERY file in the folder no commit is
  possible, so the final state is recorded and the folder moved to
  dev/tasks/archived-tasks/<stub>, while a folder git holds only PARTLY is
  kept in place. Non-zero with the refusal reason on
  stderr when the task is not active (closed -> reopen first), the folder is
  missing, the parking spot is occupied, or a git command fails.
- ``delete <ref>`` prints ``deleted: <id>``; accepts an active OR archived
  task -- including one parked at ``<location>/archived-tasks/<stub>`` --
  refuses a dev/tasks folder git can see is dirty (delete never
  auto-commits; outside a git repo, and for a parked folder, the agent owns
  VCS state), then the folder is removed even when tmp.
- ``move <ref> <dest>`` (dest: ``tmp`` or ``dev/tasks``; the stub is
  preserved) prints ``moved: <old> -> <new>`` and the rewritten-document
  count. Non-zero when the source folder is absent or the destination
  already exists (nothing changed).

Usage:
    task.py validate <ref> [--root PATH]
    task.py init <stub|desc> [--dest tmp|dev/tasks] [--type hand-off] [--root PATH]
    task.py list [--scope all|user|project|skill|file] [--target X]
                 [--status S] [--priority P] [--format text|json|yaml]
                 [--include-hidden] [--root PATH]
  task.py review [--scope all|user|project|skill|file] [--target X]
                   [--output PATH|-] [--no-open] [--include-hidden]
                   [--generate-missing-summaries | --no-generate-missing-summaries]
                   [--root PATH]
    task.py show <ref> [--root PATH]
    task.py items <ref> [--state S] [--priority P] [--root PATH]
    task.py status <ref> [--root PATH]
    task.py work <ref> [--self MODEL_ALIAS] [--refresh-policy] [--root PATH]
    task.py update <ref> [--status S] [--priority P] [--description D]
                   [--depends-on PATH ...] [--blocked-by PATH ...]
                   [--agent-hint H] [--skill-to-invoke NAME ...]
                   [--durable-output PATH ...] [--hidden-until DATE|none]
                   [--root PATH]
    task.py close <ref> [--root PATH]
    task.py reopen <ref> [--root PATH]
    task.py archive <ref> [--root PATH]
    task.py delete <ref> [--root PATH]
    task.py move <ref> <dest> [--root PATH]
    task.py sessions [list] [--scope project|all] [--format text|json] [--root PATH]
    task.py sessions release <ref> [--all-local] [--root PATH]
    task.py sessions handoff <ref> [--handoff-ref REF --handoff-sha SHA] [--root PATH]
    task.py sessions publish [--root PATH]
    task.py answers refresh|status|prune --format json --protocol N [--parent DIR ...] [...]
"""

import argparse
import os
import sys
import tempfile
import webbrowser
from pathlib import Path

# Plugins define their own bootstrap-provisioned venv and must run under it
# preferentially: skills_kit_lib is linked onto task-kit's venv by the
# bootstrap shared-libs .pth ("shared_lib_imports": ["skills_kit_lib"]), so a
# bare `python` / `uv run` invocation would miss it. Re-exec under the
# provisioned venv BEFORE the task_system import below (which imports
# skills_kit_lib) -- a no-op when already there. The guard is the vendored,
# stdlib-only bootstrap_guard next to this script; importing it can never
# itself trip the missing-shared-lib failure. See plugins/CLAUDE.md.
from bootstrap_guard import reexec_under_plugin_venv  # noqa: E402

reexec_under_plugin_venv("task-kit")

try:
    from task_system import hidden  # noqa: E402
    from task_system import location_ops  # noqa: E402
    from task_system import orchestrate_policy  # noqa: E402
    from task_system import reference_rewrite  # noqa: E402
    from task_system import resolve  # noqa: E402
    from task_system import list_table  # noqa: E402
    from task_system import sessions_cli  # noqa: E402
    from task_system import state_ops  # noqa: E402
    from task_system.discovery import (  # noqa: E402
        DiscoveryError,
        read_task_block,
    )
    from task_system.init import InitError, init_task  # noqa: E402
    from task_system.listing import (
        TaskListing,
        collect_listing,
        listing_data,
        project_groups,
        section_views,
        serialize_listing,
    )  # noqa: E402
    from task_system.review_html import render_review_html  # noqa: E402
    from task_system import summary_ops  # noqa: E402
    from task_system.state_ops import StateOpError  # noqa: E402
    from task_system.task_items import read_task_items, sort_items  # noqa: E402
    from task_system.types import DEFAULT_TYPE_NAME, context_file, get_type  # noqa: E402
    from task_system.validate import validate_ref  # noqa: E402
except ImportError as exc:
    # Safety net for the installed-but-not-yet-provisioned window: the failed
    # import is itself proof the provisioned venv (shared libs + pyyaml) is
    # not available here. The canonical message below assumes an absent venv,
    # but the ImportError can also be a symptom of something else entirely
    # (e.g. a PermissionError inside a dependency surfacing as an ImportError
    # for an unrelated name) -- print the real exception first so that case
    # stays diagnosable instead of being swallowed by the canonical text.
    print(
        f"[task-kit] underlying error: {type(exc).__name__}: {exc}",
        file=sys.stderr,
    )
    from bootstrap_guard import require_bootstrap

    require_bootstrap(
        "task-kit",
        feature="task system",
        missing="skills_kit_lib/pyyaml",
        force=True,
    )


def _cmd_validate(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    result = validate_ref(args.ref, root)
    print(result.classification)
    _print_findings(result)
    return 0 if result.clean else 1


def _print_findings(result) -> None:
    """Findings (errors + warnings) then advisory notes, all to stderr.
    Notes are not findings: they never affect the exit code."""
    for msg in result.errors:
        print(f"error: {msg}", file=sys.stderr)
    for msg in result.warnings:
        print(f"warning: {msg}", file=sys.stderr)
    for msg in result.notes:
        print(f"note: {msg}", file=sys.stderr)


def _cmd_init(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    try:
        folder = init_task(
            args.stub_or_desc, root, dest=args.dest, task_type=args.task_type
        )
    except InitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(folder)
    return 0


_MERGE_KEY_ORDER = ("policy", "target", "remote")


def _render_value(value: object) -> str:
    """Render one task.yaml field for line output: absent/empty -> ``-``;
    lists comma-joined; multi-line strings continuation-indented."""
    if value is None:
        return "-"
    if isinstance(value, dict):
        # A mapping (task.merge): the stored keys, the known ones first in
        # the contract's order (a YAML writer may sort them), then the rest.
        known = [k for k in _MERGE_KEY_ORDER if k in value]
        rest = [k for k in value if k not in _MERGE_KEY_ORDER]
        return " ".join(f"{k}={value[k]}" for k in (*known, *rest)) or "-"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else "-"
    text = str(value)
    if "\n" in text:
        lines = text.rstrip("\n").split("\n")
        return "\n  ".join(lines)
    return text


def _format_list_line(view) -> str:
    ident = view.id
    if view.status == "remote" and view.host:
        ident = f"{view.id} @{view.host}"
    line = "  ".join(
        [
            ident,
            view.status,
            view.priority or "-",
            view.last_update or "-",
            view.title or "-",
        ]
    )
    if view.hidden:
        line += f"  (hidden until {view.hidden_until})"
    return line + sessions_cli.working_suffix(view.sessions)


def _format_invalid_line(view) -> str:
    """An invalid task's row: the usual columns plus its first validation error."""
    line = _format_list_line(view)
    errors = validate_ref(view.id, view.project_root).errors
    return f"{line}  ({errors[0]})" if errors else line


def _print_listing_diagnostics(listing: TaskListing) -> None:
    for note in listing.notes:
        print(f"note: {note}", file=sys.stderr)
    for warning in listing.warnings:
        print(f"warning: {warning}", file=sys.stderr)


def _collect_listing(
    args: argparse.Namespace, root: Path, *, skip_closed: bool = False
) -> TaskListing | None:
    try:
        listing = collect_listing(
            args.scope,
            root,
            target=args.target,
            status=getattr(args, "status", None),
            priority=getattr(args, "priority", None),
            devroot=getattr(args, "devroot", None),
            include_hidden=args.include_hidden,
            skip_closed=skip_closed,
        )
    except DiscoveryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None
    _print_listing_diagnostics(listing)
    return listing


def _print_task_sections(
    sections: dict[str, list],
    *,
    indent: str = "",
) -> bool:
    printed = False
    invalid = [view for view in sections["other"] if view.status == "invalid"]
    for heading, section, format_line in (
        ("Open tasks:", sections["open"], None),
        ("Deferred tasks:", sections["deferred"], None),
        ("Invalid tasks:", invalid, _format_invalid_line),
    ):
        if not section:
            continue
        if printed:
            print()
        printed = True
        print(indent + heading)
        if format_line is None:
            for line in list_table.format_table(section):
                print(indent + line)
        else:
            for view in section:
                print(indent + format_line(view))
    return printed


def _cmd_list(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    listing = _collect_listing(args, root, skip_closed=args.status is None)
    if listing is None:
        return 1
    if args.format != "text":
        sys.stdout.write(serialize_listing(listing, args.format))
        return 0
    if args.scope == "all":
        projects = project_groups(listing)
        for index, project in enumerate(projects):
            if index:
                print()
            print(f"Project: {project.name}")
            print(f"Root: {project.root}")
            if args.status is None:
                _print_task_sections(section_views(project.views), indent="  ")
            else:
                for line in list_table.format_table(project.views):
                    print("  " + line)
        return 0
    if args.status is None:
        _print_task_sections(section_views(listing.views))
    else:
        for line in list_table.format_table(listing.views):
            print(line)
    return 0



def _cmd_review(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    if args.scope is None:
        args.scope = "all"
    listing = _collect_listing(args, root)
    if listing is None:
        return 1
    generation_failed = False
    if args.generate_missing_summaries:
        try:
            report = summary_ops.answer_missing_orientations(listing, root)
        except Exception as exc:
            print(f"error: orientation answers unavailable: {exc}", file=sys.stderr)
            generation_failed = True
        else:
            for message in report.refusals:
                print(f"error: model answering unavailable: {message}", file=sys.stderr)
            for task_id, reason in report.failed:
                print(f"error: could not answer the orientation of {task_id}: {reason}", file=sys.stderr)
            for note in report.notes:
                print(f"note: {note}", file=sys.stderr)
            generation_failed = report.broken
            if report.answered:
                listing = _collect_listing(args, root)
                if listing is None:
                    return 1
    data = listing_data(listing)
    html = render_review_html(data)
    if str(args.output) == "-":
        sys.stdout.write(html)
        output_path = None
    else:
        if args.output is None:
            handle, temp_name = tempfile.mkstemp(prefix="task-review-", suffix=".html")
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(html)
            output_path = Path(temp_name)
            output_path.chmod(0o600)
        else:
            output_path = args.output.resolve()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(html, encoding="utf-8")
        print(f"review: {output_path}", file=sys.stderr)
        if not args.no_open:
            try:
                opened = webbrowser.open(output_path.as_uri())
                if not opened:
                    print("warning: browser did not accept the review URL", file=sys.stderr)
            except Exception as exc:
                print(f"warning: could not open review in browser: {exc}", file=sys.stderr)
    return 1 if generation_failed else 0


_SHOW_FIELDS = (
    "type",
    "title",
    "status",
    "priority",
    "description",
    "summary",
    "depends_on",
    "blocked_by",
    "agent_hint",
    "skills_to_invoke",
    "durable_outputs",
    "merge",
    "hidden_until",
)


def _cmd_show(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    try:
        resolved = resolve.resolve_ref(args.ref, root)
    except resolve.RefResolutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    folder = resolved.folder(root)
    if not folder.is_dir():
        print(
            f"error: {resolved.canonical}: no task folder readable locally "
            "(archived, orphaned, or remote)",
            file=sys.stderr,
        )
        return 1
    block = read_task_block(folder)
    if block is None:
        print(
            f"error: {resolved.canonical}/task.yaml is missing, unparseable, "
            "or mis-shaped -- run validate",
            file=sys.stderr,
        )
        return 1
    print(f"id: {resolved.canonical}")
    for field in _SHOW_FIELDS:
        print(f"{field}: {_render_value(block.get(field))}")
    reader = sessions_cli.SessionReader()
    records = reader.records_for(root, resolved.location, resolved.stub)
    for note in reader.notes:
        print(f"note: sessions: {note}", file=sys.stderr)
    if records:
        for record in records:
            print(f"working: {sessions_cli.describe_long(record)}")
    else:
        print("working: -")
    return 0


def _items_type(folder: Path):
    """The registered type governing a folder's task_items vocabulary; falls
    back to the default type for a missing/unknown ``type`` so items still
    render (the type finding itself is validate's job)."""
    block = read_task_block(folder) or {}
    type_name = block.get("type")
    ttype = get_type(type_name) if isinstance(type_name, str) else None
    if ttype is None:
        ttype = get_type(DEFAULT_TYPE_NAME)
    assert ttype is not None
    return ttype


def _format_item_line(item) -> str:
    return "  ".join([item.id, item.state, item.priority or "-", item.title])


def _cmd_items(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    try:
        resolved = resolve.resolve_ref(args.ref, root)
    except resolve.RefResolutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    canonical = resolved.canonical
    folder = resolved.folder(root)
    if not folder.is_dir():
        print(
            f"error: {canonical}: no task folder readable locally "
            "(archived, orphaned, or remote)",
            file=sys.stderr,
        )
        return 1
    result = read_task_items(folder, _items_type(folder))
    for msg in result.errors:
        print(f"note: {msg}", file=sys.stderr)
    if not result.block_found:
        print(
            f"note: no task_items block in {canonical}/plan.md -- "
            "pre-contract folder; run the one-time conversion "
            "(handoff-template.md, 'Converting a pre-contract folder')",
            file=sys.stderr,
        )
    items = sort_items(result.items)
    if args.state is not None:
        items = [it for it in items if it.state == args.state]
    if args.priority is not None:
        items = [it for it in items if it.priority == args.priority]
    for item in items:
        print(_format_item_line(item))
    return 0


def _print_state_op_error(exc: StateOpError) -> None:
    print(f"error: {exc}", file=sys.stderr)
    for msg in exc.errors:
        print(f"error: {msg}", file=sys.stderr)
    for msg in exc.warnings:
        print(f"warning: {msg}", file=sys.stderr)


def _emit_work(result, project_root: Path, policy_notice: str | None) -> None:
    """The spec 7.1 work output, framed as ONE initialization block: every
    skill the task needs (baseline + declared, merged by state_ops) as
    Skill(...) lines, the dispatch hint, and the closing directive. The
    skill layer acts on these; the script only emits them.

    The framing lines are load-bearing, not decoration. A single emitted
    list makes the rule "invoke every Skill(...) line printed" -- no
    cross-referencing prose for a requirement the script did not print --
    and the closing directive is what turns a loaded orchestrate skill into
    an actual dispatch (the observed miss was invoking the task's own
    skills and then implementing inline anyway). It also says to START:
    the second observed miss was orienting correctly and then ending the
    turn on an unblocked task, which costs the user a round trip to say
    "go". The final-reply check keeps the same round trip from recurring
    at each phase boundary. The directive keeps task closure and the
    allowed stopping conditions explicit."""
    lines = ["== task init -- invoke each of these now, one Skill call each =="]
    lines.extend(f'Skill(skill: "{skill}")' for skill in result.skills_to_invoke)
    lines.append(f"task_ref: {result.canonical}")
    lines.append(f"task_root: {project_root}")
    if policy_notice:
        lines.append(policy_notice)
    if result.agent_hint is not None:
        lines.append(f"agent_hint: {result.agent_hint}")
    lines.append(
        "== then: start the work now, dispatched per orchestrate -- "
        "do not implement inline in the main context. Before sending a final reply, "
        "check the task's open items. If authorized work can proceed, report the completed phase "
        "in commentary and start the next action. End the turn when the task is closed "
        "(task.py close), the user asks you to pause or redirect, or all remaining "
        "in-scope work is blocked. See references/work-and-hand-off.md Step 3. =="
    )
    print("\n".join(lines), flush=True)


def _cmd_work(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    try:
        result = state_ops.work(args.ref, root, allow_init=args.init)
    except StateOpError as exc:
        _print_state_op_error(exc)
        return 1
    # Registration comes AFTER the gate and BEFORE the initialization block, so an agent reads whether it holds
    # the task before it is told to start. stdout and the exit code are exactly what they were without it, and
    # every outcome (including a refusal) is a `session:` line on stderr.
    for line in sessions_cli.register_for_work(root, result.canonical):
        print(line, file=sys.stderr)
    sys.stderr.flush()
    try:
        session_id = sessions_cli.harness.resolve_identity().session_id
    except sessions_cli.harness.IdentityError:
        session_id = None
    orchestrate_policy.deliver_notice(
        lambda notice: _emit_work(result, root, notice),
        project_root=root,
        session_id=session_id,
        self_ref=orchestrate_policy.model_alias(args.self_ref or os.environ.get(orchestrate_policy.SELF_ENV)),
        report_error=lambda message: print(f"warning: {message}", file=sys.stderr),
        refresh=args.refresh_policy,
    )
    return 0


def _cmd_update(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    try:
        result = state_ops.update(
            args.ref,
            root,
            status=args.status,
            priority=args.priority,
            description=args.description,
            summary=args.summary,
            depends_on=args.depends_on,
            blocked_by=args.blocked_by,
            agent_hint=args.agent_hint,
            skills_to_invoke=args.skills_to_invoke,
            durable_outputs=args.durable_outputs,
            hidden_until=args.hidden_until,
        )
    except StateOpError as exc:
        _print_state_op_error(exc)
        return 1
    validation = result.validation
    print(validation.classification)
    _print_findings(validation)
    if args.summary is not None and summary_ops.orientation_supersedes_summary(
        result.folder, validation.classification
    ):
        print(
            "note: task.summary was written, but this task's orientation answer supersedes it: "
            "list and review show the answer's headline, not task.summary",
            file=sys.stderr,
        )
    # The write persisted either way; the exit code reports the findings
    # (consistent with the validate verb).
    return 0 if validation.clean else 1


def _cmd_close(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    try:
        canonical = state_ops.close(args.ref, root)
    except StateOpError as exc:
        _print_state_op_error(exc)
        return 1
    print(f"closed: {canonical}")
    return 0


def _cmd_reopen(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    try:
        result = state_ops.reopen(args.ref, root)
    except StateOpError as exc:
        _print_state_op_error(exc)
        return 1
    validation = result.validation
    print(validation.classification)
    _print_findings(validation)
    return 0 if validation.clean else 1


def _cmd_archive(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    try:
        result = location_ops.archive_task(args.ref, root)
    except StateOpError as exc:
        _print_state_op_error(exc)
        return 1
    if result.repaired_split:
        print(
            f"repaired split state: {result.canonical} was in two folders; "
            f"the complete copy is at {result.archived_to}, status: "
            "archived; the leftover source folder was removed"
        )
        disposition = f"repaired; lives at {result.archived_to}"
    elif result.folder_removed:
        disposition = (
            "final state committed; folder deleted; version control is the "
            "record"
        )
    elif result.vcs_pending:
        disposition = (
            "final state recorded; folder kept -- not a git workspace, so "
            "submit it with your version control (e.g. p4 submit), then run "
            "delete"
        )
    elif result.vcs_ignored and result.archived_to is not None:
        disposition = (
            f"moved to {result.archived_to}, status: archived -- it is "
            "git-ignored, so version control holds no copy of it and never "
            "will; the parking directory is yours to purge, and delete "
            "removes it PERMANENTLY"
        )
    elif result.vcs_ignored:
        disposition = (
            "final state recorded; folder kept -- git ignores "
            f"{result.vcs_unheld_count} file(s) here, so version control "
            f"holds no copy of THOSE, and holds {result.vcs_held_count} "
            "tracked file(s) here, which is why the folder is neither moved "
            "nor parked (the log entry names both sets); run delete to "
            "remove it PERMANENTLY, or keep it as local scratch"
        )
    else:
        disposition = f"moved to {result.archived_to}, status: archived"
    print(f"archived: {result.canonical} ({disposition})")
    if result.durable_note is not None:
        print(f"note: {result.durable_note}", file=sys.stderr)
    return 0


def _cmd_delete(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    try:
        canonical = location_ops.delete_task(args.ref, root)
    except StateOpError as exc:
        _print_state_op_error(exc)
        return 1
    print(f"deleted: {canonical}")
    return 0


def _cmd_move(args: argparse.Namespace) -> int:
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    try:
        result = reference_rewrite.move_task(
            args.ref, args.dest, root
        )
    except StateOpError as exc:
        _print_state_op_error(exc)
        return 1
    print(f"moved: {result.old_canonical} -> {result.new_canonical}")
    print(f"rewrote {len(result.rewritten_docs)} document(s)")
    return 0


def _cmd_answers(args: argparse.Namespace) -> int:
    """``answers refresh|status|prune``: the same code as ``task-kit answers``, with its flags and its one JSON document."""
    from task_system import answers_cli  # noqa: PLC0415 -- the other verbs need none of its imports

    return answers_cli.main(list(args.answers_args))


def _cmd_sessions(args: argparse.Namespace) -> int:
    root = (getattr(args, "root", None) or Path.cwd()).resolve()
    action = getattr(args, "sessions_action", None) or "list"
    if action == "release":
        return sessions_cli.release_command(root, args.ref, all_local=args.all_local)
    if action == "handoff":
        proof = sessions_cli.HandoffProof(args.handoff_ref, args.handoff_sha)
        return sessions_cli.release_command(root, args.ref, all_local=False, handoff=proof)
    if action == "publish":
        return sessions_cli.publish_command(root)
    return sessions_cli.list_command(
        root,
        scope=getattr(args, "scope", None) or "project",
        output_format=getattr(args, "format", None) or "text",
    )


def _cmd_status(args: argparse.Namespace) -> int:
    # INFERENCE verb, script-side substrate only (see module docstring): the
    # summarization over this material is dispatched by the skill layer
    # (Step 6). This prints classification + findings + the raw material.
    root = (args.root if args.root is not None else Path.cwd()).resolve()
    result = validate_ref(args.ref, root)
    print(f"classification: {result.classification}")
    print(f"id: {result.canonical or '-'}")
    if result.errors or result.warnings:
        print("findings:")
        for msg in result.errors:
            print(f"  error: {msg}")
        for msg in result.warnings:
            print(f"  warning: {msg}")
    else:
        print("findings: none")
    if result.notes:
        print("notes:")
        for msg in result.notes:
            print(f"  note: {msg}")
    if result.canonical is not None and result.classification != "remote":
        folder = root / result.canonical
        if folder.is_dir():
            block = read_task_block(folder)
            if block is not None:
                print("task.yaml:")
                for key, value in block.items():
                    print(f"  {key}: {_render_value(value)}")
            print("documents:")
            for fname in (context_file(folder).name, "plan.md", "log.md"):
                fpath = folder / fname
                suffix = "" if fpath.is_file() else "  (missing)"
                print(f"  {fname}: {fpath}{suffix}")
            # Working-session registrations of the task (read-only).
            found = sessions_cli.location_of(result.canonical)
            reader = sessions_cli.SessionReader()
            records = reader.records_for(root, found[0], found[1]) if found else ()
            if records:
                print("sessions:")
                for record in records:
                    print(f"  {sessions_cli.describe_long(record)}")
            else:
                print("sessions: none")
            for note in reader.notes:
                print(f"note: sessions: {note}", file=sys.stderr)
            # The parsed task_items menu (design section 8): part of the
            # substrate so the summarizer leads with it without re-parsing.
            # Its findings already surface above via validate.
            items_result = read_task_items(folder, _items_type(folder))
            if not items_result.block_found:
                print("items: no task_items block in plan.md (pre-contract)")
            elif not items_result.items:
                print("items: none (empty task_items block)")
            else:
                print("items:")
                for item in sort_items(items_result.items):
                    print(f"  {_format_item_line(item)}")
    print(
        "note: status is an inference verb -- summarization of this material "
        "is dispatched by the skill layer (Step 6); this output is the "
        "script-side substrate only."
    )
    return 0 if result.canonical is not None else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="task", description="Task-system CLI (see SKILL design spec)."
    )
    sub = parser.add_subparsers(dest="verb", required=True)

    p_validate = sub.add_parser(
        "validate", help="Check a task against its type schema; emit findings."
    )
    p_validate.add_argument(
        "ref", help="Task path (tmp/<stub> or dev/tasks/<stub>) or bare stub."
    )
    p_validate.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Project root the ref is relative to (default: cwd).",
    )

    p_init = sub.add_parser(
        "init", help="Create the folder + scaffolding for a new task."
    )
    p_init.add_argument(
        "stub_or_desc",
        help="Folder stub (kebab/safe chars) or a freeform description.",
    )
    p_init.add_argument(
        "--dest",
        choices=["tmp", "dev/tasks"],
        default=resolve.DEFAULT_INIT_DEST,
        help=f"Location for the task folder (default: {resolve.DEFAULT_INIT_DEST}).",
    )
    p_init.add_argument(
        "--type",
        dest="task_type",
        default="hand-off",
        help="Registered task type (default: hand-off).",
    )
    p_init.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Project root the folder is created under (default: cwd).",
    )

    p_list = sub.add_parser(
        "list", help="Enumerate tasks in a scope (folder crawl + reference scan)."
    )
    p_list.add_argument(
        "--scope",
        choices=["all", "user", "project", "skill", "file"],
        default="project",
        help="Discovery scope (default: project).",
    )
    p_list.add_argument(
        "--target",
        default=None,
        help="Scope target: skill name-or-path (scope skill) or document "
        "path (scope file).",
    )
    p_list.add_argument(
        "--status",
        default=None,
        help="Only tasks with this status/classification. Without a status "
        "filter, closed tasks are skipped; use --status closed to list them.",
    )
    p_list.add_argument(
        "--priority", default=None, help="Only tasks with this priority."
    )
    p_list.add_argument(
        "--include-hidden",
        dest="include_hidden",
        action="store_true",
        help="Also list tasks hidden until a later date (task.hidden_until), marked on their line.",
    )
    p_list.add_argument(
        "--format",
        choices=["text", "json", "yaml"],
        default="text",
        help="Output format (default: text; structured formats include summary diagnostics).",
    )
    p_list.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Project root (default: cwd).",
    )

    p_review = sub.add_parser(
        "review",
        help="Build a collapsible HTML review of all discovered non-archived tasks not hidden until a later date.",
    )
    p_review.add_argument(
        "--scope",
        choices=["all", "user", "project", "skill", "file"],
        default=None,
        help="Discovery scope (default: all).",
    )
    p_review.add_argument(
        "--target",
        default=None,
        help="Scope target: skill name-or-path or document path.",
    )
    p_review.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write HTML to PATH; default uses a private temporary file; '-' writes stdout.",
    )
    p_review.add_argument(
        "--no-open",
        action="store_true",
        help="Do not open the generated HTML in the browser.",
    )
    p_review.add_argument(
        "--include-hidden",
        dest="include_hidden",
        action="store_true",
        help="Also review tasks hidden until a later date (task.hidden_until).",
    )
    summary_group = p_review.add_mutually_exclusive_group()
    summary_group.add_argument(
        "--generate-missing-summaries",
        dest="generate_missing_summaries",
        action="store_true",
        help="Answer the orientation question of tasks whose answer is missing, stale or invalid before "
        "rendering (the default). Commits and publishes this machine's answer files; writes neither "
        "task.yaml nor log.md.",
    )
    summary_group.add_argument(
        "--no-generate-missing-summaries",
        dest="generate_missing_summaries",
        action="store_false",
        help="Keep missing/stale summaries visible instead of answering them.",
    )
    p_review.set_defaults(generate_missing_summaries=True)
    p_review.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Project root (default: cwd).",
    )

    p_show = sub.add_parser(
        "show", help="Print one task's selected task.yaml fields (no inference)."
    )
    p_show.add_argument(
        "ref", help="Task path (tmp/<stub> or dev/tasks/<stub>) or bare stub."
    )
    p_show.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Project root the ref is relative to (default: cwd).",
    )

    p_items = sub.add_parser(
        "items",
        help="Enumerate the task's open items (the plan.md task_items unit): "
        "one line per item -- id  state  priority  title -- sorted by "
        "priority then block order.",
    )
    p_items.add_argument(
        "ref",
        help="Task path (tmp/<stub> or dev/tasks/<stub>) or bare stub.",
    )
    p_items.add_argument(
        "--state",
        default=None,
        help="Only items in this state (available | in-flight | "
        "blocked-user | deferred).",
    )
    p_items.add_argument(
        "--priority", default=None, help="Only items with this priority."
    )
    p_items.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Project root the ref is relative to (default: cwd).",
    )
    p_status = sub.add_parser(
        "status",
        help="Print the script-side substrate for the status summary: "
        "classification, findings, and raw material (task.yaml fields, "
        "document paths). status is an INFERENCE verb -- the summarization "
        "itself is dispatched by the skill layer (Step 6), not this script.",
    )
    p_status.add_argument(
        "ref", help="Task path (tmp/<stub> or dev/tasks/<stub>) or bare stub."
    )
    p_status.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Project root the ref is relative to (default: cwd).",
    )

    def add_state_op_parser(name: str, help_text: str):
        p = sub.add_parser(name, help=help_text)
        p.add_argument(
            "ref",
            help="Task path (tmp/<stub> or dev/tasks/<stub>) or bare stub.",
        )
        p.add_argument(
            "--root",
            type=Path,
            default=None,
            help="Project root the ref is relative to (default: cwd).",
        )
        return p

    p_work = add_state_op_parser(
        "work",
        "Prepare an EXISTING task for work (a missing folder is an error; "
        "gated by validate -- errors AND warnings block).",
    )
    p_work.add_argument(
        "--self", dest="self_ref", metavar="MODEL_ALIAS",
        help=f"Your model alias for policy notice delivery (defaults to {orchestrate_policy.SELF_ENV}).",
    )
    p_work.add_argument(
        "--refresh-policy", action="store_true",
        help="Request a fresh orchestrate policy render after policy changes.",
    )
    p_work.add_argument(
        "--init",
        action="store_true",
        help=(
            "Scaffold the task folder when the ref has none, then work it "
            "(explicit promotion). Without this flag a missing folder is an "
            "error, so a mistyped path fails instead of creating a task."
        ),
    )
    p_update = add_state_op_parser(
        "update",
        "Upsert + refresh: init when absent, apply task.yaml field edits, "
        "append the dated log.md entry, re-validate.",
    )
    p_update.add_argument(
        "--status", default=None, help="Set task.status (type vocabulary)."
    )
    p_update.add_argument(
        "--priority", default=None, help="Set task.priority (e.g. P1)."
    )
    p_update.add_argument(
        "--description", default=None, help="Set task.description."
    )
    p_update.add_argument(
        "--summary", default=None,
        help="Set task.summary (the legacy one-line summary; a task's orientation answer supersedes it)."
    )
    p_update.add_argument(
        "--depends-on",
        dest="depends_on",
        action="append",
        default=None,
        metavar="PATH",
        help="Set a depends_on entry (repeatable; REPLACES the stored list).",
    )
    p_update.add_argument(
        "--blocked-by",
        dest="blocked_by",
        action="append",
        default=None,
        metavar="PATH",
        help="Set a blocked_by entry (repeatable; REPLACES the stored list).",
    )
    p_update.add_argument(
        "--agent-hint", dest="agent_hint", default=None, help="Set task.agent_hint."
    )
    p_update.add_argument(
        "--skill-to-invoke",
        dest="skills_to_invoke",
        action="append",
        default=None,
        metavar="NAME",
        help="Set a skills_to_invoke entry (repeatable; REPLACES the stored "
        "list).",
    )
    p_update.add_argument(
        "--durable-output",
        dest="durable_outputs",
        action="append",
        default=None,
        metavar="PATH",
        help="Declare a document this task produced that OUTLIVES it: a "
        "repo-relative path in the owning repo, outside the task folder "
        "(repeatable; REPLACES the stored list). archive verifies each one "
        "still has a home.",
    )
    p_update.add_argument(
        "--hidden-until",
        dest="hidden_until",
        default=None,
        metavar="DATE",
        help="Hide the task from list and review until this date (YYYY-MM-DD, local time); "
        "'none' removes the field. By-name verbs still work on a hidden task.",
    )
    add_state_op_parser(
        "close",
        "Mark an active task closed; keep the folder.",
    )
    add_state_op_parser(
        "reopen",
        "Reverse a terminal state back to active (the folder must still "
        "exist); re-validate.",
    )
    add_state_op_parser(
        "archive",
        "Archive an active task per the closure policy: tmp -> status "
        "archived, folder moved to tmp/archived-tasks/<stub>; non-tmp -> "
        "version control is the record (git repo: commit final state, "
        "delete folder, commit removal; other/no VCS: record final state, "
        "keep folder for the agent to submit + delete; git ignores EVERY "
        "file: record final state, move folder to "
        "dev/tasks/archived-tasks/<stub>; git holds some of it: record final "
        "state, keep folder in place).",
    )
    add_state_op_parser(
        "delete",
        "Remove the folder even when tmp (unconditional removal). Accepts "
        "an active or archived task, including one parked at "
        "<location>/archived-tasks/<stub>; refuses a dev/tasks folder git "
        "can see is dirty (never auto-commits).",
    )
    p_move = add_state_op_parser(
        "move",
        "Relocate the task folder to the other location root and rewrite "
        "every task_list reference to the new path.",
    )
    p_move.add_argument(
        "dest",
        choices=["tmp", "dev/tasks"],
        help="Destination location root (the stub is preserved).",
    )

    p_sessions = sub.add_parser(
        "sessions",
        help="Working-session registrations: list them (default), release this "
        "machine's registration of a task, hand off work, or publish pending session files. A "
        "registration is made by `work` and ends at hand-off.",
    )
    # A flag declared on the parser AND a subparser is overwritten by the subparser's default, so every subparser
    # copy defaults to SUPPRESS and the value is read with getattr (see plugins/CLAUDE.md).
    p_sessions.add_argument("--root", type=Path, default=None, help="Project root (default: cwd).")
    p_sessions.add_argument("--scope", choices=["project", "all"], default="project",
                            help="List the current project's task roots (default) or every configured project's.")
    p_sessions.add_argument("--format", choices=["text", "json"], default="text",
                            help="Output format for the listing (default: text).")
    sessions_sub = p_sessions.add_subparsers(dest="sessions_action", required=False)
    p_sessions_list = sessions_sub.add_parser(
        "list", help="List registrations with their states and this machine's pending files (the default).")
    p_sessions_list.add_argument("--root", type=Path, default=argparse.SUPPRESS, help="Project root (default: cwd).")
    p_sessions_list.add_argument("--scope", choices=["project", "all"], default=argparse.SUPPRESS,
                                 help="List the current project's task roots (default) or every configured project's.")
    p_sessions_list.add_argument("--format", choices=["text", "json"], default=argparse.SUPPRESS,
                                 help="Output format (default: text).")
    p_sessions_release = sessions_sub.add_parser(
        "release",
        help="Remove this machine's registration of the calling session on <ref>, then publish. "
        "--all-local removes every registration this machine holds for the task.",
    )
    p_sessions_release.add_argument(
        "ref", help="Task path (tmp/<stub> or dev/tasks/<stub>) or bare stub.")
    p_sessions_release.add_argument(
        "--all-local", dest="all_local", action="store_true",
        help="Release every registration this machine holds for the task (the human's explicit cleanup).")
    p_sessions_release.add_argument("--root", type=Path, default=argparse.SUPPRESS,
                                    help="Project root the ref is relative to (default: cwd).")
    p_sessions_handoff = sessions_sub.add_parser(
        "handoff", help="Check that work can move to another machine, then release the calling session.")
    p_sessions_handoff.add_argument("ref", help="Task path or bare task stub.")
    p_sessions_handoff.add_argument("--handoff-ref", help="Published continuation branch, for example origin/feature.")
    p_sessions_handoff.add_argument("--handoff-sha", help="Exact published continuation commit.")
    p_sessions_handoff.add_argument("--root", type=Path, default=argparse.SUPPRESS,
                                    help="Stable project checkout the ref is relative to (default: cwd).")
    p_sessions_publish = sessions_sub.add_parser(
        "publish", help="Commit and publish this machine's pending session files (drains an offline registration).")
    p_sessions_publish.add_argument("--root", type=Path, default=argparse.SUPPRESS,
                                    help="Project root (default: cwd).")

    p_answers = sub.add_parser(
        "answers",
        help="Task answers (refresh, status, prune): the same command as `task-kit answers`, run with "
        "`--format json --protocol N`. Writes one JSON document to stdout.",
    )
    p_answers.add_argument(
        "answers_args", nargs=argparse.REMAINDER, metavar="VERB [OPTIONS]",
        help="Passed to `task-kit answers` unchanged: refresh|status|prune --format json --protocol N "
        "[--parent DIR ...] [--allow CLASSES] [--batch N] [--stop-file PATH] [--deadline-s N].",
    )

    args = parser.parse_args(argv)
    if args.verb == "validate":
        return _cmd_validate(args)
    if args.verb == "init":
        return _cmd_init(args)
    if args.verb == "list":
        return _cmd_list(args)
    if args.verb == "review":
        return _cmd_review(args)
    if args.verb == "show":
        return _cmd_show(args)
    if args.verb == "items":
        return _cmd_items(args)
    if args.verb == "status":
        return _cmd_status(args)
    if args.verb == "work":
        return _cmd_work(args)
    if args.verb == "update":
        return _cmd_update(args)
    if args.verb == "close":
        return _cmd_close(args)
    if args.verb == "reopen":
        return _cmd_reopen(args)
    if args.verb == "archive":
        return _cmd_archive(args)
    if args.verb == "delete":
        return _cmd_delete(args)
    if args.verb == "move":
        return _cmd_move(args)
    if args.verb == "sessions":
        return _cmd_sessions(args)
    if args.verb == "answers":
        return _cmd_answers(args)
    parser.error(f"unknown verb: {args.verb}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
