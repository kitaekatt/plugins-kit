# Area ownership: worked examples

Worked examples for the area-ownership pattern defined in [area-ownership.md](area-ownership.md).

## Worked example: project-management document

A `/project-mgmt` document owns "project management" with three sub-areas -- tickets, milestones, approvals -- with each sub-area's runtime contract extracted to its own per-sub-area reference doc (Pattern 3c).

**Identity + scope (in the parent document):**

```yaml
reference_skill:
  identity: Source of truth for project management -- ticket lifecycle, milestone planning, and approval routing.
  scope:
    covers:
      - ticket creation, triage, status transitions
      - milestone planning, dependency tracking, due-date management
      - approval routing, sign-off tracking, escalation
    excludes:
      - billing and invoice approval (owned by the finance doc)
      - vendor onboarding (owned by the vendor-mgmt doc)
      - personnel changes (owned by the HR doc)
```

**Sub-area registry (in the parent document):**

```yaml
sub_areas:
  - name: tickets
    description: ticket creation, triage, status transitions
    keyword_cues: [ticket, issue, bug report, task, triage]
    reference: references/tickets.md
  - name: milestones
    description: milestone planning, dependency tracking, due-date management
    keyword_cues: [milestone, sprint, release, deadline, schedule]
    reference: references/milestones.md
  - name: approvals
    description: approval routing, sign-off tracking, escalation
    keyword_cues: [approval, sign-off, review request, escalate]
    reference: references/approvals.md
```

**Derived greeting menu (rendered to the user on bare invocation):**

```
How can I help you with project management?
 - ticket creation, triage, status transitions (`/project-mgmt tickets`)
 - milestone planning, dependency tracking, due-date management (`/project-mgmt milestones`)
 - approval routing, sign-off tracking, escalation (`/project-mgmt approvals`)

Or can I help you with something else?
```

**Per-sub-area runtime contract (in `references/tickets.md`):**

```yaml
area_config:
  state_terms: [open, triaged, in_progress, blocked, resolved, closed]
  operations: [create, triage, assign, transition, comment, close]
  scope_axes:
    - name: target
      values: [single, batch]
  canonical_phrasing: |
    I'll <operation> ticket <id> at <target> scope. Confirm?
  llm_dependent_content: [triage_recommendation, summary]
  dependency_order:
    - triage before assign
    - transition to resolved before close
```

The document owns one area (project management) which decomposes into three sub-areas. Each sub-area has its own runtime contract declared in its reference doc per pattern 3c.

## Worked example: routing across documents

A user asks "how do I escalate this approval?" The agent matches against each candidate document's area declaration:

- `/project-mgmt` -- `scope.covers` lists "approval routing, sign-off tracking, escalation"; `sub_areas` has an `approvals` entry with `keyword_cues` containing "escalate". Match.
- `/finance` -- excluded by `/project-mgmt`'s exclusion clause ("billing and invoice approval -- owned by the finance doc"); not a match for THIS question.

The agent routes to `/project-mgmt`, then within `/project-mgmt` the `approvals` sub-area's keyword cue resolves the request to the approvals reference doc. Routing took two scope reads, not three full document reads.
