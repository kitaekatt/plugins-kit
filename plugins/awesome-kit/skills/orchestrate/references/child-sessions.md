# Child sessions

A session is a child session when its brief says a parent session started it
and names the parent's session id.

## When a child is done

A child learns its work is done in one of two ways: it runs /awesome-kit:arewedone itself,
or the user runs /awesome-kit:arewedone in the child's session. When the result is done,
the child asks its parent to archive it by sending a message to the parent's
session id (SendMessage in Claude Code).
