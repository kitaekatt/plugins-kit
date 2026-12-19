# llm-kit architecture: persisted state

Part of [the llm-kit Python package architecture](../llm-kit-architecture.md).

## Persisted-state compatibility

### Credentials, config, and verdict cache

llm-kit preserves all public environment-variable spelling and the historical configuration layers (the fleet file `~/.claude/config/llm-scripting-kit.yaml`, the user and project `config.yaml` files) until old-plugin deletion, and seeds no competing llm-kit configuration layer. CLI_COMMAND is the exception: it names the llm-kit venv and executable.

The three user-scoped files do not follow the legacy locations. They live under `$XDG_CONFIG_HOME/llm-kit/` (fallback `$HOME/.config/llm-kit/`), resolved on every call by `llm_kit.registry.user_paths`: `.env` (user keys; override `LLM_KIT_ENV_FILE`), `model-endpoints.yaml` (override `MODEL_ENDPOINTS_REGISTRY`) and `consent.json` (override `LLM_KIT_CONSENT_FILE`; see "Caller consent"), plus `<project>/.llm-kit/.env` per project. An override names one explicit file and replaces the location. The files the old plugins kept under `~/.claude` (`plugins/data/plugins-kit/llm-scripting-kit/.env`, `config/model-endpoints.yaml`, `plugins/data/plugins-kit/llm-kit/consent.json`) are read only when the neutral file does not exist and are never written; the first write on a machine that holds only a legacy file starts the neutral file from the legacy values. A read creates nothing, and the library opens no path under `~/.claude` for a session under an empty home.

LEGACY_LLM_DATA/usage-verdicts.json remains exactly the legacy single-session pacing cache. The legacy implementation reads one session's dictionary, rewrites the whole file, and uses atomic replacement without an interprocess lock. llm-kit retains those semantics during coexistence:

- Simultaneous writers are last-writer-wins, including writers from different sessions and writers updating different endpoints.
- Atomic replacement prevents torn JSON but does not prevent lost updates.
- A stale snapshot can overwrite an observed OUT_OF_QUOTA verdict with AVAILABLE. pinned_evaluate returns that pinned AVAILABLE verdict without recomputing it.
- While old and new writers coexist, that resurrection can repeatedly select an exhausted endpoint, cause additional failed calls, and defeat session pacing.
- The file is advisory pacing state, not authorization, accounting, reservation, or double-spend prevention.

Barrier-synchronized old/new process tests cover same-session and different-session writers. They assert parseable legacy-shaped output and include stale-AVAILABLE resurrection: one writer records exhaustion, a stale writer restores AVAILABLE, and a subsequent pinned read returns AVAILABLE without recomputation. The test also demonstrates that selection can retry the exhausted endpoint. Tests do not assert merged verdict retention. This cost already exists between legacy processes sharing a session key; the merge changes nothing.

### SQLite compatibility, ownership, and handover

llm-kit preserves job schema 12 as the prefix of its schema-13 job ledger, pipeline schema 10, spend-ledger schema 1, canonical JSON, interrupt documents, DDL, pragma order, and event bytes. Product migration loops stay in jobs and pipeline.execution; spend ledger keeps its one create schema, autocommit, and configurable synchronous value.

llm_kit.jobs is a copy of job-kit whose first twelve migration steps are byte-identical; step 13 is the one deliberate change ("Job ledger schema 13"). It retains job-kit's one-process-per-ledger operating rule without adding detection or enforcement: two active processes on one ledger remain unsupported and undetected, including when one is job-kit and one is llm-kit. Each write verb still uses its existing BEGIN IMMEDIATE transaction, but there is no process-lifetime OS lock, refusal signal, or new ownership protocol. Operational handover stops one process before starting the other. Legacy to llm-kit starts llm-kit against the legacy bytes, which it upgrades to schema 13. Rollback starts the unchanged frozen job-kit against a ledger llm-kit has never opened; against a ledger llm-kit has opened, frozen job-kit refuses ("Job ledger schema 13").

The pipeline execution store keeps its existing ownership model. Many short-lived worker processes use transactional unit claims with expiring leases and monotonically increasing fencing tokens. At most one dispatcher process holds the existing dispatcher lease and fence for a run; a different live holder is refused, expiry or release permits a higher fence, and stale dispatcher or unit fences are rejected. SQLite serializes the short writes. This permits separate pipeline runs and workers to proceed concurrently and adds no job-style ledger lock or new pipeline ownership policy. Old content-pipeline and llm-kit implementations must preserve these schema-10 lease, fence, and transaction semantics.

Compatibility tests preserve the existing concurrency stance and the persisted formats:

- Job-kit and llm-kit same-ledger tests document that concurrent writers are unsupported and undetected; they assert no new lock or refusal contract.
- Old and new pipeline dispatchers for one run: one live lease wins; release or expiry permits takeover with a higher fence.
- Pipeline workers: valid concurrent claims proceed, while stale unit and dispatcher fences refuse mutation.
- Distinct pipeline runs proceed concurrently under their own dispatcher leases.
- llm-kit-to-old rollback resumes new-created nonterminal pipeline records with identical events and terminal state. For job ledgers it is the pinned refusal in "Job ledger schema 13": frozen job-kit refuses a ledger llm-kit has opened.
- Fresh-create and every migration prefix compare sqlite_master, version rows, pragmas, isolation posture, events, interrupts, and canonical JSON.

No schema change is allowed during coexistence beyond the one recorded below. Any other change requires a separate dual-readable format, conversion, ownership, and rollback decision.

### Job ledger schema 13

Decision: the user ruled "(8) llm-kit (unpublished) may change its frozen formats for a per-job timeout and `jobs cancel`" (task-kit dashboard, Increment 3). The ruling is the authority for this one exception to the schema freeze; the user is the only user of every plugin.

- Owner: llm_kit.jobs (`llm_kit.jobs.store`, migration step 13). Frozen job-kit stays at schema 12 and is not changed.
- Format: the job state `cancelled` (terminal) and a fourth interrupt-resolution outcome `cancelled`. Everything else a schema-12 ledger holds is unchanged, and the execution-event schema is unchanged: a cancel writes the existing `result` (status `lost`), `job-kit:continuation-result` and `terminal` (`state: cancelled`, `reason`) events. No `interrupt` event closes a cancelled interrupt, because the event schema's interrupt phases (requested, resolved, rejected, expired) have no cancelled phase.
- Conversion: step 13 rebuilds `interrupt_resolutions` with `CHECK (outcome IN ('answered', 'rejected', 'expired', 'cancelled'))` because SQLite cannot alter a CHECK. It drops the three triggers that name the table, copies every row with its id, drops the old table, renames the new one, and recreates the three triggers byte for byte, all inside the migration's one transaction. A schema-12 ledger upgrades in place on the first verb that opens it through the store (`run`, `resume`, `resolve`, `cancel`, `events`, `gc`); `status` reads through the read-only ledger reader and never migrates.
- Deliberate old-reader refusal: the existing future-schema check (`database schema version 13 is newer than this ... supports (max 12)`) makes frozen job-kit, and any llm-kit older than the schema-13 release, refuse a schema-13 ledger loudly and before it writes anything. This is intended: an older reader cannot represent a `cancelled` job, so it must not open the ledger. A llm-kit-to-job-kit rollback of a job ledger is therefore the refusal, not a resume. The cost is that a ledger llm-kit has opened cannot be handed back to job-kit; the remedy is to keep using llm-kit.
- Ownership: unchanged. `jobs cancel` requires the run process to be stopped already; llm-kit adds no lease, lock or refusal signal to detect a live runner.
- Visible status changes: `counts` in the status payload gains a `cancelled` key, and a run with a cancelled job exits 1 from `run`/`resume` like any job that did not end accepted.
- Tests: katsoft-libs `tests/llm-kit/test_jobs_cancelled_state.py` covers the state, the cancel from every non-terminal state, idempotence, the migration and the refusal; `test_schema_13_changes_only_the_resolution_check` pins the schema-12 prefix and `test_a_reader_built_for_schema_12_refuses_a_schema_13_ledger` pins the old-reader refusal.
