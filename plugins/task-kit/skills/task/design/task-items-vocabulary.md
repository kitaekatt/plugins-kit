# Task Items -- vocabulary

Section 3 of the task items design, [task-items-design.md](task-items-design.md). Where code and this
document disagree, the code is authoritative.

- "Item" names the honest superset: a goal, a chore, a blocked user decision,
  and a watch item are all comfortably "items". Subset names considered and
  rejected: **goal** (outcome-shaped only; collides with the task-level goal
  in `## Where we want to get to`, and would drag the retired `GOAL:` block's
  recorded-only semantics onto in-flight chores), **deliverable**
  (artifact-shaped only; contradicts completion-is-removal; the right
  altitude for the word is a field inside an item's detail section, where the
  old GOAL blocks used it), **step** (implies sequence; collides with the
  rotation discipline's "completed-step detail"), **todo** (collides with the
  native TodoWrite system the skill explicitly disclaims).
- **Accepted synonym: "work item"** (ratified 2026-07-09). It denotes exactly
  the same unit; the skill's dispatch surface routes it identically (SKILL.md
  keywords for the `items` capability include both, plus "open items"). The
  synonym is routing vocabulary only -- contracts, schemas, and template text
  use "item" / `task_items:`.
- It is deliberately NOT "sub-task": an item has no folder, no task.yaml, no
  lifecycle verbs, cannot be referenced from outside its task, and cannot be
   a task-level lifecycle state. In this system there is no sub-task entity -- there are tasks
  and there are items, and the boundary is whether the unit needs identity
  and lifecycle outside its parent's plan. An item that outgrows the block is
  promoted to a task (`init` a folder, link via `task_list` /`depends_on`,
  remove the item).
- The existing convention terms map onto it rather than surviving alongside
  it: "immediate priorities" = the highest-priority open items (a view, not a
  structure); "recorded goals" (the `GOAL:` convention) = items in state
  `available` or `deferred` with a detail section; "open items" = the block's
  contents.
