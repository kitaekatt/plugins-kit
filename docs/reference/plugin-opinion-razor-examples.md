# Plugin-opinion razor: worked examples

Worked examples for the criteria in [plugin-opinion-razor.md](plugin-opinion-razor.md),
one section per criterion. Findings and their verdicts are in
[plugin-opinion-razor-findings.md](plugin-opinion-razor-findings.md).

## Why this replaced the earlier form

An earlier draft asked "would a competent team reasonably do this differently?" That
over-generates: the answer is yes for almost any decision, which would have turned every
opinion into a knob and produced exactly the sprawl the vision rejects. The scenario test
has an evidentiary bar -- you must name the user and the cost -- so it can return NO, and
in practice it does for roughly a third of candidates (see the findings table in
[plugin-opinion-razor-findings.md](plugin-opinion-razor-findings.md)).

## OP-1

**Worked example (real, remediated 2026-08-08).** The orchestrate skill shipped
`references/decision-fingerprint.txt`, a sha256 baseline whose header instructed the
reader to regenerate it with `uv run python scripts/check_orchestration_drift.py --update`
-- a script absent from every consumer install. Alongside it,
`references/orchestrate-2.0-design.md` (our drift check, clean-room derivation rounds,
"Remaining work") was linked from SKILL.md as though it were guidance, and
`references/tier-principles.md` grew from 642 to 1,065 lines when a build step embedded 25
`emits:` blocks of generator plumbing into it.

Note the mechanism: none of that arrived as a decision to publish something. It accreted
inside files that already shipped, because a build step colocated its inputs with its
artifact for convenience. **Colocation is a publishing decision.**

**Remediation.** The colocation reason expired once the decision half became GENERATED
(`scripts/generate_orchestration.py`, compiling the tree from `tier-principles.md` and
`lexicon.md`) rather than hand-written and checked for drift: a fingerprint can no
longer disagree with principles compiled from those same principles, so
`scripts/check_orchestration_drift.py` and `decision-fingerprint.txt` -- the ONLY reason
the two design docs sat inside the policed `references/` directory -- were deleted.
`tier-principles.md` and `orchestrate-2.0-design.md` moved to
`docs/reference/orchestrate/` (outside every published plugin); the SKILL.md links to
both were dropped rather than repointed, since a consumer install has no `docs/` tree.
`lexicon.md` was not moved -- it is genuine vocabulary reference a consumer reads
alongside the rendered tree, not build plumbing -- and stays in the skill's
`references/`.

A later pass (2026-08-10) found `lexicon.md` was not clean, though: alongside its
generator-facing term records it also carried authoring rules (why a term is
`[skill]` vs `[concept]`, bare vs glossed) and per-term derivation annotations citing
`tier-principles.md` criteria by number (P2.1, P0.5) or recording design history (a
demotion, a correction, a retired taxonomy) -- maintainer-only material that had
accreted into a file that does ship, the same failure this criterion names. That
prose was pruned in place into `docs/reference/orchestrate/lexicon-derivation.md`;
`lexicon.md` itself stayed put (`SKILL.md` links it, and a consumer install has no
`docs/` tree to move it into). `generate_orchestration.py --check` before and after
the prune produced a byte-identical `orchestration.yaml`, confirming the removed
prose was never a generator input -- `parse_lexicon` reads only the `###` heading,
the one-line definition, and the `**Test:**` / `**Gloss:**` lines.

The generator, tier-principles.md, orchestrate-2.0-design.md and lexicon-derivation.md were later deleted (commit 4cb4d96c) when orchestrate replaced the generated policy with hand-written configuration in `plugins/awesome-kit/skills/orchestrate/defaults/orchestration.yaml`; the paths above are historical.

**Audit note:** md-domain catches PART of this. A skill's `references/*.md` is claimed
and audited by the `audit_skill` lane, whose SR-4 (reader fit) criterion flags
maintainer-only material on that surface (`skill-standards.md` section 10 -- the criterion
statement lives there, not here). That is one judgment criterion over one MARKDOWN
document. It cannot see a non-markdown artifact at all -- `decision-fingerprint.txt`, the
worked example above, is invisible to every lane -- and it reads nothing outside a skills
tree. The rest of OP-1 must still be checked by hand or by a dedicated sweep, and a clean
md-domain audit does not discharge it.

## OP-2

**Worked example of the test PASSING (two distinct scenarios).** git-kit and p4-kit fix
their reviewer roster and model routing inside SKILL.md: sonnet for compliance, opus for both
bug lanes, opus validators. (1) A power user near their weekly usage limit wants sonnet
everywhere to protect the opus pool -- an acutely realistic preference, since the
orchestrate policy this marketplace ships renders a live capacity readout precisely because
users run close to those limits. Absent the seam their only remedies are forking the plugin or not
running review. (2) A different user wants to REROUTE one of the shipped lanes to a
non-Claude backend for independence, or DISABLE a shipped lane whose coverage does not fit
their workflow. Two distinct users, two distinct wants, both addressable. Adding a new lane
is not supported by this seam; its lane set remains the shipped set. PASSES; the seam is a
layered `review_profiles.yaml` defaulting to the pre-seam profiles. Built -- see the SEAMS
BUILT table in [plugin-opinion-razor-findings.md](plugin-opinion-razor-findings.md).

*Evidence from practice:* this exact gap was hit while authoring this document. A review
needed its opus lanes routed to a different backend, and with no seam the only way through
was to bypass the skill's dispatch and hand-roll the reviewer prompts. That is the "remedial
action against the default" the test names.

**Worked example of the test FAILING.** git-kit's base-branch fallback is
`origin/main -> origin/master -> main -> master`, omitting `dev`, `develop` and `trunk`.
Tempting to call a finding -- but auto-detect tries `@{upstream}..HEAD` FIRST, and a branch
a power user actually works on almost always tracks a remote. When it does not, the failure
is one message naming the exact fix ("pass an explicit range"). No uninstall, no repeated
remediation, no second distinct scenario. FAILS -- so it gets no config key. If the omission
still bothers you, widen the hardcoded list; that is a one-line default change, not a seam.

**Worked example of (a) done right.** `orchestrate` renders its entire policy -- routing,
backends, agent types, effort, capacity thresholds -- from `defaults/orchestration.yaml`
through a three-layer merge (shipped, then user, then project), with record-id merge
semantics, sparse overrides, and `disabled: true` to remove a record. Its SKILL.md goes
further and states that it carries no routing table *deliberately*, so the policy cannot be
answered from memory instead of from configuration.

**Worked example of (a) done right, differently.** `skills-kit:md-domain` buckets its rules
Architectural / Optional / Inoffensive and exposes a per-rule `off` toggle plus threshold
overrides across five config layers -- and then documents which rules are NOT configurable
and why. Declaring the boundary of configurability is itself part of satisfying the razor.

**Worked example of the consumer-owned opinion.** `git-kit` and `p4-kit` submit gates are
authored by the consumer in their own CLAUDE.md. The plugin supplies the mechanism and
holds no opinion about what must happen before a submit. Where this shape is available it
beats both outcomes of the razor, because there is no default to be wrong.

## OP-6

**Worked example (real, resolved -- see Resolution below).** `task-kit:task` holds that `dev/tasks/<stub>` is the
durable, version-controlled half of the task system and `tmp/<stub>` the ephemeral half,
and its `validate` gate blocks work while a `dev/tasks` folder is uncommitted. This repo
gitignores `dev/` entirely, so the root CLAUDE.md instructed the reader:

> The task CLI's validate/work verbs may warn that a `dev/tasks` folder is uncommitted,
> and `archive` on a dev/tasks folder expects to commit a final state and delete the
> folder. Here, treat those as noise.

The plugin's own home repo disagrees with the plugin, and the remediation was prose telling
a reader to ignore a gate. The seam is straightforward: `durability_roots`
(`{ephemeral: tmp, durable: dev/tasks}`) plus an off switch for the
uncommitted-folder rule, both defaulting to the shipped behaviour. Note also that the two path
prefixes are baked into argparse as `choices=["tmp", "dev/tasks"]`, so the durability
semantics ride entirely on which of exactly two literal strings prefixes a path.

**Resolution (awesome-kit 0.26.0).** The fix was not a config key: the plugin
detects what git does with the task root instead of assuming the consumer's answer (see
the task-kit row under BORDERLINE in
[plugin-opinion-razor-findings.md](plugin-opinion-razor-findings.md)). Prefer that shape whenever the environment can be
asked. A seam makes the user restate something the tool could observe, and it is a
second source of truth that can disagree with reality. Reach for a config key when the
choice is a genuine PREFERENCE, not an observable FACT. While the prose remedy stood, the
unhandled case CRASHED archive mid-write, and the "noise" framing is why that read as
expected friction for weeks.

## OP-7

**Worked example (real, low severity).** `git-kit`'s auto-detect falls back through
`origin/main -> origin/master -> main -> master`, which omits `dev` -- this repo's own
branch. The impact is bounded, because upstream resolution (`@{upstream}..HEAD`) is tried
first and `dev` tracks `origin/dev` here, so the fallback never fires in practice. It bites
only a branch with no upstream. Recorded as a real gap with an honest severity: the seam
would be a `base_branch_candidates` list defaulting to the four shipped candidates.

**Worked example (real).** `task-kit:task` privileges git as the VCS it detects and
automates. Under another VCS the scripts run no commands and hand submission back to the
agent -- a strictly degraded path baked into the code rather than a pluggable alternative.
The skill does declare this, which is why it is a weaker finding than the durability one:
declared-but-not-configurable is a candidate for the register, not a silent assumption.
