# Parent composition

### Parent composition -- the second input, and the order it forces

A `claude-md` run whose directory contains child directories is a COMPOSITION,
and it has TWO inputs:

1. **The directory's own direct code.** Non-recursive: the code files sitting
   directly in it, never its descendants' files. This is what a coverage report
   for the directory carries.
2. **Every child directory's CLAUDE.md, already written** (or its AGENTS.md when the child has no CLAUDE.md -- discovery's `documentPaths` names the resolved file per directory, and a new document is written at `<dir>/CLAUDE.md`; precedence: `../standards/claude-md-standards.md` section 1.0). Reading the child
   documents is the second input, not an optional enrichment. A composition that
   skips it produces a document whose only content is the parent's own thin layer
   of direct code, which is strictly worse than what a recursive subject would
   have produced.

The second input is what makes the non-recursive subject lossless rather than
merely narrower (`../standards/coverage-standards.md:22-28`). Neither input
substitutes for the other, and a child document that has not been written yet is
not an input -- it is a missing prerequisite, which is what the ordering rule
below is about.

**A hoist is PROPOSED, then verified, then written -- never written on
speculation.** Composing a directory records each candidate hoist as a
proposal: the wording, the child document it came from, and the specific files
the wording claims to hold of. A verification phase then checks each candidate
against exactly those named files; only a candidate that survives is written
into the document. This bounds the check to the claim it verifies -- reading a
stated file set once, answering one question -- and it is not a license to
re-read a child's source wholesale: composition's two inputs above are still
the only things a hoist may be based on, and verification reads only the files
a candidate itself names, never a child's directory at large.

**Which child documents count.** A directory the project's VCS is configured to
ignore is not a subject and its CLAUDE.md is not an input: git ->
`check-ignore --no-index`; Perforce -> `p4 ignores`; neither -> nothing is
excluded (`../standards/coverage-standards.md:30-34`). This is what keeps a task
folder's or a scratch directory's CLAUDE.md -- a document about a piece of WORK,
not about code -- out of the composition.

**Hoisting is where de-duplication happens.** A fact found in a child's document --
whether repeated across children or stated by only one -- moves to their common
ancestor when it passes both tests below (wording and a cited shared cause). That movement is discovered HERE,
at the parent, because this is the only place the documents being compared have
actually been read. It is never nominated from below: an assessment that read only
its own directory cannot know whether the fact holds of code it never opened, and
`fact-scoped-to-this-directory` forbids it proposing a destination anywhere else
(the `fact-scoped-to-this-directory` criterion in
`../standards/coverage-standards.md`). Depth itself is
`shallowest_true_depth` -- the shallowest directory where the fact is true of
everything below it, and no shallower -- in `../cohesion-principles.md`,
under `principles_applied_to_placement`.

**WORDING and a cited shared cause are the tests; there is no separate
repetition trigger.** A fact found in a single child's document may hoist,
provided it passes both tests below. Repetition alone is not a licence: a fact
stated by 2 of 20 children and hoisted verbatim becomes ambient for 18 directories it
does not govern. So a hoisted fact must be WORDED so it is true as stated of
everything below its new home, usually by naming its subjects explicitly
("Tools and stack-traces both ..."), AND the children must share the cause
behind that wording, cited against an anchor in each contributing child
(`common_cause_gate` in `../cohesion-principles.md`). Scope lives in the
sentence, but the sentence alone is not sufficient -- coincidental wording
overlap without a shared cause does not hoist. When no such wording exists
short of a list of exceptions, or no shared cause can be cited, the fact does
not hoist -- it stays in the children.

**A hoisted fact leaves duplication behind.** Once the parent carries it, each
child's copy is a near-verbatim restatement of an ancestor instruction that
already loads ambient, which is a C-1 finding
(`../standards/claude-md-standards.md`, C-1 "Parent-child duplication"), and the sibling copies are the C-2
("Sibling duplication") case the hoist answers. Removing them is part of the hoist, not a
later tidy-up -- and because one run writes one document, it is one further run of
this procedure per child document.

**Order is strictly BOTTOM-UP, and it is a hard dependency.** Regenerating D
COMMITS to regenerating every descendant of D first. Two consequences, both of
which must be stated to a caller rather than left implied:

- **A root regeneration is a whole-corpus operation.** Every directory beneath the
  root is in scope, in depth order. There is no cheap "just refresh the root": a
  root composed from unrefreshed children is a root composed from the previous
  corpus.
- **A stale child document silently corrupts its parent.** The parent composes
  what the child SAYS, not what the child's code does. A child left unregenerated
  contributes facts that no longer hold, suppresses hoists whose shared cause its
  stale text no longer states, and triggers hoists for facts its code no longer carries -- and
  the parent it produces is internally consistent, so nothing about the result
  looks wrong.

**The propose-verify-write phase runs per wave, not once at the end of the
corpus.** Because a grandparent composes from its children's finished documents,
deferring verification to the end of the whole run would leave nothing above the
leaves writable -- every composition above the first would be waiting on
documents that are not yet finished. So each depth level runs compose, then
verify, then write for that wave alone, and only then does the next (shallower)
wave begin.

**A judged null branch does NOT discard its verified hoists, and the write step
creates the document they need.** The null branch is an answer about a
directory's OWN DIRECT CODE -- nothing there earned ambient cost. It says nothing
about the facts that directory's children established, and a hoist that survived
verification is established at this depth whatever the local code had to say. So
when a composition returns no document and its candidates survive, the write step
CREATES one holding exactly those sentences; it derives its own ambient chain and
follows the code-directory standards like any other. The directory then offers
that document to its parent as composition input, exactly as a composed one does.

**Which false it is must be recorded, because the two are treated differently.**
A JUDGED null branch is the case above. An UNREADABLE INPUT -- the coverage report
missing or unopenable -- means the directory was never assessed at all, and no
document is created for it from any source; that is the same refusal the
no-coverage-input guard makes. A run that records only "not written" cannot tell
them apart, and the first one's verified hoists would be lost in silence.

**Every candidate gets exactly one terminal disposition, and the count comes from
the caller.** A run states how many candidates it read and gives each one a
disposition -- written, deferred, or (recorded once, in the dropped set with a
reason code) declined. The denominator is the length of the report's candidates
array, supplied by the caller that resolved the report path, because a count the
same run produces cannot check that run's own omissions. When the accounting does
not close, the run marks those subjects incomplete and NAMES them rather than
aborting: the documents are already on disk by then, so the contract is "every
candidate has a disposition, or the run says whose does not".

**A severe hazard `hazard-durability` rejects is written to
`CLAUDE-potential-defects.md`, never into the CLAUDE.md.** The write happens in
the same turn that would otherwise drop the observation, and only when that
subject returns at least one entry -- no file is written when there are none,
because an empty one would read as a clean bill of health nothing established.
The sidecar is NEVER a composition input: a parent's second input is its
children's instruction files only (CLAUDE.md, or AGENTS.md where a child has no CLAUDE.md), so a defect claim recorded there can never
hoist upward and become ambient guidance for anyone above it.

**A sidecar is never written without a co-located CLAUDE.md carrying its
pointer, in the same turn.** The directory's CLAUDE.md MUST carry the
one-line pointer to its sidecar and no entry content -- required, not
optional. This is why a non-empty `potentialDefects` takes the null branch
off the table for that directory: a directory whose own code earns no other
ambient cost still writes a CLAUDE.md holding just the pointer, rather than
leaving the sidecar with nothing in the same directory to reference it. The
compose step (the same call that would otherwise judge the null branch) is
the one that writes this pointer-only document, since the apply/create step
downstream is gated on verified hoists, not on `potentialDefects`, and would
never reach a directory that has none. This lane's write is one of several
admission routes into the sidecar, tagged `source: coverage-lane:hazard-durability`.
Full contract -- the properties and file shape: ../deferred-defects.md. The
capability that consumes it: ../capability-boundaries.md.

**Where this sits in the spine.** Parent composition is a case WITHIN steps 1-5,
not a replacement for them. Step 1 still confirms the artifact is a `claude-md`.
Step 2's placement question is already answered -- the document is this
directory's own CLAUDE.md -- but where content sits inside it still defers to
`../cohesion-principles.md`. Step 3 applies `../standards/claude-md-standards.md`
in the producing direction to the merged content, hoisted material included. Step
4 is where a hoist that collapses several child statements into one is governed by
summarize-and-reference and the loss-free-deletion guard. Step 5 validates the one
document this run wrote.
