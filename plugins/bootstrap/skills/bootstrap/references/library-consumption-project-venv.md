# Library Consumption -- Mode 3a, Project Venv That Bootstrap Owns

Detail for the "Mode 3a" section of
[library-consumption.md](library-consumption.md); mode numbers and section names refer to that document.

The shape: a project declares `project_venv` in a layered manifest
(`~/.claude/bootstrap.json` or `<project>/.claude/bootstrap.json`), so bootstrap
creates and syncs the project's own `.venv` from the project's `pyproject.toml`.
Because bootstrap owns that venv, it can wire shared libraries into it. The
project lists them under `project_venv.shared_lib_imports`:

```json
{
  "project_venv": {
    "shared_lib_imports": ["content_pipeline"]
  }
}
```

Each entry is a library name, or a `{"name": ..., "marketplace": ...}` object
that names the marketplace publishing it. The field's schema and its merge
across layers:
[manifest-reference.md](manifest-reference.md#project_venv--projects-own-python-environment).

**What the engine does.** After every owner plugin has published in the pass,
the engine finds the marketplace that publishes each declared library by
scanning `~/.claude/plugins/data/<marketplace>/_shared_libs/<name>/<name>/`. It
then writes `<name>.pth` into the project venv's site-packages (the same
executable `.pth` modes 1-2 use) and verifies that `import <name>` works under
the venv's own interpreter. The step runs only when the layered manifest declares
`project_venv`, the engine has a project directory, and the venv's target
directory holds a `pyproject.toml`; otherwise it reports one verbose-only
"skipped - no project venv to link into" entry and links nothing.

**Outcomes.** Each valid, resolvable declaration produces one outcome per pass.
Two cases produce none: a malformed entry yields no link outcome (the
`project_venv` failure under "Malformed entries" is its only report), and an
unqualified entry is dropped when a `{name, marketplace}` entry for the same
name is also declared. When the step cannot run at all (see above), it emits one
entry for the whole list instead of one per library.

| Outcome | Meaning | Reported as |
|---|---|---|
| `linked` | `.pth` written and the import verified | Folded into the pass's single aggregated shared-libs display line |
| `cached` | `.pth` already correct; nothing written | Verbose-only ok entry |
| `skipped` | No marketplace has published the library yet, or the interpreter or its site-packages could not be resolved | Ok entry, no failure; a later pass supplies the link |
| `failed` | `.pth` written but the import still fails, or the write failed | Action entry plus a `shared_lib` failure attributed to `config` |
| `ambiguous` | An unqualified entry, and two or more marketplaces publish that name | Routed like `failed`; the message names each marketplace. Qualify the entry as `{"name": ..., "marketplace": ...}` |
| `misqualified` | A `{name, marketplace}` entry whose named marketplace does not publish the library, while one or more other marketplaces do | Action entry, no failure; the message names the marketplaces that do publish it. Correct the spelling in the entry |

`marketplace` values match the marketplace directory name exactly, including case
and surrounding whitespace; a near-miss is reported as `misqualified`, never
resolved. `misqualified` is reported instead of waiting for a later pass to
supply a link, because the named marketplace is wrong rather than merely behind.
`skipped` is the case where no marketplace publishes the library at all.

A failed link rolls back to the prior `.pth` (or removes the new one), so the
next pass attempts it again. `skipped` means nothing was added on this
pass. A link written on an earlier pass stays in place, because a skip does not
remove an existing `.pth`: a library that later becomes unpublished keeps
resolving from its last link. Removing the library from `shared_lib_imports`
is what revokes the link (see "A link is removed when its declaration is"). When no link exists, the project's own `import` fails as an
ordinary `ModuleNotFoundError`.

**A shared library outranks a same-named package in the venv.** The `.pth` line
ends in `sys.path.insert(0, _bsl_p)`, so it PREPENDS the library's current
generation to `sys.path`. If the project venv already holds a package with that
name -- for example one the project's own dependencies installed -- the shared
copy is the one that imports. There is no setting to change this order. To use
the venv's own copy instead, do not list that library in `shared_lib_imports`.
When a pass links or finds linked a library whose name the venv already holds
(a package or module in its site-packages, or a matching `.dist-info`), the engine
reports an action entry naming the shadowed copy (with its version when a
`.dist-info` gives one); the pass still
succeeds and the venv's own copy is left untouched.
If a `sitecustomize.py` exists in the venv, bootstrap reports it, because that
file plus the `.pth` would prepend the same generation twice.

**Malformed entries.** A `shared_lib_imports` value that is not a list, or an
entry that is not a name or a `{name, marketplace}` object, is reported as a
`project_venv` failure naming the entry. Valid entries in the same list are
still linked. The report alone does not withhold the `BOOTSTRAP_PROJECT_PYTHON`
export; a venv-level failure (a bad `subdir`, a failed sync or import check) does.

**Update.** Same as mode 1: an owner publish re-syncs the shared source, the
`.pth` names a stable path, and a process that starts afterward gets the new
generation. The engine re-checks the link on every pass that runs, so a venv
recreated outside bootstrap, or a link lost for any other reason, is restored by
the next pass; the per-project cooldown can delay that pass. **Version** is
lockstep with the installed owner plugin, with no pinning.

**Third-party dependencies are not shared.** Only first-party source is linked.
The project's own `pyproject.toml` must declare whatever the library imports
from outside the standard library, exactly as a plugin does in mode 1.

**The declaration is inert on an older engine.** `shared_lib_imports` sits in a
layered manifest, and a bootstrap older than 0.141.0, the version that introduced
`project_venv.shared_lib_imports`, does not know the key, so it ignores it
and links nothing, with no message. `requires_bootstrap`
does not gate this: that field lives in a plugin's own `bootstrap.json`, not in a
layered manifest. A project that depends on the link should probe for the library
at import time and report the missing link at the call site.
