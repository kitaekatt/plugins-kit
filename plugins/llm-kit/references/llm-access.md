# LLM access: the registry, the completion seam and the CLI

LLM access for scripts and pipelines: key resolution, a shared model registry,
and named OpenAI-compatible endpoints. **OpenRouter is the default endpoint**,
so existing setups keep working unchanged. Every consumer of the library reads
the same credentials and the same model registry, so keys are set up once and
consumed everywhere.

The packages behind it are `llm_kit.registry` (endpoint and model declarations,
credentials, configuration), `llm_kit.completion` (the call contracts),
`llm_kit.adapters` (the transports and harness integrations),
`llm_kit.dispatch` (selection, reachability, pacing, the backend factory) and
`llm_kit.frontdoor` (the OpenAI-compatible fill-first server). The
`llm-kit` command is the host-neutral interface to them.

> One name for the plugin, the importable package (`llm_kit`) and the CLI
> command (`llm-kit`). The user-scoped files (key file, endpoint registry,
> consent) live under `$XDG_CONFIG_HOME/llm-kit/` (see "User files and where
> they live"); the layered `config.yaml` files and the fleet layer file keep
> their historical namespace (for example
> `~/.claude/plugins/data/plugins-kit/llm-scripting-kit/config.yaml`), and
> llm-kit seeds no competing layer of its own. The name *OpenRouter* survives
> where it names the service itself (`OPENROUTER_API_KEY`, the `openrouter`
> endpoint, openrouter.ai).
>
> The transport adapter that serves every non-harness entry is named `openai-compat` (class
> `OpenAICompatBackend`) from `katsoft-llm-kit` 1.17.0; `openrouter` and `OpenRouterBackend` are
> still read as deprecated aliases through 1.19.0.

## Invoking the CLI

The contract is the plugin venv's console script, spelled out in full:

```
~/.claude/plugins/data/plugins-kit/llm-kit/.venv/bin/llm-kit
(Windows: ~/.claude/plugins/data/plugins-kit/llm-kit/.venv/Scripts/llm-kit.exe)
```

The path has no version segment, so it survives plugin upgrades. It needs no
PATH entry and no environment variable, and it resolves the same way from
PowerShell, Git Bash, Codex, and a Claude Code Bash session. The marketplace
segment `plugins-kit` is part of the contract; a marketplace rename changes it
here and nowhere else.

Under `claudx` (or any session that sets `CLAUDE_BOOTSTRAP_DATA_ROOT`), the
production venv holds the installed release, not the working copy. Run the
console script from the redirected data root instead, which a shell expands:

```
"${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"/plugins-kit/llm-kit/.venv/bin/llm-kit
```

The messages the CLI and the bootstrap check print use this form while
`CLAUDE_BOOTSTRAP_DATA_ROOT` is set (`llm_kit.registry.constants.cli_command()`)
and the contract path otherwise. The console script and the launcher
`bin/llm-kit` also re-run themselves under the redirected venv's interpreter
when started under another one, and exit 2 when that venv is missing; they never
fall back to the production venv.

A bare `llm-kit` resolves only where something has put a plugin `bin/`
directory on PATH. Claude Code does that inside its own sessions, using the
version-keyed plugin cache directory, so a bare name works there and fails in
PowerShell, Codex, and other shells. In the examples below, `llm-kit` stands for
the contract path; an agent or script that runs the command uses that path.

The CLI has eleven groups: `account`, `completion`, `models`, `jobs`, `pipeline`,
`frontdoor`, `local`, `consent`, `graph`, `relay` and `runs`. This document covers
`account`, `completion`, `models`, `frontdoor`, `local` and `consent`; `jobs` is in
`jobs.md`, `pipeline` in `pipeline-library.md`, and `graph`, `relay` and `runs` in
`CLAUDE.md` ("`llm_kit.cli`, launchers and bootstrap").

```bash
llm-kit models endpoints
llm-kit models endpoints --verify
llm-kit models probe --endpoint sol
llm-kit models usage
llm-kit models list --endpoint openrouter
llm-kit models describe fable sol opus --self opus
llm-kit models record-halt sol
llm-kit models resolve --models sol,opus
llm-kit models catalog
llm-kit models project show
llm-kit consent show
llm-kit completion repair-json --schema-file "${PWD}/schema.json" < answer.txt
printf 'Review this design' | llm-kit completion complete --models sol,opus
llm-kit completion complete --models openrouter --model qwen \
  --system-file system.txt --prompt-file prompt.txt
```

`--models` takes a model declaration: registry ids, comma-separated or
repeated, in the order you prefer them. `resolve` and `complete` use the first
usable entry of the pace-ordered list (see `describe` below), and `--model`
overrides the model id of whichever entry is chosen. `resolve` and `complete`
take no `--endpoint` flag; name one entry as `--models NAME`.

`--requirements` (on `describe`, `resolve` and `complete`) takes the capability
requirement mapping (see "Capability requirements") as a JSON file path or
inline JSON starting with `{` or `[`; entries that fail it are skipped. It needs
`--models`.

`complete` with more than one `--models` entry, or with `--requirements`, runs
through `declaration.run`: the first usable entry serves, and a classified halt
(auth, credit, rate limit, launch failure) falls back to the next entry. A task
error does not fall back. `--max-attempts N` caps executions (default: one per
declared entry). The envelope is the usual one for the entry that served (or the
last one tried) plus `entry`, `run_status` (`completed`, `failed`,
`attempt-limit`, or `no-usable-entry` when every entry was spent first),
`declaration`, and `attempts` (per execution: `entry`, `number`, `pace`, `halt`,
`error`, `outcome`, `workspace_action`); `floor` is added for
`no-usable-entry`. Each attempt also carries `halt_payload`, and a halted
run carries top-level `halt`: `{"kind": ...}`, plus `retry_after_s` (seconds or
null) for `backpressure`. A single-call `complete` halt adds the same `halt`
object; `error.code` and exit `3` are unchanged, with no separate backpressure
exit code. Exit: `0` served, `1` task error, `3` every try halted. A
single `--models` entry without `--requirements`, and `--request-file`, keep the
one-call behaviour and output unchanged; `--request-file` refuses
`--requirements` and `--max-attempts`.

`complete --max-retries N` sets the OpenAI SDK's automatic retries for that one
call on OpenAI-compatible endpoints (default 2, the SDK default; `0` turns them
off; a negative value is refused). Pass `0` when the caller runs its own backoff,
so one failed request surfaces at once instead of after hidden SDK retries. The
CLI transports (Claude, Codex, OpenCode) ignore it and report it in
`dropped_params`. A `--request-file` request sets it as `options.max_retries`.

Discovery and completion commands emit JSON by default. `complete --format
text` prints only the response text. Exit codes are `0` for success, `1` for a
runtime failure, `2` for invalid input/configuration, `3` for a classified
persistent halt such as authentication, credit, or rate limiting, `4` for a
protocol error (`complete --request-file` could not understand the request,
so nothing ran), and `5` for an indeterminate reachability check (`probe`
attempted a check that could not run to a verdict). The `account` verbs
(`status`, `set-key`, `which`) print human-readable output.

### `completion repair-json` -- model-free structural JSON repair

`llm-kit completion repair-json` applies the completion seam's deterministic structural repair to
one raw model answer without resolving an endpoint, reading the registry, or
making a network call:

```bash
llm-kit completion repair-json --schema-file "${PWD}/schema.json" < answer.txt
```

The schema file must be an absolute path and must pass the library's supported
JSON Schema subset check. Stdin is read as UTF-8 through EOF. Success prints
exactly one protocol-1 JSON object on one line with `status` (`valid`,
`repaired`, `ambiguous`, or `unrecoverable`), `text`, ordered `edits`, and
`reason`. `text` is changed and `edits` is non-empty only for `repaired`.

A missing, unreadable, non-JSON, or unsupported schema, and non-UTF-8 stdin,
exit `2`, print one error line on stderr, and print nothing on stdout. The
command calls `llm_kit.schema.json_repair.repair_json_structure` with its default edit and search bounds.

### `models endpoints --verify` / `models probe` -- configured vs. usable right now

`models endpoints` lists what is CONFIGURED (adapter, base_url, model, name): pure
static data, always instant, never touches the network. It carries no
liveness information on its own -- two locally hosted endpoints can be listed
identically while only one actually answers.

`--verify` (opt-in, default off so plain `models endpoints` never starts paying for
network calls silently) adds a `reachability` object to every endpoint in the
same JSON, checked concurrently so a full-list verify is not the sum of every
individual timeout:

```bash
llm-kit models endpoints --verify --timeout 5
```

```json
{"endpoints": {"local": {"kind": "transport", "base_url": "...",
  "reachability": {"status": "reachable", "checked": "models-endpoint", "detail": "ok"}}}}
```

`models probe --endpoint NAME` is a thin exit-code wrapper over the *same*
reachability check for one endpoint -- for a caller that wants a yes/no answer
before queueing work rather than a listing:

```bash
llm-kit models probe --endpoint local; echo $?
```

Both share one code path (`llm_kit.dispatch.reachability`) and **never issue
a completion, ever** -- verification costs zero LLM tokens:

- **transport** endpoints (the `openai-compat` adapter, including a self-hosted
  OpenAI-compatible server): a `GET {base_url}/models` metadata request. This
  proves the server is up and answering HTTP -- it does **not** prove a
  completion would succeed. A model can be unloaded or a worker wedged behind
  a perfectly healthy `/models` response, which is why a passing verdict is
  `"status": "reachable"`, never `available` or `healthy` -- those would claim
  more than a metadata probe can support.
- **harness** endpoints (`claude-cli`, `codex-cli`, `opencode-cli`): the
  underlying CLI resolves on PATH and answers `--version` within the timeout.
  This establishes the harness is *invocable*, not that a completion would
  succeed -- a real completion would spawn an agent and cost real time (and,
  for a subscription CLI, real quota), so it is never attempted. `codex-cli`
  uses `llm_kit.adapters.codex_command.detect_codex`, the process-cached
  detector the Codex backend and harness adapter also use, with or without
  `bootstrap_lib`; the other two harnesses use the PATH + `--version` check.

#### Three-state status, not a bool

`reachability.status` is one of three strings, never a bare `true`/`false`:

| `status` | Meaning | `endpoints --verify` | `probe` exit code |
|---|---|---|---|
| `reachable` | The check ran and the target answered. | field present, `status: "reachable"` | `0` |
| `unreachable` | The check ran and the target did **not** answer (dead host, missing CLI, nonzero exit, timeout, ...). | field present, `status: "unreachable"` | `1` |
| `unknown` | The check itself could **not** be run to a verdict (an optional dependency was unavailable, or the check machinery raised unexpectedly). | field present, `status: "unknown"` | `5` |

A bare `reachable: bool` cannot distinguish "I checked and it is down" from "I
could not check" -- collapsing the second into `false` is a false negative a
caller cannot see: gating on `reachable is False` would skip a perfectly
usable endpoint whose check merely failed to run. `unknown` exists so that
misreading is structurally impossible -- the same honesty rule that produced
the `reachable`/`available` distinction above, applied one level down.

`probe`'s exit codes, stated fully:

| Exit | Meaning |
|---|---|
| `0` | `status: "reachable"`. |
| `1` | `status: "unreachable"`. |
| `2` | The `--endpoint` NAME does not resolve to any configured endpoint at all -- a configuration error, decided *before* any check is attempted (same code the other verbs use for a bad endpoint name). |
| `5` | `status: "unknown"` -- the check was attempted against a real, configured endpoint, but could not run to completion. **Never conflate this with `1`**: a caller branching on "nonzero means down" must special-case `5` rather than treating it as a failure verdict about the endpoint. |

`--timeout` defaults to 5 seconds (`llm_kit.dispatch.reachability.DEFAULT_VERIFY_TIMEOUT_S`):
short on purpose, because a caller reaching for either of these is asking
precisely because it does not want to block a queued unit of work on a dead
target. A live `/models` endpoint or a present CLI's `--version` answers in
well under a second; 5s is headroom for a slow hop while still failing a
genuinely dead target fast.

### `models usage` -- is an opted-in model being spent too fast?

A third axis over the two above: an endpoint can be configured and reachable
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

## What it does

- **Named OpenAI-compatible endpoints.** `config.yaml` has an `endpoints:` map;
  each endpoint carries its own `base_url`, `key_env`, model registry, and an
  `account_check` mode. `default_endpoint` (default: `openrouter`) is the
  default model declaration, used when a caller names no model; it may be a
  list of entry ids, and a caller that takes one endpoint reads the first. Point a script at OpenRouter, a local vLLM or any
  OpenAI-compatible server without touching the code.
- **Key setup that validates before writing.** `llm-kit account set-key`
  checks the key before anything lands on disk, so a typo is rejected instead
  of stored. For an OpenRouter endpoint it uses `GET /auth/key` and
  distinguishes HTTP 401 (key revoked/rotated -- get a new one) from HTTP 402
  (key is fine, account out of credit -- do not rotate); other endpoints use a
  generic `GET /models` probe or skip validation (`account_check: none`).
- **Resolution with source attribution.** A key resolves in order:
  `<endpoint key_env>` env var > project `.env`
  (`<project>/.llm-kit/.env`, then the namespaced
  `<project>/.local-data/plugins-kit/llm-scripting-kit/.env`) > user `.env`
  (`$LLM_KIT_ENV_FILE`, else `$XDG_CONFIG_HOME/llm-kit/.env`, else the legacy
  `~/.claude/plugins/data/plugins-kit/llm-scripting-kit/.env` when the neutral
  file does not exist) > the endpoint's
  configured `key_file` (a bare-value credential file whose whole, stripped
  content is the key; source `key_file`). Keys for multiple
  endpoints coexist in the same `.env`. `llm-kit account which` tells you which
  source won. The marketplace-less project path
  (`<project>/.local-data/llm-scripting-kit/.env`) predates the alignment with
  the project `config.yaml` layer, which has always been namespaced
  `<marketplace>/<plugin>`. It is still read, at lower precedence (but above
  `key_file`), and a key
  resolved from it is flagged (`KeyLookupResult.legacy_location`, plus a
  one-time stderr notice) rather than silently accepted.
- **Shared model registry.** A model declaration names registry ENTRIES. The
  OpenRouter models ship as transport entries `or-qwen`, `or-gpt-mini` and
  `or-gemini-lite`. Under an endpoint, a `models:` alias map (plus `default` /
  `defaultCheap` selectors) is a per-entry override: it picks the model inside
  that entry, and is not itself an id a declaration names. The top-level
  aliases (`qwen`, `gpt-mini`, `gemini-lite`) are deprecated in favour of the
  `or-` entries and keep resolving until they are removed. One project
  override changes the model for every consumer at once.

## API

All calls take an optional `endpoint=` -- `None` means the default endpoint, so
every existing endpoint-less call behaves exactly as before:

```python
from llm_kit.adapters.client import make_openai_client
from llm_kit.registry.api_key import get_api_key
from llm_kit.registry.models import resolve_model

resolve_model("qwen")                         # default endpoint (openrouter)
resolve_model(cheap=True, endpoint="local")   # a named endpoint's defaultCheap
client = make_openai_client(endpoint="local") # OpenAI client for that endpoint
get_api_key(endpoint="local")                 # resolve that endpoint's key_env
```

Adding an endpoint (user-level `config.yaml`; a project-tree `config.yaml` layer
cannot set an endpoint's `base_url`, `key_env`, `key_file`, `billing`,
`frontdoor` or `endpoint`, and the loader drops them with a stderr note, from
katsoft-llm-kit 1.37.0):

```yaml
endpoints:
  local:
    base_url: http://localhost:8000/v1
    key_env: MY_VLLM_KEY
    account_check: none          # or models-probe to GET /models
    default: llama
    models:
      llama: {slug: meta-llama/Llama-3.1-8B-Instruct}
```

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

## Completion seam

The completion contracts (`llm_kit.completion`) and the transports
(`llm_kit.adapters`) put four transports behind one `complete()` so
a pipeline can switch between a paid HTTP endpoint and local CLIs --
`claude -p`, `codex exec`, or `opencode run` -- purely by configuration:

```python
from llm_kit.adapters.backends import ClaudeCliBackend, OpenAICompatBackend
from llm_kit.adapters.codex_backend import CodexCliBackend
from llm_kit.adapters.opencode_backend import OpencodeCliBackend
from llm_kit.completion.types import BackendOptions

backend = ClaudeCliBackend()                       # or OpenAICompatBackend(endpoint="local")
resp = backend.complete("system prompt", "user prompt", model="claude-opus-4-8")
print(resp.text, resp.input_tokens, resp.output_tokens)
```

`BackendOptions` carries per-call knobs (`max_tokens`, where `None` means
unset and the output-cap rule in `completion-seam-contract.md` applies; `temperature`,
`timeout_s`, `effort`, `allowed_tools`, `user_cache_prefix`, ...); transports
ignore the ones they do not understand. An unset `temperature` is omitted from
OpenAI-compatible requests so the server/model can choose its mode-aware
default; an explicit value is sent. The CLI backends use a shared,
battle-tested runner (UTF-8 pipes, daemon stdout/stderr drains, and a bounded
per-call timeout raising `AgentTimeoutError`). `OpencodeCliBackend` returns
default-format stdout, reports zero usage because that format supplies no
usage envelope, and injects a workspace-confining policy around required `--auto`
permissions because `--dir` alone does not confine writes. Persistent failures classify
into one halt taxonomy (`classify_halt_text`, `HaltError`, `HALT_*`) so an
orchestrator can halt-and-resume identically regardless of provider. The seam
types and the runner are stdlib-only; only `OpenAICompatBackend` reaches for the
`openai` SDK, and only lazily.

#### Backpressure halts

`HALT_BACKPRESSURE` (`"backpressure"`) marks transient endpoint overload that
clears by itself: retry after a wait. `classify_backpressure(exc)`,
`halt_payload(kind, exc)` and `retry_after_s` are specified, with the 503/429
rules, in [CLAUDE.md](../CLAUDE.md) ("Backpressure is a halt that clears itself").

#### Reasoning effort on transport entries

`OpenAICompatBackend` sends `BackendOptions.effort` (and the registry's
`reasoning_effort` default, which the factory, the `complete` verb and
`declaration.run` fill into it) only to a transport entry that resolves an
effort style. The style says where this server takes the effort:

| `effort_style` | What goes on the wire |
|---|---|
| `top-level` | `reasoning_effort: <effort>` |
| `ninfer` | top-level, with `high` sent as `xhigh` |
| `chat_template_kwargs` | `chat_template_kwargs: {reasoning_effort: <effort>}` |
| `unsupported` | nothing |

A direct call resolves the style from, in order: the entry's own
`effort_style`; `top-level` for a `frontdoor: true` entry; a
`routing.effort_style` the entry declares; otherwise none, and the effort is
not sent. An invalid value resolves to none and is noted; it never guesses a
wire format. An effort the caller already put in `extras` (top-level
`reasoning_effort`, or `chat_template_kwargs.reasoning_effort`) wins and is
sent verbatim; when both are present the top-level one wins and the nested
duplicate is removed. `extras: {reasoning_effort: null}` is the per-call
opt-out: no effort is sent.

`llm-kit models resolve` reports `effort` (the value a call would send,
null when the entry cannot deliver it), `declared_effort` and
`effort_delivery`; `endpoints` reports `reasoning_effort` and
`effort_delivery` for each transport entry. Registry loading rejects a
transport entry whose declared `reasoning_effort` has no style that can deliver
it. The openai-compat capability record
keeps `effort` in `dropped_params` (the truth for an unknown endpoint) and
names it under `conditional_params`; `BackendSelection.capabilities` and
`OpenAICompatBackend.endpoint_capabilities()` are the record specialized to one
endpoint.

The `claude-cli` backend needs the `claude` executable on PATH, and the
`opencode-cli` backend needs `opencode` on PATH. The former is already
provisioned via the `bootstrap` dependency (which declares `claude` as a tool);
OpenCode is a caller-provided CLI.
`LLM_KIT_CLAUDE_EXECUTABLE` and `LLM_KIT_CODEX_EXECUTABLE` name a different `claude` or
`codex` build (documented in the library's
[CLI executables guide](https://github.com/kitaekatt/katsoft-libs/blob/dev/packages/katsoft-llm-kit/README.md#cli-executables)).

### Capability requirements

`llm_kit.completion.requirements.match_capabilities(capabilities, requirements)`
answers whether one adapter's advertised `Capabilities` (or its serialized
`to_json()` mapping) satisfies a requirement. It is the matching language for
the advertisement above, so a caller selecting among endpoints does not
maintain its own capability vocabulary.

`requirements` is `None` or `{}` to match anything, a list as shorthand for
`{"params": [...]}`, or a mapping using named convenience keys: `params`
(aliases `required_params`, `honors` -- a list of required param names, or a
mapping for nested per-param requirements, where `False` means "must be
absent"), `execution_controls` (alias `controls` -- required control ids),
`dropped_params` (required dropped-param names), `structured_output` (alias
`structured` -- a mode string, a result string, or a mapping), and
`system_prompt` (alias `system_prompt_mode` -- a mode string or a mapping).
Any other key is read as a dotted path over `Capabilities.to_json()` (e.g.
`"adapter"`, `"structured_output.mode"`), so the function carries no
capability table of its own -- it only knows how to walk the advertisement's
JSON shape.

`guarantees` (alias `denies`) names OUTCOMES the run must not have:
`filesystem-write`, `shell-exec`, `subagent-spawn`. An adapter matches when it
lacks the capability outright (a transport entry has no tools) or advertises a
control that denies or confines the subject.

#### Text-only mode

A harness entry can run with no file-writing, shell or subagent tool. Ask for
it with the requirement, not a flag: `describe()` and `declaration.run()` with
`{"guarantees": ["filesystem-write", "shell-exec", "subagent-spawn"]}` (or any
subset) admit `claude-cli` and `codex-cli` through their `text-only-mode`
controls, and `run()` dispatches them in that mode. On codex, a caller that
requires no guarantee gets the unchanged argv. On claude, a call with no tool
grant (`allowed_tools` None or empty) already carries the text-only argv, from
katsoft-llm-kit 1.37.0; earlier releases gave it every tool under
`--permission-mode bypassPermissions`. Grant tools with `allowed_tools`, or
pass `ALL_TOOLS` (`"*"`) for the agent-worker argv.

| Adapter | Text-only argv | Guarantee declared |
| --- | --- | --- |
| `claude-cli` | `--tools "" --strict-mcp-config --mcp-config {"mcpServers":{}} --disable-slash-commands --setting-sources "" --permission-mode dontAsk`, the same argv as a call with no tool grant; the `ALL_TOOLS` agent-worker argv is `--permission-mode bypassPermissions --allowedTools ""` | all three |
| `codex-cli` | `exec --ignore-user-config -s read-only`, no network flag, `-c` pairs that turn off the shell, unified exec, multi-agent, apps, plugins, image, browser, computer-use, code-mode host, web search and MCP servers, and `-c model_catalog_json='<file>'` | all three |

Codex needs the catalog file because the MODEL CATALOG, not the config, gives a
model code mode (`exec`, `wait`), the multi-agent `collaboration.*` tools
(`spawn_agent` among them), `apply_patch`, `tool_search` and the node REPL. In
text-only mode the backend reads `codex debug models` (one extra runner call),
copies the requested model's entry with those settings removed, and passes that
one entry. A model the catalog does not list, or a catalog read that fails,
stops the call. `--ignore-user-config` is needed because `-c mcp_servers={}`
merges with, and does not remove, the user's MCP servers; it also drops the
user's provider and plugin settings for that call.

Both rows were checked live (2026-10-07). Claude Code 2.1.293: the model
reported no callable tool. codex-cli 0.160.0 with gpt-6.1-sol: the model listed
only `functions.request_user_input`, which asks the user a question, belongs to
no guarantee subject, and is refused in `exec` mode. Both modes were re-checked
live on 2026-10-13 with Claude Code 2.1.296 and codex-cli 0.162.0, with the same
results. In text-only mode claude
refuses a non-empty `allowed_tools`, and codex refuses `extras.sandbox` other
than `read-only`, `extras.network: true`, and an empty model id, before anything
runs.

**Every admitted control is armed.** `run()` passes the selected backend and
options through `llm_kit.completion.requirements.arm_call(backend, options,
requirements, capabilities=None)`, which returns an `ArmedCall(backend,
options, controls)`. It switches claude-cli and codex-cli to text-only mode,
adds the subject's `DENY_TOOL_NAMES` to `disallowed_tools` for an adapter that
denies through a deny list (opencode-cli), and raises `ValueError` before the
call when a required subject has no control it can arm. After the call, `run()`
raises `RuntimeError` when the response's `execution_controls_applied` lacks an
armed control. A caller that dispatches a `describe()` result itself calls
`arm_call` the same way; `arm_requirements(backend, requirements)` is its
text-only half.

### Output contracts

A caller that needs a structured answer declares an
`llm_kit.completion.contract.OutputContract(id, policy, schema)` on
`BackendOptions.output_contract` instead of sending a per-transport schema key.
The policy is `native-required` (the schema must reach the target through a
first-class schema channel), `validated-result` (any advertised channel, answer
checked), or `text-only` (an explicit declaration that the answer is text). The
schema is a stdlib JSON Schema subset; a keyword outside it (`pattern`,
`oneOf`, `format`, ...) is refused when the contract is built.

- `codex-cli` delivers the schema natively (`--output-schema`) and lists all
  three policies, but accepts only OpenAI strict-mode schemas
  (`additionalProperties` false and every property in `required`, at every
  object level); anything else is refused before it spawns.
- `claude-cli` delivers the schema natively (`--json-schema`), reads the
  answer from the envelope's `structured_output` field, and lists all three
  policies. It accepts any schema in the stdlib subset.
- `openai-compat` and `opencode-cli` append an exact schema instruction to the
  system text, list `validated-result` and `text-only`, and never
  `native-required`. `openai-compat` sends no `response_format`.
- `contract_requirements(contract)` gives the selection requirement, and
  `declaration.run` applies it before choosing a model, so an entry that cannot
  satisfy the policy is skipped.
- A `completed` call means the answer satisfies the contract:
  `response.structured` is the validated object. A structural failure raises
  `OutputContractViolation`, whose `response` holds the raw text, usage and
  report; `evaluate_output(contract, text)` runs the same check standalone. The
  `complete` verb reports a violation as a failed envelope with the same
  response.
- Before a schema contract judges an answer that is not JSON, `finalize_contract`
  repairs its structure once (`llm_kit.schema.json_repair`), only when exactly one
  repaired document fits; `response.text` stays raw and the report carries
  `repaired`, `repair_edits` and `repair_note`. The rules are in
  [completion-seam-contract.md](completion-seam-contract.md)
  ("Structural JSON repair").
- Sending `extras.output_schema` or `extras.response_format` beside a contract
  is refused.

Domain validity beyond the schema stays with the caller. Details:
[completion-seam-contract.md](completion-seam-contract.md).

### Skill context

A caller that wants chosen skills' text in the system prompt names the skills
and a token budget; the seam puts the rendered block first in the system
message of the one adapter that can deliver it.

```python
from llm_kit.adapters.backends import OpenAICompatBackend
from llm_kit.completion.skill_context import materialize_skill_context
from llm_kit.completion.types import BackendOptions

context = materialize_skill_context({
    "skills": [
        {"path": "skills/review"},                                  # level "full"
        {"path": "skills/style", "level": "catalog"},               # name + description
        {"path": "skills/big", "declared_resources": False,
         "resources": ["references/one.md"]},                       # a subset
    ],
    "token_budget": 20000,
})
resp = OpenAICompatBackend().complete(
    "Review this diff.", diff_text, model="provider/model",
    options=BackendOptions(skill_context=context),
)
resp.skill_context.digest       # sha256 of the delivered block
```

Who owns what:

- Reading skills is bootstrap's: `bootstrap_lib.skill_material` reads each
  `SKILL.md` strictly, loads the files the skill declares, enforces the budget,
  folds duplicates and renders format `"1"`. Its selection, its rules and its
  report are specified in bootstrap's plugin-dev reference `skill-material.md`.
- Delivering is this library's: `materialize_skill_context(selection, *,
  base_dir=None)` takes that library's `SkillSelection` or its JSON mapping,
  reads every file once, and returns a `SkillContext` (the block `text` and a
  `SkillContextReport`). A relative skill path resolves against `base_dir`,
  default the working directory. It needs bootstrap >= 0.138.0; llm-kit's
  manifest requires bootstrap 0.157.0, which covers it. skills-kit is not needed.

Declared resources: a `full` skill loads the files its own `SKILL.md` declares
(the `path` records of a `references` list in a fenced YAML block). To take
fewer, set `declared_resources: false` on the skill and name the files wanted
in `resources`. A `catalog` skill loads no resource. A selection that does not
fit `token_budget` is refused, and the message says how to narrow it; nothing
is truncated.

Which adapters deliver or refuse:

- `openai-compat` delivers it: the system message is the block, a blank line,
  your `system` text, then any output-contract instruction. Its record carries
  `skill_context: {"delivery": "system-message", "emits": "messages[system]
  leading skill context block"}`.
- `claude-cli`, `codex-cli` and `opencode-cli` refuse it before anything runs
  (`SkillContextUnsatisfiable`): a harness loads skills itself, and this seam
  cannot see what it loaded. Use a transport entry, or put your own text in
  `system`.
- Every adapter reads the option, so it is never reported in `dropped_params`.
  `skill_context_requirements(context)` is the selection requirement
  (`{"skill_context": {"delivery": "system-message"}}`), which matches only a
  delivering adapter.
- Before dispatch the adapter checks that the block's sha256 equals the
  report's `digest`, so a record whose text was edited is refused. When a call
  also carries an output contract that the adapter refuses, the contract
  refusal is the one raised.

The report: a delivering call's `LLMResponse.skill_context` records the
`digest`, `estimated_tokens`, `token_budget`, `token_estimate` (`"chars/4"`),
the number of `skills`, `adapter`, `delivery` and `emits`, and `provenance`,
which is the library's report document verbatim (schema
`plugins-kit.skill-material-report/v1`: each skill's source, sha256, bytes,
declared paths and rendered resources, and each suppressed duplicate). An
`OutputContractViolation`'s response carries it too. The `complete` verb
accepts the same selection object as `options.skill_context` in a request file
and materializes it against its working directory before any endpoint is
resolved; `llm-kit completion request-schema` describes it.

`run` and the execution events: `declaration.run` merges
`skill_context_requirements` into its requirements, so it never dispatches a
skill-context request to a harness entry, and its `dispatch-selected` event
payload gains `skill_context: {"digest", "skills", "estimated_tokens"}` (no
names, text or paths).

A response cache keyed on the system and user text must add
`context.report.digest` to its key, because the block is composed inside the
adapter.

Refusals, each raised before anything is dispatched
(`SkillContextSupportError`, a `SkillContextError` whose `state` names the
case; the `complete` verb reports each as a protocol error, exit 4):

| `state` | Cause | Remedy |
| --- | --- | --- |
| `absent` | `bootstrap_lib` is not importable in this interpreter | `claude plugin install bootstrap@plugins-kit`, or omit `skill_context` and put your own text in `system` |
| `too-old` | the linked bootstrap predates 0.138.0 (a copy left behind by an uninstall reads the same way) | `claude plugin update bootstrap@plugins-kit` |
| `no-pyyaml` | the interpreter has no PyYAML, which the library needs to read a skill | run through the `llm-kit` command, or from a plugin that declares PyYAML |

A refused selection, skill or resource (bad frontmatter, a missing declared
file, over budget) raises `SkillContextError` with the library's message; the
`complete` verb reports it as a protocol error too.


#### Effort menu

`llm_kit.registry.effort.effort_menu(endpoint)` returns the efforts an endpoint
accepts, low to high, and `lower_effort(endpoint, effort)` the next one down, for
retrying a length stop. Harness entries (codex-cli, claude-cli) resolve to a
harness-wide menu that serves as the fallback; opencode-cli has none. The menu a
call is held to is the exact model's: `llm_kit.registry.model_profiles` ships
measured menus per model and route (Codex, Claude CLI, OpenRouter), and
`llm-kit models catalog` reports each catalogue row's menu. The menus and the
retry rule are in [CLAUDE.md](../CLAUDE.md) ("`effort_menu` and `lower_effort`"
and "An effort menu belongs to one exact model over one route").

## Key handling

Interactive `set-key` uses a hidden prompt (`getpass`), the `.env` file is
created with mode 0600 on Unix (at creation time, not post-hoc chmod), and
writes are atomic (temp file + rename). `set-key` writes `$LLM_KIT_ENV_FILE`
when set, else `$XDG_CONFIG_HOME/llm-kit/.env`; a first neutral file on a machine
that holds only the legacy key file starts from that file's keys.

## User files and where they live

Three per-user files sit under one directory, `$XDG_CONFIG_HOME/llm-kit/`
(`$HOME/.config/llm-kit/` when `XDG_CONFIG_HOME` is unset, empty or not an
absolute path). The library resolves them on every call and creates nothing on a
read. None of them names a harness.

| File | Holds | Override |
|---|---|---|
| `.env` | user API keys, one `KEY=VALUE` per line | `LLM_KIT_ENV_FILE` |
| `model-endpoints.yaml` | the endpoint registry | `MODEL_ENDPOINTS_REGISTRY` |
| `consent.json` | the optional consent layer's policy for the `local`, `subscription` and `metered` cost classes, with per-scope overrides of the global defaults, and the approvals of project connections that send a key (`llm-kit consent connection`) | `LLM_KIT_CONSENT_FILE` |

An override names one explicit file and replaces the location. For the registry,
a missing override file is an error; a missing neutral file is the normal
not-opted-in state and gives an empty registry. When a neutral file does not
exist, the file an earlier release kept is read instead: the legacy
`~/.claude/plugins/data/plugins-kit/llm-scripting-kit/.env`,
`~/.claude/config/model-endpoints.yaml` and
`~/.claude/plugins/data/plugins-kit/llm-kit/consent.json`. A legacy file is never
written. The first `set-key` or `consent set` on a machine that holds only a
legacy file writes the neutral file with the legacy values carried over, and the
neutral file then shadows the legacy one. A project may also keep its own keys in
`<project>/.llm-kit/.env`, which wins over the user file.

The layered `config.yaml` files and the fleet layer file
`~/.claude/config/llm-scripting-kit.yaml` are not among these and keep their
historical locations.

## The project model file, `models catalog` and protocol 2

A project that picks models for several call sites keeps one tracked file,
`.llm-kit/models.yaml`: an ordered `catalog` of rows (`id`, `label`, `endpoint`,
`model`, optional `efforts` subset and `request_defaults.extras`) and
`selections` that map keys the project chooses to `{model, effort}`. The file
holds no keys, base URLs or consent: the row's `endpoint` names a registry entry,
which supplies credentials and billing. A row may narrow the exact model's effort
menu and never widen it.

```bash
llm-kit models project show                       # the file as JSON, its sha256, resolved selections
llm-kit models project validate --input - < doc.json
llm-kit models project write --input - [--if-match SHA256] < doc.json
llm-kit models project write --layer local --key draft.generate.primary --model luna --effort high
llm-kit models project clear --key draft.generate.primary
llm-kit models catalog [--probe-auth]
```

`--project-root` and `--file` select the project and the file (the file stays
beneath the root; a symlink or an escaping path is refused). `write` validates the
document and stores it atomically as canonical YAML; `--if-match` refuses the write
when the stored file has a different digest. The personal layer
`<file-stem>.local.yaml` (default `.llm-kit/models.local.yaml`) overrides the
tracked selections per key and is meant to stay untracked; the library does not
edit `.gitignore`. `show` and `catalog` report each selection as
`{effective, default, source}` under `resolved_selections`, where `source` is
`default` or `override`. `models catalog` prints, without dispatching, each row in
the project's order with its exact-model effort menu, whether the endpoint can
deliver an effort, its call modes and its cost class.

`llm-kit completion complete --request-file -` with `"protocol": 2` then runs one
call from a row or selection: the library resolves the endpoint and exact model,
holds the effort to the row's menu, refuses a mode the adapter does not serve, and
applies the optional consent layer, when the request opts in, before anything is spawned. Codex serves
`workspace` calls, which run in a confined `working_dir` and report the files
written; Codex needs the `codex` executable and nothing from `bootstrap_lib`, so a venv that
installs only `katsoft-llm-kit` can run it. The request
keys, refusal kinds, exit codes and result document are in
[completion-seam-contract.md](completion-seam-contract.md) ("Protocol 2 selects
from the project model file").

### Approving a project connection

A tracked project file can declare `endpoints.<name>: {base_url, key_env}` for an
endpoint this machine does not know. `key_env` names the environment variable that
holds the key (never the key). Since 1.37.0 the library uses such a connection
only after the machine owner approves that exact endpoint name, host and key
variable. A call on a row that depends on an unapproved connection is refused
with `unapproved: ...` (`ProjectModelsError`, code `unapproved`) before the library
builds a backend or reads a key. Protocol 2 calls and `llm-kit runs compare`
refuse the same way.

Approve it once, with the command that the refusal message prints filled in:

```bash
llm-kit consent connection on --endpoint NAME --host HOST --key-env VAR
llm-kit consent connection off --endpoint NAME --host HOST --key-env VAR   # revoke
llm-kit consent show                                                       # lists each approval
```

- You need it only when the connection names a key variable and no endpoint of
  this machine (config layers, shipped defaults, the endpoint registry) already
  defines `NAME`. A keyless connection (`key_env: null`) and a machine-known
  endpoint need no approval.
- `HOST` is the host of the `base_url`. It must be a plain host over https, or
  plain http to a literal loopback address. Plain http to any other host, a
  `base_url` with no plain host, and a key variable that a machine endpoint
  already sends to another host cannot be approved.
- The approval lives in the user-level `consent.json` only. A file in the project
  tree is never read for it, so a repository cannot approve itself.
- Approve a connection only after every venv that reads that `consent.json` runs
  katsoft-llm-kit 1.37 or later. An older library refuses a consent file that
  holds approvals, because `connections` is an unknown key to it.

## Install and first move

Enable the `llm-kit` plugin; bootstrap provisions its venv and console script
at session start.

Then run `llm-kit account status` (the contract path from "Invoking the CLI";
the plugin's `bin/` shim is on PATH only inside a Claude Code session, and its
directory is version-keyed). If no key is set, run `llm-kit account set-key`
yourself -- the hidden prompt is
interactive, so an agent cannot drive it. The `openrouter-account` skill covers
verify / rotate / diagnose flows.

### Front door

The optional front door exposes configured OpenAI-compatible transport entries
as one local `/v1/chat/completions` endpoint. Add a transport-only `routing:`
mapping with a `group`, optional `order`, `max_parallel`, and `effort_style`
(omitted means `top-level`; an entry-level `effort_style` overrides it);
callers send the group as `model`. Lower orders fill first, then requests spill
to the next tier. Run it with `llm-kit frontdoor ...` (the contract path from
"Invoking the CLI"; a bare name resolves only inside a Claude Code session) or
`scripts/frontdoor.sh`; the launcher selects the plugin venv Python and supports
`--print-command`. Use one uvicorn worker because concurrency counts are held in
one process's memory. `--check` prints tiers and lists transport entries that
are not tagged.

#### Front door guard

Every request passes three checks, in this order, before routing:

| Check | Refusal | Applies when |
|---|---|---|
| Host | 421 | the front door was started with its bind (`llm-kit frontdoor` always is) |
| Bearer token | 401 | `FRONTDOOR_TOKEN` is set; it guards every route, the health routes included |
| JSON content type | 415 | a POST under `/v1/` whose Content-Type is not `application/json` (any app, including `create_app` with no bind) |

A loopback bind (`--host 127.0.0.1`, `localhost` or `::1`) accepts `127.0.0.1`,
`localhost` and `[::1]` with its own port, plus the names you list. List extra
names with `--allowed-hosts` or the `FRONTDOOR_ALLOWED_HOSTS` environment
variable (comma separated; the flag wins when both are set). A name alone matches
any port; `name:port` matches that port only. Set `FRONTDOOR_TOKEN` to make every
route require `Authorization: Bearer <token>`; an empty value is refused at
startup, so unset the variable to turn the token off.

```bash
FRONTDOOR_ALLOWED_HOSTS=127.0.0.1,localhost,llm.lan FRONTDOOR_TOKEN=... \
  llm-kit frontdoor --host 0.0.0.0 --port 4000
llm-kit frontdoor --print-config      # host, port, spill, registry, allow-list, token set or not
```

Measured on 1.37.0:

- A non-loopback bind with neither an allow-list nor a token accepts any Host
  and prints one warning to stderr at startup.
- An allow-list on a non-loopback bind does not include `127.0.0.1` or
  `localhost`. List them if a client on the machine itself must reach the server.
- A name without a port matches any port, so one entry covers both a forwarded
  port and the bind port.
- A bearer token sent to a server that has no token is ignored.

The other options are `--host`, `--port` (defaults `FRONTDOOR_HOST` and
`FRONTDOOR_PORT`, else `127.0.0.1` and 4000), `--spill-after`, `--registry`,
`--access-log`, `--check` and `--print-config`.

#### Marking a front door and declaring billing

Two independent, additive keys on a transport entry in the model-endpoints
registry:

```yaml
models:
  qwen38:
    base_url: http://HOST:4000/v1
    model: qwen3.8              # the routing group to query
    frontdoor: true             # strict boolean; omitted means false
    billing:
      mode: unmetered           # or provider-reported; omitted declares neither
      owner: self               # optional; the hardware is yours (see below)
```

An opencode harness entry names the transport entry it runs on:

```yaml
models:
  qwen38-5090-harness:
    harness: opencode
    model: qwen5090-local/qwen38-5090x   # opaque; passed verbatim to opencode
    endpoint: qwen38-5090                # a transport entry id; optional
```

- `frontdoor: true` says only that `base_url` is a front
  door and `model` names its routing group. It is never inferred from
  `routing`, ids, hosts, or ports, and it implies nothing about auth,
  billing, or availability. An invalid value is noted in the registry notes,
  treated as false, and the entry is kept.
- `billing.mode: unmetered` is an explicit marginal USD zero.
  `provider-reported` declares that the endpoint's native `usage.cost` is USD.
  An invalid `billing` value is noted and ignored. A front-door group entry
  does not carry `unmetered`; the serving deployment decides.
- `billing.owner: self` is your statement that the endpoint runs on hardware you
  own. The cost class `local` needs it together with `mode: unmetered`; an
  unmetered entry without it classifies `metered` (billing unverified). The only
  accepted value is `self`; an invalid one is noted and ignored.
- `endpoint:` on a harness entry (any harness except `claude` and `codex`, whose
  class follows their authentication) gives the entry the cost class of that
  transport entry; a front door counts every tier. A non-string value is a
  registry error. An id that is missing from the merged entries, or that names
  a harness entry, classifies `metered` with a reason naming it. The reference
  asserts that the harness's own provider configuration points there; nothing
  verifies it.
- `frontdoor` and `billing` (with `owner` when set) appear in the `endpoints`
  JSON, `endpoint` appears on a harness entry that declares one, and
  `resolve_endpoint()` returns `frontdoor` and `billing_mode`.

#### Reported cost

`LLMResponse` carries `reported_cost_usd` and `reported_cost_source`
(`provider` or `registry-unmetered`); both are set together or both are `None`.
`None` means unknown, never zero. The OpenAI-compatible transport reads a
native `usage.cost` once, and accepts it only when the endpoint is
`frontdoor: true` or declares `billing.mode: provider-reported`; an unmarked
provider cannot opt itself in through response content. The front door decides
what it stands behind for a non-streaming response: it forwards an upstream
`usage.cost` only when the serving deployment declares `provider-reported`,
otherwise strips any upstream `usage.cost` / `usage.cost_source`, and injects
`usage.cost: 0.0` with `usage.cost_source: registry-unmetered` for an
`unmetered` deployment. The validated amount and source go to the access log.
Streaming responses are not normalized. A direct call to an `unmetered`
endpoint does not synthesize a zero; only the front door injects it.

#### `GET /health/backends`

`/health` stays process liveness. `/health/backends` (protocol 1) probes every
deployment of the loaded registry concurrently with `GET <base>/models`, never
a completion, and reports per-deployment and per-group status
(`reachable` / `unreachable` / `unknown`). A group is `reachable` when any
deployment is, `unreachable` when every deployment decisively is, else
`unknown`. `?budget_ms=<int>` sets the per-backend probe budget: missing,
non-integer or non-positive values use 1500 ms, and larger values are clamped
to 4000 ms.

`probe` and `endpoints --verify` prefer this answer for a `frontdoor: true`
entry (`checked: frontdoor-backends`), inside one client budget: the health
request gets a share of `--timeout`, asks the server for a strictly smaller
inner budget, and any remaining budget funds the ordinary `GET /models`
fallback (`checked: frontdoor-backends+models-fallback`) when health is
unavailable, malformed, on an unsupported protocol, missing the group, or
`unknown`. Unmarked entries always use `GET /models`.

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

## When not to use

If you just export `OPENROUTER_API_KEY` yourself and have a single consumer,
you do not need this plugin. It earns its keep when several plugins or scripts
share credentials and you want validation, source attribution, a common model
registry, and pluggable endpoints.
