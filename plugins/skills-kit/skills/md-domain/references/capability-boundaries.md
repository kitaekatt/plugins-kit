# Capability boundaries -- what md-domain does, and what it deliberately leaves to others

md-domain reads source code. Coverage opens a directory's files to discover
facts worth making ambient; generation reads them again to write the document.
A pass that reads code constantly comes within one sentence of noticing that
the code is WRONG -- and noticing is not this domain's job.

This document names the capabilities that own the jobs md-domain declines, so
that declining them is a routing decision with a destination rather than a
refusal. All three exist; code audit's potential-defect duties (below) are not
implemented by any capability.

## The three questions, and who answers each

| Capability | Subject | Question it answers | Output | Status |
|---|---|---|---|---|
| **md-domain** | a markdown artifact, or one directory's own direct code | is this document right, and what should it say? | a verdict, or a written document | this plugin |
| **code review** | a CHANGE (a diff, a branch, a changelist) | is what changed correct? | issues raised against the change | `git-kit`, `p4-kit` |
| **code audit** | a CODEBASE, at rest | what is wrong in here? | a defect inventory | `clean-code-kit:code-audit` (duplication and complexity; does not consume potential-defect records) |

The axis that separates them is the SUBJECT, not the topic. All three may end
up looking at the same file. They differ in what they are accountable for
having covered: a document, a change, or a body of code.

## md-domain

**Owns:** the content and correctness of project markdown. Whether a fact earns
ambient cost, where it belongs, whether a document satisfies its contract, and
what a directory's CLAUDE.md should say.

**Reads code for exactly one purpose:** as a source of insight for the document
that will be ambient for it. That purpose is the whole licence, and it is what
`present-content-not-re-audited` and the admission criteria in
`standards/coverage-standards.md` are scoped to.

**Does not:** decide whether code is correct, enumerate defects, or verify that
a reported defect is real.

## Code review

**Owns:** the correctness of a CHANGE. Its accountability is bounded by the
diff -- it must cover what changed, and it is not answerable for what did not.

**Delivered by** `git-kit:git-code-review` and `p4-kit:p4-code-review`.

**The relationship to md-domain is one-directional and is the reason this
domain exists in its present form:** md-domain produces the ambient documents
that inform a review; the review raises the issues. A CLAUDE.md that makes a
reviewer able to catch something is md-domain succeeding. A CLAUDE.md that
raises the issue itself is md-domain doing the reviewer's job with none of the
reviewer's accountability -- it has no diff, no submit gate, and no reader
expecting a finding.

## Code audit

Delivered in part by `clean-code-kit:code-audit`, which measures duplication and
complexity. The duties below that touch potential-defect records are a
specification it does not implement.

**Would own:** the state of a codebase at rest. Where code review asks "is this
change correct", an audit asks "what is wrong in this body of code" -- a
question with no diff to bound it, so its accountability is coverage of an area
rather than coverage of a change.

**Would be responsible for, at minimum:**

- Finding defects in existing code that no reviewed change introduced, and that
  therefore no review was ever accountable for.
- **Verifying reported possible defects.** md-domain records observations it
  cannot and does not verify (see the hand-off below). Establishing whether
  they are real is the audit's job, not the reporter's.
- **Closing entries that no longer hold.** A possible-defect record describes a
  transient state by construction. Nothing in md-domain can know when a defect
  was fixed; the capability that verifies is the one positioned to retire the
  record.
- Deciding what is worth acting on. An observation being true does not make it
  worth fixing, and that triage belongs with the capability that owns the
  codebase's health.

**It should consume the defect overflow, and discovery needs no wiring.** An
audit covering an area reads that area's CLAUDE.md files as a matter of course,
and each CLAUDE.md carrying overflow holds a one-line pointer to its
`CLAUDE-potential-defects.md`. So the queue is found by the reading the audit
was going to do anyway -- no registry, no scan for a magic filename, and no
coupling between the two capabilities beyond a path in a document. This is the
reason the pointer is a required part of the design rather than a courtesy:
without it the file is discoverable only by a tool that already knows to look
for it, which is precisely the coupling the split avoids.

While no capability consumes them, the records described in `deferred-defects.md` accumulate
unread. That is the intended failure mode -- an unread queue is recoverable,
whereas a fact destroyed at the moment it was noticed is not.

## The hand-off: `CLAUDE-potential-defects.md`

`CLAUDE-potential-defects.md` is a known-defects-deliberately-deferred sidecar
whose primary definition, placement rule, admission routes, and YAML schema
live in `deferred-defects.md` -- read that document, not this one, for the
file's contract. What belongs here is narrower: the one admission route this
capability-boundary discussion produces (a coverage run's `hazard-durability`
rejection, detailed in `standards/coverage-standards.md`), and the fact that
**verifying, retiring, or triaging any entry -- from any admission route -- is
the code-audit capability's job, not md-domain's**, per the table above. While
no capability consumes them, entries accumulate unread by design; an entry is a
recorded possibility, never a finding.

## The test, when it is not obvious

Ask what the pass is ACCOUNTABLE FOR HAVING COVERED.

- A document -> md-domain.
- A change -> code review.
- An area of code -> code audit.

An observation about code encountered while documenting a directory is not an
audit finding, because nothing about the pass that found it covered the area it
came from. Recording it as a possible defect states exactly that much and no
more. Writing it up as a finding claims a coverage the pass never had.
