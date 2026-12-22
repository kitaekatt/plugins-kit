# Interrupt contract: API and revisions

## API

| Name | Purpose |
| --- | --- |
| `OWNER` | `"bootstrap@plugins-kit"`, for remedy text |
| `CONTRACT_V1`, `SUPPORTED_CONTRACTS` | the frozen contract literal, `"plugins-kit.interrupt-contract/v1"`, and the set of supported revisions (the capability marker; it only grows) |
| `REQUEST_ENVELOPE_V1`, `RESOLUTION_ENVELOPE_V1` | the frozen shared envelope literals |
| `VALIDATOR_MODULE`, `VALIDATOR_SUBSET` | the validator's persisted identity string (not an importable module; Must read when passing a validator: [interrupt-contract](interrupt-contract.md), "Validator") and the subset literal; two strings |
| `REQUEST_KEYS`, `OPTIONAL_REQUEST_KEYS` | the closed request key set |
| `REQUEST_DOCUMENT_LIMIT`, `INPUT_LIMIT`, `KIND_LIMIT`, `EXPIRES_IN_S_MAX`, `REASON_LIMIT` | 131072, 65536, 64, 2147483647, 2000 |
| `OUTCOMES`, `DECISIONS` | the outcome words, and the decision-to-outcome pairs |
| `ContractError` | a `ValueError`; the base of the four classes below |
| `RequestError`, `InputError`, `DecisionError`, `ValidatorError` | a refused request, input (with `.errors`), decision, or validator |
| `check_validator(validator)` | refuse a validator that cannot be held to `VALIDATOR_SUBSET` |
| `canonical_json(value)` | the canonical text of a JSON value |
| `check_request(*, envelope, kind, request_schema, payload, expires_in_s=None, accepted_envelopes, owner, validator)` | validate the fields of one request; returns a dict |
| `check_request_mapping(raw, *, accepted_envelopes, owner, validator)` | closed key set, then `check_request` |
| `parse_request_document(data, *, accepted_envelopes, owner, validator)` | document rules, then `check_request_mapping` |
| `validate_input(request_schema, value, *, validator)` | validate an answer; returns its canonical text |
| `expiry(created_at, expires_in_s)` | when a request lapses, or `None` |
| `lapsed(expires_at, now)` | whether it has lapsed; inclusive |
| `bound_reason(reason)` | the reason as recorded |
| `decision_outcome(decision, *, input=None, reason=None)` | the outcome a decision records |
| `same_resolution(*, stored_outcome, stored_input_json, stored_reason, outcome, input=None, reason=None)` | the replay test |
| `resolution_document(*, resolution_envelope, interrupt_id, kind, outcome, input, payload, resolved_at)` | the canonical resolution document |

## Revisions

`CONTRACT_V1`, both shared envelope literals, and `VALIDATOR_SUBSET` are
frozen: the rules, limits, and message text specified in this file and in the two
contract documents below never change under them.
Must read when you need those rules: [interrupt-contract](interrupt-contract.md) and [interrupt-contract-resolution](interrupt-contract-resolution.md).
 A later rule enters only through a later revision:

1. a constant such as `CONTRACT_V2 = "plugins-kit.interrupt-contract/v2"`,
   with its rules;
2. `SUPPORTED_CONTRACTS` gaining that literal, while `CONTRACT_V1` and its
   rules stay unchanged;
3. a keyword selector on the affected functions that defaults to v1, so a
   caller that passes no selector is unaffected.

This is the procedure [execution-events](execution-events.md) sets for its
schemas ("Revisions"). A process that holds a module without a later revision
finds it missing at its own probe, before any wait is recorded.
