# Model declaration API: `describe` and `run`

Part of [LLM access: the registry, the completion seam and the CLI](llm-access.md);
`llm-kit` in a command stands for the contract path that document gives under
"Invoking the CLI".

### Model declarations: `describe` and `run`

A consumer that names "which model(s) may do this" passes a declaration (a
list of registry ids; a bare string reads as one id) to one of two calls.
Both need bootstrap >= 0.129.0, whose `bootstrap_lib.model_declaration`
validates the list's shape (non-empty, no duplicates):

```python
from llm_kit.dispatch.declaration import NoUsableRoutingTarget, RunRequest, describe, run

ranking = describe(["fable", "sol", "opus"], caller="session", self_ref="opus")
print(ranking.render())          # the menu, with Ranking.rule at the end
ranking.default.id               # first usable entry of the pace-ordered list

result = run(["sol", "opus"], RunRequest(system="...", prompt="..."), max_attempts=2)
result.status                    # "completed" | "failed" | "attempt-limit"
```

`describe(names, *, project_root=None, caller, self_ref=None,
requirements=None, capabilities=None, backend_factory=None, exclude=(),
reachability_cache=None, entries=None, dispatchable=())` returns a `Ranking`:
`rendered_entries` (`EntryState` records in pace order), `dispositions`
(every declared id, in memory only), `rule` (the choice and re-selection
text), `default`, `render()`, and `to_json()` (the last two name rendered entries only). `requirements` is matched
against `capabilities` (default: the shipped advertisement) by the resolved
backend's name; `backend_factory` resolves an id (default: the merged
registry, then `create_backend`); `reachability_cache` is read first and
receives every probe, so a caller-scoped dict probes each entry once. When
nothing usable remains it raises `NoUsableRoutingTarget`, whose
`dispositions` itemise every declared id; skipping is otherwise silent.
`dispatchable=("transport",)` keeps transport entries routable for a session
caller that runs them itself. A caller that dispatches transport entries only
passes `backend_factory=create_transport_backend`
(`llm_kit.dispatch.factory.create_transport_backend`), which makes a harness entry unroutable
there. `llm_kit.registry.models.default_declaration()` returns the default declaration, and
`is_model_alias(name)` tells a deprecated alias or raw slug apart from an entry id.

`run(names, request, *, project_root=None, requirements=None, exclude=(),
max_attempts=1, on_attempt=None, ...)` is for callers with no loop of their
own. It dispatches the default entry. A quota or credit halt records that
entry out of quota for the session (when it declares `conserve_usage`), and
any classified halt or launch failure excludes it before `describe` runs
again. A task error stays a failed attempt. `max_attempts` counts executions:
reaching it returns `"attempt-limit"` and never raises the floor. When
`request.workspace` names a git work tree, it is reset to its launch state
before another entry runs. A workspace that cannot be reset ends the run
instead of stacking a second model's work on the first one's partial edits.
`on_attempt` receives each `Attempt` with its pace reading.

`run(..., observer=...)` (keyword-only) reports what happened as execution
events. `observer` is any object with an `emit` method keyword-compatible with
`bootstrap_lib.execution_event.Emitter.emit` (`llm_kit.dispatch.declaration.ExecutionObserver`
is the protocol); an `Emitter` bound to your run and unit works as is. Bind the
`run_id` and `unit_id` and choose `source.plugin` on the `Emitter`, because the
stream records your run, not this library's. Per attempt `run` emits
`dispatch-selected` (payload `entry`, `pace`), `call-started` immediately before
the call, `usage` when the response reported a count, and `result` (`status`
`completed`, `failed` or `halted`, plus `halt` or `reason`). `attempt_id` is the
attempt number as a string. Once per call it emits `terminal` with the
`RunResult.status`, or `unroutable` just before raising `NoUsableRoutingTarget`.
Usage passes through `bootstrap_lib.execution_event.usage_payload`, so an unreported count is `null` rather
than `0`: codex reports a total only, and an all-zero response emits no `usage`
event. An exception raised by the observer propagates unchanged. Passing an
observer needs bootstrap >= 0.135.0; when `bootstrap_lib.execution_event` is
absent or older, `run` raises `DeclarationSupportError` before any dispatch.
Without an observer nothing is imported and nothing changes.

`check_registry_entry(id, merged)` reports a core id (`fable`, `opus`, `sonnet`, `haiku`) whose merged
entry is not a Claude harness.
