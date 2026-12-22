# Bootstrap agent_skills_link Step

### Step 3d3: `agent_skills_link` -- Codex skill discovery link

Runs once per pass, right after the layered `project_venv`/`project_npm`
steps and unconditionally (even when the merged layered manifest is empty,
since the field defaults to enabled). Implementation:
`bootstrap_lib/agent_skills_check.py` (the side-effect-free check and the
fixer) plus `bootstrap_lib/engine.py::_run_agent_skills_link_check` (owns
every user-facing message and routes outcomes through
`_ManifestContext.ok/action/fail`).

**Deliberately outside `_MANIFEST_PHASES`.** That table's dispatch is
truthy-gated (`any(manifest.get(k) for k in keys)` at `_process_manifest`),
so a boolean opt-out whose meaningful, actionable value is `false` cannot be
an ordinary phase entry -- a merged `{"agent_skills_link": false}` is exactly
the shape that dispatch would silently skip. `_run_agent_skills_link_check`
is called directly instead, with the effective value already resolved from
`layered_manifest.get("agent_skills_link")`.

**Quick-exit invariant.** The very first operation, before config lookup,
Codex detection, source inspection, or any VCS command, is `os.lstat(project
/ ".agents" / "skills")`. Any object at that path -- directory, file, symlink,
dangling symlink, junction -- short-circuits to one `ok` entry and nothing else
runs. This is the escape hatch: once `.agents/skills` exists by any means,
later passes pay one `lstat` and stop. There is no repair path; the user
deletes `.agents/skills` to make bootstrap rebuild it.

**The sentinel is the child, never the parent.** `.agents/` is shared -- Codex
also keeps repo-level plugin config at `.agents/plugins/marketplace.json`,
which is why the generated ignore rule anchors the skills child (see
`_GENERATED_RULE`). Keying the quick exit on the parent contradicted that: a
project that adopted `.agents/plugins/` was skipped forever, and the only
documented recovery -- delete `.agents` -- meant deleting that config. So an
existing `.agents` is ADOPTED (created only when absent) and the fixer's
bounded cleanup removes it only when THIS attempt created it. A non-directory
at `.agents` surfaces as ENOTDIR from that same `lstat`, reported as
`lstat_error` with the OS message.

**Check -> fix -> authoritative re-check.** `check_project_agent_skills_link`
is side-effect-free and returns a `SkillsLinkCheck` naming exactly one of:
quick-exit (`existing`), a root-scoping skip (`not_worktree`/`not_toplevel`
-- see the `agent_skills_link` manifest-reference section for why v1 links
only at the git repository root), an option/Codex/source skip, a
failure (`lstat_error`, `not_directory`, `root_check_error`,
`invalid_option`, `source_read_error`), or `fixable`. Only on `fixable` does the engine call
`create_agent_skills_link`, which `mkdir`s `.agents` when absent, applies Git/P4
exclusions, creates the link (real symlink, falling back to an NTFS
junction on Windows only for the privilege signal, WinError 1314 -- see
`agent_skills_check._create_link`), and verifies the link itself.
When the fixer reports a failure, the engine reports that failure with the
fixer's own reason and runs no re-check; when the fixer reports
`race_existing` (another process created the link first), the engine reports
the quick-exit `ok`. Only when the fixer reports `created` does the engine
re-run `check_project_agent_skills_link` -- its first operation is the same
`lstat`, so the re-check is cheap, not a second full pass. A resulting
`existing` status is reported as `action`; any other status is a `failed;
.agents/skills is absent after creation` or `cannot verify` failure, even
though the fixer reported success.

**Failure type**: every failure branch uses `type="agent_skills_link"`,
`persist_across_sessions=True`, `ask_reason="action"` -- the failure clears
the project cooldown (`engine.py:_run_agent_skills_link_check`'s callers,
same as every other failure) so a persistent misconfiguration re-runs the
check every SessionStart rather than silently going stale. It is
deliberately NOT in `_AUTO_FIXABLE_TYPES`: the normal pass has already
attempted every safe automatic repair by the time a failure reaches the
user, so fix-all re-running it would just reproduce the same failure.

**Bounded cleanup.** A failed VCS-exclusion or link-creation attempt removes
only what that attempt itself created -- a fresh empty `.agents`, and any
partial link/junction under it. A successful VCS exclusion that precedes a
later link-creation failure is left in place (harmless, and it makes the
next attempt cheaper); a `cleanup failed` outcome tells the user to delete
`.agents` before retrying rather than attempting further automatic repair.

**Cold-clone lifecycle.** This converges on any pass that covers the project: a
Claude Code SessionStart, the user-level Codex SessionStart hook
(`bootstrap codex-hook`), `bootstrap run`, or `bootstrap run --project-only`. A
fresh clone opened only in Codex gets no link until that user-level hook is
installed, which a clean non-console pass does once it detects Codex.
Should read when you need the install conditions of that hook (Step 4e): [engine-project-steps.md](engine-project-steps.md).
