## Configurable: `max_agents` and `batch_size`

These are the only two settings this skill treats as a genuine power-user
preference, because protecting interactive session-pool quota against
maximizing throughput is a real tradeoff a consumer is entitled to make
differently from run to run:

- `max_agents` (default 4) -- how many worker background sessions may be open
  at once. Raising it finishes a wave faster at the cost of spending quota
  faster; lowering it conserves quota at the cost of wall-clock time.
- `batch_size` (default 25) -- how many dispatches elapse between status
  digests. The digests are returned together in `DispatchReport.status_digests`
  when the call ends.

Pass both directly to `dispatch_wave(..., max_agents=N, batch_size=M)`.

## Timing settings, and when to move them

Both timing settings have defaults that suit an ordinary run; move them only for the reasons
below, and never as a way to make a hanging wave finish sooner.

- `terminal_exit_grace_seconds` (default 300) -- how long a worker whose unit
  is already finished (it submitted and was accepted) may keep its session
  open before the dispatcher ends it with `stop` and `rm` and frees the slot.
  Nothing else in the system can close such a session, so this bound is what
  keeps a lingering worker from holding a slot indefinitely. Raise it if your
  workers legitimately do cleanup work after submitting; lower it to reclaim
  slots faster on a quota-tight run.
- `stall_timeout_seconds` (default 900) -- how long the wave may observe *no
  progress at all* before it gives up. Progress is anything that moved: a
  launch, a lease renewal, a settlement, a dropped slot, a terminal failure.
  A long-running but healthy unit renews its lease every tick and so re-arms
  this bound continuously -- it is never cut off by it. A silent worker does not
  trip it: the dispatcher renews on each tick while the session is running. Raise
  it when you raise `terminal_exit_grace_seconds` close to or above it, because a
  wave whose only open sessions are waiting out that grace makes no progress.

## The repeated-failure breaker

`systemic_failure_halt_threshold` (default 3; `0` or `None` disables it; a
negative or non-integer value raises `ValueError`) halts the run when that many
units settled as `worker_failed` carry a systemic failure code. A worker
environment that disagrees with the run's makes every session fail the same
way, and a terminal failure has no reset, so without the breaker each remaining
unit costs a session.

A worker attaches the code itself: its fail envelope may carry an optional
payload member `"code"` from a closed set (`model.SYSTEMIC_FAILURE_CODES`), whose only member is `"env_mismatch"` (its
verb was refused by the environment check). The protocol refuses any other
value and accepts an absent code, and the code is recorded in the attempt's
error text as `{"code": ..., "detail": ...}`. Failures without a systemic code
never count, however alike their text; units adopted from an earlier
dispatcher's open rows count too. The halt kind is `repeated_failure`, the
report's `halted` shows it, and undispatched units stay `PENDING`. Fix the
cause, call `resume_run`, then prepare and dispatch again; the units already
failed stay failed.

## Not configurable, and why

Storage engine, fresh-per-unit contexts, and single-dispatcher election carry
no setting. Each is a correctness decision, not a preference: the store's
fencing and lease semantics are what make concurrent dispatch and reclaim safe
at all; a worker session with unit content from a prior unit still in its
context is exactly the failure mode fresh-per-unit-context launches exist to
prevent; and a second concurrent dispatcher racing the first against the same
run's claims is a bug, which is why `dispatch_wave` acquires a run-level
dispatcher lease and a second caller exits without launching anything rather
than racing. None of the three has a scenario where a consumer would
reasonably want the alternative and still want this driver.
