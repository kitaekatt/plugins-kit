# Usage, describe and record-halt

Part of [LLM access: the registry, the completion seam and the CLI](llm-access.md);
`llm-kit` in a command stands for the contract path that document gives under
"Invoking the CLI".

### `models usage` -- is an opted-in model being spent too fast?

A third axis over the two in [Reachability checks](llm-access-reachability.md): an endpoint can be configured and reachable
and still be one you should leave alone this week. An entry opts in with
`conserve_usage`, and its quota state then has one of two effects: an endpoint
whose pool is **spent** is disabled and leaves selection, while one that is
merely **being spent faster than the clock** is de-prioritized -- still usable,
but it loses to an equally-suitable endpoint that is not behind pace.

```yaml
# ~/.claude/config/llm-scripting-kit.yaml -- the fleet layer (it keeps its
# historical file name), so this reaches every machine that clones your profile.
endpoints:
  fable:
    conserve_usage: {pool: model_scoped, display_name: Fable}  # its own weekly bucket
  opus:
    conserve_usage: {pool: seven_day}                          # all-model weekly
  sol:
    conserve_usage: true                                       # codex's principal window
```

Each entry names its OWN pool, because they are different quotas: a per-model
weekly bucket for one model, the all-model weekly window for another. Nothing
is opted in by default.

```bash
llm-kit models usage            # this session's pinned verdicts
llm-kit models usage --no-pin   # evaluate now, without reading or writing the pin
```

Four statuses: `available`, `under-quota` (de-prioritized), `out-of-quota`
(disabled), and `no-data`. **`no-data` never withholds or de-prioritizes a
model** -- a missing snapshot, an absent pool, or a window that has already
reset all leave the endpoint fully usable, the same way `probe` reports
`unknown` rather than claiming an endpoint is down.

### `models describe` -- a model declaration on this machine

`models describe` applies all three axes to a model declaration, the ordered list of
registry ids you would let do a unit of work:

```bash
llm-kit models describe fable astra sol opus sonnet --self opus
```

```
Declared models, ranked by usage headroom: dispatch to [default].
  fable   claude/agent   under quota  38% left, 50% of window   pace 76%   [default]  shares seven_day with opus
  astra   codex          out of quota until 2026-09-19 15:34 UTC
  sol     codex          out of quota until 2026-09-19 15:34 UTC
  opus    claude/agent   under quota  38% left, 50% of window   pace 76%   [author]  shares seven_day with fable
  sonnet  claude/agent   n/a (unpaced)
Rule: dispatch to the [default] entry; take another only for a named exception, then take the first remaining eligible entry in ranked order: independence (the default is the author of the work under review), row constraint (quote the clause and triggering fact), or default dispatch failed (Re-select). Announce reasons as default, independence, row constraint: <clause>, or <prior entry> failed: <kind>.
```

**Pace** is `remaining / window_remaining`: 100% is exactly on pace, above is
ahead, below is behind. Usable reset entries come first in declaration order.
Unpaced local entries keep their positions. Paced entries fill the other
positions by highest pace, with an about-to-reset entry ahead of every ordinary
pace; unpaced subscription, metered, and unknown-cost entries fill what remains
in declaration order. Front-door groups move as one block. This ranking applies
to session and process callers. The first usable entry is `[default]`. The
status and `[default]` come from this session's pinned verdict; only the pace
number is read fresh.

What is shown and what is not:

- **Shown:** usable entries, out-of-quota entries with their reset time, and
  unreachable entries -- all real on this machine.
- **Hidden, silently:** an id that resolves to nothing, one this caller cannot
  route, one that fails `--requirements`, and one you `--exclude`. No notice or
  warning is printed for them.
- **The floor:** when no usable entry is left, `describe` exits `1` with a JSON
  error on stderr that lists EVERY declared id and what happened to it, in
  declared order. That is where a typo shows up.

### `models record-halt` -- write an observed quota halt back

```bash
llm-kit models record-halt ENTRY [--kind quota|credit] [--resets-at EPOCH] [--project-root DIR]
```

A session caller drives the harness itself, so the completion seam never sees
its quota or credit halt, and the pinned AVAILABLE verdict would keep the spent
entry `[default]` for the rest of the session. `models record-halt` records the halt:
for an entry that declares `conserve_usage`, it pins the entry OUT-OF-QUOTA
under the current session key, and every later `describe` in the session shows
it out of quota until its reset. The halt spends the whole quota pool: every
other entry that declares `conserve_usage` on the same harness account and
pool (the entries `describe` labels "shares <pool> with") is pinned
OUT-OF-QUOTA with it, so a sibling is not dispatched into the same spent pool. The reset is `--resets-at` when given, else
the reset the pool reading reports (codex's "try again at" clause), else a
five-hour latch. The session Re-select rule tells the agent to run it before
re-selecting.

It prints one JSON object: `entry`, `kind`, `recorded`, and either `budget`
(the written verdict) or `reason`. Exit `0` also covers the two cases that
record nothing: an entry without `conserve_usage` (no verdict to move) and no
session key (nothing is pinned). An unknown entry id exits `2`.

`--caller session` (the default) is for an agent that drives the harness
itself: a Claude id runs on the Agent tool, codex and opencode ids run through
their CLI, and a transport entry (no agent loop) is not routable -- unless the
caller passes `--dispatchable transport`, which says it runs transports through
a runner of its own (the code-review lane runner does), so they stay in the
menu. `--caller process` is for a program that dispatches through the completion
seam, where every resolvable entry routes. The printed rule text differs to
match: the session rule is choose-and-announce plus "re-select on any
unexplained dispatch failure"; the process rule is "take the default; move on
only on a classified halt". `--self` marks the author's entry `[author]` and
adds the independence preference. `--json` emits the rendered entries, the
default, and the rule -- never a hidden id.

The numbers come only from files the harnesses already write: claude-ui-kit's
statusline snapshot for claude, the newest `~/.codex/sessions` rollout for
codex. Nothing here reads a credential or calls a usage API, so what a CLI does
not expose shows up as `no-data` rather than being fetched with a token.

A verdict is computed once per session and reused, so a model that was
available when your session started does not become unavailable partway
through. An `under-quota` or `out-of-quota` verdict is recomputed once its
window resets, which can only give capacity back.

`seats` applies the same check: an out-of-quota seat is reported under
`out_of_quota` rather than in `seats`, so "no seat above me" stays
distinguishable from "the seat above me is spent"; an under-quota seat stays in
`seats` and sorts after an equally-suitable peer that is not behind pace.
