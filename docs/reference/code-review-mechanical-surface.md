# Code review: the mechanically-decidable surface

Which reviewer-lane criteria a script can answer at FULL RECALL, and which
genuinely need a model. Written to bound how far the deterministic scan in
`bootstrap_lib.code_review` should extend.

The default file-local registry implements `structured_parse`, `duplicate_keys`,
and `column_counts`. The repository registry implements `local_link_targets`
and `python_syntax`.
`non_ascii` and `abs_path` are personal conventions. They run in mechanical-contract-2 scans
only when the user selects them. Private definitions, legacy bundle fields,
and triviality results retain compatibility with older consumers.

Table 2 (in code-review-mechanical-audit.md) is the original backlog. The task plan owns current status, ordering,
and admission: each check must replace existing reviewer work and deliver its
answer to that reviewer. The reviewer must receive instructions not to repeat
the covered question. Build execution and new reviewer responsibilities are
outside this task.

## Admitted syntax replacement

`REVIEWER_B_SYSTEM` in `bootstrap_lib/code_review/lane_prompts.py` asks for
"syntax and type errors, missing imports, unresolved references". For data,
it also asks for "schema or column-count violations". These are existing
questions; this work does not add reviewer responsibilities.

| Candidate | Snapshot proof | Disposition and delivery |
|---|---|---|
| CPython syntax | The nearest ancestor `.python-version` explicitly selects one numeric CPython version. This repository already supplies `3.12`. A matching CPython minor parser compiles the complete authored `.py` post-image in memory. | Admitted as `python_syntax`. The answer is successful compilation or its first diagnostic. Reviewer B receives the per-file result and instructions not to repeat that question through native and endpoint dispatch. |
| Structured-data syntax | The existing JSON, YAML, and TOML parsers can reject the complete reconstructed post-image. | Corrected `structured_parse`: report the first diagnostic even on an unchanged or EOF line. Missing diagnostic locations leave coverage unavailable. |
| Mapped schemas | The marketplace has a `$schema` URL, but its remote schema is not pinned in the reviewed snapshot. No mapping to an available snapshot schema was found. Output schemas define lane responses, not reviewed data. | Rejected: an unavailable schema or schema guess cannot answer the existing question at full recall. No schema configuration or reviewer duty was added. |
| Literal project-local imports | No explicit source-root and authoritative resolution rules were found in the current review configuration or inputs. Package metadata and literal spelling do not establish runtime resolution. | Rejected: dynamic path changes, generated modules, conditional imports, and exports prevent a complete resolver claim. No import-check configuration or reviewer duty was added. |

The Python collector declares every ancestor `.python-version` query before
evaluation. The frozen view supplies mapping content; same-change additions,
edits, and deletions take precedence over the base snapshot. A nearer file
always wins. An unreadable or unsupported nearer mapping blocks coverage;
the check does not fall back to an older ancestor mapping.

Accepted mappings contain one `3.MINOR` or `3.MINOR.PATCH` value. The parser
must be CPython with the same major and minor version. Missing mappings,
other implementations, multiple versions, aliases, unavailable grammars,
missing post-images, and resource failures leave coverage unavailable.
The check accepts authored `.py` sources within existing snapshot size limits.
It performs no execution, imports, checkout materialization, or project commands.
Compilation receives the reconstructed source as UTF-8 bytes. Thus CPython
processes a UTF-8 BOM and PEP 263 encoding declarations. Some encoding errors
have compiler line 0. Those errors remain explicit uncovered diagnostics;
the check does not invent a source location.

For both syntax checks, coverage answers one question: does the complete
post-image parse or compile, and what is the first diagnostic if it fails?
It does not enumerate errors hidden by that first diagnostic. Those later
errors remain reviewer scope and may be reported under the existing criteria.
The unlisted-hit prohibition applies only to a check's declared covered question,
not to all syntax errors. Diagnostic
locations can be unchanged lines or EOF. Reviewers decide introduction and
reportability under their existing criteria. A standards finding requires a
quotable rule; a bug finding requires the lane's bug criteria.

`MECHANICAL_PREAMBLE` and the generated native dispatch instructions define
these exact coverage boundaries. Their scan header does not say all checks
cover added lines. Other shipped checks retain their existing added-line scope.
No result selects or suppresses a reviewer lane.

### Mechanical producer and consumer contract

`assemble_bundle` defaults to mechanical contract 1 for existing consumers.
That path retains added-line `structured_parse` results and excludes
`python_syntax`. Its phrase map and unmarked records retain legacy semantics.
Old Git and P4 callers can therefore use newer bootstrap safely.

Current Git and P4 prepare scripts explicitly request `mechanical_contract=2`.
The producer marks the bundle and each file record with contract 2. Generated
native skills require that bundle version before consuming results. Endpoint
dispatch preserves each record marker, so the shared formatter selects matching
coverage instructions. Unknown or mixed record contracts are refused.

Contract 2 permits whole-post-image parsing and compilation results, limited
to the first diagnostic. Its prompts leave later masked errors in reviewer
scope. Native and endpoint rendering preserve unlocated diagnostic text as
unavailable coverage. Bootstrap version floors ensure the opt-in API exists;
the explicit capability argument, not the version bump, changes result semantics.

### Personal check configuration

The user-only file `~/.claude/config/mechanical_builtin_checks.yaml` selects
trusted implementations. Its complete schema is:

```yaml
checks: [non_ascii, abs_path]
```

Each listed ID runs the preserved implementation over every parsed added line.
The checks retain exact finding details, including Unicode codepoints. They
scan complete lines without the generic regex engine's length cap. An absent
file or `checks: []` selects neither check. The only accepted IDs are
`non_ascii` and `abs_path`. Selection order controls check order.

This filename first appears in bootstrap 0.112. Older versions ignore it and
retain their shipped checks. Thus one user file works across both versions
without duplicate coverage. The selector has no project or shipped layer.

Generic pattern checks remain additive through `mechanical_checks.yaml` in
the shipped, user, and project layers. Duplicate IDs across the default
registry, builtin selector, or any pattern layer are errors. The selector
accepts no custom code, patterns, or detail templates.

## Scope and provenance

This audit treats issue types and reportability gates as criteria. It excludes
transport, tool-use, and JSON-output instructions. A broad criterion stays
JUDGMENT when only a sub-case is mechanical.

`lane_prompts.py:413-534` defines the three prompts. The endpoint wrapper
delegates to `llm_kit.dispatch.review_lane` (`run_review_lane.py:80-84`). The generator inserts the same prompt constants into both review
skills (`gen_code_review_skills.py:2080-2091`). No second criterion source was
found on either dispatch path.

Search when you need the original audit premises, criterion inventory (Table 1), uncovered-check backlog (Table 2), or its conclusions on which reviewer lanes shrink: [Original mechanical-surface audit](code-review-mechanical-audit.md).

Must read when changing the Seam B registry contract, snapshot inputs, or Git/P4 snapshot capture: [Seam B: repository snapshot](code-review-seam-b-snapshot.md).

Must read when changing Seam B path normalization, coverage and bounds, result merging, or the `local_link_targets` check: [Seam B: paths, coverage and local_link_targets](code-review-seam-b-coverage.md).
