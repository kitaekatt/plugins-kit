# Code review: Seam B repository snapshot

Split from [Code review: the mechanically-decidable surface](code-review-mechanical-surface.md).

## Seam B: repository snapshot and changed-set checks

Seam A's registration boundary is
`bootstrap_lib/code_review/mechanical/__init__.py`: one check receives one
`MechanicalSnapshot`. Seam B is a second registry and dispatcher for checks
that also need repository paths, other file contents, or the complete set of
path effects. This is a contract separate from Seam A. It does not widen `MechanicalSnapshot`
or let a shared check read the live filesystem.

### Findings that motivated Seam B (pre-implementation state)

assemble_bundle takes snapshot_seed, path_effects and snapshot_reader (pipeline.py:260-262); git-kit prepare_review.py builds both (prepare_review.py:1388-1456).

- `assemble_bundle` receives diff sections and file records, but no repository
  reader. The comments in both `prepare_review.py` files name a future
  `bootstrap_lib.code_review.vcs_adapter`; that module does not exist.
- Git records `range` and the current short `head_sha`. It can resolve the base
  SHA with `_range_base_sha`, but it does not emit a post-snapshot identity.
  `fetch_changed_files` also keeps only the new path of a rename or copy.
- P4 has a `shelf_fingerprint` bundle field for auto-created shelves and folds
  an observed fingerprint into `ledger_baseline`. The action map used by
  `extract_diff` is not a bundle field. Generic file records lose `action`, and
  the existing `#have` pre-image path is intentionally unavailable for a
  submitted or foreign-client review.
- Both front halves already own bounded VCS execution and exact-content reads:
  Git has `run_git` and `git show <base>:<path>`; P4 has `run_p4`, `p4 where`,
  and `p4 print`. These are enough for on-demand tree queries, but they are not
  yet exposed behind a common API.
- A version 2 `mechanical_scan` record is already per source file and supports
  several findings from one cross-file check. It remains adequate while every
  finding has one changed source file and line. A repository finding with no
  unique changed source, or one whose coverage applies to the repository as a
  whole, requires a new result schema rather than a fabricated file or line.

### Inputs and ownership

The VCS front half owns snapshot capture. Before calling `assemble_bundle`, it
must supply these explicit inputs:

1. `snapshot_seed`: an opaque, printable VCS identity used to derive the final
   `snapshot_identity` for diagnostics, serialization, and tests.
2. `path_effects`: every post-change path effect, independent of claims and
   chunk routing. Each record has a normalized repository path, `add`, `edit`,
   or `delete`, and the review identifier. A Git rename contributes a delete
   for the old path and an add for the new path; a copy contributes only the
   new add. P4 maps every action, including `move/delete` and `move/add`, before
   assembly.
3. A short-lived `SnapshotReader` implementation with batched `stat(paths)`
   and `read(paths)` operations. Results are `file`, `directory`, `missing`,
   `unsupported`, or `error`; a file read returns bytes plus its pinned
   object/revision identity. `file`, `directory`, and `missing` are answered
   queries. `unsupported` or `error` means no coverage.

The shared pipeline owns the overlay. It installs VCS-captured post-images for
additions and edits over the base reader, and installs deletion tombstones
before any check runs. Git derives those bytes from its accepted diff and
pinned base; P4 supplies verified shelf bytes. Overlay lookup always wins.
Thus an added target exists even when the base reader says it is missing, and
a deleted or old rename path is missing even when it exists in the base. An
unavailable changed post-image is `error`, not `missing`.

The shared types and registry live in the
`bootstrap_lib/code_review/mechanical_repository/` package. A
`RepositoryCheck` has `check_id`, `phrase`, `collect(sources)`, and
`evaluate(sources, view, requests)`. `sources` maps every authored changed
identifier to its existing `MechanicalSnapshot`. The collector returns all
normalized metadata and content requests, grouped by source. The dispatcher
unions and bounds them, resolves metadata in batches, freezes the view, and
then permits content reads only for those resolved requests. `view` exposes
overlay-first `stat_many` and `read_many`; asking for a path that collection
did not declare is an execution error. Evaluation returns a `CheckOutcome` for
every eligible source: either complete findings with `ran=True`, or one
diagnostic with `ran=False`. `scan_repository` runs registry order, validates
that every returned file and finding belongs to an input source, and returns
file-keyed version 2 records for the pipeline to merge. This two-phase shape
deduplicates queries across files and prevents one VCS process per link.

For Git, resolve every ref endpoint to a full object ID before capture. A
two-dot range uses the resolved left commit as base and right commit as post;
a three-dot range resolves both endpoints and their merge base. Staged mode
captures `git write-tree` once and diffs that immutable tree against the
resolved `HEAD`. A working, merge, or rebase review has no immutable Git tree,
so capture the same binary, full-index diff twice against one resolved `HEAD`
and proceed only when the byte digests match; otherwise retry once and then
leave all Seam B checks uncovered. The accepted diff bytes are the review
snapshot.

Every capture pins `diff.noprefix=false`, disables external diff and textconv,
and requests `--binary --full-index --find-renames --find-copies`. Object-backed
modes run that command once between resolved object IDs. Working-like modes run
that exact command twice. User diff configuration must not change the format or
rename/copy classification used for effects.

Parse path effects from that one accepted diff, including its extended
`rename from`, `rename to`, `copy from`, and `copy to` headers; do not run a
separate `--name-status` query for Seam B. Preserve both sides. A rename with
no hunks reads its post-image from the old path's pinned base blob; a copy does
the same without a tombstone. Full-index blob IDs may verify reconstructed
post-images, but they do not replace the captured overlay in working mode.
Decode Git's quoted path bytes strictly as UTF-8. Any invalid UTF-8 path or
replacement character makes the complete Seam B run unsupported; the current
text subprocess path cannot represent that repository identity safely.

Git identity is `git:<base-object-id>:<post-object-id-or-diff>:<sha256>`; the
digest covers the exact accepted diff bytes and canonical ordered effects.
Normal and symmetric ranges use the resolved post commit, staged mode uses the
written tree, and working-like modes use `diff`. Batch base queries through
one `git cat-file --batch-check` process and fetch only requested blobs through
`git cat-file --batch`; never consult refs, index, or worktree after capture.

For a locally owned pending P4 change, bracket capture with
`fetch_shelf_fingerprint`: record fingerprint F0, fetch one shelved describe,
its `(revision, action)` records, and the changed source post-images needed for
collection. After collection, fetch any other requested changed target blobs,
then record F1. Accept only F0 == F1 and only when every fetched non-delete
blob's digest matches F0. Retry the whole sequence once; a second mismatch or
scan failure leaves every Seam B check uncovered. Never mix describe data,
requests, or content across attempts.

The revision in the accepted shelved describe action record is the changed
file's base depot revision. Record it for every edit, delete, integrate, and
move/delete, and fetch that exact `depot#revision`; adds, branches, imports,
and move/adds have no base. Do not use workspace `#have` to reconstruct a
shelved changed file. Fetch its post-image as `depot@=<CL>` and verify it
against F0. The action pair supplies rename/move tombstones and additions.

For unchanged requested paths, batch `p4 -ztag where` and `p4 -ztag have`,
retain the exact `depotFile#haveRev`, and print only that revision. A `have`
miss is not immediately `missing`. Group up to 100 unresolved targets and run
one bounded descendant probe for the group:
`p4 -ztag fstat -Rh -m 1000 -T depotFile,haveRev`, followed by one to
100 `<escaped-target>/...` filespec arguments. Thus directory probing uses at
most `ceil(unresolved-targets / 100)` commands.

Retain each target's depot prefix from `p4 where`. Map every returned
`depotFile` to each requested target whose depot prefix is its ancestor at a
`/` component boundary; one such descendant proves that target is a
`directory`. Parse complete records even when the aggregate return code is
nonzero. If 1,000 records are returned, the result may be truncated: proven
parents remain `directory`, but every still-unresolved target in that batch is
`unsupported`. Only when fewer than 1,000 records are returned and the only
diagnostic is Perforce's documented `no such file(s)` result may a target with
no mapped descendant be `missing`. Malformed records, a timeout, or any other
diagnostic make every target not already proven by a complete record `error`.
The first consumer ignores a proven directory with valid coverage and can
never turn it into a broken-target finding.

After metadata capture, freeze identity as `p4:<client>:<sha256>`, covering
F0, canonical describe action/base records, changed-content digests, and
sorted exact unchanged base revisions. Content reads use only those recorded
specs. Submitted changes and foreign-client shelves remain uncovered until
their base view can be pinned without borrowing the reviewer's workspace.
This restriction matches the current pre-image guard and must be a diagnostic,
never a clean result.

`SnapshotReader` exists only during preparation. No callback, credentials, or
VCS command is serialized into `bundle.json`. The finalized
`snapshot_identity` is bundle metadata, not a new mechanical-result schema;
normal mechanical results remain version 2. P4 auto-shelf cleanup keeps its
existing fingerprint guard after all Seam B checks finish.
