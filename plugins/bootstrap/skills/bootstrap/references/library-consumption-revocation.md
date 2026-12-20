# Library Consumption -- Link Revocation

Detail for the "A link is removed when its declaration is" section of
[library-consumption.md](library-consumption.md); mode numbers refer to its table.

Bootstrap revokes the `.pth` links it wrote once nothing declares them any
more, so dropping a library from `shared_lib_imports` (or a plugin from
publishing it) takes the link away instead of leaving a stale one behind:

- **Plugin venv (mode 1) and `project_venv` (mode 3a).** Every pass, before
  that venv's own check, removes each `<name>.pth` in the venv's site-packages
  whose name the venv's owner no longer declares in `shared_lib_imports`.
  A manifest that drops the key entirely revokes all of its links.
- **Standalone Python (mode 2).** The owner's sync writes
  `_shared_libs/<name>/.owner` (its marketplace and plugin). The standalone
  `<name>.pth` is removed only when that record names a plugin that is
  installed, passes the `requires_bootstrap` gate and no longer lists `<name>`
  in its `shared_libs`. No record, an owner that is gone or an owner manifest
  that cannot be read keeps the link. A pass redirected by
  `CLAUDE_BOOTSTRAP_DATA_ROOT` never touches the machine-wide interpreter.
- **Only bootstrap's own files.** A `.pth` is claimed only when its whole
  content equals what bootstrap writes for the file's own name. A hand-written,
  edited or third-party `.pth` is never read as a candidate and never removed.
- **Visible and bounded.** Each removal is an action entry in the owner's
  `bootstrap.log`. A removal that fails is a `shared_lib` failure.
  Revocation never deletes the published tree under `_shared_libs/<name>/`
  (superseded generations expire on their own 7-day schedule; see
  [mode 3b, "Update"](library-consumption-foreign-interpreter.md#update)), so a
  mode-3b reader that reads the entry directory keeps working.

An older engine does no revocation. A pass whose engine is older than the
release that introduced it leaves undeclared links in place until a newer
engine runs; a plugin that needs the revocation (for example one that
switches a library to a PyPI package) sets `requires_bootstrap` to that
release.
