# Execution events: schema revisions

The v2 and v3 revisions of the envelope specified in
[execution-events](execution-events.md).

## Schema v2

`SCHEMA_V2 = "plugins-kit.execution-event/v2"` is v1 plus one core name,
`interrupt`: a durable wait for an answer from outside the run. It is frozen
on the same terms as v1.

- **Every v1 name is a v2 name, under the v1 rules.** `CORE_EVENTS_V2` is
  `CORE_EVENTS` plus `interrupt`; `ATTEMPT_SCOPED_V2` is `ATTEMPT_SCOPED` plus
  `interrupt`. `CORE_EVENTS`, `ATTEMPT_SCOPED` and `LATER_REVISION_NAMES` keep
  their v1 values, so a v1 event validates exactly as it does under a v1-only
  module and still refuses `interrupt`.
- **`contract` is not a v2 name.** A v2 event named `contract` is refused with
  "defined by a later schema revision; plugins-kit.execution-event/v2 does not
  accept it".
- **Each event is judged by its own `schema`.** `validate_event` and
  `validate_stream` select the vocabulary and the attempt scope from the
  event's `schema` field.

The `interrupt` event:

| Field | Rule |
| --- | --- |
| scope | attempt: `unit_id` and `attempt_id` required (the attempt that asked) |
| `payload.interrupt_id` | required; non-empty string, at most 200 characters, no control characters |
| `payload.kind` | required; matches `[a-z][a-z0-9-]*` |
| `payload.phase` | required; one of `requested`, `resolved`, `rejected`, `expired` (`INTERRUPT_PHASES`) |
| `payload.expires_at` | optional; an `at`-format UTC timestamp ending in `Z` |
| `payload.continuation_no` | optional; an int >= 0 (bool refused) |

**The payload key set is closed** (`INTERRUPT_PAYLOAD_KEYS`). Any other key is
refused, including `payload`, `request_schema`, `request_payload`, `input`,
`resolution`, and `reason`. The other allowed values are a
pattern-bound name, a closed-set phase, a timestamp, or an int, so no key is
defined for the request, its schema, the answer, or free text. `interrupt_id`
is a bounded string (at most 200 characters, no control characters) that is not
pattern-checked, so keeping free text out of it is the emitter's discipline. An operator's free-text reason for a
rejection belongs in the emitting plugin's own store, and at most in the v1
`terminal` event's payload, where keeping content out is the emitter's
discipline: the validator cannot tell a reason from content there.

`validate_stream` adds four rules for `interrupt` events, keyed by (ordering
group, `attempt_id`, `interrupt_id`):

- the first event for a key has phase `requested`;
- a second `requested` for a key is refused;
- at most one closing phase (`resolved`, `rejected`, `expired`) per key;
- no `interrupt` event for a key follows its close.

`interrupt` is attempt-scoped, so it is also refused after its unit's
`terminal`. An answered wait that continues the work reports through the
emitter's own extension events, since an attempt has at most one `result`.

**A stream may mix v1 and v2 events.** The ordering group does not include
`schema`, so `seq` ordering and (G, `seq`) uniqueness span both revisions. An
emitter that writes `interrupt` under v2 may keep every other event under v1.

## Schema v3

`SCHEMA_V3 = "plugins-kit.execution-event/v3"` is v2 plus one core name,
`contract`: the judgment of one declared artifact of a unit against its
declaration, made while the run executes. It is frozen on the same terms as
v1 and v2.

- **Every v2 name is a v3 name, under the v2 rules.** `CORE_EVENTS_V3` is
  `CORE_EVENTS_V2` plus `contract`; `ATTEMPT_SCOPED_V3` equals
  `ATTEMPT_SCOPED_V2`. `interrupt` keeps its v2 payload and lifecycle rules
  under v3. The v1 and v2 sets keep their values, so v1 and v2 events validate
  exactly as they do under a module without v3, and a v2 event named
  `contract` is still refused with the v2 wording above.
- **Each event is judged by its own `schema`**, as in v2.

The `contract` event:

| Field | Rule |
| --- | --- |
| scope | unit: `unit_id` required, `attempt_id` forbidden (the artifact is judged for the unit, after its attempts) |
| `payload.artifact` | required; the declared artifact name: non-empty string, at most 200 characters, no control characters |
| `payload.kind` | required; one of `schema`, `opaque-file` (`CONTRACT_KINDS`) |
| `payload.verdict` | required; one of `satisfied`, `violated`, `missing` (`CONTRACT_VERDICTS`) |
| `payload.schema_digest` | required when `kind` is `schema`, refused otherwise; 64 lowercase hex characters |
| `payload.error_count` | required when `verdict` is `violated`, refused otherwise; an int >= 1 (bool refused) |

`violated` requires `kind` `schema`: an opaque file has no schema to violate,
so it is `satisfied` or `missing`.

**The payload key set is closed** (`CONTRACT_PAYLOAD_KEYS`). Any other key is
refused, including `errors`, `value`, `payload`, `reason`, and `message`.
The other allowed values are a closed-set word, a digest, or an int, so no key
can carry the artifact's content or its validation errors. `artifact` is a
bounded string (at most 200 characters, no control characters) that is not
pattern-checked, so keeping free text out of it is the emitter's discipline:
the validator cannot tell an artifact name from a sentence. The emitting
plugin keeps the content, the errors, and any pointer into the artifact in its
own store (for example, a verdict file beside the artifact).

`validate_stream` adds two rules for `contract` events, keyed by (ordering
group, `artifact`):

- at most one `contract` event per key;
- no `contract` event after that unit's `terminal`.

An emitter that must also record the unit's `terminal` therefore emits
`contract` first. Distinct artifacts of one unit each get one `contract`.

**A stream may mix v1, v2 and v3 events**, on the same terms as v1 and v2:
the ordering group does not include `schema`. An `Emitter` is bound to one
schema, so a stream written by one `Emitter` with `schema=SCHEMA_V3` is v3
throughout; v3 accepts every v1 and v2 name.
