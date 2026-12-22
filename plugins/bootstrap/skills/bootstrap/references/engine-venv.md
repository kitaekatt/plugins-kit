# Bootstrap Engine Venv Handling

## Venv released-package targets (U6)

A plugin that requires a package registered in the marketplace's `data/package-targets.json` (for example `katsoft-llm-kit`) gets the highest released version its requirement admits, without a plugin release. The plugin states only the requirement, in one restricted form that `bootstrap_lib/venv_check.py` reads with the standard library alone:

```
name[extras]>=A.B[.C],<N
```

`>=` is the lowest version the plugin's code needs; `<N` is the next major version. A minor release therefore reaches the plugin on the next `bootstrap run` (or a SessionStart pass the cooldown lets through), and a major release reaches it only when the plugin raises `N` in a plugin release. `scripts/_packages.py` refuses a publish whose shipping plugin requires a registered package in any other form, using the same parser.

Per plugin venv, `ensure_venv(..., released_ledger=<path>)` (the engine passes it from `_phase_venv` via `_released_ledger_path`; the layered manifest's venv and bootstrap's self-setup venv pass none):

1. `package_targets` reads the plugin's direct requirements (`[project].dependencies` plus the optional-dependency groups of the extras the manifest installs). A requirement whose distribution is a key of the ledger is registered; its target is the highest final-release ledger version satisfying every such requirement on that distribution. A pre-release is never a target.
2. The `(distribution, target)` pairs are folded into the stamp hash after the file contents. A new release inside the range changes the hash with no edit to `pyproject.toml` or `uv.lock`; a project with no registered requirement hashes exactly as before, so no venv re-syncs because of the fold.
3. A venv whose installed `<dist>-<version>.dist-info` differs from the target is synced with `uv sync --project ... -P <dist>==<target>`, and every sync of a project with targets carries a `-P` pin for EVERY target, including ones already met: a sync triggered only by a declaration change (for example a new plugin version's cache directory, which has no `uv.lock`) otherwise resolves the newest release on the index and moves a met target past the ledger (measured against uv 0.12.5: `-P name==version` is accepted, can move a venv up or down, and fails with a resolution error when the version does not exist). Since `-P` implies `--refresh-package`, the released target's index data is refreshed. If uv reports that only an older version is available, bootstrap records the error, waits two seconds, and retries once for index propagation. After the sync every target must be installed; the stamp is written only then.
4. These are FAILED venv results, never silent skips, and none writes a stamp: a target uv cannot resolve or install, a sync that leaves another version, a registered requirement outside the restricted form, a range no released version satisfies, and a ledger file that exists but cannot be read. The remediation is `bootstrap run`.

The ledger is `data/package-targets.json` in the plugin's own marketplace clone (the `installLocation` in `known_marketplaces.json`, else `~/.claude/plugins/marketplaces/<marketplace>`); the clone is refreshed before any plugin check, so a release published since the last pass is visible in the same pass. Under `CLAUDE_BOOTSTRAP_DATA_ROOT` (a claudx session) the ledger is the working tree's `data/package-targets.json` two directories above the plugin. A missing ledger file registers no package, so the feature is inert for a marketplace that releases none.

Only an explicit `bootstrap run` is promised to pick up a release: the SessionStart cooldown can skip a pass, and `bootstrap run` is exempt from it. An engine older than the release that introduced this skips plugins whose `requires_bootstrap` floor it cannot meet, so a machine that missed several releases can need the harvest or a second `bootstrap run` before every plugin converges; one pass is not guaranteed.

## Venv import check and locked-file sync failures

Two failure shapes surface as failures rather than as healthy results.

**`check_imports` rejects a half-installed package.** A package directory that lost its `__init__.py` imports as an empty namespace package: no error, no `__file__`, none of its names. `check_venv` runs each import through a probe in the venv's own interpreter (`_IMPORT_PROBE`, `venv_check.py`) and fails the check, with the reason in the message, when a module that has a `__path__` and no `__file__` also shows either sign of a regular package:

1. the directory holds `.py`, `.pyd` or `.so` files directly (a namespace by design holds only sub-packages), or
2. an installed `*.dist-info/RECORD` lists `<name>/__init__.py` (the distribution shipped one and it is gone; this also catches a directory emptied completely).

A package that is a namespace by design ships no `__init__.py`, so neither sign fires and it passes. A module without `__path__` (a builtin such as `sys`) is never suspect. The failed check triggers the normal `uv sync` remediation.

**A locked file is a visible failure.** On Windows a running process keeps its loaded `.pyd`/`.dll`/`python.exe` open, so `uv sync` cannot replace it and exits non-zero with `failed to remove file <path>: Access is denied. (os error 5)` (or a sharing/lock violation, os error 32/33). `ensure_venv` recognises that wording (`locked_file_in_uv_error`) when the file is under the venv and returns a FAILED result whatever the re-check says: the entry names the file, the display label is `<prefix>venv: FAILED - <file name> locked; stop the process using this venv`, and the failure's remediation is `bootstrap run` once the holder has exited. Bootstrap never stops the process itself and does not name it, because naming it needs a process-listing dependency bootstrap does not carry. Without this, a pass whose check passed and whose sync failed reported `re-synced` while the half-upgraded venv stayed in place, and the failure appeared only in `bootstrap.log`.

## Diagnosing a Python that uv reports but cannot run

`plugins/bootstrap/scripts/diagnose-python-venv.sh` is a read-only diagnostic
for the venv-provisioning failures that look like "uv found a Python, then the
venv failed": it prints the uv install and every Python uv has installed, checks
the Windows junction / mount-point shape under uv's python directory, and prints
the bootstrap venv's `pyvenv.cfg`. It writes nothing. Run it with `bash` from the
plugin cache when a `venv: FAILED` line names an interpreter the shell cannot
run; its output is the evidence to attach before any repair.
