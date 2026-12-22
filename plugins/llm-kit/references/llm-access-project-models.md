# Project model file, `models catalog` and protocol 2

Part of [LLM access: the registry, the completion seam and the CLI](llm-access.md);
`llm-kit` in a command stands for the contract path that document gives under
"Invoking the CLI".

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
installs only `katsoft-llm-kit` can run it.
Must read when writing such a request, for its keys, refusal kinds, exit codes and result
document: [completion-protocol-2.md](completion-protocol-2.md) ("Protocol 2 selects from the project model file").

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
