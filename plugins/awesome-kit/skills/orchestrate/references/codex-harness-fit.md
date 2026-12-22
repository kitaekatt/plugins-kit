# When a harness is warranted at all

A harness is not a transport wrapper. A raw endpoint returns text; codex
supplies the agent loop, the shell / file / apply_patch tools, instruction-file
ingestion, a sandbox, a working directory, and a machine-parseable result. That
is worth roughly 11,000 tokens of fixed prompt overhead per run and turns a
seconds-long call into a minutes-long session.

So the rule is: **a harness is warranted exactly when the information the unit
needs is not knowable when the prompt is written** -- it must discover what to
read, verify its own output, iterate, edit files in place, or honour
instruction files it was not handed. Pure transformation of a fully supplied
context -- summarize, classify, translate, rewrite, extract, score -- is a
completions call and must stay one. Wrapping such a unit in a harness buys
nothing and pays the whole overhead.

**Truncation mid-tool-call poisons the session.** A turn that hits the token
limit while emitting tool-call arguments produces unparseable JSON, and every
later request carrying that history then fails outright -- not just the turn
that truncated. It is unrecoverable within that session and invisible until it
happens. The mitigation is generous token budgets: do not squeeze a unit on
this backend to save capacity.
