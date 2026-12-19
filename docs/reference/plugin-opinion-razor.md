# The plugin-opinion razor

Auditable criteria for deciding whether a plugin in this marketplace is entitled to
impose a workflow opinion on the developers who install it.

The one-line rule, and the summary register of stances this marketplace has chosen to
impose, live in [plugins/CLAUDE.md](../../plugins/CLAUDE.md) ("The plugin-opinion razor"); the root CLAUDE.md carries a one-line pointer. This document is the detail: the
numbered criteria, how to detect each one, and worked examples in both directions.

## The vision

**The default is awesome and opinionated. Configurability is earned.**

These plugins exist to expose powerful customizations that let a user produce their best
experience. That goal is not served by making everything a knob -- an option nobody needs is
a worse default, a larger surface to document, and a decision pushed onto someone who did
not want to make it. So a plugin holds its opinions confidently, and a setting appears only
where the opinion demonstrably costs a real user something.

The plugins here are published, so every opinion is inherited by users we have never met.
That is fine. The failure is not "has an opinion" -- it is holding an opinion that drives a
real user to fight the plugin or abandon it.

## Vocabulary

**Workflow opinion** -- an assumption about how the user works, rather than something
intrinsic to the plugin's job. Branch names, directory layouts, which VCS, whether a file
must be committed, review rosters, model routing, thresholds, cadences.

**Intrinsic assumption** -- something the plugin cannot do its job without. A Perforce
plugin assuming Perforce is intrinsic; a Python plugin assuming Python is intrinsic.
Intrinsic assumptions are outside this razor entirely.

## The razor

> **Can I articulate ONE SERIOUS, or TWO DISTINCT, user-preference scenarios in which this
> not being configurable leaves the user needing or wanting to uninstall the plugin, or to
> take remedial action against the default behaviour?**

PASSES -> it must become configurable, with the opinionated default preserved so nothing
changes for anyone who was happy.

FAILS -> leave it hardcoded. That is a correct, finished outcome, not a deferred TODO. Do
not open an issue for it.

### What counts as a scenario

The audience is **Claude Code power users**. Scenarios must be grounded in preferences such
a user realistically holds -- not hypothetical organisations, not "someone might".

A scenario must survive three checks:

1. **Real audience.** Can you picture a Claude Code power user actually having this
   preference? "A team with a compliance department" is not this audience. "A user close to
   their weekly usage limit" is.
2. **Real cost.** The consequence is uninstalling, forking, or repeated manual remediation.
   A single self-explaining error message that tells you exactly what to pass instead is
   friction, not a scenario.
3. **Distinct, if you are relying on two.** Two phrasings of the same underlying preference
   count once. Two genuinely different users wanting different things count twice.

One scenario suffices only when it is SERIOUS: the user's realistic response is to stop
using the plugin, or to work around it every single time.

Why the scenario test replaced an earlier form: [plugin-opinion-razor-examples.md](plugin-opinion-razor-examples.md), section "Why this replaced the earlier form".

## Criteria

### OP-1 -- No maintainer-only material on the published surface

Everything under `plugins/<name>/` is copied into a consumer's plugin cache. A file that
only means something inside plugins-kit does not belong there.

**Detect:** for each file under a published plugin, ask *who reads this on a machine that
is not ours?* Generated baselines, fingerprints, our design history, and build plumbing
all answer "nobody". A strong tell is a file whose own header names a `scripts/` tool the
consumer does not have.

**Satisfied by:** moving it to `docs/`, `scripts/`, or a task folder.

Worked examples: [plugin-opinion-razor-examples.md](plugin-opinion-razor-examples.md), section "OP-1". Should read when a candidate's verdict is unclear.

A clean md-domain audit does not discharge OP-1: SR-4 reads only skill references/*.md and never sees a non-markdown artifact. Must read when relying on md-domain for OP-1.

### OP-2 -- Every workflow opinion has been run through the scenario test

The razor itself, applied per opinion.

**Detect:** enumerate what the plugin decides on the user's behalf. For each, either name
the config key and its default, or state the scenarios you tried and why they failed. An
opinion nobody has tested is the finding -- not the opinion itself.

Worked examples: [plugin-opinion-razor-examples.md](plugin-opinion-razor-examples.md), section "OP-2". Should read when a candidate's verdict is unclear.

### OP-3 -- Configurable is not enough; there must be a default

A setting with no sensible default imposes a decision at first run, which is the thing the
razor exists to prevent. It also breaks the upgrade path: a consumer who never set the key
gets different behaviour when it appears.

**Detect:** every config key introduced should name its default, and that default should
reproduce the behaviour consumers already had.

### OP-4 -- The default is documented where a consumer looks

A default discoverable only by reading the source is not documented. It belongs in the
plugin's configuration reference, next to the key.

**Detect:** grep the plugin's config doc for the key. `orchestrate`'s
`references/configuration.md` and md-domain's `references/configuring-standards.md` are
the models.

### OP-5 -- A registered stance names what it forecloses

The register is not a list of things we like. An entry earns its place by stating the
opinion, why it is imposed rather than configured, and what a disagreeing consumer should
do instead (use a different tool, fork, or accept it).

**Detect:** a register entry that only asserts the opinion, with no rationale and no
alternative, is incomplete. It reads as a stance but functions as an excuse.

### OP-6 -- Deviation inside this repo is remediated by a seam, never by a workaround

This is the sharpest criterion, because it has a positive signal you can grep for.

When plugins-kit itself cannot live with one of its own plugins' opinions, that is the
strongest possible evidence the opinion needed a configuration seam. The correct response
is to build the seam. Documenting the resulting warnings as noise is the anti-pattern: it
fixes our machine, converges nobody, and leaves every consumer with the same friction and
no instructions at all.

**Detect:** grep the tree for `treat .* as noise`, `ignore the warning`, `does not apply
to this repo`, `deliberate deviation`. Each hit is a candidate finding.

Worked examples: [plugin-opinion-razor-examples.md](plugin-opinion-razor-examples.md), section "OP-6". Should read when a candidate's verdict is unclear.

Prefer detecting an observable FACT over a config key; a key is for a genuine PREFERENCE. Should read when choosing between a seam and detection.

### OP-7 -- VCS, branch-name, and path assumptions are declared

The most common shape of undeclared opinion, and the easiest to detect.

**Detect:** grep for `main`, `master`, `origin/`, `dev/`, `tmp/`, `.git` in plugin scripts
and skills. Each hit is either intrinsic, configurable, or a finding.

Worked examples: [plugin-opinion-razor-examples.md](plugin-opinion-razor-examples.md), section "OP-7". Should read when a candidate's verdict is unclear.

## Findings, with verdicts

Findings, with verdicts, from the 2026-08-08 survey onward: [plugin-opinion-razor-findings.md](plugin-opinion-razor-findings.md). Search when triaging a candidate opinion, to check whether it is already decided.

## Running the audit

1. **OP-1 sweep.** For each published plugin, list files under it and ask the
   off-our-machine question. Generated artifacts and design history are the usual hits.
2. **OP-6 grep.** Search the tree for the workaround phrases above. Each hit is a
   documented deviation, which by construction is an unbuilt seam.
3. **OP-7 grep.** Search plugin scripts and skills for branch names, VCS names, and path
   prefixes. Triage each into intrinsic / configurable / finding.
4. **OP-2 pass, per plugin.** Enumerate what the plugin decides for the user. Run each
   through the scenario test and write the verdict down with its scenarios. An opinion that
   has never been tested is the finding -- a FAILS verdict is a completed check, not a gap.
5. **OP-3 / OP-4 on anything added since the last audit.** New keys need defaults, and
   defaults need to be documented in the plugin's config reference.
6. **OP-5 on the register itself.** Entries that assert without rationale or alternative
   are incomplete.

Two failure modes for the audit itself:

- **Over-generating seams.** If the pass ends with almost everything marked configurable,
  the scenario test was not applied -- it was skipped in favour of "someone might". Roughly
  a third of candidates should FAIL. Check the rejects: an audit with none is not auditing.
- **Ending in prose.** Findings are recorded as seams to build. An audit that concludes by
  documenting the same opinions more thoroughly has produced the anti-pattern it was
  looking for.
