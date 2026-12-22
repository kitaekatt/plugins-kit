# Node strategies: script and openrouter

A *node strategy* is a recipe for building a contract-fulfilling shell command
(see `contract.md`) that the `workflow-kit-agent` executor runs. There is ONE
executor agent; strategies differ only in the command they generate. New
strategies are new command templates -- no new agent.

Two ways to use them. **Declaratively** (preferred for humans): a `.workflow.yaml`
`script:` or `openrouter:` step -- the compiler inlines the preamble and emits the
call for you (see `workflow-yaml.md`). **By hand**: inline `preamble.js` into a
native Workflow script (scripts are sandboxed and cannot `import`, so the helpers
are pasted in) and call `wkScript(...)` / `wkOpenRouter(...)` -- shown below.

## The executor

`workflow-kit-agent` (shipped at `agents/workflow-kit-agent.md`, resolves as
`workflow-kit:workflow-kit-agent`) runs on **haiku**, has only `Bash`, and is a
verbatim command runner: it runs the command, never reads `$OUT`, and returns
the node metadata. It is generically named because its capabilities may grow
beyond shell execution.

## script strategy

Run any deterministic shell command (a Python script, a CLI tool, a transform),
redirecting stdout to `$OUT`. Use the plugin-venv interpreter for Python so deps
resolve from any cwd (`"${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"/plugins-kit/workflow-kit/.venv/bin/python`, or `.venv/Scripts/python.exe` on Windows; `venvPython` below holds that shell-expanded path).

```js
const out = `./.workflow-kit/${args.runId}/parsed.json`
const r = await wkScript(
  `"${venvPython}" -m mypkg.parse "${args.source}"`,
  out,
  { label: 'parse', phase: 'Prepare' },
)
// r = { exit_code, path: out, bytes, sha256, status }
if (r.exit_code !== 0) { /* route to a failure path */ }
```

The command's stdout becomes the payload at `out`; stderr surfaces via the exit
code. Anything `bash -c` can run is a script node.

## openrouter strategy

One non-Claude model call via llm-kit's completion seam
(`scripts/openrouter_run.py`, which uses
`llm_kit.adapters.backends.OpenAICompatBackend.complete`), writing the reply
text to `$OUT`. The script does not build an `openai` client or call
`chat.completions.create` itself -- the seam owns the transport, response
normalization, and halt classification (auth / rate limit / insufficient
credit); the script hands the node's model declaration to llm-kit's
declaration API (`llm_kit.dispatch.declaration.run`) and reports the result. workflow-kit reuses `llm_kit`, which its
`pyproject.toml` installs into its own venv as `katsoft-llm-kit[config,sdk]`; the
`sdk` extra brings `openai`, which the seam uses internally.

When `--temperature` is omitted, the node leaves it unset on
`llm_kit.completion.types.BackendOptions` (`temperature: Optional[float] =
None`) so the provider's own mode-dependent default applies. When
`--max-tokens` is omitted, the seam's `BackendOptions` default of `4096`
applies. Pass either flag to override its value.

Run the runner with **workflow-kit's own venv python** -- bootstrap provisions it
with `llm_kit` (the `katsoft-llm-kit[config,sdk]` package declared in
`pyproject.toml`, which brings `openai`) and links `bootstrap_lib` onto it
(`shared_lib_imports` names `bootstrap_lib` only). llm-kit is REQUIRED for a model
declaration and for a schema-typed artifact: when it is absent, the runner, the
checker and the compiler refuse (exit 2, or a compile error) with a message that names
the repair, and never fall back to another provider. The API key is resolved the llm-kit way; run
`"${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"/plugins-kit/llm-kit/.venv/bin/llm-kit account set-key`
(Windows: "${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"/plugins-kit/llm-kit/.venv/Scripts/llm-kit.exe account set-key) once to provision it.

```js
// workflow-kit's venv python: has openai + llm_kit (katsoft-llm-kit).
// The caller passes a resolved path, expanded in a shell first (the Workflow
// tool expands nothing in args; under a claudx session CLAUDE_BOOTSTRAP_DATA_ROOT
// is set and selects the redirected venv):
//   "${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"/plugins-kit/workflow-kit/.venv/Scripts/python.exe  (Windows)
//   "${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}"/plugins-kit/workflow-kit/.venv/bin/python          (macOS/Linux)
// args.pluginRoot is workflow-kit's install directory, expanded the same way:
//   "${WORKFLOW_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}"
const venvPy = args.workflowKitVenvPython
const runner = `"${venvPy}" "${args.pluginRoot}/scripts/openrouter_run.py"`

const req = `./.workflow-kit/${args.runId}/req.txt`  // prompt written first (a script node or upstream)
const out = `./.workflow-kit/${args.runId}/gpt.txt`
const r = await wkOpenRouter(runner, {
  // model omitted + cheap:true -> the default entry's 'defaultCheap' model.
  // (Or pass model: 'or-qwen', a transport entry id, or 'or-qwen,or-gpt-mini'
  // to declare more than one. Omit cheap to use the entry's 'default'.)
  cheap: true,
  promptFile: req,
  system: 'You are a terse classifier.',
  out,
  status: `./.workflow-kit/${args.runId}/gpt.status.json`,
}, { label: 'classify', phase: 'Classify' })
```

### Choosing the model

Don't hardcode slugs. llm-kit owns a model **registry** in its
`config.yaml`, resolved through bootstrap's layered config (shipped baseline,
then the user file, then a per-project override; project wins). A node names
registry ENTRIES -- a model declaration, in the one format bootstrap's
plugin-dev `references/model-declaration.md` specifies. `wkOpenRouter`'s `spec`:

- `model: 'or-qwen'` -- one transport entry. The OpenRouter models ship as
  `or-qwen`, `or-gpt-mini` and `or-gemini-lite`; any OpenAI-compatible
  transport entry you declare works the same way.
- `model: 'or-qwen,or-gpt-mini'` -- a declaration of two entries. The first
  usable one runs; a classified halt (auth, rate limit, spent credit or quota)
  moves the node to the next. An id the node cannot dispatch -- a harness entry
  such as `sol` or `opus`, or one the registry does not know -- is skipped
  without comment. When no entry is usable, the node exits 2 and its status
  file itemises every declared id and why it could not run.
- omit `model` -- use the configured default declaration (llm-kit's
  `default_endpoint`), and its `default` model, or `defaultCheap` with
  `cheap: true`. This is the usual choice: pick the *role*, not the slug.
  With no configured `default_endpoint` the node fails before any call;
  declare one in llm-kit's config (below) or name a model with `model:`.
- `model: 'qwen'` (an alias) or `model: 'qwen/qwen3-32b'` (a raw slug) -- not
  an entry id. It resolves to no entry, so the node exits 2 with the itemised
  status. Name the entry instead (`or-qwen`).

Change the entries or the defaults once, in llm-kit's config, and
every openrouter node across every plugin follows (llm-kit keeps the
established `llm-scripting-kit` config directory names):

- user (all projects): `~/.claude/plugins/data/plugins-kit/llm-scripting-kit/config.yaml`
- per-project override: `<project_root>/.local-data/plugins-kit/llm-scripting-kit/config.yaml`
  (it may not set an endpoint's `base_url`, `key_env`, `key_file`, `billing`,
  `frontdoor` or `endpoint`; llm-kit drops those keys with a stderr note, so
  declare them in the user file; from katsoft-llm-kit 1.37.0)

Use it for model diversity (a non-Claude judge in a panel) or a cheaper/faster
model for bulk work. Cost shape: you pay haiku tokens for the executor shim PLUS
the OpenRouter call -- the cost-savings case is weaker than the model-diversity
case (the reply still bypasses context via `$OUT`).

Provisioning:
- `llm_kit` is the `katsoft-llm-kit[config,sdk]` package, declared in
  workflow-kit's `pyproject.toml` with a release range, so bootstrap installs it
  into workflow-kit's venv and the runner imports it directly, with no path
  discovery. Only `bootstrap_lib` is linked onto the venv, through
  `"shared_lib_imports": ["bootstrap_lib"]`.
- `openai` is the `sdk` extra of that package and is listed in
  `venv.check_imports`, so bootstrap verifies it in workflow-kit's venv.

Must read when an openrouter or script node records execution events (--events/--run-id/--unit-id), or when reading its events.jsonl: [execution-events.md](execution-events.md).

Must read when a node PROVIDES a typed artifact (--provides, check_artifact.py, the verdict file): [typed-artifacts.md](typed-artifacts.md).

## Consuming a node's output

A downstream Claude reasoning node reads the payload only when it must reason
over it -- that is where the token cost is paid, once:

```js
const verdict = await agent(
  `Read ${r.path} and summarize the three biggest risks it lists.`,
  { label: 'summarize', phase: 'Reason', schema: SUMMARY_SCHEMA },
)
```

Until then the payload never enters any context. Route earlier nodes on
`r.exit_code` and `r.status`, not on the file body.

## When NOT to use a node strategy

- Bit-exact determinism required -> a haiku agent is in the loop; do it in the
  main loop instead.
- Large data with no downstream LLM consumer -> keep it out of the graph; the
  node only earns its place when a later node is data-dependent on it.
- A one-off deterministic prep step before the workflow -> run it in the main
  loop and pass results via `args`.
