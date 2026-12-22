---
_schema_version: 1
name: bootstrap
author: christina
skill-type: reference-skill
description: Use when interpreting SessionStart bootstrap messages or configuring user/project dependency manifests. Do NOT use for non-bootstrap debugging.
---

# Bootstrap

Reference for the bootstrap engine's behavior, message types, configuration files, and remediable conditions. The contract data below is the load-bearing surface; deeper detail lives in the references list.

```yaml
reference_skill:
  _schema_version: "1"
  identity: Reference for the bootstrap engine's behavior, message types, configuration files, and remediable conditions.
  scope:
    covers:
      - SessionStart bootstrap message interpretation
      - bootstrap.json schema and merge semantics
      - env.json personalization schema, machine registry, and the env gate
      - remediable condition categories
      - configuration-file layering
      - profiles: named manifest bundles, their selection, and the selection prompt
      - the auto-remediate / fix-all flow
    excludes:
      - non-bootstrap plugin debugging
      - plugin authoring beyond bootstrap config
  facts:
    - id: message_outcomes
      summary: Bootstrap produces four message outcomes on session start.
      keywords: [silent pass, silent install, silent skip, fix-all, healthy state, no output, message types, outcomes, session start outcomes]
      detail: |
        | Outcome        | What happened                                | User sees                       |
        |----------------|----------------------------------------------|---------------------------------|
        | silent pass    | All checks passed or cache hit               | Nothing                         |
        | silent install | Tool missing, installed, re-check passed     | Nothing (logged internally)    |
        | silent skip    | First session on fresh machine               | Nothing (engine runs next)      |
        | fix-all        | User action required                         | Remediation message + prompt    |
      gotchas:
        - A session started with BOOTSTRAP_NO_PASS=1 runs no pass, harvest, rescue or display relay; its SessionStart writes only the interpreter names and the recorded plugin-root variables. Set it on a helper Claude or Codex session that a tool launches in a throwaway directory (git-kit and p4-kit review lanes and awesome-kit dispatch do this). An explicit `bootstrap run` ignores it.
        - Healthy bootstrap is invisible -- no output means everything checked clean, not that bootstrap is broken. Verify by checking each plugin's log at ~/.claude/plugins/data/<marketplace>/<plugin>/bootstrap.log. If the log doesn't exist, bootstrap never reached that plugin.
    - id: update_lifecycle
      summary: A published bootstrap update converges in ONE session via the harvest; provisioning is done when engine_ran_version == the installed version, and a restart is needed only to load new plugin CODE. Both session-bootstrap.sh skip gates bypass on a registry change, so `claude --resume` re-runs after an update. A SessionStart that never fired at all (fresh machine mid-sync) is caught by the UserPromptSubmit rescue.
      keywords: [update, harvest, single-session, engine_ran_version, installed_plugins.json, claude --resume, restart needed, cooldown status, session-id guard, two skip gates, anomaly, provisioning done, advise user, rescue, sessionstart missed, fresh machine, notice, mid-session install, plugin install no restart, venv not provisioned, reload-plugins, plugins_state_hash, registry relaunch]
      detail: |
        How to read an update and advise the user:
        - installed version = installed_plugins.json plugins["bootstrap@<mkt>"].version (what loads next
          session). Registry v2 can leave that file EMPTY for marketplace installs; for a ref it does not
          record, the installed version is the highest version dir under
          ~/.claude/plugins/cache/<mkt>/bootstrap/ (engine discovery and the harvest both fall back to
          that cache scan since 0.47.0).
        - engine_ran_version (stamp in the bootstrap data dir) = the version that last COMPLETED a pass.
        - Convergence: on the next session start the new version is fetched; the SessionStart hook ran the
          OLD engine, then the harvest (UserPromptSubmit) launches the NEW engine in-session when
          installed > engine_ran_version. Provisioning is DONE once engine_ran_version == installed.
        - Restart: needed ONLY to load new plugin CODE (hooks/skills); NOT for provisioning. The "it will
          load next time you restart" notice is from the OLD engine pre-harvest and is moot once
          engine_ran_version caught up. Reload/restart advisories are informational NOTICES (no relay
          directive; the user decides when to restart) -- never present them as urgent actions.
        - claude --resume works: both skip gates (Layer-1 session-id guard, Layer-2 cooldown) bypass when a
          registry file is newer than their stamp; bootstrap-reset-cooldown clears both.
        - Every Bash command refused with "the set-up that it runs before each command takes up nearly all
          that the shell on Windows accepts": Claude Code joins every setup-hook-N.sh and
          sessionstart-hook-N.sh in ~/.claude/session-env/<session id>/ into each command's set-up and
          refuses once it passes about 7.7 KB (each double quote and backslash counted twice). A hook that
          appends on every SessionStart (each startup, resume, compact, clear) grows its file until this
          happens; bootstrap's own block is rewritten each pass and stays bounded. Since 0.179.0 the
          UserPromptSubmit hook compacts this session's files in the background (last assignment of each
          name kept, only in files made purely of plain assignments; bootstrap_lib/session_env_compact.py),
          so a file holds at most one appended block more than its compact form. Recovery for a session
          already stuck: trimming the files alone does NOT help, because Claude Code caches the joined
          set-up per session and rebuilds it only after a SessionStart hook run, a CwdChanged or FileChanged
          hook, or a working-directory change. Trim (or let the next prompt compact), then type /compact or
          exit and `claude --resume <session id>`. Measured on Claude Code 2.1.335, 2026-12-03.
        - SessionStart never fired at all (fresh machine: Claude Code was still syncing the marketplace when
          SessionStart fired, so the hook wasn't registered): the UserPromptSubmit rescue detects that no
          sessions/<session_id> entry-time marker exists for the prompt's session and launches
          session-bootstrap.sh itself -- detached, one launch per session (atomic lock), gates intact.
        - A plugin installed/uninstalled MID-SESSION (`/plugin` + /reload-plugins) is provisioned WITHOUT a
          restart: the UserPromptSubmit mid-session install relaunch compares a content hash of the registry
          plugins map + settings.json enabledPlugins (plugins_state_hash, absorbed by the engine at pass
          completion) and relaunches session-bootstrap.sh once per change. Commands of the just-installed
          plugin work a prompt or two later; a command fired instantly after install may race the detached
          pass -- retry, don't restart.
        Full operational guide (state files, healthy flow, anomaly checklist): references/plugin-reload-lifecycle.md.
      gotchas:
        - ANOMALY -- engine_ran_version staying BEHIND installed after a restart + a couple prompts means the
          new engine isn't running; surface it for investigation (check bootstrap.log for a bootstrap@<new>
          run header and a "harvest" line). Do NOT report success; a silent harvest no-op is how a real bug presented.
        - A bootstrap-mechanism fix cannot adopt itself via that mechanism (the first working-harvest version
          can't harvest itself); that one transition needs bootstrap-reset-cooldown + an extra restart.
        - Where the broken mechanism is DELIVERY itself (update, harvest, registry record selection, install
          scope), no bootstrap release can reach an affected machine -- the fix arrives only via the path that
          is broken there, so publishing it converges nobody and strands every later bootstrap fix behind the
          same wedge. Ask "would this fix have to be installed by the thing it repairs?"; if yes it belongs in
          the separate dependency-free bootstrap-stuck-fix plugin (no prior version to be wedged on, runs
          current code on its first session). Still fix the root cause in bootstrap for machines not yet stuck
          -- just do not mistake that for remediating the ones that are.
    - id: manual_convergence
      summary: >-
        After a plugin download or version change, run bootstrap MANUALLY to converge
        provisioning -- a restart is an optimization taken when convenient, never the
        remediation.
      keywords: [do I need to restart, restart required, restart not required, converge by hand, manual bootstrap run, bootstrap-reset-cooldown, bootstrap reset, session-bootstrap.sh, run bootstrap manually, after plugin update, after plugin install, no restart needed, restart vs manual run, three layers, code loading vs provisioning]
      detail: |
        Three separable layers, only the last of which a restart actually serves (see
        update_lifecycle for the state-file mechanics behind each):
        1. Download/activation (new plugin files onto disk) -- `claude plugin
           marketplace update <mkt>` + `claude plugin update`. No restart.
        2. Provisioning (bootstrap applying the manifest -- ini writes, venvs, PATH,
           config merges) -- `bootstrap run` does 1 and 2 in one pass: it runs
           the SessionStart hook's own engine pass (marketplace refresh, plugin
           updates, every plugin manifest, the user/project layers) now,
           exempt from both skip gates (see bootstrap_cli_lever).
           bootstrap reset clears the throttle for a genuine SessionStart.
        3. Code loading (new hooks/skills REGISTERING in the current session) -- the
           only residue a manual run cannot converge; this is what /reload-plugins or a
           restart is for.
        Converging layers 1-2 by hand means the next restart -- whenever it happens
        naturally, for unrelated reasons -- starts from an already-converged machine:
        a clean session, not a remediation session. Restarts stop being a step in a
        procedure.
        Corollary: where the needed thing IS in layer 3, specialized duplicate code is
        acceptable -- a skill may invoke the underlying script BY PATH rather than
        waiting for its own registration. Slightly redundant, and it turns a required
        restart into a no-op.
      gotchas:
        - Distinguish "restart to load new code" (layer 3, legitimate) from "restart so
          the default workflow will remediate something" (layers 1-2, wrong -- run
          bootstrap manually instead).
        - Advising a restart as the fix for an unconverged manifest is the anti-pattern
          this fact exists to block; the advisory is only ever a notice about layer 3,
          never a remediation step for layers 1-2.
    - id: bootstrap_cli_lever
      summary: >-
        bootstrap run runs the SessionStart hook's own engine pass now, for the
        working directory: marketplace refresh, plugin updates, every installed
        plugin's manifest and the four user/project layers. The cooldown does
        not throttle it, so it is the force path. Bare bootstrap reports and
        follows running lifecycle passes; --json is non-blocking. bootstrap
        reset clears the next-session throttle through bootstrap-reset-cooldown.
        bootstrap run --project-only applies only the working directory's
        project layers and project venv, for preparing a fresh checkout.
      keywords: [bootstrap CLI, bootstrap run, force a pass, apply published update, marketplace refresh, plugin update, user manifests, project manifests, working directory, manifest scope, bootstrap reset, running pass, BOOTSTRAP_MARKETPLACE, BOOTSTRAP_PLUGIN_ROOT, project-only, --project-only, prepare a worktree, fresh checkout, run kind project, project run, project-only run, custom project script, machine setting for every developer]
      detail: |
        Execution: scripts/bootstrap.sh -> scripts/bootstrap_cli.py ->
        engine/bootstrap_engine.py --console --project-key _global_
        --exit-status, the entry the SessionStart and Codex hooks run. Every
        declared marketplace is refreshed before any plugin version check
        (engine Step 3c-mkt), so a version published since the last pass is
        installed in this same pass.

        Project layers come from the exact working directory, with no parent
        or Git-root search; the CLI prints the four candidate layer paths:
        1. ~/.claude/bootstrap.json
        2. ~/.claude/bootstrap.local.json
        3. <working-directory>/.claude/bootstrap.json
        4. <working-directory>/.claude/bootstrap.local.json

        Differences from a hook pass, each required by the terminal: console
        output (no bootstrap.log, engine version stamps, pending display file,
        or fix-all queue); no cooldown consumed or reset; no per-project
        interpreter record (_global_ key); no user Codex hook installed;
        stdin closed; exit 1 when the pass reports failures.

        run waits while another pass holds the shared lock (and again if its
        engine loses that race and exits 2), then runs its own pass; it never
        attaches to a pass with a potentially different scope. It exits 2 if
        the other pass is still running after 30 minutes. Success is 0.
        Bare status still follows a running pass; --json never blocks.
        bootstrap profile set converges through the same pass.

        bootstrap run --project-only passes --run-kind project: it reads only
        <working-directory>/.claude/bootstrap.json and bootstrap.local.json
        and runs their phases (minus marketplaces and plugins), the project
        venv, project_npm, agent_skills_link, project links and the project
        venv's shared-lib links. It skips self-setup, registry repair,
        marketplace refresh, plugin tiers/installs/updates, every plugin
        manifest, env.json, self-registration and the Codex hook. It takes the
        same lock and writes no stamp; a stand-down rolls back no cooldown.

        BOOTSTRAP_PLUGIN_ROOT selects the engine tree; otherwise the highest
        cached bootstrap version is preferred, then the marketplace clone.
        Multiple bootstrap data marketplaces require BOOTSTRAP_MARKETPLACE.
        The CLI needs an existing Python; Claude's normal lifecycle provisions it.

        Full command reference: references/bootstrap-cli.md.
      gotchas:
        - Run from the repository root to include its project manifests; running
          from src/ checks src/.claude instead.
        - Bare bootstrap follows another pass, while bootstrap run waits for it
          to finish and then runs its own pass.
        - bootstrap run is a live pass, not a read-only probe. It installs,
          updates and rewrites registry state like a hook pass, so snapshot a
          broken machine's state before running it there.
        - --project-only does not apply the user layers, so a project value
          that names a variable only a user layer's env_vars declares (for
          example a links target under $DEVROOT) resolves only when the
          caller's environment already carries it; otherwise that entry fails.
          A profile selected in ~/.claude/bootstrap.local.json is not seen.
        - "A project run is how a project gives every developer a machine
          setting (for example another agent's config file): declare a
          project bootstrap.json tools entry whose check and install run a
          repository script, then run bootstrap run --project-only from the
          repository root. Both commands run with the project directory as
          the working directory. A layered `script` section does not work
          for this: its path resolves against bootstrap's own root
          (references/manifest-reference.md, Script Section)."
    - id: cooldown_reset_request
      summary: >-
        A request about the cooldown ITSELF asks only for the skip stamps to be deleted -- it
        runs nothing. Report the script's verdict and stop; a pass is a separate, WRITING
        action that needs its own ask.
      keywords: [reset the cooldown, clear the cooldown, bootstrap-reset-cooldown, no cooldown to reset, did it detect the issue, force a pass, run bootstrap now, reset then run, cooldown request protocol, no-op reset, unasked pass, side effects of a pass, reset did nothing]
      detail: |
        The script deletes the Layer-1 session-id marker and the Layer-2 per-project cooldown
        stamp (see update_lifecycle for both gates). It does NO git, NO network and NO
        convergence -- it only removes the gate that would make the NEXT pass skip. Nothing
        observable happens until a pass actually runs.

        Protocol, keyed to what the user said:
        - "reset / clear the cooldown" -> run the script, report its verdict VERBATIM
          ("cleared ..." or "no cooldown to reset for <project>"), and STOP.
        - "reset it and run it" / "converge now" / "force a pass" -> run both, in that order.
        - "why didn't bootstrap do X" / "see if it detects Y" -> the reset alone cannot answer
          this; a pass has to run. SAY so and get agreement, rather than inferring the pass
          from the intent clause and running it unasked.

        Never run a pass merely to make the reset produce output. A pass is not read-only: it
        syncs venvs, writes the persistent PATH, merges config, and OVERWRITES plugin-managed
        files in the user's home -- a plugin's policy fragment is rewritten every pass, silently
        reverting local edits to it. It takes minutes, and it holds an engine lock, so
        concurrent passes stand down: an unasked pass can block the fix the user actually
        wanted.
      gotchas:
        - '"no cooldown to reset" is the ANSWER, not a failure to work around. It means nothing
          was gating a pass. Re-running the script, adding --project, or launching a pass to
          produce output are the same mistake wearing three hats.'
        - Scope this gate to a request about the COOLDOWN ITSELF. When the user has already
          asked to converge -- after an install, an update, or a manifest edit --
          manual_convergence's reset-then-run recipe IS the "converge now" branch and is the
          whole answer; do not re-ask for the pass they just requested. The two facts only
          conflict if this one is read as gating every pass rather than the unasked one.
        - The reset is trivially reversible; the pass it can tempt you into is not. Weigh them
          separately whenever the user asked for the reset ALONE.
    - id: remediation_phases
      summary: The engine remediates silently first; only escalates to fix-all when user action is required.
      keywords: [auto-remediation, fix-all, two-phase, silent install, remediation flow, autodetect, default values]
      detail: |
        Phase 1 (silent): tool installs (run install command, re-check); config autodetect (plugin manifest's "autodetect" script discovers and fills required fields, e.g. scanning CWD for a .uproject); default values from manifest "default" fields.
        Phase 2 (fix-all): aggregates remaining failures into a single fix-all message. additionalContext (seen by the agent) carries numbered remediation steps; systemMessage (seen by the user) carries the bootstrap log of what was checked and what failed -- except once failures have been collapsed onto a root cause (the elevation aggregate), where it carries one line per root cause plus a pointer to bootstrap.log instead (see references/remediation-reference.md). User types "fix-all" to run the auto-remediation; the failing checks re-run every session until clean, so no separate confirmation is needed after manual fixes.
      example:
        input: A plugin declares uproject and engine_dir as required fields, plus an autodetect script that scans CWD.
        output: Engine copies the default config (empty values), calls autodetect, fills both fields, validates required-field presence, no fix-all needed. If autodetect only finds uproject, engine_dir becomes a fix-all item.
      gotchas:
        - Autodetect runs before required-field validation. A plugin's autodetect script can fill required fields silently; if autodetect partially succeeds, the remaining fields surface as fix-all items.
        - fix-all re-runs the engine after remediation. If issues persist after fix-all, the cause is likely outside the engine's known remediation paths.
    - id: condition_categories
      summary: Twelve categories of remediable condition the engine knows how to address.
      keywords: [tool, PATH, venv, npm, node, node_modules, package.json, git dependency, project checkout, project_git_pull, git pull, fast-forward, JSON config, INI settings, PyPI package, marketplace, plugin, user config, condition categories, remediation]
      detail: |
        | Category       | Examples                              | Remediation                              |
        |----------------|---------------------------------------|------------------------------------------|
        | Tool           | uv, git, gh CLI not installed         | Platform-specific install + re-check     |
        | PATH           | ~/.local/bin not in PATH              | Modify persistent PATH config            |
        | Venv           | Python venv missing or broken         | uv sync from pyproject.toml              |
        | Node modules   | Project node_modules missing or stale | npm ci (or npm install) from package.json; no fallback on npm ci out-of-sync refusal |
        | Git dependency | Repo not cloned, wrong branch/commit  | clone once; pinned commits re-checkout; no steady-state pull |
        | Project checkout | Behind its upstream (opt-in project_git_pull) | fast-forward only when nothing can conflict; any other outcome is a classified notice, never fix-all |
        | JSON config    | File lacks expected entries           | Merge missing entries into target JSON   |
        | INI settings   | Application config setting not set    | Write setting to config/ini file         |
        | PyPI package   | Extracted file missing locally        | Download from PyPI and extract           |
        | Marketplace    | Not registered, stale, or pinned at wrong commit | claude plugin marketplace add/update; pinned: checkout pin SHA |
        | Plugin         | Not installed, out of date, wrong scope | Install / update / reinstall            |
        | User config    | API keys, paths missing               | Ask user via fix-all flow                |
    - id: config_layers
      summary: bootstrap.json supports a 4-layer override hierarchy.
      keywords: [bootstrap.json, layered config, project local, user level, override, merge semantics, priority, gitignored]
      detail: |
        Priority 4 (highest) -> <project>/.claude/bootstrap.local.json (gitignored)
        Priority 3 -> <project>/.claude/bootstrap.json (committed)
        Priority 2 -> ~/.claude/bootstrap.local.json (per-machine)
        Priority 1 (lowest) -> ~/.claude/bootstrap.json (per-user)
      example:
        input: User has uv globally and node per-project.
        output: User-level declares {tools:[uv]}; project-level declares {tools:[node]}; final merged set is both. Same identity in multiple layers means higher-priority fields win.
      gotchas:
        - bootstrap.local.json files are gitignored; per-machine overrides do not propagate to teammates.
        - Layer order matters. Higher-priority layers win on conflict; arrays union by identity key, objects deep-merge, scalars override. A user-level entry can be silently shadowed by a project-level entry with the same identity.
        - "`project_venv.shared_lib_imports` is the one nested list that unions across layers rather than being replaced by the higher layer, so a user-layer list and a project-layer list both apply (references/manifest-reference.md, `project_venv`)."
    - id: marketplace_pinning
      summary: A marketplace entry's pin field freezes the ENTIRE marketplace repo at a git committish -- one pin holds every plugin, shared lib, and dependency edge at a tested snapshot until the pin is dropped.
      keywords: [pin, version pin, pin plugins, pin marketplace, freeze versions, stop updates, snapshot, unpin, drop the pin, re-pin, autoUpdate, marketplace_pins.json, detached HEAD, known-good versions]
      detail: |
        Declare in a layered manifest (recommended: ~/.claude/bootstrap.json, or
        bootstrap.local.json for per-machine):

          { "marketplaces": [ { "name": "plugins-kit", "pin": "f7f6276a" } ] }

        While pinned: the clone at ~/.claude/plugins/marketplaces/<name> is checked out
        (detached) at the pin, autoUpdate is forced false in known_marketplaces.json (prior
        value recorded in ~/.claude/plugins/data/plugins-kit/bootstrap/marketplace_pins.json),
        and stale-update paths are skipped. Because `claude plugin update` and Claude Code's
        auto-updater both read versions from that clone, the one pin freezes every plugin --
        shared-lib owners and consumers can never skew (the reason repo-level pinning was
        chosen over per-plugin pins).

        Workflow: pin to a known-good SHA -> work undisturbed -> delete the pin field ->
        bootstrap restores the default branch + recorded autoUpdate and updates the
        marketplace -> test -> re-pin at the new SHA.
      gotchas:
        - Editing a layered bootstrap.json does NOT auto-bypass the per-project cooldown; after changing a pin, run bootstrap-reset-cooldown.sh (or wait out the window) for it to take effect.
        - A pin freezes FUTURE drift but never downgrades a plugin already past the snapshot (the version check is directional); you get a verbose ahead-of-pin notice, not a rollback.
        - pin takes precedence over alwaysUpdate (a one-line warning is emitted when both are set), and a min_version constraint the pinned snapshot cannot satisfy fails with a message naming the pin.
        - The first session after setting a pin can race Claude Code's auto-updater once (it may pull before bootstrap re-pins); self-heals on the next pass.
    - id: plugin_autoupdate_propagation
      summary: >-
        Two mechanisms move installed versions. Bootstrap's plugins phase updates
        every plugin that has a `plugins[]` entry (declared, or self-registered for
        each bootstrap-dependent plugin), in the same pass as its `alwaysUpdate`
        marketplace refresh. Claude Code's `autoUpdate` moves the rest.
        `alwaysUpdate` alone refreshes only the CLONE.
      keywords: [plugin not updating, stuck version, version not updating, autoUpdate, alwaysUpdate, extraKnownMarketplaces, known_marketplaces.json, plugin update, /plugin update, plugin marketplace update, publish not applying, installed_plugins.json, plugin-versions.sh, consumer update, auto-update plugins, marketplace not refreshing, restart not updating, reload-plugins, bootstrap run, one pass late]
      detail: |
        Independent mechanisms, often confused -- a plugin can be published and
        still never reach a machine because the wrong one is relied on:

        - `alwaysUpdate` (a bootstrap.json `marketplaces[]` entry, engine-side): every
          pass bootstrap `git`-refreshes the marketplace CLONE at
          ~/.claude/plugins/marketplaces/<name>. By itself this freshens the LISTING
          (marketplace.json) only.
        - A `plugins[]` entry (engine-side): the plugins phase compares the installed
          version with that listing and runs `claude plugin update` when it is
          behind. Every marketplace refresh of the pass runs before the first such
          check (engine Step 3c-mkt), so a version published since the last pass is
          installed in that same pass. Bootstrap self-registers each
          bootstrap-dependent plugin as an `install: "manual"` entry in
          ~/.claude/bootstrap.local.json, so those plugins are covered.
          `bootstrap run` runs this pass on demand, ignoring the cooldown.
        - `autoUpdate: true` (a `known_marketplaces.json` field, Claude-Code-side):
          CC's own auto-updater, at session start, refreshes the clone AND bumps any
          installed plugin behind the listing -- rewriting installed_plugins.json and
          moving the plugin's cache version dir. This moves plugins that have no
          `plugins[]` entry anywhere.

        For a plugin with no `plugins[]` entry to auto-update, the marketplace needs
        `autoUpdate: true`. The clean, source-controlled place to set it is an
        `extraKnownMarketplaces` block in a project (or user) settings.json -- mirror an
        existing entry. A bootstrap.json `marketplaces` entry with only `alwaysUpdate`
        and no `plugins[]` entry keeps the clone fresh but that plugin stays put.

        Publish != consumer activation. Publishing (version bump + push to the cache
        source branch) makes a version AVAILABLE on the remote. A consumer machine
        ACTIVATES it via CC autoUpdate (if `autoUpdate: true`) or a manual
        `/plugin marketplace update` + `/plugin update`. A plain restart does nothing
        when the marketplace lacks autoUpdate; `/reload-plugins` NEVER updates versions
        (it reloads registration only -- see plugin_reload_lifecycle).

        Seed-only convergence timing: a newly-added `autoUpdate` (or a freshly-published
        version) takes effect the session AFTER it is planted, because CC's auto-updater
        runs at startup BEFORE project SessionStart hooks -- the flag must be present
        before the updater reads it. Then the installed_plugins.json version bump
        auto-bypasses the per-project cooldown (see update_lifecycle), so bootstrap
        runs the NEW installer in that same session. Net: hands-off, a restart or two
        to fully converge -- not instant.
      gotchas:
        - Diagnose with `bash scripts/plugin-versions.sh` (local / marketplace / installed / cached per plugin). installed_plugins.json holds the ACTIVATED version + installPath; a known_marketplaces.json entry with a stale `lastUpdated` and no `autoUpdate` is the tell that its plugins will never move.
        - Never hand-edit the plugin cache, installed_plugins.json, or settings to force a version -- bootstrap/CC re-sync from the activated version and revert it. Set `autoUpdate` (or run `/plugin update`) and let the update path do it.
        - "`pin` forces `autoUpdate: false` while set (see marketplace_pinning) -- a pinned marketplace will not auto-update its plugins by design."
        - A project settings.json `extraKnownMarketplaces` entry only fires in sessions for THAT project, but it seeds the GLOBAL known_marketplaces.json -- so once any such session runs, that machine auto-updates the marketplace everywhere.
    - id: deferred_requirements
      summary: >-
        A precondition only SOME capability needs is RECORDED, not escalated: `ctx.add_deferred_requirement`
        writes it to the plugin's deferred_requirements.json and produces no fix-all entry, no elevation
        task, and no session-start prompt. The action that needs it preflights, reads the recorded
        prepared statement, and asks the user then.
      keywords: [deferred requirement, add_deferred_requirement, defer until needed, do not escalate, no fix-all, point of need, ask late, credential prompt, API key nag, optional precondition, deferred_requirements.json, escalate vs defer, session-start noise]
      detail: |
        The rule: escalate a precondition only if a developer who never invokes the capability
        would still notice it was unmet. Otherwise defer it. A missing build tool, a broken venv,
        an unresolvable pin -> `add_failure`. A paid API credential, an opt-in specialty plugin,
        a GPU-only SDK -> `add_deferred_requirement`.
        Signature: `add_deferred_requirement(name, *, user_msg, agent_msg, satisfied_by=None)`.
        The engine writes every record to `<plugin data dir>/deferred_requirements.json`, rewriting
        it in full each pass and REMOVING it when the plugin defers nothing -- so a satisfied
        requirement clears itself with no separate clear step. That file is the handoff: the
        point-of-need code presents its `agent_msg` verbatim instead of carrying a paraphrase that
        can drift. Full pattern and wiring: references/deferred-requirements.md.
      gotchas:
        - Log a deferred requirement with `log_ok`, never `log` -- it is the EXPECTED state on a machine that does not use the capability, so `log` puts the session-start nag back by a different door.
        - "In a stdlib-only custom_bootstrap.py, guard the call: `getattr(ctx, \"add_deferred_requirement\", None)`. Fall back to SILENCE on an older engine, never to add_failure -- that fallback resurrects the prompt the deferral exists to remove."
        - A script that raises part-way deliberately does NOT rewrite the record; the previous pass's is better evidence than a truncated one. Do not add a write to the exception path.
        - Action-triggered plugin install (action_triggered_install) is the INSTANCE of this pattern where the missing precondition is a plugin -- not a separate mechanism.
    - id: action_triggered_install
      summary: >-
        Specialty plugins are declared with `install` set to `"manual"` and installed at the moment
        of need -- the skill that requires the plugin preflights for it, ASKS the user, then runs
        `claude plugin install <plugin>@<marketplace>`; the mid-session relaunch provisions it with
        no restart.
      keywords: [action-triggered install, opt-in plugin, install manual, specialty plugin, preflight, shared lib missing, ModuleNotFoundError, ask before install, claude plugin install, no restart, mid-session install, skill requirement, optional dependency, per-developer opt-in, do not auto-install for the team]
      detail: |
        Use when a plugin is needed by ONE skill / action rather than by the project as a whole
        (an optional live backend, a credentialed or paid integration, an admin utility). Three
        parts, all required:
        1. DECLARE, don't install -- a `plugins[]` entry with `install: "manual"`. The plugin is
           a named, version-managed marketplace member; the engine never installs/enables/scopes
           it, but does keep an already-installed copy fresh via `claude plugin update`.
        2. PREFLIGHT at the point of need -- test the published shared-lib dir
           (~/.claude/plugins/data/<mkt>/_shared_libs/<lib>/) or do a LAZY guarded import inside
           the code path. On a miss, name the capability and the owning plugin and ASK the user;
           offer the no-install fallback (mock backend, dry run) in the same breath.
        3. INSTALL on consent -- `claude plugin install <plugin>@<marketplace>`, then RETRY the
           action a prompt or two later. No restart: the UserPromptSubmit mid-session relaunch
           (plugins_state_hash) provisions the new plugin in the same session.
        Contrast with `install: "auto"`, which is for genuine dependencies -- a top-level import,
        a shared lib the plugin cannot load without, anything a developer who never runs the
        action would still notice missing. Full pattern, wiring steps, and the auto-vs-manual
        table: references/action-triggered-install.md.
      gotchas:
        - "`enabled` and `scope` are IGNORED for `install: \"manual\"` entries and `min_version` is honored only for `auto` -- a manual entry cannot force enablement, scope, or a version floor. Preflight for the capability, not the version."
        - Preflight with a LAZY import inside the call site. A top-level import of the optional lib turns a missing plugin into an unconditional module-load failure, breaking the code that was supposed to detect and report it.
        - Advise "retry in a moment", never "restart". An action fired instantly after the install can race the detached provisioning pass; that is a retry, not a restart.
    - id: env_manifest
      summary: env.json is bootstrap.json's identity-bearing sibling -- a separate manifest, same engine and pass, processed after bootstrap.json and before plugin manifests. It requires a `machines` registry (unknown machine = hard error), keys entries by os/hosts, and is GATED by an env_state.json stamp so it runs only when its merged content changed / last pass failed / engine bumped / reset. Carries the five declarative personalization features + the env_checks check/fix contract.
      keywords: [env.json, env.local.json, personalization, machines registry, machine identity, unknown machine, os cross-check, hosts filter, env gate, env_state.json, env-reset-cooldown, symlinks, shell_rc, macos_defaults, macos_hotkeys, login_items, env_checks, contract script, out-of-band drift]
      detail: |
        Homes (4 layers, lowest first): ~/.claude/env.json (primary tracked home,
        claude-settings repo), ~/.claude/env.local.json, <project>/.claude/env.json,
        <project>/.claude/env.local.json. Same merge discipline as bootstrap.json;
        identity keys differ (symlinks/shell_rc/login_items/env_checks by `name`,
        macos_defaults by domain+key, macos_hotkeys by `id`). `machines` is a
        hostname-keyed dict; the current host resolves exact-match-then-short-form,
        `os` is cross-checked against detect_os(), and every `hosts` filter must name
        a registered machine.

        The gate (env_state.json = one record per project_key, each holding merged-manifest
        sha256 + engine version + last result + written_at): the phase runs on first-run /
        hash-change / non-clean-last / engine-bump / record older than 24h (periodic
        re-check TTL, the record's written_at) / reset, else logs one "env: up to date"
        line. A plain --console pass writes no stamp (and no fix queue); the --recheck pass
        a fix-all spawns rewrites both. env-reset-cooldown.sh deletes the stamp (every
        project's record) AND clears the project bootstrap cooldown (which gates the whole
        pass).
        DRIFT TRADEOFF: the hostname is NOT in the stamp, so out-of-band drift (a
        hand-edited rc line, a deleted symlink, a machine rename with unchanged manifest,
        a remote repo drifting ahead of a repo-sync'd clone) is not auto-healed until an
        edit / failure / engine upgrade / reset -- but the 24h TTL bounds the window to
        about a day.

        env.json has NO env_vars section and NO PATH edits (both are bootstrap.json's
        alone). Most env.json failures are manual-attention -- the engine already ran the
        fix; two conditions defer to the fix-all queue instead (an env_checks
        `elevated: true` fix without privileges, and a symlinks WinError 1314). Full schema: references/manifest-reference.md (the env.json section).
      gotchas:
        - Unknown machine, os mismatch, hosts-filter typo, and a missing `machines`
          registry are all hard errors (one descriptive fix-all item each); bootstrap.json
          provisioning is unaffected -- personalization refuses to guess.
        - env_checks check/fix values are opaque shell strings resolved BY THE SHELL
          (tilde-anchored), not plugin-rooted paths like the bootstrap.json `script` phase.
          A check that cannot run (timeout/no shell) is a persistent failure and the fix is
          never attempted; the re-check is authoritative with no trust exceptions.
    - id: profiles
      summary: >-
        A profile is a named bundle of manifest content under a `profiles` object;
        `profile` selects one, honored only from the two bootstrap.local.json layers.
        Plugin entries may carry a tier whose recorded answers bootstrap acts on.
      keywords: [plugin tier, tier, recommended, not_recommended, required, why_install, why_skip, plugin_choices, profile apply, profile choices, profile clear --all, unset, profile_prompt, capabilities, uninstall plugin, profile, bootstrap profile, engineer profile, designer profile, extends, profile inheritance, profile chain, profile selection, no_profiles, unselected, none profile, unknown profile, invalid profile, profile prompt, AskUserQuestion profile, switch profile, bootstrap profile set, bootstrap profile clear, attended session, once per session, profile status, needs_typed_choice, profile_listing, typed choice, too many profiles, uninstall true, uninstall entry, switch profile uninstall, previous profile plugins]
      detail: |
        `profiles` (an object keyed by profile name) may be declared in any of the
        four layered bootstrap.json files and deep-merges across them like every
        other section. Each entry may declare `extends` (a list of parent profile
        names), a `description`, and any ordinary manifest section as its body; a
        profile's body is overlaid onto the merged base manifest with the same merge
        rules the layers themselves use. `extends` composes profiles: a child's
        parents are applied first, in a fixed linearization, so a shared ancestor
        reached through more than one path is applied exactly once.

        `profile` (a string) SELECTS one declared profile, and is honored only when
        it appears in ~/.claude/bootstrap.local.json or
        <project>/.claude/bootstrap.local.json (project wins over user) -- both
        per-machine files, because the selection is a per-machine choice. A
        `profile` key in ~/.claude/bootstrap.json or
        <project>/.claude/bootstrap.json is ignored, with a visible warning naming
        the file: a committed manifest must never decide a per-checkout choice.

        Six statuses describe the resolution: `no_profiles` (nothing declared
        anywhere -- inert, never warned or prompted, whatever `profile` says),
        `unselected` (profiles exist, none chosen), `none` (the base manifest was
        chosen explicitly, via `profile: "none"`), `selected` (a declared profile,
        plus everything it extends, is applied), `unknown` (the selected name is
        not declared -- base manifest only, with a warning), and `invalid` (a
        `profiles` declaration error, or an unparseable local layer that could have
        held the selection -- base manifest only).

        Bootstrap asks which profile to use only in an ATTENDED session (an
        interactive session, not `--bg` or `-p`), and at most once per session --
        the AskUserQuestion prompt lists "Not now" first, so doing nothing changes
        nothing and bootstrap asks again on a later pass. With more than three
        declared profiles, the question names none of them and instead offers a
        typed-choice option; the full list is printed to the user beforehand.
        Switching a profile, at any time, changes what a FUTURE bootstrap pass
        provisions, and retires the previous profile's plugins (below). Tools,
        PATH entries and config the previous profile added are not removed.

        Plugin tiers: a `plugins[]` entry may declare `tier` (`required`,
        `recommended`, `not_recommended`) with `why_install` and `why_skip`
        lines, and must be authored `install: "manual"` so an older engine never
        acts on it. Only a selected profile activates tiers. `recommended`
        plugins are asked when uninstalled; `not_recommended` plugins are asked
        when installed. Answers are recorded per project under `plugin_choices`
        in the project bootstrap.local.json, bound to the profile and dropped
        when the selection changes. `bootstrap profile choices --for NAME`
        previews the questions, `profile apply` records the profile and answers
        and runs a pass, `profile clear --all` sets `profile: "unset"` (reserved;
        never selectable) and drops the answers without a pass. A tracked
        `profile_prompt: false` in the project bootstrap.json turns the built-in
        profile prompt off for that project. Details: references/bootstrap-cli-profile.md
        (verbs, JSON, exit codes) and references/manifest-reference.md (fields,
        uninstall scopes).

        `uninstall: true` on a `plugins[]` entry (valid in any layer) is the
        declarative removal: each pass uninstalls that plugin's LOCAL-scope
        record for this project, enabled or dormant, and only having no registry
        record for the plugin satisfies it quietly. It never touches user or
        project scope, dormant or not (a one-line notice instead), and when
        the rest of the manifest wants the plugin installed (`install: "auto"`,
        tier `required`, a `recommended` plugin not declined) it does nothing and
        warns about the conflict. `profile apply`, `profile set` and `profile
        clear` (with or without `--all`) write these entries to the project's bootstrap.local.json
        when the selected profile changes: a plugin the old profile's chain
        tiered `required` or `recommended` that the new selection (base `plugins[]`
        included) does not want installed gets one (a bare `install: "manual"`
        listing is not wanting), and an entry for
        a plugin the new profile tiers `required` or `recommended` is removed.
        There is no hidden record: the entries are the whole state, visible and
        hand-editable.
      gotchas:
        - A `profiles` declaration error (a bad name, a self/unknown/cyclic
          `extends`) must be fixed in the manifest that declares it, but never
          blocks the base manifest from provisioning.
        - Switching profiles is not a reset. `profile apply`, `profile set` and
          `profile clear` (with or without `--all`) retire the old profile's plugins by writing
          `uninstall` entries (project bootstrap.local.json) for the plugins it
          required or recommended that the new selection does not list, and the
          next pass uninstalls them at local scope only (a user or project
          install gets a notice). A `not_recommended` plugin the user answered no
          to is a separate path, where user scope needs a confirmed answer and
          project scope is reported, never removed. Tools, PATH entries and
          config a previous profile added stay in place even after a different
          profile (or `none`) is selected. A hand-edited `profile` key
          writes no entries.
    - id: python_interpreter
      summary: >-
        Invoke Python through BOOTSTRAP_PYTHON / BOOTSTRAP_PROJECT_PYTHON, never bare
        python/python3/py -- the engine exports both every pass, the SessionStart hook
        writes both into every Claude session before any skip gate, and shell
        integration keeps BOOTSTRAP_PROJECT_PYTHON current per directory in a terminal.
      keywords: [python, python3, py, interpreter, which python, BOOTSTRAP_PYTHON, BOOTSTRAP_PROJECT_PYTHON, project venv, python not found, command not found, not recognized, Store stub, uv run python, terminal, PowerShell, cmd, shell hook, project_python, skill preload]
      detail: |
        Two names, one contract:
        - `BOOTSTRAP_PYTHON` -- the bootstrap-owned interpreter (the deterministic
          standalone install bootstrap provisions for itself).
        - `BOOTSTRAP_PROJECT_PYTHON` -- the current project's own interpreter: a
          `.venv` found by walking up from the working directory, or an active
          `$VIRTUAL_ENV`, falling through to `BOOTSTRAP_PYTHON` when neither is
          found. A project can opt OUT of this detection with
          `"project_python": false`, in which case this name is not set at all
          for that project.
        Call sites: project code uses the nested, defaulting form
        `"${BOOTSTRAP_PROJECT_PYTHON:-${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}}"`;
        bootstrap's own code and stdlib-only glue use the forced form
        `"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}"`. Both fail loudly with
        that message on an engine older than 0.120.0, rather than silently falling
        through to a stranger's `python` on PATH.
        Both names are set every engine pass (pass start, then manifest-aware once
        the layered manifest loads, then verified and recorded per project) and
        every Claude session (the SessionStart hook writes whichever names are
        still absent, before any skip gate, so a throttled or resumed session still
        gets correct values without waiting for a full pass). Persisted shells
        (bash/zsh rc files, the Windows registry) carry `BOOTSTRAP_PYTHON`; a
        per-directory shell hook keeps `BOOTSTRAP_PROJECT_PYTHON` current in a
        terminal. Both are opt-outable per machine via the layered `interpreter_env`
        key (`persist`, `shell_hook`; default `true`); a project can opt out of
        project-interpreter detection entirely with the project-layer `project_python`
        key (`false` is the only accepted value).
        Full visibility table across every surface (engine, CLI, fix queue, Claude
        sessions, every terminal kind, hooks, CI) and per-shell copy-paste forms:
        references/python-interpreter.md. Opt-outs and the PowerShell
        existing-profile-only rule: references/python-interpreter-opt-outs.md.
        Documented gaps (zsh on Linux, pwsh off Windows, mid-session `cd`):
        references/python-interpreter-gaps-and-rationale.md.
      gotchas:
        - A bare `python`/`python3`/`py` in a shipped plugin manifest's `tools[].check`
          /`install` is flagged by a displayed action entry naming this fact; the same
          in a layered or env.json manifest is a log-only entry until the command actually
          fails, when a failure hint names this fact.
        - There is no `${python}` manifest variable. `tools[].check`/`install` and
          `env_checks[].check`/`fix` are opaque shell strings handed to `bash -c`
          unsubstituted -- manifest variable expansion never reaches them.
        - "`uv run python` is a different mechanism (an interpreter CHOICE made by
          the `uv` package manager) and is not a substitute for either variable in
          shipped code."
        - "A skill `!` preload command cannot use either variable: Claude Code
          refuses a preload that contains a shell expansion. A preload launches
          Python as `uv run --no-project python \"${CLAUDE_PLUGIN_ROOT}/...\"`
          (references/python-interpreter.md, \"Skill preload commands\")."
        - A project venv declared with `project_venv` can also receive published shared
          libraries through `project_venv.shared_lib_imports`; the link prepends them to
          `sys.path`, so a shared library outranks a same-named package in that venv
          (references/library-consumption.md, mode 3a).
    - id: merge_semantics
      summary: Layered configs merge by identity key for arrays, deep-merge for objects, override for scalars.
      keywords: [merge semantics, union, identity key, deep merge, path entries, scalar override]
      detail: |
        - Arrays (tools, plugins, marketplaces): unioned by identity key (name, ref). Same identity in multiple layers is DEEP-merged -- a user override for `tools[name=jq].download[macos-arm64].url` keeps every other download key and the sha256 a lower layer declared. Higher priority wins at any leaf.
        - Objects (venv, config): deep-merged; higher priority wins for conflicts.
        - path_entries: string-list union, deduplicated, order preserved.
        - Scalars: higher priority wins.
        Layered configs merge with each other and are processed before plugin bootstrap.json files, which are never merged with them (references/layered-overrides.md).
  groupings:
    - name: engine_behavior
      keywords: [engine, session start, processing order, messages, remediation flow, update, harvest, restart, claude --resume, reset the cooldown, bootstrap command, is a pass running, run from the terminal]
      fact_ids: [message_outcomes, update_lifecycle, manual_convergence, bootstrap_cli_lever, cooldown_reset_request, remediation_phases]
    - name: config_files
      keywords: [bootstrap.json, env.json, manifest, layers, merge, override, pin, auto-update, autoUpdate, plugin not updating, machines registry, env gate, personalization, install manual, opt-in plugin, action-triggered install, profile, profiles, extends, profile selection, python, interpreter, BOOTSTRAP_PYTHON, BOOTSTRAP_PROJECT_PYTHON]
      fact_ids: [config_layers, env_manifest, marketplace_pinning, plugin_autoupdate_propagation, action_triggered_install, merge_semantics, profiles, python_interpreter]
    - name: catalogues
      keywords: [conditions, categories, remediation table]
      fact_ids: [condition_categories]
  references:
    - id: fleet_management
      path: references/fleet-management.md
      keywords: [fleet management, fleet installation, install bootstrap on every machine, fresh clone, enabledPlugins not installing, project plugins not installed, install consent, ensure-bootstrap, install-hook, bootstrap install-hook, SessionStart hook, minimum bootstrap version, raise the minimum version, administrator, opt out of bootstrap, delete bootstrap.json]
      summary: >-
        How an administrator gets bootstrap onto every machine, given that project
        enabledPlugins do not install plugins -- the ensure-bootstrap SessionStart hook,
        `bootstrap install-hook`, raising the minimum version, and the
        delete-bootstrap.json opt-out.
    - id: bootstrap_cli
      path: references/bootstrap-cli.md
      keywords: [bootstrap command, bootstrap CLI, bootstrap run, bootstrap codex-hook, Codex SessionStart, Codex additionalContext, bootstrap --json, is a pass running, run bootstrap from a terminal, without starting Claude, tail a pass, attach to a running pass, stream the pass, events.watch, blocks, exit codes, dev checkout, worktree, command not found, cooldown exempt]
      summary: >-
        The bootstrap PATH command -- full-pass run scope and how it differs
        from a hook pass, the `python`, `install-hook` and `codex-hook`
        subcommands, busy-pass wait, status following, cooldown behavior and exit
        codes.
    - id: bootstrap_cli_profile
      path: references/bootstrap-cli-profile.md
      keywords: [bootstrap profile, profile set, profile clear, profile status, profile choices, profile apply, profile clear --all, profile JSON, profile exit codes, capabilities, refusal codes]
      summary: >-
        The `bootstrap profile` subcommands -- set, clear, status, choices,
        apply and clear --all -- with their JSON output, lock behavior and exit
        codes.
    - id: bootstrap_cli_project_only
      path: references/bootstrap-cli-project-only.md
      keywords: [bootstrap run --project-only, project-only, run-kind project, fresh worktree, headless agent, project layers only]
      summary: >-
        `bootstrap run --project-only`: which project-layer steps it runs, what
        it skips, and the limits that follow from skipping the user layers.
    - id: bootstrap_cli_discovery
      path: references/bootstrap-cli-discovery.md
      keywords: [BOOTSTRAP_PLUGIN_ROOT, BOOTSTRAP_MARKETPLACE, engine discovery, data discovery, wrong engine, ~/.local/bin lever, PowerShell, cmd.exe, bootstrap.cmd, returns instantly with no output, Windows shim, dev checkout, command not found, runtime prerequisites]
      summary: >-
        How the `bootstrap` command finds its engine tree and data directory,
        the shell shim, and the Windows `.cmd` shims for cmd.exe and PowerShell.
    - id: engine_internals
      path: references/engine-internals.md
      keywords: [engine, internals, processing order, project_git_pull, safe pull, Step 3c-pull, self-setup, manifest phase, script phase, messaging protocol, execution flow, throttling, first run, clean install, phases, design principles, shared library, hybrid model, agent_skills_link, agent skills link, codex skills, user-level Codex hook, legacy project hook cleanup, Step 4e, CODEX_HOME, hooks.json, session_id, .agents, .agents/skills, agents directory, profile resolution, profile prompt gating, profile_prompts marker directory, CLAUDE_CODE_SESSION_ATTENDED, CLAUDE_CODE_SESSION_ID, chimera record, registry repair, registry scope sync, collated message, convergence sweep, provision_stderr.log, stamp files, engine_ran_version, pass record, plugin loop, reload advisory, shared_lib_imports, project-venv shared-lib link, Step 4c2]
      summary: Index of the engine-*.md internals references, including the user-level Codex hook, legacy project-hook cleanup, profile resolution, and how the profile prompt is gated.
    - id: manifest_reference
      path: references/manifest-reference.md
      keywords: [bootstrap.json, env.json, manifest, schema, fields, project_git_pull, git pull, fast-forward, project checkout, update gate, gate_timeout, variable expansion, layered config, merge semantics, identity keys, example, marketplace pin, pin field, unpin workflow, machines registry, env gate, env_checks, symlinks, shell_rc, macos_defaults, macos_hotkeys, login_items, personalization, agent_skills_link, codex, .agents/skills, profile, profiles, extends, profile inheritance]
      summary: bootstrap.json manifest field reference (incl. the marketplace pin field, the project_git_pull safe fast-forward and its outcome codes, the unpin workflow, the agent_skills_link Codex-discovery opt-out, and the `profiles`/`profile` schema) PLUS the sibling env.json personalization manifest (machines registry, env gate, the five declarative features, and the env_checks contract).
    - id: remediation_reference
      path: references/remediation-reference.md
      keywords: [condition, remediation, check method, tool missing, venv broken, marketplace, plugin scope, fix-all, blocking, manual operation, pinned wrong commit, pin removed, unresolvable pin, agent_skills_link, agent skills link, codex, .agents, symlink, junction, p4ignore, info/exclude, profile prompt, ASK rung, typed choice, profile listing, too many profiles]
      summary: Per-condition remediation reference (incl. the marketplace pin conditions, the agent_skills_link Git/P4/Windows-junction failure modes, and where the profile prompt sits on the UX ladder).
    - id: deferred_requirements_ref
      path: references/deferred-requirements.md
      keywords: [deferred requirement, add_deferred_requirement, defer until needed, escalate vs defer, no fix-all, session-start nag, API key prompt, optional precondition, deferred_requirements.json, point of need, ask late, custom_bootstrap author guide]
      summary: >-
        The deferred-requirement pattern -- detect early, ask late. The escalate-vs-defer rule,
        the ctx.add_deferred_requirement API and its on-disk record, how point-of-need code
        consumes it, and the plugin-author wiring steps.
    - id: python_interpreter_ref
      path: references/python-interpreter.md
      keywords: [python, python3, py, interpreter, which python, BOOTSTRAP_PYTHON, BOOTSTRAP_PROJECT_PYTHON, project venv, python not found, command not found, not recognized, Store stub, uv run python, terminal, PowerShell, cmd, shell hook, project_python, interpreter_env, default vs forced]
      summary: >-
        The Python interpreter variables contract -- default vs. forced call sites,
        skill preload commands, the visibility table across every surface, and
        per-shell copy-paste forms.
    - id: python_interpreter_opt_outs_ref
      path: references/python-interpreter-opt-outs.md
      keywords: [project_python, interpreter_env, persist, shell_hook, opt out, PowerShell profile, $PROFILE, execution policy, BOOTSTRAP_PROJECT_PYTHON missing in PowerShell]
      summary: >-
        The `project_python` opt-out of project interpreter detection, the
        `interpreter_env` persistence and shell-hook opt-outs, and the PowerShell
        existing-profile-only rule.
    - id: python_interpreter_gaps_ref
      path: references/python-interpreter-gaps-and-rationale.md
      keywords: [zsh on Linux, login-only bash, pwsh on macOS, pwsh on Linux, mid-session cd, CwdChanged, "${python}", no python manifest variable, SessionStart session block]
      summary: >-
        Surfaces that get no interpreter names (zsh on Linux, login-only bash, pwsh
        off Windows), the stale values a mid-session `cd` keeps, why there is no
        `${python}` manifest variable, and why the SessionStart hook writes the
        session block.
    - id: durable_project_data_ref
      path: references/durable-project-data.md
      keywords: [durable project data, plugin data dir, plugin_data_dir, .plugin-data, .local-data, tracked generated artifact, version control, project VCS, explicit refresh, size, churn, where should my plugin write, write path, scratch directory, user-scoped data, BASH_SOURCE, __file__, beside the script, wrote into the source tree, file contract path, audit write paths]
      summary: >-
        Where a plugin may write: durable versus ephemeral PROJECT data, the user-scoped
        location for data belonging to no project, the rule that a write path is never
        derived from the script's own location, the one-path rule for a file contract
        with outside readers, a grep-based audit procedure, and keeping SessionStart
        read-only.
    - id: action_triggered_install_ref
      path: references/action-triggered-install.md
      keywords: [action-triggered install, opt-in by encountering need, install manual, specialty plugin, preflight, guarded import, shared lib path check, ask before install, claude plugin install, mid-session install no restart, skill requirement wiring, auto vs manual, optional dependency]
      summary: >-
        The action-triggered plugin-install pattern -- declare the plugin manual-install, preflight
        in the action that needs it, ask the user, install mid-session (no restart); plus the
        skill-author wiring steps and the auto-vs-manual decision table.
    - id: plugin_setup_pattern
      path: references/plugin-setup-pattern.md
      keywords: [setup pattern, config setup, setup.py, interactive setup, --check, --describe, --apply, --init-defaults, missing config, API keys]
      summary: Plugin setup-pattern recipe.
    - id: dependency_philosophy
      path: references/dependency-philosophy.md
      keywords: [philosophy, principles, local-first, ~/.local, repair_path, find-or-download, absolute path, target architecture, full execution chain, installed_but_path_stale, why not PATH, design intent]
      summary: Bootstrap's dependency-management philosophy and target architecture.
    - id: layered_overrides_ref
      path: references/layered-overrides.md
      keywords: [user overrides, layered bootstrap.json, bootstrap.local.json, mirror URL, internal mirror, version pin, use system install, add arch, deep-merge, tool entry override]
      summary: Overriding a tool entry through the layered bootstrap.json hierarchy -- mirror URL, version pin, using the system install, adding an arch, and the deep-merge rules.
    - id: install_entry_forms_ref
      path: references/install-entry-forms.md
      keywords: [install block, structured manager, opaque command string, scoop, brew, cask, apt, elevated, elevation queue, command string]
      summary: Writing an install block -- structured manager object vs. opaque command string, and when to set elevated.
    - id: tool_resolution_status_ref
      path: references/tool-resolution-status.md
      keywords: [current vs target architecture, hybrid engine, package-manager install, managed download, tool_paths.json, tool_paths.resolve, absolute tool path, migration]
      summary: Which tools are downloaded vs. package-manager installed, the migration to managed downloads, and resolving a tool path from Python via bootstrap_lib.tool_paths.
    - id: plugin_reload_lifecycle
      path: references/plugin-reload-lifecycle.md
      keywords: [reload-plugins, restart, restart IDE, hook reload, registration, SessionStart re-fire, plugin update, when to reload, when to restart, script content live, cache version dir, reload advisory, _reload_advice, harvest, single-session update, engine_ran_version, claude --resume, advise update, cooldown status, anomaly, two skip gates]
      summary: Measured rule for when a plugin change is live vs needs /reload-plugins vs needs a restart (the three layers code/registration/firing); informs the Step 4d reload nag. ALSO the operational guide for advising on a bootstrap update -- the single-session harvest, the two skip gates + --resume, which state files to read, and the anomaly checklist.
    - id: library_consumption_ref
      path: references/library-consumption.md
      keywords: [shared library, shared_libs, shared_lib_imports, standalone python, foreign interpreter, project venv, sitecustomize, PYTHONPATH shim, off-fleet pip install, vendored copy, version declaration, min_version, capability probe, non-plugin consumer]
      summary: >-
        Every supported way a consumer can reach a published shared library --
        plugin (shared_lib_imports), the standalone Python, a project venv bootstrap
        owns (project_venv.shared_lib_imports), or a project on its
        own interpreter -- plus the off-fleet PyPI install of katsoft-llm-kit
        and katsoft-contracts (supported with an exact pin, no bootstrap), versus
        the unsupported off-fleet pip install of any other shared library, and
        the cross-cutting rule that no bootstrap mode supports version
        declaration.
```

## Invoked with the argument `profile`

When this skill is invoked with the argument `profile`, the user wants to choose
or switch the project's bootstrap profile:

1. Run `bash "${CLAUDE_PLUGIN_ROOT}/scripts/bootstrap.sh" profile --json` from the
   project root.
2. If the result's `question` field is `null`, the project declares no
   profiles at all -- tell the user so and stop; there is nothing to choose.
3. If `needs_typed_choice` is `true`, first print `profile_listing` to the
   user as an ordinary chat message, one profile per line, exactly as given
   -- there are too many profiles to offer one option each, so the question
   itself names none of them. Then, in both cases, put the `question` object
   to the user with the AskUserQuestion tool exactly as given (its `question`,
   `header`, `options`, and `multiSelect` fields -- `question` holds the
   question text itself).
4. If the user picks (or, under `needs_typed_choice`, types) a profile name,
   run `bash "${CLAUDE_PLUGIN_ROOT}/scripts/bootstrap.sh" profile set <name>` from
   the project root. If the user picks "Keep current" or "Not now", run
   nothing. Typing `none` is a valid answer either way and selects the base
   manifest explicitly; run `profile set none`.
5. Report the command's outcome to the user, including its exit code if it
   was non-zero -- `profile set` also converges the machine by running a
   bootstrap pass, so its output covers both the write and that pass.
