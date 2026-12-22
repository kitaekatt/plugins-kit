# The producing lane (author and generate)

The ONE producing procedure, shared by TWO verbs and parameterized by artifact.
It reads the SAME standards docs the audit lane reads -- in the PRODUCING
direction (make it compliant) rather than the DETECTING direction (find the
violation).

**Two verbs, one procedure, told apart by INPUT PROVENANCE.**

- **AUTHOR** takes content the USER supplies -- a conversation, a pile of notes,
  an audit remediation -- and makes it meet the standards. Its claims cannot be
  re-checked against anything, because there is no source to re-read. It crosses
  `skill`, `claude-md` and `project-doc`.
- **GENERATE** takes COVERAGE produced by an `analyze` run and writes it up, so
  each claim carries the evidence it came from and a later run can re-derive it.
  It crosses `claude-md`, the artifact the analyze lane feeds. Nothing analyzes
  a codebase and emits skill or project-doc candidates, so there is no coverage
  to generate those from.

Both then run the same five steps below, against the same standards doc for the
artifact. Provenance is not a stylistic label -- it is what decides how much
REGENERATION is allowed to keep.

**REGENERATION is `generate` over a document that already exists.** EXISTENCE
DECIDES and nothing else does: no flag to pass, no label to choose per run. What
a regeneration may KEEP is governed by the retention contract in
`../standards/claude-md-standards.md` section 6.4 -- verified content kept with
refreshed anchors, MARKED content kept verbatim, unverified content MOVED
verbatim into a `## Unverified` section and reported -- never deleted. An
unmarked document is sorted the same way; there is no proposal round.

Section 6.4 is the retention authority; Step 4's guard applies on top of it.

**Authoring has no retention question.** There is no source to verify against and
no coverage to compare with, so an author run over an existing document is an
ordinary edit held to the standards.

**Single-invocation by default.** One run of this procedure writes ONE document,
and generating N documents is N runs of it. There is no pre-image, no
detect/remediate split, and no review mode -- those belong to the audit lane and
answer a question generation does not ask.

Must read when generating claude-md at tree scale (claude-md-generate.js, documentPaths): generation-tree-scale.md.

Load this together with exactly one standards doc, selected by the dispatch
table:

| Lane id | Standards doc | Validation |
|---|---|---|
| `author_skill` | `../standards/skill-standards.md` | mechanical validator (`skills_kit_lib.audit`; command in Step 5) |
| `author_claude_md` | `../standards/claude-md-standards.md` | mechanical validator (`skills_kit_lib.audit`; command in Step 5) |
| `author_project_doc` | `../standards/project-doc-standards.md` | no mechanical validator -- self-check against the standards doc |
| `generate_claude_md` | `../standards/claude-md-standards.md` | mechanical validator (`skills_kit_lib.audit`; command in Step 5) |
| `author_references` | -- | no lane; see below |

**There is no `author_references` lane.** Cross-references are an emergent
property of the other three artifacts, not an authored one. A request to
"fix my broken references" is remediation on the `audit_references` lane; a
request to "add a reference" is authoring whichever artifact carries it. Route
there rather than improvising.

**There is no `generate_skill` or `generate_project_doc` lane either**, for the
reason given above: no analysis emits coverage for those artifacts. A user who
says "generate a skill" is asking for `author_skill`. Take the intent, name the
lane you are taking, and proceed -- do not refuse on the wording, and do not
invent a coverage input to justify the token.

## Procedure: produce an md artifact (author, generate, or regenerate)

**Goal.** Produce an artifact that is schema-valid where a schema exists,
compliant with its standards doc, correctly placed, and shaped in the file's
native form.

**Precondition.** A fact, convention, insight, contract, or document body needs a
home; the artifact type has been named (or can be resolved in step 1); and the
VERB is settled, because the verb names the input. For `author` the input is
whatever the user supplied. For `generate` the input is a COVERAGE REPORT -- if
there is none, run `analyze` first and say so. Never proceed on an empty input
and present the result as generated: a document with no coverage behind it is an
authored document, and calling it generated claims a re-checkability it does not
have.

Must read when the verb is generate and the target document already exists: generation-regeneration-sort.md.

Must read when the input is a coverage report: generation-coverage-intake.md.

Must read when the claude-md target directory has child directories: generation-parent-composition.md.

Must read when running the five-step procedure: generation-steps.md.

## Gotchas

- Re-deriving placement from memory instead of reading the placement spine.
  Which file a fact belongs in is a framework decision, not a guess. (Exception:
  a placement already resolved upstream is followed, not re-derived.)
- Omitting `scope.excludes` on a `claude_md:` block. The exclusion clause is what
  stops adjacent areas from drifting into the file's ownership; the schema marks
  it optional, so omitting it is an authoring-quality finding, not a FAIL.
- Keyword clusters under 3 entries on a record. The schema floor is >= 3, for
  chat-term routing.
- A root CLAUDE.md without a `claude_md:` block. Root files SHOULD carry one; add
  it when generation touches a root file that lacks it. (The audit side never
  FAILs absence -- the file is validated against the default rules; adding the
  block is the generation path's job.)
- Treating a code-directory review-notes file like a schema-block CLAUDE.md, or
  vice-versa. Review-notes files carry gotchas / review checks / boundary claims,
  not a `claude_md:` block, so only the default rules validate them.
- Line-only anchors in a code-directory file. Line numbers rot fast; prefer a
  symbol anchor and drop the number unless the gotcha is sub-function.
- Taking a VCS-ignored child directory's CLAUDE.md as a composition input. A task
  folder's document is about a piece of work, not about code beneath the parent;
  ask the VCS rather than the directory's name.
- Generating a project doc with no inbound citation. A doc nothing points at never
  loads. Add the pointer from the owning CLAUDE.md or SKILL.md in the same pass.
- Restating skill-owned content in a project doc. When a skill exists for the
  topic, its `references/` is SSOT and the doc collapses to a pointer.
- Declaring a "recommended" pattern in a SKILL.md. Only required, conditionally
  required, prohibited.
- Shipping a verbatim command in a SKILL.md without running it first. Every
  copy-pasteable command is verified against a real environment before shipping
  (see `../skill-domain/example-verification.md`).

## Anti-patterns

- **Same fact in two CLAUDE.mds.** It seems safer -- putting the fact in both the
  root and the subsystem file guarantees the reader sees it. It is wrong: two
  copies drift independently and CCP/SSOT breaks. The placement algorithm yields
  exactly one home; if sibling scopes also need the fact, HOIST it to the common
  parent -- still one copy, reworded so it is true as stated at its new depth, and
  removed from the children.
- **Composing a parent without reading its children's documents.** The parent's
  own direct code is only half its input. A document built from that half alone is
  not a lean parent, it is a parent missing everything its subtree established.
- **Regenerating a parent before its descendants.** It looks like the cheap way to
  refresh a root and it produces a confidently-worded document composed from the
  previous corpus. Bottom-up is a dependency, not a preference.
- **Hoisting on repetition alone.** Two children out of twenty is repetition; it is
  not a licence. If the fact cannot be worded so it holds of everything below its
  new home, it stays where it is.
- **Creating a skill for static reference text that has a location home.** Step 1
  of the packaging razor rules it out: if the content does not execute a process
  or fetch dynamic information and is needed only under one directory, it is a
  reference doc in that directory's CLAUDE.md, not a skill. Static opinions or
  world knowledge with no location home that apply across tasks (a narrative
  style guide, lore) stay a skill.
- **Generating against remembered standards.** The standards doc is the SSOT and
  it is one read away. Writing from memory reintroduces the hand-maintained
  second copy the fold removed.
