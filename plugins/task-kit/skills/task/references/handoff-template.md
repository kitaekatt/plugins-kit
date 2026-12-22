# The hand-off template (task folder authoring guide)

How to fill in -- and keep healthy -- the documents of a `hand-off`-type task
folder: `CLAUDE.md`, `plan.md`, and `log.md`. `task init` scaffolds these
files with placeholders; this reference is the contract for the content an
agent writes into them, whether on first fill or on every later `update`.

The shared vocabulary -- `work-unit`,
`auto-loaded vs on-demand context`, `three-part end-of-turn template`,
`State A / State B`, `orientation moment`, `self-contained briefs`,
`hand-off baton`, `provenance triad` -- is canonical in
the communication framework in the awesome-kit:verbose-updates skill
(`../../../../awesome-kit/skills/verbose-updates/references/communication-framework.md`). A worked example of a fully-populated CLAUDE.md
is at `example-claude-md.md` -- read it if the CLAUDE.md template in `handoff-claude-md.md` feels abstract.

## The core idea: two gates

A task folder is a context-management strategy, not a filing system. The two
gates -- `auto-loaded` vs `on-demand` -- are defined in the framework.
Applied here:

- **Auto-loaded** -- `CLAUDE.md` (Claude Code auto-loads when cwd is the
  folder), plus anything `CLAUDE.md` directs the next agent to read on turn 1
  (notably `plan.md`).
- **On-demand** -- everything else (log.md, parent-plan.md, design notes,
  archived step details).

The discipline is keeping the auto-loaded set tight. Anything that does not
need to be in the agent's head on turn 1 of the next session belongs in an
on-demand doc.

The folder slug should be the natural scope of the work-unit (phase or
project), not session-scoped. Example: `atoms-17-phase2` (phase) or
`loc-pipeline` (project) -- not `atoms-22` (one session within the phase).

## Document size budgets (enforced by `validate`)

Must read `handoff-size-budgets.md` when a validate length, dominant-section
or session-diary finding fires, or before growing a folder doc.

## `CLAUDE.md` -- continuation prompt + guide

Must read `handoff-claude-md.md` when writing or updating a task folder
CLAUDE.md.

A version, branch or publish claim in Where we are today is a snapshot;
re-read its source before relying on it.

### Section semantics

See `handoff-claude-md.md`, "Section semantics".

## `plan.md` -- the plan

Must read `handoff-plan-md.md` when writing plan.md, editing the task_items
block, or converting a folder with no task_items block.

### The `task_items` block (the open-item menu)

See `handoff-plan-md.md`, "The `task_items` block (the open-item menu)".

### Converting a pre-contract folder (one-time)

See `handoff-plan-md.md`, "Converting a pre-contract folder (one-time)".

**Rotation strategy: history first, optional second.** See
`handoff-plan-md.md`, "Rotation strategy".

## `log.md` -- history

Should read `handoff-log-md.md` when adding log.md entries or splitting logs.

## Optional referenced docs

Named per the work; CLAUDE.md indexes them with one-line purposes. Common
patterns: `parent-plan.md` (multi-phase context), `step-N-details.md`,
`step-N-completed.md`, design docs, glossaries, snapshots. No prescribed
names. The rule: every doc in the folder is named in CLAUDE.md's index with a
one-line purpose. Budget: an 800-line ceiling (warning), no note tier -- see
"Document size budgets" above.

## Durable outputs (does this belong in the folder at all?)

The one-breath test, at the moment you create a document: **if this folder
were deleted today, would someone still need this document? If yes, its home
is the repo it describes; the task folder references it, never owns it.**

Must read `handoff-durable-outputs.md` when declaring --durable-output or when
archive refuses a declared path.

## Rotation discipline (the update passes)

The plan should always answer "where are we now and what's coming." On every
substantive update of an existing folder, run four passes:

- **Rotation pass.** Step completed -> move its detailed instructions from
  plan.md to log.md (plan keeps one line: "Step N: done [link]") AND remove
  the completed item from the `task_items` block. Future step too far away
  -> move its implementation detail to a referenced doc. Decision made -> if
  currently-actionable, one line in plan; if not, into the log.
  **Promotion rule: the block is the only place open work may live.** Any
  open item surfaced mid-session in log prose or CLAUDE.md banners --
  `(OPEN)` tags, watch-lists, carry-forwards -- is either promoted into the
  block (usually `blocked-user` or `deferred`, with a `note:`) or
  deliberately discarded, at this same pass.
- **Stale-state pass.** Anything now untrue under current scope (e.g. "ready
  to ship" when scope just expanded) gets fixed in place. Untrue text is
  worse than missing text. Check that every backticked item id referenced in
  CLAUDE.md still resolves to a `task_items` entry (`validate` warns on
  strays).
- **Durable-outputs pass.** For every non-scaffold doc in the folder (anything
  beyond CLAUDE.md / plan.md / log.md), apply the one-breath test above. If it
  would outlive the folder, move it to its home in the owning repo now and
  declare it (`--durable-output`); the folder keeps a reference, not the
  document. See `handoff-durable-outputs.md`.
- **Vocabulary pass.** Compare the vocabulary the session evolved (names that
  drifted, stage names, paths that retain old names) against what is
  currently in `## Project vocabulary`. Update so the next agent reads
  CLAUDE.md in the same dialect the session ended in. If you can't name three
  vocabulary items the session leaned on, you are under-capturing.

Rule: if it's not actionable for the next session's work, it does not belong
in the auto-load surface.

## Anti-patterns

- **Silent-go-to-work.** Next agent reads docs, picks up tools, makes
  changes. No orientation check, no question if confused. The
  opening-response protocol in CLAUDE.md is the antidote.
- **Implicit communication protocol.** "Behave well" -- vague. The
  Communication protocol subsection must name `/verbose-updates` (or another
  explicit protocol) as the end-of-turn default.
- **Rules without anti-patterns.** "Be careful with X" -- agent fills in
  their own definition. Anti-patterns make the boundary concrete.
- **Index-without-purpose.** "Files: a.md, b.md, c.md" -- agent has to read
  each to know what they're for. One-line purpose per doc.
- **Separate must-read decisions doc.** False economy. If must-read, it
  belongs in the plan. If not must-read, it belongs in the log.
- **Plan as record.** Plan accumulates every step's full detail forever.
  Auto-load surface bloats. Rotate.
- **Item state restated outside the block.** A priorities list that copies
  item titles and states ("RESUME POINT -> ...", "(not started)") is a
  second copy that WILL drift -- the mined failure mode behind the
  task-items contract (see design/task-items-design.md). Reference the id;
  let the block carry the state. Same disease: `DONE`-tagged items accreting
  in the block or a checkbox list instead of being removed at rotation.
- **Session-scoped slug.** `atoms-22` outlived by `atoms-17-phase2`. Pick the
  scope that outlives the session -- the work-unit, not the conversation.
- **Vocabulary loss across the hand-off.** Mid-session, terms evolve.
  Without a `## Project vocabulary` section, the next agent reads the file in
  a different dialect from the one that wrote it. Capture the final names AND
  the decoder for paths that retain old names.
- **Session diary in log.md.** Every superseded approach dumped in regardless
  of whether the reasoning still matters. The filter is "would this rationale
  re-bite a fresh agent if not recorded?" -- if no, discard.
- **Conversation-context references in CLAUDE.md or plan.md.** "As we
  discussed", "the user just clarified that...". A cold reader cannot resolve
  these. The fact in question goes in the artifact; the conversation pointer
  goes nowhere.

## Self-verify (before declaring the folder ready)

Must read `handoff-self-verify.md` when the user invoked /task hand-off <ref>.

## Principles specific to hand-off folders

- **One must-read doc per concern.** Plan for the work; CLAUDE.md for the
  operation. No third must-read.
- **Don't duplicate.** Each fact lives in exactly one doc.
- **Prefer editing over creating.** Update existing artifacts unless there is
  a genuinely new concern.
- **Sibling folders.** If parallel-stream folders exist for related work,
  CLAUDE.md mentions them so the next agent doesn't re-claim.
- **ASCII only** in all files (no smart quotes, em dashes, or other Unicode
  look-alikes).
- **No absolute paths** in the artifacts -- use project-root-relative paths
  so they work across machines.
- **Fit the work to the template.** The seven `##` sections cover most
  hand-offs. Resist adding more required sections to suit a specific work
  shape; let `###` subsections fill them with what the work needs.
