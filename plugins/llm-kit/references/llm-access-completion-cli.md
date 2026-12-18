# Completion CLI: `completion complete` and `completion repair-json`

Part of [LLM access: the registry, the completion seam and the CLI](llm-access.md);
`llm-kit` in a command stands for the contract path that document gives under
"Invoking the CLI".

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
usable entry of the pace-ordered list (see `describe` in
[Usage, describe and record-halt](llm-access-usage-and-declarations-cli.md)), and `--model`
overrides the model id of whichever entry is chosen. `resolve` and `complete`
take no `--endpoint` flag; name one entry as `--models NAME`.

`--requirements` (on `describe`, `resolve` and `complete`) takes the capability
requirement mapping (see [Capability requirements](llm-access-capability-requirements.md)) as a JSON file path or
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
