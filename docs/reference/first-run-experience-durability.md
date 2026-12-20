# The first-run experience: disclosure and durability

How a plugin discloses defaulted values after a preset, and where the first-run
answer is stored, for the first-run pattern in
[first-run-experience.md](first-run-experience.md).

## Disclosure survives the presets

Choosing a preset does not exempt a plugin from disclosing what it accepted. The
rule is unchanged: whenever a run takes a value the user did not express, name
it in keyword form on one line, listing only the keys that fell to a default. A
preset makes the values PREDICTABLE; it does not make them invisible.

**The general pattern, worked out for a footprint-having plugin, is: act
silently when healthy, log the action when you change something, and
refuse-plus-explain when the user already has their own answer.** `claude-ui-kit`
is the model. Its status-line installer
(`plugins/claude-ui-kit/scripts/install_statusline.py`) handles four cases:

- No status line anywhere -> install it, and emit an always-visible `ctx.log`
  entry naming the action (`install_statusline.py:210-216`).
- A status line is already ours and identical -> `ctx.log_ok`, which is
  verbose-only. Silent when healthy (`:220-222`).
- A status line is ours but stale, or a legacy absolute path -> rewrite it and
  name the migration performed (`:224-242`).
- A status line belongs to someone else -> `ctx.add_failure("statusline_conflict",
  ...)` at `:260`, which does not touch it. The user-facing message says it
  will not overwrite the line without the user's say-so; the agent-facing
  message asks the user once (AskUserQuestion) whether to keep it or switch,
  writes a declined record on keep so the conflict is not raised again
  (`:250-257`), leaves the file unmodified in that case, and still honors a
  later explicit request to replace it.

Two earlier guards skip silently: a user-customized marker (`:124-126`) and a
non-canonical data root (`:128-139`).

The fourth case is not disclosure at all -- it is declining to act, which is
the stronger move whenever the user's existing state already encodes a
decision. A plugin that would silently overwrite that state is not disclosing
a default; it is discarding a choice the user already made, and no keyword-form
notice afterward repairs that.

## The answer is durable, and bootstrap owns it

**Whatever the user answers has to survive** -- the session, the machine, and
the plugin version. A posture captured in session state is not captured; it is
re-asked, which is the failure the pattern exists to remove.

**The home is `bootstrap`.** Every plugin in this marketplace declares a
`bootstrap.json` and depends on bootstrap, so
bootstrap is the single layer every other plugin can rely on being present. It
already owns exactly this job: it runs at SessionStart, provisions per-user
config, and propagates it across the fleet. Storing the posture anywhere else
would build a second configuration mechanism beside the one that already
converges every machine.

Consequences that follow, rather than needing separate decisions:

- **Durability and propagation are inherited**, not re-solved. The posture is
  bootstrap-managed config and moves like the rest of it.
- **One posture, asked once**, rather than once per plugin. A per-plugin
  question is more precise and asks N times; the whole value of the pattern is
  that the user answers early and then stops being asked.
- **A plugin reads the posture; it does not own it.** A plugin may still expose
  its own finer settings, but it resolves the coarse posture from bootstrap and
  never re-onboards the user for its own copy.
- **A plugin without a `bootstrap.json` cannot assume the posture exists.** It
  reads it if present and falls back to conservative defaults with disclosure.

**The onboarding record must live in a file separate from `~/.claude/bootstrap.json`
itself.** That manifest layer already exists on established developer
machines -- it is the ordinary place a user hand-declares a project or
personal dependency, described in the fleet's own configuration docs -- so
gating the picker on that file's existence would guarantee the picker never
fires for exactly the users who have used bootstrap the longest. The
onboarding answer belongs in its own record (for example,
`~/.claude/plugins/data/plugins-kit/bootstrap/experience.json`), because it
answers a different question than `bootstrap.json` does: the manifest declares
dependencies and is meant to be hand-edited; the onboarding record stores a
one-time answer and must never be silently re-expanded by a later bootstrap
run, or a hand edit to it would be reverted the same way a re-expanded preset
would be (see the interview and preset rules above).

**An absent onboarding record means UNANSWERED, not an implicit default
preset.** Collapsing the two loses the ability to ever ask: if "no record"
were treated as "chose the default preset," there would be no remaining signal
to distinguish a user who was never offered the question from one who
answered it. The gate stays two-valued only if absence and an explicit answer
are kept distinct -- present means never ask again, absent means ask.
