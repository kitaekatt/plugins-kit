# Bootstrap Pass Record

## Messaging Protocol

An optional protocol that bootstrap scripts can use to communicate with the engine. Scripts that use the protocol get structured features (fix-all aggregation, user messaging, re-run triggers). Scripts that don't use the protocol just run and return.

The engine collects messages from all plugin scripts and emits a unified response. The output format depends on the consuming hook:

- **SessionStart** (foreground, stdout): `hookSpecificOutput` with `hookEventName: "SessionStart"` and `additionalContext` injects instructions into Claude's context. `systemMessage` shows a summary to the user.
- **UserPromptSubmit** (background, via `bootstrap_display.pending`): the same shape with `hookEventName: "UserPromptSubmit"` -- `additionalContext` carries the log + fix-all directives to Claude; `systemMessage` shows the summary to the user. Note: `systemMessage` alone is user-facing only -- Claude never sees it, which is why the directives always ride in `additionalContext`.

### The pass record (`records.py`)

`bootstrap_events.jsonl`, in the engine data dir, is the **complete record of a
pass**. Everything a full or project-only pass learns once it has opened the
record goes in it: every check outcome including passing ones, every failure
dict with all its fields (`agent_msg`, `user_msg`, `install_state`, the
`elevation` descriptor), the `systemMessage` and `additionalContext` payloads
each audience was sent, subprocess diagnostics, and crash tracebacks -- in every
mode, `--console` included. The only changes made to a value are secret
redaction and the 64 KB per-value bound, both described below.

Some engine runs leave nothing in it. The always lane writes only a
`bootstrap always` block to `bootstrap.log`, and a lock stand-down writes only a
`bootstrap lock` block. An unsupported-platform exit emits only its notice. A
transient first-party import crash under `--console` is not recorded. For these,
read `bootstrap.log` or the console output.

**Why it exists.** Before the pass record existed, `bootstrap.log` was both the record *and* an input to
the display: the engine read the log back through a marker and pasted it into
the next pass's output. So any entry written to the log would eventually surface
to the user, and the only way to keep something out of the display was to keep
it out of the **log**. That is why `ok_entries` were dropped from the log
entirely unless `log_success_checks` was set -- a *display filter* deciding what
got *recorded*. Retention was a consequence of presentation, and every UX
decision quietly cost information.

The record breaks that by being a **separate artifact with no display role at
all**. `bootstrap.log` keeps its curation: ok entries stay gated on
`log_success_checks`, which still does real work, because the log IS read back
and an ungated ok entry would reappear in the next pass's display. What the gate
no longer decides is *retention* -- every ok entry reaches the record whether or
not it reaches the log.

`_read_new_log_entries` reads every display-eligible block, not only
`--- Shell ... ---` blocks. Blocks from other processes can carry required
results. For example, a fix-all pass writes a `<label> elevation` block so its
re-check can display "fix runner completed successfully".

Three block prefixes are hidden from the user: `bootstrap always`,
`bootstrap harvest`, and `bootstrap lock`. They report internal scheduling and do not enter
`systemMessage`. This filter also prevents repeated harvest launches from
producing repeated user-facing lines. The complete blocks stay in
`bootstrap.log` and remain available in `additionalContext` when a caller
reports them directly.

The payoff is that **presentation became free**. A collated line may be as short
as the UX wants; a label may be swapped for a slug; a whole section may be
suppressed -- none of it loses anything, because the full text is one `grep`
away. Every rule in [Collated message text](engine-collated-messages.md#collated-message-text-messagespy) is therefore a readability judgement, not a
safeguard.

**Write discipline, and the one thing that changes it.** Records are buffered
and written at exit (`atexit`), so a pass costs two file writes rather than
hundreds, and a single append-mode `write()` keeps each pass's block contiguous
even when another pass appends concurrently -- the same `O_APPEND` discipline
`log.py` uses. The cost is that there is nothing to *tail* mid-pass.

`events.watch` in the same data dir is the opt-in that lifts it. While that
marker exists, `record()` flushes as it goes (`_flush_if_watched`), throttled by
`WATCH_POLL_INTERVAL` -- one second, which also bounds how often the marker is
stat'd, so an unwatched pass pays one `os.path.exists` per second and nothing
else. The marker is written and removed by the `bootstrap` PATH lever's
attach-and-tail path (`scripts/bootstrap_cli.py`), and is the only reason a live
tail of a running pass shows anything. Removal is covered on the normal path, on
an exception, and on the Ctrl-C that is the likeliest way a tail ends: a marker
left behind would make every later pass flush per second for a reader who has
gone.

**Division of labour:**

| Artifact | Role | Filtered by |
|---|---|---|
| `bootstrap_events.jsonl` | complete record | no display filter; secrets redacted, each value bounded at 64 KB |
| `bootstrap.log` | curated human log -- the file to `tail`, and the one `bootstrap_guard` keys on | `log_success_checks` (display scope, not retention) |
| `systemMessage` | what the user sees | width + collation rules |
| `additionalContext` | what Claude is told | remediation relevance |

**How entries reach it without touching call sites.** `records.RecordingList`
is a `list` subclass that mirrors every `append` into the record. The engine
collects entries by appending to shared lists -- from `ctx.action()`/`ctx.fail()`
and from dozens of sites holding a list reference directly -- so recording at the
*list* covers all of them: no `ctx.*` caller changed **to be recorded**. (Many
sites also carry an authored `display=` label -- that is the separate, opt-in
width mechanism in [Collated message text](engine-collated-messages.md#collated-message-text-messagespy),
not a cost of recording.) Helpers that build and return plain lists
(`ensure_self_registration`, the shared-lib sweep) are recorded explicitly by
their callers via `_record_entries`.

**Retention.** Rotates at 2 MB keeping one generation, by atomic rename (safe
while a concurrent pass holds the file open in append mode -- that writer keeps
appending to the rotated file and loses nothing). Any single value is bounded at
64 KB and says so when the bound bites.

**Redaction is not optional.** A more retentive record is a larger
secret-exposure surface, and "user config: API keys" is a first-class bootstrap
condition. `records.redact()` masks secret-named mapping keys and secret-shaped
substrings (`Authorization:`, `token=`, `--password`) at **record time, never at
render time** -- a secret must not exist in the file at all. It is a heuristic and
is documented as one: it raises the cost of a leak, it does not prove the
absence of one.

**Never load-bearing.** Every recorder entry point swallows its own exceptions,
and a recorder that cannot be constructed degrades to a no-op stand-in.
Bootstrap's job is to provision the machine; no observability failure may cost a
pass.
