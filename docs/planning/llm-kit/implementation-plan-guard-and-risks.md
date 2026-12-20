# llm-kit implementation plan: import-direction guard and risks

Part of the [llm-kit implementation plan](implementation-plan.md).

## Import-direction guard

`tests/llm-kit/test_import_graph.py` parses the complete llm-kit tree and reports
source component, target component, import mode, path, and line. It encodes the
signed adjacency set rather than inferred layer numbers. Its only quarantine
exception is a declared `_copy` re-export shim importing its mapped final target;
no final component may import `_copy`. It also classifies
`llm_kit.bootstrap_guard` as CLI-owned startup support and checks its two allowed
consumers. I9 requires `_copy` and every exception for it to be absent.

## Risks and controls

- Copy drift: inventory plus the resync and porting ledgers account for legacy edits before and after a module moves.
- False parity: in-repo depth, root fixtures/helpers, string-target rewrites, and child-process import checks close parent-only false passes.
- Non-copied tests: every file is explicitly legacy-only or deferred-to-I9; no skipped file disappears from the 5,276 denominator.
- Repo-wide path guards: I1 classifies llm-kit paths in all four scanners, including untracked-copy scans and bare-command text checks.
- Persisted-state drift: checked-in DDL/event fixtures and rollback tests compare bytes, not only successful calls.
- Parallel conflict: only disposition ledgers and disjoint final-package leaves run in parallel; maps, shims, manifests, versions, and copy generation are serial joins.
