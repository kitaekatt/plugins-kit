# Publishing rationale

Split out of [publish-reconcile.md](publish-reconcile.md). Narrative and
rationale behind the root CLAUDE.md's operative publish guardrails.

**Publication hold rationale.** A publication hold on ONE plugin belongs in
root CLAUDE.md, not in a task folder: a release ships the whole range, so a
hold anywhere a publisher does not read binds nobody. Recorded because it was
tested and failed: a secrets-kit hold was kept in a task folder through
2026-09-16 and four separate publishes (0.8.25, 0.8.26, 0.8.27-0.8.29, 0.8.30)
carried the plugin to `master` anyway, each by a session that had no reason to
open that folder and did nothing wrong. The hold was later accepted as
overtaken rather than retracted.

**Safe-publish gotcha explanations.**

- Gotcha 1 (ship the whole range): what the mandatory range check is actually
  for -- knowing what went out so a bad release can be traced (the main
  reason, sufficient on its own); catching a plugin that changed without a
  version bump (preflight also catches this, but seeing it in the range first
  is cheaper than reading a refusal); and confirming the dev-only hold-back
  covers what it should. Earlier revisions of this rule told you to STOP when
  the range held anything beyond your own commits, and to escalate the choice
  to the user; both are retired, because they made every release wait on a
  quiet tree, which a shared tree never is, and asked the user to adjudicate
  readiness the pushing session had already declared.
- Gotcha 2 (`git add` sweeps pre-existing modifications): the dev tree is a
  live workspace, so the index may already hold another session's (or your
  own earlier) staged work before you touch it -- `git add <your files>`
  followed by `git commit` commits the ENTIRE index, not just the files you
  named, so a pre-staged rename or WIP rides along under your commit message.
  This is how a `workflow-glue -> workflow-kit` rename once landed inside an
  unrelated test-coverage commit. `git diff --staged` is the only guard: run
  it every time and confirm the staged set is exactly your files.
- Gotcha 3 (burned version numbers): cache entries on consumer machines key
  off `(plugin, version)`, so retracting a bad version doesn't evict caches
  that already pulled it -- same version means same code forever, from the
  cache's view. The 0.11.1 / "patch-bump 4 plugins to force-refresh
  post-retraction caches" commits on master are an example of this recovery
  pattern.

**Submit gate background.** The gate verifies every changed plugin is
version-bumped since the last publish, each stated pyproject version matches
plugin.json, and marketplace derived data matches the manifests. This exists
because the cache keys on version: the same version means the same code
forever, so a `bootstrap.json` change without a bump is structurally invisible
to consumers (manifest edits count as code edits), and fresh installs between
releases copy HEAD code under the old version string (silent divergence).
`plugin.json` and `marketplace.json` versions must move together, enforced by
the regenerator plus `scripts/pre-commit-version-check.sh`. Never copy files
directly into the plugin cache, and do not omit the version field hoping for
rolling updates -- Claude Code substitutes a git SHA that becomes a static
cache key anyway.
