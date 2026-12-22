# Bootstrap Collated Messages

### Collated message text (`messages.py`)

A **collated** message is one that flattens several independent items onto a
single line: a display section's action list, the elevation queue's task
labels, the ASK-item list in the `AskUserQuestion` directive. Five rules apply
to every one of them; `bootstrap_lib/messages.py` is the implementation.

**1. Number the items: `(1) x; (2) y`.** A bare separator produces a run-on
sentence, and most items contain their own commas and semicolons -- so the
boundaries between items are not merely hard to see, they are unrecoverable.
`numbered()` prefixes each item with its ordinal and leaves a single item
unnumbered (`(1) x` alone disambiguates nothing). Note the ordinals are
presentational only: they are not the `_format_indexes` fix-all item numbers
Claude acts on, which are computed separately over the failure list.

**2. A collated item is at most 40 characters** (`messages.ITEM_MAX`). A
collated line carries N items plus a header; past roughly this width it stops
being a scannable list and becomes a paragraph the user skips -- which is how a
real remediation offer goes unread. The limit is per *item*, not per line, and
it applies to **every** collated surface: the display sections, the fix-all
offer, and the ASK directive alike. One exception: the venv handler's
locked-file label (end of this document) is longer, because it names the action
the user must take.

**3. Reach the limit by shortening, never by cutting off.** No `...`, ever. A
label that stops partway through an identifier is unrecognisable, and the reader
cannot tell what was dropped. Three mechanisms, in order:

1. **An authored `display=` label** -- the preferred answer:
   ```python
   ctx.action(
       f"font {name}: not installed and no download declared for {os}",
       display=f"font {name}: no download declared",
   )
   ```
   The entry text stays complete for the log and the record; only the collated
   line uses the short form. It travels on the entry itself (`records.Entry`, a
   `str` subclass carrying `.short`), so it survives the `list(...)` copies that
   build the display sections.
2. **A clause derived at a separator** (`derive_short()`). Entries here almost
   all read `<subject>: <verdict> - <explanation>`, and dropping the explanation
   leaves a whole phrase that still names the subject: `uv: FAILED - install
   attempted but uv not found in PATH` becomes `uv: FAILED`. This is why an
   authored label is the exception rather than the rule.
3. **Nothing.** If neither yields something that fits, the item renders
   over-length. That is a **bug at the call site**, not a case to paper over --
   and `tests/bootstrap/test_message_width.py` fails the build, naming the file
   and line, when the entry is static text passed to `ctx.action`, `ctx.fail` or
   `append_rich` without `display=`. It does not check a direct `.append()` to
   an action list, an `_append_detail()` call, or the length of an authored
   label; check those by hand.

**4. Never interpolate raw subprocess output into an entry.** The width audit
above reads *static* text: an interpolated value is `PLACEHOLDER` to it, so a
call site that embeds a captured `stderr` passes the build and then emits a
ten-line git blob inside a single collated item at runtime. Because mechanism 3
degrades to "render it whole", one such item is enough to turn the whole
display into a wall of text -- and with one item per affected entry, an
unreachable marketplace with four plugins printed it five times.

Classify the output where it is captured instead:
`marketplace_lifecycle.summarize_cli_error()` maps the common CLI/git failures
(SSH `publickey` denial, unresolvable host, repository not found, not listed in
the marketplace) to one short clause, and `_cli_failure()` returns it as
`LifecycleResult.message` with the raw text on `LifecycleResult.detail`. The
caller then routes the raw text to the log with `ctx.quiet()` and to the pass
record with `detail=`, and nothing multi-line reaches a message surface. An
unrecognised error falls back to a whole-clause head of its first line, so this
never reintroduces a cut-off marker.

For failure *labels*, `item_label()` applies the same principle to a candidate
list, friendliest-first:

```python
item_label(entry.get("label"), entry.get("description"), name)
```

`description` is taken when it is short enough to collate (`"CUDA Toolkit"`) and
skipped when it is prose (a 400-character explanation of a Parsec headless host
install), falling through to the `name` slug. Preferring a whole shorter
candidate over a trimmed longer one is a **readability** choice: `parsec-host`
tells the reader what the item is, where the first 37 characters of that
sentence spend the budget on its least distinguishing part.

The full text always reaches the reader through the per-item `message` /
`agent_msg` -- not collated, no width limit -- and through the log and the pass
record. **The collated line identifies the items; the per-item message explains
them; the record keeps everything.**

For manifest authors: an entry whose `description` is documentation should also
declare a short `label`. Nothing breaks without one -- the `name` fallback is
short by construction -- but the label is the friendlier name the user reads.

**5. Never put absolute paths or shell command strings in display text.** Keep
the complete entry in `bootstrap.log`. Add an authored `display=` label via
`_append_detail`; `numbered()` uses that label in place of the entry text. If
the detail is separate from a displayed summary, route the detail through
`quiet_entries`.

An authored label wins UNCONDITIONALLY, not only when the entry text overflows
`ITEM_MAX`. `display=` is the author stating what the user reads, so honouring
it on a width test alone made the display depend on whether the part being
omitted happened to be short -- a 35-character entry
(`project config: updated /tmp/x.yaml`) kept its path under a rule that forbids
exactly that. Width still governs an entry with NO authored label: over-length
text falls back to a whole clause derived at a separator, and is never cut
mid-word. `tests/bootstrap/test_display_no_paths.py` enforces both halves.

ONE EXCEPTION, and it is narrow: an entry whose whole purpose is to hand the
user a command to run may keep that command in the display text. `needs elevation
- run: <cmd>` and the fix-all invocation are the cases -- there the command IS
the payload, and hiding it in the log defeats the entry. The exemption lifts rule 5 only, not
rule 2: an entry over `ITEM_MAX` with no `display=` label is still shortened at
` - ` to `<subject>: needs elevation`, and the command then remains only in the
log, the pass record and the per-item message. The test for the
exception is whether the reader must retype the string; a path or command they
only need in order to DIAGNOSE goes to the log.

`tests/bootstrap/test_display_no_paths.py` has an AST guard that scans every
module in `bootstrap_lib`. It flags an `.append()` on a list whose name contains
`action`, and a `ctx.action` / `ctx.fail` call without `display=`, when an
f-string argument directly interpolates a path- or command-shaped name.
`ok_entries` and `quiet_entries` are out of scope by construction, since neither
reaches a collated line. Check by hand what the guard does not match:
`_append_detail()` and `append_rich()` calls without `display=`, messages built
before the call, names that do not look like a path or command, and literal
paths. Declare a deliberate exception at the site -- on the call's own lines, or
on the line directly above it:

```python
# rule5-exempt: the install command IS the payload -- the user retypes it
ctx.action(f"{name}: needs elevation - run: {manual_cmd}")
```

The reason is required. Rule 5 has a real exception, so an exemption nobody had
to justify is indistinguishable from an oversight -- and a marker travels with
the code, which a line-number allowlist does not.

The venv handler applies this rule to `uv sync --project <absolute path>` and
stale editable-install diagnostics. It logs those details as `quiet` and
displays `venv: created`, `venv: re-synced`, or `venv: FAILED`; a locked file
that blocks the sync displays `venv: FAILED - <file name> locked; stop the
process using this venv`. An
`env_check` fix logs its last output line but displays only
`env_check <name>: fixed`, because the last line is not a change description.
