# Task folder log.md contract

## `log.md` -- history

On-demand only. Exempt from the document size budgets -- it is the sink
rotation targets, and growth here is the system working (split logs,
`log-*.md`, inherit the exemption). Holds:

- Approaches tried that didn't work, with reasons -- **but only if the reason
  would re-bite a fresh agent.** A superseded approach whose reasoning is now
  obvious goes nowhere; the log is not a session diary.
- Decision rationale (only if not currently actionable; current-decision
  rationale belongs in the plan). Use the `provenance triad` shape from the
  framework -- surface / finding / follow-up -- where it fits.
- Surprises about the codebase that informed direction.
- Completed-step details rotated out of the plan.
- Notes that would help someone six months from now reconstruct reasoning.

Multiple log files (`log-decisions.md`, `log-dead-ends.md`) are fine when
volume justifies the split. (`task update` appends a mechanical timestamped
entry to log.md; the substantive content above is the agent's to write.)

A dated entry is a list line `- YYYY-MM-DD HH:MM: <detail>` in local time;
these lines are the task's activity history, and the review ranks and dims
tasks by the newest one. Write the time when you add an entry by hand. A
date-only entry (`- YYYY-MM-DD: <detail>`) still parses and reads as noon. Seconds, when present, are dropped.
