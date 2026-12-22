# Skill-embedded enabling

This contract defines how plugin B can enable a consuming skill in plugin A.
It covers optional edges whose consumer has a `SKILL.md` that hosts the probe.
The probe discloses a current capability and adds nothing otherwise.

The audience is an author who adds this edge and a reviewer who checks it. Use
[optional-plugin-dependencies](optional-plugin-dependencies.md) for dependency
declarations, imports, frontier symbols, and the three runtime states. This
document adds the skill host, consent boundary, and disclose-or-silence rule.

## Vocabulary

This document uses the parent's terms: **owner**, **consumer**, **artifact**,
**frontier symbol**, **absent**, **too old**, and **stale after uninstall**. **Enabling**
means that B lets A do more while A remains whole without B. An **enabling script**
discloses a current capability and points to its instructions. **Consent** is the
skill invocation that admits the disclosure. To **advertise** is to answer that probe.

## Criteria

### EN-1 -- Only an optional edge with a consuming skill qualifies

The parent's Q1 must answer yes: the consumer does its job without B. The
consumer must also have a `SKILL.md` whose invocation can host the probe.

A REQUIRED edge does not qualify. A consumer without a `SKILL.md` does not
qualify. Those edges stay entirely under
[optional-plugin-dependencies](optional-plugin-dependencies.md). They never
become silence-on-absence edges.

**Detection.** Answer Q1 from the action's real no-B path. Then locate the
consuming `SKILL.md`. Reject enabling when either check fails.
**Origin.** The survey found REQUIRED edges across the shipped plugins; the
[shipped-instances table](enabling-shipped-instances.md) gives evidence. The
dev-only yaml-data-editor-kit has no consuming skill.

### EN-2 -- The consuming skill owns the probe and the invocation grants consent

The probe lives in the consuming skill's `scripts/` directory or in a callable
that its script invokes. The skill body states when to run it and where to put
non-empty stdout. Apply the consent rules in [enabling consent](enabling-consent.md).

**Detection.** Trace every probe caller to the consuming `SKILL.md` or an exact
child-skill invocation that it emits. Identify the command, condition, and stdout destination.
**Origin.** The review skills make their md-domain decision in the invoked flow
(`plugins/git-kit/skills/git-code-review/SKILL.md` and
`plugins/p4-kit/skills/p4-code-review/SKILL.md`). The consent rules are introduced here.

### EN-3 -- Discovery proves that the needed capability is current enough

Use one discovery shape that matches the capability:

1. For a shared library, import the module and probe the frontier symbol.
2. For a skill, find its exact catalog name and probe the needed capability
   heading or entry point.
3. For a CLI, resolve it on `PATH` and probe the needed subcommand, flag, or
   versioned entry point.

The first two shapes exist in shipped instances. The CLI shape is introduced here.

"Too old" depends on the discovery shape:

- A shared library imports but lacks the frontier symbol.
- A skill resolves but lacks the needed heading or lane entry point.
- A CLI resolves but lacks the needed subcommand, flag, or entry point.

Treat stale-after-uninstall state as not current enough. Module presence alone
is not proof. Use the parent's discovery, import, and frontier mechanics.

**Detection.** List every capability that the enabled path uses. The probe must
cover the newest one. Remove or age it in a fixture and confirm that stdout is empty.
**Origin.** Orchestrate probes llm-kit entry points
(`plugins/awesome-kit/skills/orchestrate/scripts/orchestration_guidance.py`). The
review skills probe md-domain lane files after catalog discovery
(`plugins/git-kit/skills/git-code-review/references/md-domain-review.md` and
`plugins/p4-kit/skills/p4-code-review/references/md-domain-review.md`).

### EN-4 -- Present discloses, absent and too old are silent

Apply "Permitted disclosure" and "Silence, scope, and revocation" in
[enabling consent](enabling-consent.md).
Present stdout discloses the capability and points to its instructions. Absent
and too-old stdout is empty.

**Detection.** Capture stdout for present, absent, and too-old fixtures. Count
lines, resolve the pointer, and inspect for procedures. Confirm distinct diagnostics.
**Origin.** Catalog presence activates the md-domain claim in both review skills
(`plugins/git-kit/skills/git-code-review/SKILL.md` and
`plugins/p4-kit/skills/p4-code-review/SKILL.md`). The three-line ceiling and
diagnostics location are introduced here.

### EN-5 -- Artifact truth decides whether silence is valid

Enabling is not a fourth branch beside REQUIRED, REFUSE, and DEGRADE. It is the
silent sub-case of DEGRADE where B's absence leaves the artifact true as read.

This is the load-bearing rule: the parent's Q2 requires an in-artifact disclosure
when B's absence makes the artifact read false. Enabling is the narrower true-artifact case.

A rendered policy that claims to list every backend must disclose a missing
registry. That case remains DEGRADE WITH DISCLOSURE under the parent contract.
A policy that makes no claim about presence-kit stays true when the presence
probe prints nothing. That case uses silent enabling.

**Detection.** Read the no-B artifact without outside information. If it implies
that B participated or that an incomplete list is complete, apply the parent contract.
**Origin.** Orchestrate's registry render diagnoses absent or too-old
state in its policy. The policy describes its backend set
(`plugins/awesome-kit/skills/orchestrate/scripts/orchestration_guidance.py` and
`plugins/awesome-kit/skills/orchestrate/references/configuration-machine.md`). The silent
sub-case is introduced here and is induced from the md-domain claim probe.

### EN-6 -- Consent ends with the skill invocation

Apply "Silence, scope, and revocation" in [enabling consent](enabling-consent.md).
Run a fresh probe for each invocation. Hooks, startup paths, and unprompted renderers cannot call it.

**Detection.** Search for every probe caller and every cache read or write.
Confirm that no hook or startup path reaches the probe. Invoke the skill twice
with B removed between calls and confirm that the second call is silent.
**Origin.** Invocation-scoped revocation and the no-cache rule are introduced here.

### EN-7 -- Every enabling edge proves all four rungs

Each enabling edge has tests for these states:

1. **Present.** Stdout has one to three non-empty lines. The capability and
   pointer are accurate.
2. **Absent.** Stdout is byte-empty. Diagnostics identify absence.
3. **Too old.** Stdout is byte-empty. Diagnostics identify the missing
   capability, not absence.
4. **Stale after uninstall.** A stale path or entry can still resolve, but
   stdout is byte-empty because the capability probe fails.

For a shared library, use the parent's `sys.modules` fixtures for absent and
too-old states. Add a stale fixture in which an old module still imports. For
a catalog skill, keep the skill name and remove its capability heading or lane
entry point. For a CLI, keep the executable on `PATH` and remove the required
CLI capability.

Also render the no-B artifact and apply EN-5. The test must show that the
artifact remains true without an absence disclosure.

**Detection.** Locate one test for each numbered state and one no-B artifact
assertion. Confirm that absent and too-old tests make distinct diagnostic
assertions while both require empty stdout.
**Origin.** The four rungs extend the parent's absent and too-old test pattern
with its documented stale-after-uninstall state. Catalog capability fixtures
come from the md-domain review fallbacks. CLI fixtures are introduced here.

## Consent

Must read when writing or reviewing a probe caller, its output, or its caching: [enabling consent](enabling-consent.md).

## Applying the contract to the shipped instances

[Shipped enabling instances](enabling-shipped-instances.md). Search when classifying a surveyed cross-plugin edge or looking for a worked enabling instance.

## Anti-patterns

- **Manual injection.** Keep stdout to the disclosure and pointer. Put all
  procedure text in the referenced owner material.
- **Rendered absence.** Emit zero stdout for absent and too-old capabilities.
  Put their distinct diagnoses in `--explain` or a log.
- **Hook probe.** Call the probe only from the consented skill invocation.
- **Cached probe.** Run it again for each invocation.
- **Hard dependency for simplicity.** Keep Q1-optional owners out of the
  consumer's required plugin dependencies.

## Reviewer checklist

Must read when reviewing a change that adds or edits an enabling edge: [enabling reviewer checklist](enabling-reviewer-checklist.md).

## Relationship to optional plugin dependencies

[Optional plugin dependencies](optional-plugin-dependencies.md) remains the
source of truth for REQUIRED, REFUSE, DEGRADE, shared-library mechanics,
frontier probing, remedies, and artifact disclosure. Enabling adds no manifest
and no owner-published advertisement layer. It defines only the skill-embedded,
silent sub-case of DEGRADE that passes Q2.
