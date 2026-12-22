# Task folder document size budgets

## Document size budgets (enforced by `validate`)

Length is a context budget, and it is enforced, not advisory: `validate`
(and every verb that re-validates -- `update`, `reopen`, the `work` gate)
applies role-based line budgets to every top-level `*.md` in the folder.
Budgets are measured in lines so you can self-check with `wc -l`:

| Document           | Healthy target (note) | Ceiling (warning) |
|--------------------|-----------------------|-------------------|
| CLAUDE.md, AGENTS.md | 250                 | 400               |
| plan.md            | 300                   | 400               |
| log.md, log-*.md   | exempt                | exempt            |
| any other `*.md`   | (none)                | 800               |

Two tiers:

- **Note** (advisory: not a finding, exit code unaffected) at the healthy
  target -- "approaching budget": rotate now while it is cheap.
- **Warning** (a real finding: warnings gate `work` like any other) at the
  ceiling -- "oversized document": the fix is decomposition per the rotation
  strategy (`handoff-plan-md.md`, "Rotation strategy": rotate history to
  log.md, split detail into referenced docs), not trimming.

Every length finding names the doc, its line count, the threshold, and the
largest `##` sections with their individual line counts -- it tells you what
to move. Two further advisory notes:

- **Dominant section** (CLAUDE.md/AGENTS.md/plan.md, docs of 150+ lines): a single
  `##` section over half the document -- the "Where we are today" /
  "Accomplished" accretion pattern, caught long before the file ceiling.
- **Session diary** (CLAUDE.md or AGENTS.md only): more than 3 dated narrative markers
  (paragraphs opening with a bold date, `**YYYY-MM-DD`). The context file is
  live state, not history; dated narrative belongs in log.md.

Why log.md is exempt: it is the append-only history sink that rotation
TARGETS -- a big log is the system working, and it is only loaded on demand.
Why other docs get a loose 800-line ceiling and no note tier: decomposition
needs somewhere cheap to put content; a tight gate on reference docs would
just chase displaced content around.
