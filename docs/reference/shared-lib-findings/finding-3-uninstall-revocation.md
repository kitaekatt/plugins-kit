## Finding 3: uninstall revokes nothing

**Confirmed. Links are fixed in bootstrap 0.159.0; published trees stay open.**

Status at 0.159.0. Bootstrap revokes the `.pth` links it wrote when the
declaration that justified them is gone: a plugin venv or `project_venv`
link whose name its owner no longer declares in `shared_lib_imports`
(removed before that venv's check), and a standalone-interpreter link whose
recorded owner (`_shared_libs/<name>/.owner`, written by the owner's sync) is
installed and no longer publishes the library. Only a `.pth` whose content
equals bootstrap's own `pth_line` output for its file name is ever removed,
and each removal is a logged action entry (`shared_lib.py`:
`revoke_undeclared_links`, `parse_pth_entry_dir`; `engine.py`:
`_phase_revoke_shared_lib_links`, `_revoke_standalone_links`). Tests:
`TestRevocation`, `TestPthOwnership`, `TestStandaloneRevocation` in
`tests/bootstrap/test_shared_lib.py`. NOT fixed: uninstalling or disabling
the owner still removes nothing (an owner that is not installed keeps its
standalone link, by design), and no published tree under `_shared_libs/` is
ever deleted. The claim below is the original record of the defect and still
describes those two remaining gaps.

`shared_lib.py` has no function that deletes a published package tree, a
`.src.sha256` hash file, or a `.pth` link. The only `shutil.rmtree` calls in
the module clean up a publish's own staging directory or swap backup
(`stage_root`, `backup` in `sync_shared_lib` / `_swap_directory`), not the
installed artifacts. `engine.py` has no phase, hook, or code path that fires on
a plugin being uninstalled or disabled -- bootstrap only runs at SessionStart to
provision; nothing in this codebase participates in Claude Code's own plugin
uninstall.

Consequence: after the owning plugin is uninstalled or disabled,
`_shared_libs/<name>/<name>/` and its `.src.sha256` stay on disk exactly as
published, and every `.pth` that was ever written for it -- the standalone
interpreter's site-packages, and every consuming plugin's own venv -- keeps
resolving, because nothing removes them. A consumer that still declares
`shared_lib_imports: ["<name>"]` keeps importing successfully from a package
whose owner is gone, with no signal anywhere that this happened. The only way
this state changes is a later publish overwriting the same name (from the same
or a different owner) or a human deleting the directory by hand -- and manual
deletion of bootstrap-managed state is exactly the hand-repair anti-pattern
root `CLAUDE.md`'s "Anti-pattern: repairing a wedged machine by hand" section
warns against.
