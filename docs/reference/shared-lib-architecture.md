# Shared-lib architecture: review findings

Six findings about bootstrap's `shared_libs` mechanism (declared in a plugin's
`bootstrap.json`, implemented in `plugins/bootstrap/bootstrap_lib/shared_lib.py`
and driven by `_phase_shared_libs` in `plugins/bootstrap/bootstrap_lib/engine.py`).
Each was reviewed against the code at `dev` HEAD on 2026-09-20 and is recorded
here so it survives outside the session transcript that found it. Four were
open as of bootstrap 0.159.0; Finding 2 was fixed in bootstrap 0.123.0 on 2026-09-20 and
Finding 5 in bootstrap 0.140.0 on 2026-10-01, and both are kept here for the
record. Finding 3 is partly fixed in bootstrap 0.159.0 (links are revoked;
published trees and owner uninstall are not). Being named in this document fixes nothing -- read each finding's own
status line.

Each finding's claim is a verbatim copy of a task plan's record, apart from the
fix write-ups added under Findings 2 and 5 when they were closed; the original
reviewer notes were written to a session scratchpad that no longer exists, so
this document -- and the source citations added while writing it -- is the only
surviving record of the underlying claims.

This belongs in `docs/reference/`, not in
`plugins/bootstrap/skills/bootstrap/references/`, because it is maintainer
material: nobody who is not developing this repository reads it. Root
`CLAUDE.md` states the boundary ("That rule applies to documents a SKILL's
readers need. It stops at the plugin boundary").

## Scope: what 0.121.0 already fixed, and what this document is not

Commit `b23ff3c8` (bootstrap 0.121.0, 2026-09-20) fixed a separate, already-
closed defect in the same file: a pass run under `CLAUDE_BOOTSTRAP_DATA_ROOT`
(the `claudx` / `claude_plugin_test.py` test harness) was writing the owner-
phase standalone broadcast into the real, machine-wide standalone interpreter's
site-packages -- pointing a durable file at a disposable test data root. That
fix added the `CLAUDE_BOOTSTRAP_DATA_ROOT` gate around the broadcast, made the
`.pth` write atomic (`write_atomic`), and made `claude_plugin_test.py --print`
side-effect-free. All three were in place at the 2026-09-20 review.

The six findings below are unrelated defects in the same mechanism. Four were
open as of bootstrap 0.159.0; Findings 2 and 5 are closed, and each closed section records what
the fix does. Do not re-open or re-fix the `CLAUDE_BOOTSTRAP_DATA_ROOT` gate,
the atomic write, `--print`, Finding 2, or Finding 5 on the strength of
anything in this document -- those are closed. The other four were open as of bootstrap 0.159.0.

## Findings

Finding 1 (open): two marketplaces publishing one package name collide in the standalone broadcast. [Finding 1](shared-lib-findings/finding-1-standalone-broadcast-collision.md). Must read when changing the owner-phase standalone broadcast in `_phase_shared_libs` or `find_standalone_python`.

Finding 2 (fixed in bootstrap 0.123.0): a failed import verification left the new link installed. [Finding 2](shared-lib-findings/finding-2-verify-after-write.md). Search when tracing `link_shared_lib` rollback or `TestLinkRollback`.

Finding 3 (links fixed in bootstrap 0.159.0; owner uninstall and published trees open): uninstall revokes nothing. [Finding 3](shared-lib-findings/finding-3-uninstall-revocation.md). Must read when changing shared-lib revocation or uninstall handling.

Finding 4 (open): the published copy carries no version marker. [Finding 4](shared-lib-findings/finding-4-no-version-marker.md). Must read when adding version information to `sync_shared_lib` publishes.

Finding 5 (fixed in bootstrap 0.140.0): "picks up fresh source on its next import" was misleading. [Finding 5](shared-lib-findings/finding-5-sys-modules-staleness.md). Search when tracing `.generations/` / `.current` pointer behavior or `TestRunningProcessKeepsItsGeneration`.

Finding 6 (open): `find_standalone_python` duplicates `interpreter_env.standalone_python` with a different POSIX path. [Finding 6](shared-lib-findings/finding-6-duplicated-standalone-path.md). Must read when changing standalone-interpreter path resolution.

## Sources read

- `plugins/bootstrap/bootstrap_lib/shared_lib.py` -- `link_shared_lib`,
  `sync_shared_lib`, `find_standalone_python`, `_swap_directory`, `_hash_tree`.
- `plugins/bootstrap/bootstrap_lib/engine.py` -- `_phase_shared_libs`,
  `_shared_lib_convergence_sweep`, `_plugin_data_dir`, `_SharedLibLinkLog`
  (read-only; owned by another unit for edits).
- `plugins/bootstrap/bootstrap_lib/interpreter_env.py` -- `standalone_python`,
  `STANDALONE_DIR_REL`.
- `plugins/bootstrap/skills/bootstrap/references/library-consumption.md`
  (read-only).
- `tests/bootstrap/test_shared_lib.py` -- confirms no test exercises
  `find_standalone_python()` against real output.
- `git show b23ff3c8` -- the 0.121.0 fix this document's scope boundary
  excludes.
