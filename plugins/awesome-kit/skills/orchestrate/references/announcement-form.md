## Announcement form

One line per dispatch, terms only, no free prose:

```
delegating <what> to <target> (<the matched row's shape terms>); recipient: agent (<reason>)
```

The suffix after the semicolon is the answer to step 0 of the rendered tree:
`recipient: agent (<reason>)` or `recipient: child <name> (<criterion>)`. Every
announcement line carries it, the `route:` line included.

The first parenthetical carries the terms from the tree node that ACTUALLY fired -- not
the strongest available justification, not a complete characterisation. Only
`[skill]` terms are permitted, which is what makes the lines aggregate: the
transcript becomes the usage record for which routes get chosen and why.

The rendered worked examples are the `announce.examples` records in
[`../defaults/orchestration.yaml`](../defaults/orchestration.yaml). Keep that
list as the single source of truth for worked targets and matched shape terms.

The `ex-default` and `ex-migration` records illustrate the collapse test. A
rename is one `sed`, so it never becomes `fan-out` however many files it
touches; it is one `mechanical` unit. A migration needing per-file judgment
resists collapsing, so it is genuinely N units. Scale is not the discriminator
and must never be read as one.

*High-cost route:* a routing row carries one `shape` list. In the default
policy, the high-cost row is `shape: [novel, load-bearing]`, so both terms must
match; its `gate` asks for the reason the broader route is the wrong seat. The
list does not encode OR'd groups, and `plan-checkpoint` or `authored-here` do
not add alternate groups to it. Announce only the terms in the matched row.

### Why some terms exist

`underspecified` -- *Why it exists:* announcements are terms-only, so a unit routed by the ABSENCE of
sufficiency needs a label. Without it that branch cannot be announced.

`default` -- *Why it exists:* the default row states no shape of its own, so without this term
the most common dispatch has no legal announcement -- putting the largest hole in
the usage record at the largest population.
