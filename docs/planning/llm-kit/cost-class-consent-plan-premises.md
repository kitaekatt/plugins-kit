# llm-kit cost classes and per-machine consent (S1) -- premises

Part of [cost-class-consent-plan.md](cost-class-consent-plan.md), which defines the **[E]** and **[H]** markers.

### Premises
- **[E] Import layering.** `dispatch` may import only `{completion, registry, adapters}`. `adapters` may import only `{completion, registry}`. `registry` imports nothing (`docs/reference/llm-kit-architecture.md:139-147`, "Exact dependency graph"). The classifier therefore goes in `registry`, the auth probes in `adapters`, and the filter in `dispatch`.
- **[E] Front-door paid rule.** `is_paid` is `billing_mode != "unmetered"` (`frontdoor/acceptance.py:90-92`). A front door's tiers are transport entries whose `routing.group` equals the group (`acceptance.py:101-105`, `model_endpoints.py:45-51`). `discover_model_entries` returns a dict of `EndpointEntry` (`registry/models.py:1030` (katsoft-libs packages/katsoft-llm-kit/src/llm_kit/)).
- **[E] Claude's diverting variables** are listed at `claude_bg.py:177-197`, and a variable counts only when set and non-empty.
- **[E] Claude auth state is readable.** On this machine (Claude Code 2.1.307), `claude auth status` prints JSON with `authMethod: "claude.ai"`, `apiProvider: "firstParty"` and `subscriptionType: "max"`.
- **[H] Claude API-key login.** A Console API-key login reports a different `authMethod`. Fail-closed handling covers this case either way.
- **[E] Codex inherits the whole environment.** The codex adapter passes no `env` (`adapters/codex_backend.py:405-420`), and the runner uses `env=None` (`adapters/claude_runner.py:118-129`).
- **[E] The codex binary knows about API-key auth.** The 0.162.0 binary contains the strings `auth.json`, `OPENAI_API_KEY`, `CODEX_API_KEY`, `auth_mode`, `forced_login_method` and `model_provider`.
- **[E] Codex auth on this machine.** `~/.codex/auth.json` has the keys `{auth_mode: str, OPENAI_API_KEY: null, tokens{...}, last_refresh}` with `auth_mode == "chatgpt"`, and `codex login status` prints "Logged in using ChatGPT". I printed no secret values.
- **[H] Codex API-key precedence.** I have not shown how much priority `CODEX_API_KEY`/`OPENAI_API_KEY` in the environment get over a ChatGPT login. Either one being present is therefore treated as metered.
- **[E] Codex config.** `config.toml` is read even outside text-only mode, because `ignore_user_config` is passed only when `text_only` is set (`codex_backend.py:699-718`).
- **[E] Factory and legacy paths.** The factory lower-cases the harness name (`dispatch/factory.py:97-109`). The legacy wrapper reaches `describe` with `merged is None` (`declaration.py:612-625`).
- **[E] Paths are resolved per call.** The home directory is looked up on each call, not at import (`model_endpoints.py:111-118`). State this plan adds goes under the llm-kit namespace, because the legacy namespace is kept only for state that already exists (`registry/constants.py:26-44`).
- **[E]** `run` calls `describe` again on every attempt (`declaration.py:977-983`). Requirements are checked after routability (`:600-655`) and probing comes after that (`:667-675`). The Python floor is 3.12, so `tomllib` is available (`pyproject.toml:5`).
