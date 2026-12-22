# Root CLAUDE.md insights: bootstrap runs, cooldowns and wedges

```yaml
insights:
  - id: never_run_bootstrap_hook_directly
    keywords: [bootstrap hook, sessionstart, force update, plugin refresh, install update, session-bootstrap.sh, run hook directly, force a pass, anti-pattern, superseded]
    summary: "Do NOT hand-invoke session-bootstrap.sh or bootstrap_engine.py to force a pass on a WEDGED or under-diagnosis machine. Reset the cooldown and let the next real session run it. Post-update convergence on a HEALTHY machine (the bootstrap skill's `manual_convergence` fact: `bootstrap run`, which runs the SessionStart engine pass exempt from both skip gates) is the one sanctioned manual run."
    detail: |
      The former guidance told you to invoke plugins/bootstrap/hooks/sessionstart/session-bootstrap.sh
      directly to force a refresh. Treat that as retracted.
      See "Anti-pattern: repairing a wedged machine by hand" in the root CLAUDE.md Bootstrap section.
    origin: "User directive 2026-07-27, superseding the 2026-04-28 directive. The original guidance was followed during a 'not cached' investigation and destroyed the failing state before it could be diagnosed."
    added: "2026-07-27"
  - id: bootstrap_cooldown_reset
    keywords: [cooldown, bootstrap not running, force bootstrap, plugin update not applying, last_run_epoch, bootstrap-reset-cooldown, silent skip, no bootstrap log]
    summary: Bootstrap throttles itself per-project via a cooldown file; clear it with bootstrap-reset-cooldown.sh when bootstrap appears to be ignoring you.
    detail: |
      Symptoms: a published update doesn't take effect, a bootstrap.json change isn't applied,
      or a plugin's bootstrap.log is stale. Reset with
      `bash plugins/bootstrap/scripts/bootstrap-reset-cooldown.sh` (`--all`, `--status`).
      Two skip gates throttle a run, the session-id guard and the per-project cooldown; the
      reset script clears both and is the usual fix. Commands and
      guardrails: the root CLAUDE.md "Bootstrap" section; mechanics: the /bootstrap skill.
    origin: User directive 2026-05-05 -- documentation gap surfaced when a unreal-kit publish appeared not to apply.
    added: "2026-05-05"
  - id: cooldown_registry_invalidation
    keywords: [cooldown bypass, installed_plugins.json, known_marketplaces.json, stale shared_libs, version bump not applied, mtime, -nt, registry change, single-pass convergence, fewer reloads, reload-plugins vs restart, when to reload, when to restart, hooks need restart myth, SessionStart re-fire, script content live, registration reload, session-id guard, last_session_id, claude --resume, resume skips bootstrap, two skip gates, Layer 1, Layer 2]
    summary: BOTH session-bootstrap.sh skip gates -- the Layer-1 session-id guard AND the Layer-2 per-project cooldown -- auto-bypass when installed_plugins.json/known_marketplaces.json is newer than their stamp, so a plugin update re-arms a real pass on the next session (fresh OR `claude --resume`, which reuses the session_id) without a manual reset. Layered-bootstrap.json edits still need a manual reset.
    detail: |
      Gate mechanics, including why a skip never refreshes the stamp (so the bypass stays
      armed until a pass re-provisions): the /bootstrap skill's update_lifecycle fact and
      plugins/bootstrap/skills/bootstrap/references/engine-throttling.md,
      "Registry-change bypass".
      Reload vs restart: edits to hook/skill script content are live; /reload-plugins
      reloads registration in-session; only a SessionStart re-fire or a real version update
      needs a restart.
      Full mechanics, the reload-nag (_reload_advice), and the probe method:
      plugins/bootstrap/skills/bootstrap/references/plugin-reload-lifecycle.md.
      Convergence sweep: plugins/bootstrap/skills/bootstrap/references/engine-shared-libs.md,
      "Step 4c: Shared-lib convergence sweep". Companion to bootstrap_cooldown_reset.
    origin: "Feedback report 2026-05-31 -- openrouter-kit 0.1.5 -> 0.2.0 publish left a consumer's _shared_libs stale because the cooldown blocked the resync across restarts. Implemented Part 1 (registry-change bypass) + Part 2 (convergence sweep)."
    added: "2026-05-31"
  - id: single_session_update_protocol
    keywords: [harvest, single-session update, engine_ran_version, harvest_launched_version, two restarts, bootstrap-display.sh, UserPromptSubmit, installPath, claude --resume, advise restart, provisioning done, update converged, anomaly, harvest no-op, script invocation, stamps.py]
    summary: Bootstrap converges its OWN version updates in ONE session via the "harvest" -- the UserPromptSubmit hook launches the already-fetched engine version in-session instead of waiting for a second restart. Provisioning is done when the engine_ran_version stamp == the installed version; a restart is then needed only to load updated plugin CODE, not for provisioning.
    detail: |
      What to tell the user, the healthy flow, the anomaly checklist and the
      cannot-adopt-itself caveat: the /bootstrap skill's update_lifecycle fact and
      plugins/bootstrap/skills/bootstrap/references/plugin-reload-lifecycle.md.
      Before bootstrap 0.120.1 the lock-steal loop renamed without re-reading the owner, so a
      raced loser could take the winner's lock and both acquired; this also broke
      `release_lock`'s own-lock guarantee. The harvest marker was once kept on stand-down, on
      the reasoning that any completed pass stamps `engine_ran_version`.
    origin: "Built + hardened 2026-06-27: single-session protocol added (0.22.0), then live testing on this machine exposed two real bugs only live/script testing could catch -- the --resume session-guard skip (fixed 0.24.0) and the harvest's script-path import failure that meant it had NEVER fired in production (fixed 0.25.0). Verified end-to-end converging 0.26.0 hands-off."
    added: "2026-06-27"
  - id: never_hand_repair_a_wedge
    keywords: [hand repair, manual fix, wedged machine, not cached, snapshot first, evidence destroyed, converges nobody, console not read-only, anti-pattern, ship the repair, diagnostic of last resort]
    summary: Never unwedge a machine by hand. A wedge is a specification for a repair that ships -- hand-fixing it converges nobody and destroys the only evidence of the defect. Snapshot the state first, then write the repair into bootstrap or bootstrap-stuck-fix.
    detail: |
      See "Anti-pattern: repairing a wedged machine by hand" in the root CLAUDE.md Bootstrap section.
    origin: "User directive 2026-07-27 after nine plugins reported 'not cached' and the engine was run by hand to clear it -- the machine recovered, the root cause became unrecoverable, and no fix shipped to any other machine."
    added: "2026-07-27"
```
