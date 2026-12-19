# Durable interrupts

How a `llm-kit jobs` run waits on a person ([Durable agent jobs](jobs.md)).
A continuation runs at least once: see "Durable interrupts" in jobs.md before
a contract performs a side effect after approval.

A person can be a step in a run. A contract asks a question; the job waits,
durably, with no process alive; an operator answers with `llm-kit jobs resolve`;
`llm-kit jobs resume` continues. A wait is a healthy state, never a failure. The
request, answer and resolution rules run in `bootstrap_lib.interrupt_contract`
(bootstrap >= 0.137.0, probed before the ledger opens); its specification is the
plugin-dev skill's `references/interrupt-contract.md`.

## Job states and how status tells them apart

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

## The request envelope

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

## Resolving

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

## Expiry

No timer or daemon runs. An interrupt with an expiry lapses at its `expires_at`
(inclusive), and the lapse is recorded by the first writing verb that sees it:
`resume` records it before deciding what to dispatch, and `resolve` records it
and then refuses. `status` never records anything. For a waiting job whose
interrupt has lapsed, `status` shows the recorded `state` (`waiting`) beside an
`effective_state` of `expired`, and marks the interrupt `lapsed`; both are
shown, so a lapse nobody has recorded yet is visible.

## The continuation contract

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

## What reads and what migrates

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
