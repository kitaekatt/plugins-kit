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
Exit 4 is neither: the run is healthy and waiting on a person (see [Durable
interrupts](jobs-interrupts.md)).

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
      command: [bash, -c, '"${BOOTSTRAP_PROJECT_PYTHON:-${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}}" -m pytest tests/lint']
```

## What it gives you

[Run guarantees](jobs-guarantees.md). Must read when writing a job's `models`, `requirements`, `contract`, `workspace` or `disallowed_tools`, or when explaining why an attempt ran on, skipped, waited on or excluded an endpoint.

When `--store` is omitted, the default store path is CWD-relative:
`.local-data/plugins-kit/job-kit/runs.sqlite3` under the current working
directory.

## Options

[Job options](jobs-options.md). Must read when setting `options`, `model_efforts`, `model_requirements`, `model_options`, `workspace` or path fields, or when reading the JOB_KIT_* contract environment.

Use them. A contract that only checks a fixed output path for an existing file
passes on an artifact an EARLIER run left behind -- an attempt that produced
nothing at all is accepted. Read the result from stdin, or write it to a path
carrying `$JOB_KIT_RUN_ID`, so the check observes THIS attempt.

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

[Run guarantees](jobs-guarantees.md). Must read when writing a job's `models`, `requirements`, `contract`, `workspace` or `disallowed_tools`, or when explaining why an attempt ran on, skipped, waited on or excluded an endpoint.

## Cancelling a run

[Cancelling a run](jobs-cancel.md). Must read before running `llm-kit jobs cancel` or interpreting its JSON output.

**Stop the run process first.** `cancel` edits the ledger; it does not signal
anything, and llm-kit holds no lease on a ledger, so it cannot tell whether a
runner is still alive. A runner that outlives a cancel writes to jobs `cancel`
already closed. Stop the `run` or `resume` process (and the agents it started),
then cancel.

## Execution events

[Execution events](jobs-events.md). Must read when exporting or consuming `llm-kit jobs events` output.

## Durable interrupts

[Durable interrupts](jobs-interrupts.md). Must read when a contract requests an interrupt, or before running `llm-kit jobs resolve` or resuming a waiting run.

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
