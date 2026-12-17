#!/usr/bin/env python3
"""Gather review context for a Perforce changelist.

Usage: prepare_review.py <CL>

Runs `p4 describe -du <CL>` (with `-S` fallback for shelved CLs), parses the
changed depot files, resolves them to local workspace paths via `p4 where`,
walks each file's parent directories up to the workspace root collecting any
ancestor CLAUDE.md files, and emits a JSON bundle on stdout.

`p4 describe -du` emits no `@@` hunks for `add` or `delete` actions. To ensure
reviewers see the full introduced code, this script synthesizes a new-file
hunk for each add by fetching its content via `p4 print`. Supports both
shelved (`@=<CL>`) and submitted (`#<rev>`) forms. A pure delete removes every
line, and reviewers need only know the file is gone, so its content is never
fetched: it gets a one-line `(file deleted: N bytes; content not shown)`
summary whose type and size come from one batched `p4 fstat` per
`_P4_PATH_BATCH` deletes. Non-text filetypes (binary, apple, resource, ...)
are never content-inlined; they get a one-line `(binary file added: N bytes)`
placeholder instead. A `utf16`-typed add stays text-like -- its content is
fetched via a temp-file `p4 print -q -o` write and sniffed for a UTF-16 BOM or
the NUL-alternation byte pattern before being decoded, so real UTF-16 bytes
decode correctly instead of mojibaking through a forced UTF-8 read.

Also runs `p4 reconcile -n` recursively over the minimal covering set of
directories containing CL files, and reports any unreconciled files
(untracked adds, unopened edits, missing deletes) that the user may have
forgotten to include in the CL. `.p4ignore` is honored by p4 itself; files
already opened in any pending CL are skipped by reconcile.

The same directory set is queried with `p4 -ztag opened -c default` to report
files open in the default changelist. These use the `default_open` bundle key
because folding them into the numbered CL requires `p4 reopen -c`, while
unreconciled files require `p4 reconcile -c`.

Reconcile can also report a depot path the CL already has open, under two
action-transition sequences: opened for edit then deleted from the
workspace, or opened for delete then recreated in the workspace. Neither is
a forgotten file -- the CL already owns the path -- so neither is offered
via `unreconciled`. Each instead surfaces via the `stale_open` bundle key:
the CL will fail `p4 submit` outright (open for edit, file missing) or the
submit would delete content that is on disk (open for delete, file
present).

Also runs `p4 resolve -n -c <CL>` to report any files in the CL with
pending merge/integrate resolves. These are informational: the diff still
goes to reviewers (conflict markers in the file content are themselves
a legitimate review observation), but the user is warned that the CL is
not submittable until each unresolved file is run through `p4 resolve`.

When the CL header names a different client than `p4 -ztag info`, the review
continues against the shelf but skips client-local hygiene scans. Each skipped
scan is recorded in `hygiene_incomplete`, claim pre-images are refused, and a
`foreign_change` entry identifies the CL owner. CLAUDE.md discovery uses the
invoking workspace so its review rules govern the review.

Any hygiene scan can itself fail to run -- a bad
workspace, an unreachable server -- for a reason other than "nothing to
report". That case is never folded into a clean empty `unreconciled` or
`unresolved` list, which would read identically to "ran and found nothing";
it is recorded in the `hygiene_incomplete` bundle key instead, naming which
scan did not complete and why. A failed hygiene scan does not abort the
prepare -- the diff review is still worth having.

The workspace root is intentionally excluded from recursive scans -- if a
CL touches a root-level file, the root is scanned non-recursively (`/*`)
and deeper CL directories keep their recursive (`/...`) scans separately.
Recursing from the workspace root would crawl every untracked directory
in the tree (Binaries/, Intermediate/, build outputs, IDE files, etc.)
even when `.p4ignore` doesn't list them all -- a blast radius the review
prep doesn't need.

Scans every ancestor CLAUDE.md collected above for `**Submit gate:**` blocks.
Each gate names a list of scope paths (prefixes if no glob chars, fnmatch globs
otherwise); a gate fires when at least one file in the CL falls within any of
its scope paths. Gates are deterministic reminders the author must act on
locally before submit (e.g. build a binary, regenerate a derived file, run a
validator) -- not in-diff issues. Authoring format:

    **Submit gate:** <imperative>.
    Applies to:
    - <path prefix or glob>
    - <path prefix or glob>

    <optional rationale paragraph>

Diff text is NOT inlined in the bundle. It is partitioned into chunks of
<= MAX_CHUNK_BYTES each, written to <bundle_dir>/chunks/chunk-NNN.diff,
and indexed by `diff_chunks`; a file too large for one chunk is split at
hunk, then line, boundaries. Each `changed_files` entry carries the
`chunk_index` that contains its diff (a split file also `chunk_indices`),
and each chunk one lane brief per reviewer (`diff_chunks[i].lane_briefs`). Reviewer subagents Read one chunk
per agent -- one large CL fans out across multiple agents in parallel
instead of forcing every reviewer to ingest the full diff. The bundle
itself (also written to <bundle_dir>/bundle.json) is small enough to
inline through stdout.

Output schema:
    {
      "cl": "<CL>",
      "description": "<change description>",
      "project_root": "<absolute path to the p4 workspace root, or null if unresolvable>",
      "bundle_dir": "<absolute path to bundle directory>",
      "diff_chunks": [
        {"index": 0, "path": "chunks/chunk-000.diff",
         "files": ["<depot path>", ...], "bytes": <int>,
      ],
      "changed_files": [
        {"depot": "<depot path>", "local": "<local path>",
         "chunk_index": <int or null if absent from diff>,
         "claude_mds": ["<absolute path>", ...]}
      ],
      "unique_claude_mds": ["<absolute path>", ...],
      "unreconciled": [
        {"local": "<local path>", "depot": "<depot path>", "action": "add"|"edit"|"delete"}
      ],
      "default_open": [
        {"local": "<local path>", "depot": "<depot path>", "action": "<open action>"}
      ],
      "stale_open": [
        {"depot": "<depot path>", "local": "<local path or null>",
         "open_action": "<the action the CL has this file open for>",
         "workspace_state": "missing"|"present"}
      ],
      "shelf_drift": [
        {"depot": "<depot path>", "local": "<local workspace path>"}
      ],
      "foreign_change": {                    # present only when the CL header
        "user": "<CL owner>",                 # names a different client
        "client": "<CL client>"               # than p4 info
      },
      "unresolved": [
        {"local": "<local path>", "depot": "<depot path>",
         "resolve_type": "<p4 resolveType, e.g. content/branch/delete>",
         "from_file": "<source depot path, may be empty>"}
      ],
      "hygiene_incomplete": [                 # always present; empty means all
                                               # applicable scans completed --
                                               # a non-empty entry means a scan
                                               # below could NOT run, so its own
                                               # empty list must not be read as
                                               # "clean"
        {"scan": "unreconciled"|"default_open"|"unresolved"|"shelf_fingerprint"|"shelf_opened"|"shelf_drift"|"machine_emitted",
         "reason": "<p4 error detail>"}
      ],
      "claimed_files": [                      # present only when --claim was passed
        {"identifier": "<depot path>", "depot": "<depot path>",
         "local": "<local path>", "action": "add"|"edit"|"delete"|...,
         "pre_image": "<local path to materialized #have pre-image, or null for an add>",
         "trivial": <bool>,                    # pure-mechanical: typo-sized + no meaning-bearing change
         "trivial_reasons": ["<code>", ...],   # disqualifiers when trivial=false (e.g. too_large, structure_changed)
         "trivial_checks": {"ascii_clean": <bool>, "no_abs_paths": <bool>},  # only when trivial=true
         "claude_mds": ["<absolute path>", ...]}   # nearest-ancestor-first; includes self for a CLAUDE.md subject
      ],
      "submit_gates": [
        {"source": "<absolute path to CLAUDE.md>",
         "summary": "<one-line imperative>",
         "scope_paths": ["<prefix or glob>", ...],
         "matched_files": ["<local path>", ...],
         "rationale": "<optional prose, may be empty>",
         "line_no": <int>}
      ],
      "auto_shelved": <bool>,
      "shelf_fingerprint": {"<depot path>": "<md5 digest>", ...},
      "change_id": "<CL>",                       # ledger key: the change identity
      "ledger_baseline": "<token>",              # invalidates stale ledger entries
      "ledger_hits": [                           # findings previously declined for this CL, still valid
        {"key": "<hash>", "kind": "md_audit"|"code_review", "file": "<path>",
         "verdict": "declined", "baseline": "<token>", "timestamp": <float>,
         "label": "<short human label>", "severity": "<md_audit only>"}
      ]
    }

`auto_shelved` is true when this run executed `p4 shelve -c <CL>` to make the
diff fetchable. `shelf_fingerprint` is the {depot: digest} map of the resulting
shelf -- captured so a subsequent `--cleanup <bundle_dir>` invocation can verify
the shelf still matches what we created before deleting it. Empty when
`auto_shelved` is false (we did not create the shelf and must not touch it).

`shelf_drift` contains one entry for each opened shelved file whose local
workspace digest differs. It warns rather than refuses because the shelf
digest is server-normalized; an entry contains the depot path and local path.

A `<CL>` invocation also accepts `--claim <glob>` (repeatable). A changed file
whose depot path matches a claim glob is held back from the generic reviewer
fan-out (its diff is excluded from the chunks and it is dropped from
`changed_files`) and surfaced under `claimed_files` instead, with its `#have`
pre-image materialized to `<bundle_dir>/pre-images/<name>`. Claimed files still
contribute to `unique_claude_mds` and the submit-gate scan. With no `--claim`
the bundle is byte-identical to a bundle built without claims (no
`claimed_files` key).

A glob prefixed with `!` is an EXCLUSION and beats every positive pattern, so a
caller can claim a broad shape while carving out a subset that no specialist
actually reviews -- e.g. `--claim '**/*.md' --claim '!vendor/**/*.md'`.
Exclusions match depot paths the same way positives do.

Modes:
- `prepare_review.py <CL>` -- gather context, emit bundle JSON on stdout.
- `prepare_review.py <CL> --snapshot <freeze record>` -- the background
  runner's form: review the shelf that `snapshot_review.py freeze <CL>` pinned.
  Refuses (exit 1) when the live shelf no longer equals the recorded
  fingerprint. The bundle lands in the record's own `snap-<id>` directory,
  every non-delete CL file is printed from the shelf into `<bundle>/tree/`,
  a generic changed file's `local` points at that frozen copy (`live_local`
  keeps the workspace path), a claimed file gains `frozen`, and the bundle
  carries `snapshot` {cl, id, record, source, frozen_root, live_root,
  auto_shelved}. A record whose `source` is `workspace` (freeze found a shelf
  the review did not create that differs from the workspace) has no shelf to
  read: the diff is built from the frozen copies of the CL's open files in
  `<bundle>/tree/` against each file's have revision, the shelf is never read
  or touched, and `auto_shelved` is false.
- `prepare_review.py --cleanup <bundle_dir>` -- read bundle.json, and if
  `auto_shelved` is true and the live shelf fingerprint still matches, run
  `p4 shelve -d -c <CL>`. Any mismatch (file added/removed/changed, shelf gone)
  is a silent no-op -- the user's work is never overwritten.
- `prepare_review.py --ledger-record <declined.json>` -- record findings the
  author declined into the ledger so they render collapsed (not re-litigated)
  on the next review of the same CL. Payload: {change_id, baseline, declined:[...]}.
  See bootstrap_lib.code_review.ledger.

`--claim` requires a PENDING CL: pre-images come from the workspace `#have`
revision, which is POST-change for a submitted CL once the workspace has synced
past it, so `--claim` on a submitted CL exits with an error (re-run without
`--claim` for a plain informational review).

Stderr-only diagnostics. Non-zero exit on hard failure.
"""

import difflib
import hashlib
import importlib
import inspect
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import NoReturn, Optional

# Plugins define their own bootstrap-provisioned venv and must run under it
# preferentially. A bare `python` or `uv run` invocation lands in a different
# environment with no shared-libs .pth, so re-exec under the provisioned venv
# before importing bootstrap_lib below -- a no-op when already there. The guard
# is the vendored, stdlib-only bootstrap_guard next to this script; importing it
# can never itself trip the missing-bootstrap_lib failure.
import review_shelf  # noqa: E402
from bootstrap_guard import data_dir, reexec_under_plugin_venv  # noqa: E402

reexec_under_plugin_venv("p4-kit")


# bootstrap_lib is linked onto p4-kit's venv by the bootstrap shared-libs .pth
# (p4-kit declares "shared_lib_imports": ["bootstrap_lib"]). When this script runs
# under that venv the import below just works -- no path discovery. The try/except
# below remains as a safety net for the installed-but-not-yet-provisioned window.

_MIN_BOOTSTRAP_VERSION = "0.182.0"
_BOOTSTRAP_FRONTIER = (
    "bootstrap_lib.code_review.pipeline.run_vcs(timeout=...), "
    "bootstrap_lib.code_review.mechanical_repository, "
    "bootstrap_lib.code_review.pipeline.assemble_bundle(mechanical_contract=..., description=...), "
    "bootstrap_lib.code_review.kit_scripts, "
    "bootstrap_lib.code_review.chunking.LANE_CHUNK_BYTES"
)


def _exit_bootstrap_too_old() -> NoReturn:
    """Refuse a review when bootstrap lacks the required shared API."""
    from bootstrap_guard import EXIT_BOOTSTRAP_MISSING

    print(
        "[p4-kit] the installed 'plugins-kit:bootstrap' plugin is too old or "
        "stale for p4-kit's code review "
        f"(requires bootstrap >= {_MIN_BOOTSTRAP_VERSION}; "
        f"missing: {_BOOTSTRAP_FRONTIER}). Run "
        "`claude plugin update bootstrap@plugins-kit`. Then start a new "
        "session and retry.",
        file=sys.stderr,
    )
    sys.exit(EXIT_BOOTSTRAP_MISSING)

try:
    review_pipeline = importlib.import_module("bootstrap_lib.code_review.pipeline")
    ledger = importlib.import_module("bootstrap_lib.code_review.ledger")
    importlib.import_module("bootstrap_lib.code_review.mechanical_repository")
    importlib.import_module("bootstrap_lib.code_review.kit_scripts")
except ModuleNotFoundError as exc:
    from bootstrap_guard import require_bootstrap

    if exc.name == "bootstrap_lib":
        require_bootstrap(
            "p4-kit", feature="code review", missing="bootstrap_lib", force=True
        )
    if exc.name and exc.name.startswith("bootstrap_lib."):
        _exit_bootstrap_too_old()
    raise
except ImportError as exc:
    if exc.name == "bootstrap_lib" or (exc.name and exc.name.startswith("bootstrap_lib.")):
        _exit_bootstrap_too_old()
    raise

# `run_vcs(timeout=...)` is the frontier API. Importing its module cannot prove
# that the linked bootstrap copy accepts the keyword, so inspect the signature
# before any review path can call it.
try:
    run_vcs_parameters = inspect.signature(review_pipeline.run_vcs).parameters
    bundle_parameters = inspect.signature(review_pipeline.assemble_bundle).parameters
except (AttributeError, TypeError, ValueError):
    _exit_bootstrap_too_old()
if (
    "timeout" not in run_vcs_parameters
    or "mechanical_contract" not in bundle_parameters
    # Lane briefs and the lane-readable chunk size ship together in
    # bootstrap 0.182.0, so the keyword also proves LANE_CHUNK_BYTES exists.
    or "description" not in bundle_parameters
):
    _exit_bootstrap_too_old()

# Repair PATH before any subprocess fan-out. On Windows, a bloated
# launching-shell PATH can overrun cmd.exe's variable size limit during
# venv activation and leave this Python with a stripped PATH that
# breaks `subprocess.run(["p4", ...])` with FileNotFoundError. Pulling
# the registry-canonical PATH back in restores p4 visibility.
from bootstrap_lib.path_repair import repair_path  # noqa: E402

# VCS-neutral helpers both kits' review scripts share: the subprocess-timeout
# environment read and the argv split. See bootstrap_lib/code_review/kit_scripts.py.
from bootstrap_lib.code_review.kit_scripts import (  # noqa: E402
    env_timeout_s,
    parse_review_args as _parse_args,
)

# Shared VCS-neutral review pipeline -- subprocess wrapper, section
# splitting, chunking + CLAUDE.md walk + submit-gate scan, bundle
# emission. See bootstrap_lib/code_review/pipeline.py.
from bootstrap_lib.code_review.mechanical import build_snapshot, requires_pre_image  # noqa: E402
from bootstrap_lib.code_review.mechanical_repository import (  # noqa: E402
    MAX_SOURCE_BYTES,
    PathEffect,
    ReadResult,
    StatResult,
)
from bootstrap_lib.code_review.chunking import LANE_CHUNK_BYTES  # noqa: E402
from bootstrap_lib.code_review.pipeline import (  # noqa: E402
    assemble_bundle,
    emit_bundle,
    matches_claim,
    preimage_relpath,
    run_vcs,
    split_sections,
)

repair_path()


class P4SnapshotReader:
    """Reader pinned to the workspace's captured have revisions."""

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root
        self._specs: dict[str, str] = {}
        self._sizes: dict[str, int] = {}
        self._directory_revisions: dict[str, tuple[str, ...]] = {}

    @staticmethod
    def _batches(paths: tuple[str, ...]) -> list[tuple[str, ...]]:
        return [paths[index : index + _P4_PATH_BATCH] for index in range(0, len(paths), _P4_PATH_BATCH)]

    @staticmethod
    def _escape_filespec(value: str, *, preserve_encoded: bool = False) -> str:
        result: list[str] = []
        index = 0
        while index < len(value):
            character = value[index]
            if (
                preserve_encoded
                and character == "%"
                and index + 2 < len(value)
                and all(part in "0123456789abcdefABCDEF" for part in value[index + 1 : index + 3])
            ):
                result.append(value[index : index + 3])
                index += 3
                continue
            result.append({"%": "%25", "@": "%40", "#": "%23", "*": "%2A"}.get(character, character))
            index += 1
        return "".join(result)

    @classmethod
    def _revision_spec(cls, depot: str, revision: str) -> str:
        return f"{cls._escape_filespec(depot, preserve_encoded=True)}#{revision}"

    @staticmethod
    def _only_have_miss(output: str, error: str) -> bool:
        diagnostics = [
            line.strip().lower()
            for line in (error + "\n" + output).splitlines()
            if line.strip() and not line.startswith("... ")
        ]
        return bool(diagnostics) and all(
            "no such file" in line
            or "no file(s)" in line
            or "not on client" in line
            or "not in client view" in line
            for line in diagnostics
        )

    @staticmethod
    def _only_descendant_miss(output: str, error: str) -> bool:
        diagnostics = [
            line.strip().lower()
            for line in (error + "\n" + output).splitlines()
            if line.strip() and not line.startswith("... ")
        ]
        return len(diagnostics) == 1 and "no such file(s)" in diagnostics[0]

    def stat(self, paths: tuple[str, ...]) -> dict[str, StatResult]:
        results: dict[str, StatResult] = {}
        for batch in self._batches(paths):
            locals_by_path = {path: str(self.workspace_root / path) for path in batch}
            rc, out, err = run_p4(
                ["-ztag", "where", *[self._escape_filespec(value) for value in locals_by_path.values()]]
            )
            if rc != 0 and not out:
                reason = err.strip() or f"p4 where exited {rc}"
                results.update({path: StatResult("error", diagnostic=reason) for path in batch})
                continue
            depot_by_local = {
                record.get("path", ""): record.get("depotFile", "")
                for record in _read_ztag_records(out, record_start_field="depotFile")
            }
            mapped = {
                path: depot_by_local.get(local, "")
                for path, local in locals_by_path.items()
            }
            mapped_depots = [value for value in mapped.values() if value]
            if mapped_depots:
                rc, have_out, have_err = run_p4(
                    [
                        "-ztag",
                        "have",
                        *[
                            self._escape_filespec(value, preserve_encoded=True)
                            for value in mapped_depots
                        ],
                    ]
                )
            else:
                rc, have_out, have_err = 0, "", ""
            have_records = _read_ztag_records(have_out, record_start_field="depotFile")
            have_by_depot = {
                record.get("depotFile", ""): record.get("haveRev", "")
                for record in have_records
            }
            specs_by_path = {
                path: self._revision_spec(depot, have_by_depot[depot])
                for path, depot in mapped.items()
                if depot and have_by_depot.get(depot)
            }
            size_by_depot: dict[str, int] = {}
            if specs_by_path:
                size_rc, size_out, size_err = run_p4(
                    ["-ztag", "fstat", "-Ol", "-T", "depotFile,fileSize", *specs_by_path.values()]
                )
                for record in _read_ztag_records(size_out, record_start_field="depotFile"):
                    size = record.get("fileSize", "")
                    if record.get("depotFile") and size.isdigit():
                        size_by_depot[record["depotFile"]] = int(size)
            unresolved: list[str] = []
            have_detail = (have_err or "").strip()
            have_expected_miss = self._only_have_miss(have_out, have_err)
            have_malformed = any(
                not record.get("depotFile") or not record.get("haveRev")
                for record in have_records
            )
            have_failed = (rc != 0 and not have_expected_miss) or have_malformed
            for path in batch:
                depot = mapped.get(path, "")
                revision = have_by_depot.get(depot, "")
                if depot and revision:
                    spec = self._revision_spec(depot, revision)
                    self._specs[path] = spec
                    if depot in size_by_depot:
                        self._sizes[path] = size_by_depot[depot]
                        results[path] = StatResult("file", size_by_depot[depot], spec)
                    else:
                        results[path] = StatResult("error", diagnostic=size_err.strip() or "file size unavailable")
                else:
                    unresolved.append(path)
            if unresolved:
                if have_failed:
                    message = have_detail or "malformed P4 have response"
                    results.update(
                        {path: StatResult("error", diagnostic=message) for path in unresolved}
                    )
                    continue
                probes = [
                    self._escape_filespec(str(self.workspace_root / path)) + "/..."
                    for path in unresolved
                ]
                probe_rc, probe_out, probe_err = run_p4(
                    ["-ztag", "fstat", "-Rh", "-m", "1000", "-T", "depotFile,haveRev", *probes]
                )
                records = _read_ztag_records(probe_out, record_start_field="depotFile")
                truncated = len(records) >= 1000
                complete_records = [
                    record
                    for record in records
                    if record.get("depotFile") and record.get("haveRev")
                ]
                malformed = len(complete_records) != len(records)
                for path in unresolved:
                    local_prefix = str(self.workspace_root / path)
                    depot_prefix = mapped.get(path, "")
                    descendants = tuple(sorted(
                        self._revision_spec(record["depotFile"], record["haveRev"])
                        for record in complete_records
                        if depot_prefix
                        and record["depotFile"].startswith(depot_prefix.rstrip("/") + "/")
                    ))
                    proven = bool(descendants)
                    if proven:
                        self._directory_revisions[path] = descendants
                    if proven:
                        results[path] = StatResult("directory")
                    elif malformed:
                        results[path] = StatResult("error", diagnostic="malformed P4 descendant record")
                    elif truncated:
                        results[path] = StatResult("unsupported", diagnostic="P4 descendant probe truncated")
                    elif self._only_descendant_miss(probe_out, probe_err):
                        results[path] = StatResult("missing")
                    else:
                        results[path] = StatResult("error", diagnostic=probe_err.strip() or f"P4 probe failed for {local_prefix}")
        return results

    def read(self, paths: tuple[str, ...]) -> dict[str, ReadResult]:
        results: dict[str, ReadResult] = {}
        for batch in self._batches(paths):
            ready = [path for path in batch if path in self._specs and path in self._sizes]
            for path in set(batch) - set(ready):
                results[path] = ReadResult("error", diagnostic="P4 revision was not captured")
            if not ready:
                continue
            rc, out, err = run_p4(["print", "-q", *[self._specs[path] for path in ready]])
            if rc != 0:
                message = err.strip() or "p4 print failed"
                results.update({path: ReadResult("error", diagnostic=message) for path in ready})
                continue
            if "\ufffd" in out:
                results.update(
                    {
                        path: ReadResult(
                            "unsupported",
                            diagnostic="P4 target content is not representable as strict UTF-8",
                        )
                        for path in ready
                    }
                )
                continue
            raw = out.encode("utf-8")
            offset = 0
            for path in ready:
                size = self._sizes[path]
                data = raw[offset : offset + size]
                offset += size
                if len(data) != size:
                    results[path] = ReadResult("error", diagnostic="p4 print returned truncated content")
                else:
                    results[path] = ReadResult("file", data, self._specs[path])
            if offset != len(raw):
                for path in ready:
                    results[path] = ReadResult("error", diagnostic="p4 print byte count did not match metadata")
        return results

    def finalize_identity(self, seed: str, effects: tuple[PathEffect, ...]) -> str:
        del effects
        material = seed + "\n" + "\n".join(
            f"{path}\0{spec}" for path, spec in sorted(self._specs.items())
        )
        material += "\n" + "\n".join(
            f"{path}\0{spec}"
            for path, specs in sorted(self._directory_revisions.items())
            for spec in specs
        )
        client = seed.split(":", 2)[1]
        return f"p4:{client}:{hashlib.sha256(material.encode('utf-8')).hexdigest()}"


# This module is the PERFORCE VcsAdapter (bootstrap_lib.code_review.vcs_adapter)
# by shape, not by inheritance: get_workspace_root -> workspace_root, CL-number
# resolution -> resolve_target, extract_diff (over fetch_describe) -> fetch_diff,
# _parse_p4_header -> parse_header, _p4_diff_to_sections -> diff_to_sections,
# parse_file_actions + resolve_local_paths -> enumerate_changed_files,
# find_unreconciled -> hygiene_unincluded, find_unresolved -> hygiene_unresolved,
# materialize_preimage -> materialize_preimage. p4 DOES implement the auto-shelve
# optional capability: auto_shelve_cl + fetch_shelf_fingerprint -> snapshot_change,
# cleanup_auto_shelve -> cleanup, AND materialize_preimage (used by the claim
# mechanism). See the protocol docstring for the full contract before changing
# any of these shapes.


# Captures (depot, rev, filetype). The filetype (e.g. `text`, `binary`,
# `binary+l`) drives the binary guard in extract_diff's hunk synthesis.
_FILE_HEADER = re.compile(r"^==== (//[^#]+)#(\d+) \(([^)]*)\) ====\s*$")
_AFFECTED_LINE = re.compile(r"^\.\.\. (//[^#]+)#(\d+) ([\w/]+)\s*$")
_CHANGE_OWNER_HEADER = re.compile(
    r"^Change\s+\d+\s+by\s+([^@\s]+)@([^\s]+)\s+on(?:\s|$)"
)
_RECONCILE_ACTIONS = {"add", "edit", "delete"}

_ADD_ACTIONS = {"add", "branch", "move/add", "import"}
_DELETE_ACTIONS = {"delete", "move/delete", "purge"}

# Shared with p4kit_vcs's own adapter (lib/p4kit_vcs/p4_vcs.py, whose
# _runner_timeout_s does the equivalent read) so a p4 subprocess spawned by
# either path honors the same knob. Read directly here rather than imported:
# this script does not put plugins/p4-kit/lib on sys.path (only its own
# scripts/ dir and the plugin root), so importing p4kit_vcs.p4_vcs would add a
# path-manipulation step this small a read does not justify.
_P4_TIMEOUT_ENV_VAR = "P4KIT_VCS_TIMEOUT_S"
_P4_DEFAULT_TIMEOUT_S = 60.0


@dataclass(frozen=True)
class WorkspaceView:
    """A frozen copy of a CL's open workspace files standing in for its shelf.

    `describe` is a `p4 describe -du -S`-shaped text built by
    `workspace_describe`; `digests` and `actions` are the freeze record's
    fingerprint (md5 of each frozen copy, each file's open action).
    """

    describe: str
    digests: dict[str, str]
    actions: dict[str, str]


@dataclass(frozen=True)
class ShelfScanResult:
    """Shelf digests, actions, and scan status used during bundle assembly."""

    digests: dict[str, str] = field(default_factory=dict)
    actions: dict[str, str] = field(default_factory=dict)
    scan_ok: bool = True
    scan_reason: str = ""


def _read_ztag_records(
    output: str, *, record_start_field: Optional[str] = None
) -> list[dict[str, str]]:
    """Parse `p4 -ztag` output into field-value records.

    A blank line ends a record. The final record does not require a trailing
    blank line. Some commands omit separators, so callers can name a field
    that also starts the next record.
    """
    records: list[dict[str, str]] = []
    record: dict[str, str] = {}

    def flush() -> None:
        nonlocal record
        if record:
            records.append(record)
            record = {}

    for line in output.splitlines():
        if line.strip() == "":
            flush()
            continue
        if not line.startswith("... "):
            continue
        tagged = line[len("... "):]
        field, separator, value = tagged.partition(" ")
        if record_start_field == field and record:
            flush()
        record[field] = value.strip() if separator else ""
    flush()
    return records


def _p4_timeout_s() -> float:
    """The p4 subprocess timeout (seconds) from `P4KIT_VCS_TIMEOUT_S`, else the default."""
    return env_timeout_s(_P4_TIMEOUT_ENV_VAR, _P4_DEFAULT_TIMEOUT_S)

# Cap each `p4 ... <paths>` invocation. Windows' CreateProcess limits the
# combined command line to ~32 KB; bulk CLs (asset reconciles, regen passes)
# can easily push 500+ depot paths totalling 70+ KB into one call and trip
# `FileNotFoundError: [WinError 206] The filename or extension is too long`.
# 100 keeps each batch well under any platform's limit with room to spare.
_P4_PATH_BATCH = 100

# Max bytes per per-chunk diff file: what one reviewer lane can read. The
# size and its basis live with the chunker (LANE_CHUNK_BYTES), shared with
# git-kit.
MAX_CHUNK_BYTES = LANE_CHUNK_BYTES

# Where bundles land on disk. <CL> directory holds bundle.json and
# chunks/. Overwritten on each prepare_review run for the same CL.
# Derived from bootstrap_guard.data_dir("p4-kit") -- not hand-built from
# Path.home() -- so CLAUDE_BOOTSTRAP_DATA_ROOT redirects this too. Without
# that, a scripts/claude_plugin_test.py session correctly re-execs into the
# REDIRECTED venv but this process would still write bundles, pre-images and
# the durable ledger.json into the PRODUCTION tree: a test-session review that
# declines a finding would mutate the real declined-findings memory.
DEFAULT_BUNDLE_ROOT = data_dir("p4-kit") / "reviews"


def _ledger_path() -> Path:
    """The declined-findings ledger path: a single JSON file in the plugin's
    version-independent data dir, a sibling of the per-CL bundle dirs.
    Keyed per change-id (CL). See bootstrap_lib.code_review.ledger.

    Deliberately LAZY (re-derives from bootstrap_guard.data_dir on every
    call) rather than a module-level constant -- a constant computed once at
    import time would not honour CLAUDE_BOOTSTRAP_DATA_ROOT if it changes
    within the same process after this module has already been imported.
    """
    return data_dir("p4-kit") / "reviews" / "ledger.json"


def run_p4(args: list[str]) -> tuple[int, str, str]:
    """Run a p4 command, return (returncode, stdout, stderr).

    Thin wrapper over the shared run_vcs, which forces UTF-8 decoding so
    non-Latin-1 content (CJK, emoji) in diffs doesn't abort the subprocess
    reader thread on Windows, whose default text decoder is the system
    ANSI codepage (cp1252 on en-US/en-GB). Bounded by `_p4_timeout_s`
    (`P4KIT_VCS_TIMEOUT_S`) so an unreachable server cannot hang the review.
    """
    return run_vcs("p4", args, timeout=_p4_timeout_s())


def has_describe_content(output: str) -> bool:
    """True if p4 describe output has reviewable content.

    Reviewable means EITHER:
    - the Differences section has at least one ==== file header (which
      extract_diff parses directly), OR
    - the Affected/Shelved files section lists at least one synthesizable
      action (add/delete), since pure-add and pure-delete CLs have empty
      Differences sections but extract_diff can fill them in via p4 print.

    A describe with only `edit` actions and no Differences headers is not
    reviewable here -- edits need real diff bodies, not synthesis.
    """
    if "Differences ..." in output:
        after = output.split("Differences ...", 1)[1]
        if any(_FILE_HEADER.match(line) for line in after.splitlines()):
            return True
    actions = parse_file_actions(output)
    return any(
        action in _ADD_ACTIONS or action in _DELETE_ACTIONS
        for _, action in actions.values()
    )


def _is_pending(output: str) -> bool:
    """True if the first `Change ...` header line marks the CL as `*pending*`."""
    for line in output.splitlines():
        if line.startswith("Change "):
            return "*pending*" in line
    return False


def _parse_change_owner(output: str) -> Optional[dict[str, str]]:
    """Return the user and client from the first parseable Change header."""
    for line in output.splitlines():
        if not line.startswith("Change "):
            continue
        match = _CHANGE_OWNER_HEADER.match(line)
        if match:
            return {"user": match.group(1), "client": match.group(2)}
        return None
    return None


class PendingUnshelvedError(ValueError):
    """Raised when a pending CL has no shelved content to diff.

    Distinct from a generic `no describe content` failure so callers (notably
    `build_bundle`) can react with auto-shelve + retry instead of propagating.
    """


def fetch_describe(cl: str) -> tuple[str, bool]:
    """Return (`p4 describe -du` output, is_shelved) for CL.

    Routing:
    - Submitted CLs come back from the regular describe with `is_shelved=False`
      so synthesis fetches via `#<rev>`.
    - Pending CLs are routed to the shelved (`-S`) describe with `is_shelved=True`
      so synthesis fetches via `@=<CL>`. Going through `#<rev>` would fail for
      pending adds because no submitted revision exists yet.
    - Pending CLs that have not been shelved raise PendingUnshelvedError so the
      caller can auto-shelve and retry.
    """
    rc, out, _ = run_p4(["describe", "-du", cl])
    if rc == 0 and not _is_pending(out) and has_describe_content(out):
        return out, False

    rc_s, out_s, _ = run_p4(["describe", "-du", "-S", cl])
    if rc_s == 0 and has_describe_content(out_s):
        return out_s, True

    if rc == 0 and _is_pending(out):
        raise PendingUnshelvedError(
            f"pending CL {cl} has no shelved content to review"
        )
    raise ValueError(f"no describe content found for CL {cl} (tried committed and shelved)")


def fetch_shelf_fingerprint(cl: str) -> ShelfScanResult:
    """Return shelf digests, actions, and scan status for a CL.

    Empty digests if no shelf exists. Uses `p4 -ztag fstat -Ol //...@=<CL>`;
    `-Ol` forces the per-revision `digest` field so the fingerprint is a
    content-hash of the shelved file (cheap -- no content download).

    Files shelved as deletes have no digest; recorded as empty string so the
    file's presence in the shelf is still part of the fingerprint.
    """
    rc, out, err = run_p4(["-ztag", "fstat", "-Ol", f"//...@={cl}"])
    if rc != 0:
        detail = err.strip() or out.strip()
        if "no such file" in detail.lower() or "no file(s)" in detail.lower():
            return ShelfScanResult()
        return ShelfScanResult(
            scan_ok=False,
            scan_reason=detail or f"exit {rc}",
        )
    digests: dict[str, str] = {}
    actions: dict[str, str] = {}
    for record in _read_ztag_records(out):
        depot = record.get("depotFile")
        if not depot:
            continue
        digests[depot] = record.get("digest", "")
        action = ""
        for field, value in record.items():
            if field in {"headAction", "action"}:
                action = value
        if action:
            actions[depot] = action
    return ShelfScanResult(digests=digests, actions=actions)


def _parse_opened_files(output: str) -> dict[str, str]:
    """Parse depot path and action pairs from `p4 -ztag opened`."""
    opened: dict[str, str] = {}
    for record in _read_ztag_records(output):
        depot = record.get("depotFile")
        action = record.get("action")
        if depot and action:
            opened[depot] = action
    return opened


def fetch_opened_files(cl: str) -> tuple[dict[str, str], list[dict[str, str]]]:
    """Return the CL's open depot paths and actions."""
    rc, out, err = run_p4(["-ztag", "opened", "-c", cl])
    if rc != 0:
        reason = err.strip() or out.strip() or f"exit {rc}"
        return {}, [{"scan": "shelf_opened", "reason": reason}]
    return _parse_opened_files(out), []


def shelf_divergence(
    cl: str,
    shelf_scan: ShelfScanResult,
    opened: Optional[dict[str, str]] = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return deterministic membership and action differences for a pending CL."""
    incomplete: list[dict[str, str]] = []
    if not shelf_scan.scan_ok:
        incomplete.append(
            {"scan": "shelf_fingerprint", "reason": shelf_scan.scan_reason}
        )
        return [], incomplete
    if opened is None:
        opened, incomplete = fetch_opened_files(cl)
        if incomplete:
            return [], incomplete
    shelf_fingerprint = shelf_scan.digests
    shelf_actions = shelf_scan.actions
    divergence: list[dict[str, str]] = []
    for depot in sorted(set(opened) - set(shelf_fingerprint)):
        divergence.append({"depot": depot, "kind": "opened after shelving"})
    for depot in sorted(set(shelf_fingerprint) - set(opened)):
        divergence.append({"depot": depot, "kind": "not open in CL"})
    for depot in sorted(set(opened) & set(shelf_fingerprint)):
        if shelf_actions.get(depot) and opened[depot] != shelf_actions[depot]:
            divergence.append({"depot": depot, "kind": "open action differs"})
    return divergence, incomplete


def _shelf_content_drift(
    shelf_fingerprint: dict[str, str],
    opened: dict[str, str],
    local_map: dict[str, Optional[str]],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Compare readable local files against the shelf and report skipped paths."""
    drift: list[dict[str, str]] = []
    incomplete: list[dict[str, str]] = []
    for depot in sorted(set(shelf_fingerprint) & set(opened)):
        digest = shelf_fingerprint[depot]
        local = local_map.get(depot)
        if not digest or not local:
            if digest and not local:
                incomplete.append(
                    {"scan": "shelf_drift", "reason": f"no local mapping for {depot}"}
                )
            continue
        try:
            local_digest = hashlib.md5(Path(local).read_bytes()).hexdigest().upper()
        except (OSError, ValueError) as exc:
            incomplete.append({"scan": "shelf_drift", "reason": f"could not hash {depot}: {exc}"})
            continue
        # The shelf digest is server-normalized; local line-ending differences
        # can false-positive, so this path warns rather than refuses.
        if local_digest != digest.upper():
            drift.append({"depot": depot, "local": local})
    return drift, incomplete


def auto_shelve_cl(cl: str) -> ShelfScanResult:
    """Run `p4 shelve -c <cl>` and return the resulting shelf fingerprint.

    Raises ValueError on shelve failure or if no shelved files appear afterward
    (pathological -- impossible because the caller only invokes this when
    the CL has open files but no shelf).
    """
    rc, out, err = run_p4(["shelve", "-c", cl])
    if rc != 0:
        raise ValueError(
            f"p4 shelve -c {cl} failed: {(err or out).strip() or '(no output)'}"
        )
    shelf_scan = fetch_shelf_fingerprint(cl)
    if not shelf_scan.digests:
        raise ValueError(
            f"p4 shelve -c {cl} reported success but no shelved files were found afterward"
        )
    return shelf_scan


def parse_description(describe_output: str) -> str:
    """Extract the indented description block following the `Change ...` header."""
    lines = describe_output.splitlines()
    desc_lines: list[str] = []
    in_desc = False
    for line in lines:
        if not in_desc:
            if line.startswith("Change "):
                in_desc = True
            continue
        if line.startswith("\t"):
            desc_lines.append(line[1:])
        elif desc_lines:
            break
    return "\n".join(desc_lines).strip()


def parse_depot_files(describe_output: str) -> list[str]:
    """Extract depot paths from `==== //depot/path#rev (type) ====` headers."""
    files: list[str] = []
    for line in describe_output.splitlines():
        m = _FILE_HEADER.match(line)
        if m:
            files.append(m.group(1))
    return files


def parse_file_actions(describe_output: str) -> dict[str, tuple[str, str]]:
    """Map depot path -> (rev, action) from 'Affected files ...' / 'Shelved files ...' sections.

    Lines look like: `... //depot/path#rev action` (action e.g. `add`, `edit`, `delete`, `move/add`).
    Stops parsing when `Differences ...` is reached.
    """
    actions: dict[str, tuple[str, str]] = {}
    in_section = False
    for line in describe_output.splitlines():
        if line.startswith("Affected files ...") or line.startswith("Shelved files ..."):
            in_section = True
            continue
        if not in_section:
            continue
        if line.startswith("Differences ..."):
            break
        m = _AFFECTED_LINE.match(line)
        if m:
            actions[m.group(1)] = (m.group(2), m.group(3))
    return actions


def _parse_p4_header(line: str) -> Optional[dict]:
    """Header matcher for the shared splitter."""
    m = _FILE_HEADER.match(line)
    if not m:
        return None
    return {"depot": m.group(1), "rev": m.group(2), "type": m.group(3)}


def split_diff_sections(diff_text: str) -> tuple[str, list[dict]]:
    """Split diff text into (preamble, [{depot, rev, type, header, body}, ...]) by file header."""
    return split_sections(diff_text, _parse_p4_header)


def _content_spec(
    depot_path: str, rev: str, cl: str, is_shelved: bool, is_delete: bool
) -> Optional[str]:
    """File spec addressing the content a synthesized hunk should show.

    - Shelved add/edit: `//depot/path@=<CL>` (shelved content at this CL)
    - Shelved delete:   `//depot/path#head` (head rev is the content about to be deleted)
    - Submitted add:    `//depot/path#<rev>` (content at the submitted rev)
    - Submitted delete: `//depot/path#<rev-1>` (content prior to deletion)

    Returns None when no addressable content exists (delete at rev 1).
    """
    escaped = P4SnapshotReader._escape_filespec(
        depot_path, preserve_encoded=True
    )
    if is_shelved:
        return f"{escaped}#head" if is_delete else f"{escaped}@={cl}"
    if is_delete:
        try:
            rev_num = int(rev)
        except ValueError:
            return None
        if rev_num <= 1:
            return None
        return f"{escaped}#{rev_num - 1}"
    return f"{escaped}#{rev}"


_UTF16_BOM_LE = b"\xff\xfe"
_UTF16_BOM_BE = b"\xfe\xff"


def _is_utf16_filetype(filetype: Optional[str]) -> bool:
    """True when a p4 filetype's base (before `+modifiers`) is exactly `utf16`."""
    if not filetype:
        return False
    return filetype.split("+", 1)[0].strip().lower() == "utf16"


def _decode_utf16_aware(data: bytes) -> str:
    """Decode raw file bytes as UTF-16 when a BOM or the classic every-other-
    byte-NUL pattern is present, else as UTF-8.

    Whether `p4 print` emits a `utf16`-typed file's bytes verbatim (as UTF-16)
    or translates them to the client charset (UTF-8) is `hypothesis:` here --
    untestable without a live p4 server in unicode mode. This function is
    correct under either reading: real UTF-16 bytes are recovered via the
    sniff; already-UTF-8 bytes carry neither a UTF-16 BOM nor the
    NUL-alternation pattern, so they use the UTF-8 branch.
    """
    if data[:2] in (_UTF16_BOM_LE, _UTF16_BOM_BE):
        return data.decode("utf-16", errors="replace")
    sample = data[:512]
    if len(sample) >= 4:
        even_nul = sum(1 for b in sample[0::2] if b == 0)
        odd_nul = sum(1 for b in sample[1::2] if b == 0)
        threshold = len(sample) // 4
        if even_nul > threshold or odd_nul > threshold:
            return data.decode("utf-16", errors="replace")
    return data.decode("utf-8", errors="replace")


def _fetch_content_bytes_via_outfile(spec: str) -> Optional[bytes]:
    """Fetch `spec`'s content as raw bytes via `p4 print -q -o <tmp>`.

    Writing to a file sidesteps `run_vcs`'s forced UTF-8 stdout decode (see
    its docstring in bootstrap_lib.code_review.pipeline), so the bytes read
    back are exactly what p4 wrote -- needed to sniff for UTF-16 before
    committing to a text decoding. Used only for utf16-typed files; every
    other filetype keeps the plain captured-stdout path.
    """
    fd, tmp_name = tempfile.mkstemp(prefix="prepare_review_print_")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        rc, _, _ = run_p4(["print", "-q", "-o", str(tmp_path), spec])
        if rc != 0:
            return None
        return tmp_path.read_bytes()
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass


def fetch_file_content(
    depot_path: str,
    rev: str,
    cl: str,
    is_shelved: bool,
    is_delete: bool,
    filetype: Optional[str] = None,
) -> Optional[str]:
    """Fetch file content via `p4 print -q` (see _content_spec for addressing).

    A `utf16`-typed file is fetched via a temp-file `-o` write and sniffed for
    a UTF-16 BOM / NUL-alternation pattern before deciding how to decode it --
    see `_fetch_content_bytes_via_outfile` and `_decode_utf16_aware`. This is
    a decoding concern only: `utf16` stays classified as text-like by
    `_is_text_filetype` (unchanged), so it keeps going through the normal
    add hunk synthesis rather than the binary-placeholder path.
    `filetype` defaults to `None`, which is never `utf16`, so every existing
    caller that does not pass it keeps the unchanged captured-stdout path.
    """
    spec = _content_spec(depot_path, rev, cl, is_shelved, is_delete)
    if spec is None:
        return None
    if _is_utf16_filetype(filetype):
        data = _fetch_content_bytes_via_outfile(spec)
        if data is None:
            return None
        return _decode_utf16_aware(data)
    rc, out, _ = run_p4(["print", "-q", spec])
    if rc != 0:
        return None
    return out


def fetch_filetype(
    depot_path: str, rev: str, cl: str, is_shelved: bool, is_delete: bool
) -> Optional[str]:
    """Look up the p4 filetype for a file omitted from the Differences section.

    Files with a ==== header carry their type inline; omitted files (e.g.
    pure adds in mixed shelved CLs) need an fstat. `type` is the open/shelved
    filetype; `headType` covers submitted revisions -- prefer `type`, fall
    back to `headType`. Returns None on any failure (caller defaults to text,
    the default behavior).
    """
    spec = _content_spec(depot_path, rev, cl, is_shelved, is_delete)
    if spec is None:
        return None
    rc, out, _ = run_p4(["fstat", "-T", "type,headType", spec])
    if rc != 0:
        return None
    found: dict[str, str] = {}
    for line in out.splitlines():
        for field in ("type", "headType"):
            prefix = f"... {field} "
            if line.startswith(prefix):
                found[field] = line[len(prefix):].strip()
    return found.get("type") or found.get("headType")


def fetch_file_size(
    depot_path: str, rev: str, cl: str, is_shelved: bool, is_delete: bool
) -> Optional[int]:
    """Byte size of the content a synthesized hunk would have shown.

    Uses `p4 fstat -Ol -T fileSize` (per-revision field; no content
    download). Returns None when the size is unavailable.
    """
    spec = _content_spec(depot_path, rev, cl, is_shelved, is_delete)
    if spec is None:
        return None
    rc, out, _ = run_p4(["fstat", "-Ol", "-T", "fileSize", spec])
    if rc != 0:
        return None
    for line in out.splitlines():
        if line.startswith("... fileSize "):
            try:
                return int(line[len("... fileSize "):].strip())
            except ValueError:
                return None
    return None


# p4 base filetypes whose content must not be inlined into a text diff.
# Substring "binary" covers binary/xbinary/ubinary/...; the named set covers
# the remaining non-text bases. Unknown or empty types default to text
# (the default behavior without a recognized non-text type).
_NON_TEXT_BASE_TYPES = {"apple", "resource", "tempobj", "ctempobj", "uresource"}


def _is_text_filetype(filetype: Optional[str]) -> bool:
    """True when a p4 filetype's base (before `+modifiers`) is text-like."""
    if not filetype:
        return True
    base = filetype.split("+", 1)[0].strip().lower()
    if "binary" in base:
        return False
    return base not in _NON_TEXT_BASE_TYPES


def _binary_placeholder(action_word: str, size: Optional[int]) -> str:
    """One-line stand-in for binary content we refuse to inline."""
    detail = f"{size} bytes" if size is not None else "size unknown"
    return f"(binary file {action_word}: {detail})\n"


def _delete_summary(filetype: Optional[str], size: Optional[int]) -> str:
    """One-line stand-in for a pure delete's content, which is never inlined.

    Every line of a pure delete is a removal; reviewers need only know the
    file is gone. Inlining it cost a `p4 print` per file and filled the chunks
    with text nobody reviews.
    """
    if not _is_text_filetype(filetype):
        return _binary_placeholder("deleted", size)
    detail = f"{size} bytes" if size is not None else "size unknown"
    return f"(file deleted: {detail}; content not shown)\n"


def fetch_delete_metadata(
    specs: dict[str, str],
) -> dict[str, tuple[Optional[str], Optional[int]]]:
    """(filetype, byte size) of the content each delete removes, by depot path.

    `specs` maps a depot path to the file spec of that content (see
    _content_spec). One `p4 -ztag fstat -Ol` covers `_P4_PATH_BATCH` specs: a
    per-file call costs a server round trip each, and a CL deleting hundreds
    of files spent most of an hour on them. A file the fstat does not report
    maps to (None, None), shown as "size unknown".
    """
    found: dict[str, tuple[Optional[str], Optional[int]]] = {}
    items = list(specs.items())
    for start in range(0, len(items), _P4_PATH_BATCH):
        batch = items[start:start + _P4_PATH_BATCH]
        _, out, _ = run_p4(
            ["-ztag", "fstat", "-Ol", "-T", "depotFile,headType,fileSize",
             *[spec for _, spec in batch]]
        )
        records = {
            record.get("depotFile", ""): record
            for record in _read_ztag_records(out, record_start_field="depotFile")
        }
        for depot, spec in batch:
            record = records.get(spec.rsplit("#", 1)[0], {})
            size_text = record.get("fileSize", "")
            size = int(size_text) if size_text.isdigit() else None
            found[depot] = (record.get("headType") or None, size)
    return found


def synthesize_add_hunk(content: str) -> str:
    """Produce a synthetic `@@ -0,0 +1,N @@` new-file hunk with `+` prefix on each line."""
    lines = content.splitlines()
    if not lines:
        return ""
    body = "\n".join(f"+{line}" for line in lines)
    return f"@@ -0,0 +1,{len(lines)} @@\n{body}\n"


def extract_diff(
    describe_output: str,
    actions: Optional[dict[str, tuple[str, str]]] = None,
    cl: str = "",
    is_shelved: bool = False,
) -> str:
    """Return diff content after `Differences ...`, completing add and delete sections.

    If `actions` is provided, an add-style section whose body has no `@@` hunk is filled
    with a synthesized new-file hunk, by fetching content via `p4 print`. A warning is
    emitted to stderr naming any add we could not synthesize. A delete-style section is
    never content-inlined: it gets a `_delete_summary` line whose type and size come from
    one batched fstat per `_P4_PATH_BATCH` deletes.

    Binary guard: non-text filetypes (binary, apple, resource, ...) are never
    content-inlined -- a shelved .uasset would mojibake-bloat the chunks. The
    type comes from the ==== header's `(type)` field, or `p4 fstat` for files
    omitted from Differences. Binary add/delete sections get a one-line
    `(binary file added: N bytes)` placeholder instead.
    """
    if "Differences ..." not in describe_output:
        return ""
    raw = describe_output.split("Differences ...", 1)[1].lstrip("\n")
    if not actions:
        return raw

    preamble, sections = split_diff_sections(raw)
    result_parts: list[str] = [preamble] if preamble else []
    synthesized_adds: list[str] = []
    summarized_deletes: list[str] = []
    delete_specs: dict[str, str] = {}
    for depot, (rev, action) in actions.items():
        spec = (
            _content_spec(depot, rev, cl, is_shelved, is_delete=True)
            if action in _DELETE_ACTIONS else None
        )
        if spec is not None:
            delete_specs[depot] = spec
    delete_meta = fetch_delete_metadata(delete_specs) if delete_specs else {}
    skipped_binaries: list[str] = []
    unhandled: list[tuple[str, str]] = []
    seen_depots: set[str] = set()

    for sec in sections:
        depot = sec["depot"]
        rev = sec["rev"]
        header = sec["header"]
        body = sec["body"]
        seen_depots.add(depot)

        if "@@" in body:
            result_parts.append(header + body)
            continue

        action_info = actions.get(depot)
        if action_info is None:
            result_parts.append(header + body)
            continue

        _, action = action_info
        is_add = action in _ADD_ACTIONS
        if action in _DELETE_ACTIONS:
            filetype, size = delete_meta.get(depot, (None, None))
            summary = _delete_summary(sec.get("type") or filetype, size)
            result_parts.append(header + body + summary)
            summarized_deletes.append(depot)
            continue
        if is_add and not _is_text_filetype(sec.get("type")):
            size = fetch_file_size(depot, rev, cl, is_shelved, is_delete=False)
            result_parts.append(header + body + _binary_placeholder("added", size))
            skipped_binaries.append(depot)
            continue
        if is_add:
            content = fetch_file_content(
                depot, rev, cl, is_shelved, is_delete=False, filetype=sec.get("type")
            )
            if content is not None:
                hunk = synthesize_add_hunk(content)
                result_parts.append(header + body + hunk)
                synthesized_adds.append(depot)
                continue
            unhandled.append((depot, action))

        result_parts.append(header + body)

    # Synthesize complete sections for files in `actions` that were omitted from
    # the Differences section entirely (e.g. mixed shelved CLs where pure-adds
    # only appear in "Shelved files ..." and never get a ==== header).
    for depot, (rev, action) in actions.items():
        if depot in seen_depots:
            continue
        if action in _DELETE_ACTIONS:
            # No ==== header; the batched fstat supplies the type. Unknown -> text.
            meta_type, size = delete_meta.get(depot, (None, None))
            filetype = meta_type or "text"
            result_parts.append(
                f"==== {depot}#{rev} ({filetype}) ====\n" + _delete_summary(filetype, size)
            )
            summarized_deletes.append(depot)
            continue
        if action not in _ADD_ACTIONS:
            continue
        # No ==== header to read the type from; ask fstat. Unknown -> text
        # (the historical hardcoded default).
        filetype = fetch_filetype(depot, rev, cl, is_shelved, is_delete=False) or "text"
        synthesized_header = f"==== {depot}#{rev} ({filetype}) ====\n"
        if not _is_text_filetype(filetype):
            size = fetch_file_size(depot, rev, cl, is_shelved, is_delete=False)
            placeholder = _binary_placeholder("added", size)
            result_parts.append(synthesized_header + placeholder)
            skipped_binaries.append(depot)
            continue
        content = fetch_file_content(
            depot, rev, cl, is_shelved, is_delete=False, filetype=filetype
        )
        if content is not None:
            result_parts.append(synthesized_header + synthesize_add_hunk(content))
            synthesized_adds.append(depot)
            continue
        unhandled.append((depot, action))

    if skipped_binaries:
        print(
            f"prepare_review: skipped binary content for {len(skipped_binaries)} file(s) "
            "(placeholder emitted): " + ", ".join(skipped_binaries),
            file=sys.stderr,
        )
    if synthesized_adds:
        print(
            f"prepare_review: synthesized add hunks for {len(synthesized_adds)} file(s): "
            + ", ".join(synthesized_adds),
            file=sys.stderr,
        )
    if summarized_deletes:
        print(
            f"prepare_review: summarized {len(summarized_deletes)} deleted file(s) "
            "without their content",
            file=sys.stderr,
        )
    if unhandled:
        items = ", ".join(f"{p} ({a})" for p, a in unhandled)
        print(
            f"prepare_review: WARNING: could not synthesize hunks for: {items}",
            file=sys.stderr,
        )

    return "".join(result_parts)


def _p4_diff_to_sections(diff_text: str) -> tuple[str, list[dict]]:
    """Adapter: p4-format diff string -> generic (preamble, [DiffSection]).

    The shared chunker in bootstrap_lib.code_review takes a list of vendor-
    neutral `{identifier, text}` dicts. p4's `==== //depot/path#rev ====`
    headers carry the depot path as the identifier; the full section text
    (header + hunks) becomes `text`.
    """
    preamble, sections = split_diff_sections(diff_text)
    return preamble, [
        {"identifier": s["depot"], "text": s["header"] + s["body"]}
        for s in sections
    ]


def resolve_local_paths(depot_paths: list[str]) -> dict[str, Optional[str]]:
    """Map each depot path to a local workspace path via `p4 -ztag where`.

    Returns {depot_path: local_path_or_None}. Files not in the workspace map to None.

    Batched in chunks of `_P4_PATH_BATCH` so bulk CLs don't trip the Windows
    CreateProcess command-line length limit (~32 KB).

    A batch's overall return code is non-zero when ANY argument in it is
    unmapped (e.g. `<path> - file(s) not in client view.`), but `p4 where`
    still emits ztag rows for every argument it COULD map. Stdout is parsed
    unconditionally so one unmapped file doesn't cost the rest of the batch
    its local paths; a batch is treated as empty only when stdout itself is
    empty.
    """
    result: dict[str, Optional[str]] = {p: None for p in depot_paths}
    if not depot_paths:
        return result

    for i in range(0, len(depot_paths), _P4_PATH_BATCH):
        chunk = depot_paths[i:i + _P4_PATH_BATCH]
        _, out, _ = run_p4(["-ztag", "where", *chunk])
        for record in _read_ztag_records(out, record_start_field="depotFile"):
            depot = record.get("depotFile")
            if depot and "path" in record:
                result[depot] = record["path"]
    return result


def compute_minimal_dirs(
    local_paths: list[Optional[str]],
    workspace_root: Optional[Path] = None,
) -> list[tuple[Path, bool]]:
    """Collapse parent directories of `local_paths` to the minimal covering set.

    Returns a list of (directory, recursive) pairs. `recursive=True` means scan
    `<dir>/...`; `recursive=False` means scan `<dir>/*` (immediate children only).

    Given file paths, returns the set of containing directories with descendants
    removed: e.g. {/a, /a/b, /c} collapses to [(/a, True), (/c, True)]. A single
    recursive `p4 reconcile -n <dir>/...` over each then covers everything.

    The workspace root is treated specially: it never absorbs descendants, and
    if it appears in the parent set it is returned with `recursive=False`. This
    prevents `p4 reconcile -n <root>/...` from crawling every untracked tree in
    the workspace when a CL happens to touch a root-level file.

    Non-existent paths and `None` entries are skipped (e.g. files outside the
    workspace, or whose parent directory was deleted as part of the CL).
    """
    ws_root = workspace_root.resolve() if workspace_root else None

    dirs: set[Path] = set()
    for p in local_paths:
        if not p:
            continue
        try:
            d = Path(p).parent.resolve()
        except OSError:
            continue
        if d.is_dir():
            dirs.add(d)
    if not dirs:
        return []

    root_present = ws_root in dirs
    # Exclude the workspace root from the descendant-collapse pass. Letting it
    # absorb deeper dirs would expand a single root-level file into a recursive
    # scan of the whole workspace.
    collapsable = [d for d in dirs if d != ws_root]

    # Sort shallowest-first so a kept ancestor is checked before its descendants.
    sorted_dirs = sorted(collapsable, key=lambda d: len(d.parts))
    minimal: list[tuple[Path, bool]] = []
    kept_paths: list[Path] = []
    for d in sorted_dirs:
        if any(kept == d or kept in d.parents for kept in kept_paths):
            continue
        kept_paths.append(d)
        minimal.append((d, True))

    if root_present:
        minimal.append((ws_root, False))
    return minimal


def _p4_paths_for_dir_specs(dir_specs: list[tuple[Path, bool]]) -> list[str]:
    """Convert scan directories to recursive or immediate-child file specs."""
    return [
        f"{directory}/..." if recursive else f"{directory}/*"
        for directory, recursive in dir_specs
    ]


def find_unreconciled(
    dir_specs: list[tuple[Path, bool]]
) -> tuple[list[dict], list[dict]]:
    """Run `p4 -ztag reconcile -n` over `dir_specs` and return unreconciled files.

    `dir_specs` is a list of (directory, recursive) pairs. Recursive entries are
    scanned as `<dir>/...`; non-recursive entries as `<dir>/*` (immediate
    children only -- used for the workspace root to avoid crawling the whole
    tree).

    Returns `(items, incomplete)`. Each `items` entry:
    {"local": <path>, "depot": <path>, "action": "add"|"edit"|"delete"}.
    `.p4ignore` is honored by p4. Files already opened in any pending CL are skipped.
    A single p4 invocation handles all specs at once (batched -- see
    `_P4_PATH_BATCH`).

    A batch failing for a reason other than "no file(s) to reconcile" (a p4
    error, no workspace, an unreachable server, ...) is NOT folded into an
    empty `items` list -- that would read identically to "ran and found
    nothing" to a caller, the exact ambiguity this scan exists to avoid (see
    the module docstring's `hygiene_incomplete` key). Instead each such batch
    contributes one `{"scan": "unreconciled", "reason": <detail>}` entry to
    `incomplete`, and the scan continues with the remaining batches -- a
    partial hygiene failure must not abort the whole prepare.
    """
    if not dir_specs:
        return [], []
    specs = _p4_paths_for_dir_specs(dir_specs)

    items: list[dict] = []
    incomplete: list[dict] = []
    for i in range(0, len(specs), _P4_PATH_BATCH):
        chunk = specs[i:i + _P4_PATH_BATCH]
        rc, out, err = run_p4(["-ztag", "reconcile", "-n", *chunk])
        # rc != 0 with "no file(s) to reconcile" means nothing to report -- not an error.
        if rc != 0 and "no file(s) to reconcile" not in (err + out):
            reason = err.strip() or out.strip() or f"exit {rc}"
            print(
                f"prepare_review: reconcile check failed (rc={rc}): {reason}",
                file=sys.stderr,
            )
            incomplete.append({"scan": "unreconciled", "reason": reason})
            continue
        items.extend(_parse_reconcile_output(out))
    return items, incomplete


def _partition_own_depot_files(
    items: list[dict],
    own_depot_files: set[str],
    actions: dict[str, tuple[str, str]],
) -> tuple[list[dict], list[dict]]:
    """Split reconcile hits into (unreconciled, stale_open) by CL ownership.

    `p4 reconcile -n` can report a file already open in the CL under some
    action-transition sequences (opened for edit then deleted locally, or
    opened for delete then recreated) even though nothing was forgotten --
    the file is already part of the CL. A hit whose depot path is not owned
    by the CL passes through to `unreconciled` unchanged.

    A hit that IS owned by the CL carries real submit-blocking signal when
    reconcile's proposed action is `delete` (the CL has the file open for
    edit, but it is missing from the workspace) or `add` (the CL has the
    file open for delete, but it is present on disk). Those become
    `stale_open` entries, with `open_action` taken from the CL's own parsed
    actions (not the reconcile row). Any other proposed action on an owned
    depot path (e.g. a spurious `edit` re-detection) carries neither signal
    and is dropped entirely, matching how ownership filtering worked before
    `stale_open` existed.
    """
    unreconciled: list[dict] = []
    stale_open: list[dict] = []
    for item in items:
        depot = item.get("depot")
        if depot not in own_depot_files:
            unreconciled.append(item)
            continue
        proposed = item.get("action")
        if proposed == "delete":
            workspace_state = "missing"
        elif proposed == "add":
            workspace_state = "present"
        else:
            continue
        open_action = actions.get(depot, ("", ""))[1]
        stale_open.append(
            {
                "depot": depot,
                "local": item.get("local") or None,
                "open_action": open_action,
                "workspace_state": workspace_state,
            }
        )
    return unreconciled, stale_open


def _parse_reconcile_output(out: str) -> list[dict]:
    items: list[dict] = []
    for record in _read_ztag_records(out):
        action = record.get("action")
        local = record.get("clientFile")
        if action in _RECONCILE_ACTIONS and local:
            items.append(
                {
                    "local": local,
                    "depot": record.get("depotFile", ""),
                    "action": action,
                }
            )
    return items


def _parse_default_open_output(out: str) -> list[dict[str, str]]:
    """Parse depot path, client path, and action from ztag opened records."""
    items: list[dict[str, str]] = []
    for record in _read_ztag_records(out, record_start_field="depotFile"):
        depot = record.get("depotFile")
        local = record.get("clientFile")
        action = record.get("action")
        if depot and local and action:
            items.append({"local": local, "depot": depot, "action": action})
    return items


def find_default_open(
    dir_specs: list[tuple[Path, bool]],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return files open in the default CL under the reconcile scan paths."""
    if not dir_specs:
        return [], []
    specs = _p4_paths_for_dir_specs(dir_specs)
    items: list[dict[str, str]] = []
    incomplete: list[dict[str, str]] = []
    for i in range(0, len(specs), _P4_PATH_BATCH):
        chunk = specs[i:i + _P4_PATH_BATCH]
        rc, out, err = run_p4(["-ztag", "opened", "-c", "default", *chunk])
        detail = err.strip() or out.strip()
        no_open_files = "not opened on this client" in (out + err).lower()
        if rc != 0 and not no_open_files:
            reason = detail or f"exit {rc}"
            print(
                f"prepare_review: default changelist check failed (rc={rc}): {reason}",
                file=sys.stderr,
            )
            incomplete.append({"scan": "default_open", "reason": reason})
            continue
        items.extend(_parse_default_open_output(out))
    return items, incomplete


def find_unresolved(cl: str) -> tuple[list[dict], list[dict]]:
    """Run `p4 -ztag resolve -n -c <CL>` and return unresolved files in this CL.

    Returns `(items, incomplete)`. Each `items` entry: {"local": <path>,
    "depot": <path>, "resolve_type": <p4 resolveType>, "from_file": <source>}.

    p4 exits non-zero with "no file(s) to resolve" when the CL is clean -- that
    isn't an error. On any other failure, `items` is `[]` (no invented
    findings) but `incomplete` carries one `{"scan": "unresolved", "reason":
    <detail>}` entry, so a caller can tell "ran, found nothing" from "did not
    run" -- an empty `unresolved` alone would look identical to a submittable
    CL. The review still proceeds; this scan failing is not fatal to the
    prepare.
    """
    rc, out, err = run_p4(["-ztag", "resolve", "-n", "-c", cl])
    if rc != 0 and "no file(s) to resolve" not in (err + out):
        reason = err.strip() or out.strip() or f"exit {rc}"
        print(
            f"prepare_review: resolve check failed (rc={rc}): {reason}",
            file=sys.stderr,
        )
        return [], [{"scan": "unresolved", "reason": reason}]

    items: list[dict] = []
    for record in _read_ztag_records(out):
        local = record.get("clientFile", "")
        depot = record.get("toFile", "")
        if local or depot:
            items.append(
                {
                    "local": local,
                    "depot": depot,
                    "resolve_type": record.get("resolveType", ""),
                    "from_file": record.get("fromFile", ""),
                }
            )
    return items, []


def get_workspace_root() -> tuple[Optional[Path], Optional[str]]:
    """Get clientRoot and clientName from one `p4 -ztag info` call."""
    rc, out, _ = run_p4(["-ztag", "info"])
    if rc != 0:
        return None, None
    workspace_root: Optional[Path] = None
    client_name: Optional[str] = None
    for record in _read_ztag_records(out):
        if "clientRoot" in record:
            workspace_root = Path(record["clientRoot"])
        if "clientName" in record:
            value = record["clientName"]
            if value and value.lower() not in {"unknown", "*unknown*"}:
                client_name = value
    return workspace_root, client_name


def materialize_preimage(
    depot: str, action: str, bundle_dir: Path, base_revision: str | None = None
) -> Optional[str]:
    """Write the exact describe base revision into the bundle; return its path.

    An add-style action (add / branch / move/add / import) has no prior
    content, so returns None -- the subject-lens reviewer treats every finding
    as attributable. Pending review capture passes ``base_revision`` from the
    accepted describe record. The #have fallback remains for older direct
    callers only.
    """
    if action in _ADD_ACTIONS:
        return None
    dest = bundle_dir / preimage_relpath(depot)
    dest.parent.mkdir(parents=True, exist_ok=True)
    escaped = P4SnapshotReader._escape_filespec(depot, preserve_encoded=True)
    spec = f"{escaped}#{base_revision}" if base_revision else f"{escaped}#have"
    rc, _, _ = run_p4(["print", "-q", "-o", str(dest), spec])
    if rc != 0:
        return None
    return str(dest)


@dataclass
class _ShelfState:
    """Describe and shelf observations that build_bundle's phases share.

    Several phases read the shelf lazily and record what they saw, so a later
    phase reuses an earlier observation instead of querying P4 again.
    """

    describe: str = ""
    is_shelved: bool = False
    shelf_observed: Optional[ShelfScanResult] = None
    auto_shelved: bool = False
    shelf_fingerprint: dict[str, str] = field(default_factory=dict)
    shelf_scan_incomplete: list[dict[str, str]] = field(default_factory=list)
    opened: Optional[dict[str, str]] = None
    opened_incomplete: list[dict[str, str]] = field(default_factory=list)

    @property
    def pending(self) -> bool:
        return _is_pending(self.describe)

    @property
    def shelf_not_yet_visible(self) -> bool:
        """A pending shelved describe whose shelf fingerprint was still empty."""
        return self.pending and self.is_shelved and not self.shelf_observed.digests


def _foreign_skip(scan: str, foreign_change: dict[str, str]) -> dict[str, str]:
    """The hygiene_incomplete entry for a scan skipped on a foreign client's CL."""
    return {
        "scan": scan,
        "reason": f"skipped for foreign client {foreign_change['client']}",
    }


def _capture_change(
    cl: str, bundle_dir: Path, workspace_view: Optional[WorkspaceView]
) -> _ShelfState:
    """Phase 1: read the describe and the first shelf fingerprint (F0)."""
    state = _ShelfState()
    if workspace_view is not None:
        state.shelf_observed = ShelfScanResult(
            digests=workspace_view.digests, actions=workspace_view.actions
        )
        state.describe, state.is_shelved = workspace_view.describe, False
        return state
    # F0 precedes the describe so one Seam B attempt is genuinely bracketed:
    # fingerprint -> describe/actions/content/queries -> fingerprint. Pending
    # unshelved changes replace this empty observation with the post-shelve F0.
    state.shelf_observed = fetch_shelf_fingerprint(cl)
    try:
        state.describe, state.is_shelved = fetch_describe(cl)
    except PendingUnshelvedError:
        _shelve_unshelved_change(cl, bundle_dir, state)
    return state


def _shelve_unshelved_change(cl: str, bundle_dir: Path, state: _ShelfState) -> None:
    """Auto-shelve a pending CL with no shelf, unless one appeared meanwhile."""
    # A shelf can appear after fetch_describe reports an unshelved CL.
    # Recheck at that boundary, preserve a shelf created by another
    # process, and use this observation as F0 for the accepted describe.
    state.shelf_observed = fetch_shelf_fingerprint(cl)
    if not state.shelf_observed.scan_ok:
        raise ValueError(
            f"could not check CL {cl} for a shelf before auto-shelve: "
            f"{state.shelf_observed.scan_reason}"
        )
    if state.shelf_observed.digests:
        state.describe, state.is_shelved = fetch_describe(cl)
        return
    # auto_shelve_cl fetches and validates the post-shelve fingerprint;
    # capture that result instead of making another post-shelve query.
    state.shelf_observed = auto_shelve_cl(cl)
    state.shelf_fingerprint = state.shelf_observed.digests
    review_shelf.record_created(
        _review_cl_dir(bundle_dir), cl, state.shelf_observed.digests, state.shelf_observed.actions
    )
    state.describe, state.is_shelved = fetch_describe(cl)
    state.auto_shelved = True


def _foreign_owner(describe: str, client_name: Optional[str]) -> Optional[dict[str, str]]:
    """The CL's owner when it belongs to a client other than this workspace's."""
    change_owner = _parse_change_owner(describe)
    if (
        change_owner is not None
        and client_name is not None
        and change_owner["client"] != client_name
    ):
        return change_owner
    return None


def _refuse_foreign_claims(
    cl: str, claim_globs: list[str], foreign_change: Optional[dict[str, str]]
) -> None:
    if claim_globs and foreign_change is not None:
        raise ValueError(
            f"CL {cl} belongs to foreign client {foreign_change['client']}; "
            f"claim pre-images require its client workspace -- "
            f"re-run without --claim for a plain informational review"
        )


def _check_shelf_divergence(
    cl: str, state: _ShelfState, foreign_change: Optional[dict[str, str]]
) -> None:
    """Refuse a pending shelf whose membership or actions differ from its open files."""
    if not (state.pending and state.is_shelved and not state.auto_shelved):
        return
    if state.shelf_observed is None:
        state.shelf_observed = fetch_shelf_fingerprint(cl)
    divergence = []
    if foreign_change is not None:
        state.opened_incomplete = [_foreign_skip("shelf_opened", foreign_change)]
    if state.shelf_observed.scan_ok and foreign_change is None:
        state.opened, state.opened_incomplete = fetch_opened_files(cl)
        if not state.opened_incomplete:
            divergence, divergence_incomplete = shelf_divergence(
                cl, state.shelf_observed, state.opened
            )
            state.opened_incomplete += divergence_incomplete
    elif not state.shelf_observed.scan_ok:
        state.shelf_scan_incomplete = [
            {
                "scan": "shelf_fingerprint",
                "reason": state.shelf_observed.scan_reason,
            }
        ]
    if divergence:
        details = "; ".join(
            f"{item['depot']} ({item['kind']})" for item in divergence
        )
        raise ValueError(
            f"CL {cl} shelf does not match its open files: {details}; "
            f"repair with p4 shelve -f -c {cl}"
        )


def _refuse_submitted_claims(cl: str, claim_globs: list[str], state: _ShelfState) -> None:
    # Claim pre-images are materialized from the workspace's #have revision,
    # which for a SUBMITTED CL is POST-change once the workspace has synced past
    # it -- so attribution silently inverts. The skill's scope already excludes
    # submitted CLs; guard the --claim path explicitly with an actionable error.
    # Without --claim, submitted CLs remain reviewable as plain informational
    # reviews (behavior untouched).
    if claim_globs and not state.pending:
        raise ValueError(
            f"CL {cl} is submitted; claim pre-images require a pending CL -- "
            f"re-run without --claim for a plain informational review"
        )


def _shelf_drift_scan(
    cl: str,
    state: _ShelfState,
    foreign_change: Optional[dict[str, str]],
    local_map: dict[str, Optional[str]],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Warn when a pending shelf's content differs from the workspace files."""
    if foreign_change is not None:
        return [], [_foreign_skip("shelf_drift", foreign_change)]
    shelf_drift: list[dict[str, str]] = []
    shelf_drift_incomplete: list[dict[str, str]] = []
    if not (state.pending and state.is_shelved):
        return shelf_drift, shelf_drift_incomplete
    if state.shelf_observed is not None and state.shelf_observed.scan_ok:
        if state.opened is None:
            state.opened, state.opened_incomplete = fetch_opened_files(cl)
        if not state.opened_incomplete:
            shelf_drift, shelf_drift_incomplete = _shelf_content_drift(
                state.shelf_observed.digests, state.opened, local_map
            )
    if shelf_drift:
        paths = ", ".join(item["depot"] for item in shelf_drift)
        print(
            f"prepare_review: shelf content differs from the workspace for {paths}",
            file=sys.stderr,
        )
    return shelf_drift, shelf_drift_incomplete


def _repository_path(
    depot: str, local_map: dict[str, Optional[str]], workspace_root: Optional[Path]
) -> str:
    local = local_map.get(depot)
    if workspace_root is None or not local:
        return depot
    try:
        return Path(local).resolve().relative_to(workspace_root.resolve()).as_posix()
    except (OSError, ValueError):
        return depot


def _changed_file_records(
    depot_files: list[str],
    local_map: dict[str, Optional[str]],
    workspace_root: Optional[Path],
) -> list[dict]:
    return [
        {
            "identifier": depot,
            "depot": depot,
            "local": local_map.get(depot),
            "repository_path": _repository_path(depot, local_map, workspace_root),
        }
        for depot in depot_files
    ]


def _materialize_pre_images(
    files: list[dict],
    actions: dict[str, tuple[str, str]],
    claim_globs: list[str],
    bundle_dir: Path,
) -> None:
    """Attach immutable pre-images to the files of a locally owned pending CL.

    A submitted or foreign-client review has no supported pinned base view, so
    the caller deliberately leaves the post-image precondition unmet there.
    For a locally owned pending shelf, use each describe record's exact base
    revision. Within that set, a claimed file always needs one (the triviality
    guard reads it) and every other file needs one only when a registered
    mechanical check reads the post-image -- each costs a `p4 print`, so on a
    large CL the difference is one round-trip per file. An unclaimed delete
    has no post-image for a check to read, so it never needs one. Asking the registry
    rather than assuming means this widens by itself when the first
    structured-parse check lands. `action` remains an output field only for
    claims; assemble_bundle strips it from generic changed-file records.
    """
    scan_needs_pre_image = requires_pre_image()
    for f in files:
        base_revision, action = actions.get(f["identifier"], ("", ""))
        if not (
            (scan_needs_pre_image and action not in _DELETE_ACTIONS)
            or matches_claim(f["identifier"], claim_globs)
        ):
            continue
        f["action"] = action
        f["pre_image"] = materialize_preimage(
            f["depot"], action, bundle_dir, base_revision
        )
        f["pre_image_is_empty"] = action in _ADD_ACTIONS


def _snapshot_seed(
    client_name: Optional[str],
    actions: dict[str, tuple[str, str]],
    shelf: ShelfScanResult,
) -> Optional[str]:
    """The Seam B seed, or None when the shelf and the describe disagree."""
    canonical_actions = "\n".join(
        f"{depot}\0{revision}\0{action}"
        for depot, (revision, action) in sorted(actions.items())
    )
    canonical_fingerprint = "\n".join(
        f"{depot}\0{digest}" for depot, digest in sorted(shelf.digests.items())
    )
    seed_digest = hashlib.sha256(
        (canonical_fingerprint + "\n" + canonical_actions).encode("utf-8")
    ).hexdigest()
    if set(shelf.digests) != set(actions) or any(
        shelf.actions.get(depot, action) != action
        for depot, (_, action) in actions.items()
    ):
        return None
    return f"p4:{client_name}:{seed_digest}"


def _pre_image_text(file: dict) -> Optional[str]:
    if file.get("pre_image_is_empty"):
        return ""
    if file.get("pre_image"):
        try:
            return Path(file["pre_image"]).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None
    return None


def _markdown_post_image(
    cl: str, file: dict, revision: str, action: str, section: dict, expected: str
) -> tuple[Optional[bytes], Optional[str], bool]:
    """Capture a changed Markdown file's shelved post-image.

    Returns (post-image bytes, diagnostic, seed still valid). The seed is
    invalidated only when the shelf content contradicts the captured diff or
    the shelf fingerprint.
    """
    reconstructed = build_snapshot(
        file["repository_path"], section["text"], pre_image_text=_pre_image_text(file)
    ).post_image_text
    if reconstructed is None and action in _ADD_ACTIONS:
        reconstructed = ""
    if reconstructed is None:
        return None, "could not reconstruct changed Markdown post-image", True
    if len(reconstructed.encode("utf-8")) > MAX_SOURCE_BYTES:
        return None, "changed Markdown post-image exceeds source limit", True
    content = fetch_file_content(
        file["depot"], revision, cl, is_shelved=True, is_delete=False
    )
    if content is None:
        return None, "could not fetch changed Markdown shelf content", True
    if reconstructed != "\n".join(content.splitlines()):
        return None, "changed Markdown content did not match captured diff", False
    data = content.encode("utf-8")
    actual = hashlib.md5(data).hexdigest().upper()
    if expected and actual != expected:
        return None, "changed Markdown digest did not match shelf fingerprint", False
    return data, None, True


def _path_effect(
    cl: str,
    file: dict,
    actions: dict[str, tuple[str, str]],
    shelf: ShelfScanResult,
    section: Optional[dict],
) -> tuple[PathEffect, bool]:
    """One file's Seam B path effect, and whether the snapshot seed survives it."""
    revision, action = actions.get(file["depot"], ("", ""))
    repository_path = file["repository_path"]
    if action in _DELETE_ACTIONS:
        return PathEffect(repository_path, "delete", cl), True
    expected = shelf.digests.get(file["depot"], "").upper()
    data: bytes | None = None
    diagnostic = None
    seed_valid = True
    if section is not None and repository_path.lower().endswith((".md", ".markdown")):
        data, diagnostic, seed_valid = _markdown_post_image(
            cl, file, revision, action, section, expected
        )
    effect = PathEffect(
        repository_path,
        "add" if action in _ADD_ACTIONS else "edit",
        cl,
        post_image=data,
        post_size=len(data) if data is not None else 0,
        post_identity=expected or None,
        post_image_error=diagnostic,
    )
    return effect, seed_valid


def _seam_b_capture(
    cl: str,
    state: _ShelfState,
    foreign_change: Optional[dict[str, str]],
    workspace_root: Optional[Path],
    client_name: Optional[str],
    actions: dict[str, tuple[str, str]],
    files: list[dict],
    sections: list[dict],
) -> tuple[bool, Optional[str], list[PathEffect]]:
    """Seam B: (supported, snapshot seed, path effects) for a local pending shelf."""
    seam_b_supported = (
        foreign_change is None
        and state.pending
        and state.is_shelved
        and workspace_root is not None
    )
    if seam_b_supported and state.shelf_observed is None:
        state.shelf_observed = fetch_shelf_fingerprint(cl)
    shelf = state.shelf_observed
    if not (seam_b_supported and shelf is not None and shelf.scan_ok and shelf.digests):
        return False, None, []
    snapshot_seed = _snapshot_seed(client_name, actions, shelf)
    sections_by_depot = {section["identifier"]: section for section in sections}
    path_effects: list[PathEffect] = []
    for file in files:
        effect, seed_valid = _path_effect(
            cl, file, actions, shelf, sections_by_depot.get(file["depot"])
        )
        path_effects.append(effect)
        if not seed_valid:
            snapshot_seed = None
    return True, snapshot_seed, path_effects


def _shelf_moved_during_capture(
    cl: str, state: _ShelfState, snapshot_seed: Optional[str]
) -> bool:
    """Read the closing fingerprint and report whether the capture is unusable."""
    final_fingerprint = fetch_shelf_fingerprint(cl)
    return (
        snapshot_seed is None
        or state.shelf_observed is None
        or not final_fingerprint.scan_ok
        or final_fingerprint.digests != state.shelf_observed.digests
        or final_fingerprint.actions != state.shelf_observed.actions
    )


def _omit_local_link_targets(core: dict) -> None:
    """Drop the snapshot-dependent link check from a capture the shelf invalidated."""
    for entry in [*core.get("claimed_files", []), *core.get("diff_chunks", [])]:
        scan = entry.get("mechanical_scan", {})
        for record in scan.get("files", []):
            record["checks_run"] = [
                check for check in record.get("checks_run", []) if check != "local_link_targets"
            ]
            record["findings"] = [
                finding for finding in record.get("findings", [])
                if finding.get("check") != "local_link_targets"
            ]
            record.setdefault("diagnostics", []).append(
                "local_link_targets omitted because the P4 shelf changed during capture"
            )
    core.pop("snapshot_identity", None)


def _hygiene_scans(
    cl: str,
    foreign_change: Optional[dict[str, str]],
    core: dict,
    workspace_root: Optional[Path],
    depot_files: list[str],
    actions: dict[str, tuple[str, str]],
) -> tuple[dict[str, list[dict]], list[dict[str, str]]]:
    """Forgotten-file, default-changelist, and unresolved scans for the bundle."""
    # Foreign ownership is determined before this phase. Keep every client-local
    # scan inside the non-foreign branch so reviewer workspace state cannot be
    # attributed to the CL author.
    if foreign_change is not None:
        findings: dict[str, list[dict]] = {
            "unreconciled": [], "default_open": [], "stale_open": [], "unresolved": [],
        }
        incomplete = [
            _foreign_skip(scan, foreign_change)
            for scan in ("unreconciled", "default_open", "unresolved")
        ]
        return findings, incomplete
    # Seed the hygiene scan from files BEFORE routing, not from changed_files
    # alone. assemble_bundle has already stripped claimed and machine-emitted
    # identifiers out of changed_files (their own contract routes them to
    # claimed_files / machine_emitted_files instead), so a fully-claimed CL
    # would otherwise collapse to an empty changed_files, compute_minimal_dirs
    # would return [], find_unreconciled would short-circuit, and p4 would
    # never be invoked -- the forgotten-files gate would report clean without
    # running. Mirrors git-kit's hygiene_sources.
    hygiene_sources = (
        core["changed_files"]
        + core.get("claimed_files", [])
        + (core.get("machine_emitted_files") or core.get("generated_files") or [])
    )
    minimal_dirs = compute_minimal_dirs(
        [f["local"] for f in hygiene_sources], workspace_root
    )
    unreconciled_raw, unreconciled_incomplete = find_unreconciled(minimal_dirs)
    unreconciled, stale_open = _partition_own_depot_files(
        unreconciled_raw, set(depot_files), actions
    )
    default_open, default_open_incomplete = find_default_open(minimal_dirs)
    unresolved, unresolved_incomplete = find_unresolved(cl)
    findings = {
        "unreconciled": unreconciled,
        "default_open": default_open,
        "stale_open": stale_open,
        "unresolved": unresolved,
    }
    return findings, unreconciled_incomplete + default_open_incomplete + unresolved_incomplete


def _ledger_fields(
    cl: str,
    actions: dict[str, tuple[str, str]],
    state: _ShelfState,
    ledger_path: Optional[Path],
) -> tuple[str, list]:
    """Declined-findings ledger baseline and hits for this CL.

    The baseline folds the CL's shelf fingerprint (content) and per-file
    (rev, action) map (identity) into one token: when the author reshelves /
    edits / the CL's revisions move, the baseline changes and previously-declined
    findings re-surface. The shelf observation is reused when one was captured;
    otherwise it is a cheap `fstat -Ol` (no content download), tolerant of an
    absent shelf.
    """
    if state.shelf_observed is None:
        state.shelf_observed = fetch_shelf_fingerprint(cl)
    ledger_baseline = ledger.baseline_token(
        {"actions": actions, "shelf": state.shelf_observed.digests}
    )
    ledger_hits = ledger.ledger_hits(ledger_path or _ledger_path(), cl, ledger_baseline)
    return ledger_baseline, ledger_hits


def _bundle_record(
    cl: str,
    description: str,
    workspace_root: Optional[Path],
    core: dict,
    hygiene: dict[str, list[dict]],
    hygiene_incomplete: list[dict[str, str]],
    shelf_drift: list[dict[str, str]],
    state: _ShelfState,
    ledger_baseline: str,
    ledger_hits: list,
    claim_globs: list[str],
    foreign_change: Optional[dict[str, str]],
) -> dict:
    """The bundle.json record, in its published key order."""
    bundle: dict = {
        "cl": cl,
        "description": description,
        "project_root": str(workspace_root) if workspace_root else None,
        "bundle_dir": core["bundle_dir"],
        "diff_chunks": core["diff_chunks"],
        "changed_files": core["changed_files"],
        "unique_claude_mds": core["unique_claude_mds"],
        "unreconciled": hygiene["unreconciled"],
        "default_open": hygiene["default_open"],
        "stale_open": hygiene["stale_open"],
        "unresolved": hygiene["unresolved"],
        "hygiene_incomplete": hygiene_incomplete,
        "shelf_drift": shelf_drift,
        "submit_gates": core["submit_gates"],
        "auto_shelved": state.auto_shelved,
        "shelf_fingerprint": state.shelf_fingerprint,
        "change_id": cl,
        "ledger_baseline": ledger_baseline,
        "ledger_hits": ledger_hits,
        "mechanical_check_phrases": core["mechanical_check_phrases"],
        "mechanical_contract": core["mechanical_contract"],
    }
    if core.get("snapshot_identity") is not None:
        bundle["snapshot_identity"] = core["snapshot_identity"]
    if claim_globs:
        bundle["claimed_files"] = core.get("claimed_files", [])
    if foreign_change is not None:
        bundle["foreign_change"] = foreign_change
    # Read NEW-key-or-OLD-key: a bootstrap predating the machine_emitted rename
    # still writes `generated_files`. Tolerating both spellings keeps this kit
    # order-free against the bootstrap half of the rename -- reading only the new
    # key against an older bootstrap would silently drop the "not reviewed"
    # section for files that are ALREADY excluded from the diff chunks.
    emitted = core.get("machine_emitted_files") or core.get("generated_files")
    if emitted:
        bundle["machine_emitted_files"] = emitted
    return bundle


def _rebuild(
    cl: str,
    bundle_dir: Path,
    claim_globs: list[str],
    ledger_path: Optional[Path],
    review_machine_emitted: bool,
) -> dict:
    """Run build_bundle's single permitted Seam B retry."""
    return build_bundle(
        cl,
        bundle_dir,
        claim_globs=claim_globs,
        ledger_path=ledger_path,
        review_machine_emitted=review_machine_emitted,
        _seam_b_retry=True,
    )


def build_bundle(
    cl: str,
    bundle_dir: Path,
    claim_globs: Optional[list[str]] = None,
    ledger_path: Optional[Path] = None,
    review_machine_emitted: bool = False,
    _seam_b_retry: bool = False,
    workspace_view: Optional[WorkspaceView] = None,
) -> dict:
    """Gather CL context, partition diff into chunks on disk, return the index bundle.

    Writes per-file diff fragments under `<bundle_dir>/chunks/chunk-NNN.diff`
    (created if missing; stale chunks removed). The returned dict carries
    `bundle_dir`, `diff_chunks` index, and per-`changed_files` `chunk_index`
    -- the diff text itself is NOT inlined, so the bundle stays small enough
    for downstream stdout / consumer ingestion.

    If the CL is pending with no shelved content, runs `p4 shelve -c <cl>` so
    the diff is fetchable, records `auto_shelved=True` plus the resulting
    shelf fingerprint, and expects a later `--cleanup <bundle_dir>` invocation
    to delete the shelf iff its fingerprint still matches.

    When `claim_globs` is non-empty, changed files whose depot path matches a
    claim pattern are held back from the generic reviewers (see
    assemble_bundle): their pre-image is materialized into the bundle and they
    are surfaced under a top-level `claimed_files` list instead of
    `changed_files`. When empty the bundle is byte-identical to a bundle built
    without claims.

    Machine-emitted files -- detected from a content signature OR from living
    under a path a plugin declares that it writes (bootstrap_lib.code_review
    .machine_emitted and .machine_emitted_paths) -- are likewise held back from
    the reviewers and surfaced under a top-level `machine_emitted_files` list,
    because the review target is the GENERATOR, not its output.
    `review_machine_emitted=True` disables that exclusion for an author who
    explicitly wants the full review.

    With `workspace_view` the CL's shelf is never read: the view's describe
    text and fingerprint stand in for `p4 describe -S` and the shelf scan, and
    every shelf-only step (auto-shelve, divergence and drift scans, the Seam B
    capture) is skipped, as it is for a submitted CL.
    """
    claim_globs = claim_globs or []
    state = _capture_change(cl, bundle_dir, workspace_view)
    if state.shelf_not_yet_visible and not _seam_b_retry:
        return _rebuild(cl, bundle_dir, claim_globs, ledger_path, review_machine_emitted)

    workspace_root, client_name = get_workspace_root()
    foreign_change = _foreign_owner(state.describe, client_name)
    _refuse_foreign_claims(cl, claim_globs, foreign_change)
    _check_shelf_divergence(cl, state, foreign_change)
    _refuse_submitted_claims(cl, claim_globs, state)

    description = parse_description(state.describe)
    actions = parse_file_actions(state.describe)
    diff = extract_diff(
        state.describe, None if workspace_view else actions, cl, state.is_shelved
    )
    # `actions` is the canonical per-file list (Affected/Shelved files section).
    # Pure-add files in mixed shelved CLs may be absent from the Differences
    # section entirely, so deriving the file list from ==== headers undercounts.
    depot_files = list(actions.keys())
    local_map = resolve_local_paths(depot_files)
    shelf_drift, shelf_drift_incomplete = _shelf_drift_scan(
        cl, state, foreign_change, local_map
    )

    preamble, sections = _p4_diff_to_sections(diff)
    files = _changed_file_records(depot_files, local_map, workspace_root)
    if foreign_change is None and state.pending:
        _materialize_pre_images(files, actions, claim_globs, bundle_dir)
    seam_b_supported, snapshot_seed, path_effects = _seam_b_capture(
        cl, state, foreign_change, workspace_root, client_name, actions, files, sections
    )

    skip_machine_emitted_scan = (
        foreign_change is not None and not review_machine_emitted
    )
    machine_emitted_incomplete: list[dict[str, str]] = []
    if skip_machine_emitted_scan:
        machine_emitted_incomplete = [_foreign_skip("machine_emitted", foreign_change)]
    core = assemble_bundle(
        preamble=preamble,
        sections=sections,
        files=files,
        bundle_dir=bundle_dir,
        max_chunk_bytes=MAX_CHUNK_BYTES,
        workspace_root=workspace_root,
        description=description,
        claim_globs=claim_globs,
        # Deliberately the OLD kwarg spelling. p4-kit and bootstrap are
        # versioned and cached independently, so a new p4-kit routinely runs
        # against a published bootstrap that predates the machine_emitted
        # rename and accepts only `review_generated` -- passing the new name
        # there raises TypeError on every review. The post-rename
        # assemble_bundle still accepts this spelling as a deprecated alias,
        # so the old name works against both. Retire per rename-spec H.2.
        # Machine-emitted detection prefers local file bytes when available.
        # A foreign CL maps to reviewer bytes, so disable that classification
        # rather than excluding shelf content based on another workspace.
        review_generated=review_machine_emitted or skip_machine_emitted_scan,
        snapshot_seed=snapshot_seed,
        path_effects=tuple(path_effects),
        snapshot_reader=(P4SnapshotReader(workspace_root) if seam_b_supported else None),
        mechanical_contract=2,
    )
    if seam_b_supported and _shelf_moved_during_capture(cl, state, snapshot_seed):
        if not _seam_b_retry:
            retried = _rebuild(cl, bundle_dir, claim_globs, ledger_path, review_machine_emitted)
            if state.auto_shelved:
                retried["auto_shelved"] = True
                retried["shelf_fingerprint"] = state.shelf_fingerprint
            return retried
        _omit_local_link_targets(core)

    hygiene, scan_incomplete = _hygiene_scans(
        cl, foreign_change, core, workspace_root, depot_files, actions
    )
    # A failed scan must never serialize as an empty list indistinguishable
    # from "ran and found nothing" -- hygiene_incomplete is always present
    # (empty when all applicable scans ran cleanly) and names which scan(s)
    # could not complete and why. See find_unreconciled / find_unresolved.
    hygiene_incomplete = (
        scan_incomplete
        + state.shelf_scan_incomplete
        + state.opened_incomplete
        + shelf_drift_incomplete
        + machine_emitted_incomplete
    )
    ledger_baseline, ledger_hits = _ledger_fields(cl, actions, state, ledger_path)

    return _bundle_record(
        cl, description, workspace_root, core, hygiene, hygiene_incomplete,
        shelf_drift, state, ledger_baseline, ledger_hits, claim_globs, foreign_change,
    )


_FREEZE_SCHEMA_VERSION = 1
_SNAP_DIR_NAME = re.compile(r"^snap-[0-9a-f]{12}$")


def load_freeze_record(arg: str, cl: str) -> tuple[dict, Path]:
    """Read a snapshot_review.py freeze record for `cl`; return (record, its dir).

    The record directory is the snapshot's bundle directory, so it must be
    `<reviews root>/<cl>/snap-<12 hex>` -- anything else is refused rather than
    written into.
    """
    path = Path(arg)
    if path.is_dir():
        path = path / "freeze.json"
    if not path.is_file():
        raise ValueError(f"no freeze record at {arg}")
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("schema_version") != _FREEZE_SCHEMA_VERSION:
        raise ValueError(f"unsupported freeze record schema in {path}")
    if record.get("cl") != cl:
        raise ValueError(f"freeze record {path} is for CL {record.get('cl')}, not CL {cl}")
    directory = path.parent.resolve()
    if (
        directory.parent != (DEFAULT_BUNDLE_ROOT / cl).resolve()
        or not _SNAP_DIR_NAME.match(directory.name)
    ):
        raise ValueError(f"freeze record {path} is not under {DEFAULT_BUNDLE_ROOT / cl}/snap-<id>")
    return record, directory


def _require_frozen_shelf(cl: str, record: dict, when: str) -> ShelfScanResult:
    """The live shelf must still be the one the record froze."""
    scan = fetch_shelf_fingerprint(cl)
    if not scan.scan_ok:
        raise ValueError(f"could not read the shelf of CL {cl} {when}: {scan.scan_reason}")
    live = {depot: digest.upper() for depot, digest in scan.digests.items()}
    frozen = {depot: digest.upper() for depot, digest in record["fingerprint"].items()}
    if live != frozen or scan.actions != record["actions"]:
        raise ValueError(
            f"CL {cl}'s shelf changed since snapshot {record['snapshot']} was frozen ({when}); "
            f"freeze again with snapshot_review.py freeze {cl}"
        )
    return scan


def _frozen_relpath(depot: str) -> str:
    """Workspace-independent location of a depot file inside `<bundle>/tree/`."""
    return depot.lstrip("/")


def _print_have(depot: str, rev: str, filetype: str) -> str:
    """The content of `depot#rev` (the revision the workspace file was opened from)."""
    spec = P4SnapshotReader._escape_filespec(depot, preserve_encoded=True) + f"#{rev}"
    if _is_utf16_filetype(filetype):
        data = _fetch_content_bytes_via_outfile(spec)
        if data is None:
            raise ValueError(f"could not print {depot}#{rev}")
        return _decode_utf16_aware(data)
    rc, out, err = run_p4(["print", "-q", spec])
    if rc != 0:
        raise ValueError(f"could not print {depot}#{rev}: {(err or out).strip() or f'exit {rc}'}")
    return out


def _workspace_section(
    depot: str, info: dict, action: str, frozen: Path, delete_size: Optional[int] = None
) -> str:
    """One `==== depot#rev (type) ====` section of the diff for a frozen workspace file.

    A delete is summarized from `delete_size` (see fetch_delete_metadata), never printed.
    """
    rev, filetype = info["rev"], info["type"]
    header = f"==== {depot}#{rev} ({filetype}) ====\n\n"
    is_add = action in _ADD_ACTIONS
    if action in _DELETE_ACTIONS:
        return header + _delete_summary(filetype, delete_size)
    if not _is_text_filetype(filetype):
        word = "added" if is_add else "modified"
        return header + _binary_placeholder(word, frozen.stat().st_size)
    data = frozen.read_bytes()
    post = _decode_utf16_aware(data) if _is_utf16_filetype(filetype) else data.decode("utf-8", errors="replace")
    if is_add:
        return header + synthesize_add_hunk(post)
    pre = _print_have(depot, rev, filetype)
    lines = difflib.unified_diff(pre.splitlines(), post.splitlines(), lineterm="", n=3)
    # Drop the `---`/`+++` pair: p4's own diff output starts at the first hunk.
    return header + "".join(line + "\n" for line in list(lines)[2:])


def workspace_view(cl: str, record: dict, tree: Path) -> WorkspaceView:
    """Build the describe text and fingerprint a `workspace` freeze record stands for.

    The header and description come from `p4 describe -s` (the CL must still be
    pending); the file list and every hunk come from the record and the frozen
    copies under `tree`, so nothing here reads the CL's shelf.
    """
    files = record.get("files")
    if record.get("source") != "workspace" or not isinstance(files, dict) or not files:
        raise ValueError(f"freeze record for CL {cl} is not a workspace snapshot")
    rc, out, err = run_p4(["describe", "-s", cl])
    if rc != 0:
        raise ValueError(f"p4 describe -s {cl} failed: {(err or out).strip() or f'exit {rc}'}")
    head: list[str] = []
    for line in out.splitlines():
        if line.startswith(("Affected files ...", "Shelved files ...", "Jobs fixed ...", "Differences ...")):
            break
        head.append(line)
    head_text = "\n".join(head).rstrip("\n")
    if not any(line.startswith("Change ") for line in head):
        raise ValueError(f"p4 describe -s {cl} printed no Change header")
    if not _is_pending(head_text):
        raise ValueError(f"CL {cl} is no longer pending; its workspace snapshot cannot be reviewed")
    actions = dict(record["actions"])
    parts = [head_text, "", "Affected files ...", ""]
    parts += [f"... {depot}#{files[depot]['rev']} {actions[depot]}" for depot in sorted(files)]
    parts += ["", "Differences ...", ""]
    delete_meta = fetch_delete_metadata({
        depot: P4SnapshotReader._revision_spec(depot, files[depot]["rev"])
        for depot in sorted(files)
        if actions[depot] in _DELETE_ACTIONS
    })
    sections: list[str] = []
    for depot in sorted(files):
        frozen = tree / _frozen_relpath(depot)
        if actions[depot] not in _DELETE_ACTIONS and not frozen.is_file():
            raise ValueError(
                f"the frozen copy of {depot} is missing from {tree} (was the snapshot's tree dropped?)"
            )
        size = delete_meta.get(depot, (None, None))[1]
        sections.append(_workspace_section(depot, files[depot], actions[depot], frozen, size))
    describe = "\n".join(parts) + "\n" + "".join(sections)
    return WorkspaceView(
        describe=describe,
        digests={depot: digest.upper() for depot, digest in record["fingerprint"].items()},
        actions=actions,
    )


def build_snapshot_bundle(
    cl: str,
    record_arg: str,
    claim_globs: Optional[list[str]] = None,
    ledger_path: Optional[Path] = None,
    review_machine_emitted: bool = False,
) -> tuple[dict, Path]:
    """Build the bundle for a frozen shelf (`--snapshot <record>`).

    The bundle directory is the record's own `snap-<id>` directory, so two
    reviews of one CL never share chunks. The shelf must equal the frozen
    fingerprint before and after the build. Every non-delete CL file is printed
    from the shelf into `<bundle>/tree/<depot path>`; a generic changed file's
    `local` then points at that frozen copy (its workspace path stays as
    `live_local`), and a claimed file gains `frozen` while its `local` stays in
    the workspace, where md-domain resolves links and siblings. When the freeze
    created the shelf, `auto_shelved` and `shelf_fingerprint` come from it so the
    step-10 cleanup removes that shelf.
    """
    record, bundle_dir = load_freeze_record(record_arg, cl)
    source = record.get("source", "shelf")
    if source not in {"shelf", "workspace"}:
        raise ValueError(f"freeze record for CL {cl} has unknown source {source!r}")
    tree = bundle_dir / "tree"
    frozen: dict[str, str] = {}
    if source == "workspace":
        # The copies were made at freeze time; the shelf is not read at all.
        bundle = build_bundle(
            cl,
            bundle_dir,
            claim_globs=claim_globs,
            ledger_path=ledger_path,
            review_machine_emitted=review_machine_emitted,
            workspace_view=workspace_view(cl, record, tree),
        )
        for depot, action in sorted(record["actions"].items()):
            if action not in _DELETE_ACTIONS:
                frozen[depot] = str(tree / _frozen_relpath(depot))
    else:
        _require_frozen_shelf(cl, record, "before prepare")
        bundle = build_bundle(
            cl,
            bundle_dir,
            claim_globs=claim_globs,
            ledger_path=ledger_path,
            review_machine_emitted=review_machine_emitted,
        )
        scan = _require_frozen_shelf(cl, record, "after prepare")
        for depot, action in sorted(record["actions"].items()):
            if action in _DELETE_ACTIONS:
                continue
            dest = tree / _frozen_relpath(depot)
            dest.parent.mkdir(parents=True, exist_ok=True)
            spec = P4SnapshotReader._escape_filespec(depot, preserve_encoded=True) + f"@={cl}"
            rc, out, err = run_p4(["print", "-q", "-o", str(dest), spec])
            if rc != 0 or not dest.is_file():
                raise ValueError(
                    f"could not print {depot} from the shelf of CL {cl}: "
                    f"{(err or out).strip() or f'exit {rc}'}"
                )
            frozen[depot] = str(dest)
    for entry in bundle["changed_files"]:
        path = frozen.get(entry.get("depot", ""))
        if path:
            entry["live_local"] = entry.get("local")
            entry["local"] = path
    for entry in bundle.get("claimed_files", []):
        path = frozen.get(entry.get("depot", ""))
        if path:
            entry["frozen"] = path
    if record.get("auto_shelved"):
        bundle["auto_shelved"] = True
        bundle["shelf_fingerprint"] = scan.digests
    bundle["snapshot"] = {
        "cl": cl,
        "id": record["snapshot"],
        "source": source,
        "record": str(bundle_dir / "freeze.json"),
        "frozen_root": str(tree),
        "live_root": bundle.get("project_root"),
        "auto_shelved": bool(record.get("auto_shelved")),
    }
    return bundle, bundle_dir


def _review_cl_dir(bundle_dir: Path) -> Path:
    """`<reviews>/<CL>`, the directory that holds review-shelf.json.

    An inline review's bundle directory is that directory itself; a snapshot's
    is its `snap-<id>` child.
    """
    return bundle_dir.parent if _SNAP_DIR_NAME.match(bundle_dir.name) else bundle_dir


def cleanup_auto_shelve(bundle_dir: Path) -> int:
    """Delete the auto-created shelf for `bundle_dir`'s CL iff it still matches.

    Reads bundle.json. If `auto_shelved` is false we did not create the shelf
    and exit silently. Otherwise re-fingerprints the live shelf and compares
    to the recorded fingerprint:
      - exact match  -> `p4 shelve -d -c <cl>`, brief stderr confirmation.
      - any mismatch -> leave the shelf alone, brief stderr explanation.
      - shelf gone   -> nothing to delete, brief stderr note.

    Deterministic: no inference, no force, no inferring author intent. The
    user's shelved work is never overwritten.
    """
    bundle_path = bundle_dir / "bundle.json"
    if not bundle_path.is_file():
        print(
            f"prepare_review --cleanup: no bundle.json in {bundle_dir}",
            file=sys.stderr,
        )
        return 1
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    if not bundle.get("auto_shelved"):
        return 0
    cl = bundle["cl"]
    cl_dir = _review_cl_dir(bundle_dir)
    recorded = bundle.get("shelf_fingerprint", {})
    current = fetch_shelf_fingerprint(cl).digests
    if not current:
        review_shelf.forget(cl_dir)
        print(
            f"prepare_review: CL {cl} shelf already gone; nothing to clean up.",
            file=sys.stderr,
        )
        return 0
    if current != recorded:
        # Someone reshelved: the shelf is theirs now, so the review stops
        # claiming it.
        review_shelf.forget(cl_dir)
        print(
            f"prepare_review: CL {cl} shelf changed since review prep; "
            f"leaving in place (your work is preserved).",
            file=sys.stderr,
        )
        return 0
    rc, _, err = run_p4(["shelve", "-d", "-c", cl])
    if rc != 0:
        print(
            f"prepare_review: p4 shelve -d -c {cl} failed: {err.strip() or '(no output)'}",
            file=sys.stderr,
        )
        return 1
    review_shelf.forget(cl_dir)
    print(
        f"prepare_review: deleted auto-created shelf for CL {cl}.",
        file=sys.stderr,
    )
    return 0


def _usage() -> int:
    print(
        "Usage: prepare_review.py <CL> [--snapshot <freeze record>] [--claim <glob> ...] [--review-machine-emitted]\n"
        "       prepare_review.py --cleanup <bundle_dir>\n"
        "       prepare_review.py --ledger-record <declined.json>",
        file=sys.stderr,
    )
    return 2


def main(argv: list[str]) -> int:
    # `p4` missing from PATH surfaces as subprocess.run's FileNotFoundError from
    # deep inside whichever p4 call happens to run first (describe, reconcile,
    # shelve fingerprinting, ...) -- catch it here, once, rather than in every
    # call site, and exit with the same convention a build_bundle ValueError
    # uses (1) instead of letting it escape as an unhandled traceback.
    try:
        if len(argv) == 3 and argv[1] == "--cleanup":
            return cleanup_auto_shelve(Path(argv[2]))
        if len(argv) == 3 and argv[1] == "--ledger-record":
            try:
                n = ledger.record_from_file(_ledger_path(), Path(argv[2]))
            except (OSError, ValueError) as e:
                print(f"Error: {e}", file=sys.stderr)
                return 1
            print(f"prepare_review: recorded {n} declined finding(s) into the ledger.", file=sys.stderr)
            return 0
        rest = list(argv[1:])
        snapshot_record: Optional[str] = None
        if "--snapshot" in rest:
            i = rest.index("--snapshot")
            if i + 1 >= len(rest) or rest[i + 1].startswith("-"):
                print("Error: --snapshot requires a freeze record path", file=sys.stderr)
                return 2
            snapshot_record = rest[i + 1]
            del rest[i:i + 2]
            if "--snapshot" in rest:
                print("Error: --snapshot given more than once", file=sys.stderr)
                return 2
        try:
            positionals, claim_globs, review_machine_emitted = _parse_args(rest)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        if len(positionals) != 1 or positionals[0].startswith("-"):
            return _usage()
        cl = positionals[0]
        # Validate before building bundle_dir from the unvalidated positional --
        # "../../foo" would otherwise write outside the reviews root and "."
        # would write into the root itself, beside ledger.json, where the
        # stale-chunk sweep operates.
        if not re.fullmatch(r"[0-9]+", cl):
            print(f"Error: CL must be a positive integer, got {cl!r}", file=sys.stderr)
            return 2
        if snapshot_record is not None:
            try:
                bundle, bundle_dir = build_snapshot_bundle(
                    cl,
                    snapshot_record,
                    claim_globs=claim_globs,
                    review_machine_emitted=review_machine_emitted,
                )
            except ValueError as e:
                print(f"Error: {e}", file=sys.stderr)
                return 1
            return emit_bundle(bundle, bundle_dir)
        bundle_dir = DEFAULT_BUNDLE_ROOT / cl
        bundle_dir.mkdir(parents=True, exist_ok=True)
        try:
            bundle = build_bundle(
                cl,
                bundle_dir,
                claim_globs=claim_globs,
                review_machine_emitted=review_machine_emitted,
            )
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        return emit_bundle(bundle, bundle_dir)
    except FileNotFoundError as e:
        missing = e.filename or "p4"
        print(
            f"Error: '{missing}' executable not found. p4-kit requires the "
            "Helix Core Command-Line Client (p4) to be installed and on PATH.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
