# Task folder CLAUDE.md contract

## `CLAUDE.md` -- continuation prompt + guide

Claude Code auto-loads it when the session's cwd is the task folder; a session
started elsewhere must read it explicitly. This is the agent's first 60 seconds of
orientation. Everything they need in those 60 seconds goes here; everything
else gets indexed and lives elsewhere.

### Required template (seven `##` sections under a single `# Project Overview`)

The seven `##` sections below are template-required. Project-specific `###`
subsections (or `####` deeper) are additional -- include them where the work
needs them. The produced CLAUDE.md does NOT need to annotate
template-vs-additional; the consistent seven `##` shape is the contract.

```
# Project Overview
## Where we are today
### Environment
## Where we want to get to
## Immediate Priorities
## Project vocabulary
## Protocols
### Always-invoke skills (BEFORE any doc reads)
### Required reads on turn 1
### Opening response protocol
### Communication protocol
## Behaviors
### Autonomy status
### Authorizations
### Rules to follow
### Sub-agent orchestration -- main-context preservation
### Anti-patterns to avoid
## Relevant files
### Project folder
### External files
```

### Section semantics

- **`## Where we are today`** -- live state. Static descriptive snapshot:
  environment values, in-flight processes, what's wired up right now. Things
  that are simply *true* of the project as of this hand-off. Includes a
  `### Environment` subsection with cwd, platform, key tool versions, env
  quirks.

  **A version, branch or publish claim written here is a SNAPSHOT, not a
  fact.** It was true when written and nothing updates it. In a workspace
  where other sessions commit, publish, or bump concurrently, it can go stale
  within the hour. Re-read the source -- the manifest, the remote ref, the
  installed artifact -- before relying on one, and especially before passing
  one to a delegated agent as an established premise, where a stale claim is
  laundered into a fact the agent will not re-check. Prefer writing the CHECK
  next to the claim ("skills-kit was 0.66.0 at hand-off; confirm with
  `git show origin/master:<manifest>`") so a reader inherits the way to
  falsify it rather than only the value.
- **`## Where we want to get to`** -- the goal the work is converging on.
  State it falsifiably so the next agent can tell when it's done.
- **`## Immediate Priorities`** -- decisions and actions queued *against* the
  snapshot in "Where we are today." Near-term blockers, pending decisions the
  user needs to make, the concrete next 1-2 actions. **Seam test**: if it
  would still be true after the agent acts (a fact of the project), it
  belongs in *Where we are today*; if acting on it changes it (a decision or
  next step), it belongs in *Immediate Priorities*.

  **Reference view, not a content list.** When this section names work, it
  names it by backticked item id from plan.md's `task_items` block (see
  `handoff-plan-md.md`), optionally with one clause of framing -- it never
  restates an item's content at length and NEVER restates its state. Item
  state has exactly one home (the block); a priority that is a pointer
  cannot drift from the item it points at. Prose stays for genuinely
  non-item content: open questions for the user and standing warnings.
  Open the section with the standing line:
  "Live menu: `task items` (plan.md's task_items block is the source of
  truth)." (`validate` warns on a backticked hyphenated id here that matches
  no item.)
- **`## Project vocabulary`** -- terms, stage names, trial names, domain
  conventions used in the rest of the file. Includes naming evolutions that
  left on-disk paths with old names (e.g. "renamed `cycle` to `pass` in
  prose; on-disk paths retain `cycle`"). The next agent reads the rest of the
  file fluently because vocabulary is established here.
- **`## Protocols`** -- time-boxed procedures with a defined trigger and a
  defined output shape. **Test**: if you can name the trigger ("turn 1", "end
  of every turn", "before any tool use") AND the output shape (a checklist, a
  sentence template, a sequence of skill invocations), it is a Protocol.
  Otherwise it is a Behavior. Subsections:
  - **`### Always-invoke skills (BEFORE any doc reads)`** -- one tool call
    per skill, before reading `plan.md` or any other doc. Skills load
    vocabulary that the rest of CLAUDE.md assumes; reading docs first means
    reading them without the right vocabulary in context.

    **A pointer, not a second list.** The required-skill set has ONE home:
    `task.yaml`'s `skills_to_invoke`, which `task work` merges with the
    always-required baseline and emits as a single initialization block of
    `Skill(...)` lines. This section says so and stops -- it does not
    restate the names. A maintained copy here would be a second source that
    drifts from `task.yaml` the first time either changes, and the copy is
    the one nobody updates. Standing text:
    > Invoke every `Skill(...)` line `task work` emitted, in the order
    > printed, before reading any doc. That block is the complete required
    > set (`task.yaml`'s `skills_to_invoke` plus the baseline); there is no
    > second list to consult. Skill invocations are pre-authorized -- do not
    > ask.

    To ADD a skill to the set, edit `task.yaml`
    (`task update --skill-to-invoke <name> ...`, repeatable, REPLACES the
    stored list), not this section.
  - **`### Required reads on turn 1`** -- explicit list of docs to read
    before acting. At minimum `plan.md`. Add `log.md` only if the next agent
    needs prior rationale to act on turn 1; otherwise leave it on-demand.
  - **`### Opening response protocol`** -- the `orientation moment` for
    session resume. What the agent says, as it opens the turn, after
    reading the required docs. Example template (project-specific text
    varies):
    > "Invoked: <skills, as emitted by `task work`>. Read plan.md (+ any
    > other required reads). Current goal: <restated in own words>.
    > Starting with: <first concrete action>. Route: <delegated implementation
    > worker, planning venue, or direct coordination/CLI action, with the reason>.
    > Unclear / blocked on: <issue, or 'none'>."

    The `Invoked:` and `Route:` clauses are load-bearing: they make a skipped
    initialization or an un-dispatched implementation visible to the user in
    the first turn. Name the implementation worker even for a trivial unit;
    planning and direct coordination/CLI actions use their own routes.

    Write this section so it cannot read as a checkpoint: the agent says
    the line and then STARTS the first concrete action in the same turn.
    "Unclear / blocked on: none" means proceed, not "awaiting go-ahead" --
    an opening protocol that ends the turn on an unblocked task costs the
    user a round trip to say "go" and is the observed failure this wording
    exists to prevent. Write it so the two real checkpoints survive: a
    named blocker, and a decision this folder's Autonomy status has CLAIMED
    for the user. Those still end the turn; nothing else does.
  - **`### Communication protocol`** -- default to `/verbose-updates`'s
    three-part end-of-turn template (see framework). Note project-specific
    overrides here (audit-log shape, domain terminology, what NOT to say).
- **`## Behaviors`** -- standing principles and gates that apply continuously
  regardless of which protocol is firing. **Test**: if it has no trigger --
  it constrains *how* you act between/within protocol firings -- it is a
  Behavior. Subsections:
  - **`### Autonomy status`** -- what the user has CLAIMED: the classes of
    decision they want put to them, plus the presence pattern to expect
    (reading every turn, or returning cold). Everything not claimed follows
    the grant the user's own CLAUDE.md declares -- typically that the user is
    product and the agent is a trusted implementor who consults an
    independent seat when a wrong answer would propagate.
    Optional: if presence-kit (a sibling plugin, not a dependency) is
    installed, the slot may name its modes -- present, afk
    (`presence-kit:afk`), autonomous (`presence-kit:autonomous`) -- and
    `presence-kit:recap` for the report. A mode changes how the agent waits
    and asks. Under the autonomous mode presence-kit asks only what a gate
    requires (its `references/presence.md`, Modes), so a claimed decision
    that must still reach the user is named in this slot as a gate.
  - **`### Authorizations`** -- explicit, named pre-authorized actions. The
    point is to enumerate the standing yes-list so the next agent does not
    round-trip for already-authorized work. Distinct from Autonomy status:
    Authorizations pre-approves ACTIONS; Autonomy status names claimed
    DECISIONS.
  - **`### Rules to follow`** -- project-specific operational rules
    ("background long-running processes"; "ASCII-only in source
    files"; concurrency settings; tool wrappers).
  - **`### Sub-agent orchestration -- main-context preservation`** -- require
    delegated work-product implementation after orchestrate is invoked.
    When authoring this section, record the user's routing rulings and include the runtime instruction shown in the worked CLAUDE.md example. Do not copy this authoring direction into the task file. Runtime instruction example:

    ```markdown
    - Before routing task work, follow `awesome-kit:orchestrate` step 2. Render once for the project and model when you start, resume, or compact the session, and reuse that output across tasks in the same context.
    ```
    Place planning on the main thread only when its model is best suited
    under rendered policy AND it has sufficient verified, decision-relevant
    context; otherwise delegate planning. Optional coordination or read-only
    investigation stays with main only when its model is best for that unit
    AND total delegation cost exceeds direct work. Main may launch and check
    long-running processes; sub-agents cannot spawn sub-agents.
  - **`### Anti-patterns to avoid`** -- explicit don'ts for this work. "Be
    careful with X" is vague; anti-patterns make boundaries concrete.
- **`## Relevant files`** -- file index. Split into:
  - **`### Project folder`** -- contents of the task folder (this work's own
    tree). One-line purpose per file. Indicate which are auto-loaded (the
    required-reads list) vs on-demand.
  - **`### External files`** -- files, scripts, directories outside the task
    folder that this work depends on. One-line purpose per file. Group under
    `####` subsections where natural. Link out to summary documents when the
    underlying data is large.

**One-line purpose per file.** Every doc listed under `## Relevant files`
carries a one-line description of what it is and why the agent would read it.
"Files: a.md, b.md, c.md" is the anti-pattern -- the next agent should not
have to open a file to discover whether to open it.

### Length

**Enforced budget: note at 250 lines, blocking warning at 400** (see
`handoff-size-budgets.md`). The shape is "every section has what it
needs, nothing has accumulated unnecessarily." A section that keeps growing
is a signal its content belongs in a referenced doc and CLAUDE.md should just
link to it. Every session that works the task loads CLAUDE.md, so length is a context
budget; 400 lines is the ceiling `validate` warns at (and warnings gate
`work`), not a goal. Land at or under the 250-line healthy target when the
work allows.
