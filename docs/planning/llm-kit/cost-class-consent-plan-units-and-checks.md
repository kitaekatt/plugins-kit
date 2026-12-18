# llm-kit cost classes and per-machine consent (S1) -- units and checks

Part of [cost-class-consent-plan.md](cost-class-consent-plan.md).

### Units

| Unit | Files owned | Order |
|---|---|---|
| U0 scaffold | stubs with final signatures and constants in `registry/cost.py`, `registry/consent.py`, `adapters/harness_auth.py` (bodies raise `NotImplementedError`) | first, small |
| U1 classifier | `registry/cost.py`, `frontdoor/acceptance.py`, `tests/llm-kit/test_cost_class.py` | after U0 |
| U1b auth probes | `adapters/harness_auth.py`, `tests/llm-kit/test_harness_auth.py` | after U0 |
| U2 consent | `registry/consent.py`, `tests/llm-kit/test_consent.py` | after U0 |
| U3 filter | `dispatch/declaration.py`, `cli/models.py`, `tests/llm-kit/test_allow_filter.py` | after U0; tests inject `harness_auth` and stub `classify` until U1 lands; final run after U1 |
| U4 CLI | `cli/consent.py`, `cli/__init__.py`, `tests/llm-kit/test_cli_consent.py`, `tests/llm-kit/test_cli_groups.py` (pins `GROUPS` at :105) | after U0; final run after U2 |
| U5 release | `plugin.json`, `pyproject.toml`, `plugins/llm-kit/CLAUDE.md`, `README.md` | last |

After U0, units U1, U1b, U2, U3 and U4 can run in parallel, and no two own the same file. The plan adds no import edges (adapters->registry, dispatch->adapters and registry, frontdoor->registry, cli->all are already allowed).

### Checks, each shown to fail by a stated revert
- **C1** `test_cost_class::test_harness_requires_subscription`: claude or codex with METERED or UNKNOWN auth, or with no auth key, is spend. Revert: default a harness to usage.
- **C2** `::test_harness_name_case`: `"Codex"` with SUBSCRIPTION is usage. Revert: drop `.lower()`.
- **C3** `::test_frontdoor_all_tiers` (entry declared unmetered, one tier with no billing) and `::test_frontdoor_no_tiers_is_spend`. Revert: use the entry's own billing, or default to free.
- **C4** `::test_none_entry_and_unknown_kind_spend`. Revert: classify `None` as a transport.
- **C5** `::test_divert_vars_match_claude_bg`. Revert: add a name to one of the two tuples.
- **C6** `::test_is_paid_delegates`: spy on `is_unmetered`. Revert: inline the rule again.
- **C7** `test_harness_auth::test_claude_divert_var`, `::test_claude_empty_var_ignored`, `::test_claude_status_console_is_metered`, `::test_claude_status_failure_unknown` (injected runner). Revert: skip the env check, use `name in env`, or default to SUBSCRIPTION.
- **C8** `::test_codex_chatgpt_is_subscription`, `::test_codex_env_key_metered`, `::test_codex_auth_mode_apikey_metered`, `::test_codex_provider_override_metered`, `::test_codex_missing_auth_unknown`, `::test_codex_home_honored` (fixtures in a tmp `CODEX_HOME`). Each one reverts its own clause.
- **C9** `::test_reasons_hold_no_secret` (fixture token string never appears in a reason). Revert: include the value in the reason.
- **C10** `test_consent::test_absent_free_only_with_note`, `::test_non_bool_fails_closed`, `::test_decode_error_free_only`. Revert: default to True, use `bool(value)`, or let the exception escape.
- **C11** `::test_path_resolved_per_call` (HOME changed after import). Revert: a module-level constant.
- **C12** `::test_save_atomic`: spy on `Path.replace` and assert a single call to the target; inject a failure before the replace and assert the old content survives. Revert: write straight to the target.
- **C13** `::test_save_error_propagates`. Revert: swallow `OSError`.
- **C14** `test_allow_filter::test_switched_off_shown`: exact render line and JSON containing `cost_class`. Revert: leave the entry out of `switched_off`.
- **C15** `::test_allow_none_byte_identical`: exact `render()`, `to_json()`, floor `to_json()` and `str(exc)` against literals captured before the change, with spies proving that neither `classify` nor any probe is called. Revert: always classify, or always emit the keys.
- **C16** `::test_run_generator_allow_survives_retry`: a generator `allow`, the first attempt halts with a quota error, and the second `describe` still filters. Revert: drop the normalization.
- **C17** `::test_run_floors_all_switched_off` (no backend call). Revert: have `run` drop `allow`.
- **C18** `::test_switched_off_not_probed`: `check_many` spy. Revert: move the check after probing.
- **C19** `test_cli_consent::test_set_partial_preserves_other`, `::test_show_json_absent`. Revert: write unspecified flags as False.
- **C20** existing `test_import_graph.py`. Revert: import `claude_bg` or `adapters` from `registry/cost.py`; it must go red.
