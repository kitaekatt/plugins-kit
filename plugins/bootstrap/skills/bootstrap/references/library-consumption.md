# Library Consumption Modes

How a Python process reaches a bootstrap-published shared library (`shared_libs`
in `bootstrap.json`), across every kind of consumer -- not only another plugin.
`manifest-reference.md`'s `shared_libs` / `shared_lib_imports` section covers the
plugin-to-plugin case in full; this document is the map of every OTHER way a
process can import the same source, and states which of those ways are
supported.

Audience: a developer or agent deciding how a consumer -- a plugin, a script on
the bootstrap-managed standalone Python, a project venv that bootstrap
provisions, or a project with a foreign interpreter -- should reach a shared
library.

## The modes

| # | Consumer | Supported? | Update mechanism | Version story |
|---|----------|------------|-------------------|----------------|
| 1 | Plugin (`shared_lib_imports`) | Yes, canonical | Engine re-syncs on owner publish | Lockstep with the installed owner plugin; no pinning |
| 2 | Standalone Python (bootstrap-managed interpreter) | Yes | Same as mode 1 | Same as mode 1 |
| 3a | Project venv that bootstrap owns (`project_venv`, with `shared_lib_imports` inside it) | Yes, declared | Same as mode 1; the engine re-asserts the link every pass | Same as mode 1 |
| 3b | Foreign-interpreter project (engine-bundled Python, a venv bootstrap does not own) | Yes, consumer-assembled | Same as mode 1 | Same as mode 1, plus the caveats below |
| 4a | Off-fleet PyPI install of `katsoft-llm-kit` (`llm_kit`) or `katsoft-contracts` (`katsoft_contracts`) | Yes, no bootstrap involved | A human changes the pin | An exact PyPI version |
| 4b | Off-fleet pip install of any other shared library (git URL, vendored copy) | No | None -- a human re-runs pip | A hand-looked-up commit SHA, not a version |

Every bootstrap-delivered mode (1-3b) ultimately points at the same on-disk source,
`~/.claude/plugins/data/<marketplace>/_shared_libs/<name>/<name>/`, and inherits
the same refresh trigger: an owner plugin publish re-syncs that one directory,
and every consumer's path entry -- a `.pth` file in modes 1-3a, whatever the
project supplies in mode 3b -- keeps resolving without a rewrite. The modes
differ only in HOW a given interpreter is told to look there.

Each publish also lands an immutable copy of the same source at
`_shared_libs/<name>/.generations/<id>/<name>/` and writes `<id>` to
`_shared_libs/<name>/.current`. The `.pth` of modes 1-3a reads that pointer
when an interpreter starts, so a process keeps the version it started with
for as long as that generation is retained (7 days after it is superseded; see
[mode 3b, "Update"](library-consumption-foreign-interpreter.md#update)); the next process gets the new one. A mode-3b shim gets the same
property only if it reads the pointer too (see that same section).

## A link is removed when its declaration is

Bootstrap revokes the `.pth` links it wrote once nothing declares them any
more, so dropping a library from `shared_lib_imports` (or a plugin from
publishing it) takes the link away instead of leaving a stale one behind.

Must read when a library is dropped from shared_lib_imports or a stale .pth must go: [library-consumption-revocation.md](library-consumption-revocation.md).

## Mode 1 -- Plugin consumer (`shared_lib_imports`)

The canonical, fully-supported case. A plugin declares
`"shared_lib_imports": ["<pkg>"]` in its own `bootstrap.json`; the engine writes
a `<pkg>.pth` into that plugin's own venv and verifies the import. Full field
reference, ordering, and the source-only guarantee (third-party dependencies
are the importing plugin's own concern):
[manifest-reference.md](manifest-reference.md#shared_libs--shared_lib_imports--cross-plugin-first-party-libraries).

**Update.** The engine re-syncs the shared, version-independent location on
every owner publish; the consumer's `.pth` never needs to change. A process
already running keeps the generation it started with (including submodules it
has not imported yet) for as long as that generation is retained (7 days after
it is superseded; see [mode 3b, "Update"](library-consumption-foreign-interpreter.md#update)); a new process gets the new version. **Version.**
Lockstep with whatever version of the owner plugin the marketplace has
installed. There is no pinning -- a consumer cannot ask for an older revision of
the library while staying on the marketplace's current owner-plugin version.

## Mode 2 -- Standalone-Python consumer

Any script running under the bootstrap-managed standalone Python can `import
<pkg>` directly, with no plugin venv and no `shared_lib_imports` declaration.
The engine registers the same `<pkg>.pth` in that interpreter's site-packages
the moment the owner publishes the library (`find_standalone_python` /
`purelib_of` in `bootstrap_lib/shared_lib.py`), so any process launched with
that interpreter sees the import resolve.

**Update and version.** Identical to mode 1 -- the `.pth` targets the same
stable `_shared_libs/<name>/` path, so an owner publish reaches this consumer
the same way it reaches a plugin's venv.

No manifest field expresses this mode: a standalone-Python script declares
nothing, and needs to declare nothing. The owner plugin's `shared_libs` entry
is what puts the `.pth` there.

## Mode 3a -- Project venv that bootstrap owns

A project that declares `project_venv` in a layered manifest lists shared
libraries under `project_venv.shared_lib_imports`; the engine links each one into
that venv, verifies the import, and re-asserts the link every pass.

Must read when declaring project_venv.shared_lib_imports or reading its outcomes: [library-consumption-project-venv.md](library-consumption-project-venv.md).

## Mode 3b -- Foreign-interpreter project consumer

The shape: a project that cannot use any interpreter above, because it must run
under its own -- an engine-bundled Python (a game engine or application that
ships its own interpreter build), a venv that bootstrap does not own (no
`project_venv` declaration covers it), or any other interpreter bootstrap does
not manage.

What bootstrap supports here is the published location itself: `_shared_libs/`
is a stable, documented path (see `manifest-reference.md`'s `shared_libs`
section), so a project may read it. Bootstrap ships no machinery for this mode
-- no shim, no manifest field, no import verification. The consumer assembles
the recipe below itself, and owns it. A project whose venv bootstrap can own
should use mode 3a instead.

Must read when wiring a foreign interpreter to _shared_libs/: [library-consumption-foreign-interpreter.md](library-consumption-foreign-interpreter.md).

## Mode 4 -- Off-fleet pip install

4a: `katsoft-llm-kit` (`llm_kit`) and `katsoft-contracts` (`katsoft_contracts`)
are supported off-fleet, installed from PyPI at an exact version pin with no
bootstrap pass. 4b: every other shared library is not supported off-fleet --
no git URL, no vendored copy.

Must read when installing katsoft-llm-kit / katsoft-contracts from PyPI or considering a git-URL or vendored copy: [library-consumption-off-fleet.md](library-consumption-off-fleet.md).

## Cross-cutting: version declaration is unsupported everywhere

Every bootstrap-delivered mode (1-3b) delivers whatever version of the owner plugin is
installed, and nothing else. (Mode 4a pins a PyPI version without bootstrap.) There is
no mode in which a consumer can ask bootstrap for "at
least version X" of a shared library the way `plugins[]` entries can ask for
`min_version` of a PLUGIN -- and even that plugin-level `min_version`
constraint is honored only for `install: "auto"` entries, not `"manual"` ones
(stated in the `install` bullet list of `manifest-reference.md`'s `plugins`
Entry Fields, and visible in the engine's plugin phase, where the `min_version`
branch sits on the auto path only). No comparable field exists for a shared
library at all.

A consumer that needs a minimum capability from a shared library should
**probe for that capability at runtime** -- check for the symbol, function, or
behavior it actually needs (`hasattr`, a version constant the library itself
exports and documents, a try/except around the specific call) -- rather than
assume any particular revision is present. Treat the library as always being
"whatever is currently published" and code defensively against the oldest
capability set you are willing to support, not against a version number you
cannot ask bootstrap to enforce.

The probe must tell three states apart: the owner is absent
(`ModuleNotFoundError`), too old (the module imports but lacks the needed
symbol), or stale after an uninstall (nothing prunes the synced source, so the
module still imports at an old revision). Only the first is "not installed".
Its message gives `claude plugin install <owner>@<marketplace>`; the other two
give `claude plugin update <owner>@<marketplace>` with the owner version the
needed symbol first shipped in.

## See also

- [manifest-reference.md](manifest-reference.md) -- the `shared_libs` /
  `shared_lib_imports` schema (mode 1), the `project_venv.shared_lib_imports`
  schema (mode 3a), and the `plugins[]` `min_version` /
  `install` fields referenced above.
- [action-triggered-install.md](action-triggered-install.md) -- the
  point-of-need preflight-and-ask pattern a foreign-interpreter consumer (mode
  3b) should imitate when the owner plugin is missing.
- The bootstrap plugin's `bootstrap_lib/shared_lib.py` -- the engine module that
  publishes a shared library and registers the standalone-Python `.pth` (mode
  2).
