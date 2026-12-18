# Registry, keys and user files

Part of [LLM access: the registry, the completion seam and the CLI](llm-access.md);
`llm-kit` in a command stands for the contract path that document gives under
"Invoking the CLI".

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
