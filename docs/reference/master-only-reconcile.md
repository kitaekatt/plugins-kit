# dev -> master reconcile: master-only content

Split out of [publish-reconcile.md](publish-reconcile.md). Read when: clearing a
master-only-content refusal from `publish.py`.

A release is a PROJECTION: `publish.py` computes master's next tree from dev's
committed tree (holding back dev-only plugins) with git plumbing, so it never
merges and never conflicts. What remains of "reconciling" is the case
`publish.py` refuses on purpose: master carries content dev lacks
(`_require_no_master_only_content`, which names the paths). Landing dev's tree
over it would silently drop that content, so the guard stops the publish
instead.

The remedy happens entirely in the project folder, on dev -- no merge, no
second checkout, no branch switch:

- For each path the refusal names, run `git diff dev origin/master -- <path>`
  and read the `+` lines (content master has that dev LACKS).
- **Generated / JSON files** (`marketplace.json`, every `plugin.json`,
  `marketplace.json`): nothing to keep -- dev's versions are >= master's by
  construction, and the publish regenerates the derived files.
- **Non-generated text** (`.gitignore`, `CLAUDE.md`, `*.md`, `*.py`, etc.):
  **back-port** any `+` lines worth keeping to dev and commit them there. If
  there are none, dev is already a superset. (In practice most of these are
  textual-only: dev carries master's content via a different commit.)
- **`published: false` plugins**: their files are held back on every
  projection, so their divergence never reaches consumers -- take dev and move
  on. Read the current set from the field rather than from memory.

Then run a normal `publish.py`. The back-port-then-project order is what makes
"dev wins" safe rather than blind.

A hand merge is exactly how content goes wrong without a conflict: on
2026-09-07 a merge-based reconcile left
`llm_scripting_kit/completion/capabilities.py` (in the since-removed llm-scripting-kit plugin)
with the "canonical guarantee subjects" block landed twice and the `BYPASS`
docstring stranded between the copies, because the file merged cleanly and was
never inspected. A projection cannot do that: it takes dev's blobs rather than
combining two sides.
