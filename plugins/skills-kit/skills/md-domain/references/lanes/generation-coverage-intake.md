# Coverage-report intake

**The fact may arrive pre-derived.** This lane is agnostic about where content
came from: a conversation with the user, an audit remediation, or a batch handed
over by another lane. The case with a defined shape is a **coverage report** --
its candidates carry `fact`, `why`, `anchors` (`file:line` evidence),
`destination`, and a `tier`. Take them as follows:

- `destination` is a pre-resolved placement (step 2), so the placement framework
  is not re-invoked for it.
- `anchors` are the evidence the written content cites; carry them through rather
  than re-deriving citations.
- `tier` (FINDING-CONVERTIBLE / CONTEXT-ONLY) is a reader signal that travels
  with the fact. It does not decide whether to write the fact up, and it is not a
  standards input -- the artifact's own standards doc governs the output either
  way.

One run of this procedure writes ONE document, so a report spanning several
destinations is one run per destination, taking that destination's candidates
together. `coverage-lane.md` ("Handing the report to generation") is the caller
side of the same seam.

**A coverage report is not the whole input for a directory that has children.**
Its candidates come from that directory's own direct code, which is the entire
subject of a coverage run (`coverage-lane.md`, "Subject and unit"). The second
input is the children's own CLAUDE.md files, and reading them is part of this
procedure, not of the report. Must read when the directory has children: `generation-parent-composition.md`.
