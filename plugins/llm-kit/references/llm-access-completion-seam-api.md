# Completion seam API

Part of [LLM access: the registry, the completion seam and the CLI](llm-access.md);
`llm-kit` in a command stands for the contract path that document gives under
"Invoking the CLI".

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
resp = backend.complete("system prompt", "user prompt", model="opus")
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
clears by itself: retry after a wait, and do not stop the run.
`classify_backpressure(exc)` returns `Backpressure(status, retry_after_s)` or
`None`. `classify_openai_exception` checks it first, so
`OpenAICompatBackend.classify_halt` reports it.

- A 503 counts only with queue, overload, busy or timeout wording, or a server
  code such as `request_queue_timeout`. A bare 503 is an outage, not
  backpressure.
- A 429 counts only with a positive signal: a `Retry-After` header, a "try
  again in N s" hint, queue or overload wording, or a code such as
  `rate_limit_exceeded`. A bare 429 keeps `rate_limit`.
- Quota or credit wording (`insufficient_quota`, billing, credit, usage limit)
  is never backpressure. It keeps `rate_limit` or `insufficient_credit`.

`retry_after_s` comes from a numeric `Retry-After` header, else from a hint in
the body (seconds or milliseconds). An HTTP-date header gives `None`.
`halt_payload(kind, exc)` builds the envelope object
(`{"kind": "backpressure", "retry_after_s": 3.0}`; any other kind gives
`{"kind": kind}`), and `HaltError` carries `retry_after_s`. Source, with the
503/429 rules above: [CLAUDE.md](../CLAUDE.md) ("Backpressure is a halt that
clears itself").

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

#### Effort menu

`llm_kit.registry.effort.effort_menu(endpoint)` returns the efforts an endpoint
accepts, low to high, and `lower_effort(endpoint, effort)` the next one down, for
retrying a length stop. Harness entries (codex-cli, claude-cli) resolve to a
harness-wide menu that serves as the fallback; opencode-cli has none. The menu a
call is held to is the exact model's: `llm_kit.registry.model_profiles` ships
measured menus per model and route (Codex, Claude CLI, OpenRouter), and
`llm-kit models catalog` reports each catalogue row's menu.

The retry rule: on a length stop (`EmptyCompletionError`, when reasoning used
up the output budget), retry once per level at `lower_effort(endpoint, effort)`.
On a `ninfer` endpoint, `high` is remapped to `xhigh` before the step down.
Stop when `lower_effort` returns `None`: at the bottom of the menu, for a value
outside the menu, or for an empty menu. An unknown endpoint raises
`EndpointRegistryError`. Source: [CLAUDE.md](../CLAUDE.md) ("`effort_menu` and
`lower_effort`" and "An effort menu belongs to one exact model over one
route").
