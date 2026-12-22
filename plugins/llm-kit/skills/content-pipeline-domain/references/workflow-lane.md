# The workflow lane

A second way to run a content-pipeline unit's worker session, alongside the
background-session lane `session-recipients.md` describes: through the
native Workflow tool's `agent()`/`parallel()` primitives instead of
`claude --bg`. This reference is for a developer wiring their own consumer
onto that lane -- the mount owner, not the session orchestrating a run (that
procedure is `Skill(llm-kit:workflow-pipeline)`).

Both lanes speak the same protocol described in `session-recipients.md` --
the same `{"protocol_version": "2", "verb": ..., "payload": ...}` envelope
in, the same typed `{"ok": ...}` reply out, the same `WorkerCommand`,
`environment`, and `expected_unit_seconds` adapter fields. Everything in
that reference about the protocol, the allowlist principle, the fence line,
and repeat-safe apply on resume applies here unchanged. What differs is who
claims, who renews, and how a run is assembled.

## How this lane differs from the background lane

**The agent claims its own unit.** In the background lane, the dispatcher
claims each unit before launching that unit's session and hands the worker
a fencing token in its launch prompt -- the worker itself never calls
`claim`, which is exactly why `claim` and `renew` do not appear in
`worker_envelopes_for`'s verb set. This lane is the opposite: there is no
separate dispatcher process, because the native Workflow tool cannot be
invoked from inside a subagent. The top-level session that invokes the
Workflow tool is the only thing that could claim on an agent's behalf, and
it does not -- claiming from the top level would mean either holding a
whole wave of claims open while agents run one at a time (starting every
unit's whole-runtime lease long before its agent is scheduled) or chunking
the wave into one Workflow invocation per unit, which this lane does not
do. So each agent runs the `claim` verb itself, as its first protocol call,
and the resulting fencing token is the sole authority for every step after
it.

**The fencing token comes from the claim reply, not a launch prompt.** A
background worker receives its token already resolved, embedded in its
launch prompt text. A workflow agent has no such prompt-time token: it
learns its token only from the reply to its own `claim` call, at runtime,
and every later step (writing the fence line into its answer file, filling
`<FENCING_TOKEN>` into its submit or fail envelope) uses that reply value,
never a value baked into the pack ahead of time.

**No dispatcher, no renewer, whole-runtime leases.** The background lane's
Python dispatcher renews a live worker's lease on a schedule
(`supervise_tick`), so a unit becomes reclaimable only once a dead worker's
session has actually gone quiet. This lane has no equivalent process
running alongside the agents, so there is no renewal at all: a unit's lease
is sized once, at claim time, to cover the agent's entire expected runtime
(`lease_for`'s `max(300, cost * 2.0)` headroom), and nothing touches it
again until the agent's own `submit`/`fail` call, or until it lapses. A
lapsed lease is reclaimed the same way an abandoned background-lane unit is
-- transparently, on the next candidate selection -- but nothing inside one
Workflow invocation renews a lease mid-flight, ever.

Must read when invoking `llm-kit:run-ready-wave`, passing it the `build_wave_args` output, or reasoning about how it splits a wave into lanes and what it mutates: [run-ready-wave-script.md](run-ready-wave-script.md).

## Per-agent and aggregate schemas

Each agent returns exactly one object matching a value-bounded schema --
`additionalProperties: false`, a closed `outcome` enum (`accepted`,
`failed`, `halted`, `claim_unavailable`), a bounded `attempts` integer, and
a closed `error_code` enum. The agent supplies no identity field and no
free-form string anywhere in its return; `unitId`, `ordinal`, and
`workerId` are attached from the pack after the agent returns, never taken
from what the agent reports, so a garbage or duplicated identity claim
inside an agent's own reply cannot leak into the aggregate.

The aggregate the Workflow tool call ultimately returns -- run and batch
ids, wave size, lane count, per-outcome counts, the per-unit array in
position order, and an explicit `advisory: true` marker -- is a summary of
those self-reports, not a read of the store. Bounding the schema's values
closes the channel where an agent could smuggle unbounded content through a
free-form field, but it does not stop an agent from misreporting its own
enum value honestly-shaped but wrong. Treat the aggregate exactly as
advisory as its marker says: reconcile it against the store's real state
before treating any unit as settled. `Skill(llm-kit:workflow-pipeline)`
owns that reconciliation step for the orchestrating session; this reference
only describes the shape the mount must produce and accept.

## The lease rule, and what a bounded expiry means for a unit

A lease starts the moment an agent's `claim` call succeeds and is sized
once, with no renewal, to cover the agent's entire expected runtime. If an
agent's session dies or stalls before it submits or fails, its unit's lease
simply runs out -- there is no dispatcher watching for that, and nothing
inside the same Workflow invocation notices or reacts. The unit sits
`CLAIMED` with an expired lease until the *next* wave's candidate
selection reclaims it, which is a normal, expected outcome of this lane's
lack of a renewer, not a failure to design around. Bound this lease
generously: if the mount's declared `expected_unit_seconds` under-costs a
genuinely agentic unit, a slow-but-healthy agent's lease can lapse and be
reclaimed by a later wave's agent while the original is still working --
duplicating spend on that unit, never corrupting its stored result, because
a stale agent's eventual submit is refused once its fence is superseded (see
the residual below).

## The allowlist recipe

Build a workflow agent's allowlist from the same three per-unit command
strings and three Write targets `session-recipients.md` describes for a
background worker, with one addition: `claimCmd` must be allowlisted too,
because in this lane the agent runs it, not the orchestrator. All four
command strings and all three Write targets are deterministic in
`(runId, unitId, workerId)` alone -- no unit content, no timestamp, no
fencing token -- so a consumer can compute and pre-authorize a unit's full
set before any agent runs, exactly as `session-recipients.md` describes for
the background lane's six strings. The **orchestrating session's** own
tool-permission allowlist is what actually gates a workflow agent's calls,
because a workflow agent inherits that allowlist and has no permission mode
of its own -- there is no per-agent grant step analogous to a background
session's own launch-time permissions.

## The self-claim residual -- stated honestly, not as solved

Self-claim is a deliberate departure from the background lane's anti-zombie
property: `worker_envelopes_for` withholds a `claim` envelope specifically
because that is "what stops a session left alive by an earlier dispatch
from re-claiming a unit." This lane gives that property up on purpose, and
what replaces it is bounded, not eliminated.

The claim envelope this lane writes is **worker-scoped** -- keyed on
`(runId, unitId, workerId)`, not just `(runId, unitId)` -- so a later
wave's fresh worker id never collides with, or overwrites, an earlier
stalled agent's own claim envelope. That closes identity confusion between
concurrent or overlapping generations of the same unit.

It does not close the timing gap. A workflow agent that stalls after
claiming -- blocked, slow, or otherwise not making progress -- still holds
a syntactically valid, worker-scoped claim command it could still run.
If it fires *after* a later wave's lease on the same unit has since
expired, the store's `claim` handling transparently reclaims the expired
lease and issues a new fence to whichever agent claims next; a stale
agent's eventual `submit` then lands as a fence mismatch and is refused,
not accepted. The bound this gives you is real -- **duplicated spend on a
unit, and no corrupted store state** -- but the fence covers only the store.
Any other effect the stale agent produced before the refusal (files written,
external calls) is not fenced, and the consumer must make it idempotent. It
is a bound on the blast radius, not a proof that only one agent ever holds a live claim
for a unit at a time.

The instruction a worker follows -- "on any typed refusal reply, return
immediately; never run the claim invocation again" -- is exactly that: an
instruction to the agent, stated in its brief, not a mechanism this lane
enforces independently of the agent choosing to follow it. Do not describe
one-claim-per-agent as an invariant this lane guarantees. A consumer that
needs to know whether it actually held in a given run should inspect real
attempt rows for exactly one claim per worker id, rather than trusting the
aggregate or the brief's instruction alone.
