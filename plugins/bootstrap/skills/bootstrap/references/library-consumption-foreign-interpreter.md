# Library Consumption -- Mode 3b, Foreign-Interpreter Recipe

Detail for the "Mode 3b" section of
[library-consumption.md](library-consumption.md); mode numbers refer to its table.

## The recipe

1. **The owner plugin is installed on the machine.** This mode reads the same
   published location every other mode reads; it does not work if the owning
   plugin has never run a bootstrap pass on that machine.
2. **A fail-soft `sitecustomize.py`** (or an equivalent `PYTHONPATH` shim) is
   added to the project's own interpreter. At import time it lists the
   immediate subdirectories of
   `~/.claude/plugins/data/<marketplace>/_shared_libs/` and inserts each one
   onto `sys.path`. "Fail-soft" is load-bearing: if the directory does not
   exist (owner plugin not installed on this machine, or a machine where
   bootstrap itself is absent), the shim must do nothing and let imports fail
   normally at the call site -- never raise from `sitecustomize.py` itself,
   which would break every Python invocation on that interpreter, not just the
   ones that need the shared library.
3. **The project mirrors the library's third-party dependencies** in its own
   requirements file. A shared lib shares first-party SOURCE only (see mode
   1's cross-reference); this project is not a bootstrap-provisioned venv, so
   nothing installs those dependencies for it automatically.

## Update

Automatic, and this is the point of the recipe: an owner publish re-syncs
`_shared_libs/<name>/` the same way it does for modes 1-2, and the project's own
runtime never has to invoke Claude Code to see the change -- the next process
started on the project's interpreter gets the fresh source. Only the machine's
session-start bootstrap pass has to run at some point to perform that re-sync;
the consuming process does not participate in it.

A process that is already running does NOT pick the change up on its next
`import` statement: CPython caches every imported module in `sys.modules`, so
a module the process already imported stays the old one until the process
exits. What does change under it is the directory itself. With the shim above,
the process resolves `_shared_libs/<name>/<name>/`, which every publish
replaces in place, so a submodule the process imports for the FIRST time after
a publish comes from the new version while the modules it already holds are
the old one -- two versions of one package in one process.

To keep a long-running process on one version, have the shim insert the
current generation instead of the entry directory, falling back to the entry
directory when there is no usable pointer -- the same rule the mode 1-2 `.pth`
applies:

```python
# For each <entry> = ~/.claude/plugins/data/<marketplace>/_shared_libs/<name>
path = entry
try:
    gen = open(os.path.join(entry, ".current"), encoding="utf-8").read().strip()
    candidate = os.path.join(entry, ".generations", gen)
    if gen.isalnum() and os.path.isdir(os.path.join(candidate, name)):
        path = candidate
except OSError:
    pass
sys.path.insert(0, path)
```

A superseded generation is deleted 7 days after it stops being current, so a
process running longer than that can still fail to import a submodule it had
not imported yet.

## Caveats

State these plainly to anyone adopting this mode:

- **No pinning**, same as every other mode -- a project consumer resolves
  whatever version of the owner plugin is installed, with no mechanism to
  hold an older revision.
- **Dependency mirroring can drift.** The project's requirements file is a
  hand-maintained copy of the library's third-party dependency list. If the
  library adds a dependency and the project's copy is not updated in step, the
  import succeeds (first-party source resolves fine) but a call into a
  code path needing the new dependency fails with an ordinary
  `ModuleNotFoundError` -- indistinguishable, from the project's side, from any
  other missing package.
- **A machine where the owner plugin is not installed breaks the import
  outright.** The shim finds nothing under `_shared_libs/` and inserts nothing,
  so the subsequent `import <pkg>` in the project's own code raises
  `ModuleNotFoundError` with no mention of a plugin. The project's own code must
  catch that and emit a point-of-need message naming the plugin to install,
  the same discipline
  [action-triggered-install.md](action-triggered-install.md) describes for a
  skill's own preflight -- a foreign-interpreter consumer gets no help from
  bootstrap's own guarded-import machinery, because that machinery runs inside
  a plugin's own venv, not inside an arbitrary project interpreter.
