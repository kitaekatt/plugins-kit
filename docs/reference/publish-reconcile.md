# Publish and reconcile procedures

The publish flow and its adjacent procedures, extracted from the root CLAUDE.md
(2026-07-22 md-audit; publish mechanics added 2026-08-31). Read when: publishing
a release, authoring a commit-scoped pre-commit check, or clearing a
master-only-content refusal. The safe-publish gotchas, recovery procedure, and cache-version trap stay
in CLAUDE.md. `scripts/publish.py` remains the source of truth for the publish
flow itself.

## Publishing changes

The plugin cache syncs from the remote repository's default branch, not the
local working copy. Develop on `dev` and publish releases to `master`.
Plugin content changes require version bumps. `master` is the cache source, so this branch policy
prevents same-version divergence between the cache and the working copy.

**Files that need no bump.** The cache keys on version, so a bump matters only
for content a session loads. A plugin whose changed files are ALL docs is not
"changed": it needs no bump, and its uncommitted docs do not make the tree
dirty. The rule is extension plus location and fails toward requiring a bump:

- any `*.html` (generated Databench index pages, design diagrams) is exempt;
- a `*.md` is exempt only when it is recognisably documentation (README,
  CHANGELOG, CHANGES, HISTORY, CONTRIBUTING, LICENSE by name, or anything under a
  `docs/`, `design/` or `planning/` directory) and no session can load it:
  never `SKILL.md`, `CLAUDE.md` or `AGENTS.md` (a plugin's own `CLAUDE.md` ships
  to consumers), never anything under a `skills/`, `commands/`, `agents/`,
  `output-styles/` or `hooks/` directory, and never a `*.md` that a `SKILL.md`
  or `CLAUDE.md` of the same plugin links (`](path)`) or `@`-imports;
- every other file, including `references/`, `templates/` and `defaults/`
  markdown, still requires the bump.

A docs-only plugin is not published in its own right: with no bump there is no
reason for consumers to refetch. Its exempt files are in dev's tree, so they
travel with the next release that projects dev (and are held at master's content
by `--only`, like the rest of a held-back plugin); they strand nothing, because
no session loads them. One rule, in `scripts/publish.py`
(`_DocsClassifier`), serves the preflight bump gate, the dirty-tree gate and the
pre-commit gate `scripts/check-staged-version-bump.sh` (which asks
`publish.py --bump-relevant-paths`; without `publish.py` it stays unfiltered).

**How.** Commit the reviewed changes and required plugin version bumps on `dev`, then:

```bash
uv run python scripts/publish.py            # preflight, publish, verify
uv run python scripts/publish.py --check    # preflight only; no writes, no pushes
```

**`scripts/publish.py` is the source of truth for the flow** -- steps, guards,
and post-verification live in code so this document cannot drift from what
actually runs. Read its module docstring for the mechanics. Do not hand-run the
steps; the script exists because two of them are easy to get wrong in ways
that fail silently (a merge that publishes a dev-only plugin, or derived data
that lands outside the release commit).

**Definition.** A publish regenerates `marketplace.json`, pushes `dev`, projects
the release onto `master`, and verifies the resulting tree.
A version bump or a bare `git push` to `dev` does not publish a release.
Consumer target updates follow the [package rules](#packages).

**Publication completeness is conditional on the manifest.** A plugin whose
manifest has `published: true` (or no `published` key) is complete when it is
included in the release. A plugin whose manifest has `published: false` is
complete when its files are held back from the release. The latter is an
intentional dev-only state, not a missing publication and not a publish error.

`.claude-plugin/marketplace.json` is **derived data** -- rebuilt from each
plugin's `plugin.json`, filtered by `"published"` (missing = `true`; `false` =
excluded). Never hand-edit its plugin entries; the pre-commit hook rejects
drift.

`scripts/regen_marketplace.py` also takes its own `--only <plugin>`
(repeatable), distinct from `publish.py --only` below: it rewrites ONLY the
named plugins' entries from their `plugin.json`, leaving every other entry
byte-identical to what is already in `marketplace.json`. Use it to commit one
plugin's version bump while another session's plugin.json in this shared
tree holds an unstaged bump of its own -- a bare regen would rebuild every
entry from disk and pick that up too. An unknown plugin name exits non-zero.

### Partial release: `--only <plugin>`

`uv run python scripts/publish.py --only <plugin>` (repeatable) ships one
published plugin and holds every other published plugin at master's content.
It is the same projection as the dev-only hold-back with a larger hold-back
set -- the projection holds back the dev-only plugins plus every published
plugin not named -- so it cannot conflict and is idempotent for the same
reasons. Three things differ from a bare publish, each on purpose:

- **The derived artifacts are regenerated from the projected tree**, which
  lives only in the projection's temporary Git index.
  `regen_marketplace.regenerate(from_index=True)` reads that index for
  `marketplace.json`. So master's `marketplace.json` describes the tree master
  is about to hold: the named plugins at their new versions,
  the held-back ones at the versions master still carries. Nothing on dev is
  regenerated or committed -- the dirty gate admits uncommitted work inside
  held-back plugins, and a dev-side regen would read those working-tree
  manifests while `commit_derived` would sweep another session's staged work
  into the publish commit. `verify()` therefore judges master's artifacts
  against master's manifests rather than dev's.
- **The publish range does not advance.** The projection commit carries
  `Published-Only:` and `Built-From:` trailers, not `Published-From:`, so
  `range_base()` ignores it and the held-back plugins' commits stay in the
  range. The next bare publish sees them as the bumps they are, and the
  per-plugin bump gate still judges their files. (Stamping `Published-From:`
  would drop them from the range and let an unbumped change ship later under
  a version consumers already hold -- gotcha 3.)
- **The gates judge only what ships.** Each named plugin with changed files
  requires a version bump. A held-back plugin changed
  without a bump does not block; uncommitted work INSIDE a held-back plugin
  does not block, for the same reason dev-only work never did. Uncommitted
  work anywhere else still refuses.

Trying it: `--check --only <plugin>` is the dry run (preflight only, no
writes). After a real run, the script's own `verifying:` step is the
acceptance test -- it reads master's `marketplace.json` back and checks every
published plugin against the version master's
`plugin.json` carries. A run that prints `published.` passed; nothing needs
checking by hand.

What it deliberately does not do: check cross-plugin coupling. A plugin that
consumes a shared library another plugin owns (`shared_lib_imports`, or a
`dependencies` edge) can be shipped ahead of that library's change, and the
consumer's venv would then resolve the older library. The bare publish is the
one that cannot do that. Use `--only` for a self-contained change, and read
the range first (`git log --oneline $(uv run python scripts/publish.py --print-range-base)..dev`),
as gotcha 1 requires.

`--only` is also the route when an UNRELATED plugin blocks a bare publish --
preflight refuses because another plugin changed files without a version
bump (observed: unreal-kit, 2026-09-24). Ship the ready plugins with `--only
<plugin>` (repeatable) and leave the unbumped plugin to its owner; the range
does not advance, so the held-back plugin's commits ship whole at the next
bare publish.

### Packages

[katsoft-libs](https://github.com/kitaekatt/katsoft-libs) owns library releases
and the authoritative release ledger. This publisher validates committed
consumer targets. It does not build libraries, create package tags or upload
packages to PyPI.

`data/package-targets.json` contains the consumer targets imported from verified
library releases. The preflight refuses a shipping first-party requirement
without an imported target in its declared range. `--only` applies this same
validation to the plugins it ships.

A consumer target change can justify a marketplace publish without individual
consumer plugin bumps. The import procedure and target rules live in
[package-release.md](package-release.md).

Three fixed commits keep the shared-tree publish deterministic:

- **P** is `dev` after the clean-tree gate. Every preflight read uses P.
- **B** is P plus the regenerated `.claude-plugin/marketplace.json`, committed
  in a private index. B equals P when that file is already current.
- **F** equals B. It is the final source commit used for the projection,
  fast-forward and verification.

Only `.claude-plugin/marketplace.json` can differ between P and F.
The imported consumer target artifact must already be committed in P.
For a partial release, B and F equal P. The projection regenerates its own
marketplace listing without changing `dev`.

### Commit-scoped generated-data checks

The index-aware, commit-scoped convention every pre-commit check follows:
[commit-scoped-checks.md](commit-scoped-checks.md).

### Dev-only plugin hold-back

How a `published: false` plugin's files are held back on every projection, and
what `--exclude-dev-only` does and does not control:
[dev-only-holdback.md](dev-only-holdback.md).

## dev -> master reconcile: master-only content

Clearing a master-only-content refusal (back-port, then project):
[master-only-reconcile.md](master-only-reconcile.md).

## Master infra drift (retired procedure)

Every bare publish projects dev's WHOLE tree, so repo infrastructure -- a
CLAUDE.md gotcha, a test file, a `.gitignore` tweak, dev tooling -- reaches
master with the next release, so no separate infra-drift sync exists. A
`--only` release holds everything outside the named plugins at master's
content, and the next bare publish carries it.

Master's history contains hand-made sync and reconcile commits from before the
projection release (`53645fd2`, 2026-08-27). `range_base()` in `scripts/publish.py` searches DOWN master's
history for the most recent `Published-From:` trailer (bounded by
`_RANGE_BASE_SEARCH_DEPTH`) rather than reading master's tip, so those
untrailered commits do not hide the publish boundary.

## Publishing rationale

Publication hold rationale, safe-publish gotcha explanations and submit gate
background: [publish-rationale.md](publish-rationale.md).
