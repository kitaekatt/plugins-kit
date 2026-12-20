# Code review: Seam B paths, coverage and local_link_targets

Split from [Code review: the mechanically-decidable surface](code-review-mechanical-surface.md).

### Paths, coverage, and failure

Repository paths use Unicode strings with `/` separators and no leading `/`.
Normalize lexically, without `Path.resolve`. After CommonMark decoding, split
at the first literal `#`, then split the pre-fragment portion at the first
literal `?`; this yields path, query, and fragment components. Only then
percent-decode each component once as strict UTF-8. Thus `a%23b.md` names a
file containing `#`, while `a.md#b` has fragment `b`. Require `/` as the
separator, remove `.` segments, collapse `..`, and
reject NUL, invalid UTF-8, backslashes, absolute filesystem paths, URL schemes,
and any escape above the repository root. Preserve case and Unicode code
points; the VCS adapter, not the host filesystem, decides identity. The query
does not participate in repository lookup.

Run Seam B checks after the overlay is complete and before files are divided
among claimed, generic, and machine-emitted routes. A check may inspect every
authored changed file without claiming it. Claims continue to mean that a
specialist audits a file shape; they are unrelated to mechanical reach.

Merge Seam B results into the same version 2 file record used by Seam A:
`{file, checks_run, findings, diagnostics?}`. Preserve registry order when
merging `checks_run` and findings, and add Seam B phrases to the existing
top-level `mechanical_check_phrases`. Generic records travel on their diff
chunk as they do today. Every claimed entry must add this exact field:

```text
"mechanical_scan": {
  "schema_version": 2,
  "files": [{"file": "<identifier>", "checks_run": [], "findings": []}]
}
```

The array has exactly one record for that claimed entry; include diagnostics
on that record when present. Extend all three md-domain Workflow `files[]`
schemas with optional `mechanicalScan` equal to that file record, and add the
bundle phrase map once as top-level `mechanicalCheckPhrases`. The generated
git-kit and p4-kit skills pass both fields for every non-trivial claimed file.
Each md-domain detect lane renders the same coverage/findings preamble as
`lane_prompts.format_mechanical_findings`, tells its model not to repeat a
listed check for that file, and retains the scan in its per-file result so the
main workflow can render it. The main workflow directly renders the same field
for a trivial claimed file, because no specialist launches for that file. A
version-skew fallback that removes a claim discards this placement and obtains
the scan from the rebuilt generic chunk.

Machine-emitted files stay disclosed but unscanned because their generator is
the review target. `local_link_targets` must not ship until the claimed-file
bundle field, all three Workflow schemas/prompts/results, generated skill
instructions, endpoint/native paths, and drift tests are updated together.
Markdown is the normal claimed shape, so generic-chunk-only transport would
compute its result and then deliver it to no reviewer.

Coverage is transactional per source file and check. Record the check in
`checks_run` only after parsing the whole eligible source and answering every
required target query. A missing target is a finding. A parse failure, VCS
error, timeout, unsupported snapshot, limit breach, or unavailable target
content emits a diagnostic and omits the check from that source's
`checks_run`; it must not return partial findings. An eligible file with no
in-scope references is covered and clean. Results inform reviewer lanes and
never suppress one.

Order sources by normalized repository path using Unicode code-point order;
within a source, order candidates by `(line, token occurrence, normalized
target, fragment)`. Preflight all 4 MiB source limits before collection. An oversized
source alone is uncovered and contributes no requests. Deduplicate the
remaining requests by normalized target, retain the ordered list of dependent
sources, and set `need-content` to the OR of every dependent request before
target counting, metadata queries, or byte charging. A target needed both for
existence and for an anchor is one target and one content charge.

The global bounds are 10,000 distinct normalized targets and 32 MiB of target
content. There is no covered-prefix rule. If the deduplicated target count is
over 10,000, issue no VCS query and leave every otherwise eligible source
uncovered. Otherwise run metadata only; charge a shared target's byte size
once, to the review, before any content fetch. If the sum for content-bearing
requests is over 32 MiB, fetch no content and leave every otherwise eligible
source uncovered. A missing target has zero content charge. This all-or-none
rule prevents source ordering or shared targets from changing coverage.

Use the front half's existing VCS timeout for each bounded batch and P4's
existing 100-path batch ceiling. A query or fetch failure invalidates every
source that depends on that target; independent sources may still complete.
Work is linear in changed source bytes, distinct targets, and fetched target
bytes; it never lists or materializes the repository tree.

### First consumer: `local_link_targets`

The first Seam B registry entry has phrase `local file and Markdown link
targets`. Its precondition is a reconstructed Markdown post-image and a
supported snapshot. Bootstrap depends on `markdown-it-py` for this check (plugins/bootstrap/pyproject.toml) and uses its CommonMark token stream
and block line maps; do not build a regex-only Markdown parser. Parse inline
links, images, autolinks, and reference definitions. Inspect an inline
destination when its complete syntax is in a one-line inline block and that
line is added. Each added reference use is a candidate located on its own use
line. An added one-line reference definition is one candidate at the
definition line when at least one use exists anywhere in the post-image;
unchanged repeated uses do not multiply that candidate. An added definition
and added uses are separate introduction sites and may each report. Collapse
only identical `(line, target, fragment, detail)` findings, preserving token
order for repeated uses on one line.

Because the parser does not expose inline source offsets, a local link in a
multi-line inline block or a local multi-line reference definition makes the
whole check uncovered for that source until an exact locator exists. Never
reconstruct its line by searching for the URL text. Apply the parser's
CommonMark backslash and character-reference decoding once, then percent-
decode the path and fragment once as strict UTF-8. Ignore HTTP(S), mail,
protocol-relative, and empty destinations. Treat a fragment-only destination
as the source file. Directory destinations, templated destinations, and
non-Markdown fragments are outside the first version and do not produce
findings.

For `docs/guide.md` containing an added `[setup](../README.md#setup)`, normalize
the target to `README.md`. The overlay answers in this order:

1. A same-change delete or rename-away of `README.md` yields a finding at the
   added link line, even if the base tree still contains it.
2. A same-change add or edit supplies its reconstructed post-image, so the link
   and its anchor can pass without a VCS read.
3. Otherwise the reader checks the pinned base path and fetches its content
   only because a fragment is present.

For Markdown targets, compare a decoded fragment exactly and case-sensitively
against explicit HTML `id`/`name` values and `mechanical-slug-v1` heading
slugs. Parse raw HTML start tags with Python's `html.parser.HTMLParser`, accept
its quoted and unquoted attribute forms, match attribute names ASCII-case-
insensitively, and use the attribute value returned by `HTMLParser` directly;
it has already decoded character references. Do not call `html.unescape` on it
again. Do not case-fold or Unicode-normalize either explicit values or the
incoming fragment.

`mechanical-slug-v1` takes rendered heading text from the CommonMark inline
children: keep text, code text, and image alt text; discard formatting wrappers
and raw HTML tags; use already decoded character references. Apply Python
`str.lower()`, trim leading/trailing Unicode whitespace, remove every Unicode
punctuation-category character except ASCII `-` and `_`, and replace each
remaining Unicode whitespace run with one `-`. Preserve symbols and non-ASCII
letters. Allocate the bare slug if unused; otherwise try `-1`, `-2`, and so on
until unused, so a literal heading ending in `-1` also occupies that name. An
empty result produces no generated anchor. Pin this named dialect with
fixtures; do not call it GitHub-exact and do not guess anchors by searching for
heading text.

A missing file reports `target does not exist in review snapshot`; a missing
anchor reports `anchor does not exist in target in review snapshot`. Both use
the applicable added-line location above.

Deliberately deferred are reverse-reference scanning for unchanged source
files broken by a changed deletion, directory targets, platform-specific
case-folding, generated or templated links, non-Markdown fragments, remote URL
health, submodule contents, and submitted or foreign-client P4 base views.
Those widen either the covered question or the snapshot contract and must not
be implied by `local_link_targets` coverage.
