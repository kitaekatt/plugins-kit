# Bootstrap Registry Repair

### Step 3b2: Registry self-repair (`registry_repair.py`, 0.62.0)

Two malformed record shapes are repaired, each by its own rule, both applied in
the same pass. They matter for the same reason: Claude Code's loader picks
`entries[0]`, so a malformed record at index 0 decides what loads.

#### Rule 1: the chimera record (0.62.0)

Claude Code's registry can hold a malformed *chimera* record: a `scope: "user"`
record that also carries a `projectPath`, written by the trust/adoption flow
when a plugin is enabled in a tracked **project** `.claude/settings.json` while
the plugin wants user scope. A later `claude plugin install --scope user`
does not match it and **appends**, leaving two records under one ref. Claude
Code's own loader picks `entries[0]`, so the stale record decides which cache
dir the plugin loads from -- for bootstrap that means the old engine runs
forever while its log claims it updated (reported upstream as
claude-code#79892).

The engine repairs this once per pass, immediately after the venv activation
and **before any plugins phase** (the layered manifest in Step 3c and the
per-plugin manifests in Step 4 both run `_phase_plugins`), so version checks
and updates read a clean registry. The rule applies to **every ref**, not just
bootstrap -- the `entries[0]` pick breaks any plugin the same way:

> \>1 records, at least one `scope: user` **without** `projectPath`, and one or
> more `scope: user` **with** `projectPath` -> drop the `projectPath`-bearing
> record(s)

Deliberately narrow: well-formed `scope: "project"` records are never touched
(a genuine per-project install is legitimate), `version` / `installPath` are
never rewritten (it removes a duplicate, it does not force a version), and a
ref is skipped entirely unless a healthy user record survives -- better a
wedged machine than a deregistered plugin. Unreadable or unparseable registries
are a silent no-op; this runs on every session start and must never break one.

#### Rule 2: the orphan project record (0.65.0)

A record can carry `scope: "project"` with **no** `projectPath`. That shape is
malformed by definition -- a project-scope install is defined by the project it
belongs to, so a project record without a project names no install:

> one or more `scope: project` records **without** a `projectPath`, and at
> least one record that is not itself such a record -> drop the
> `projectPath`-less project record(s)

Observed live 2026-07-27: `engineer@private-plugins` held 4 records with 2
orphans (one at index 0) and `prototyping@private-plugins` held 3 with 1 orphan
at index 0. Both appeared under "Needs attention" in `/plugin` with a "not
cached" error, while every ref holding a single clean record was healthy. Treat
that as a strong correlation, **not** a proven cause: the orphans' installPaths
existed on disk and named the same version as their well-formed siblings.

That last detail is the consequential difference from rule 1. A chimera pins an
**old** version, so its symptom is stale code running silently. These orphans
agreed with their siblings on both `version` and `installPath`, so nothing
stale could load -- the damage is confined to whatever Claude Code does when it
cannot resolve a project record to a project.

Rule 2 keeps rule 1's narrowness: it never rewrites `version` or `installPath`,
and its healthy-survivor guard refuses to act when *every* record for a ref is
an orphan (dropping them would deregister the plugin). Such refs are reported
by `find_unrepairable` and logged as an `action_entry`, so the skip is visible
rather than silent.

**Duplicates are deliberately left in place.** Deduping identical
`(scope, projectPath, version, installPath)` tuples was considered and
declined: equality on those four fields does not imply equality of the whole
record, so a dedupe would silently pick a winner among records that may differ
in unmodelled fields -- the version-choosing behavior both rules refuse. It is
also unnecessary for the observed defect, whose duplicates are all orphans rule
2 already removes.

**Why this ships in bootstrap, not `bootstrap-stuck-fix`.** The escape-hatch
test asks whether the change would have to be installed by the thing it
repairs. Here it would not: the affected refs are `engineer` / `prototyping`,
bootstrap's own record is well-formed, so bootstrap installs and runs normally
and can carry the fix. If this shape ever lands on the **bootstrap** ref, that
inverts -- a ref Claude Code will not load is a ref whose SessionStart hook
never fires -- and the remediation would have to move to `bootstrap-stuck-fix`.
It is not pre-emptively mirrored there; the trigger to revisit is a bootstrap
ref found carrying an orphan record.

#### Shared write discipline

Write discipline mirrors `ensure_registry_scope`: back up to
`installed_plugins.json.registry-repair.bak` (best-effort), write atomically,
and **only when records are actually dropped** -- the registry's mtime arms the
SessionStart cooldown's registry-change bypass, so a no-op rewrite every pass
would re-arm a full bootstrap pass every session. Dropping records emits an
`action_entry` naming the refs and versions; a clean registry emits a
verbose-only `ok_entry`.

Takes effect on the **next** session: Claude Code reads the registry and loads
plugins at startup, before SessionStart hooks fire.

For rule 1, this is the root-cause fix, for machines that are **not yet**
wedged. It does not remediate machines already stuck on an older bootstrap --
they cannot adopt 0.62.0 by the very mechanism that is broken there. Those
still need the
separate `bootstrap-stuck-fix` plugin (`scripts/repair_registry.py`), which has
no prior version to be wedged on. See the delivery-path rule in the repo
CLAUDE.md.

### Plugin updates target the recorded scope

`marketplace_lifecycle.update_plugin` runs `claude plugin update <ref> --scope
<scope>` with the scope the registry says the plugin is **installed at**, not
the scope the manifest wants. Update where it lives, not where the manifest
wishes it lived: the CLI resolves by scope and refuses outright ("Plugin X is
not installed at scope user") on a mismatch, which wedged updates forever for
genuinely project-scoped installs. The authoritative record comes from
`plugin_resolve.pick_registry_record` (which prefers the non-`projectPath`
shape); the caller's `scope` argument is only the fallback for a registry with
no usable record (the registry-v2 empty `plugins` map). Scope *correction* is a
separate concern, handled by `ensure_registry_scope` and the scope-remediation
path in `_phase_plugins`.

The resolved scope drives **both** the `--scope` argument and the
`_run_claude_scoped(args, scope, project_dir)` call, so the settings file made
writable ahead of the CLI's rewrite (`settings_path_for_scope`) is the same one
the CLI actually writes. Plugin installation and removal keep using the
caller's scope: those genuinely choose where a plugin should live, whereas an
update only follows where it already lives.

Same split as above: this prevents the stall, it does not clear one. A machine
already stalled needs `bootstrap-stuck-fix`'s
`scripts/repair_update_scope.py`, which runs the scoped update from outside the
broken path.
