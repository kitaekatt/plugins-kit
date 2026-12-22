# Optional dependency mechanics

The manifest, import, probe, disclosure, and test mechanics for each branch of
the decision rule in [optional plugin dependencies](optional-plugin-dependencies.md).

## Mechanics: REQUIRED

- `bootstrap.json`: `plugins[]` entry for the owner with `install: "auto"`,
  and `shared_lib_imports` naming the library. Add a `$comment` saying the dependency is REQUIRED and why.
  Must read when writing the `$comment` for an opt-in `install: "manual"` entry: [action-triggered-install](../../bootstrap/references/action-triggered-install.md), "Wiring it as a skill author".
- `plugin.json` `dependencies`: only `bootstrap` is universal
  (`plugins/CLAUDE.md`, "Plugin dependencies on bootstrap"). Adding the owner
  there is permitted for a REQUIRED dependency, in addition to (never instead
  of) the `bootstrap.json` `install: "auto"` entry, and makes Claude Code install
  it at plugin-install time rather than at the next bootstrap pass. Do not add
  it for an optional dependency: it would install B for every consumer of A.
- `pyproject.toml`: every third-party package the imported paths need, as
  ordinary `dependencies`. `tests/bootstrap/test_dependency_completeness.py`
  enforces this.
- Code: import at module top if the whole module needs it; otherwise lazily.
  Guard for the installed-but-not-yet-provisioned window with
  `bootstrap_guard` as every plugin does.

## Mechanics: optional (REFUSE or DEGRADE)

### Manifest side

- For a library an owner plugin publishes through `shared_libs`,
  `shared_lib_imports` **must** name it. The engine soft-skips when
  the owner is absent, so the declaration costs nothing on a machine without
  B, and without it a machine WITH B is still not linked. An optional import
  of a linked library with no `shared_lib_imports` entry does not resolve in the
  plugin venv. `llm_kit` and `katsoft_contracts` are released packages, not
  linked libraries: declare them in `pyproject.toml` and do not list them here.
- `plugin.json` `dependencies` must NOT name the owner.
- `plugins[]` with `install: "manual"` is optional discoverability, per
  action-triggered-install.md. Include it when a developer browsing the
  manifest would otherwise not know which plugin provides the capability.
- `pyproject.toml` third-party packages. The completeness test follows a
  first-party import into the library REGARDLESS of a `try/except ImportError`
  around it, and exempts a guarded third-party leaf only in the consumer's own
  files. So a consumer of a library that guards `openai` must declare `openai` when
  the library imports it at module level, when the consumer imports a whole module
  of the library (`import x`), or when code reachable from an imported symbol
  imports it; a `from` import that reaches none of these adds no requirement. A consumer of the `katsoft-llm-kit` package
  declares the SDK by naming that package's `sdk` extra, not by listing
  `openai`. Two shapes satisfy the test:
  - a hard dependency (workflow-kit: `katsoft-llm-kit[config,sdk]`): provisioned for everyone; costs an SDK install on machines
    that never use it.
  - an optional extra (git-kit, p4-kit: `endpoint-dispatch = ["katsoft-llm-kit[sdk]>=2.0,<3"]`):
    provisioned only when the plugin's OWN `bootstrap.json` lists it under
    `venv.extras`. That file ships in the plugin cache. A layered
    `~/.claude/bootstrap.json` or `<project>/.claude/bootstrap.json` is merged
    with the other layered files, not into a plugin's manifest, so a consumer
    has no supported way to enable another plugin's extra.

  Rule: **an optional extra that no supported configuration enables is a
  declaration that provisions nothing.** Either the plugin enables it in its
  own `venv.extras` (at which point it is a dependency with a group name), or
  the code path that needs it is unsupported and the error must say so
  rather than direct the user to a file they cannot edit.

### Code side

1. **Lazy import at the call site.** Never at module top; a top-level import
   turns absence into a load failure of the code that was supposed to
   diagnose it.
2. **Distinguish the three states.** Let `ModuleNotFoundError` mean absent.
   For a module that imports, probe the frontier symbol (`getattr` /
   `hasattr`, or a `from` import whose `ImportError` is caught separately
   from the module import). A missing frontier symbol is "too old or stale",
   never "not installed". Absent is caught and re-raised (or reported) as a
   message naming the owner plugin and the install command (item 4), never
   left as the plain `ModuleNotFoundError`; present-but-missing-a-symbol is
   diagnosed by name with the owner version the symbol first shipped in.
3. **Probe the frontier, not a convenient symbol.** A probe on a symbol older
   than a hard import elsewhere in the same file protects against a skew that
   cannot occur. When a hard import of a newer symbol sits on the same path,
   the probe is decoration. List the symbols you use, find the one the owner
   shipped last (`git log -S<symbol>` on the owner's tree), and probe that one.
4. **The message names the owner plugin and the remedy command.** Absent:
   `claude plugin install <owner>@<marketplace>`. Too old or stale:
   `claude plugin update <owner>@<marketplace>`, with the owner version the
   frontier symbol first shipped in. Name the no-B alternative in the same
   sentence when one exists (an Agent model, a harness endpoint). Never name
   the consumer's own `bootstrap.json` or `pyproject.toml` as the remedy: a
   consumer of a published plugin cannot edit either.
5. **Disclosure reaches the artifact.** In DEGRADE, the omission is stated in
   the rendered output the user reads, one line, naming the capability and
   the state (absent / too old). In REFUSE, the enclosing artifact carries the
   failed unit by name and states what it would have covered. A note that
   reaches only a diagnostic mode does not satisfy this.
6. **No silent substitution.** A fallback value may be used only when the
   artifact says a fallback was used and why.
7. **Wrap the import in `except ImportError`, and the CALL in a narrower
   handler.** An `except Exception` around the import hides a syntax error in
   a half-synced copy; an `except ImportError` around a call misses the
   `AttributeError` a skewed copy raises. Keep the two guards at their own
   boundaries.

### Tests

Every optional import ships with tests for BOTH failure states, driven by
`sys.modules` fakes:

- absent: `monkeypatch.setitem(sys.modules, "<lib>", None)` -> the absent
  message class.
- too old: a `types.ModuleType("<lib>")` lacking the frontier symbol -> the
  too-old message class, not the absent one.

And for DEGRADE, one test that the disclosure line appears in the RENDERED
artifact, not only under a diagnostic flag.
