# Execution events: API and sinks

The `bootstrap_lib.execution_event` names and sinks for the envelope specified
in [execution-events](execution-events.md).

## API

| Name | Purpose |
| --- | --- |
| `OWNER` | `"bootstrap@plugins-kit"`, for remedy text |
| `SCHEMA_V1`, `SUPPORTED_SCHEMAS` | the frozen v1 literal, and the set of supported revisions (the capability marker; it only grows) |
| `SCHEMA_V2` | the frozen v2 literal, `"plugins-kit.execution-event/v2"` |
| `CORE_EVENTS`, `ATTEMPT_SCOPED`, `LATER_REVISION_NAMES` | the v1 vocabulary sets (Must read when you need their members: [execution-events](execution-events.md), "Vocabulary") |
| `CORE_EVENTS_V2`, `ATTEMPT_SCOPED_V2` | the v2 vocabulary sets: the v1 sets plus `interrupt` |
| `INTERRUPT_PHASES`, `INTERRUPT_PAYLOAD_KEYS` | the `interrupt` phases, and its closed payload key set |
| `SCHEMA_V3` | the frozen v3 literal, `"plugins-kit.execution-event/v3"` |
| `CORE_EVENTS_V3`, `ATTEMPT_SCOPED_V3` | the v3 vocabulary sets: the v2 core names plus `contract`, and the v2 attempt-scoped names unchanged |
| `CONTRACT_KINDS`, `CONTRACT_VERDICTS`, `CONTRACT_PAYLOAD_KEYS` | the `contract` kinds and verdicts, and its closed payload key set |
| `MAX_PAYLOAD_BYTES` | 16384 |
| `EventError` | a `ValueError`; `.pointer` is the JSON pointer of the first fault (`"/identity/run_id"`, `"/3/seq"` inside a stream, `""` for the whole value) |
| `utc_timestamp(epoch=None)` | an `at` value from epoch seconds (int, float, or a decimal string such as `str(time.time())`); `None` means now |
| `usage_payload(*, input_tokens=None, output_tokens=None, cache_hit_tokens=None, total_tokens=None)` | the `usage` payload, or `None` |
| `make_event(*, seq, run_id, event, plugin, at=None, unit_id=None, attempt_id=None, adapter=None, model=None, payload=None, schema=SCHEMA_V1)` | build and validate one event; `at` defaults to now, `payload` to `{}` |
| `validate_event(value)` | validate one event; returns a normalized deep copy |
| `validate_stream(events)` | validate a stream; returns a tuple of events |
| `Emitter(plugin, run_id, *, unit_id=None, sinks=(), start_seq=0, schema=SCHEMA_V1)` | a stream bound to one plugin and run |
| `Emitter.emit(event, *, unit_id=None, attempt_id=None, adapter=None, model=None, payload=None, at=None)` | number, record, and return one event |
| `InMemorySink()` | collects events in `.events` |
| `JsonlSink(path, *, mode="create")` | writes one JSON line per event |
| `read_jsonl(path)` | read and validate a JSONL event file |

`Emitter.emit` assigns the next `seq` (starting at `start_seq`) and writes the
event to every sink while holding ONE lock, so each sink receives events in
`seq` order even when several threads emit. `unit_id` passed to `emit`
overrides the bound unit for that event. An invalid event raises `EventError`,
consumes no `seq`, and reaches no sink. An exception raised by a sink
propagates to the caller.

## Sinks

- **`InMemorySink`** appends each event to its `events` list.
- **`JsonlSink`** writes one line per event: sorted keys, compact separators,
  ASCII only, flushed per write. It validates each event before writing it.
  - `mode="create"` (the default) refuses an existing file with
    `FileExistsError`.
  - `mode="truncate"` replaces any existing file when the sink is constructed,
    so the file records its writer's LAST execution.
  - Appending to an earlier stream is not supported: a continued stream would
    hold two `terminal` events for one unit, which `validate_stream` refuses.
  - A file has one writer. Concurrent writers to one file are not supported.
- **`read_jsonl(path)`** validates every line as an event and the whole file
  as one stream. Its `EventError` message starts with the 1-based line number
  of the first fault (`line 2: ...`).

No sink is a database, and no sink is shared between plugins.
