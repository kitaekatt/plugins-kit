# Interrupt contract

A durable interrupt is a healthy wait: running work asks a typed question, its
store records the request, and an answer, a rejection, or a lapse is recorded
once. A plugin in this marketplace that implements such a wait keeps it in its
own store and checks every request and every resolution with the one contract
specified here. The contract is shared; no store, database, or runtime is.

The audience is a plugin author implementing a wait on the plugin's own store,
and a reviewer checking one. The implementation is
`bootstrap_lib.interrupt_contract`; this file specifies the rules it enforces.

## What is shared and what stays in your plugin

Shared, and the same for every store:

- the request's key set, field rules, and limits;
- the canonical JSON form;
- the decision words, the outcome words, and the argument rules;
- input validation against the request's own schema, under one named JSON
  Schema subset;
- the replay test, the expiry arithmetic, and the lapse rule;
- the resolution document's seven keys and its bytes.

Yours, and outside the contract:

- **The store.** Tables, transactions, ids, and which attempt or claim owns a
  request. The module opens no file and no database.
- **How a request arrives.** A file your plugin reads, or a function your
  caller invokes. `parse_request_document` takes bytes; reading them, and
  wording a read failure, is yours.
- **Continuation.** What runs after an answer, and how often.
- **Outcome policy.** What a unit does after a rejection or a lapse: stop,
  return to a claimable state, or anything else. The contract records which
  outcome happened and says nothing about what follows.
- **When a lapse is recorded.** `lapsed` answers whether an interrupt has
  lapsed at a given time. Deciding when to ask, and writing the `expired`
  outcome, is yours.
- **Event phases.** The module has no event function. An `interrupt` event and
  its phases belong to the execution-event vocabulary
  ([execution-events-revisions](execution-events-revisions.md), "Schema v2");
  each store emits the phase for the fact it recorded.
- **Error classes and exit codes** your callers see. Catch the contract's
  errors and raise your own if your callers depend on your class names.

## Request

```yaml
schema: plugins-kit.interrupt-request/v1   # one of the literals the store accepts
kind: approval                             # [a-z][a-z0-9-]*, at most 64 characters
request_schema: {type: object}             # the JSON Schema an answer must satisfy
payload: {target: v1.2.0}                  # what the person answering needs to see
expires_in_s: 3600                         # optional; an int from 1 to 2147483647
```

Rules, each enforced by `check_request`, in this order:

1. **The validator is usable** (see "Validator"). An unusable validator is
   refused with `ValidatorError` before any field is read.
2. **`schema` is one of `accepted_envelopes`**, the literals the calling store
   accepts. Any other value, or a non-string, is refused; the refusal names
   `owner` and the accepted literals.
3. **`kind`** is a string matching `[a-z][a-z0-9-]*`, at most `KIND_LIMIT`
   (64) characters.
4. **`request_schema` and `payload` are JSON objects.**
5. **Both are JSON-native**: string, int, finite float, bool, null, list, or
   object with string keys. A tuple, a set, NaN, infinity, or a non-string key
   is refused, and the refusal names the JSON pointer of the first fault.
6. **`expires_in_s`**, when present, is an int from 1 to `EXPIRES_IN_S_MAX`
   (2147483647). A bool or a float is refused.
7. **`request_schema` is inside the validator's subset**: the contract calls
   `validator.check_schema(request_schema, subset=VALIDATOR_SUBSET)` and
   reports a `ValueError` from it as a refused request.

`check_request` returns a dict with the keys `envelope`, `kind`,
`request_schema`, `payload`, and `expires_in_s`. `request_schema` and
`payload` are canonical deep copies, so the caller may store them without
holding a reference into the request it was given.

`check_request_mapping` takes the request as a mapping with the request's own
keys. **The key set is closed**: exactly `REQUEST_KEYS` (`schema`, `kind`,
`request_schema`, `payload`) plus any of `OPTIONAL_REQUEST_KEYS`
(`expires_in_s`). An unknown or a missing key is refused before any field is
checked.

`parse_request_document` takes the bytes of a request document:

- at most `REQUEST_DOCUMENT_LIMIT` (131072) bytes;
- UTF-8;
- JSON, with `NaN`, `Infinity`, and `-Infinity` refused;
- no key repeated in any object;
- one JSON object at the top level.

It then applies `check_request_mapping`.

## The three per-store inputs

Exactly three values vary between stores. Everything else in this file is the
same for every store.

| Input | Passed to | Meaning |
| --- | --- | --- |
| `owner` | the three request functions | the accepting plugin's name, used only in the refusal of an unaccepted `schema` literal |
| `accepted_envelopes` | the three request functions | the collection of `schema` literals this store accepts for the v1 request shape; a bare string is refused with `TypeError` |
| `resolution_envelope` | `resolution_document` | the one literal this store writes as a resolution document's `schema`; it must match `[a-z][a-z0-9-]*\.interrupt-resolution/v1` |

A store with no literals of its own uses the shared ones:
`REQUEST_ENVELOPE_V1` (`plugins-kit.interrupt-request/v1`) and
`RESOLUTION_ENVELOPE_V1` (`plugins-kit.interrupt-resolution/v1`). A store that
already has frozen literals keeps them and passes them instead; the llm-kit job store's
`job-kit.interrupt-request/v1` is such a literal. Pass fixed literals from
your own module. Do not take any of the three from your caller.

## Validator

The contract validates schemas and answers with a validator the CALLER passes
in. `bootstrap_lib` is stdlib-only and imports no plugin library, so the
module names the validator and imports nothing:

- `VALIDATOR_MODULE` is the string `llm_scripting_kit.completion.json_schema`.
  It is a persisted identity string, not an importable module: no plugin ships a package of that name. The validator module is `llm_kit.schema.json_schema`. Your
  plugin imports that module and passes it as `validator=`.
- `VALIDATOR_SUBSET` is `llm-scripting-kit.json-schema-subset/v1`, the frozen
  JSON Schema subset `CONTRACT_V1` requires.

`check_validator(validator)` refuses, with `ValidatorError`:

- a validator with no `SUPPORTED_SUBSETS` collection (a set, frozenset, tuple,
  or list; a bare string does not count);
- a validator whose `SUPPORTED_SUBSETS` does not contain `VALIDATOR_SUBSET`;
- a validator whose `check_schema` or `validate` is not callable.

The message names the required literal and what the validator advertises.
**Matching signatures are not enough.** A validator that accepts the same
arguments and carries no marker is refused, because nothing says which keyword
set it applies.

Every call the contract makes selects the subset by name:

```python
validator.check_schema(request_schema, subset=VALIDATOR_SUBSET)
validator.validate(request_schema, value, subset=VALIDATOR_SUBSET)
```

So a request accepted under this contract is validated under the same subset
when it is recorded and at every later resolution, whichever validator release
is linked. The contract cannot observe a validator's behaviour beyond its
marker; what the subset means is frozen by the validator's owner.

Must read when your store resolves an interrupt, tests a replay or a lapse, or writes a resolution document: [interrupt-contract-resolution](interrupt-contract-resolution.md).

Should read when you look up a constant, error class or function signature, or when you add a contract revision: [interrupt-contract-api](interrupt-contract-api.md).

Must read when your plugin probes for bootstrap_lib.interrupt_contract or the validator before it records a wait: [interrupt-contract-probe](interrupt-contract-probe.md).
