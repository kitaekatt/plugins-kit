# Removing or renaming a public plugin name

Binds plugin authors in this repository. The user is the only user of these
plugins and controls every machine that runs them (USER-PREFERENCES.md,
insight `sole_plugin_user`), so every caller of a plugin library is in this
repository or in another of the user's repositories. A name is therefore
removed in one change together with its callers, never kept alive behind a
compatibility window. This is maintainer material: it stays under `docs/`,
never inside a shipped skill.

## Rule

1. A public name is anything a caller can import or call across a plugin
   boundary: a module-level name, a class, a method or constructor argument, a
   module constant, or an environment variable the plugin reads.
2. Removing, renaming, or changing the signature of a public name updates
   every caller in the same change. Find them with a search of `plugins/`,
   `scripts/`, `tests/` and the user's other repositories that import the
   library. Ship no `DeprecationWarning` shim and no window.
3. Changing a call that used to succeed into one that raises is a removal and
   follows rule 2.
4. A removal that leaves a caller broken is a defect: fix the caller forward.

## Exception: packages released to PyPI

`katsoft-llm-kit` (`llm_kit`) and `katsoft-contracts` are released publicly
from katsoft-libs, so callers outside the user's repositories may exist. Their
names keep a `DeprecationWarning` shim for two minor versions after the
deprecating release (each listing entry records `since` and `remove_after`; the current deprecated names were deprecated in 1.17.0 and are removable after 1.19.0), and that
policy is owned by katsoft-libs. llm-kit's listing below records those names.

## Evidence

Removals that broke a caller at import or call time with no earlier signal:
content-pipeline-kit 0.25.0 (now part of llm-kit) (`backends.BACKEND_ENV`,
4ad89c1c), 0.28.0 (`cli.budget.guarded_sweep`, 6fd94fcf;
`RunAdapter.reconcile`, 9916e7ad), and p4-kit 0.39.0, where `owning_changeset`
began to raise (cef63379). In each, a caller was left unchanged; updating the
callers in the same change, as rule 2 requires, prevents it.

## Contract listing

A kit that publishes a library keeps a machine-readable listing of its public
surface so authors and consumers see the same facts. llm-kit is
the reference implementation:

- Listing: `plugins/llm-kit/contract/public-surface.json`.
  A JSON object whose `entries` array holds one object per name, each `{"name", "status", ...}`, where `name` is a
  dotted `module.name` or `module.Class.attr`.
  - `public`
  - `deprecated` with `since`, `remove_after`, `replacement`
  - `removed` with `since`, `replacement`
- Consumer checker: `plugins/llm-kit/scripts/check_consumer_contract.py`,
  stdlib only. It scans a consumer's source for deprecated or removed names and
  exits 1 when a removed name is used.
- Guard: `tests/llm-kit/test_consumer_contract.py`. A public
  or deprecated name that no longer resolves fails; a removed name that resolves
  again fails; a deprecated entry past `remove_after` fails; a name exported in
  a module's `__all__` but absent from the listing fails.
  Current limitation: the expiry check compares `remove_after` with the llm-kit
  plugin version, but the entries hold `katsoft-llm-kit` package versions, so it
  never fires for them.

## Author workflow

- Removing or renaming a plugin-library name: update every caller in the same
  change, change the listing entry to `removed` with `since` and
  `replacement`, and keep it in the listing permanently so the guard keeps the
  name removed.
- Adding a name to `__all__`: add the matching `public` entry.
- A `deprecated` entry belongs only to a PyPI-released package (the exception
  above).

Keep the listing in step with the code in the same commit as the change.
