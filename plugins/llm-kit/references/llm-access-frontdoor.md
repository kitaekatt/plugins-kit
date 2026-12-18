# Front door

Part of [LLM access: the registry, the completion seam and the CLI](llm-access.md);
`llm-kit` in a command stands for the contract path that document gives under
"Invoking the CLI".

### Front door

The optional front door exposes configured OpenAI-compatible transport entries
as one local `/v1/chat/completions` endpoint. Add a transport-only `routing:`
mapping with a `group`, optional `order`, `max_parallel`, and `effort_style`
(omitted means `top-level`; an entry-level `effort_style` overrides it);
callers send the group as `model`. Lower orders fill first, then requests spill
to the next tier. Run it with `llm-kit frontdoor ...` (the contract path from
[LLM access](llm-access.md), "Invoking the CLI"; a bare name resolves only inside a Claude Code session) or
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
