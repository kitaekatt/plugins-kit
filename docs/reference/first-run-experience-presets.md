# The first-run experience: presets and capability clusters

Preset membership and the rules that bound it, for the first-run pattern in
[first-run-experience.md](first-run-experience.md).

## A preset controls install footprint, not skill availability

The distinction that makes the two presets tractable: a preset decides which
plugins provision by default, not which skills exist. Skills are always
present once a plugin is installed -- the marketplace has no mechanism that
hides a skill from an installed plugin -- so the only thing a preset can
change is which plugins get installed and enabled without being asked for by
name.

This matters because it locates where harm can actually originate. A capability
audit of every plugin and skill in the marketplace found that **every harm case
traced to a `bootstrap.json`** (an unattended install, a `required_fields`
prompt that interrogates the user for something they may not own, a hook
registered on every session) **or a SessionStart script -- never to a skill
merely being loadable.** A skill sitting unused costs nothing; an elevated
system package install, or a write into the user's project, costs something
whether or not the user ever invokes the skill that caused it.

Per-skill opt-in is a solved problem independent of presets: several skills
already ship `disable-model-invocation: true` so they load without
autonomously triggering. A preset does not need to reach down to that level --
its job is coarser and stops at the plugin boundary. Name a preset for what it
PROVISIONS, not for a stance on how each skill inside it behaves.

## The two presets: default and elective

The audit above is also what settles the tier count two sections up. It
resolved into two presets along a single line: what should provision on a
machine with no stated preference, versus what a user explicitly opts into
because they want the tooling to hold them to a standard.

**The default preset** -- `bootstrap`, `bootstrap-stuck-fix`, `claude-ui-kit`.
A machine that provisions its own dependencies, repairs a wedged plugin
registry, and has a status line. Nothing in this set changes how the user
works, gates anything, or writes into their repo. `bootstrap` is mandatory and
`bootstrap-stuck-fix` is a dependency-free safety net, so `claude-ui-kit` is
the only genuinely elective member -- the default preset is honestly "the
substrate, plus a status line." Self-identifying as: *I want good tooling that
does not have opinions about my process.*

**The elective preset adds the rigor cluster** -- `git-kit`, `skills-kit`,
`awesome-kit`. Multi-agent review before push; SKILL.md, CLAUDE.md, and
project-doc auditing and authoring; durable task folders; background-agent
delegation under a rendered routing policy; plus the smaller conveniences
those plugins carry (the poster). This preset changes how
the user is made to work -- review becomes a gate, task folders want
committing, delegated work spends tokens without a hard ceiling -- so it is
deliberately not the default, and it is deliberately the preset the picker
copy should make attractive: a user who takes the default preset sees almost
nothing happen, which is correct but will not sell itself.

Everything not named in either preset is on request, for either of two
reasons: it requires the user to already own something (see Domain, below), or
it is simply not judged worth defaulting for everyone (a plugin can lack any
ownership prerequisite and still not clear that bar). "On request" is a single
rule covering both.

## The four capability clusters

The audit that produced the two presets classified every plugin's opinions
into four clusters, and the clusters are worth keeping as vocabulary for
future preset or routing decisions, not only for the two presets that resulted
from this one:

| Cluster | What it changes |
|---|---|
| **Ambient QoL** | How Claude Code looks and what it reports -- a status line, a poster. |
| **Rigor** | How the user is made to work -- review gates, audits, durable task tracking. |
| **Domain** | Requires the user to already own the thing the plugin automates -- a depot, a UE project, a Hue bridge, an account. |
| **Architecture kits** | Meaningful only if the user is building the shape the kit assumes. |

**Rigor and Domain are orthogonal axes, not adjacent points on one ladder.**
`p4-kit` is the falsifier for any design that treats them as one dimension: its
*capability* is pure Rigor -- it runs the identical multi-agent review pipeline
as `git-kit`, sharing `bootstrap_lib/code_review/` -- but its *delivery* is
pure Domain, requiring a depot plus an elevated system-wide Perforce install.
Placing it in the opinionated preset elevate-installs Perforce on everyone who
does not use Perforce; leaving it out costs Perforce users the tier's headline
capability for no domain-shaped reason. A one-dimensional ladder cannot place
`p4-kit` correctly at any point on it -- which is why domain-shaped plugins sit
outside both presets entirely rather than forming a third tier between them.

**A preset must be computed over its dependency closure, not a hand-written
list.** `awesome-kit`'s `bootstrap.json` auto-installs `skills-kit`
(`"install": "auto"`), so a preset that lists `awesome-kit` without also
listing `skills-kit` is not wrong today only by accident -- it is one
dependency edit away from silently installing something the preset never
named. Compute the closure; do not hand-maintain the expansion.
