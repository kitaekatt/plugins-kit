# Vacuous checks: Shape 4

Part of [vacuous-checks.md](vacuous-checks.md).

## Shape 4: the check pins a spelling and goes red on a change that broke nothing

The inverse hazard: not a check that cannot fail, but one that fails for a reason
that is not a defect. A check that asserts a hardcoded spelling of the thing it
guards must be edited by every change to that spelling, and the red result names
no regression.

Worked example (2026-10-01). A migration of about 95 command sites from
`${CLAUDE_PLUGIN_ROOT}/scripts/x.py` to `"${<PLUGIN>_ROOT:?...}/scripts/x.py"`
turned four tests red on spelling alone: `test_skill_drift.py` (four assertions
re-typing the launcher literal), `test_skills_kit_tool.py` (an expected literal
and its docstring), `test_scene_layers_launch.py` (an expected substring and its
docstring), and `test_python_invocation_standard.py` (two anchored allowlist
entries whose anchor text the change moved).

The remedy is a hybrid, not a rule to never re-type. `test_skill_drift.py` reads
the launcher string from the generator's own constants, so the interpreter
expression and the `:?` hint are not a second source of truth. It re-types the
two per-kit variable names (`GIT_KIT_ROOT`, `P4_KIT_ROOT`) on purpose: a
regression inside the generator's `_launcher` helper moves the constant and the
rendered output together, so a pure `constant in render` check stays green. That
is Shape 1 again. Derive what is incidental from the producer; re-type only the
property the producer cannot vouch for.

An anchored allowlist entry carries the same hazard. Its anchor is text in the
guarded file, so a change to that file can stale it. The stale anchor firing is
correct -- it caught a real edit -- but choose an anchor for being distinctive
and stable, not merely present.
