## Reading the report

`DispatchReport.accepted` lists every unit this call dispatched or recovered
whose STORE state is accepted when its dispatch ended -- whatever `settled`
says. A worker that accepts and then blocks or lingers settles as `blocked` or
`session_lingering` and is still listed in `accepted`, because `settled`
describes the session and the store holds the truth about the unit. Read
`accepted` for which of this call's units finalize will apply; finalize also
applies units accepted earlier in the run whose apply is not yet recorded. Read
`settled` for how each session ended.

`DispatchReport.leaked_sessions` lists the short ids of sessions the
dispatcher tried to end and whose `rm` failed or raised. They may still be
running; stop and remove them by hand (`claude stop <id>`, `claude rm <id>`).

`DispatchReport.settled` maps a unit id to how its dispatch ended. The
vocabulary a consumer will actually see:

- `accepted` -- the happy path: the worker submitted, the submission was
  accepted, and its session exited.
- `done_unaccepted` -- the session ended without an accepted submission.
- `blocked` -- the session is waiting on something (commonly a permission
  prompt) with nothing timing it out. The dispatcher stops renewing
  immediately, so the unit becomes reclaimable once its lease expires. If the
  unit was already accepted, it is also listed in `accepted` and is not
  reclaimed.
- `missing` -- the session vanished from the session listing.
- `session_lingering` -- the unit was accepted but the worker's session
  outstayed `terminal_exit_grace_seconds`; the dispatcher ended it with
  `stop` and `rm` and freed the slot. The unit's work is fine; only the
  session overstayed.
- `claim_failed` -- the dispatcher could not claim the unit, so nothing was
  launched for it. Routine: between candidate selection and the claim the
  unit went terminal or was claimed by someone else (a still-live earlier
  worker settling its own unit). The wave skips that unit and carries on
  with the rest; a halted run reports `claim_failed` here too, alongside
  `halted`.
- `already_terminal` -- an exhausted unit the dispatcher went to fail was
  already terminal when it tried, so the end state it wanted holds and
  nothing was done. Not a failure, and deliberately absent from
  `failed_exhausted`, which records only units this wave itself failed.
- `claim_refused` -- an exhausted unit the dispatcher went to fail had been
  re-claimed with a live lease, so it is no longer abandoned and not this
  dispatcher's to fail. Skipped for the rest of this wave.
- `worker_failed` -- the worker reported terminal failure; the unit is
  terminally FAILED and its FAIL attempt stays available for handoff.
- `wave_exit` -- the wave stopped while this dispatch was still open, so the
  dispatcher closed it on the way out. Every dispatch this call opened is
  settled before `dispatch_wave` returns, including on an abort: a unit is not
  reclaimable while its dispatch is open. If a dispatcher process dies and
  leaves one open, the next `dispatch_wave` call on the run adopts or settles it.
- `failed` / `stopped` -- the session itself ended in that state.
- `dropped` -- the unit's fence or claimant changed, so this dispatcher let the
  dispatch go.
- `superseded` -- an open dispatch from an earlier dispatcher whose unit no
  longer belongs to that dispatch's worker.
- `orphaned_preconfirmation` -- an earlier dispatcher's open dispatch that never
  got a session.
- `unknown:<state>` -- the CLI reported a session state the driver does not
  recognize.

`DispatchReport.halted` is a halt kind: `rate_limit`, `auth`, an operator
`pause`, or `repeated_failure` (the breaker set by
`systemic_failure_halt_threshold`). `launch_stderr` and
`launch_rc` are set only on a `launch_misconfiguration` abort.

`DispatchReport.aborted_reason` is set when the loop stopped early rather
than exhausting the wave: `launch_misconfiguration` (a launch never reached
an observed running state -- its own dispatch row in the store is recorded as
`launch_failed`, which does not appear in `settled`, and the wave stops rather than repeating a launch every later unit would fail
the same way), `dispatcher_lease_lost` (another
dispatcher took the run; the lease is re-acquired before every launch, so slow
launches alone do not lose it), `dispatcher_lease_held_by_another_dispatcher` (this
call never started, and launched nothing), or `wave_stalled` (nothing
progressed for `stall_timeout_seconds`). An abort is not a halt: a halted run
parks until `resume_run` clears the halt, while an abort means this call stopped and its reason
tells you whether to investigate the environment or simply call again.
