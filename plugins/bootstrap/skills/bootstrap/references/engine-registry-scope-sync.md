# Bootstrap Registry Scope Sync

### Registry scope sync: the missing user-scope record (0.66.2)

`marketplace_lifecycle.ensure_registry_scope(plugin_ref, desired_scope)` runs
from `_phase_plugins` for each manifest `plugins[]` entry that is already
installed and enabled, with `desired_scope` taken from the manifest. It is
skipped for `install: manual` entries and for `scope: local`. It performs two remediations.

Rule 1 (the chimera: `scope: user` with a `projectPath`) and rule 2 (the
orphan: `scope: project` without one) are the registry self-repair rules.
Must read when a registry holds either shape: [engine-registry-repair.md](engine-registry-repair.md).

**1. Rewrite a stale scope** on a record that carries no `projectPath` (the
original behavior). Two guards, one per malformed shape:

- Records carrying `projectPath` are skipped -- stamping a scope onto one
  manufactures the **chimera** of rule 1.
- The rewrite never targets scope `"project"` -- every record reaching it is
  pathless, so that flip manufactures the **orphan** of rule 2. Composed with
  rule 2 the damage is delayed rather than avoided: flip (write 1), delete on
  the next pass (write 2), and a legitimate user-scope install record is gone.
  Add remediation 2 declaring the same ref at user scope elsewhere and the pair
  oscillates -- a registry write and a full bootstrap pass every session, with
  an orphan transiently at index 0.

  The live shape this protects: `engineer@private-plugins` and
  `prototyping@private-plugins` are declared `scope: "project"` in one project's
  `bootstrap.json` while enabled at **user** scope in `~/.claude/settings.json`.
  If Claude Code writes the missing
  user-scope record itself, an unguarded rewrite would convert it straight back
  into the orphan that upstream fix removes -- the workaround fighting the real
  fix, indefinitely.

**2. Add a missing pathless user-scope record.** When a plugin is enabled at
**both** user scope (`~/.claude/settings.json` `enabledPlugins`) and project
scope (a repo's tracked `.claude/settings.json`), Claude Code writes **only** a
project-scoped install record. The user-level enablement then has no record
satisfying it, so the plugin is enabled-but-uninstalled in every project except
the bound one, surfacing as a misleading `Plugin "X" not cached at <path>`
against a path that exists (reported upstream as claude-code#81706; related
#79892).

Remediation 1 cannot reach this shape by construction -- it can only rewrite
the scope of a record that already exists, and the sole record here carries
`projectPath` (which it must not touch). So the rule **adds a sibling**:

> `desired_scope == "user"`, and no record for the ref is both pathless and at
> user scope -> derive `{scope: "user", installPath, version, gitCommitSha}`
> from `pick_registry_record` and insert it at index 0

Narrowness, in the same spirit as the repair rules:

- **User scope only.** A pathless `scope: "project"` record is precisely the
  malformed orphan that rule 2 deletes; adding one would manufacture the
  shape we reported upstream. Guarded explicitly.
- **Only when the plugin is genuinely installed.** The new record is derived
  from the ref's authoritative existing record, and its `installPath` must
  exist on disk. No install evidence -> no record, and the reason is reported.
- **Nothing existing is mutated or removed.** The project-scoped record stays
  byte-identical; this adds a sibling, it does not replace.
- **Insert first.** Claude Code resolves `entries[0]`, and it is not
  established whether that pick is scope-aware when a project record precedes
  a user record. A pathless user-scope install is valid in *every* project,
  including the bound one, so leading with it is correct under either
  semantics.
- **Idempotent; a no-op writes nothing.** A second pass finds the pathless user
  record and returns without writing -- the registry's mtime arms the
  SessionStart cooldown bypass, so an unconditional rewrite would re-arm a full
  pass every session.

The function returns a `ScopeSyncResult(passed, ref, added, refused, message)`.
The call site emits an `action_entry` when `added` (a remediation), when
`refused` (the add was warranted but declined for lack of install evidence),
and when `passed` is false (the registry could not be read) -- three outcomes
that must all be visible rather than verbose-only. A machine still carrying the
defect that bootstrap decided not to repair, logging nothing, is
indistinguishable from a healthy one; this is the same reasoning that gave rule
2 its `find_unrepairable` reporting.

**Watch items** (known limitations, not remediated -- revisit if observed):

- After an add, `_recorded_scope` resolves through `pick_registry_record`,
  which prefers pathless records, so every later `update_plugin` targets
  `--scope user` and the surviving project record is never updated again. Its
  `version` then diverges. Bootstrap's own
  ref is exposed to this too, on any version bump that follows an add. If that
  divergence is observed there, the remediation moves to `bootstrap-stuck-fix`.
- `_derive_user_record` copies `version` from the source record, which may
  itself be a chimera carrying a stale version (never an orphan: remediation 1
  has already rewritten any pathless record to user scope) -- converting a
  visibly-malformed state into an invisibly-stale one that no repair rule
  revisits.
- The synthesized record omits `installedAt` / `lastUpdated` / `source`, which
  every Claude-Code-authored record carries. No evidence they are required;
  nobody has checked.

**Why this ships in bootstrap, not `bootstrap-stuck-fix`.** A machine in this
state still loads bootstrap inside the bound project -- that is where the one
valid record points -- so bootstrap can be delivered, updated, and run there,
and the repair it writes is global. The escape-hatch test therefore answers
"no": the change does not have to be installed by the thing it repairs. The
inversion to watch for is a ref whose *only* record is project-scoped **and**
whose bound project the user never opens again; that machine cannot run
bootstrap anywhere, and remediation would have to move to `bootstrap-stuck-fix`.
