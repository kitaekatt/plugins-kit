# Commit-scoped generated-data checks

Split out of [publish-reconcile.md](publish-reconcile.md). Read when: authoring
or changing a check in `scripts/pre-commit-version-check.sh`.

The pre-commit check is **index-aware and scoped to the commit**
(`regen_marketplace.py --check --staged`): it judges the staged blobs and stays
out of the way when a commit stages neither `marketplace.json` nor any
`plugin.json`. A worktree-wide check would block every commit over an in-flight
bump it did not contain, while still passing an inconsistent pair that was
staged, since history is built from the index. `publish.py` regenerates and
re-verifies before pushing, so drift cannot reach `master`. A bare `--check`
(without `--staged`) keeps the full worktree behavior for standalone and CI use.

This is the convention for every check in
`scripts/pre-commit-version-check.sh`, not a quirk of one check. A check must
judge the commit (the git index) and must return success when the commit stages
none of its inputs. `scripts/_gitindex.py` is the shared implementation:
`classify_scope` returns `SCOPE_SKIP`, `SCOPE_INDEX`, or `SCOPE_WORKTREE`; do not
re-copy its helpers into a check. When the index cannot be read, fall back to
the worktree loudly -- an unavailable input must never read as a pass.

Two facts are worth not rediscovering:

- **`git commit -- <paths>` is safe under this, and it was established
  empirically.** That form commits the working-tree contents of the named paths,
  so a `--cached` check looks as if it would see an empty staged set and skip.
  It does not: git builds a temporary index holding those paths' contents and
  exports it to hooks as `GIT_INDEX_FILE`, so the checks see exactly the commit.
  This matters because `git commit -F <msg> -- <paths>` is the form used in a
  shared tree.
- **Test a check against a temporary `GIT_INDEX_FILE`, never the real index** --
  staging things to prove a hook works is how another session's work gets
  committed.
