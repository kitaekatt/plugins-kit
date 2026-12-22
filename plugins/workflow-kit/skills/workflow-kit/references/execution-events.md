# Execution events

An openrouter node can record what its call did as a JSONL stream of
execution events, in the `plugins-kit.execution-event/v1` format that
bootstrap's plugin-dev `references/execution-events.md` specifies. Pass
`events`, `runId` and `unitId` in `wkOpenRouter`'s `spec`; the runner gets
`--events <path> --run-id <id> --unit-id <id>`. `--events` without both ids
is a usage error (exit 2).

- Every event has `source.plugin` `workflow-kit` and the given run and unit
  ids. Per attempt, the stream holds `dispatch-selected`, `call-started`,
  `usage` (when the provider reported token counts) and `result`. One
  `terminal` closes the node. llm-kit emits these through
  `run(..., observer=...)`.
- The file records the node's last execution that passed its checks: such a
  re-run replaces it, as it replaces `$OUT`. A refused re-run (exit 2) of a
  node that provides nothing leaves the previous stream in place.
- The runner creates the file's parent directory, so a fresh run with no
  `./.workflow-kit/<runId>/` directory works.
- Before any model call, the runner checks that `llm_kit` is importable and
  that bootstrap_lib has `execution_event` with the v1 schema and the
  `Emitter`/`JsonlSink` calls it makes. An absent `llm_kit`, or an absent or
  too-old bootstrap_lib, exits 2 with the command that repairs it, and creates
  no file or directory. The runner does not check that `declaration.run` takes
  `observer`; the `katsoft-llm-kit` release range in workflow-kit's
  `pyproject.toml` guarantees it.

A compiled `.workflow.yaml` sets all three for every openrouter node (see
`workflow-yaml.md`). A hand-written script that omits `events` records none.

A node that also PROVIDES a typed artifact (see typed-artifacts.md) records
its judgment in its stream as one `contract` event, and writes the whole
stream in the `plugins-kit.execution-event/v3` format (v3 accepts every v1
event unchanged). A node that provides nothing keeps the v1 stream.

- The `contract` payload is `artifact`, `kind`, `verdict`, `schema_digest`
  (kind `schema` only) and `error_count` (verdict `violated` only). It never
  holds a payload value, an error pointer or free text; those stay in the
  verdict file.
- The `contract` event always comes before the node's `terminal`. If the call
  never started (for example, the default declaration did not resolve), the
  stream holds only the `contract` event. If no entry was usable, it holds
  `contract` (`missing`) and then `terminal` `unroutable`.
- Each execution that passes its checks attempts exactly one `contract`
  event. If the events file cannot be written, the event is not in the
  stream, the error goes to stderr, and the node exits non-zero.
- For each execution whose arguments parse, the previous events file is
  removed together with the previous verdict, before any check. A refused
  execution (exit 2) therefore leaves no stream. A node that provides
  nothing does not remove it.
- The check before the call asks bootstrap_lib for v3. A bootstrap that
  supports v1 but not v3 gets its own message, which names bootstrap 0.137.0.
- A script provider records the same `contract` event: give
  `scripts/check_artifact.py` the flags `--events <path> --run-id <id>
  --unit-id <id>` (with `wkScriptProvided`, set `events`, `runId` and
  `unitId` in its `check`). Its stream holds only that event and no
  `terminal`, because the checker judges the artifact but does not run the
  node's command. A compiled `.workflow.yaml` uses the openrouter node's path
  and unit id: `<step>[.<i>].events.jsonl`, unit `<step>` (`<step>-<i>` under
  `for_each`).
