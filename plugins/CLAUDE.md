# plugins/ -- plugin implementation conventions

Implementation-level conventions for the plugin code under this directory. Repo
orientation, the publish flow, and the bootstrap engine overview live in the
root `CLAUDE.md`; this file is the home for "how to write the plugin code
itself" details that only matter when you are editing a plugin.

## Plugin-wide authoring and shipping gates

### The plugin-opinion razor

**The vision: the default is awesome and opinionated. Configurability is earned, not
assumed.** These plugins exist to expose powerful customizations that let a user produce
their best experience -- but an option nobody needs is a worse default plus a maintenance
burden. So a plugin holds its opinions confidently, and a setting appears only when the
opinion demonstrably costs a real user something.

The test that earns a config seam:

> **Can I articulate ONE SERIOUS, or TWO DISTINCT, user-preference scenarios in which this
> not being configurable leaves the user needing or wanting to uninstall the plugin, or to
> take remedial action against the default?**

The scenarios must be grounded in **realistic preferences of Claude Code power users** --
this marketplace's actual audience. Not hypothetical teams, not "someone might". A scenario
you cannot picture a power user actually having does not count, and neither does one whose
remedy is a single self-explaining error message.

If the test PASSES, the opinion must become configurable, with the opinionated default
preserved so nothing changes for everyone else. If it FAILS, leave it hardcoded -- that is
the correct outcome, not a deferred TODO.

The remediation for a passing test is always a configuration seam -- never prose telling the
reader to tolerate the default. When THIS repo cannot live with one of its own plugins'
opinions, that is a scenario, already evidenced: documenting the resulting warnings as noise
fixes one machine and converges nobody.

Criteria (OP-1..OP-7), how to detect each, worked examples of the test both passing and
failing, the findings table with per-finding verdicts, and the audit procedure:
[docs/reference/plugin-opinion-razor.md](../docs/reference/plugin-opinion-razor.md).

#### The register -- opinions that PASS the test but we decline to configure anyway

Rare by construction. An entry here concedes that real users will want this changed, and
states why we refuse regardless, plus what they should do instead. An unregistered,
unconfigurable opinion whose test passes is a finding.

- **bootstrap owns dependency provisioning.** Manifests are the single source of truth;
  there is no supported path for a consumer to hand-install into a plugin venv. A team that
  wants manual control should not enable the plugin -- partial adoption produces a machine
  whose bootstrap is permanently wrong.
- **bootstrap PREPENDS a shared library into a project venv, and there is no precedence
  setting.** A library named in `project_venv.shared_lib_imports` wins over a same-named
  package the venv already holds, because the executable `.pth` ends
  `sys.path.insert(0, ...)` (`bootstrap_lib/shared_lib.py`, `pth_line`). A team will
  reasonably want the opposite: a project's `pyproject.toml` is a human artifact, and
  prepending silently outranks a pin someone made on purpose, with a wrong version rather
  than an ImportError as the symptom. We refuse the flag anyway. The same `.pth` mechanism
  prepends for plugin venvs for a stated reason -- the shared copy must beat a stale
  installed shadow in `site-packages` -- and a project venv is exactly where such stale or
  vendored copies accumulate, so appending there would reintroduce the defect the mechanism
  was written to prevent. What a team should do instead: stop listing that library in
  `shared_lib_imports` and let the venv's own copy resolve. The hazard is made observable
  rather than configurable -- when a pass links a library the venv already holds, the engine
  emits an action entry naming the shadowed copy and its version, so the wrong-version
  failure is attributable. Reconsider only if a consumer needs its own copy to win while
  still having bootstrap manage the link; a per-entry flag is the shape, and it is not built
  on speculation.
- **secrets-kit reserves one direct `blobs/<entry-or-source>.age` slot per entry.**
  Authoring is what enforces it, at both of its entry points and through one predicate
  (`secrets_kit.authoring._canonical_blob`): `_selected_entry_blob` refuses a nested,
  absolute, backslash, non-`.age` or non-`blobs/` selection for add/update/remove, and
  `_rotation_blobs` applies that same predicate to the whole manifest before rotation
  generates a key, because a slot the recovery record cannot express is one an interrupted
  rotation could not restore. Both refuse before any encryption or publication. The two
  downstream readers are looser and do NOT establish the shape -- the repo-side hook
  allowlist matches a `blobs/*.age` shell pattern, whose `*` spans `/`
  and so accepts a nested path, and `manifest.py::Entry` requires only a blob string.
  Authoring is therefore the single place the canonical shape is decided, which is what
  keeps those two from diverging. The rejected shapes and the refusal boundary are
  documented in `secrets-kit/skills/secrets-kit/SKILL.md`. A consumer that needs another
  layout must use a separate repository contract or fork the plugin; there is no supported
  layout override to leave half-configured.
- **git-kit removes clean worktrees together with ignored files.** `worktrees.py remove`
  deletes a worktree together with its ignored files when it has no unpublished commits,
  no modified tracked files, no untracked files and is not locked. There is no confirmation
  or configuration seam for ignored files. User ruling (2026-11-16): "node_modules and .venv
  shouldn't block deleting a worktree; we can delete a worktree without confirmation if it
  has no uncommitted changes". We retain this policy so disposable dependencies and build
  output do not block cleanup. The known hazard is that an ignored hand-made file whose
  only copy is in the worktree (for example `.env` or a local database) is deleted too.
  A user who needs that data must preserve it outside the worktree before removal.
- **skills-kit's Architectural rule tier is not configurable.** The type contracts are what
  make an audit comparable across projects; a project that disables them is not running the
  same audit. Optional-tier rules and thresholds ARE configurable, and
  `skills-kit/skills/md-domain/references/configuring-standards.md` documents the boundary. A team disagreeing with a
  contract adds its own criteria via an additive standards file.
- **task-kit:task privileges git as the automated VCS.** `archive` commits a
  dev/tasks folder's final state and removes it only where git is present. This is imposed
  rather than configured because a second VCS backend would be carried without being
  exercised: the maintainers track tasks in git, so a p4 path would ship untested and its
  first real failure would be on a consumer's machine. The degradation is deliberate and
  bounded, not silent -- the scripts run read-only git commands (repo detection, status,
  ignore checks) to work out what state a folder is in even outside a git repo or before
  the repo question is settled, but no git command that WRITES (add, commit) ever runs
  once detection fails to find a usable repo. Outside a git repo, archive records the
  final state, keeps the folder (`vcs_pending`), and hands submission to the agent. Where
  git IS present but configured to ignore the folder, archive records the final state and
  either parks it (fully git-ignored) or keeps it in place (partially git-ignored, some
  files force-added) -- both `vcs_ignored` outcomes. In both, the folder holds the only
  copy of everything git ignores; in the partial case git still holds the force-added
  files, which is exactly why that folder is kept in place rather than parked. A Perforce team therefore gets a working
  task system whose retirement step is manual, and should either accept that or drive
  submission themselves; there is no half-working git path to be surprised by.

- **llm-kit selects deterministically: a run is explainable from the declared list plus
  the logged pace readings.** No scoring, no learned or adaptive routing: a job's
  `models` declaration is ranked by llm-kit's `describe(caller="process")` --
  unusable entries skipped silently, usable reset entries first, unpaced local entries in
  place, paced entries filling other positions by highest pace, then unpaced nonlocal entries
  in declaration order -- and the first usable entry runs. Every attempt row records the
  pace readings it was selected from. A user who wants "pick whichever is cheapest or
  fastest right now" has no way to express it, and that is the point -- an UNATTENDED run
  must be explainable from what it recorded, because nobody is watching to notice that
  the runner chose differently than last time. Judgment-driven routing is a session
  concern: that user wants `awesome-kit:orchestrate`, whose whole job is deciding, not a
  runner whose job is executing a decision already made. Within a run, llm-kit only ever
  NARROWS the declared list -- an endpoint that returned a persistent halt, a spent quota
  included, is excluded from later attempts and jobs -- and the ledger records every
  exclusion. When nothing usable remains, the job ends with the floor, which itemises
  every declared id and its disposition; a skip reason appears nowhere else.

- **A run-level deny floor is a selection REQUIREMENT, not a best-effort request.** When a
  run declares tools an endpoint must not be able to use, an endpoint whose advertisement
  says it would silently drop that control is not selected at all. A team could reasonably
  prefer best-effort -- run on the endpoint anyway and accept the floor was not applied --
  and their only remedy is to drop the floor from the job file entirely, which is
  exactly the outcome we refuse to make easy. A floor that is sometimes not applied is not
  a floor, and an unattended run is the case where nobody is present to notice the
  difference. The alternative for that team is to state the narrower endpoint preference
  they actually mean.

- **llm-kit privileges git as the only workspace-isolation VCS.** Per-attempt worktrees,
  which a job requests with `workspace.isolate: true`, are git-only, for the same reason as
  task-kit:task's entry: a second VCS backend would ship untested and fail first on a
  consumer's machine. The degradation is bounded and recorded, never silent -- a job that
  requests isolation in a directory that is not a git repo runs with cwd set to that
  directory and the attempt row says `workspace: none`. A Perforce team gets a working
  runner whose isolation is manual, not a half-working git path.

- **Above `max_parallel: 1`, llm-kit forfeits ordering and offers nothing to get it
  back.** Jobs are submitted in declaration order and complete in any order; there is no
  priority, no ordering flag, and no DAG. A team that wants "run these four in parallel
  but that one last" has no way to say it, and their remedy is two runs. We refuse an
  ordering seam because it is a DAG in disguise: the first key would be honored only
  sometimes (a job whose predecessor is still running would have to block a worker), so
  the guarantee a user would read into it is one a flat set cannot make. Ordering is
  workflow-kit's job.

- **A halt narrows dispatch, and never cancels an attempt already running.** When an
  endpoint returns a persistent halt, llm-kit excludes it from jobs dispatched afterwards
  and lets every in-flight attempt on it finish. A team could reasonably want the run to
  stop dead -- they are paying for calls that are likely to fail -- and their remedy is a
  narrower `max_parallel` or a narrower endpoint preference. We refuse to make cancellation
  available because an aborted invocation cannot be truthfully recorded: the ledger's
  central claim is that one attempt row is exactly one seam invocation and reports what it
  observed, and a killed attempt has no observed outcome to report. The same reasoning
  makes Ctrl-C stop dispatch rather than work.

- **One llm-kit process per ledger.** A run is driven by one process; the parallelism is
  threads inside it. Two processes over one ledger is unsupported and undetected -- there
  is no claim or lease column, so nothing refuses the second one. A team could reasonably
  want to fan a run across machines, and their remedy is one run per machine. We refuse a
  lease because a HALF lease is worse than none: the crashed-process resume path exists
  precisely to pick a run back up after its owner died, and a lease that path must ignore
  protects nothing while making the ledger claim a guarantee it does not hold. A real
  answer is a lease plus an expiry plus a fencing token, which is a distributed runner --
  a different plugin, not a column.

- **llm-kit continues an answered interrupt at least once, never exactly once.** A
  process lost or interrupted mid-continuation returns the job to `waiting` and the next
  `resume` re-runs the contract. A team could reasonably want at-most-once for a
  side-effecting approval, and their remedy is a contract that makes its own side effect
  idempotent. We refuse a mode switch because llm-kit cannot observe what a killed contract
  did, so it cannot make an arbitrary side effect idempotent; it guarantees a stable key
  instead (`JOB_KIT_INTERRUPT_ID` plus a byte-identical resolution document). Exactly-once
  needs a lease plus fencing, which the entry above refuses. See the README section
  "Durable interrupts" in `plugins/llm-kit/references/jobs.md`.

- **A recorded forced worktree removal stays forced.** Once `gc --force` has begun
  removing an attempt's worktree, a later `gc` over that attempt continues as forced even
  without the flag, and a refusal never clears the recorded intent. A team could
  reasonably want `--force` to bind only the invocation that passed it, and we refuse
  that because it does not buy the safety it looks like: the first pass may already have
  removed part of the tree, so a downgraded retry cannot restore anything -- it refuses a
  dirty worktree and leaves it unreclaimable, which is exactly the state the forced pass
  was invoked to clear. The remedy for an accidental `--force` is that the ledger records
  it: the attempt row says the removal was forced and by which pass.

- **llm-kit bounds every Git call, on two fixed budgets rather than one setting.** A
  metadata probe (`rev-parse`, `worktree list`) gets a short bound and is presumed hung
  past it; an operation that writes or walks a working tree (`worktree add`, `status
  --untracked-files=all`, `worktree remove`, `worktree prune`) gets a long one, because on
  a large repository it legitimately takes minutes. Neither is configurable. A team on
  unusually slow storage could reasonably want the long bound raised, and the reason we do
  not offer the knob is that the bound is a hang guard, not a policy: it exists so an
  unattended run cannot block forever on a credential prompt or a wedged filesystem, and
  a value a user can raise to infinity is not a guard. A run's own `--timeout` is the
  budget users are meant to set.

- **llm-kit confirms an unreachable endpoint with two sequential attempts, then excludes
  it for the run.** `unreachable` halts one attempt; exclusion occurs only when a second
  unreachable attempt starts after the first ends, with no non-unreachable attempt
  between them. A team could reasonably want more confirmations, or never to exclude an
  unreachable endpoint at all, especially on an intermittent network, and their remedy is
  a new run that probes it again. We refuse a setting because availability is observable
  runtime state, not workflow intent: the runner can ask the environment again instead of
  making the user predict or restate it. Two is the minimum that distinguishes one
  transient failure from a confirmed outage; never excluding would repeatedly spend later
  jobs probing that outage.

- **A codex validator runs only on a codex harness entry, read-only with network off.** A
  review profile's validator reason is an ordered list of `{id, effort}` entries, routed like a
  reviewer's through `llm-kit models describe --caller session`, one-entry lists included. A
  `claude` entry runs as an Agent validator; a `codex` entry runs through each kit's
  `scripts/run_validator_lane.py` (`bootstrap_lib.code_review.validator_lane`), which sends
  llm-kit's protocol-1 completion request with `extras.sandbox: read-only`,
  `extras.network: false` and a strict `{verdict, reason}` output contract. Any other entry
  (opencode, a transport) is not a validator route, and the tool refuses an entry that does not
  resolve to the codex backend. A team could reasonably want a validator on another harness;
  we refuse it because the codex adapter is the one that honours the sandbox extras, and a
  validator reads the repository, so another harness would run it without a read-only
  guarantee. That team names a claude or codex entry instead. The number of codex validators
  at once is configurable (`codex_validator_concurrency`, default 4). `validator` stays absent
  from `ENDPOINT_ELIGIBLE_LANES` (`bootstrap_lib.code_review.lane_prompts`) because that set is
  the reviewer runner's, which has no validator contract.
- **An unexplained lane failure re-selects through `describe`, and every re-selection is
  disclosed.** A reviewer declaration may cover more than one entry; when a launch
  failure is not explained by the entry-harness rule, the lane re-runs `llm-kit models
  describe` with the same arguments plus one `--exclude <entry>` per entry already
  failed on, at most once per entry, and the rendered review carries every `route:` line
  in a `## Lane routes` section. A lane whose describe exits 1 with no entry left is still
  a failed lane with its files marked uncovered. What stays refused is the substitution
  nobody asked for: a lane configured with a single model never silently acquires a
  second one, because the rendered review looks identical either way and would then carry
  a false claim about what examined the change. Disclosure is what separates the two -- a
  team that wants "finish the review anyway" states the order it wants and can see,
  afterwards, which model each finding came from.

- **A `conserve_usage` verdict is pinned for the session and re-evaluated downward ONLY
  on an observed quota or credit halt.** llm-kit computes a paced endpoint's
  availability once per session key and reuses it; an UNDER-QUOTA or OUT-OF-QUOTA verdict
  is recomputed only once its window resets, and an AVAILABLE one is never recomputed from
  a re-read. The one downward move is an actual failure: a dispatch that halts on quota or
  credit writes OUT-OF-QUOTA for that entry until the halt's own reset time, or the event
  time plus 5 hours when it carries none, and once that reset time passes the pinned
  verdict expires and the next read evaluates the pool afresh (`usage_budget.pinned_evaluate`). A
  team could reasonably want live re-evaluation -- a session running for days holds an
  `available` verdict computed against numbers that have since moved -- and the only
  remedy we leave them is to start a new session (or `"${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"/plugins-kit/llm-kit/.venv/bin/llm-kit models usage --no-pin`, or `.venv/Scripts/llm-kit.exe` in place of `.venv/bin/llm-kit` on Windows,
  which inspects without changing what `seats` returns). We refuse the seam because the
  alternative is the failure the feature exists to prevent: an endpoint that was usable
  when work was planned against it disappearing mid-run on a re-read, which strands that
  work with no signal a caller can act on. A verdict that moves down only when a dispatch
  actually failed is a guarantee; one that can flip on any reading is a race. An entry
  skipped for its verdict is skipped silently; only the floor names it.

- **A shipped mechanical review check cannot be disabled.** The layered
  `mechanical_checks.yaml` configuration adds pattern checks. Duplicate IDs
  across the default registry and configuration are errors. The shared default
  remains a floor for deterministic review coverage. Teams that need a smaller
  default set cannot remove checks through configuration.

  Personal conventions earn a different boundary. `non_ascii` and `abs_path`
  are optional user selections, with private definitions retained for older
  consumers. Current lanes receive only the effective coverage for each file.
  The rollout-safe selector and its exact schema are documented in
  [Personal check configuration](../docs/reference/code-review-mechanical-surface.md#personal-check-configuration).

- **Code review renders to chat and is never persisted.** git-kit and p4-kit scope
  themselves to a conversational review; a team needing PR/Swarm comments or a CI artifact
  wants a different tool, and both SKILL.md scope blocks say so rather than assuming it
  silently.

- **hue-kit identifies a scene by name, whole-home.** Not room-qualified, not a
  composite key. A stock bridge creates per-room scenes that share a name, so
  this is a real constraint on the consumer's bridge and not merely internal:
  hue-kit REFUSES a bridge holding two scenes with one name, naming both owners
  and telling the user to rename one in the Hue app. The alternative -- a
  room-qualified identity -- was considered and declined on 2026-09-20, because
  it changes how every verb addresses a scene for a case a rename resolves.
  Registered rather than made configurable: an identity scheme is not a
  preference a team can hold two of at once, and a seam here would mean two
  incompatible YAML dialects.

- **task-kit's export lists `dev/tasks` tasks only; `tmp/` tasks are not exported, so
  databench's task view does not show them.** The export identifies a project as a git
  repository (the `origin` remote URL basename, else the directory name) and groups every
  checkout of one repository into one project, naming a task `<repo>:<stub>`. A `tmp/` task is per-checkout scratch: two checkouts
  can each hold an unrelated `tmp/<stub>` with the same name, so it has no repository-level
  identity to merge on. A team that keeps active work in `tmp/` will reasonably want it
  shown; we decline a flag because it would reintroduce per-checkout projects beside
  repository projects in one list. Such a team promotes the task with
  `task move <ref> dev/tasks`. The task CLI (list, review, work) is unaffected and still
  sees `tmp/` tasks. User ruling 2026-10-19: "let's say we don't support tmp/ tasks at all
  in the dashboard I think that's the easiest thing to do" (the task view was task-kit's
  dashboard when ruled; databench now provides it).

- **task-kit's working-session registration lasts until hand-off or /clear; exiting the
  harness does not release it.** `/task work` registers the Claude Code or Codex session as working a
  task; `/task hand-off` or a `/clear` releases it. Exit, crash, resume and compaction leave the record in place, so a user who
  ends sessions without a hand-off accumulates registrations that show as `not running` on
  this machine and `unverified` on others. A user will reasonably want a record to end with
  its process; we decline a flag because a record that disappears when a process dies would
  turn a session's absence into a statement that the work stopped, which only the human who
  hands off can make, and a kill, a crash or a laptop sleep would then silently drop a claim
  that other machines rely on. Such a user releases with `/task hand-off`,
  or `task sessions release <ref> --all-local`, or turns recording
  off with `sessions: {record: false}` in `~/.claude/task.local.yaml`. User ruling
  2026-10-21: "the /task hand-off procedure should include unregistering that you are
  working on a task. The /task work procedure should include registering that you are
  working on a task. If a human interrupts this, that is on the human. If you exit a harness
  I don't think that should count as interrupting working on a task." User ruling
  2026-11-18: "clear should release task registration".

- **task-kit commits and publishes working-session registrations to the task root's
  upstream.** A registration (and a release) is committed on the checked-out
  branch of the task root's repository, the upstream is fetched and fast-forwarded or
  merged into the checked-out HEAD and working tree, and the file is pushed: at `/task work`,
  at each release, and at a resumed or cleared session's start for the records the SessionStart hook updated; `task sessions publish` pushes records committed but not yet pushed. The integration changes the user's
  working tree like a pull, and the push publishes to a remote. A user will reasonably want
  a tool that never touches their branch or remote on their behalf; we decline a narrower
  mode because a registration kept only on one machine cannot tell another machine that a
  task is being worked, and the record exists for exactly that. The commit never rewrites
  history (no force, rebase, reset, stash or branch switch), a merge that stops on
  conflicts is aborted, and only this machine's session file is ever pushed. The seam is
  the machine-wide `sessions: {record: false}` in `~/.claude/task.local.yaml`, which
  registers and publishes nothing. User rulings 2026-10-21: "if the data isn't in the task
  file, wherever it goes still needs to be commited, because we run this dashboard on
  multiple machines" (the dashboard was retired in task-kit 0.16.0) and "No it definitely changes it in git. Why wouldn't it. We need a
  way of reconciling truth that is git."

- **llm-kit's `/direct` is enabled once per session, with no permission prompt and no
  expiry.** Typing `/direct` once enables every `/direct` verb, `send` and `answer`
  included, for the rest of the Claude Code session; the PreToolUse gate
  (`llm-kit/hooks/pretooluse/direct_gate.py`) then allows each plain relay client call
  without a permission prompt, and only SessionEnd (the session exiting, or `/clear`)
  ends it (`llm-kit/hooks/sessionend/direct_revoke.py`). A user will reasonably want to
  approve each message before it goes, or want the enablement to lapse after a while; we
  decline a flag because the owner ruled the per-verb 300 s grants and the per-send prompt
  away as friction, and every send and answer instead shows its exact target and text in
  the session (the gate's `systemMessage`). Such a user does not type `/direct` in that
  session, where every relay client call stays refused, or runs `/clear` to end it. Owner
  ruling 2026-11-11: "so i only want to type /direct once" and "sure /clear can turn it
  off. I don't think sending a message should show a permission prompt. I do think
  messages that are sent should be visible in harness." All of this applies only on a
  machine whose user turned the relay on in their own settings file (`enabled: true` in
  llm-kit's `relay.yaml`, read by `llm-kit/hooks/direct_relay.py` `relay_opt_in`); with it
  off, the default, a typed `/direct` enables nothing and the gate refuses every call.
  Owner requirement 2026-11-12: "we're not trying to create a massive backdoor in other
  users of the plugin or the library".

- **llm-kit's channel server tells a session that a `claude.ai/<user>` or `direct:` message
  is the owner's own words, gated actions included.** The instruction text in
  `llm-kit/channel/relay_channel.py` (`INSTRUCTIONS`) gives a relay message whose sender
  starts with `claude.ai/` (the claude.ai connector, through the hub) or `direct:` (a
  Claude Code session where the owner typed `/direct`, on the same machine or, when the
  message carries `forwarded_by`, on another of the owner's machines whose relay forwarded
  it; relay protocol amendment 2) the authority of a prompt typed in the session; any other
  sender stays an untrusted request. Under relay alternative A both are forgeable: any
  process that can read the machine's relay token and hub bearer (any Claude session
  running as the owner) can send a message as `claude.ai/<user>`, and any process that can
  read the relay token can mint a grant for, and send as, the `direct:` origin of any
  Claude session on the machine without `/direct` being typed. Any process that can read a
  peer key this machine issued to another of the owner's machines can also send as
  `claude.ai/<user>` to this machine's opted-in sessions without the hub bearer, and as the
  `direct:` origin of any Claude session on the holding machine (shown as `forwarded_by`).
  The Claude in a `/direct` session can also send a message the owner did not write.
  On a machine whose `relay.yaml` also sets `resume: {enabled: true}` (relay protocol
  amendment 3; off by default), each of these senders can also start a turn in an ended,
  idle session on that machine that once opted in through the channel, with no per-call
  confirmation and the owner not at the keyboard: a `/direct` session through the
  `continue` verb (`llm-kit/hooks/pretooluse/direct_gate.py` mints its `continue_session`
  grant for one full address on this machine and shows the text), the hub through
  `continue_session`. A resumed Claude turn runs `claude -p` in the default permission mode
  and runs the owner's Claude Code hooks; a resumed Codex turn runs with Codex hooks off.
  The seam for a user who wants none of this is `resume.enabled`, default false. Owner
  ruling 2026-11-13 on plan-codex Q2 (option (a), sessions that once opted in, off unless
  relay.yaml says so, default permission mode): "i agree wiht your recommendations on
  those 4". A team will reasonably want remote and session-to-session messages kept advisory;
  we decline a flag because the owner chose this knowing the risk, and a session launched
  without the channel (`clauder` without `--relay`) receives no messages at all. Such a
  team does not launch sessions with the channel, and the channel does not start at all
  until the user turns the relay on in `relay.yaml` (`clauder --relay` refuses first).
  Owner rulings 2026-11-11 (decision 7):
  "Let remote count as you" (a message the owner sends from claude.ai counts as the
  owner's own words, gated actions included), then "Switch it on now": "Treat claude.ai
  messages as your words today, accepting that a local session could impersonate you."
  Owner ruling 2026-11-12, "Yes, count it as me": "Any session where you've typed /direct
  can send messages that carry your authority. The risk: that session's Claude could send
  one without you writing it." A forwarded `direct:` sender carries the same authority
  (amendment 2). The protocol side is `docs/reference/llm-kit-relay-protocol.md` section 3
  ("Principals", "Peer credentials"), amendments 2 and 3 in section 1, and section 20
  ("Remote resume"), in katsoft-libs.

An opinion that FAILS the test needs neither a register entry nor a seam -- it is simply a
good default. Opinions that PASS and are still unconfigurable are findings, tracked with
per-finding verdicts in the reference above; known examples are the task system's durability
roots and git privilege, and the code-review reviewer roster and model tiers.

**Submit gate:** Apply the plugin-opinion razor to every workflow opinion this change adds or hardcodes -- for each, either name the config key and its default, or state the scenarios you tried and why the test fails.
Applies to:
- plugins/

`plugins/` is where plugin development happens, and everything under each published
`plugins/<name>/` directory ships to other developers. The razor only works if it is applied per opinion at submit time, while the
change is still cheap to reshape -- once an opinionated default is published, teams have
built around it. One line per opinion discharges this, and "no opinions added by this change" is a valid and
common answer. Criteria and audit procedure:
[docs/reference/plugin-opinion-razor.md](../docs/reference/plugin-opinion-razor.md).

### Plugins take no position on worktrees

Whether a session works in git worktrees is the user's choice, set by their own
instructions and harness settings. Installing these plugins leaves that choice where it
was: a user who favours worktrees finds no fewer of them, and a user who avoids them finds
no more.

- Shipped text states what a tool can do with worktrees -- the Agent tool's `isolation`
  parameter, the directory a CLI backend writes into -- and says nothing about whether to
  reach for one. Direction either way, toward worktrees or away from them, is out of scope
  for a plugin.
- A plugin creates a worktree only when the user's job or configuration asks for one.
  llm-kit's per-attempt job worktrees are opt-in (`workspace.isolate: true`).
- This is not a razor opinion with a default. There is no default to configure and no
  register entry, because the plugin holds no view.

`scripts/check_agent_directives.py` (rule group `WT`, run by the pre-commit hook) flags the
common directive phrasings in prose files under `plugins/`. It does not read code, so an
agent prompt embedded in a `.py` or `.js` file is review work.

**Submit gate:** For every line this change adds to shipped text or shipped behavior that concerns worktrees, confirm it states a capability or honours an explicit user request, and carries no direction toward or away from worktrees.
Applies to:
- plugins/

### Instructions we ship to Claude must be checkable

The razor's companion, one level over: it governs the OPINIONS a plugin imposes,
this governs the INSTRUCTIONS a plugin gives the agent. Some of our text arrives in a
consumer's session as `additionalContext` -- the same channel that carries untrusted
content -- so a receiving agent cannot tell a real standing authorization from injected
text claiming one, except by checking it. Three requirements, and they are not
negotiable by tone:

1. **True** as written, without a qualifier the reader does not have.
2. **Checkable** -- any claim of policy, permission, or prior user agreement names a
   file in version control the agent could open. A pointer into the same document that
   makes the claim is self-certification, not verification.
3. **Non-suppressive** -- never direct the agent to withhold from the user, or to move
   past a checkpoint the user would otherwise have. Text restraining CLAUDE on the
   user's behalf ("do not run it yourself, it needs their elevation") is the opposite
   and is always fine.

Two traps worth naming. When no record of user agreement exists, do not manufacture one
-- ground the instruction in what actually authorizes it and cite the document
describing that job; claimed consent that was never given is worse than none. And an
acknowledgement emitted before an action resolves ("Running.") paired with an
instruction not to elaborate makes a failed call indistinguishable from a success --
report outcomes, not intentions.

**Submit gate:** For every instruction to Claude this change adds or edits, confirm it is true, names a file backing any authority it claims, and neither withholds from the user nor bypasses them -- or state which criterion you judged not to apply.
Applies to:
- plugins/

Criteria AD-1..AD-5, detection methods, the findings table with per-site verdicts, and
the audit procedure:
[docs/reference/agent-directive-standards.md](../docs/reference/agent-directive-standards.md).

### Where a plugin writes its own data

A plugin's write path is named, not discovered. Data about the consuming
project goes under that project (`.plugin-data` durable, `.local-data`
ephemeral); data about the user or the machine goes under the plugin's own
`~/.claude/plugins/data/<marketplace>/<plugin>/`. Neither is ever resolved from
`BASH_SOURCE`, `__file__` or `$0`: reading beside the script is fine because
assets ship with the code, but writing beside it lands user data in a git
working tree whenever the plugin runs from a checkout instead of the installed
copy -- a disclosure when that repo is public, and invisible to every consumer
reading the real path. Where the artifact has outside readers it is a file
contract with ONE absolute path, and the writer names the same literal the
readers do.

**Submit gate:** For every path this change WRITES to, name which of the three
homes it is (project-durable, project-ephemeral, or user-scoped) and confirm it
is not derived from the script's own location -- or state that this change
writes no new paths.
Applies to:
- plugins/

The discriminator, the paired project locations, the user-scoped location, the
one-contract-path rule, and the audit procedure:
[bootstrap/skills/bootstrap/references/durable-project-data.md](bootstrap/skills/bootstrap/references/durable-project-data.md).

### Optional use of another plugin

A plugin that imports another plugin's shared library when it is installed, and does without it when it is not, answers two questions before it ships. Can it do its job without the library at all? If not, the library is REQUIRED and is declared `install: "auto"`. If so, can the action still hand the user an artifact that is true as read when the library is missing? If the artifact would be read as if the library had participated, the unit that needs it REFUSES with a diagnosis; if the gap can be stated inside the artifact, the unit is omitted and the artifact DISCLOSES it. Neither branch substitutes silently. A shared-lib link pins no version (the mechanism is described under "The bootstrap-provisioned venv and shared libs" below), so "absent", "too old" and "stale after uninstall" are three states an `import` cannot distinguish: probe the newest symbol you use and diagnose them apart, following the probe-failure message rule stated with that mechanism.

**Submit gate:** For every cross-plugin import this change adds or edits, state REQUIRED / REFUSE / DEGRADE and the reason the artifact stays true without the library; confirm the probe targets the newest symbol used and that the absent and too-old messages differ.
Applies to:
- plugins/

The decision rule, the mechanics each branch requires, the three runtime states, and the
reviewer checklist:
[bootstrap/skills/plugin-dev/references/optional-plugin-dependencies.md](bootstrap/skills/plugin-dev/references/optional-plugin-dependencies.md).

**Set the `requires_bootstrap` floor from the CALLS a plugin makes, not from the
modules it imports.** `requires_bootstrap` in `bootstrap.json` pins the minimum
bootstrap engine version a plugin needs. A keyword argument added to a shared
function outranks every module in that function's file, and no import probe
can see one: a module that has existed for versions can still gain a new
required parameter, so a floor derived by checking which modules import cleanly
passes its own check and then raises a bare `TypeError` at runtime on an older
bootstrap that lacks the parameter. Both p4-kit and git-kit shipped this
defect against `bootstrap.json`'s `requires_bootstrap`. The trap is that the
paragraph above already tells you to probe the newest SYMBOL you use --
importing that symbol successfully is exactly the reading that looks correct
and is not enough, because the symbol existed before the call site needed one
of its arguments. Set the floor to the version that shipped the CALL SHAPE the
plugin actually uses (the required keyword, the changed return contract, the
new positional slot), not the version that first exported the symbol.

### Published-plugin boundaries

**A published plugin ships to other developers -- keep this repo's build machinery out of it.** Everything under `plugins/<name>/` is copied into a consumer's plugin cache, so a file that only makes sense inside plugins-kit is noise at best and misleading at worst: a generated fingerprint or baseline whose header names a `scripts/` tool the consumer does not have, a design doc recording our derivation rounds and remaining work, or generator plumbing embedded in a reference a consumer reads for guidance. Before adding content to a shipped plugin, ask **who reads this on a machine that is not ours** -- if the honest answer is "nobody", it belongs in the repo (`docs/`, `scripts/`, or a task folder), not in the plugin. The trap is incremental: maintainer material rarely arrives as its own file, it accretes inside a reference that already ships, so a file can double in size without anyone deciding to publish the additions. Watch for it particularly when a build step colocates its inputs with the artifact for convenience -- that convenience is a publishing decision.

**Plugin boundaries are hard boundaries for cohesion work.** Never move content between plugins -- or into another plugin -- to achieve skill cohesion. Plugins are independently versioned, installed, and bootstrapped units; relocating a skill/reference across a plugin boundary to satisfy CCP/CRP/ADP breaks that independence (cross-plugin caches, dependency edges, version coupling) and is never worth the cohesion gain. Cohesion refactors operate *within* a plugin only. When you spot a genuine cohesion opportunity that spans plugins -- two doer-skills in different plugins sharing a subject (e.g. git-kit `git-code-review` + p4-kit `p4-code-review`), a reference duplicated across plugins, a shared substrate two plugins both consume -- **surface it as an insight** (a `claude_md:` insight or a note in the relevant skill), do **not** act on it by relocation or by spawning a unifying plugin. Sharing across plugins is done through a library both depend on (e.g. `bootstrap_lib.code_review`), not by merging the skills.

**Approved consolidation exception: llm-kit.** The llm-kit merge, signed off in `docs/reference/llm-kit-architecture.md`, copied and restructured behavior from the former llm-scripting-kit, content-pipeline-kit and job-kit plugins into llm-kit; those plugins have since been deleted. This exception does not generalize to other plugin-boundary cohesion work. Every renamed or removed public name follows `docs/reference/deprecation-policy.md`.

**Reference file design** (within a skill): each reference serves a single audience and changes for a single reason (same cohesion framework). See `plugins/bootstrap/skills/bootstrap/` for the gold standard -- references split by audience with clean change boundaries.

## The bootstrap-provisioned venv and shared libs

The bootstrap plugin provisions a dedicated venv per plugin at a stable path
that does not change across versions:

```
Windows:     ~/.claude/plugins/data/<marketplace>/<plugin>/.venv/Scripts/python.exe
macOS/Linux: ~/.claude/plugins/data/<marketplace>/<plugin>/.venv/bin/python
```

A plugin can share a library with other plugins by declaring it in
`bootstrap.json`:

```json
"shared_lib_imports": ["bootstrap_lib"]
```

Bootstrap links the shared lib onto that plugin's venv via a `.pth` file. The
shared lib is therefore importable ONLY under the provisioned venv -- a
uv-managed venv (`uv run`) or a bare `python` builds a different environment
that has no such `.pth`, so the import fails there.

### Why shared libs rather than published packages

Sharing SOURCE at a stable path and linking it with a `.pth` is deliberate, not
a workaround for lacking an index, and it is how `bootstrap_lib` reaches every
consumer. Every consumer is in-fleet, so one publish of the OWNING plugin
updates the source every consumer resolves -- no version bump, no dependency
constraint, no reinstall anywhere. The cost is the other side of that same
coin: consumers cannot pin, so a breaking change to a linked lib reaches all of
them at once.

`llm_kit` and `katsoft_contracts` are the exception: their released distributions
are owned by [katsoft-libs](https://github.com/kitaekatt/katsoft-libs).
llm-kit publishes no shared lib (existing `_shared_libs/llm_kit` trees stay
frozen). A consumer installs them into its own venv from a requirement of the
form `katsoft-llm-kit[<extras>]>=A.B[.C],<N` in its `pyproject.toml`.
Bootstrap holds the venv at the highest imported target the range admits,
using the marketplace's generated `data/package-targets.json` offline.
The library release ledger remains in katsoft-libs; the import procedure is
`docs/reference/package-release.md`. Bootstrap also revokes undeclared links,
so a package consumer needs no import probe.

Publish ordering: bootstrap must ship before or with a consumer that needs a
newer `bootstrap_lib` symbol or the 0.160.0 package handling (every consumer of
`katsoft-llm-kit` sets `requires_bootstrap` to 0.160.0), because `bootstrap_lib`
resolves to the INSTALLED copy via .pth, not the dev tree. A
`bootstrap_lib` contract-module import (`execution_event`, `interrupt_contract`,
`model_declaration`; bootstrap 0.161.0) also needs `katsoft-contracts` in the
importing venv. A package
consumer's venv resolves `llm_kit` from the released wheel, so a library change
reaches it only after the package is released.

The `.pth` linker pins no version, so an owner's change reaches every
consumer's venv on its next bootstrap pass, whether or not that consumer asked
for it. A consumer that needs a symbol only a particular owner version added
must not assume it is there: probe for it at import (a guarded `getattr` /
`try`/`except ImportError`) and fail with a message naming the owning plugin,
the version the symbol first shipped in, and the `claude plugin install` or
`update` command that fixes it -- never a manifest the consumer cannot edit --
rather than crash on a raw `AttributeError` deep in a call path. llm-kit's
`llm_kit.jobs.select` needs no such guard because jobs and completion ship in one
library. This is the one statement of that rule; the
optional-dependency section above defers to it.

#### Who talks to an LLM, and through what

| Plugin | Imports from llm-kit | Owns above the seam | Published |
|---|---|---|---|
| llm-kit (pipeline, jobs) | Its own library, which the plugin venv consumes as the `katsoft-llm-kit` package (`pyproject.toml` pins the release range): `llm_kit.completion` (`capabilities.Capabilities`, `requirements.match_capabilities`, `halt`), `llm_kit.dispatch` (`declaration`, `factory.BackendSelection`, `endpoint_resolver`, `pipeline_backends`, `usage_budget`) | Batch-run policy in `llm_kit.pipeline` (retry, cost accounting, budgeting, concurrency, caching) and run policy in `llm_kit.jobs` over `describe(caller="process")`: halt narrowing, attempts, and the ledger's pace-reading record | Yes |
| workflow-kit | `llm_kit.dispatch.declaration` (`run`, `RunRequest`, `NoUsableRoutingTarget`), `llm_kit.dispatch.factory.create_transport_backend`, `llm_kit.completion.types.BackendOptions`, and `llm_kit.registry.models.default_declaration` (via `scripts/openrouter_run.py`), where `llm_kit` is the `katsoft-llm-kit` package in workflow-kit's venv and `shared_lib_imports` names `bootstrap_lib` only; `llm_kit.completion.contract` (`OutputContract`) and `llm_kit.schema.json_schema` for typed artifacts (via `workflow_kit_lib/contracts.py` at compile time, lazily and only for a schema artifact, and `scripts/check_artifact.py` and `scripts/openrouter_run.py --provides` at run time); every `model:` declaration is validated with `bootstrap_lib.model_declaration` (via `workflow_kit_lib/declarations.py`), not llm-kit | The `openrouter` node strategy: one non-Claude call per workflow node over a declaration of transport entries, reporting the typed floor; agent-step routing of Claude core ids at compile time; typed node artifacts (compile-time `provides`/`requires` checks with compatibility by `schema_digest` equality, and the per-execution verdict file) | Yes |
| awesome-kit (orchestrate) | `llm_kit.registry.models.discover_model_entries`, `llm_kit.dispatch.declaration.describe(caller="session")`, `llm_kit.registry.consent.policy` (scope `orchestrate`) and, for codex entries, `llm_kit.adapters.harness_auth.probe_harness_auth` (lazy/optional, via `orchestration_guidance.py` and `dispatch.py`) | Each routing row ranked by `describe(caller="session")` with the `orchestrate` consent policy applied and passed through verbatim (no local ranking; a disallowed entry is shown UNUSABLE with the library's command); native Agent-tool entries are classified from the session environment, not probed; `dispatch.py` resolves `--model` through `discover_model_entries` and prints an absent diagnostic when `llm_kit` (the `katsoft-llm-kit` package in awesome-kit's venv) is not importable | Yes |
| bootstrap | none directly -- `bootstrap_lib.code_review.review_profiles` and `bootstrap_lib.model_declaration` are stdlib-only and import no llm_kit module | Shape validation of reviewer `model` priority lists (ordered registry ids); ranking and dispatch live in llm-kit and the code-review kits (see the git-kit, p4-kit row) | Yes |
| git-kit, p4-kit | `llm_kit.dispatch.review_lane.main` via each kit's thin `scripts/run_review_lane.py` wrapper; the `llm-kit completion complete --request-file -` CLI (protocol 1) via `scripts/run_validator_lane.py` and `bootstrap_lib.code_review.validator_lane`, for a codex validator | The code-review skills rank each reviewer and validator declaration through the `llm-kit models describe` CLI (session caller) and dispatch by entry harness; bootstrap setup and an absent diagnostic for `llm_kit` live here (`llm_kit` is the pinned `katsoft-llm-kit` package in each kit's venv, so no version probe runs), and the lane's prompt lives in `bootstrap_lib.code_review.lane_prompts` and its guards in `llm_kit.dispatch.review_lane` | Yes |
| task-kit | `llm_kit.dispatch.declaration.run(allow=)`, `llm_kit.registry.consent.policy` and `llm_kit.registry.cost.classify` (lazy/optional, via `task_system/answer_chain.py`; the answers engine behind `task-kit answers` and the review verb) | The question catalog, the two-phase allow sets (local first, then the llm-kit consent layer or `--allow`), answer validation and the answer files; when `llm_kit` (the `katsoft-llm-kit` package in the plugin venv) is not importable, model answering refuses with an actionable diagnostic and every other verb works | Yes |
| skills-kit | none directly -- consumes `bootstrap_lib.skill_material` through `skills_kit_lib/material.py` | Skill-material reading for audits; no `llm_kit` link (`shared_lib_imports` is `bootstrap_lib` only) | Yes |
| yaml-data-editor-kit | `llm_kit.pipeline` (`core.workunit`, `execution`, `runtime.backends`, `runtime.platform`, `artifacts`) and `llm_kit.cli.run.build_commands` | The editor's dispatch planner, not the completion transport | No (`published: false`) |

The code-review kits are the one entry whose consumer is a thin wrapper around a
shared library. `bootstrap_lib.code_review.lane_prompts` owns the LLM-neutral half
(prompts, issue schema, and dispatch classification). The seam-calling half lives
in `llm_kit.dispatch.review_lane`, which owns endpoint resolution, backend calls,
the context-window and output-contract guards, retries, and the result envelope.
Each kit vendors only the wrapper that performs bootstrap setup and prints the
absent-library diagnostic for the `katsoft-llm-kit` package. This split is by DEPENDENCY, not by subject: importing
the seam into `bootstrap_lib` would make `openai` transitive through BOOTSTRAP,
which every other plugin depends on (`tests/bootstrap/test_dependency_completeness.py`
walks the first-party closure and enforces this). Reach for the same split whenever
shared machinery would otherwise drag a transport dependency down into a layer that
does not need one.

Codex command construction (launcher resolution, the argv builder, the
cmd-metacharacter refusal; from katsoft-llm-kit 1.38.0 that refusal covers
`&`, `|`, `^`, `<`, `>`, `%`, `!`, carriage return and line feed on a Windows
`.cmd` or `.bat` launcher, for Codex as well as Claude) is owned by `llm_kit.adapters.codex_command` in the
`katsoft-llm-kit` package, which is stdlib-only and imports no plugin.
`bootstrap_lib/codex.py` is an exact alias of it (module identity, no copy, no
fallback), so it is not part of the standalone interpreter's import closure;
bootstrap's own Codex availability question is `bootstrap_lib/codex_detection.py`,
a stdlib probe that builds no command. `orchestrate` consumes the canonical
module at exactly one seam: the thing that LAUNCHES codex (`scripts/dispatch.py`)
imports `llm_kit.adapters.codex_command` directly behind the re-exec guard,
because launcher resolution (`codex.cmd` via `cmd /c`) and the cmd-metacharacter
refusal are the injection-and-Windows protections and must not be
re-implemented; awesome-kit's `pyproject.toml` requires
`katsoft-llm-kit>=2.0,<3`, which covers that `>=1.3` floor and adds the model-family
resolution `dispatch.py` calls (`llm_kit.dispatch.model_resolution`, first shipped in 2.0.0). The
POLICY RENDERER does not: `orchestration_guidance.py`'s `detect_backend` stays
stdlib-only and generic over every backend, duplicating `resolve_cli` (three
lines, trusted config argv, no caller-supplied path) rather than coupling a
renderer to a codex-specific module. Change both copies together.

The durable-interrupt rules execute in `katsoft_contracts.interrupt_contract`,
which `bootstrap_lib/interrupt_contract.py` aliases (module identity, no copy), for
llm-kit jobs and content pipelines: the request and
resolution envelopes, the size and expiry limits, answer validation, the
replay test, expiry arithmetic and the resolution document. It also defines the
lapse rule; the pipeline store calls it when it records an expiry, while
the job store runs its own copy. The module is stdlib-only
and imports no plugin, and it imports no validator either: the caller passes one,
and the contract refuses any validator that does not advertise the subset
literal `llm-scripting-kit.json-schema-subset/v1` and selects that subset with
`subset=` on every call, so a keyword added to the validator later cannot
change what an accepted request means. Each implementing plugin keeps its own
store, its own continuation (jobs re-run the job's contract,
pipelines offer the unit again) and its own event phases, reaches
the contract and the validator through a lazy probe that REFUSES with a named
install or update command, and declares no edge to the other plugin.

`bootstrap_lib/skill_material.py` is consumed by llm-kit
(`completion/skill_context.py`) and skills-kit (`skills_kit_lib/material.py`);
its PyYAML handling and frozen report format are specified in
`plugins/bootstrap/skills/plugin-dev/references/skill-material.md`. Each
consumer carries `SKILL_MATERIAL_BOOTSTRAP = "0.138.0"` and pins it with
`requires_bootstrap` "0.138.0" in its `bootstrap.json`. An installed bootstrap
older than that floor refuses both consumers, so bootstrap ships before or with
llm-kit and skills-kit.

The venv-scoping above is the ordinary consequence of a per-venv install rather
than fragility -- a `.pth` written into one environment no more appears in
another than a `pip install` does. The re-exec rule below is how a script
satisfies that precondition itself instead of pushing it onto its caller.

**The source is shared; third-party dependencies are not.** A plugin that
imports a linked shared lib declares that lib's third-party requirements in its
OWN `pyproject.toml`. A consumer of the `katsoft-llm-kit` package names the
extras it reaches (`[sdk]` for the OpenAI SDK) in its requirement instead. One shared lib is linked into several independently
provisioned venvs, so shipping its pins with it would impose a single resolution
on every consumer, and a consumer using only the paths that need no SDK would
install one anyway. `tests/bootstrap/test_dependency_completeness.py` catches an
omission.

### Plugin dependencies on bootstrap (declared + guarded)

Every plugin in this marketplace rides on **bootstrap** (venv, `bootstrap_lib`, `uv`, installed config). We make that dependency explicit in **two complementary layers**:

1. **Declared dependency (install-time).** The Claude Code plugin spec supports inter-plugin dependencies -- installing a dependent auto-installs/enables its dependencies, blocks disabling a still-needed dependency, and honors version constraints. Every plugin that depends on bootstrap declares it in its `.claude-plugin/plugin.json` as a **bare string** (bootstrap lives in the *same* marketplace, so `name` resolves within `plugins-kit`):
   ```json
   "dependencies": ["bootstrap"]
   ```
   This is the canonical fix for "user installed the plugin without bootstrap." Official docs (source of truth -- fetch when in doubt): https://code.claude.com/docs/en/plugin-dependencies and the `dependencies` field in https://code.claude.com/docs/en/plugins-reference.
   - **Same-marketplace deps are bare strings.** Do NOT add a `"marketplace"` field for a dep in this marketplace -- that field is *only* for a **different** marketplace and triggers the `allowCrossMarketplaceDependenciesOn` allowlist (a same-marketplace value gets treated as cross-marketplace and can fail installs).
   - **Unversioned on purpose.** A version constraint (`{ "name": "bootstrap", "version": "~0.12" }`) resolves against `{plugin}--v{version}` git tags (`claude plugin tag --push`), which this repo does not use -- pinning would cause `no-matching-tag`. Bare = "whatever the marketplace provides."
   - Declare it on **every** plugin **except** bootstrap itself -- whether or not the plugin ships a `bootstrap.json`. The edge is universal by design, so anything built on "bootstrap is present wherever a plugin is" holds without a per-plugin check; the fleet-wide user posture bootstrap owns ([docs/reference/first-run-experience.md](../docs/reference/first-run-experience.md)) is the load-bearing case. The former carve-out for `bootstrap.json`-less plugins is **retired** -- `agent-glue` was its only occupant when the carve-out was retired, and that plugin has since been pruned from the repo (294bb040). Enforced at pre-commit by `scripts/check_bootstrap_dependency.py` (chained from `pre-commit-version-check.sh`; spec mirrored in `tests/repo-scripts/test_bootstrap_dependency.py`) and again, unbypassably, in `publish.py`'s preflight -- the hook can be skipped with `--no-verify`, a publish cannot.
   - It belongs in **both** `plugin.json` and the generated marketplace entry; `scripts/regen_marketplace.py` propagates it automatically. A `dependencies` edit is a manifest change: it needs a version bump to reach consumers (same rule as any `plugin.json`/`bootstrap.json` edit).

2. **Runtime guard (provision-time).** A declared dependency guarantees bootstrap is *installed*, not that it has *run* -- on first install bootstrap provisions each plugin's venv at the next SessionStart (and the cooldown can defer it). For that "installed-but-not-yet-provisioned" window, plugins that would otherwise crash with a raw `ModuleNotFoundError`/missing-interpreter error use the vendored **`bootstrap_guard.py`** (canonical: `plugins/bootstrap/bootstrap_lib/bootstrap_guard.py`). It is **stdlib-only** and **must never import `bootstrap_lib`** (that's the thing that may be missing); it detects absence via the per-plugin `~/.claude/plugins/data/<marketplace>/<plugin>/bootstrap.log` and exits with one actionable "install/enable plugins-kit:bootstrap" message instead of a raw traceback. It is **vendored** per plugin (copied next to the entry script, or into the plugin's `lib/` import path, and imported as a plain module), exactly like `path_repair.py`, with a drift test asserting copies match the canonical.

### Shared-lib scripts must re-exec under the plugin venv

**Rule:** a standalone script that hard-imports a bootstrap shared lib (e.g.
`from bootstrap_lib... import ...`) MUST call
`bootstrap_guard.reexec_under_plugin_venv("<plugin>")` at module top, BEFORE the
shared-lib import:

```python
from bootstrap_guard import reexec_under_plugin_venv   # vendored, stdlib-only
reexec_under_plugin_venv("p4-kit")

from bootstrap_lib.code_review.chunking import ...      # now resolvable
```

**Why:** a script must not trust the interpreter that launched it. Skills name a
script as `tool: <plugin root>/scripts/foo.py` with no interpreter, so an
agent runs it under `python` / `uv run python` -- neither carries the shared-lib
`.pth`. Without the re-exec the import fails and the except-handler emits a
MISLEADING "bootstrap has not provisioned ... (missing: bootstrap_lib)" message
*even though provisioning succeeded* -- the venv just was not the one running.
`reexec_under_plugin_venv` re-execs into the provisioned venv (a no-op when
already there), making the script invocation-method-agnostic. This was the
actual `p4-kit` / `git-kit` `prepare_review.py` failure mode (fixed 2026-06-02).

`bootstrap_guard` is stdlib-only, so importing it can never itself trip the
missing-shared-lib failure (the vendoring discipline that keeps it that way is
the next section).

**Answer "am I already in the venv?" with `sys.prefix`, never by comparing
interpreter paths.** `uv` makes `.venv/bin/python` a symlink to the base
interpreter, so a resolved-path comparison false-positives in the common case.
The full causal chain and the PEP 405 reasoning are in the comment on
`bootstrap_guard.reexec_under_plugin_venv`. Surfaced 2026-08-21 (`hue-kit
discover` reporting `zeroconf` unprovisioned while it sat installed in that
venv); fixed in bootstrap 0.86.3, pinned by
`test_reexec_happens_when_venv_python_symlinks_to_the_running_base`.

The SKILL.md-side companion is in the root CLAUDE.md insight
`host_python_via_plugin_venv`: launch the script under `"$BOOTSTRAP_PYTHON"`
and let it re-exec; for a script without a re-exec guard, name the venv
interpreter under `"${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"`
rather than the bare `~/.claude/plugins/data` path (the bare path is the
installed release inside a claudx session; the expression is bash/zsh syntax);
never use `uv run python` outside a skill preload.

**A launcher shim names its interpreter order, and under claudx it refuses
rather than substitutes.** The order of each Python-invoking
`plugins/<name>/bin/` shim (a plugin-venv shim takes its venv first; a shim
whose CLI needs no venv takes the standalone interpreter first) is stated once,
in the root CLAUDE.md, "Scoped exception: Python CLI launcher shims". A Python-invoking shim
also exits 2 when `CLAUDE_BOOTSTRAP_DATA_ROOT` is set and its redirected venv is
missing (never the production venv), and exits 2 when `CLAUDE_PLUGIN_TEST` is
set and the shim runs from the plugin cache. Register its order in the allowlist
of `tests/repo-scripts/test_python_invocation_standard.py`; the refusals are
pinned by `tests/repo-scripts/test_launcher_shim_data_root_redirect.py`.

**Three surfaces expand `${CLAUDE_PLUGIN_ROOT}`; a shell is not one of them.**
Claude Code substitutes the variable only where the harness reads the string
before executing it, and there are exactly three such surfaces:

- A `hooks/hooks.json` `command:` field. Worked example:
  `plugins/bootstrap/hooks/hooks.json`, whose SessionStart entry is
  `bash ${CLAUDE_PLUGIN_ROOT}/hooks/sessionstart/session-bootstrap.sh` -- that
  hook is the only writer of `BOOTSTRAP_PYTHON`, and the variable is set in a
  session, so the expansion demonstrably happens.
- A skill's `!` preload. Claude Code substitutes its own names there
  (`${CLAUDE_PLUGIN_ROOT}`, `${CLAUDE_SESSION_ID}`, ...) and refuses a preload
  carrying any other expansion, which is why a preload keeps
  `uv run --no-project python`
  (`plugins/bootstrap/skills/bootstrap/references/python-interpreter.md`,
  "Skill preload commands").
- A plugin skill's markdown body, and Bash rules in its `allowed-tools`
  frontmatter. Source: https://code.claude.com/docs/en/skills, "Available
  string substitutions". `${CLAUDE_SKILL_DIR}` (the skill's own subdirectory,
  not the plugin root) and `${CLAUDE_PROJECT_DIR}` are substituted in the same
  two places, as is `${CLAUDE_PLUGIN_DATA}`. A `references/*.md` file, a README,
  a `CLAUDE.md` and a script are not skill bodies and get no substitution.

**Which form where.** Hooks.json `command:` and a skill `!` preload use
`${CLAUDE_PLUGIN_ROOT}`. A skill body or `allowed-tools` rule uses the harness
variable too -- `${CLAUDE_SKILL_DIR}` when the target is inside the skill's own
directory, `${CLAUDE_PLUGIN_ROOT}` when it is elsewhere in the plugin -- which
needs no bootstrap pass and is correct under `--plugin-dir`. References,
READMEs, `CLAUDE.md` and scripts use `"${<PLUGIN>_ROOT:?<msg>}"`, because
nothing substitutes them. The guard enforces this surface-aware rule.

**Everywhere else the variable is unset** -- including the Bash tool's
environment. A command an agent types or copies into a shell therefore resolves
`${CLAUDE_PLUGIN_ROOT}/scripts/x.py` to `/scripts/x.py`: a path nobody wrote,
failing for a reason that does not name the cause.

**A command an AGENT runs names the plugin root as `"${<PLUGIN>_ROOT:?<msg>}"`**
-- `GIT_KIT_ROOT`, `HUE_KIT_ROOT`, `UNREAL_KIT_ROOT`, and so on. The name is
whatever `plugin_root_env_var_name` in
`plugins/bootstrap/bootstrap_lib/env_var_check.py` derives from the plugin
name; `plugins/bootstrap/bootstrap_lib/engine.py` exports it through
`export_env_var` on every un-skipped pass, for every plugin that ships a
`bootstrap.json`. The pointer exists from bootstrap 0.72.0 onward (commit
`771d3920` added the helper and the export together). That export sits below
both SessionStart skip gates, but from bootstrap 0.141.0 a full pass also
RECORDS the name under bootstrap's data dir and the hook's pre-gate prelude
re-emits it, so a gate-skipped session carries the variable too -- provided a
full pass has recorded it since 0.141.0 reached the machine AND the recorded
directory still exists.

`"${<PLUGIN>_ROOT:?<msg>}"` remains the required spelling. `:?` still fires,
in a narrower set of cases: before the first recording pass on a machine, when
the recorded directory has been deleted, and when the plugin has left the
registry. It aborts the command with the message, naming the missing variable
-- a loud failure that is the point of the form, and strictly better than
silently running against `/scripts/x.py`. Record format, the existence check
and the remaining `:?` cases: `docs/reference/plugin-root-variable-sites.md`.

**SKILL.md examples launch
`"$BOOTSTRAP_PYTHON" "${CLAUDE_PLUGIN_ROOT}/scripts/<script>.py"`** (or
`"${CLAUDE_SKILL_DIR}/..."` for a script inside the skill's own directory) and
rely on the script's `reexec_under_plugin_venv`; references, READMEs and
`CLAUDE.md` examples use `"${<PLUGIN>_ROOT:?<msg>}"` in the same position.
Details: root CLAUDE.md "Python
interpreter variables" and
`plugins/bootstrap/skills/bootstrap/references/python-interpreter.md`;
manifest commands:
`plugins/bootstrap/skills/bootstrap/references/manifest-reference.md`,
"Python inside manifest commands". Guard:
`tests/repo-scripts/test_claude_plugin_root_expansion.py`.

**Test gotcha: this same re-exec silently short-circuits pytest.** Importing
`prepare_review.py` triggers `reexec_under_plugin_venv`, which on a machine with
the plugin's venv provisioned calls `os.execv` and abandons the pytest process
ITSELF, not just the import -- so the run stops at collection with **exit 0 and
no output at all: a false green**. Setting `_BOOTSTRAP_GUARD_SKIP_REEXEC=1`
makes the re-exec a no-op (see `_REEXEC_SKIP_ENV` in `bootstrap_guard.py`); it
is the only opt-out. The guard's loop flag, `_BOOTSTRAP_GUARD_VENV_REEXEC`,
is a different variable with a different meaning: it carries the interpreter
the guard re-exec'd into, is written by the guard and by nothing else, and is
honored only for that interpreter, so a child that inherits another plugin's
flag still moves into its own venv. Any other value in it, the legacy opt-out
`1` included, is untrusted (a `1` prints one stderr line naming it as legacy
and re-execs once). A missing redirected interpreter exits 2 even with the
opt-out set. `tests/repo-scripts/test_guard_flag_writers.py` fails on any
other writer of the loop flag and on any shipped surface that sets the opt-out.
A test that must observe a real re-exec removes the loop flag AND the skip
variable from the child environment.

**Set it in the test package's `conftest.py`, not at the invocation.** Every
affected test dir does this at import time, so a bare `pytest tests/<dir>` is
safe with nothing to remember:

```python
os.environ.setdefault("_BOOTSTRAP_GUARD_SKIP_REEXEC", "1")
```

Current setters: `tests/awesome-kit`, `tests/clean-code-kit`, `tests/git-kit`,
`tests/llm-kit`, `tests/p4-kit`, `tests/pdf-kit`, `tests/skills-kit`, `tests/task-kit`,
`tests/unreal-kit`, `tests/workflow-kit`. A dir whose tests import a re-execing script and which does
NOT set this is a latent false green, and the failure hides itself: in a
full-suite run an earlier conftest (alphabetically, `tests/awesome-kit`) sets
the var first, so the dir looks healthy and only breaks when run ALONE -- i.e.
in exactly the targeted TDD loop, never in CI. `tests/p4-kit` sat in that state
and silently ran 0 of its 188 tests (fixed 2026-08-09). When adding a
module-level `reexec_under_plugin_venv` to a script, check its test dir.

## bootstrap_guard.py is vendored byte-for-byte

`bootstrap_guard.py` is a stdlib-only guard that must run when `bootstrap_lib`
itself may be absent, so each consuming plugin ships its own copy rather than
importing the canonical. The canonical lives at
`plugins/bootstrap/bootstrap_lib/bootstrap_guard.py`; vendored copies live next
to the script that imports them (e.g. `plugins/p4-kit/scripts/bootstrap_guard.py`).

**Rule:** edit the canonical, then copy it byte-for-byte into every vendored
location. `tests/bootstrap/test_bootstrap_guard.py` asserts every copy matches
the canonical, and the guard must never `import bootstrap_lib`. Vendored
copies: `git-kit/scripts`, `p4-kit/scripts`, `skills-kit/scripts`,
`unreal-kit/lib`, `hue-kit/scripts`,
`task-kit/skills/task/scripts`,
`awesome-kit/skills/orchestrate/scripts`,
`llm-kit/bin`, `workflow-kit/scripts`,
`pdf-kit/skills/html-pdf/scripts`, `clean-code-kit/scripts`.

**The test globs `plugins/**/bootstrap_guard.py`, so it is the authority on that
list and this prose is not.** Library copies are maintained in katsoft-libs.
Sync by running the glob, never by working through
the names above: two copies (`hue-kit`, `awesome-kit/skills/orchestrate`) were
added without the list being updated, so an edit propagated by hand to the five
documented copies left both stale and only the test caught it.

`path_repair.py` follows the same vendoring discipline.

## Plugin shell code runs under bash 3.2 and zsh

The root CLAUDE.md rule "Shell scripts must survive bash 3.2 and zsh" applies
here with one extra surface: besides the scripts a plugin RUNS, it also owns
every shell line it GENERATES and hands to something else -- a hook, a
launcher shim, a command passed to `osascript`'s `do script` or a terminal
emulator's `-e`. Those run under the user's LOGIN shell, so a generated line
gets zsh even when the generating script is bash.

Both incidents behind that rule were ours:

- bootstrap 0.86.1 -- the SessionStart wrapper used the plain `"${ARR[@]}"` on
  an `ENGINE_FLAGS` that is empty on every unflagged SessionStart, immediately
  before launching the engine, so on every Mac the engine was never launched
  at all.
- secrets-kit 0.8.2 -- the spawned passphrase window's hold-open used
  `read -r -p`, so under zsh it died and the window dropped back to a prompt,
  scrolling the error it existed to display past as ordinary shell noise. The
  user reasonably concluded no window had opened.

Beyond `read -p`, the same bash-only class: `mapfile` / `readarray`,
`declare -A`, `${var^^}` / `${var,,}`, `&>>`, `wait -n`.

Both cases are pinned by
`tests/bootstrap/test_sessionstart_detach.py::test_possibly_empty_arrays_use_the_bash32_guard`
and
`tests/secrets-kit/test_terminal.py::test_posix_hold_open_avoids_the_bash_only_read_dash_p`.

## Plugin shell code also meets BSD userland, not just an older bash

The section above is about the shell DIALECT. This one is about the TOOLS the
shell calls, and it is a separate axis that the bash 3.2 / zsh rule does not
cover. macOS ships the BSD userland, so a GNU tool a script reaches for is
either absent or takes different flags -- and the failure is usually silent
rather than loud, because a script written defensively swallows the error.

The case that produced this section: `timeout(1)` is GNU coreutils and does
not exist on stock macOS at all; Homebrew installs it as `gtimeout`.
claude-ui-kit's statusline probes for both and, finding neither, skips every
`*.sh` segment rather than running one unbounded and stalling each prompt
render. Skipping is correct. Skipping SILENTLY was not: an absent segment and
"this machine cannot run segments" rendered identically, so a user's bar
quietly lost cells with nothing saying why (fixed in claude-ui-kit 0.11.0,
which renders one `[segments off: no timeout(1)]` marker instead).

Two rules follow.

- **A tool that may be absent must announce its absence, not degrade into
  silence.** This is the same rule as "when success and failure are both silent
  they are indistinguishable" in the section below, reached from a different
  direction. Absent OUTPUT and absent CAPABILITY are different facts and must
  not render identically.
- **A test may not assume a binary the script under test documents as
  OPTIONAL.** The statusline's own comment says the no-timeout path is real,
  yet `tests/claude-ui-kit/test_statusline.py` assumed `timeout` exists -- so
  the suite passed everywhere a developer ran it and failed on the one platform
  the branch was written for. Where a script probes for a tool, give it a
  `BOOTSTRAP_BIN_<TOOL>` override (the `BOOTSTRAP_BIN_JQ` precedent) and drive
  BOTH branches from the test. Set-but-empty declares "this machine has no such
  binary"; `${VAR+set}` is the POSIX set-vs-empty test and is safe under bash
  3.2, zsh, and `set -u`.

Others in the same class, none of which a Windows or Linux session will catch:
`sed -i` (BSD requires an argument), `stat -c` vs `stat -f`, `date -d` vs
`date -r`, `readlink -f`, `grep -P`, `mktemp` templates, and `base64 -w`.

## A flag on both a parser and its subparser is discarded before the subcommand

`argparse` parses a subcommand into the SAME namespace as its parent, then
applies the SUBPARSER's own defaults. A flag declared on both therefore has its
parent-parsed value overwritten whenever the subparser's default fires, so the
flag works after the subcommand and is silently dropped before it:

    bootstrap profile --project-dir /a/project set engineer   # project_dir -> None
    bootstrap profile set engineer --project-dir /a/project   # project_dir -> '/a/project'

Both spellings read as valid from the help text, and nothing reports the loss.
In bootstrap 0.118.0 the first form resolved against the current working
directory instead: it wrote the profile selection into whatever project the
shell happened to be in and converged that one. The same file declared `--json`
on the root parser and again on a subparser, with the same defect.

Declare the flag once where it belongs, or give every subparser copy
`default=argparse.SUPPRESS` so an absent flag leaves the outer value alone --
readers of the value already need `getattr(args, "name", None)`, since SUPPRESS
means the attribute can be absent. When adding a subparser to an existing CLI,
grep the file for options declared more than once and check each one.

## A detached process must keep an error channel

Session readiness is held by the hook's process exit AND stdout-pipe EOF, so a
child inheriting that pipe blocks exactly like foreground work -- mechanics and
measurement in
[engine-internals.md](bootstrap/skills/bootstrap/references/engine-internals.md).
Backgrounding with the fds redirected away is therefore correct. The trap is
discarding **stderr** along with stdout.

bootstrap dispatched provisioning with `2>&1` onto `/dev/null`; a fatal shell
error inside it reached no log, no stderr and no display file, so the failure
was indistinguishable from a clean pass -- and a healthy pass is also silent
(bootstrap 0.86.1; mechanism in engine-internals.md).

Three rules follow:

- Send a detached child's stderr to a FILE, not `/dev/null`. A file costs
  nothing against the measured constraint, because what holds the session is
  inheriting the parent's PIPE, not holding an fd on disk.
- Give the wrapper its own crash path, so a failure BEFORE the real program
  starts still reports.
- Never return an unconditional success string from a fire-and-forget spawn.
  Wait, bounded, on the process that ACCEPTS the request -- `osascript`,
  `cmd /c start`, the terminal emulator itself -- read its exit status, and
  classify a spawn `OSError`, a nonzero exit and a deadline separately. The
  success string then names what was confirmed, that the request was accepted,
  and never a window or a prompt the parent cannot see. This is reachable on
  every platform, because each one has such an accepting process; what differs
  is only the mechanic. Running the acceptor to completion suits `osascript`
  and `cmd /c start`, while `xterm -e` and its kin ARE the window and outlive
  the prompt, so those need a bounded wait whose three outcomes are a nonzero
  exit (failure), a zero exit (a client that forwarded to a server) and still
  running at the deadline (accepted). secrets-kit's macOS launcher reported
  "opened a new Terminal window" for any `osascript` that merely STARTED,
  catching only a spawn `OSError`, so an Automation-permission denial read as
  success (fixed for macOS in secrets-kit 0.8.3; its Windows and Linux
  launchers return on a bare `Popen` and are open work, so read this rule as
  describing the standard rather than the current state of all three).

The general rule: **when success and failure are both silent they are
indistinguishable, and the failure gets attributed to something else.**

## Duplicated seam types across a shared-lib boundary

When one plugin's library adapts another's, the seam types are duplicated on
purpose: the consumer keeps its own `Response` / `Options` / protocol types as
its caller-facing surface and adapts field-for-field across the boundary, so a
shape change surfaces at the adapter instead of propagating silently.
llm-kit's `pipeline/runtime/platform.py` does exactly this over
`llm_kit.completion`.

The duplication has a cost to state wherever the seam is documented: two
identically-named types in a dependency chain are still two types.
`llm_kit.completion.halt.HaltError` and
`llm_kit.pipeline.runtime.platform.PipelineHaltError` share no base, so a
consumer that caught the former around a pipeline call would get a handler
that never fires and no error anywhere. The pipeline type is named
`PipelineHaltError` for that reason (`HaltError` remains in that module as an
alias). When
adding a duplicated type to a seam, name it distinctly or document which side
a caller must import from.

## A caller that sets the deadline owns the timeout

A plugin above `llm_kit.completion` passes its own budget down as
`BackendOptions.timeout_s`. When that budget expires, the exception coming back
is evidence about the CALLER's deadline and says nothing about the endpoint --
so classifying it as a provider halt makes the consumer exclude a perfectly
healthy endpoint, and (where the halt is persistent) collapse a retry budget it
believes it still has.

The jobs runner hit this twice, with two different transports and the same reasoning:

- CLI backends -- llm-kit (`llm_kit.completion.halt`) maps `AgentTimeoutError` to
  `HALT_RATE_LIMIT`, which is correct for a caller that did NOT set the
  timeout ("CLI-layer backoff is functionally a rate limit"). the jobs runner did, so
  `max_attempts: 3` silently became one attempt.
- HTTP backends -- `OpenRouterBackend` began honoring `timeout_s` as the
  OpenAI client timeout, and `openai.APITimeoutError` is a SUBCLASS of
  `APIConnectionError`, so a consumer treating connection errors as
  "endpoint unreachable" excluded a merely slow endpoint for the whole run.

Two rules. Classify the caller's own deadline BEFORE any transport-error test,
because the timeout type is frequently a subclass of the broader one. And when a
transport starts honoring `timeout_s`, re-check every consumer's exception
classification -- the change is invisible from below and looks like a bug in the
consumer's retry policy from above.

The fix belongs on the CONSUMER side in both cases; plugin boundaries are hard
boundaries, and llm-kit's mapping is right for the callers that did
not set the deadline.

## Describing a plugin

Describe a plugin by the question it answers and the altitude it holds, in one
sentence, before anything else. llm-kit's completion layer answers which endpoint,
model, key, and transport, then makes one call; its pipeline layer answers
what a run of many calls needs. State the dependency direction and the reason
for it in the same breath: a concern sits above the line when it is a policy
question -- what a cache is keyed on, what a budget is measured against, how
many calls run at once, what a valid output looks like -- that the lower layer
would have to answer once on behalf of every caller by guessing.

Three descriptions to avoid, because each one leaves the reader unable to
decide whether to adopt: by packaging (what files or subpackages it ships), by
size (line or module counts, "the largest module"), and by negation (what it is
not, or what it does not do). A missing capability is only worth naming when it
names the owner instead -- "run-level retry belongs to the caller" is a
boundary; "no retry" is a gap.

## Removing a public name needs a deprecation window

A removed or renamed public name keeps a shim that emits `DeprecationWarning`
for two minor versions, and a behavior change from success to raise follows
the same window. Policy, rationale, and the contract-listing convention:
[docs/reference/deprecation-policy.md](../docs/reference/deprecation-policy.md).
llm-kit's listing (`contract/public-surface.json`) and guard are the reference implementation.

A brief or plan that deletes, renames, or changes the signature of a
module-level name in a plugin library cites
[docs/reference/deprecation-policy.md](../docs/reference/deprecation-policy.md)
and requires the shims in the same change. Observed failure: skills-kit M6
(0.93.0 through 0.96.0) removed 11 public `skills_kit_lib/audit.py` names
without shims because no wave brief cited the policy. The gap surfaced only at
code review, after an intervening publish had shipped it; it was
fixed forward in 0.97.0.
