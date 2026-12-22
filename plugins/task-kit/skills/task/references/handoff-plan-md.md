# Task folder plan.md contract

## `plan.md` -- the plan

Read on turn 1 because CLAUDE.md tells the agent to. Two sections only:

1. **Accomplished** -- one line per completed step. No implementation detail.
2. **Forward overview** -- opens with the `task_items` block (below), the
   index of open work; then the next 1-3 items in actionable detail (prose
   sections keyed by item id, e.g. `### nano-swipe-controls -- <title>`);
   later items as one-line summaries or just their block entry.

### The `task_items` block (the open-item menu)

An **item** (accepted synonym: "work item") is the enumerable unit of next
work within the task -- a goal, a chore, a blocked decision, a watch item.
The `task_items:` typed unit, a fenced YAML block at the top of the Forward
overview, is the SINGLE home for the task's open items; `task items`
enumerates it and `validate` checks it. Item state lives there and only
there -- everything else (CLAUDE.md priorities, prose) references items by
id.

```yaml
task_items:
  items:
    - id: nano-swipe-controls        # kebab-case, unique within the task
      title: "Nano swipe-gesture controls"
      state: in-flight               # available | in-flight | blocked-user | deferred
      priority: P1                   # optional; same P1-P3 scale as task.yaml
      note: "resume: see log 2026-07-09"   # optional one-liner
```

Use a non-empty, one-line `title`. An optional `note` is one line of state
context: what blocks the item, why it is deferred, or where to resume. Put
longer detail in the plan.md section keyed by the item id.

The four states (cf. the in-flight triage buckets below) are: `available`
(queued, ready to start), `in-flight` (under way,
including paused mid-step), `blocked-user` (needs a user decision or the
user's hands), `deferred` (parked deliberately). There is **no `done`
state**: completion is REMOVAL from the block at the rotation pass -- one
line in Accomplished, detail to log.md. The block enumerates open work only,
a moving window like the rest of the plan. Within equal priority (and among
items with none), list order means sooner. An item that outgrows the block
(own plan, own sessions) is promoted to a task of its own (`init` + a
`task_list` reference); it is an item exactly as long as it needs no
identity outside this plan.

### Converting a pre-contract folder (one-time)

A folder created before the task-items contract has no `task_items` block;
`validate` warns ("no task_items block") and the warning gates `work`. The
conversion is the FIRST act of the next update/hand-off pass on such a
folder -- do it before any other rotation work, and do it completely. The
correct end state is: **the block is the only carrier of open-work state
anywhere in the folder.** A half-conversion (block added, but old forms left
behind still carrying state) recreates the drift this contract exists to
kill.

1. **Sweep all three documents for open work.** The legacy forms it hides
   in: CLAUDE.md Immediate Priorities entries and dated "RESUME HERE" /
   status banners; plan.md Forward-overview prose steps, `GOAL:` heading
   blocks, and `[ ]/[x]` checkbox lists; log.md `(OPEN)` tags and the
   watch-list / carry-forward fragments at the tail of recent entries.
2. **Dedupe into distinct items.** One entry per unit of work, however many
   documents and wordings mention it. Pick kebab-case ids; keep the freshest
   wording (the log and dated banners usually beat a stale priority list).
3. **Map states via the in-flight triage buckets below**; put blockers,
   reasons, and resume pointers in `note:` (one line each).
4. **Write the block** at the top of the Forward overview.
5. **Rewrite CLAUDE.md Immediate Priorities as the reference view** (ids +
   the standing line; state stated nowhere).
6. **Retire the superseded forms.** A `GOAL:` block becomes an id-keyed
   detail section (`### <id> -- <title>`, state parenthetical dropped); done
   checkbox entries collapse to Accomplished one-liners; open log items are
   now in the block (promotion rule) -- leave the log prose as history, but
   nothing outside the block may READ as a live open-work list.
7. **Re-run `validate` until clean.** Clean validate -- no missing-block
   warning, no stale item references -- is the definition of conversion
   done; do not end the pass with findings outstanding.

**Enforced budget: note at 300 lines, blocking warning at 400** (verify with
`wc -l plan.md`; see `handoff-size-budgets.md`). plan.md is read on turn
1 of every session, so length is a context budget; 400 lines is the ceiling
`validate` warns at (and warnings gate `work`), not a goal.

Apply rotation by default to stay under this target -- it is not a fallback
that activates only when over the limit, it is the standing discipline.

**Rotation strategy: history first, optional second.** When reducing, walk
the file with this priority:

1. **Primary -- move historical content out.** Completed-step detail,
   retrospective context, accumulated session-by-session log -- these go to
   `log.md` (or `step-N-completed.md`). A completed step keeps a one-line
   summary plus a link to log.md; no implementation detail.
2. **Secondary -- move not-always-required forward content out.** Optional
   branch detail, "alternative approach" subsections, grown parked-decision
   lists, far-future-step explanations -- these go to referenced docs
   (`alternatives.md`, `parked.md`, `step-N-details.md`) with a one-line
   pointer in plan.

Removing future work from plan is more expensive (the next agent has to
follow a link to know what's coming) than removing past work (the next agent
does not care). The plan is a moving window, not a record.

**In-flight triage.** Before writing the forward overview, classify every
in-flight item into one of four buckets; two map to `task_items` states
(blocked-user; available or deferred) and two stay outside the block:

- **Blocked on user decision** (`state: blocked-user`) -- reference the id
  under `## Immediate Priorities` in CLAUDE.md; record what is needed in the
  item's `note:`.
- **Blocked on prior step** -- list in plan.md as the prior step's
  continuation, not as a standalone item (a soft ordering note like "after
  `<id>`" fits in `note:` when it must stand alone).
- **Done but uncommitted** -- note in plan.md so the next agent does not
  re-do.
- **Queued** (`state: available`) -- ready to start; the next-1-3-items
  actionable detail covers the top of the list. Deliberately parked work is
  `state: deferred` with the reason in `note:`.
