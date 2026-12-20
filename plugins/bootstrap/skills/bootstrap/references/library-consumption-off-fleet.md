# Library Consumption -- Mode 4, Off-Fleet Pip Install

Detail for the "Mode 4" section of
[library-consumption.md](library-consumption.md); mode numbers and section names refer to that document.

Two libraries are published to PyPI as versioned wheels, so a project with no
bootstrap on its machine can install them like any other dependency (4a). Every
other shared library stays unsupported off-fleet (4b).

## 4a -- `llm_kit` and the contracts modules: supported

- `katsoft-llm-kit` provides the import package `llm_kit`. Its third-party
  requirements are extras, among them `sdk`, `jobs`, `config` and `pipeline`;
  it depends on `katsoft-contracts`, which pip resolves.
- `katsoft-contracts` provides the import package `katsoft_contracts`
  (`execution_event`, `interrupt_contract`, `model_declaration`). It uses only
  the standard library. On the fleet, `bootstrap_lib.execution_event`,
  `bootstrap_lib.interrupt_contract` and `bootstrap_lib.model_declaration` are
  aliases of the `katsoft_contracts` modules of the same name, so a venv that
  imports them needs `katsoft-contracts` installed. An off-fleet project imports
  them from `katsoft_contracts`.

Pin an exact version in the project's own `pyproject.toml` or requirements file
and install into the project's own venv, with no bootstrap pass:

```
katsoft-llm-kit[sdk]==1.0.0
katsoft-contracts==1.0.0
```

The version is a real release, so the three Mode 4b objections do not apply: the
pin is reproducible, the pin is the update channel (change it when you choose
to), and the dependency on `katsoft-contracts` is declared in the wheel's
metadata, where pip reads it. Name only the extras your code paths need.

**Do not combine the PyPI install with a `shared_lib_imports` link for the same
library in one venv.** The bootstrap `.pth` prepends the shared copy to
`sys.path` (see mode 3a), so it shadows the installed wheel and the project runs
the fleet copy while its pin says otherwise. Dropping the library from
`shared_lib_imports` makes bootstrap revoke the `.pth` it wrote on its next
pass (see "A link is removed when its declaration is"), which ends the shadow
in a venv bootstrap manages. In a venv bootstrap does not manage, delete the
stale `<name>.pth` from the venv's site-packages yourself.

## 4b -- every other shared library: not supported

Not supported. `bootstrap_lib` as a whole, and any other library published
through `shared_libs`, has no PyPI release. Do not point a project's
`requirements.txt` or `pyproject.toml` at one via a git URL, and do not vendor a
standalone copy of one into a project's own tree. The same prohibition applies
to `llm_kit` and the contracts modules (neither is delivered through
`shared_libs`): install the PyPI wheels (4a), never a
git URL or a copy. Three concrete reasons, not a general aversion to packaging:

- **No real version to pin.** A git URL pins a ref, not a version, and a
  marketplace that publishes no `{plugin}--v{version}` release tags gives you
  no ref that corresponds to a plugin version. "Install version X" then means
  "install this hand-looked-up commit SHA," which nobody else is asked to
  reproduce and which drifts the instant the owner plugin publishes again.
- **No update channel.** Every supported mode above refreshes itself when the
  owner plugin publishes. A pip install refreshes only when a human re-runs
  pip against a newly chosen ref -- there is no mechanism watching for a new
  publish and nothing analogous to the standalone-Python `.pth` re-sync.
- **The dependency closure is absent from `pyproject.toml`.** A shared
  library's edges to other first-party libraries are expressed as
  `shared_lib_imports` in its owner plugin's `bootstrap.json`, a bootstrap-only
  construct pip cannot read. A `pip install` of the library alone silently omits any other
  first-party package it imports, producing an `ImportError` pip's own
  dependency resolution gave no warning about.

If a genuinely detached consumer of another shared library -- one that must
function with no bootstrap pass ever having run on its machine -- becomes a real
requirement, that is a deliberate release-process decision (its own package
index entry, its own version tags, its own dependency declarations), as the two
PyPI packages above were made, to be decided on its own merits. It is not
something to improvise by pointing pip at a marketplace's source tree.
