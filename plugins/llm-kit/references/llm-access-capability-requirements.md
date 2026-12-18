# Capability requirements

Part of [LLM access: the registry, the completion seam and the CLI](llm-access.md);
`llm-kit` in a command stands for the contract path that document gives under
"Invoking the CLI".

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
