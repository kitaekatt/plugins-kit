# Job options

Optional job-file fields for `llm-kit jobs` ([Durable agent jobs](jobs.md)).

## Options

A job's optional `options` mapping carries `allowed_tools`,
`disallowed_tools`, `effort`, `system_prompt_mode`, `max_tokens`, `temperature`
and `extras` through to the completion seam. `max_tokens` must be at least 1
and `temperature` must be in the range 0 to 2. If omitted, both are unset: no
output cap is chosen by the job, so the transport's own rule applies (see
`completion-seam-contract.md`, "Output cap"), and the endpoint/model default
applies to temperature; set either per job to override. `effort` overrides the reasoning effort the endpoint registry entry
carries: effort is a property of the ENDPOINT, so a job that needs more
deliberation than its endpoint's default says so here, and leaving it unset
emits exactly the argv an existing job file always did. The value must be one the
selected entry's exact model accepts: the Codex and Claude CLI backends hold an
effort to that model's measured menu before dispatch (the `luna` family stops at `max`,
the `sol` family also takes `ultra`), and `llm-kit models catalog` lists the menus.

A job may instead state the effort per declared entry, in a `model_efforts`
mapping beside `models` (a sidecar, so `models` stays the shared declaration
grammar):

```yaml
models: [luna, sonnet]
model_efforts: {luna: high, sonnet: low}
```

When present it must name every declared id and nothing else, and it excludes
`options.effort`. Each attempt runs at the selected entry's effort. An entry
whose adapter delivers no effort is refused before dispatch (the job ends
`unroutable`, naming the entry), and an attempt whose seam reports the effort
dropped fails with `effort_dropped` instead of reaching the contract.

A job may also carry exhaustive `model_requirements` and `model_options`
sidecars beside `models`:

```yaml
models: [harness, transport]
model_requirements:
  harness: {}
  transport: {params: [max_tokens, temperature]}
model_options:
  harness: {}
  transport: {max_tokens: 8192, temperature: 0.2}
```

Each non-empty sidecar must name every declared id exactly once and no other
id. An absent or empty sidecar is unused. An entry's effective mapping is the
job-level mapping merged with that entry's sidecar mapping. The two sources
must be disjoint: setting the same key in both is rejected with an instruction
to state it in one place. `model_options` accepts only `max_tokens`,
`temperature`, `effort` and `extras`; `allowed_tools`, `disallowed_tools` and
`system_prompt_mode` remain job-level. `model_efforts` and any per-model
`effort` are mutually exclusive, and a per-model effort receives the same
pre-dispatch deliverability check as `model_efforts`.

Selection, arming and dispatch use only the chosen entry's effective mappings.
The run-level `disallowed_tools` floor is added to every entry's effective
requirements and unioned into its dispatch options after those options are
chosen. Jobs without these sidecars keep the legacy single-`describe` path and
their durable definition mapping is unchanged.

`workspace` accepts `directory`, `base_ref` and `isolate`; `isolate` defaults
to `false`.

Every path-typed field -- `directory`, `contract.directory`,
`workspace.directory`, `workspace_root` -- resolves relative to the job file's
own directory, so `directory: .` means the job file's directory and job files
need no absolute paths. Paths inside PROMPT text are just text and are not
resolved.

## What a contract receives

The contract command runs in the attempt's workspace with the completion text
on **stdin** and this attempt's identity in the environment: `JOB_KIT_RUN_ID`,
`JOB_KIT_JOB_ID`, `JOB_KIT_ATTEMPT_NO`, `JOB_KIT_ENDPOINT`, `JOB_KIT_BACKEND`,
`JOB_KIT_MODEL`. Three more concern interrupts and are described in
[Durable interrupts](jobs-interrupts.md): `JOB_KIT_INTERRUPT_REQUEST` (where a contract may write a
request), and, on a continuation only, `JOB_KIT_INTERRUPT_ID` and
`JOB_KIT_INTERRUPT_RESOLUTION`. `JOB_KIT_CONTINUATION_NO` accompanies them as a
counter.

Usage counts are nullable: a transport can complete without reporting tokens,
and unknown usage is recorded as unknown rather than as zero.
