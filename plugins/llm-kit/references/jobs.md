# Durable agent jobs

`llm-kit jobs` is durable execution for heterogeneous agent jobs through a bounded
worker pool (the `llm_kit.jobs` package).

A job file declares work; the runner executes each job once, selects a model
from the job's declaration through `llm_kit.dispatch.declaration`, and accepts a
result only when a command says so.

```bash
llm-kit jobs --version
llm-kit jobs run jobs.yaml [--store PATH] [--timeout SECONDS] [--run-id ID] [--max-parallel N]
llm-kit jobs status <run-id> [--store PATH]
llm-kit jobs resume <run-id> [--store PATH] [--timeout SECONDS] [--max-parallel N]
llm-kit jobs resolve <run-id> <interrupt-id> (--input JSON | --input-file PATH | --reject [--reason TEXT]) [--store PATH]
llm-kit jobs cancel <run-id> --reason TEXT [--job ID] [--store PATH]
llm-kit jobs events <run-id> [--store PATH] [--out PATH]
llm-kit jobs gc [<run-id>] [--store PATH] [--accepted-only] [--force]
```

`--run-id` preassigns the run's identity, so a caller that backgrounds a run
already knows what to pass to `status` and `resume`. Without it the runner
generates one and prints it with the final snapshot -- which is too late to
poll. `--timeout` is the runner's own per-attempt budget and defaults to 900
seconds.

Exit codes: **0** every job accepted (or the verb succeeded), **1** a job was
rejected, failed, halted, could not be routed, was rejected by an operator,
expired or was cancelled (or `resolve` refused a resolution), **2** a usage
error, **3** the runner itself failed (including an unknown run, job or
interrupt, or a missing store), or `events` refused an export, **4** `run` or `resume` ended with no failure but at least
one job waiting on an interrupt. An unattended caller should branch on 1 versus
3: the first is a result about the work, the second is a result about the runner.
Exit 4 is neither: the run is healthy and waiting on a person (see "Durable
interrupts").

## The job file

```yaml
jobs:
  - id: lint
    prompt:
      system: "You are a coding assistant."
      user: "Fix the lint errors."
    models: [qwen38-5090, luna, sonnet]
    requirements:
      params: [cwd]
    directory: .
    contract:
      command: [python, -m, pytest, tests/lint]
```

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

When `--store` is omitted, the default store path is CWD-relative:
`.local-data/plugins-kit/job-kit/runs.sqlite3` under the current working
directory.

## Options

A job's optional `options` mapping carries `allowed_tools`,
`disallowed_tools`, `effort`, `system_prompt_mode`, `max_tokens`, `temperature`
and `extras` through to the completion seam. `max_tokens` must be at least 1
and `temperature` must be in the range 0 to 2. If omitted, both are unset: no
output cap is chosen by the job, so the transport's own rule applies (see
`completion-seam-contract.md`, "Output cap"), and the endpoint/model default
applies to temperature; set either per job to override. `effort` overrides the reasoning effort the endpoint registry entry
carries: effort is a property of the ENDPOINT, so a job that needs more
deliberation than its endpoint's default says so here, and leaving it unset
emits exactly the argv an existing job file always did. The value must be one the
selected entry's exact model accepts: the Codex and Claude CLI backends hold an
effort to that model's measured menu before dispatch (the `luna` family stops at `max`,
the `sol` family also takes `ultra`), and `llm-kit models catalog` lists the menus.

A job may instead state the effort per declared entry, in a `model_efforts`
mapping beside `models` (a sidecar, so `models` stays the shared declaration
grammar):

```yaml
models: [luna, sonnet]
model_efforts: {luna: high, sonnet: low}
```

When present it must name every declared id and nothing else, and it excludes
`options.effort`. Each attempt runs at the selected entry's effort. An entry
whose adapter delivers no effort is refused before dispatch (the job ends
`unroutable`, naming the entry), and an attempt whose seam reports the effort
dropped fails with `effort_dropped` instead of reaching the contract.

A job may also carry exhaustive `model_requirements` and `model_options`
sidecars beside `models`:

```yaml
models: [harness, transport]
model_requirements:
  harness: {}
  transport: {params: [max_tokens, temperature]}
model_options:
  harness: {}
  transport: {max_tokens: 8192, temperature: 0.2}
```

Each non-empty sidecar must name every declared id exactly once and no other
id. An absent or empty sidecar is unused. An entry's effective mapping is the
job-level mapping merged with that entry's sidecar mapping. The two sources
must be disjoint: setting the same key in both is rejected with an instruction
to state it in one place. `model_options` accepts only `max_tokens`,
`temperature`, `effort` and `extras`; `allowed_tools`, `disallowed_tools` and
`system_prompt_mode` remain job-level. `model_efforts` and any per-model
`effort` are mutually exclusive, and a per-model effort receives the same
pre-dispatch deliverability check as `model_efforts`.

Selection, arming and dispatch use only the chosen entry's effective mappings.
The run-level `disallowed_tools` floor is added to every entry's effective
requirements and unioned into its dispatch options after those options are
chosen. Jobs without these sidecars keep the legacy single-`describe` path and
their durable definition mapping is unchanged.

`workspace` accepts `directory`, `base_ref` and `isolate`; `isolate` defaults
to `false`.

Every path-typed field -- `directory`, `contract.directory`,
`workspace.directory`, `workspace_root` -- resolves relative to the job file's
own directory, so `directory: .` means the job file's directory and job files
need no absolute paths. Paths inside PROMPT text are just text and are not
resolved.

### What a contract receives

The contract command runs in the attempt's workspace with the completion text
on **stdin** and this attempt's identity in the environment: `JOB_KIT_RUN_ID`,
`JOB_KIT_JOB_ID`, `JOB_KIT_ATTEMPT_NO`, `JOB_KIT_ENDPOINT`, `JOB_KIT_BACKEND`,
`JOB_KIT_MODEL`. Three more concern interrupts and are described under
"Durable interrupts": `JOB_KIT_INTERRUPT_REQUEST` (where a contract may write a
request), and, on a continuation only, `JOB_KIT_INTERRUPT_ID` and
`JOB_KIT_INTERRUPT_RESOLUTION`. `JOB_KIT_CONTINUATION_NO` accompanies them as a
counter.

Use them. A contract that only checks a fixed output path for an existing file
passes on an artifact an EARLIER run left behind -- an attempt that produced
nothing at all is accepted. Read the result from stdin, or write it to a path
carrying `$JOB_KIT_RUN_ID`, so the check observes THIS attempt.

Usage counts are nullable: a transport can complete without reporting tokens,
and unknown usage is recorded as unknown rather than as zero.

## Making one job depend on an earlier one

A run is a FLAT set: the runner passes nothing between jobs and gives each its own
workspace. A later job can still consume an earlier one's output, through two
facts and no runner feature:

- the earlier job's contract writes its result somewhere OUTSIDE the workspaces
  (an absolute path, or a directory named by an environment variable you set
  before `run`), because garbage collection can discard a worktree;
- jobs run in declaration order, so the earlier job is finished before the later
  one starts.

**Put the correlation in the contract, not the prompt.** A prompt is an opaque
string and cannot interpolate the run id, so a prompt can only say "the newest
file matching this pattern" -- which will happily read a PREVIOUS run's output.
The downstream contract has `JOB_KIT_RUN_ID`, so it can require the upstream
artifact of THIS run and reject anything else. Loose prompt, strict contract.

**This holds only at `max_parallel: 1`** (the default). Above that a flat set
gives no ordering guarantee, so a file-mediated dependency is not safe. A DAG is
deliberately out of scope; if you need ordering beyond what declaration order
gives you, run two runs.

## What `max_parallel: N` gives up

`max_parallel: N` runs up to N JOBS at once, each in its own worker. The unit is
a whole job driven to a terminal state or to its attempt budget, so a single
job's attempts stay strictly sequential and the attempt ledger stays
append-only. `llm-kit jobs run --max-parallel N` overrides the file and is what the
ledger records; `llm-kit jobs resume --max-parallel N` applies to that pass only and
does not rewrite the record.

Four properties are forfeited above 1, and none of them is recoverable by
configuration:

- **Ordering.** Jobs are submitted in declaration order and finish in whatever
  order they finish. The file-mediated dependency above is unsafe here.
- **Halt narrowing becomes dispatch-time only.** An endpoint that returned a
  persistent halt is excluded from jobs dispatched AFTER the halt is recorded.
  Jobs already in flight on that endpoint are never cancelled: they run to
  completion and their attempt rows are recorded truthfully, because an aborted
  invocation cannot be reported honestly.
- **Ctrl-C stops dispatch, not work.** An interrupt stops new dispatch and waits
  for in-flight attempts to finish. The interrupt-recording paths in the runner
  fire in the thread that owns the attempt, so at `max_parallel: 1` an interrupt
  is recorded against the attempt it hit; above 1 the run ends after the
  in-flight attempts complete and are recorded as their own outcome.
- **Interleaved stderr.** Backends stream to stderr as they go, so N workers
  produce interleaved output. Each line carries its job through the
  `[job:<id>]` prefix; the ledger, not the console, is the record of a run.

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

## Cancelling a run

The optional Python [job supervisor](job-supervisor.md) owns local processes across manager restarts.
It stops the owned tree before ledger cancellation. It does not change the CLI contract below.

`llm-kit jobs cancel <run-id> --reason TEXT` stops the work a run still owes:
every job that has not ended (`pending`, `running` or `waiting`) becomes
`cancelled`, a terminal state. `--job ID` cancels only that job.

```bash
llm-kit jobs cancel nightly-2026-10-19 --reason "operator stopped the run"
llm-kit jobs cancel nightly-2026-10-19 --job build --reason "superseded" --store ./runs.sqlite3
```

**Stop the run process first.** `cancel` edits the ledger; it does not signal
anything, and llm-kit holds no lease on a ledger, so it cannot tell whether a
runner is still alive. A runner that outlives a cancel writes to jobs `cancel`
already closed. Stop the `run` or `resume` process (and the agents it started),
then cancel.

It prints one JSON object, `{"run": ID, "jobs": [{"id", "state", "outcome"}]}`,
with one entry per job considered, in ledger order. `outcome` is `cancelled`
when this call ended the job and `already-terminal` when the job had already
ended in any terminal state (including `cancelled`), in which case it is left
exactly as it was. Repeating a cancel is therefore safe and writes nothing.
Exit **0** on success; **3** for an unknown run or job or a missing store
(nothing is created); **2** when `--reason` is missing.

For each job it ends, one transaction:

- resolves the job's open interrupt as `cancelled` (a fourth resolution outcome
  beside answered, rejected and expired), so `status` does not list it as
  waiting for an answer, and a later `resolve` of that interrupt is refused as a
  conflict;
- ends a live continuation as `cancelled`;
- resolves a live reservation as `cancelled` (its `lost_at` is set when the
  invocation had been armed), so `resume` has nothing left to recover;
- sets the job `cancelled` with the reason as its error message.

A per-attempt worktree is kept; `llm-kit jobs gc` reclaims it like any other
terminal job's. A run whose jobs are all terminal is `completed`; `run` and
`resume` exit 1 for a run that holds a cancelled job, and `status` counts it
under `counts.cancelled`.

`cancel` writes ledger **schema 13**. A ledger it has opened cannot be read by
the retired job runner, or by an llm-kit older than the release that added
`cancel`; they refuse it with "database schema version 13 is newer than this ...
supports".
That refusal is deliberate (see the "What reads and what migrates" section).

## Execution events

Every ledger transition also records an execution event in the common
envelope `plugins-kit.execution-event/v1` (bootstrap's plugin-dev skill,
`references/execution-events.md`). The event is written in the same SQLite
transaction as the fact it describes, so it exists if and only if the fact
committed. `llm-kit jobs events <run-id>` prints the run's stream as JSON Lines, in
`seq` order; `--out PATH` writes it to a new file instead and refuses a file
that already exists.

| Ledger fact | Event |
| --- | --- |
| run created | `job-kit:run-created` (payload `max_parallel`, `job_count`) |
| attempt reserved | `dispatch-selected` (payload `endpoint`, `budget_no`) |
| invocation armed | `call-started` |
| attempt appended | `usage` when usage is known; `result` (`status`, and `error_code`, `halt_kind`, `acceptance` when present); `terminal` when the attempt ends the job |
| reservation resolved before invocation | `result` (`status: not-invoked`, `reason`), then `terminal` (`state: failed`) |
| reservation lost to a dead process | `result` (`status: lost`, `reason`), then `terminal` when the loss spends the last attempt |
| job cancelled | `result` (`status: lost`, `reason`) for a live reservation, `job-kit:continuation-result` (`status: cancelled`) for a live continuation, then `terminal` (`state: cancelled`, `reason`); no `interrupt` event closes a cancelled interrupt |
| job marked unroutable, halted or failed | `terminal` (`state`, `reason`) |
| interrupt requested with an attempt | `interrupt` (`phase: requested`, `interrupt_id`, `kind`, `expires_at`, `continuation_no`) after the attempt's `result` |
| interrupt answered | `interrupt` (`phase: resolved`) |
| interrupt rejected by an operator | `interrupt` (`phase: rejected`), then `terminal` (`state: operator_rejected`, `reason`) |
| interrupt expired | `interrupt` (`phase: expired`), then `terminal` (`state: expired`) |
| continuation begun / ended | `job-kit:continuation-started` / `job-kit:continuation-result`, then `terminal`, or `interrupt` for a follow-up request |

`interrupt` events use the envelope `plugins-kit.execution-event/v2`; every
other event stays `plugins-kit.execution-event/v1`, so a run that never
interrupts produces only `plugins-kit.execution-event/v1` events. No event carries a request
payload, a request schema or a resolution input; the operator's rejection
reason is the one free-text field, on `terminal`.

Identity: `run_id` is the run, `unit_id` the job id, and `attempt_id` the
attempt number as a string. `source.adapter` and `source.model` are the
attempt's backend and model. A job reaches exactly one `terminal`.

`seq` is unique across the whole run and follows the order the ledger recorded
the facts, including across `resume`. `at` is informational: it is the fact's
own timestamp when that is a UTC time, and the moment of recording otherwise.
A token count of 0 that means "not reported" is recorded as `null`, so a
total-only report stays total-only.

Run and job ids must fit the envelope (at most 200 characters, no control
characters); `run` refuses a job file that breaks this before writing
anything. A run created before the event log existed has no events
for its earlier facts, so `events` refuses to export it rather than present a
partial stream as its history.

Recording events needs bootstrap >= 0.136.0, the release that supports the
`/v2` envelope. With an older or absent `bootstrap_lib`, a write refuses before
anything is recorded and names the `claude plugin update` or
`claude plugin install` command that fixes it.

## Durable interrupts

A person can be a step in a run. A contract asks a question; the job waits,
durably, with no process alive; an operator answers with `llm-kit jobs resolve`;
`llm-kit jobs resume` continues. A wait is a healthy state, never a failure. The
request, answer and resolution rules run in `bootstrap_lib.interrupt_contract`
(bootstrap >= 0.137.0, probed before the ledger opens); its specification is the
plugin-dev skill's `references/interrupt-contract.md`.

### Job states and how status tells them apart

`llm-kit jobs status` distinguishes these outcomes by the recorded job state:

| State | Meaning |
| --- | --- |
| `waiting` | a valid interrupt request is open; not terminal |
| `operator_rejected` | an operator rejected the request; terminal |
| `expired` | the request lapsed before it was resolved; terminal |
| `cancelled` | `llm-kit jobs cancel` ended the job; terminal (ledger schema 13) |
| `failed` | the job failed; terminal |
| `halted` | provider-halted (auth, rate limit, credit or spent quota); terminal |

`rejected` (the contract refused the output) and `unroutable` remain distinct.
A run whose jobs are neither running nor pending, not all terminal, and at
least one `waiting`, has run status `waiting`. A waiting job holds no
reservation and spends no attempt budget, and its worktree is kept.

### The request envelope

A contract requests an interrupt by writing a JSON file to the path in
`JOB_KIT_INTERRUPT_REQUEST` (the file does not exist yet; stdout and stderr are
never read for state):

```json
{
  "schema": "job-kit.interrupt-request/v1",
  "kind": "approval",
  "request_schema": {"type": "object", "required": ["approved"],
                     "properties": {"approved": {"const": true}}},
  "payload": {"action": "push release tag", "target": "v1.2.0"},
  "expires_in_s": 86400
}
```

The file is UTF-8, at most 131072 bytes, and has exactly the keys `schema`,
`kind`, `request_schema`, `payload` and the optional `expires_in_s`. `kind`
matches `[a-z][a-z0-9-]*` (at most 64 characters). `request_schema` must use
only the JSON Schema subset that `llm_kit.schema.json_schema`
supports; a schema using any other keyword is refused. `payload` is a
JSON-native mapping. `expires_in_s` is an integer from 1 to 2147483647 seconds.
The exit code still governs the attempt:

| Contract exit | Request file | Attempt outcome |
| --- | --- | --- |
| 0 | absent | accepted |
| 0 | valid | the job waits (`waiting`, acceptance outcome `interrupt_requested`) |
| 0 | present, invalid | failed, acceptance outcome `request_refused`, `error_code` `interrupt_request`, naming the fault |
| non-zero | absent | rejected per the attempt budget |
| non-zero | present | failed, acceptance outcome `request_refused`, `error_code` `interrupt_request` |
| timed out or not run | any | decided by the timeout or not-run rule; the file is not read |

At most one request is open per job, and one request per contract run.

### Resolving

```bash
llm-kit jobs resolve <run-id> <interrupt-id> --input '{"approved": true}'
llm-kit jobs resolve <run-id> <interrupt-id> --input-file answer.json
llm-kit jobs resolve <run-id> <interrupt-id> --reject --reason "not this release"
```

Exactly one of `--input`, `--input-file` and `--reject` is required; `--reason`
is only valid with `--reject`. The interrupt id is in `llm-kit jobs status`
(`interrupts`). An answer is validated against the request schema recorded with
the interrupt, is at most 65536 bytes as canonical JSON, and must be JSON-native
(no NaN or infinity, no repeated keys). `--input-file` exists because quoting
JSON on a Windows command line is error-prone. `resolve` prints one JSON object:
`{run, interrupt_id, job_id, outcome, decision, state, store}` with `outcome`
`recorded` or `replayed`, or a refusal `{run, interrupt_id, refused, message,
errors}` where `refused` is `schema`, `input`, `invalid_json`, `conflict` or
`expired` and `errors` holds `{pointer, keyword}` entries for a schema refusal.

| Exit | Meaning |
| --- | --- |
| 0 | recorded, or replayed |
| 1 | refused: schema, oversized or non-JSON input, conflicting resolution, or expired |
| 3 | the runner failed: no store, unknown run or interrupt, or the schema validator is unavailable |

The resolution is immutable. Replaying the same decision with the same input
(compared as canonical JSON) exits 0 and writes nothing, even after the job has
moved on. A different decision or input for an already-resolved interrupt is a
conflict and changes nothing. An answer leaves the job `waiting`; a rejection
ends it `operator_rejected`. `resolve` never resumes the run: run
`llm-kit jobs resume <run-id>`. It is safe beside a live `run` or `resume`; an
answer that arrives mid-pass is continued by the next `resume`.

The schema validator must be usable before `run`, `resume`
and `resolve` touch the ledger; if it cannot, the verb exits 3 before opening,
migrating or writing anything.

### Expiry

No timer or daemon runs. An interrupt with an expiry lapses at its `expires_at`
(inclusive), and the lapse is recorded by the first writing verb that sees it:
`resume` records it before deciding what to dispatch, and `resolve` records it
and then refuses. `status` never records anything. For a waiting job whose
interrupt has lapsed, `status` shows the recorded `state` (`waiting`) beside an
`effective_state` of `expired`, and marks the interrupt `lapsed`; both are
shown, so a lapse nobody has recorded yet is visible.

### The continuation contract

After an interrupt is answered, `llm-kit jobs resume` re-runs the job's contract for
the attempt that raised it, with no model call, no new attempt and no attempt
budget spent:

- stdin is that attempt's recorded response text, and the working directory is
  its recorded workspace;
- the identity variables of that attempt are set, plus `JOB_KIT_INTERRUPT_ID`,
  `JOB_KIT_CONTINUATION_NO` (1, 2, ... per attempt) and
  `JOB_KIT_INTERRUPT_RESOLUTION`, the path of a runner-written file:

```json
{
  "schema": "job-kit.interrupt-resolution/v1",
  "interrupt_id": "7",
  "kind": "approval",
  "outcome": "answered",
  "input": {"approved": true},
  "payload": {"action": "push release tag", "target": "v1.2.0"},
  "resolved_at": "2026-09-30T10:00:00Z"
}
```

- a contract tells its first run from a continuation by the presence of
  `JOB_KIT_INTERRUPT_RESOLUTION`; a continuation may request a follow-up
  interrupt through a fresh `JOB_KIT_INTERRUPT_REQUEST`;
- exit 0 with no request accepts the job; exit 0 with a request waits again;
  a non-zero exit rejects it when the attempt was the last budgeted one and
  otherwise returns it to `pending` for a fresh attempt.

**A continuation runs at least once, not exactly once.** If the process is lost
or interrupted (Ctrl-C) during a continuation, the job returns to `waiting` with
its answer intact and the next `resume` runs the contract again. the runner cannot
observe what a killed contract did before it died, so it cannot make a side
effect idempotent: a contract that performs a side effect after approval must
make that side effect idempotent itself. What the runner guarantees is a stable
key: every run of the continuation for one interrupt receives the same
`JOB_KIT_INTERRUPT_ID` and a byte-identical resolution document (canonical JSON
built only from the recorded interrupt and resolution, with the recorded
`resolved_at`). Use those as the idempotency key. `JOB_KIT_CONTINUATION_NO`
changes on every re-run and is a counter, not a key.

### What reads and what migrates

`llm-kit jobs status` is read-only: it opens the ledger read-only, sets no journal
mode and never migrates it, so it can be pointed at a ledger written by an
older runner (schema 10 or later) without upgrading it. Below schema 12 it
reports no interrupts. Every other verb (`run`, `resume`, `resolve`, `cancel`,
`events`, `gc`) opens the ledger read-write, migrating it when needed (a schema
12 ledger becomes schema 13, in place, on its first such open), and a ledger
opened by a newer runner is refused by an older one -- which is how the retired
job runner and an llm-kit that predates `cancel` refuse a schema-13 ledger. `status` reports
`effective_state` per job, `interrupts` (with request schema, payload and
resolution) and `continuations` per run, and `read_at`. The request payload
and schema appear in `status` because the operator needs them to answer; they
never appear in events.
