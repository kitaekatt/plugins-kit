"""VCS-neutral back-half of the code-review preparation pipeline.

Both git-kit and p4-kit prepare-review scripts share the same shape:

    VCS front-half (kit-specific)          Shared back-half (this module)
    -----------------------------          ------------------------------
    fetch diff text                   ->   split_sections(diff_text, parse_header)
    run `git`/`p4` subprocesses       ->   run_vcs(executable, args)
    resolve per-file local paths      ->   assemble_bundle(...): chunk + write +
                                           CLAUDE.md walk + submit-gate scan
    add VCS-specific bundle fields    ->   emit_bundle(bundle, bundle_dir)

Each kit keeps a pure VCS front-half (range/CL resolution, diff fetching,
header parsing, hygiene checks) and delegates the format-neutral mechanics
here. Chunking policy lives in chunking.py; CLAUDE.md collection and
submit-gate parsing live in claude_mds.py -- this module composes them.
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

from bootstrap_lib.code_review.chunking import (
    DiffSection,
    partition_sections_into_chunks,
    write_chunks,
)
from bootstrap_lib.code_review import lane_prompts
from bootstrap_lib.code_review.claude_mds import (
    collect_claude_mds,
    collect_submit_gates,
)
from bootstrap_lib.code_review.machine_emitted import (
    detect_machine_emitted,
    local_size,
)
from bootstrap_lib.code_review.machine_emitted_paths import (
    declared_generated_rules,
    match_declared_path,
)
from bootstrap_lib.code_review.review_exclusions import (
    match_exclusion,
    relative_identifier,
    resolve_exclusions,
)
from bootstrap_lib.code_review.mechanical import (
    REGISTRY,
    build_snapshot,
    resolve_checks,
    scan_file,
)
from bootstrap_lib.code_review.mechanical import structured_parse
from bootstrap_lib.code_review.mechanical_repository import (
    PathEffect,
    REGISTRY as REPOSITORY_REGISTRY,
    SnapshotReader,
    scan_repository,
)
from bootstrap_lib.code_review._globs import _matches_one_glob, matches_claim
from bootstrap_lib.code_review.triviality import (
    mechanical_checks,
    mechanical_findings,
    triviality_profile,
)


# ---------------------------------------------------------------------------
# Claim matching (subject-lens review contributor support).
# ---------------------------------------------------------------------------
#
# A "claimed" changed file is one a subject-lens reviewer (skills-kit md-domain
# audit) owns: it is pulled OUT of the generic reviewer fan-out (its diff excluded from
# the chunks, its record moved to `claimed_files`) but REMAINS in the CLAUDE.md
# ruleset collection and submit-gate machinery. Matching is by claim glob, and
# lives here (shared) so a kit front-half and the back-half agree on exactly
# which files are claimed. Front-halves use it to decide which pre-images to
# materialize; assemble_bundle uses it to do the exclusion + routing.


def canonical_local(local: Optional[str]) -> Optional[str]:
    """Canonicalize an emitted local path so it agrees with the CLAUDE.md chain.

    The CLAUDE.md ancestor walk (`collect_claude_mds`) resolve()s every path, so
    on a case-insensitive filesystem (Windows) its entries carry the canonical
    drive/component casing. A front-half's raw `local` may NOT: p4's
    `p4 where` emits a lowercase drive letter (`d:/dev/...`) while the resolved
    chain carries `D:/dev/...`, so a consumer comparing a claimed file's `local`
    against its own `claude_mds` self-entry (md-domain audit's
    "ancestorClaudeMdPaths = claude_mds minus the subject's own local") fails to
    remove the subject and treats every CLAUDE.md as its own parent.

    Routing the emitted `local` through the SAME resolve() the chain uses makes
    the two agree byte-for-byte. Idempotent for an already-resolved path (git
    resolves its locals at enumeration, so this is a no-op there). Falsy input
    (a file with no workspace mapping) passes through unchanged.
    """
    if not local:
        return local
    try:
        return str(Path(local).resolve())
    except OSError:
        return local


def preimage_relpath(identifier: str) -> str:
    """Deterministic bundle-relative path for a claimed file's pre-image.

    Basenames collide across directories (`a/CLAUDE.md`, `b/CLAUDE.md`), so a
    short content-independent hash of the full identifier disambiguates. The
    kit front-half writes the materialized pre-image to
    `<bundle_dir>/<preimage_relpath(identifier)>`.
    """
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", identifier).strip("-")
    digest = hashlib.sha1(identifier.encode("utf-8")).hexdigest()[:8]
    return f"pre-images/{safe}-{digest}" if safe else f"pre-images/{digest}"


def annotate_triviality(entry: dict, section_text: str) -> None:
    """Attach the pure-mechanical triviality profile to a claimed-file entry.

    Reads the entry's materialized `pre_image` (None for an add) and computes
    `trivial` + `trivial_reasons` from the file's diff hunks; for a trivial file
    it ALSO computes `trivial_checks` (an ASCII scan and an absolute-path scan
    over the changed lines) the skip section reports honestly. Mutates `entry`
    in place. Fails closed -- an unreadable pre-image or unparseable diff yields
    `trivial=False`, so the full review is always the fallback. VCS-neutral; see
    bootstrap_lib.code_review.triviality.
    """
    pre_path = entry.get("pre_image")
    pre_text: Optional[str] = None
    if pre_path:
        try:
            pre_text = Path(pre_path).read_text(encoding="utf-8")
        except OSError:
            pre_text = None
    profile = triviality_profile(section_text, pre_text)
    entry["trivial"] = profile["trivial"]
    entry["trivial_reasons"] = profile["reasons"]
    if profile["trivial"]:
        entry["trivial_checks"] = mechanical_checks(section_text)
    # Located findings for the lane that WILL review this file. Computed
    # regardless of `trivial`, because being skipped was never a reason to
    # scan and being reviewed was never a reason not to: the scan answers its
    # own questions, and the reviewer's remaining scope is what changes.
    entry["mechanical_findings"] = mechanical_findings(section_text)


def _review_pre_image_text(entry: dict) -> Optional[str]:
    """Read the materialized review pre-image, never the live file."""
    if entry.get("pre_image_is_empty"):
        return ""
    pre_path = entry.get("pre_image")
    if not pre_path:
        return None
    try:
        return Path(pre_path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def run_vcs(
    executable: str,
    args: list[str],
    cwd: Optional[Path] = None,
    timeout: float = 60.0,
) -> tuple[int, str, str]:
    """Run a VCS command, return (returncode, stdout, stderr).

    Forces UTF-8 decoding with errors='replace': non-Latin-1 file content
    (CJK, emoji) in diffs would abort the subprocess reader on Windows,
    whose default text decoder is the system ANSI codepage (cp1252 on
    en-US/en-GB). None stdout/stderr coalesce to ''.

    `timeout` is a bounded, finite default -- an unreachable server hangs
    `subprocess.run` forever with nothing passed, so every caller is bounded
    whether or not it names its own value. A caller that wants a different
    bound (e.g. a kit resolving its own environment-variable override) passes
    `timeout` explicitly; this function exposes only the parameter, never an
    environment variable of its own. `subprocess.TimeoutExpired` is caught and
    normalized into the same `(rc, out, err)` failure shape every other
    failure already takes -- never raised past this function.
    """
    try:
        proc = subprocess.run(
            [executable, *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(cwd) if cwd else None,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return (
            1,
            "",
            f"{executable} {' '.join(args)} timed out after {timeout}s",
        )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def split_sections(
    diff_text: str,
    parse_header: Callable[[str], Optional[dict]],
) -> tuple[str, list[dict]]:
    """Split diff text into (preamble, sections) at file-header lines.

    `parse_header(line)` receives each line stripped of its trailing
    newline. It returns None for non-header lines, or a dict of
    kit-specific identifying fields (e.g. {"path": ...} for git,
    {"depot": ..., "rev": ..., "type": ...} for p4) for a header line.

    Each returned section is the parse_header dict plus:
    - "header": the raw header line (newline included)
    - "body":   every subsequent line up to the next header

    Lines before the first header accumulate into `preamble`.

    Note: the header matcher is a callable rather than a regex because
    git's header parsing is quote-aware (spaced and C-quoted paths) and
    cannot be expressed as a single pattern.
    """
    preamble_lines: list[str] = []
    sections: list[dict] = []
    # Body lines are collected in a list and joined once: appending to a str
    # held in a dict copies it every time, which made one multi-megabyte file
    # cost tens of seconds.
    bodies: list[list[str]] = []
    current: Optional[list[str]] = None
    for line in diff_text.splitlines(keepends=True):
        fields = parse_header(line.rstrip("\n"))
        if fields is not None:
            section = dict(fields)
            section["header"] = line
            sections.append(section)
            current = []
            bodies.append(current)
        elif current is None:
            preamble_lines.append(line)
        else:
            current.append(line)
    for section, body in zip(sections, bodies):
        section["body"] = "".join(body)
    return "".join(preamble_lines), sections


def assemble_bundle(
    preamble: str,
    sections: list[DiffSection],
    files: list[dict],
    bundle_dir: Path,
    max_chunk_bytes: int,
    workspace_root: Optional[Path],
    claim_globs: Optional[list[str]] = None,
    review_machine_emitted: Optional[bool] = None,
    review_generated: Optional[bool] = None,
    snapshot_seed: Optional[str] = None,
    path_effects: Optional[tuple[PathEffect, ...]] = None,
    snapshot_reader: Optional[SnapshotReader] = None,
    mechanical_contract: int = 1,
    description: Optional[str] = None,
) -> dict:
    """Chunk the diff to disk and build the VCS-neutral bundle core.

    Args:
        preamble:   unattributed diff text before the first file section.
        sections:   vendor-neutral [{identifier, text}] diff sections
                    (the kit's `_*_diff_to_sections` adapter output).
        files:      one dict per changed file. Required keys:
                    - "identifier": the chunk-map key -- must equal the
                      matching section's identifier (git path, depot path).
                    - "local": absolute local path as str, or None/'' when
                      the file has no workspace mapping (skips the
                      CLAUDE.md walk for that file).
                    Every OTHER key (e.g. "path", "status", "depot") is
                    passed through verbatim to the output entry.
        bundle_dir: bundle directory (created if missing).
        max_chunk_bytes: per-chunk byte cap for the partitioner.
        workspace_root: stops the CLAUDE.md ancestor walk and anchors
                    submit-gate scope matching; None means filesystem root.
        claim_globs: OPTIONAL claim patterns (e.g. ["**/CLAUDE.md",
                    "**/SKILL.md"]); a `!`-prefixed pattern EXCLUDES, and wins
                    over every positive (see matches_claim). When non-empty,
                    files whose identifier matches are EXCLUDED from the diff
                    chunks and the
                    `changed_files` list (a subject-lens reviewer owns them),
                    and instead emitted under a new `claimed_files` key -- but
                    they STILL contribute to `unique_claude_mds` and the
                    submit-gate scan. When None/empty the returned dict is
                    byte-identical to the pre-claim contract (no `claimed_files`
                    key), so existing callers are unaffected.
        review_machine_emitted: OPTIONAL override. False (default) EXCLUDES
                    every machine-emitted file from the diff chunks and the
                    `changed_files` list and surfaces it under
                    `machine_emitted_files` instead; True disables detection
                    entirely and reviews those files like any other. The
                    override exists for the author or user who explicitly asks
                    for the full review.
        review_generated: DEPRECATED spelling of `review_machine_emitted`,
                    accepted so a consumer predating the rename keeps working.
                    Passing both with DIFFERENT values raises TypeError rather
                    than guessing which one the caller meant.
        mechanical_contract: Consumer capability. Default 1 retains added-line
                    structured parsing and excludes Python syntax. Version 2
                    permits whole-post-image first-diagnostic syntax results.
        description: OPTIONAL change description. When given (a string, empty
                    included), every diff chunk also gets one Agent lane brief
                    per reviewer lane (see write_lane_briefs), indexed under the
                    chunk's "lane_briefs"; None writes no briefs.

    Returns the shared bundle fields:
        {"bundle_dir", "diff_chunks", "changed_files",
         "unique_claude_mds", "submit_gates", "unchunked_files"}
    plus "claimed_files" when claim_globs is non-empty, plus
    "machine_emitted_files" (and its `generated_files` compat alias) when any
    changed file was detected as machine-emitted. With neither present the dict
    is byte-identical to the pre-claim contract.

    Machine-emitted-file detection is a UNION of three independent axes, and never
    size-alone -- a large hand-written file is still chunked and fully reviewed:

      1. CONTENT -- a machine-emitted-artifact banner in the file's leading
         added lines, or in its leading lines on disk
         (bootstrap_lib.code_review.machine_emitted).
      2. DECLARED PATH -- the file lives under a path a plugin declares that it
         writes, e.g. a project's durable plugin-data directory
         (bootstrap_lib.code_review.machine_emitted_paths). This axis is what
         catches a generator that emits NO banner: nothing in such a file's
         bytes says a tool wrote it, but its location does, by construction.
      3. CONFIGURED PATH -- the file's workspace-relative path matches a glob
         in the user or project `review_exclusions.yaml`
         (bootstrap_lib.code_review.review_exclusions). This axis is what
         catches an asset the project's own tooling regenerates with neither a
         banner nor a plugin declaration. A malformed layer raises.

    A machine-emitted file contributes NO chunks and no reviewer lanes, because
    the review target is its GENERATOR, which is reviewed separately as ordinary
    source. It is never a pass: the skill renders it as an honest "not
    reviewed".

    Either axis OUTRANKS a claim. Detection runs over every changed file and a
    match removes the identifier from `claimed_idents`, so a claimed file that is
    machine-emitted is reported under `machine_emitted_files` and NOT under
    `claimed_files`; the two lists are disjoint. A claim promises a specialist
    reviewer only for reviewable AUTHORED files -- classification precedes
    routing, because a subject-lens auditor can act on a finding in generated
    output no more than the generic lanes can.

    Each machine_emitted_files entry is the input dict verbatim (identifier
    retained), plus "machine_emitted_axis" ("content", "declared_path" or
    "configured_path"), "machine_emitted_signature" (the matched signature,
    path-rule label, or "<layer> review_exclusions.yaml: <glob>") and
    "size_bytes" (the on-disk size, falling back to the diff section's byte
    length when the file has no readable local path). Each entry ALSO carries
    the pre-rename "generated_axis" / "generated_signature" spellings with
    identical values (see the compat aliases below).

    Each changed_files entry is the input dict minus internal snapshot fields
    and "identifier", plus
    "chunk_index" (int or None when absent from the diff; the FIRST chunk of a
    file split across several, which then also carries "chunk_indices", every
    chunk holding a part of it, in order), "claude_mds"
    (nearest-ancestor-first absolute paths) and "mechanical_findings". Each
    claimed_files entry is the input dict verbatim (identifier retained),
    carrying whatever the front-half attached (local, status/action,
    pre_image), PLUS the pure-mechanical triviality profile: "trivial" (bool),
    "trivial_reasons" (machine-readable disqualifier codes, [] when trivial),
    "mechanical_findings", and -- only when trivial -- "trivial_checks"
    ({"ascii_clean", "no_abs_paths"} over the changed lines).

    "mechanical_findings" is the legacy list of {"check", "line", "detail"}
    dicts over the file's ADDED lines. Each diff_chunks entry carries that list
    for its own files with a "file" key added. It is computed for every file a
    reviewer will read -- claimed and generic alike, trivial or not -- because
    the scan answers its own questions independently of whether an agent also
    runs. What being reviewed changes is who consumes the result, not whether
    it is computed. See bootstrap_lib.code_review.triviality.

    Each diff_chunks entry also carries "mechanical_scan", shaped as
    {schema_version: 2, files: [{file, checks_run, findings, diagnostics?}]}.
    Each claimed_files entry carries the same object with its one-file record.
    These records merge file-local and repository-snapshot check results.
    With mechanical contract 2, the bundle and every file record additionally
    carry mechanical_contract: 2. Schema version and consumer contract are
    separate: contract 1 retains unmarked records and added-line semantics.
    Contract 2 syntax findings can locate the first diagnostic on unchanged
    lines or at EOF. Unlocated diagnostics leave the check uncovered.
    Coverage applies only to each file/check's declared question. Empty
    checks_run means no coverage; named checks with empty findings mean those
    covered questions ran cleanly. A first syntax diagnostic does not enumerate
    later errors hidden by it; those remain reviewer scope.
    """
    if review_generated is not None:
        # Deprecated spelling. Honour it, but never silently pick a winner when
        # the caller passed both and they disagree -- the wrong guess either
        # fans a multi-megabyte artifact out to every reviewer, or drops files
        # the caller explicitly asked to have reviewed.
        if (
            review_machine_emitted is not None
            and bool(review_machine_emitted) != bool(review_generated)
        ):
            raise TypeError(
                "assemble_bundle() got conflicting review_machine_emitted="
                f"{review_machine_emitted!r} and deprecated review_generated="
                f"{review_generated!r}; pass review_machine_emitted only"
            )
        if review_machine_emitted is None:
            review_machine_emitted = review_generated
    review_machine_emitted = bool(review_machine_emitted)

    if type(mechanical_contract) is not int or mechanical_contract not in {1, 2}:
        raise ValueError(f"unsupported mechanical consumer contract: {mechanical_contract!r}")
    claim_globs = claim_globs or []
    if workspace_root is None:
        # No project root means low-level callers retain the code registry only.
        checks = REGISTRY
    else:
        checks = resolve_checks(workspace_root)
    repository_checks = REPOSITORY_REGISTRY
    if mechanical_contract == 1:
        from dataclasses import replace

        checks = tuple(
            replace(check, scan=structured_parse.scan_added_lines, phrase="structured-data parse failures")
            if check.check_id == "structured_parse" else check
            for check in checks
        )
        repository_checks = tuple(check for check in REPOSITORY_REGISTRY if check.check_id != "python_syntax")
    bundle_dir.mkdir(parents=True, exist_ok=True)

    claimed_idents = {
        f["identifier"] for f in files if matches_claim(f["identifier"], claim_globs)
    }
    # Per-identifier diff section text, used to compute each claimed file's
    # triviality profile (the section is excluded from the reviewer chunks, but
    # its hunks are still what the pure-mechanical guard inspects).
    id_to_text = {s["identifier"]: s["text"] for s in sections}

    # Machine-emitted artifacts: excluded from chunking, surfaced separately.
    # Detection is a UNION of three independent axes -- a content signature, a
    # path a plugin declares that it writes, OR a glob the user or project
    # configures in review_exclusions.yaml. None subsumes another: a generator
    # may emit no banner at all (nothing in such a file's bytes says a tool
    # wrote it), a hand-written file never lands under a declared plugin-data
    # path, and only the project knows which of its own assets it regenerates.
    #
    # Detection runs over EVERY changed file, claimed ones included, and a match
    # OUTRANKS the claim. The two filters answer different questions and the
    # order between them is not arbitrary: machine-emitted asks "is this an
    # authored review target at all?", a claim asks "which reviewer owns this
    # authored target?" -- so classification has to precede routing. Handing a
    # generated file to a subject-lens auditor produces findings nobody can act
    # on, because the fix belongs in the generator and an edit to the artifact is
    # reverted by its drift guard; that is not hypothetical, it is how ASCII
    # violations in this repo's own rendered code-review skills survived several
    # reviews. Exempting only one axis would be worse than either consistent
    # answer: a bannerless generated file under a declared path would be treated
    # as authored content precisely when a broad claim happened to match it,
    # which is the failure the declared-path axis exists to prevent.
    #
    # The exclusion is never silent -- the file is reported under
    # `machine_emitted_files` with its axis and matched signature, and
    # `review_machine_emitted=True` overrides the whole mechanism.
    machine_emitted_sigs: dict[str, tuple[str, str]] = {}
    if not review_machine_emitted:
        path_rules = declared_generated_rules(workspace_root)
        exclusion_rules = (
            resolve_exclusions(workspace_root) if workspace_root is not None else []
        )
        for f in files:
            ident = f["identifier"]
            label = detect_machine_emitted(id_to_text.get(ident, ""), f.get("local"))
            if label:
                machine_emitted_sigs[ident] = ("content", label)
                continue
            label = match_declared_path(f.get("local"), path_rules)
            if label:
                machine_emitted_sigs[ident] = ("declared_path", label)
                continue
            label = match_exclusion(
                relative_identifier(ident, f.get("local"), workspace_root),
                exclusion_rules,
            )
            if label:
                machine_emitted_sigs[ident] = ("configured_path", label)

    # A file can be matched by both filters; machine-emitted wins, so drop those
    # identifiers from the claimed set. Doing it here rather than at each use
    # keeps the two sets disjoint for every consumer below -- the chunk filter,
    # the per-file dispatch, and the emitted `claimed_files` / `machine_emitted_files`
    # lists alike -- so no caller can see the same path in both.
    claimed_idents -= set(machine_emitted_sigs)

    # Build every authored source before routing. Repository checks may inspect
    # the complete authored changed set, while machine-emitted files remain an
    # explicit disclosure whose generator is the review target.
    effective_effects = path_effects or ()
    deleted_only = {
        effect.path for effect in effective_effects if effect.effect == "delete"
    } - {
        effect.path for effect in effective_effects if effect.effect in {"add", "edit"}
    }
    repository_sources = {
        f["identifier"]: build_snapshot(
            f.get("repository_path", f["identifier"]),
            id_to_text.get(f["identifier"], ""),
            pre_image_text=_review_pre_image_text(f),
        )
        for f in files
        if f["identifier"] not in machine_emitted_sigs
        and f.get("repository_path", f["identifier"]) not in deleted_only
    }
    if snapshot_seed is None and path_effects is None and snapshot_reader is None:
        repository_scans: dict[str, dict[str, object]] = {}
        snapshot_identity = None
    else:
        repository_scans, snapshot_identity = scan_repository(
            repository_sources,
            snapshot_seed=snapshot_seed,
            path_effects=effective_effects,
            reader=snapshot_reader,
            checks=repository_checks,
        )

    def merged_scan(file: dict) -> dict[str, object]:
        ident = file["identifier"]
        local_scan = scan_file(
            ident,
            id_to_text.get(ident, ""),
            pre_image_text=_review_pre_image_text(file),
            checks=checks,
        )
        if mechanical_contract == 2:
            local_scan["mechanical_contract"] = 2
        repository_scan = repository_scans.get(ident)
        if repository_scan is None:
            return local_scan
        local_scan["checks_run"].extend(repository_scan["checks_run"])
        local_scan["findings"].extend(repository_scan["findings"])
        diagnostics = repository_scan.get("diagnostics", [])
        if diagnostics:
            local_scan.setdefault("diagnostics", []).extend(diagnostics)
        return local_scan

    # Claimed and machine-emitted files' diff sections must not reach the generic
    # reviewers, so drop them before chunking. Their records still flow through
    # the CLAUDE.md / submit-gate walk below.
    review_sections = [
        s
        for s in sections
        if s["identifier"] not in claimed_idents
        and s["identifier"] not in machine_emitted_sigs
    ]

    chunks = partition_sections_into_chunks(
        review_sections, max_chunk_bytes, preamble=preamble
    )
    diff_chunks = write_chunks(chunks, bundle_dir)

    # identifier -> chunk indices, for tagging changed_files entries. A file
    # split into parts appears in several chunks, in order.
    id_to_chunks: dict[str, list[int]] = {}
    for entry in diff_chunks:
        for ident in entry["files"]:
            id_to_chunks.setdefault(ident, []).append(entry["index"])

    changed_files: list[dict] = []
    claimed_files: list[dict] = []
    machine_emitted_files: list[dict] = []
    unchunked_files: list[dict] = []
    claude_mds_by_ident: dict[str, list[str]] = {}
    local_by_ident: dict[str, Optional[str]] = {}
    scans_by_ident: dict[str, dict[str, object]] = {}
    unique: list[str] = []
    seen: set[str] = set()
    all_locals: list[str] = []
    for f in files:
        local = f.get("local")
        claude_mds: list[str] = []
        if local:
            all_locals.append(local)
            # Claimed files REMAIN in the ruleset collection: walk their
            # ancestors too, so a claimed CLAUDE.md's scope still surfaces.
            claude_mds = collect_claude_mds(Path(local), workspace_root)
            for cm in claude_mds:
                if cm not in seen:
                    unique.append(cm)
                    seen.add(cm)
        if f["identifier"] in claimed_idents:
            # Pass the entry through verbatim (identifier retained) so the
            # skill can resolve pre_image / status back to the subject file.
            # `claude_mds` is the nearest-ancestor-first CLAUDE.md chain and,
            # for a CLAUDE.md subject, INCLUDES the subject itself as its first
            # entry -- the skill drops the subject's own local to derive
            # md-domain audit's ancestorClaudeMdPaths / parentPath. Canonicalize the
            # emitted local so that self-removal compares equal (see
            # canonical_local) regardless of the front-half's path casing.
            entry = dict(f)
            if local:
                entry["local"] = canonical_local(local)
            entry["claude_mds"] = claude_mds
            # Pure-mechanical triviality profile (+ the aggregate check line
            # when trivial), so the skill can skip the audit lane for a
            # typo-sized change and report an honest what-was-checked line
            # instead -- plus located `mechanical_findings` for the lane that
            # reviews a NON-trivial claimed file.
            annotate_triviality(entry, id_to_text.get(f["identifier"], ""))
            entry["mechanical_scan"] = {
                "schema_version": 2,
                "files": [
                    merged_scan(f)
                ],
            }
            entry.pop("pre_image_is_empty", None)
            claimed_files.append(entry)
            continue
        if f["identifier"] in machine_emitted_sigs:
            # Pass the entry through verbatim (identifier retained, matching the
            # claimed_files shape) so the skill can name the exact file it did
            # NOT review. Size is reported because "how much review was skipped"
            # is the question a reader asks next; it is never why the file was
            # skipped.
            entry = {
                k: v
                for k, v in f.items()
                if k not in {"pre_image", "pre_image_is_empty", "action"}
            }
            if local:
                entry["local"] = canonical_local(local)
            axis, label = machine_emitted_sigs[f["identifier"]]
            entry["machine_emitted_axis"] = axis
            entry["machine_emitted_signature"] = label
            # Compat aliases for git-kit/p4-kit versions predating the rename.
            entry["generated_axis"] = axis
            entry["generated_signature"] = label
            size = local_size(local)
            if size is None:
                size = len(id_to_text.get(f["identifier"], "").encode("utf-8"))
            entry["size_bytes"] = size
            machine_emitted_files.append(entry)
            continue
        out = {
            k: v
            for k, v in f.items()
            if k not in {"identifier", "pre_image", "pre_image_is_empty", "action"}
        }
        if local:
            out["local"] = canonical_local(local)
        chunk_indices = id_to_chunks.get(f["identifier"], [])
        out["chunk_index"] = chunk_indices[0] if chunk_indices else None
        if len(chunk_indices) > 1:
            out["chunk_indices"] = chunk_indices
        claude_mds_by_ident[f["identifier"]] = claude_mds
        local_by_ident[f["identifier"]] = out.get("local")
        out["claude_mds"] = claude_mds
        # The deterministic scan reaches GENERIC chunk files too -- a .yaml or
        # .csv row, not only a claimed .md. This is the half that was missing:
        # the scanner was reachable solely through the claimed-file path, so
        # the file types whose defects it catches best never met it. Note this
        # deliberately does NOT claim those files: claiming implies a
        # subject-lens audit owns them, and a claim no lane can audit returns
        # NOT-AUDITED, which a caller misreads as a pass.
        out["mechanical_findings"] = mechanical_findings(
            id_to_text.get(f["identifier"], "")
        )
        scans_by_ident[f["identifier"]] = merged_scan(f)
        if out["chunk_index"] is None:
            unchunked_files.append(
                {"path": f["identifier"], "reason": "no_diff_section"}
            )
        changed_files.append(out)

    if unchunked_files:
        details = ", ".join(
            f"{entry['path']} ({entry['reason']})" for entry in unchunked_files
        )
        print(
            f"warning: enumerated files not present in diff sections: {details}",
            file=sys.stderr,
        )

    # Roll the per-file findings up onto the chunk each file belongs to, so a
    # lane can be handed exactly the findings for the diff it is reading
    # without walking `changed_files` and re-deriving the membership the
    # pipeline already computed.
    findings_by_ident = {
        f["identifier"]: mechanical_findings(id_to_text.get(f["identifier"], ""))
        for f in files
        if f["identifier"] not in claimed_idents
        and f["identifier"] not in machine_emitted_sigs
    }
    for entry in diff_chunks:
        chunk_findings: list[dict] = []
        for ident in entry["files"]:
            for finding in findings_by_ident.get(ident, []):
                chunk_findings.append({"file": ident, **finding})
        entry["mechanical_findings"] = chunk_findings
        entry["mechanical_scan"] = {
            "schema_version": 2,
            "files": [scans_by_ident[ident] for ident in entry["files"]],
        }

    if description is not None:
        write_lane_briefs(
            diff_chunks,
            bundle_dir,
            description=description,
            claimed_files=[c["identifier"] for c in claimed_files],
            claude_mds=claude_mds_by_ident,
            local_paths=local_by_ident,
            mechanical_check_phrases={
                check.check_id: check.phrase for check in (*checks, *repository_checks)
            },
        )

    submit_gates = collect_submit_gates(unique, all_locals, workspace_root)

    result = {
        "bundle_dir": str(bundle_dir),
        "diff_chunks": diff_chunks,
        "mechanical_check_phrases": {
            check.check_id: check.phrase for check in (*checks, *repository_checks)
        },
        "changed_files": changed_files,
        "unique_claude_mds": unique,
        "submit_gates": submit_gates,
        "unchunked_files": unchunked_files,
    }
    if mechanical_contract == 2:
        result["mechanical_contract"] = 2
    if snapshot_identity is not None:
        result["snapshot_identity"] = snapshot_identity
    if claim_globs:
        result["claimed_files"] = claimed_files
    if machine_emitted_files:
        result["machine_emitted_files"] = machine_emitted_files
        # Compat alias for git-kit/p4-kit versions predating the rename. The two
        # kits are versioned independently of bootstrap, so a consumer running an
        # older prepare_review.py would otherwise read a missing key, drop the
        # "not reviewed" section, and silently lose files that are ALREADY
        # excluded from the diff chunks. Remove only per section H.2.
        result["generated_files"] = machine_emitted_files
    return result


def write_lane_briefs(
    diff_chunks: list[dict],
    bundle_dir: Path,
    *,
    description: str,
    claimed_files: list[str],
    claude_mds: dict[str, list[str]],
    local_paths: dict[str, Optional[str]],
    mechanical_check_phrases: dict[str, str],
) -> None:
    """Write one Agent lane brief per (reviewer lane, chunk) beside the chunks.

    The brief for chunk `chunks/chunk-NNN.diff` and lane L is
    `chunks/chunk-NNN.<L>.md` (lane_prompts.build_agent_brief), and the chunk's
    index entry gets `"lane_briefs": {L: <path relative to bundle_dir>}`. The
    review then launches an Agent lane with a one-line prompt naming its brief,
    so launching a lane costs the runner a pointer rather than a copy of the
    canonical prompt, the mechanical scan and the CLAUDE.md text; on a large
    change that copying is what overflows one runner. reviewer_a and
    reviewer_b get the chunk's mechanical scan, as on the endpoint path.
    Written into `chunks/`, so write_chunks' stale-chunk sweep removes them too.
    """
    for entry in diff_chunks:
        chunk_path = str(bundle_dir / entry["path"])
        scan = entry.get("mechanical_scan") or {}
        briefs: dict[str, str] = {}
        for lane in lane_prompts.AGENT_BRIEF_LANES:
            rel = entry["path"][: -len(".diff")] + f".{lane}.md"
            text = lane_prompts.build_agent_brief(
                lane,
                chunk_path=chunk_path,
                files=entry["files"],
                description=description,
                claimed_files=claimed_files,
                mechanical_findings=(
                    scan.get("files", []) if lane in _MECHANICAL_SCAN_LANES else None
                ),
                mechanical_check_phrases=mechanical_check_phrases,
                claude_mds={f: claude_mds.get(f, []) for f in entry["files"]},
                local_paths={f: local_paths.get(f) for f in entry["files"]},
                parts=entry.get("parts", ()),
            )
            (bundle_dir / rel).write_text(text, encoding="utf-8")
            briefs[lane] = rel
        entry["lane_briefs"] = briefs


# The lanes handed a chunk's mechanical scan (reviewer_c is not assigned the
# mechanical checks), matching the endpoint lane runner.
_MECHANICAL_SCAN_LANES = frozenset(
    {"reviewer_a_claude_md_compliance", "reviewer_b_diff_only_bugs"}
)


def emit_bundle(bundle: dict, bundle_dir: Path) -> int:
    """Persist `bundle.json` beside the chunks and mirror it to stdout.

    The on-disk copy lets the skill (or a human) re-read the bundle
    without re-running prepare_review. Returns 0 (the caller's exit code).
    """
    (bundle_dir / "bundle.json").write_text(
        json.dumps(bundle, indent=2) + "\n", encoding="utf-8"
    )
    json.dump(bundle, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0
