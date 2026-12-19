# Execution events

The execution-event stream a `llm-kit jobs` run records ([Durable agent jobs](jobs.md)).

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
