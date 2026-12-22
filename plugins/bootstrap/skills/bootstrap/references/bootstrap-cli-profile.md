# The `profile` subcommands

```bash
bootstrap profile                    # show status, selection, chain, available
bootstrap profile --json             # same, plus `question`/`profile_listing`/`needs_typed_choice`/`capabilities`
bootstrap profile --project-dir P    # resolve against project P, not the cwd
bootstrap profile set <name|none>    # select a profile, or "none" for base only
bootstrap profile set <name> --user     # write to ~/.claude/bootstrap.local.json
bootstrap profile set <name> --project  # write to <project>/.claude/bootstrap.local.json
bootstrap profile clear              # remove the selection
bootstrap profile clear --user       # clear from the user-local file specifically
bootstrap profile clear --project    # clear from the project-local file specifically
bootstrap profile status [--json]    # same read and same JSON as bare `profile`
bootstrap profile choices --for NAME [--json]
                                     # the plugin questions NAME would ask; read-only
bootstrap profile apply --profile NAME [--answers JSON|FILE]
                                     # select NAME and record its answers, then run a pass
bootstrap profile clear --all        # profile -> "unset", answers removed; no pass
```

`status`, `choices`, `apply` and `clear --all` all accept `--project-dir P`.

`status`, `set` and `clear` resolve state through the same engine function
(`bootstrap_lib.engine._load_layered_manifests_ex`) a live bootstrap pass uses,
so the CLI and a full pass resolve the same four layers the same way. Two
passes read different layers: `bootstrap run --project-only` skips the user
layers, and an engine pass also merges the deprecated `user-bootstrap.json`,
which this command leaves out. `--json` (the same object on the bare form and on
`status`) adds four fields the human form does not need: `capabilities`
(below); `question` --
the AskUserQuestion payload for the current status, `null` when the project
declares no profiles at all; `profile_listing` -- every available profile as
plain text, one per line (`""` under `no_profiles`); and `needs_typed_choice`
-- `true` when more than three profiles are declared, `false` otherwise
(always `false` under `no_profiles`). A caller can go straight from
`bootstrap profile --json` to asking the user with no separate lookup: print
`profile_listing` first when `needs_typed_choice` is `true` (the question
then names no profile and offers a typed-choice option instead), then ask
with `question` either way.

**`bootstrap profile` / `profile status` (status).** Reports `status`, the current `selected`
name and its `source` file, the applied `chain`, every `available` profile
with its `description` and `extends`, any `warnings` or `errors`, and the
`write_target` a `set` with no `--user`/`--project` flag would use. The human
form renders `available` through the same `render_profile_listing` helper the
`--json` form's `profile_listing` field carries (indented two spaces for
terminal readability; the helper itself returns unindented lines), so the two
outputs cannot drift into two spellings of the same list. Exit 0 for every
resolved status, `invalid` and `unknown` included; exit 2 when the marketplace
is ambiguous, exit 1 when the installed bootstrap is too old to resolve
profiles.

**`bootstrap profile set <name|none>`.** Refuses immediately, before reading
or writing anything, when a bootstrap pass currently holds the engine lock
(exit 2) -- a running pass may be about to rewrite the very local file this
command would write to. Otherwise: a named profile must be declared (exit 1,
nothing written, if it is not -- `none` is always accepted, even when the
current `profiles` declaration is `invalid`); the selection is written
atomically to the resolved target (other keys are preserved, except that
recorded `plugin_choices` bound to another profile are dropped and `plugins` may
gain or lose `uninstall` entries, below); a project-local write is additionally excluded from Git; and the
command then launches the same pass `bootstrap run` launches, against that
project, to converge the new selection, and streams its output.
Without `--user`/`--project`, the target is the state's own `write_target`
(see manifest-reference.md). If no bootstrap plugin tree can be found to run
the converging pass, the selection is still written and reported, but the
command exits 1 and says to run `bootstrap run` manually.

When the selection being applied changes this project's effective profile (another
profile, or `none`), `set` also writes `uninstall: true` entries into
`<project>/.claude/bootstrap.local.json` for the plugins the previous profile
required or recommended that the selection being applied does not want installed (a
bare `install: "manual"` listing does not count), and drops the
entries for plugins the profile being switched to requires or recommends (rules:
manifest-reference.md, "Switching profiles retires plugins"). The entries share
the selection's atomic write when that file is the target; with `--user` (or a
user-level `write_target`) they go to the project file in their own write. The
converging pass then uninstalls them at local scope. Each change prints a line,
for example `uninstall entries written to <path>: mkt:a, mkt:b` or `uninstall
entries removed from <path>: mkt:c`.

**`bootstrap profile clear`.** Same lock refusal (exit 2) as `set`. Removes
the `profile` key and any recorded `plugin_choices` from the resolved target file (or does nothing, exit 0, if
the file does not declare one) and does **not** converge -- it prints that
bootstrap asks again on the next bootstrap pass, which a skipped cooldown may
defer to a later session. When a profile was selected for this project and the
removal changes that, it writes the same `uninstall: true` entries as `clear
--all` (project-local file, same write when that is the target) and prints
them; the next pass uninstalls them.

| Form | Exit code |
|---|---|
| `bootstrap profile` / `--json`, status resolved | 0 |
| `bootstrap profile set`, wrote and converged | 0 |
| `bootstrap profile set`, unknown name, or write/converge failure | 1 |
| `bootstrap profile set`/`clear`, a pass holds the lock | 2 |
| `bootstrap profile set`/`clear`, ambiguous marketplace | 2 |
| `bootstrap profile clear`, wrote (or nothing to remove) | 0 |

**`capabilities` in the status JSON.** The JSON adds
`capabilities`, the profile verbs this install provides, probed by import (no
registry, settings or network access, so a hook can run it every session
start). Members, in order: `choices_for` (`profile choices --for`), `apply`,
`clear_all` (`profile clear --all`), `unset` (the reserved `"unset"`
selection). A caller that needs a verb checks the list and stays silent on an
install that lacks it.

**`bootstrap profile choices --for NAME`.** Read-only: applies NAME to the
current layers in memory, reads the scope-aware installed inventory, and
reports the plugin questions a fresh selection would ask. Only `recommended`
plugins that are not installed and `not_recommended` plugins that are
installed are asked about. No lock, no write, no pass. `--json` prints:

```json
{"profile": "NAME", "chain": ["base", "NAME"], "warnings": [],
 "questions": [{"ref": "mkt:plugin", "tier": "not_recommended",
   "why_lines": [{"kind": "why_skip", "text": "..."},
                 {"kind": "why_install", "text": "..."}],
   "why_install": "...", "why_skip": "...",
   "scopes": ["user"], "needs_user_scope_confirm": true}]}
```

`why_lines` is in display order: `why_install` first for `recommended`,
`why_skip` first for `not_recommended`. `scopes` lists the scopes of existing
installs (empty for an uninstalled recommended plugin).
`needs_user_scope_confirm` is `true` when removal would touch a user-scope
install. Without `--json` it prints the same data as text.

**`bootstrap profile apply --profile NAME [--answers JSON|FILE]`.** Takes the
engine lock without blocking, re-reads and re-validates the candidate under it,
writes the selection and the answers in ONE atomic replace of
`<project>/.claude/bootstrap.local.json` (excluded from Git), releases the
lock, then runs the same pass `bootstrap run` runs, streaming its output. The
pass acts on the recorded answers: it installs wanted recommended plugins and
uninstalls unwanted not-recommended ones. The same write also adds the
`uninstall: true` entries a profile switch needs and drops the ones the profile being
switched to wants (see `set` above); the pass carries them out and the CLI prints
which entries it wrote or removed. `--answers` is a JSON object or the path of a
file holding one:

```json
{"mkt:plugin": {"want": false, "scope": "user"}}
```

`want` (boolean) is required. `scope: "user"` is allowed only with
`want: false` and is the caller's record that the user confirmed removing a
user-scope install; without it bootstrap never removes a user-scope install.
Each answer is stamped with a `decided` date. A ref omitted from `--answers`
stays unanswered and is asked again. Re-applying replaces earlier answers.

**`bootstrap profile clear --all`.** Under the same lock, sets the
project-local `profile` to the reserved `"unset"` and removes
`plugin_choices`. It always writes, even when no file or key existed, because
`"unset"` masks a `profile` left in `~/.claude/bootstrap.local.json`; it warns
when that user-level file still selects a profile. When a profile was selected,
the same write adds an `uninstall: true` entry for every plugin it required or
recommended that the base manifest does not want installed (same rule as `set`
above: a bare `install: "manual"` listing does not count), and the CLI prints
them. It does
**not** run a pass, so the next bootstrap pass carries the uninstalls out.
`apply` runs a pass; `clear --all` does not.

**Refusal output (exit 3).** `choices` and `apply` print one JSON object on
stdout (and the message on stderr): `{"refused": CODE, "message": TEXT,
"refs": [...]}`. Codes: `not_a_profile` (not a selectable name; `none` and
`unset` are not), `unknown_profile`, `unreadable_layer` (a layered bootstrap.json file cannot be read
or is not a JSON object), `invalid_declaration`,
`invalid_tier_data` (a malformed tiered entry), `unreadable_answers`,
`malformed_answers`, `unknown_answer_ref` (the ref is not a recommended or
not-recommended plugin of the profile), `malformed_answer`, and
`user_scope_confirmation_required` (`want: false` on a user-scope install
without `scope: "user"`; `refs` names them). A refusal writes nothing.

**Lock.** `apply` and `clear --all` take the engine lock non-blocking; when a
pass holds it they write nothing and exit 2. `choices` and `status` never
lock.

| Form | Exit code |
|---|---|
| `bootstrap profile status` / `choices`, ok (possibly no questions) | 0 |
| `bootstrap profile apply`, wrote and converged | 0 |
| `bootstrap profile clear --all`, wrote | 0 |
| `choices`/`apply`, write or pass failure, installed bootstrap too old, unreadable registry; `status` on a too-old bootstrap; a write failure in `clear` or `clear --all` | 1 |
| `apply`/`clear --all`, a pass holds the lock; any form, ambiguous marketplace | 2 |
| `choices`/`apply`, validation refusal (codes above) | 3 |
