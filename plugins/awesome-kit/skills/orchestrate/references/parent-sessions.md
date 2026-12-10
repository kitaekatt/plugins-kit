# Parent sessions

A parent session has child sessions or can start them. A child session is one a
parent started with start_session.

The rule for choosing a child session as a unit's recipient, briefing it, and
retiring it is the `recipient` block of
[defaults/orchestration.yaml](../defaults/orchestration.yaml). The policy
renderer prints it as step 0 of the decision tree ("Recipient: child session or
agent"), so the facts are stated once, there. Read the rendered step 0; do not
restate it here.

A child session follows [child-sessions.md](child-sessions.md).
