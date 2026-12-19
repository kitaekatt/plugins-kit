# Run guarantees

What `llm-kit jobs` gives a run ([Durable agent jobs](jobs.md)).

## What it gives you

- **Deterministic selection from a model declaration.** `models` is a list of
  llm-kit registry ids in the one declaration format (bootstrap's
  plugin-dev skill, `references/model-declaration.md`); a scalar is a
  one-element list. Each attempt calls `llm_kit.dispatch.declaration.describe(caller="process")` over it and takes the FIRST USABLE entry of the
  ranked list. An entry is skipped, silently, when it does not resolve,
  does not advertise the `requirements` the job states, is out of quota, is
  probed unreachable, or is excluded by a halt. Usable reset entries rank
  first; unpaced local entries keep their positions; paced entries fill the
  other positions by highest pace, then unpaced nonlocal entries follow in
  declaration order. Every attempt records the pace readings it was
  selected from (`pace_readings` in `llm-kit jobs status`), so a run is explainable
  from the declared list plus those readings. When no declared entry is usable
  the job ends with the floor: an error naming every declared id and why it
  could not run, which is the one place a skipped id is ever named. The
  `requirements` mapping is the requirement language of
  `llm_kit.completion.requirements.match_capabilities` over an adapter's
  advertised `Capabilities` -- see "Capability requirements" in
  `llm-access.md`; an entry whose backend advertises nothing is never selected. The keys `endpoint_preference`, `endpoint_preferences`, `endpoints` and
  `endpoint` are rejected: a job that uses one of them in place of `models`
  fails loading with an error that names the key and points to `models`.
  `run`, `resume` and `resolve` probe the frozen subset marker of
  `llm_kit.schema.json_schema` (`SUPPORTED_SUBSETS`) before they open the
  ledger, and exit 3 without it.
  A job carrying `model_requirements` or `model_options` first ranks the whole
  declaration with no requirements to establish pace order and reachability,
  then asks `describe([id], requirements=...)` about each entry in that order
  using that entry's effective requirements and the same reachability cache.
  Transport capability specialization therefore stays with the dispatch layer. The floor
  names every declared entry and its disposition when none matches.
- **Command-shaped acceptance.** A `contract` command must exit zero for the
  attempt to be accepted. Model output that does not satisfy it is a failure,
  not a result, so nothing downstream has to trust the text.
- **Durability.** Runs are recorded. `status` reports one, `resume` continues
  the non-terminal jobs of one, and an interrupted run does not restart from
  the beginning. A write-ahead reservation records the invocation boundary
  before the seam. Every attempt is still exactly one observed seam invocation:
  a process loss after arming is recorded as a reservation loss, not as a
  fabricated attempt row, and it consumes one retry budget unit.
- **Halts narrow the run; timeouts do not.** An endpoint that returns a
  persistent halt (auth, rate limit, insufficient credit, or a spent
  subscription pool) is excluded from the rest of the run, and the job's next
  attempt re-selects from what remains. A quota or credit halt on an entry that
  declares `conserve_usage` also records that entry out of quota until its
  reset, so later selections in the session skip it too. `max_attempts` bounds
  executions only: a halt that spends the last attempt ends the job with
  "attempt limit reached", never with the floor. An unreachable endpoint
  is excluded from the run only after a confirming probe: two observed
  unreachable attempts on that endpoint, where the later attempt starts after
  the earlier attempt ends and no non-unreachable attempt starts between them.
  An unreachable endpoint is excluded from later attempts of the same job after
  its first unreachable result. A `--timeout` expiry is the runner's own budget
  rather than evidence about the endpoint, so it is recorded as a retryable
  timeout and the endpoint stays eligible.
- **Per-attempt worktrees are opt-in.** A job in a git repository that sets
  `workspace.isolate: true` runs each attempt in a detached worktree at the
  run's observed HEAD. A job without that setting runs in its declared
  directory. A failed attempt's worktree survives until garbage collection.
  `llm-kit jobs gc <run-id> [--store PATH]` reclaims it; a dirty worktree needs
  `--force`.
- **A tool deny floor.** The job-file-level `disallowed_tools` applies to every
  job in the run. Harness endpoints are agent sessions, not plain completions;
  the floor is how a run declares what they may not do.
  Whole tool names retain their canonical guarantees. Broad write or shell
  denial still arms text-only mode. Native-child denial alone uses a narrow
  named-tool control when available, so Claude retains its ordinary tools.
  Scoped clauses such as `Bash(git push --force*)` and unknown tool names
  require the literal `disallowed-tools` control before dispatch. The response
  must report that control applied. Other adapters are refused for these clauses.
  The runner forwards the entire floor unchanged. It splits classification
  clauses only outside balanced parentheses and refuses malformed scoped syntax.
  A mixed floor keeps its whole-tool guarantees: `Write,Bash(git push *)`
  still requires filesystem-write denial.

## Backpressure

A transient overload does not halt a run. When a seam call raises (or returns
an error for) a `backpressure` or `rate_limit` halt, the runner records that call
as its own attempt, with that halt, then waits and calls the same model again
as a new attempt. Such a waited-out attempt does not spend the job's
`max_attempts` and does not exclude the endpoint. The wait is the halt's
`retry_after_s` when set, else exponential backoff with jitter. Each wait is
recorded as a `job-kit:backpressure-wait` event on the attempt it follows
(`retry_no`, `wait_s`, `waited_s`, and `retry_after_s` when known). When the
next wait would push the total past the cap, that attempt is recorded as the
`rate_limit` halt it was before, spends the budget, and the endpoint is
excluded and the next preference tried. Quota, credit and auth halts are never
waited out. In code, pass `backpressure=BackpressurePolicy(...)` to `llm_kit.jobs.run.run_job`.

| Opinion | Default | Setting |
|---|---|---|
| Total wait per call before falling back to a `rate_limit` halt | 600 s | env `JOB_KIT_BACKPRESSURE_CAP_S` (`0` disables waiting), or `BackpressurePolicy.cap_s` |
| First backoff when the halt gives no `retry_after_s` | 2 s, doubling | `BackpressurePolicy.base_s` (code only) |
| Backoff ceiling | 60 s | `BackpressurePolicy.max_s` (code only) |
| Jitter on a backoff wait | +/-25% | `BackpressurePolicy.jitter` (code only) |

The backoff shape has no file or env key: it is a code-level default, kept
because a caller that needs a different curve passes its own policy and no
user-facing workflow depends on it. The runner's writes go only to its
ledger.
