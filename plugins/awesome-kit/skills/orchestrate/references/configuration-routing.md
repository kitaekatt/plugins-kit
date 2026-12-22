# Configuring orchestration routing

The `routing[]` section of [configuration.md](configuration.md).

## `routing[]`

Each row has `shape`, `models`, and optional `gate` and `guards` fields:

```yaml
routing:
- shape: [cross-check]
  models: [sol]
- shape: [novel, load-bearing]
  models: [opus, sol]
  gate: write the justification before dispatch
  guards:
  - Keep the high-cost route for work that meets its bar.
- shape: [fan-out]
  models: [{id: luna, effort: medium}, {id: sonnet, effort: medium}]
- shape: []
  models: [sonnet]
```

Rows are evaluated in declaration order. The first matching shape wins. The empty shape is the
default row.

A row's `models` is a model declaration: a list of model ids in preference order, in the one
format every plugin in this marketplace uses (bootstrap's plugin-dev skill,
`references/model-declaration.md`). The core ids `fable`, `opus`, `sonnet`, and `haiku` are the
Claude harness's own, driven by the Agent tool. Every other id resolves against the model
entries exposed by `llm-kit`. The harness belongs to the resolved entry, not to the
id: a registry entry named `sol` whose harness is Codex is announced as `codex/sol`. The
former `agent:<id>` prefix is not accepted -- an `agent:<id>` entry is an ordinary unknown
id and resolves to nothing, like any other unrecognized prefix.

An entry may be a bare id or an `{id, effort}` mapping. `effort` is one of `low`, `medium`,
`high`, `xhigh`, `max`, and each rendered model line states it. The effort is delivered at
dispatch: a Claude entry is launched with `subagent_type: awesome-kit:orchestrate-lane-<effort>`
and `model: <id>`, and a Codex entry passes `--effort <effort>` to `dispatch.py`. A bare id
states no effort, so the dispatcher's own default applies. Parsing `{id, effort}` entries needs
bootstrap 0.150.0 or later.

### How a row's menu is rendered

With `llm-kit` importable, each row's menu is that library's `describe` output
for an in-session caller:

- An id that resolves to nothing, or that this policy cannot drive, is left out of the render
  without comment. A registry id is drivable only when its harness has an active
  `backends[]` record that yields an adapter-rendered command, a record `command`, or
  dispatch prose; CLI presence proves the tool exists, not that the policy can drive it.
- A paced entry with a positive measured balance at or below its reserve is labelled
  `below <reserve>% reserve: preferred last`; the displayed balance remains actual quota.
  An empty pool or an observed quota or credit halt is out of quota until its reset time.
  An entry whose harness CLI is not detected stays listed as unreachable.
- Each entry has a registry cost class (`local`, `subscription` or `metered`); usable entry
  lines do not print it, and the `Cost consent` line above the rows states which classes are
  allowed. The renderer applies llm-kit's consent scope `orchestrate`
  (`llm-kit consent show --scope orchestrate`): an entry whose class that policy does not
  allow is listed in llm-kit's `Switched off:` line and is not usable or a default. The global policy
  holds only defaults: scope `orchestrate` overrides it per class in either direction, so
  enabling a class the global policy has off needs only the scoped command
  `llm-kit consent set --scope orchestrate --<class> on`.
  Native Agent-tool (Claude) entries take their class from the
  session environment (llm-kit's billing-diverting rule: a variable such as `ANTHROPIC_API_KEY`,
  or an `ANTHROPIC_BASE_URL` other than `https://api.anthropic.com`, makes them `metered`;
  otherwise `subscription`) and are never probed; codex entries take the codex
  CLI's authentication state. Without llm-kit, or when its describe() fails, the
  render says on that `Cost consent` line that the scope was not applied. An unreadable consent
  file fails closed: the render shows no routing rows and names the file to fix.
- Unpaced local entries keep their slots. Other movable blocks sort with entries outside
  their reserve first, then entries marked `about to reset`, then by highest pace and
  declaration order; unpaced nonlocal entries follow paced entries in declaration order.
  Expanded front-door groups stay together in their declared member order. The first usable
  entry is marked `[default]`, and an entry matching `--self` is marked `[author]`. The
  printed `Rule:` requires dispatch to `[default]` unless a named exception applies.
- The `Rule:`, `Re-select:`, and `Independence:` lines under the rows are printed by
  llm-kit; they say how to choose, announce, and re-select.

Quota verdicts are evaluated once per session and pinned; only an observed quota or credit
halt moves one down.

A row with no usable entry renders the floor instead of a menu: it names every declared id
and why it cannot run here. The row is kept rather than deleted, because deleting it would
send the unit to a row chosen for a different shape. A unit that matches it stops, and the
floor goes to the user.

When `llm-kit` is not importable, each row lists only its core ids, in
declared order, without pace ordering or rule lines, and the rendered policy says so under
**Degraded render**. Setting `ORCHESTRATE_QUOTA_ROUTING=0` turns quota reads off deliberately
and emits no note: no entry shows a pace or an out-of-quota status. Use it when a policy
render must not vary with the machine's live balance.

### Launch corrections and re-selection

Correct a local invocation error and relaunch the SAME entry only with positive evidence that
no worker started and no provider request was sent: a shell quoting error, a wrong flag, or a
path the launcher rejected before dispatch. Keep the same entry, effort, and brief. A non-zero
exit alone is not that evidence. Every other dispatch failure -- a non-zero exit, an Agent-tool
error, a launch that produced no output -- is handled by the `Re-select:` line the rendered
policy prints: choose another usable entry of the same row and announce the prior entry with
its failure kind. A unit that ran to completion and returned a wrong or schema-invalid result
is a task failure, not a re-selection trigger.

Do not add a `command` field to routing. The machine record's existing `command` text is read
through the renderer's command-text provider, so harness-specific command construction has one
replacement seam.
