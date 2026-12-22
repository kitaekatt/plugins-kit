---
_schema_version: 1
name: background-pipeline
author: christina
skill-type: technique-skill
description: Use when orchestrating a content-pipeline run through Claude background sessions. Do NOT use for a worker's own unit (execute-work-unit) or the inline driver.
---

# Background Pipeline

The orchestration procedure for driving a content-pipeline run through Claude
background sessions (`claude --bg`), one Claude Code session at a time acting
as the dispatcher. It drives
`llm_kit.pipeline.execution.drivers.claude_bg.dispatch_wave` over a prepared
wave, and never runs unit content through its own context -- only ids,
outcomes, and status digests, the same invariant the driver itself upholds
(`DispatchReport` and `compute_status` are both content-free by construction).

## Contract

```yaml
technique_skill:
  _schema_version: "1"
  trigger_model: auto
  identity: Drive one content-pipeline run through Claude background sessions from a single dispatching Claude Code session, without reading unit content.
  scope:
    covers:
      - preparing a wave through the consumer's protocol mount
      - dispatching the wave with dispatch_wave and reading its DispatchReport
      - reading status digests at batch boundaries
      - finalizing accepted units and resuming a halted run
    excludes:
      - a worker's own one-unit procedure (use execute-work-unit)
      - the synchronous inline driver
      - the Workflow-tool lane (use workflow-pipeline)
  techniques:
    - id: run_background_wave
      name: Run a prepared wave through background sessions
      keywords: [background pipeline, dispatch_wave, claude --bg, finalize_run, DispatchReport, batch boundary, halted run]
      goal: Every unit of the prepared wave is settled and every accepted unit's output is applied through the adapter.
      steps:
        - n: 1
          action: Prepare the wave through the consumer's own protocol mount; the consumer's policy decides which units are ready and stale.
          tool: execution.protocol.build_handlers (prepare verb) or execution.controller.prepare_run
        - n: 2
          action: Dispatch the wave in one call that runs the full bounded loop (preflight, dispatcher election, launches up to max_agents, lease renewal, reclaim of dead workers).
          tool: llm_kit.pipeline.execution.drivers.claude_bg.dispatch_wave
          input: "store, run_id, wave, adapter, worker_command=..., max_agents=..., batch_size=..."
          expected: The call returns when the wave is exhausted or the run halts, with a DispatchReport.
        - n: 3
          action: Read DispatchReport.status_digests at batch boundaries; a digest carries counts and outcomes only.
          tool: DispatchReport.status_digests
        - n: 4
          action: Once dispatch settles, finalize so every accepted unit's output lands through the adapter's apply.
          tool: llm_kit.pipeline.execution.controller.finalize_run
          input: "store, run_id, adapter"
          on_failure: "A halted run parks at step 2. dispatch_wave does not clear a halt: once the halt condition has cleared, call controller.resume_run(store, run_id), then prepare and dispatch again."
      checklist:
        - "Wave prepared through the consumer's mount"
        - "dispatch_wave returned; aborted_reason read"
        - "Status digests read, no unit content ingested"
        - "finalize_run applied the accepted units"
      gotchas:
        - Never read a unit's prompt, a worker's answer text, or a validator's full feedback into the orchestrating session; only ids, outcomes, and status digests.
        - DispatchReport.accepted reflects store state; a unit settled as blocked or session_lingering can still be accepted and is finalized. Read settled for how the session ended.
        - An abort (aborted_reason set) is not a halt. A halt parks until resume_run clears it; an abort means this call stopped, and the reason says whether to investigate the environment or call again.
        - Do not build a pre-emptive quota gate that calls llm-kit's usage readers to decide whether to dispatch; the reactive halt path is the contract.
        - Flags passed through extra_launch_args may or may not compose with a background launch; the launcher exits 0 either way, so observe what a worker actually does.
        - Storage engine, fresh-per-unit contexts, and single-dispatcher election are correctness decisions with no setting.
```

## The four stages

1. **Prepare** -- build the wave through the consumer's own protocol mount
   (the `prepare` verb of `execution.protocol.build_handlers`, or the
   consumer's own equivalent call into `execution.controller.prepare_run`).
   This step decides which units are ready and stale; it is entirely the
   consumer's policy (strategy, gates, freshness) and this skill does not
   second-guess it.
2. **Dispatch** -- call `dispatch_wave(store, run_id, wave, adapter,
   worker_command=..., max_agents=..., batch_size=...)`. This is a single
   call that runs the full bounded loop: capability/auth preflight, dispatcher
   election, launching workers into free slots up to `max_agents`, polling and
   renewing leases each tick, and reclaiming units whose worker died. It
   returns when the wave is exhausted or the run halts.
   The dispatcher records terminal worker failure as `worker_failed` and
   preserves its FAIL attempt detail. `DispatchReport.recovered` lists units
   adopted from durable open dispatch rows without a second launch.
3. **Status at batch boundaries** -- `dispatch_wave` itself emits a status
   digest (`compute_status`'s dict form) every `batch_size` dispatches, and
   again on exit; read `DispatchReport.status_digests` rather than polling the
   store directly. A digest carries counts and outcomes only -- never a
   prompt, a unit payload, or a full output (the same invariant the protocol's
   `status` verb upholds).
4. **Finalize** -- once dispatch settles (accepted, halted, or exhausted),
   call `execution.controller.finalize_run(store, run_id, adapter)` to apply
   every accepted unit through the adapter's `apply`. Finalize is the only
   place a unit's output actually lands; nothing before it writes a
   consumer-visible side effect. If finalize is interrupted, run it again: it
   applies every accepted unit with no recorded apply outcome (neither
   succeeded nor rejected), including an interrupted one (listed in the
   digest's `apply_started_unit_ids`), so the
   adapter's `apply` must be repeat-safe -- it sets an end state, never
   appends.

A halted run (rate-limit, auth, an operator pause, or `repeated_failure`) stops
cleanly at stage 2 and parks. `dispatch_wave` never clears a halt: its next claim on a halted run
raises `RunHaltedError` and the wave returns `halted` at once. Once the halt
condition has cleared (the quota window reopened, the credential fixed), call
`execution.controller.resume_run(store, run_id)` (the mount's `resume` verb)
and then run stages 1 and 2 again -- prepare selects the units still pending,
including the one the halt returned to `PENDING`. Read the run's remaining
work with `execution.controller.unfinished_units(store, run_id)`; a unit left
CLAIMED by a dead session becomes reclaimable when its lease expires, and
`dispatch_wave` reclaims it.
A halt stops new claims immediately, but a submission that arrives after the
halt with a valid fencing token is still accepted exactly as if no halt had
happened -- a stale fence is rejected regardless. Lease renewal also differs
by lane during a halt: in the background lane the Python dispatcher renews a
worker's lease while its session is live, so a unit only becomes reclaimable
once a dead session's lease actually expires.

## Prerequisite: the launch directory must be a trusted workspace

`dispatch_wave` launches each worker with `claude --bg` in a working
directory: its `cwd` argument when given, else the working directory the
run's adapter environment records, else the dispatcher process's own. That
directory must already be a trusted workspace for the Claude CLI. Observed on
claude CLI 2.1.284: `claude --bg <prompt>` launched from a directory that is
not trusted exits 1 with the stderr `Workspace not trusted. Run `claude` in
<dir> once and accept the trust prompt, then retry.` and starts no session.

`preflight` does not check trust, so it passes. The failure surfaces at the
first launch. During launch confirmation, the dispatcher renews its run lease;
if another dispatcher takes it, the wave stops with
`aborted_reason == "dispatcher_lease_lost"` and does not attach the session.
Otherwise, the dispatcher finds no session within `launch_confirm_seconds`, releases the unit's claim, settles
the dispatch as `launch_failed`, and stops the wave with
`aborted_reason == "launch_misconfiguration"` (`LaunchMisconfigurationError`
inside `dispatch_unit`). Nothing is dispatched. The launcher's own words reach
you: `DispatchReport.launch_stderr` holds a one-line excerpt of its stderr (at
most 300 characters) and `DispatchReport.launch_rc` its exit code; the same two
values are `launch_stderr` / `launch_rc` on the raised error. Neither carries
unit content. On that abort, read `launch_stderr` and check the launch
directory's trust first.

Remedy: run `claude` once in the launch directory, accept the trust prompt,
then call `dispatch_wave` again.

Trust is per exact directory. A subdirectory of a trusted directory is not
trusted, and `claude --bg` launched from it fails with "Workspace not trusted"
(live probe, claude CLI 2.1.284, 2026-09-29). Launch from the exact directory
that was trusted.

[Dispatch settings](references/dispatch-settings.md). Should read when changing max_agents (default 4), batch_size (default 25), terminal_exit_grace_seconds, stall_timeout_seconds or systemic_failure_halt_threshold, or when a run halts with `repeated_failure` (the repeated-failure breaker, env_mismatch, SYSTEMIC_FAILURE_CODES).

[Selecting a worker agent](references/worker-agent-selection.md). Must read when passing extra_launch_args: an agent flag combined with --setting-sources project is dropped while the launcher still exits 0.

[Reading the report](references/dispatch-report.md). Must read when interpreting a returned DispatchReport: accepted vs settled, the settled vocabulary, halted, aborted_reason, launch_stderr/launch_rc, leaked_sessions.

## How to think about quota -- and what not to build

The ORCHESTRATING session (the one running this skill, not a worker) can
consult `/usage` interactively or use llm-kit's live Claude usage reader at a
batch boundary, alongside the status digest `dispatch_wave` already returns.
The reader uses desktop account usage supplied by the host when available;
otherwise it reads the calling process's Claude login. It reports account-wide
usage, not per-model usage.

**This is an optimization, not the contract.** The guaranteed-correct path is
reactive: when a worker failure classifies as a rate-limit or auth halt
(`classify_settled_failure`, folded into `dispatch_wave`'s own halt handling),
the run halts, in-flight work settles as described above (a valid-fenced
submission still lands, a stale one does not), and the run parks durably as
"resume when replenished." Do not build a pre-emptive quota gate that tries to
predict exhaustion and stop dispatch early instead of relying on this halt
path -- the usage reading above is for a human operator deciding whether to
kick off a large wave right now, not a signal this skill's procedure needs to
branch on programmatically. If you find yourself writing code that reads
quota to decide whether to call `dispatch_wave` at all, stop: call it, and let
the halt path do its job.

## Never ingest unit content into the supervising session

Nothing in this procedure ever needs to read a unit's prompt, a worker's
answer text, or a validator's full feedback into the orchestrating session's
own context. `DispatchReport`, `TickResult`, and `compute_status`'s digest are
all built to exclude it. If a debugging need ever seems to require reading
unit content from the orchestrating session, that need belongs in a
consumer-side tool reading the store directly and offline -- not in this
skill's live dispatch loop.
