# task-kit working sessions: implementation plan

Status as of 2026-10-21: units U0-U6 landed (commits under "Implementation units"); U-noindex landed as 38a1e497;
U7 release prep landed as d6bb301a (version 0.13.0, Windows registration refusal, README, register entry); publication
is pending. The user ruled on Q1 and Q2; the rulings are folded into the decisions. Governing
principles for state shared across machines: docs/reference/distributed-truth.md.
Target release:
task-kit 0.13.0 (dev and master both carry task-kit 0.12.0 on 2026-10-21). Publishing task-kit is
pre-approved for this work: `uv run python scripts/publish.py --only task-kit`.

## Goal

Anyone looking at a task -- through the task CLI or the task-kit dashboard, on any of the user's
machines -- can see that a Claude Code harness session is registered as working it, and the machine
that ran the session can tell whether that session's process is still running.

Must read when changing registration lifetime, identity or storage: [Binding rulings](working-sessions/rulings.md).

[Premises and cross-check](working-sessions/premises-and-cross-check.md). Search when checking what a decision was measured or reviewed against.

Must read when acting on any numbered decision: [Decisions](working-sessions/decisions.md).

Must read when reading or writing .sessions files or their publication: [Format, lifecycle and publication](working-sessions/format-lifecycle-publication.md).

Should read when changing a verb, hook or skill contract this plan touched: [Contracts](working-sessions/contracts.md).

Should read when tracing a unit, its tests or the release steps: [Units, tests and release](working-sessions/units-tests-release.md).

## Future direction (not built)

When a task-kit service runs on every machine, a reader can ask the owning machine to verify a
record by `(session_id, process stamp)` and show `confirmed running` or `confirmed not running`
instead of `unverified`; the owning service could also release on request, which would let a
dashboard on one machine clear another machine's stale registration. The record carries every
field such a query needs, the host id is the natural address key (env.json's `machines` registry
holds each machine's tailscale name), and the two state names are reserved above.

## Questions (resolved)

- **Q1 (R2-4). RESOLVED.** Another machine's registration never blocks this machine's dashboard.
  Only this machine's verified-running record holds a task. User (verbatim): "We never prevent an
  action because of an unverifiable state". Unverified markers are dismissable (decision 16).
- **Q2 (R2-2). RESOLVED.** A not-running record is neither taken over by `/task work` nor released
  by Re-check; the new registration coexists, the old one is reported, and only an explicit release
  (`task sessions release <ref> --all-local`) or a dismissal ends it (decisions 5, 11, 16).
