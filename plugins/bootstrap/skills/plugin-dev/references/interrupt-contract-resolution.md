# Interrupt contract: resolution

## Resolving

**Decisions and outcomes.** `DECISIONS` maps the word a resolver names to the
outcome it records: `answer` to `answered`, `reject` to `rejected`. `OUTCOMES`
is `answered`, `rejected`, `expired`; no decision produces `expired`, which a
store records when it finds an interrupt lapsed.

`decision_outcome(decision, *, input=None, reason=None)` returns the outcome
and refuses, with `DecisionError`:

- any other decision word;
- a rejection that carries an input;
- an answer that carries a reason.

**Input validation.** `validate_input(request_schema, value, *, validator)`
returns the canonical JSON text of an accepted answer, which is what a store
records. It raises `InputError`:

- with empty `errors`, when the value is not JSON-native or its canonical text
  is over `INPUT_LIMIT` (65536) bytes; the validator is not called;
- with the validator's `(json_pointer, keyword)` tuples verbatim in `errors`,
  when the value fails the request schema.

**Reason.** `bound_reason(reason)` is `str(reason)` cut to `REASON_LIMIT`
(2000) characters, or `None` for no reason. Record the bounded value.

**Replay.** A resolution is recorded once. A second resolve call is either a
replay of the stored resolution, which changes nothing, or a conflict.
`same_resolution(*, stored_outcome, stored_input_json, stored_reason, outcome,
input=None, reason=None)` is the test:

- the outcomes are equal, and
- for `answered`, the canonical JSON of `input` equals `stored_input_json`;
  otherwise, `bound_reason(reason)` equals `stored_reason`.

Key order does not matter, because both sides are canonical. An input with no
canonical form compares unequal.

**Expiry.** `expiry(created_at, expires_in_s)` is `created_at + expires_in_s`,
or `None` when the request set no expiry. `lapsed(expires_at, now)` is true
when `now >= expires_at`: an interrupt lapses AT its `expires_at`. An
interrupt with no expiry never lapses.

## Resolution document

`resolution_document` returns the canonical JSON text a store hands to the
work that continues after a resolution:

```json
{"input":{"approved":true},"interrupt_id":"7","kind":"approval","outcome":"answered","payload":{"target":"v1.2.0"},"resolved_at":"2026-09-30T10:00:00Z","schema":"plugins-kit.interrupt-resolution/v1"}
```

- **Exactly seven keys**: `schema`, `interrupt_id`, `kind`, `outcome`,
  `input`, `payload`, `resolved_at`.
- `schema` is the store's `resolution_envelope`. A value that is not a v1
  resolution literal is refused with `RequestError`.
- `outcome` is one of `OUTCOMES`; any other value is refused with
  `ContractError`.
- `resolved_at` is given as the recorded epoch and rendered as ISO-8601 UTC
  ending in `Z`, with six fractional digits only when the epoch has a
  fractional part.
- Build it only from recorded values. The same recorded row then gives
  byte-identical text on every call, which is what lets a continuation that
  runs more than once use the document as a stable key.

## Canonical JSON

`canonical_json(value)` is the one text form the contract compares and
records: keys sorted, separators `,` and `:` with no spaces, ASCII only
(non-ASCII characters escaped). Key order does not change the text. Number type does: `1`
and `1.0` give different text, so `same_resolution` treats them as a conflict. NaN and infinity raise `ValueError`.
