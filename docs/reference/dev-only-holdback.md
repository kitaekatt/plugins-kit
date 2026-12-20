# Dev-only plugin hold-back

Split out of [publish-reconcile.md](publish-reconcile.md). Read when: publishing
while a `published: false` plugin exists, or using `--exclude-dev-only`.

**A dev-only plugin's FILES are held back unconditionally.** `_publish_projection`
derives the dev-only set from the MANIFESTS (`local_plugins()` + `is_published`),
not from the exclusion set, so the hold-back runs on every projection whether or
not `--exclude-dev-only` was passed. For each held-back plugin the projection
removes its prefix from the temporary index and, where `master` carries that
prefix, reads master's subtree back in (`git read-tree --prefix`). So a file
`master` already carries is restored to master's content, and a file only
`dev` has is absent from the projected tree. Both halves of a plugin count --
`plugins/<name>/` and `tests/<name>/`.

Read that consequence carefully, because it is the opposite of what "ships by
default" suggests. A dev-only plugin's COMMITS are not excluded from the release
(they appear in the shipping list), but its FILES do not move. So `master`'s tree
does NOT match `dev` for such a plugin, and a copy already on `master` is
re-checked-out on every release -- it can only go stale, never forward. Removing
it from `master` once is what makes the hold-back start deleting it instead,
because master then has no subtree to read back in.

`--exclude-dev-only <plugin>` therefore does NOT control the file hold-back. It
governs commit bookkeeping only: which commits land in `excluded` (hence the
mixed-commit refusal below), the "Held back on dev" line in the projection commit
message, and eligibility for the fast-forward shortcut.

With an exclusion in force, one case is still refused: a single commit touching
**both** that plugin and files that would otherwise ship. Excluding it withholds
released work, including it defeats the exclusion, and splitting someone else's
commit is a judgment call. Split it, or drop the plugin from
`--exclude-dev-only`.

**What the script will NOT do:** decide that a plugin's `published` status has
changed. That edit is yours.
