# task-kit working sessions: binding rulings

Part of the [task-kit working sessions implementation plan](../working-sessions-plan.md).

## Binding rulings (user, 2026-10-21, verbatim)

> a claude code session is currently working on 'beta narrative pipeline' and that is not
> reflected in the task-kit interface. This may be an unimplemented feature, not sure. I think I
> should know if a claude code harness is currently working on a task.

> For example, the harness could register its host and process id and state it is working on the
> task within the task file itself. task-kit could validate that process is still running and the
> hostname matches.

> I don't like any dependency on the dashboard running

> if the data isn't in the task file, wherever it goes still needs to be commited, because we run
> this dashboard on multiple machines

Offered "keep task.yaml untouched; each host commits its own dev/tasks/.sessions/<hostname>.yaml
listing which tasks its live Claude sessions work (no merge conflicts: one writer per file, and
that writer is the only host able to verify its own PIDs)", the user answered:

> oh ok sure

> i mentioned including the process so we can verify local machines. For an external machine i
> agree for now that can be unverified. Eventually we will make it so the task-kit service is
> running on all the machines all the time, and then you can ask the other machine if it's valid
> or not, but that's for the future

> the `/task hand-off` procedure should include unregistering that you are working on a task. The
> `/task work` procedure should include registering that you are working on a task. If a human
> interrupts this, that is on the human. If you exit a harness I don't think that should count as
> interrupting working on a task.

> oh i suppose if you resume that will change your process id

> we might want to use a different identifier than process id i believe there is a session
> identifier that survives --resume

> i'm probably misremembering

> just use session id if you can't figure it out but there is a better uniquie identifier i am
> prety sure it has 'path' in the name

Readings applied (orchestrator decisions on those rulings): a registration is task-level and lasts
from `/task work` until `/task hand-off`; exiting or crashing the harness does not end it. Records
are keyed on the session id. The "path" identifier is the hook input's `transcript_path`, which is
`<project slug>/<session id>.jsonl` and so derives from the session id; it is recorded as a field,
not used as the key. On a resume that keeps the session id but changes `CLAUDE_PID`, a SessionStart
hook refreshes this machine's record for that session (a write only when such a record exists).
