# llm-kit migration: consumer contracts and install edges

Part of the [llm-kit migration and freeze plan](migration-plan.md), which holds
the migration rules, freeze, deletion, and increment sequence.

## 2. Consumer inventory and contracts

### awesome-kit

- Move orchestration model discovery, declaration, seat, and harness imports to
  `llm_kit.registry`, `llm_kit.dispatch`, and `llm_kit.adapters`.
- Point orchestration defaults at the llm-kit venv and grouped CLI, including
  `llm-kit models describe` and OpenCode's `llm-kit models resolve` preflight.
- Change the optional shared import and owner/API/CLI wording to llm-kit; update
  fixtures, patch targets, command expectations, and absence/too-old tests.
- Contract: guidance is `DEGRADE`; a requested endpoint dispatch is `REFUSE`
  without a sufficient llm-kit. No legacy backend is selected silently.

### task-kit

- Move `CodexCliBackend` and `BackendOptions` to
  `llm_kit.adapters.codex_backend` and `llm_kit.completion.types`.
- Change the optional shared import, comments, task-review tests, diagnostics,
  packaging, and CI to llm-kit and Python 3.12.
- Contract: the task-review summary-repair unit is `REFUSE`. Absence names the
  llm-kit install command; an insufficient or stale library names the update
  command and minimum owner version. Each affected task is reported failed.

### git-kit and p4-kit

- Move both review runners to `llm_kit.dispatch.review_lane`; change optional
  shared imports and diagnostics.
- Make the shared generator emit the llm-kit venv and
  `llm-kit models describe`, regenerate both review skills and configuration
  references, and align both packages with Python 3.12.
- Update runner, generator-drift, lane-prompt, retry-prose, and runner-drift tests.
- Contract: agent review is `DEGRADE`; an endpoint lane without a sufficient
  llm-kit is `REFUSE`.

### skills-kit

- Change the md-domain job emitter from the job-kit manifest, executable, probe,
  and command to llm-kit and `llm-kit jobs run`.
- Update lane defaults, owner wording, manifest, packaging, CI, and emitter tests.
- Contract: ordinary md-domain use is `DEGRADE`; unattended job emission is
  `REFUSE` without a sufficient, provisioned llm-kit.

### workflow-kit

- Move declaration, completion, registry, schema, and dispatch imports to final
  llm-kit components.
- Point the automatic provider, shared import, probes, examples, docs, generated
  material, and tests at llm-kit; align packaging and CI with Python 3.12.
- Contract: llm-kit is `REQUIRED` and automatically installed for endpoint/model declarations and schema-typed artifacts. A provisioning gap or insufficient version is `REFUSE` at that boundary.

### yaml-data-editor-kit

- Move dispatch modules to final `llm_kit.pipeline`, `llm_kit.scaffold`,
  registry, and dispatch components.
- Point the automatic provider and both legacy shared imports at llm-kit; update
  probes, description, docs, generated HTML, tests, packaging, and CI.
- Contract: dispatch is `REQUIRED`; absence, insufficient version, or provisioning failure is `REFUSE`. The plugin stays dev-only absent separate publication authority.

### Bootstrap ownership and non-consumers

- Keep both libraries in `bootstrap_lib.engine._FIRST_PARTY_LIBS` through
  coexistence. Remove `llm_scripting_kit` only at deletion.
- Preserve interrupt validator and schema-subset protocol identities while old
  persisted records can exist; final code uses `llm_kit.schema.json_schema`.
- bootstrap owns provisioning contracts and allowlists, not a runtime consumer
  migration.
- secrets-kit, claude-ui-kit, and `p4kit_vcs` contain comments, docstrings, or
  examples only. Update standing ownership wording where needed.

## 3. Install edges and dependency declarations

| Consumer | Existing policy kept | Migration |
|---|---|---|
| awesome-kit | Optional | Optional shared import becomes `llm_kit`. |
| task-kit | Optional | Optional shared import and comment become `llm_kit`. |
| git-kit, p4-kit | Optional | Optional shared import becomes `llm_kit`. |
| skills-kit | Optional | Optional job capability points at llm-kit. |
| workflow-kit | Automatic, REQUIRED | Automatic provider and shared import become llm-kit/`llm_kit`; align probes. |
| yaml-data-editor-kit | Automatic, REQUIRED | Automatic provider becomes llm-kit; legacy imports collapse to `llm_kit`; align probes. |

Preserve existing `.claude-plugin/plugin.json` dependency arrays. awesome-kit
keeps bootstrap plus skills-kit, task-kit keeps bootstrap plus skills-kit plus
awesome-kit, and the other inventoried consumers keep bootstrap.

Run `tests/bootstrap/test_dependency_completeness.py` in every consumer increment.
