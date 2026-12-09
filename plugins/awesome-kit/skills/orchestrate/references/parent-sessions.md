# Parent sessions

A parent session has child sessions or can start them. A child session is one a
parent started with start_session. This reference applies only where the
session tools exist; without them every unit goes to an agent.

## Choosing a child session as the recipient

Decide at planning time (step 3), before choosing a model. Give a unit to a
child session when you judge that a child would finish the whole job sooner
than an agent would. Judge it by these criteria; one is enough:

1. **Many independent deliverables.** Would independent deliverables wait in
   line behind each other while the parent checks agent results and talks with
   the user? A child handles its own deliverable's results and conversations,
   so the deliverables move forward at the same time.
2. **Unrelated context.** Will managing the deliverable to completion --
   corrections, review and CI rounds, user feedback -- build up context the
   rest of the work does not need? A background agent's context ends when it
   returns, so each later round comes back through the parent. A child manages
   the deliverable to completion, so that context stays out of the parent's.

A unit given to a child must also:

- produce its own result, even one the parent waits on;
- be work that could be done in a worktree of its own, whether or not the
  child uses one;
- start from a short, complete brief, with no need for the parent's
  conversation history.

One child may take several related deliverables. Everything else goes to an
agent, routed as usual.

## Briefing a child

The brief:

- tells the child to run /orchestrate before it begins work;
- tells the child it is a child session and names its parent's session id, so
  it knows where to send its archive request.

## When a parent gets an archive request

The request arrives as a message from the child's session. The parent checks
the child's result against its actual diff, branch or PR, as
step 7 requires for any unit. It then asks the user whether to archive the
child, and archives it only after the user says yes.
