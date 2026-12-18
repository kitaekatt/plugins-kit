# Output contracts

Part of [LLM access: the registry, the completion seam and the CLI](llm-access.md);
`llm-kit` in a command stands for the contract path that document gives under
"Invoking the CLI".

### Output contracts

A caller that needs a structured answer declares an
`llm_kit.completion.contract.OutputContract(id, policy, schema)` on
`BackendOptions.output_contract` instead of sending a per-transport schema key.
The policy is `native-required` (the schema must reach the target through a
first-class schema channel), `validated-result` (any advertised channel, answer
checked), or `text-only` (an explicit declaration that the answer is text). The
schema is a stdlib JSON Schema subset; a keyword outside it (`pattern`,
`oneOf`, `format`, ...) is refused when the contract is built.

- `codex-cli` delivers the schema natively (`--output-schema`) and lists all
  three policies, but accepts only OpenAI strict-mode schemas
  (`additionalProperties` false and every property in `required`, at every
  object level); anything else is refused before it spawns.
- `claude-cli` delivers the schema natively (`--json-schema`), reads the
  answer from the envelope's `structured_output` field, and lists all three
  policies. It accepts any schema in the stdlib subset.
- `openai-compat` and `opencode-cli` append an exact schema instruction to the
  system text, list `validated-result` and `text-only`, and never
  `native-required`. `openai-compat` sends no `response_format`.
- `contract_requirements(contract)` gives the selection requirement, and
  `declaration.run` applies it before choosing a model, so an entry that cannot
  satisfy the policy is skipped.
- A `completed` call means the answer satisfies the contract:
  `response.structured` is the validated object. A structural failure raises
  `OutputContractViolation`, whose `response` holds the raw text, usage and
  report; `evaluate_output(contract, text)` runs the same check standalone. The
  `complete` verb reports a violation as a failed envelope with the same
  response.
- Before a schema contract judges an answer that is not JSON, `finalize_contract`
  repairs its structure once (`llm_kit.schema.json_repair`), only when exactly one
  repaired document fits; `response.text` stays raw and the report carries
  `repaired`, `repair_edits` and `repair_note`. The rules are in
  [completion-seam-contract.md](completion-seam-contract.md)
  ("Structural JSON repair").
- Sending `extras.output_schema` or `extras.response_format` beside a contract
  is refused.

Domain validity beyond the schema stays with the caller. Details:
[completion-seam-contract.md](completion-seam-contract.md).
