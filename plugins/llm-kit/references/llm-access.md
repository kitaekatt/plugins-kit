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
> they live" in [Registry, keys and user files](llm-access-registry-and-keys.md)); the layered `config.yaml` files and the fleet layer file keep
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
`jobs.md`, `pipeline` in `pipeline-library.md`, and `graph`, `relay` and `runs` are
summarized here:

- `llm-kit graph` validates, runs and inspects data-defined generation graphs
  (the library's `graph` extra). Its verbs are `validate`, `run`, `status`,
  `answer`, `resume`, `serve`, `replay` and `render`. A GRAPH argument is a name
  from the project's `.llm-kit/graphs.yaml` or a graph file path. `graph run
  GRAPH --item ID` exits `0` done, `1` failed or invalid, `2` usage, `3` stopped.
  The `graph-render` skill draws graphs as a page. File format and static checks:
  [the katsoft-libs graph reference](https://github.com/kitaekatt/katsoft-libs/blob/dev/docs/reference/llm-kit-graph.md).
- `llm-kit runs` keeps model runs and comparisons in a run store (`--store DIR`,
  else `LLM_KIT_RUN_STORE`). Its verbs are `init`, `import`, `list`, `show`,
  `reindex` and `compare`. `compare` runs cases on two or more selections of the
  project model file and makes one protocol 2 call per attempt, so a connection
  that sends a key needs its approval first
  ([Project model file](llm-access-project-models.md)). Exit `0` success, `1` a
  refusal or a stopped comparison, `2` usage. Store layout and index:
  [the katsoft-libs run records reference](https://github.com/kitaekatt/katsoft-libs/blob/dev/docs/reference/llm-kit-runs.md).
- `llm-kit relay` is the client that the `direct` skill and the channel server
  call from the plugin venv. It does nothing until this machine's `relay.yaml`
  sets `enabled: true`. Usage: [the `direct` skill](../skills/direct/SKILL.md);
  protocol: [the katsoft-libs relay protocol reference](https://github.com/kitaekatt/katsoft-libs/blob/dev/docs/reference/llm-kit-relay-protocol.md).

[Completion CLI](llm-access-completion-cli.md). Must read when calling `llm-kit completion complete`/`repair-json` or branching on CLI exit codes.

[Reachability checks](llm-access-reachability.md). Must read when gating work on `models endpoints --verify` or `models probe`.

[Usage, describe and record-halt](llm-access-usage-and-declarations-cli.md). Must read when opting an entry into conserve_usage or choosing a model with `models describe`.

[Registry, keys and user files](llm-access-registry-and-keys.md). Must read when adding an endpoint, resolving a key, or locating .env / model-endpoints.yaml / consent.json.

[Declaration API](llm-access-declarations-api.md). Must read when calling `describe()` or `run()` from Python.

[Completion seam API](llm-access-completion-seam-api.md). Must read when constructing a backend or setting effort on a transport entry.

[Capability requirements](llm-access-capability-requirements.md). Must read when passing --requirements / requirements= or needing text-only mode.

[Output contracts](llm-access-output-contracts.md). Must read when a call needs a structured answer.

[Skill context](llm-access-skill-context.md). Must read when putting skill text into a system prompt.

[Project model file](llm-access-project-models.md). Must read when editing .llm-kit/models.yaml, sending protocol 2, or approving a project connection.

## Install and first move

Enable the `llm-kit` plugin; bootstrap provisions its venv and console script
at session start.

Then run `llm-kit account status` (the contract path from "Invoking the CLI";
the plugin's `bin/` shim is on PATH only inside a Claude Code session, and its
directory is version-keyed). If no key is set, run `llm-kit account set-key`
yourself -- the hidden prompt is
interactive, so an agent cannot drive it. The `openrouter-account` skill covers
verify / rotate / diagnose flows.

[Front door](llm-access-frontdoor.md). Must read when running `llm-kit frontdoor` or marking frontdoor/billing on a registry entry.

[Local operator verbs](llm-access-local-operator.md). Must read when operating a llama-swap swapper or running acceptance runs.

## When not to use

If you just export `OPENROUTER_API_KEY` yourself and have a single consumer,
you do not need this plugin. It earns its keep when several plugins or scripts
share credentials and you want validation, source attribution, a common model
registry, and pluggable endpoints.
