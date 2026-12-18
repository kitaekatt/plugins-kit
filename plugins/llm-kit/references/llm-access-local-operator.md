# Local operator verbs: `local swapper` and `local acceptance`

Part of [LLM access: the registry, the completion seam and the CLI](llm-access.md);
`llm-kit` in a command stands for the contract path that document gives under
"Invoking the CLI".

### `local swapper` -- operator lifecycle over a llama-swap swapper (operator-only)

`llm-kit local swapper` manages a running llama-swap model swapper; it is
an operator tool, not something a client script calls to get a completion.
`--help` on each subcommand is the detailed reference:

```bash
llm-kit local swapper running --endpoint local
llm-kit local swapper terminate qwen38 --endpoint local [--grace-seconds 10]
llm-kit local swapper unload --endpoint local --all --accept-no-drain
llm-kit local swapper strays
llm-kit local swapper terminate-listener --port PORT --accept-replace
```

`running`, `terminate` and `unload` take exactly one of `--endpoint NAME` or
`--url URL`; `strays` scans the local process table and takes no target.
Every verb except `guard-launch` takes `--format json|text` (default
`json`); `guard-launch`'s only argument is `--caller-pid`. Shared exit codes: `0` success (or, for
`strays`, none found); `1` an operation failure, a safety refusal, a missing
resident model, or strays found; `2` a usage/configuration error, including a
non-loopback `terminate`/`unload` target; `3` reserved for the launch guard's
explicit refusal (see below); `5` the local process inspection could not run
to a verdict (for example, `psutil` is unavailable) -- never reported as
"not found" or "down".

`terminate` and `unload` act only on verified local processes -- a loopback
target, an exact same-user `llama-swap` listener, a direct child on the
model's port, with its identity re-checked immediately before the signal is
sent. `unload` stops **every** resident model with **no drain** of in-flight
requests, so it is never a client action: the CLI requires both `--all` and
`--accept-no-drain` to run it even once. `strays` reports recognized model
servers with no swapper ancestor and does not kill them.

`terminate-listener` is the explicit replacement operation a host launcher script
uses to free a model server's port; it is not a llama-swap child action and not automatic reaping. Its
`--accept-replace` flag is mandatory (a missing flag is a usage error, exit
`2`). A free port is a successful no-op. Otherwise exactly one same-user
recognized server (`ninfer-serve`, `llama-server`, or `mlx_lm.server`, not
running under llama-swap) must hold the port, and every same-user process must
be readable, or it refuses before signalling. Processes whose owner is known to
differ from the caller are skipped without inspecting their sockets. The server
gets SIGTERM, and SIGKILL only if the same PID and create time outlive
`--grace-seconds` (default 20). The port must then be free by both an independent bind check and a scan of
same-user listener sockets on any address or family (a bind check alone can
pass beside a listener bound to one specific address or only to IPv6); a port
that is still occupied is refused, and a replacement listener is never
signalled. An unreadable scan is never treated as free. On macOS, a process record whose owner
cannot be read (access denied) could be the caller's, so it can make the verb
refuse as indeterminate (exit `5`). The JSON result carries `protocol`, `port`,
`action` (`none` or `terminated`), `pid`, `create_time`, `signal` and
`escalated`. Private service wrappers own automatic pre-start reaping; this
library owns only explicit operator replacement.

`guard-launch` is the facade a host launcher script calls right before it execs a
local model server, so a manual launch cannot silently bypass an active
same-user swapper. The plugin ships no such launcher. The contract a launcher
relies on: the verb is quiet on success and exits `3` only for an explicit
refusal, so a launcher blocks the launch on exit `3` alone and fails **open** on
every other outcome -- including exit `1` from an uncaught error, or the guard
being unable to run at all -- by warning and proceeding. A broken guard must
never be able to stop llama-swap's own children from starting. Any opt-out for a
manual launch beside an active swapper on purpose belongs to the launcher.

### `local acceptance` -- host-neutral acceptance runs

`llm-kit local acceptance` proves a running deployment through its HTTP
surface only, so it works against a local or remote host:

```bash
llm-kit local acceptance swapper --url URL --rounds N [--format text|json]
llm-kit local acceptance frontdoor --url URL --registry PATH \
  --spill-group GROUP --queue-group GROUP [--quick] [--paid] \
  [--expect-tier1-cap N] [--format text|json]
```

Exit `0`: every assertion passed. `1`: an assertion failed, including a target
that did not answer. `2`: a usage or configuration error (bad arguments, an
unreadable registry, an unknown group, a queue group with an uncapped tier).

`swapper` asserts, per round of 1-6 varying concurrent requests, exact
arithmetic answers and that `/running` shows only the round's model. It then
runs a constructed never-evict overlap: a long request on one model, a demand
for the other model while it runs, and a failure if the second model becomes
resident before the first request finishes. A run whose overlap could not be
constructed fails instead of passing vacuously. `--settle-seconds` and
`--poll-seconds` tune the sampling.

`frontdoor` reads each group's deployments from `GET /health/backends` and each
tier's order, cap and billing from the `--registry` you name; the two must
agree. Legs: fill (every unpaid tier before the first paid tier serves exactly
its cap, in order), queue-fill, paid spill, and queue-overfull (one request
past the queue group's total cap must return 200, never 429/503, and one
capped deployment must serve past its cap). Each request states two operands
and asks for their product after a counting task, so the exact-answer check
tests arithmetic. The serving deployment comes from the `x-frontdoor-deployment`
header. `--quick` runs the fill legs only. `--expect-tier1-cap N` replaces the
expected first-tier count for the spill group; a wrong value must exit `1`.

A tier is paid unless the registry declares `billing.mode: unmetered` for it.
Without `--paid`, the spill-group fill burst never exceeds the capped capacity
of unpaid tiers that precede the first paid tier, and the paid spill leg is
reported as skipped; under `--quick` it and the queue-overfull leg are not run at all. The queue-overfull leg sends one request past the queue
group's total cap; it queues on that group's capped tiers rather than
spilling. A leg is refused, sending nothing, when a tier it needs is not
`reachable` in `/health/backends`, and both queue legs are refused when a
queue-group tier is paid. Without `--paid` the run plans no request onto a paid tier
and fails if a paid tier answered, but concurrent front-door traffic from other
callers can still spill a burst request onto an uncapped paid tier, so run it
when the front door is otherwise idle.
