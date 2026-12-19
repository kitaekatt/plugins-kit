# Cancelling a run

How `llm-kit jobs cancel` ends a run's remaining work ([Durable agent jobs](jobs.md)).
Stop the run process before you cancel: see "Cancelling a run" in jobs.md.

The optional Python [job supervisor](job-supervisor.md) owns local processes across manager restarts.
It stops the owned tree before ledger cancellation. It does not change the CLI contract below.

`llm-kit jobs cancel <run-id> --reason TEXT` stops the work a run still owes:
every job that has not ended (`pending`, `running` or `waiting`) becomes
`cancelled`, a terminal state. `--job ID` cancels only that job.

```bash
llm-kit jobs cancel nightly-2026-10-19 --reason "operator stopped the run"
llm-kit jobs cancel nightly-2026-10-19 --job build --reason "superseded" --store ./runs.sqlite3
```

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
That refusal is deliberate (see [Durable interrupts](jobs-interrupts.md), "What reads and what migrates").
