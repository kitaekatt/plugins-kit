---
_schema_version: 1
name: openrouter-account
author: christina
skill-type: technique-skill
description: Use when checking, setting, or rotating the OpenRouter API key, or diagnosing 401/402 errors. Do NOT use for general LLM/translation work.
---

# OpenRouter Account

Manage the shared OpenRouter API key that other plugins and project scripts depend on. The key is stored in a user-scoped `.env` file at `$XDG_CONFIG_HOME/llm-kit/.env` (`~/.config/llm-kit/.env` when the variable is unset) and consulted by anything that imports `llm_kit` (for example loc-ops, and any plugin that calls OpenRouter).

## Technique

The load-bearing contract; the markdown below is reference detail for the CLI and the common scenarios.

```yaml
technique_skill:
  _schema_version: "1"
  identity: Manage the shared OpenRouter API credential other plugins depend on -- verify, set, rotate, and diagnose 401/402 -- via the llm-kit CLI.
  scope:
    covers:
      - preflighting the credential on behalf of a capability that is about to call OpenRouter
      - verifying whether the OpenRouter key is set and valid
      - setting or rotating the user-scoped key
      - diagnosing HTTP 401 (rejected key) vs 402 (no account balance)
      - resolving which .env file wins the precedence order
    excludes:
      - choosing models, setting temperature, or shaping OpenRouter requests
      - managing Anthropic / OpenAI / other providers' credentials
      - inspecting or modifying the bootstrap engine
  techniques:
    - id: preflight-openrouter-credential
      name: Preflight the credential at the point of need
      keywords: [preflight, deferred requirement, no key yet, about to call openrouter, ask for key, point of need, first API call]
      goal: Get the key in place at the moment a capability actually needs it -- bootstrap deliberately does not ask at session start.
      steps:
        - n: 1
          action: Run the CLI `status` (path under Invocation) BEFORE the work that calls OpenRouter. Exit 0 means proceed; do not ask the user anything.
        - n: 2
          action: "On non-zero, read the recorded ask from `${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}/plugins-kit/llm-kit/deferred_requirements.json` and present the entry's `agent_msg` VERBATIM. It is the authored copy of the ask; do not paraphrase it."
          on_failure: If the file is absent (bootstrap not installed, or never ran), fall back to the two options in the Common scenarios section below -- same content, same order.
        - n: 3
          action: Set the key per the user's choice (they run `! llm-kit account set-key`, or you run `set-key --key <KEY>` if they pasted it; both by the path under Invocation), then retry the original action. No restart is needed.
      gotchas:
        - Preflight inside the action that needs the key, never at skill load -- every other action in a consuming skill must keep working without a key.
        - A declined key is not settled for the rest of the session. Re-ask on the next genuine need.
        - Do not tell the user to run `fix-all` for this. Bootstrap records the credential as a DEFERRED REQUIREMENT and raises no fix-all entry for it by design; see the bootstrap skill's deferred-requirements reference.
    - id: manage-openrouter-key
      name: Verify, set, or rotate the OpenRouter credential
      keywords: [openrouter key, api key, set-key, rotate credential, 401 402, status check]
      goal: Bring the shared OpenRouter key to a validated state and diagnose any auth/credit failure a consumer hit.
      steps:
        - n: 1
          action: Run the CLI `status` (path under Invocation) to resolve the key (env var > project .env > user .env) and validate it against GET /auth/key.
          expected: Exit 0 prints account label, usage, limit, and free-tier flag. Non-zero means the key is missing or rejected.
        - n: 2
          action: If the source is ambiguous, run the CLI `which` (path under Invocation) to see which file the resolver reads and rule out a shadowing project .env.
        - n: 3
          action: To set or rotate, run the CLI `set-key` (path under Invocation; interactive hidden prompt -- the user runs it, prefix with `!`) or `set-key --key sk-or-v1-...` (non-interactive; Claude may run it only when the user already shared the key in chat). The key validates against /auth/key before it is written.
          on_failure: A typo is rejected at validation and never lands on disk; re-run with the corrected key.
        - n: 4
          action: Diagnose the failure class -- HTTP 401 means the key was revoked or rotated server-side (generate a new one at openrouter.ai/keys and re-run set-key); HTTP 402 means the key is valid but the account has no balance (top up at openrouter.ai/credits).
        - n: 5
          action: Re-run the CLI `status` to confirm OK.
          expected: status reports OK with the key's label; bootstrap rewrites `last_validated.sha256` on the next successful /auth/key call, so no manual cache reset is needed.
      gotchas:
        - "`set-key` without `--key` requires an interactive hidden prompt Claude cannot supply; the user must run it (prefix with `!`)."
        - Precedence is env var > project .env > user .env. A project `.env` silently shadows the user-scoped file; use `which` to confirm the active source.
        - HTTP 402 is not a key problem -- the key is valid and the account is out of credit. Do not rotate the key in response to 402.
```

## When to invoke

- The user wants to check whether their OpenRouter key is set up and working.
- The user wants to set or rotate the key.
- A capability is about to call OpenRouter and needs the key preflighted (the usual trigger -- bootstrap does not ask at session start).
- A consumer (loc-ops, etc.) failed with HTTP 401 / 402 and the user needs to know whether the key or the account balance is the problem.

Do NOT use for translating strings, choosing models, debugging chunk failures, or any other LLM work that happens *after* the key is verified -- that is the consumer's responsibility.

## The CLI

The plugin ships one CLI, `llm-kit` (console script `llm_kit.cli:main`), with the groups `account`, `completion`, `models`, `jobs`, `pipeline`, `frontdoor`, `local`, `consent`, `graph`, `relay` and `runs`. This skill covers the three key-management verbs of the `account` group; see README.md for the other groups. Everywhere below, a bare `status`, `set-key` or `which` means `llm-kit account <verb>`.

| Command | What it does |
|---------|--------------|
| `account status [--json] [--no-validate] [--project-root DIR]` | Resolves the key from env / project / user .env (in that order), calls `GET /auth/key`, prints account label, usage, limit, free-tier flag, rate limit. Exit 0 = OK; non-zero = missing or rejected. With `--json` it prints one document whose `state` field is `missing_key`, `key_present`, `not_validated`, `ok`, `rejected_key`, `no_credit` or `check_failed` (never the key; `key_sha256` identifies it) and exits 0 whenever the document was printed. `--no-validate` resolves the key and its source without calling the endpoint. |
| `account set-key [--key VALUE] [--no-validate]` | Writes a new key to the user-scoped .env (`$LLM_KIT_ENV_FILE` when set, else the neutral file; a first neutral file starts from the legacy file's keys). With no `--key`, prompts via `getpass` (input hidden). Validates the key against `/auth/key` before writing unless `--no-validate` is passed. |
| `account which` | Prints the source path of the resolved key (`env`, `project: <path>`, `user: <path>`, or `missing`). Useful when the user is confused about which file is being read. |

### Invocation

The plugin ships shims at `bin/llm-kit` (Unix) and `bin/llm-kit.cmd` (Windows). Claude Code puts each enabled plugin's version-keyed `bin/` directory on PATH inside its own sessions only; PowerShell, Codex, and other shells do not get it. Run the CLI by its version-free venv path, which works from any shell and cwd:

```
"${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"/plugins-kit/llm-kit/.venv/bin/llm-kit
(Windows: "${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"/plugins-kit/llm-kit/.venv/Scripts/llm-kit.exe)
```

That path exists once bootstrap has provisioned the plugin venv. The examples below write `llm-kit` for that path:

```bash
llm-kit account status
llm-kit account set-key            # interactive (hidden prompt)
llm-kit account set-key --key sk-or-v1-...   # non-interactive; key lands in transcript
llm-kit account which
```

`set-key` without `--key` requires an interactive hidden prompt -- Claude cannot supply that itself, so the user must run it (prefix with `!` to execute in the current prompt). `--key` is the non-interactive path Claude can run on the user's behalf when the user has already shared the key in chat.

The shims pick the interpreter: the plugin venv bootstrap provisions (which has
PyYAML, needed to read the layered `config.yaml`), falling back to the standalone
Python and then to PATH. On a fallback interpreter the CLI still works -- it warns
on stderr and uses the shipped model baseline instead of the config layers, so key
management never depends on the config being readable.

## Common scenarios

**No key is set yet** -- run `set-key` and paste the key from <https://openrouter.ai/keys> at the prompt. The script validates against `/auth/key` before writing, so a typo never silently lands on disk. After it returns, `status` should show `OK` with the key's label.

Bootstrap will NOT have prompted for this at session start -- an OpenRouter key is a deferred requirement, asked for only when something needs it. The two ways to set it, in preference order:

> 1. (preferred -- key stays out of the transcript) The user types this in the prompt with the leading `!`:
>      `! llm-kit account set-key`
>    It prompts with hidden input. Paste from <https://openrouter.ai/keys> (starts with `sk-or-v1-`).
> 2. If they would rather paste the key in chat, Claude runs the CLI `set-key --key <THE_KEY>` (path under Invocation). WARNING: the key is then visible in the transcript.

**Key was rejected (HTTP 401)** -- the key was revoked or rotated on the OpenRouter side. Generate a new one at <https://openrouter.ai/keys> and re-run `set-key`. Old key value is overwritten.

**Account out of credit (HTTP 402)** -- the key is valid but the account has no balance. Top up at <https://openrouter.ai/credits>. The next bootstrap session-start rewrites `last_validated.sha256` once a successful `/auth/key` call happens, so no manual cache reset is needed.

**Key loaded from the wrong place** -- run `which` to see which file wins the precedence resolution (env var > project `.env` > user `.env` > the endpoint's configured `key_file`, source `key_file`). If the user wants the user-scoped file to win but a project file is shadowing it, delete the project file `which` names: `<project>/.llm-kit/.env`, `<project>/.local-data/plugins-kit/llm-scripting-kit/.env`, or `<project>/.local-data/llm-scripting-kit/.env` (the superseded location).

**Bootstrap plugin not installed** -- llm-kit declares a dependency on `plugins-kit:bootstrap`. If bootstrap isn't installed/enabled, the session-start credential check never runs, so `deferred_requirements.json` is absent and the preflight has no recorded statement to present. Without bootstrap the venv console script under Invocation is absent, because bootstrap never provisioned that venv. The shim the plugin ships at its own `bin/llm-kit` (`bin/llm-kit.cmd` on Windows), under the plugin's install directory, is what falls back to system Python, so run `status` through that shim and fall back to the two options above. Installing/enabling bootstrap restores the recorded diagnosis on the next session.

## What lives where

| Path | Purpose |
|------|---------|
| `$XDG_CONFIG_HOME/llm-kit/.env` (`~/.config/llm-kit/.env` when the variable is unset) | Canonical user-scoped credential file, the one `set-key` writes. 0600 perms on Unix. `LLM_KIT_ENV_FILE` names a different file and replaces the whole user layer. |
| `~/.claude/plugins/data/plugins-kit/llm-scripting-kit/.env` | Legacy user-scoped file. Read only when the neutral file does not exist; never written. |
| `<project>/.llm-kit/.env` | Canonical per-project override. Wins over the user file when present. |
| `<project>/.local-data/plugins-kit/llm-scripting-kit/.env` | Namespaced per-project override, read below `<project>/.llm-kit/.env`. Same `<marketplace>/<plugin>` namespace as the project `config.yaml`. |
| `<project>/.local-data/llm-scripting-kit/.env` | Superseded per-project location (no marketplace segment). Still read, below the namespaced project path, so existing files keep working; a key resolved from it prints a one-time "move the file" notice. |
| `OPENROUTER_API_KEY` env var | Highest priority. Useful for CI / one-shot overrides. |
| the endpoint's configured `key_file` | Lowest priority. A bare-value credential file (its whole, stripped content is the key), consulted only when every layer above misses. The escape hatch for a credential already materialized as a file (e.g. by secrets-kit) so it need not also be copied into a `.env`. Reported as source `key_file` by `which`. |
| `~/.claude/plugins/data/plugins-kit/llm-kit/deferred_requirements.json` | Bootstrap's recorded diagnosis when the key is missing/rejected, including the verbatim ask the preflight presents. The engine writes it into llm-kit's own data directory after each session-start run of `custom_bootstrap.py`, and removes it once the key validates. |
| `~/.claude/plugins/data/plugins-kit/llm-kit/last_validated.sha256` | Cache marker. Contains the SHA-256 of the last key that validated and the time of that check, so later sessions skip the network call for about 7 days while the key is unchanged. Safe to delete -- the next bootstrap re-validates. |

## What this skill does NOT do

- Choose models, set temperature, or shape requests. That is the consumer's job (loc-ops's `translate_*` functions, etc.).
- Manage Anthropic, OpenAI, or any other provider's credentials. Those would live in their own `<provider>-kit` plugin.
- Inspect or modify the bootstrap engine itself -- see `/bootstrap` for that.
