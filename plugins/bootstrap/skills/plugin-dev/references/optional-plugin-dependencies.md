# Optional plugin dependencies: plugin A uses plugin B if it is installed

How a plugin in this marketplace consumes another plugin's shared library when
that plugin may be absent, older than expected, or left behind after an
uninstall -- and what the consumer owes the user in each state.

The one-line rule and the submit gate live in `plugins/CLAUDE.md`. This
document holds the decision rule and the states a probe must distinguish.
Must read when implementing an edge: the mechanics each branch requires are in [optional-dependency mechanics](optional-dependency-mechanics.md).
Must read when reviewing an edge: what a reviewer checks is in [optional-dependency review](optional-dependency-review.md).

Audience: an author adding a cross-plugin import to a shipped plugin, and a
reviewer of that change. It does not restate the bootstrap mechanics it builds
on; those are shipped with the bootstrap skill and are cited where they apply:

- `plugins/bootstrap/skills/bootstrap/references/deferred-requirements.md`
  -- the escalate-vs-defer rule (does a developer who never invokes the
  capability notice it is unmet?).
- `plugins/bootstrap/skills/bootstrap/references/action-triggered-install.md`
  -- `install: "manual"`, preflight-then-ask, the mid-session install.
- `plugins/bootstrap/skills/bootstrap/references/library-consumption.md`
  -- the `.pth` linking model, and why no consumer can pin a version.
- `plugins/CLAUDE.md`, "Why shared libs rather than published packages" and
  the shared-lib version-probing paragraph.

## Vocabulary

**Owner** -- the plugin that declares `shared_libs` and ships the library
(for example, a plugin that ships a first-party library such as `skills_kit_lib`).

**Consumer** -- the plugin that declares `shared_lib_imports` and imports it.

**Artifact** -- the thing the consumer's action hands the user: a rendered
review, a rendered policy, a JSON envelope, a file. The artifact is where
truthfulness is judged, because it is the only thing the user reads.

**Frontier symbol** -- of the symbols a consumer uses from the library, the
one with the latest owner ship date. It is the symbol that decides whether a
linked copy is "current enough", so it is the one to probe.

## The three runtime states, and why `import` cannot tell them apart

A consumer venv is linked to the owner's source by a `.pth` that names a
version-independent directory (`_shared_libs/<name>/`). Consequences that are
true by construction (`plugins/bootstrap/bootstrap_lib/shared_lib.py`,
`link_shared_lib`; `engine.py`, `_phase_shared_libs`):

1. **Absent.** The owner was never installed, so the directory does not
   exist. The engine records the consumer link as `skipped` and routes it to
   `ctx.ok`, which is verbose-only. **Nothing is shown at session start.** The
   point of need is the first and only place the user learns anything.
2. **Too old.** The owner is installed at a version that predates a symbol
   the consumer uses. `import <lib>` succeeds; the symbol is missing. The
   failure is `ImportError: cannot import name ...` on a `from` import, or an
   `AttributeError` deep in a call path.
3. **Stale after uninstall.** The owner was installed, then removed. Nothing
   prunes `_shared_libs/<name>/` or the consumer's `.pth`, so `import <lib>`
   still succeeds against whatever source was last synced. To the consumer
   this is state 2 wearing state 1's clothes.

`ModuleNotFoundError` identifies state 1 only. States 2 and 3 are identified
only by probing for the frontier symbol. A message that says "not installed"
for state 2 or 3 tells the user to install a plugin they already have.

## The decision rule

Answer two questions, in order.

**Q1. Can the plugin do its job at all without B?**

No -> **REQUIRED.** B is a dependency, not an option. Declare it so it is
installed for everyone and import it as you would any dependency.
Q2 does not apply; follow Mechanics: REQUIRED in
[optional-dependency mechanics](optional-dependency-mechanics.md).

Yes -> B is optional. Go to Q2. The test is deferred-requirements.md's: a
developer who never invokes the B-backed capability must not notice B is
unmet.

**Q2. When B is unavailable, can the action still hand the user an artifact
that is TRUE as read?**

Ask it concretely: a reader with no other information reads the artifact. Do
they conclude that B participated, or that the world is B-less, when neither
is the case? If so, the artifact is a false claim.

- The artifact would be read as if B had participated, or it asserts a fact
  about the machine that B's absence falsifies, and the consumer cannot state
  the gap INSIDE that artifact -> **REFUSE.** The unit that needs B fails
  with a diagnosis. It produces nothing that could be mistaken for the real
  thing.
- The consumer can state the gap inside the artifact the user reads -> **DEGRADE
  WITH DISCLOSURE.** The unit that needs B is omitted, and the artifact
  carries one line saying what is missing and why.

Both branches share an absolute: **never substitute.** Not a cheaper model
for the configured one, not a config-literal for a rendered value, not an
empty result for a failed one, unless the substitution is named in the
artifact. A silent substitute is the one outcome this rule exists to prevent,
because the artifact then looks identical whether B ran or not.

**"Did the user ask for it" is a proxy, not the axis.** A B-need that exists
because the user configured it (a review profile naming an endpoint, a
workflow node naming a transport, a job naming endpoints) nearly always lands
in REFUSE, because the user will read the artifact against their own
configuration. But a B-need the user never asked for can still produce a false
claim -- a rendered policy that says "the models listed are the only ones that
exist here" while omitting a harness the user installed is false whether or
not the user asked for the row. The question to answer is always Q2.

**Refuse at the unit, disclose at the artifact.** In practice both branches
have the same two-level shape. The unit that needs B (one review lane, one
harness-model row) refuses or is omitted; the enclosing artifact (the review,
the policy) is still produced, and it is the enclosing artifact that carries
the disclosure. A failed lane exits non-zero; the review renders a `## Lane
failures` section. The rule is that the disclosure must reach the artifact the
user reads. A note that appears only under a `--verbose` or `--explain` flag is
diagnostics, and diagnostics are not disclosure.

Must read when implementing the manifest, import, probe, disclosure, or test mechanics for a REQUIRED or optional edge: [optional-dependency mechanics](optional-dependency-mechanics.md).

Must read when reviewing a change that adds or edits a cross-plugin import: [optional-dependency review](optional-dependency-review.md).

## Relationship to the shipped bootstrap references

This document adds three things those references do not state: the Q2 split
between refusing and degrading, the three runtime states and the requirement
to diagnose them apart, and the rule that disclosure must reach the artifact.
Everything about declaring, linking, preflighting, asking, and installing is
theirs and is not repeated here.

The skill-embedded, silence-on-absence sub-case of DEGRADE is defined in
[skill-embedded enabling](enabling.md). It applies only when the artifact stays
true without the owner and a consuming skill provides the consented probe host.
