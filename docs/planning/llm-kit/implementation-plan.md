# llm-kit implementation plan

Date: 2026-10-16

## Summary

- Build sequencing option A from `docs/reference/llm-kit-architecture.md` without reopening its 14 signed decisions.
- Make plugin-code and test changes in `$DEVROOT/plugins-kit2`; keep this plan and task records in their owning checkouts.
- Keep llm-kit private with `"published": false` through the stability gate.
- Generate one serial quarantined copy after three parallel per-suite test-disposition ledgers reconcile all 5,276 tests.
- Reuse eligible legacy tests from an ignored in-repo mirror that preserves repository-relative paths, fixtures, helpers, and child-process import isolation.
- Land the exact import-direction guard before restructuring, including the CLI-owned top-level bootstrap guard, and prove that it fails.
- Repoint tests and patch targets to moved code at every increment so parity failures do not accumulate until final composition.
- Compare normalized legacy and llm-kit failure sets; do not require a green legacy baseline.
- Finish with final packages, CLI, launchers, registrations, rollback tests, and no private copy.
- Stop before publication, consumer migration, freeze releases, or deletion.

## Contract and execution root

The contract is `docs/reference/llm-kit-architecture.md` at revision 5,
commit `9b467783`, signed 2026-10-16. The target is a locally testable,
dev-only llm-kit whose final namespace and behavior pass the stability gate.
The old plugins remain unchanged and independently functional.

Every implementation, resync, and validation command in this plan runs as:

```bash
cd "$DEVROOT/plugins-kit2" && <command>
```

All paths below are repository-relative to that checkout. Documentation and task
records remain in their owning checkouts. No command in this plan changes the
branch or creates a worktree.

In this document, `path/**` grants one serial increment or parallel leaf
exclusive ownership of every descendant. Brace groups enumerate literal paths;
they are not shell syntax. A parallel leaf may not edit a join-only path. Each
joined increment bumps llm-kit's versions together in:

- `plugins/llm-kit/.claude-plugin/plugin.json`
- `plugins/llm-kit/pyproject.toml`

No plugin `uv.lock` is created or committed. The top-level
`llm_kit.bootstrap_guard` is copied byte-for-byte from
`plugins/bootstrap/bootstrap_lib/bootstrap_guard.py` and classified as
CLI-owned startup support. No other top-level implementation module is exempt
from the component graph.

For I3-I8, the serial join owns the moved source under `_copy`,
`tests/llm-kit/repoint-map.json`, and `tests/llm-kit/porting-ledger.json`.
Each moved `_copy` module becomes a generated re-export shim of its final target;
the map rewrites imports, loader strings, and `patch`/`setattr` targets to the
final name in the same join. The affected re-pointed suite must pass for that
increment to complete. Parallel leaves never edit these migration join paths.

## Premise checks

Must read when changing the publication hold, the private namespace mappings or the test-reuse mirror: [Premise checks P1-P3](implementation-plan-premises.md).

### Do-not-touch list

- Do not change `katsoft_contracts.interrupt_contract` `VALIDATOR_MODULE`
  (katsoft-libs
  `packages/katsoft-contracts/src/katsoft_contracts/interrupt_contract.py:58`;
  aliased here by `plugins/bootstrap/bootstrap_lib/interrupt_contract.py`);
  the legacy `VALIDATOR_MODULE` stays frozen. llm-kit adds its own validator
  probe in `llm_kit.execution`.
- Do not change `llm-scripting-kit.json-schema-subset/v1`, interrupt envelope
  names, execution-event schemas, event names, or canonical JSON spelling.
- Preserve legacy credential/config environment names, precedence, and paths,
  including `MODEL_ENDPOINTS_REGISTRY`, `OPENROUTER_API_KEY`,
  `LLM_SCRIPTING_KIT_USAGE_SESSION`, the llm-scripting-kit config/data roots,
  and `usage-verdicts.json`. The signed exception is the llm-kit CLI command.
- Preserve job schema 12, pipeline schema 10, spend-ledger schema 1, every DDL
  statement, migration prefix, pragma order, and isolation posture.
- Do not rewrite `bootstrap_lib` or third-party module identities such as
  `mlx_lm.server`.
- Do not edit the three old plugin trees. Human-facing old names in the copy
  change only through a named final-interface test, never through bulk replace.
- Do not modify any vendored `bootstrap_guard.py`; copy the canonical bytes.

## Ordered increments

Must read when starting, joining or checking any increment I1-I9 (paths, fixed interface, check C1-C9 and its prove-red step): [Ordered increments](implementation-plan-increments.md). Every command runs as cd "$DEVROOT/plugins-kit2" && <command>.

## Differential parity and resync method

1. Capture each legacy suite's normalized node-id failure set, including failure type and stable message. `tests/content-pipeline-kit/test_version_matches_plugin_json.py` is an expected baseline failure because `content_pipeline/__init__.py:26` is `0.36.0` while `plugin.json:3` is `0.36.2`.
2. Run only disposition=`rewrite` sources through the in-repo mirror in a separate process. `sitecustomize.py` rejects legacy import roots in that process and every child process.
3. Compare old and re-pointed failure sets after explicit ledger differences. Unexpected added or removed failures fail the differential; legacy green is not a precondition.
4. Apply identical call vectors to old and llm-kit APIs and compare values, exceptions, warnings, writes, and injected-call arguments. Identity-only differences require a named fixture.
5. Compare every job, pipeline, and spend migration prefix, DDL, version row, pragma, isolation mode, event, interrupt, terminal state, and canonical JSON byte.
6. Run mixed legacy/llm-kit dispatch, takeover, stale-fence, verdict-writer, CLI, resumable-record, and registration rollback cases. Normalize only the executable token where usage text necessarily names `llm-kit`.
7. Recreate the generated copy and mirror with `cd "$DEVROOT/plugins-kit2" && uv run python scripts/llm_kit_repoint.py sync`. The command refreshes unmoved modules, hashes, mirrors, and collection counts; it refuses unexplained drift in a moved module.
8. Record every legacy edit made after its module moved in `tests/llm-kit/porting-ledger.json` with legacy path, legacy commit, final target, porting disposition, and validating test. Inventory remains red until the edit is ported or explicitly rejected with evidence.

## Import-direction guard and risks

Should read when editing tests/llm-kit/test_import_graph.py or reviewing a control for copy drift, false parity or parallel conflict: [Import-direction guard and risks](implementation-plan-guard-and-risks.md).

## Not covered by this plan

- Flipping llm-kit to `published: true` or generating its marketplace entry.
- Running `scripts/publish.py` or any other publish action.
- Migrating awesome-kit, git-kit, p4-kit, workflow-kit,
  yaml-data-editor-kit, skills-kit, external customers, launch flags, or
  maintained resumable references.
- Raising consumer Python declarations and CI matrices.
- Version-bumping or editing the three old plugins for their freeze releases.
- Starting the two-minor-version freeze clock or deleting any old plugin.

Stopping after I9 is informed: llm-kit is stable and locally verified, remains
structurally unable to ship, and leaves every consumer and old registration on
its pre-merge implementation.

## User decisions needed

None for I1-I9. After I9, the user must separately declare llm-kit stable and
authorize publication before `published` changes or publish tooling runs.

## Design defects found

Should read when revisiting the jobs pool vs run_graph unification or the frontdoor factory injection: [Design defects found](implementation-plan-design-defects.md).

