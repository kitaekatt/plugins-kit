# Execution events

An execution event is one fact about running work: an executor was chosen, a
call started, usage was observed, an attempt ended, a unit finished. A plugin
in this marketplace that records such facts must write them in the one
envelope specified here. An emitting plugin keeps its events in its own store;
the envelope and the event names are shared, and no store or database is.

The audience is a plugin author emitting events, and a reviewer checking a
stream. The validator is `bootstrap_lib.execution_event`; this file specifies
the format it enforces.

The durable wait an `interrupt` event reports is specified in
[interrupt-contract](interrupt-contract.md).

## Envelope

```yaml
schema: plugins-kit.execution-event/v1      # exact literal; or .../v2, .../v3 (see execution-events-revisions.md, "Schema v2", "Schema v3")
seq: 17                                     # int >= 0; bool is refused
identity: {run_id: str, unit_id: str?, attempt_id: str?}
event: dispatch-selected | call-started | usage | result | terminal | <plugin>:<name>
       # v2 also: interrupt; v3 also: interrupt, contract
at: "2026-09-29T20:00:00Z"                  # ISO-8601 UTC, "Z", optional .fff to .ffffff
source: {plugin: str, adapter: str?, model: str?}
payload: {}                                 # JSON-native mapping, <= 16384 bytes serialized
```

Rules, each enforced by `validate_event`:

- **Exactly seven top-level keys.** An unknown or missing key is refused.
- **Absent optional sub-keys are omitted, never null.** `unit_id: null` is
  refused; leave the key out.
- **`schema` must be a revision the module supports** (`SUPPORTED_SCHEMAS`).
  Any other value is refused and the error names it.
- **Identity strings** (`run_id`, `unit_id`, `attempt_id`) are non-empty, at
  most 200 characters, and contain no control characters. `attempt_id`
  requires `unit_id`.
- **`source.plugin`** matches `[a-z][a-z0-9-]*`. `source.adapter` and
  `source.model`, when present, are non-empty strings.
- **`at`** is `YYYY-MM-DDTHH:MM:SSZ`, optionally with 3 to 6 fractional digits
  before the `Z`. It is informational: no consumer sorts by it.
- **`payload`** is a mapping with string keys whose values are JSON-native:
  string, int, finite float, bool, null, list, or mapping. A tuple, a set, NaN,
  infinity, or a non-string key is refused. Its compact, sorted-key, ASCII
  serialization is at most `MAX_PAYLOAD_BYTES` (16384) bytes.
- **The payload carries metadata, never content.** Put status, counts, reasons,
  and identifiers in it; never a prompt, a response body, or model output. The
  size cap is the mechanical guard.

## Vocabulary

The v1 core names:

| Event | Scope | Required payload | Meaning |
| --- | --- | --- | --- |
| `dispatch-selected` | attempt | none | the executor for this attempt was chosen, before invocation |
| `call-started` | attempt | none | execution began; cost or side effects may occur after this point |
| `usage` | attempt | exactly `input_tokens`, `output_tokens`, `cache_hit_tokens`, `total_tokens`; each an int >= 0 or null (null = unknown); at least one non-null | resource usage observed; build the payload with `usage_payload()` |
| `result` | attempt | `status`: non-empty string | the attempt ended; at most one per attempt |
| `terminal` | unit, or run when `unit_id` is absent; `attempt_id` forbidden | `state`: non-empty string | the unit or run reached a terminal state; at most one per unit |

Attempt scope means `unit_id` and `attempt_id` are both present. A core event
may carry payload keys beyond the required ones, except `usage`, whose payload
is exactly the four fields.

**Extensions.** Any other name is `<source.plugin>:<name>`, where the prefix
EQUALS `source.plugin` and the name part matches `[a-z][a-z0-9-]*`. A plugin
extends only its own namespace: `job-kit:run-created` is valid only in an event
whose `source.plugin` is `job-kit`. An unprefixed unknown name, or a prefix
naming another plugin, is refused. An extension may be run-, unit-, or
attempt-scoped. Extensions are never promoted to core names.

**`contract` and `interrupt` are not v1 names.** A v1 event carrying either
is refused with an error saying it is defined by a later schema revision
(`LATER_REVISION_NAMES`). `interrupt` is a v2 name (see
[execution-events-revisions](execution-events-revisions.md), "Schema v2").
`contract` is not a v2 name either; v3 defines it with its own payload rules
(see [execution-events-revisions](execution-events-revisions.md), "Schema v3").
Both describe execution: a contract event is emitted while
a run executes, under its run identity, never for a compile. A compile error
is reported by the compiler itself and needs no event.

## Revisions

Schema v1 (`SCHEMA_V1 = "plugins-kit.execution-event/v1"`) is frozen: its
names and validation rules never change. A later name enters only through a
later revision:

1. a constant such as `SCHEMA_V2 = "plugins-kit.execution-event/v2"`, with the
   name and its payload rules;
2. `SUPPORTED_SCHEMAS` gaining that literal, while `SCHEMA_V1`, its rules, and
   the default of every `schema=` selector stay unchanged;
3. its emitters passing `schema=SCHEMA_V2` to `make_event` or `Emitter`, and
   probing for it as described in
   [execution-events-probe](execution-events-probe.md), "Probing for the module".

A v1 caller never passes `schema=`, so a later revision does not affect it.
A process that holds a module without a later revision refuses an event
written under it at `schema`, naming the revision; it never accepts such an
event under weaker rules.

[execution-events-revisions](execution-events-revisions.md). Must read when emitting or validating a v2 `interrupt` or v3 `contract` event.

## Ordering and identity

- **Ordering group** G = (`source.plugin`, `identity.run_id`,
  `identity.unit_id` or none).
- Within G, `seq` strictly increases in the order the source RECORDED the
  underlying facts: commit order across transactions, insertion order within
  one transaction. `seq` need not be dense. (G, `seq`) is unique and is an
  event's identity for de-duplication.
- A source MAY document a stronger order, for example a `seq` unique and
  recorded-ordered across every unit of a run.
- No order across sources is promised, and `at` is never a sort key.

`validate_stream(events)` validates each event, then refuses:

- a duplicate (G, `seq`);
- a `seq` that does not increase within G, in the given order;
- a second `result` for one attempt;
- a second `terminal` for one unit (or for the run);
- an attempt-scoped event after that unit's `terminal`;
- an `interrupt` event that breaks the lifecycle rules in
  [execution-events-revisions](execution-events-revisions.md), "Schema v2";
- a second `contract` for one artifact of a unit, or a `contract` after that
  unit's `terminal` ([execution-events-revisions](execution-events-revisions.md),
  "Schema v3").

An extension event after a unit's `terminal` is allowed.

## Usage: zero versus unknown

Many providers report 0 for a token count they do not measure, so a 0 is
ambiguous. `usage_payload()` is the one place that ambiguity is resolved; route
every `usage` payload through it.

- An `input_tokens` or `output_tokens` of 0 is kept only when the OTHER
  directional field is non-zero (a provider that reports a split reports both);
  otherwise it becomes null.
- A `cache_hit_tokens` of 0 becomes null, and a `total_tokens` of 0 becomes
  null.
- When all four end up null, the result is `None`: emit no `usage` event.

| Reported (input, output, cache, total) | `usage_payload` result |
| --- | --- |
| (0, 0, 0, 1234): a total-only provider | `{total_tokens: 1234}`, others null |
| (120, 0, 0, 0) | `{input_tokens: 120, output_tokens: 0}`, others null |
| (0, 0, 0, 0) | `None` |

A genuine zero cache hit is therefore reported as unknown. That is deliberate:
the reported value cannot distinguish the two.

[execution-events-api](execution-events-api.md). Must read when calling `make_event`, `Emitter`, a sink or `read_jsonl`.

[execution-events-probe](execution-events-probe.md). Must read when writing a consumer probe for `bootstrap_lib.execution_event`.
