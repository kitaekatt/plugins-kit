# Bootstrap Engine Execution Flow

## Execution Flow

The engine accepts a `--background` flag. When set, output is written atomically to `bootstrap_display.pending` in the data directory instead of stdout. The UserPromptSubmit display hook renames `.pending` to `.displayed` after emitting (handshake protocol). Background output uses UserPromptSubmit fields: `systemMessage` (user-facing) plus `hookSpecificOutput` with `hookEventName: "UserPromptSubmit"` and `additionalContext` (Claude-facing). `additionalContext` carries the full emitted log content; `systemMessage` carries the user-visible projection and is omitted when that projection is empty. Thus, a log-only stand-down still writes a pending payload that tells the agent no work occurred. On failure, `additionalContext` carries the fix-all instructions so Claude can act on them. Non-background output (stdout, consumed by the SessionStart hook itself) has the same channel split and differs only in `hookEventName: "SessionStart"`.

1. **Auto-run phase**: Bootstrap runs on session start. For each tool check, the engine runs check -> remediate -> re-check:
   - Tool present -> log `<name>: ok - <message>`, continue
   - Tool missing, install command available -> run install silently -> re-check:
     - Now present -> collected into one `tools installed: <list>` line, continue (no fix-all entry)
     - Still missing -> log `<name>: install succeeded but binary not findable afterward ...`, `<name>: install succeeded but its check command still fails...` or `<name>: install command failed - ...`, add to fix-all
   - Tool missing, no install command -> log `<name>: FAILED - <message>`, add to fix-all

   This means most first-run tool installs (e.g. `uv`) succeed silently. The user never sees a fix-all message unless the install itself fails, the install succeeds but the tool still cannot be found or its check command still fails, no install command exists, or the install needs elevation and is deferred to the fix queue.

2. **Fix-all phase**: Only reached if one or more operations remain unresolved after remediation attempts (install failed, user action required, information unknown). The engine emits:
   - **Agent message**: What needs fixing and how to fix it (e.g. "Ask the user where the `.uproject` file is, then write that information to `{path}` as the value of the `UPROJECT_LOCATION` variable")
   - **User message**: What needs fixing and an instruction to type `fix-all` to remediate

   The user saying `fix-all` signals consent for Claude to gather information and apply results. It is also **consent for elevation**: at the end of a pass (step 7b) the engine harvests every deferred `elevation` descriptor into a typed fix queue (`<data_dir>/elevate/queue.json` + a `bootstrap-fix.{sh,bat}` shim, both deleted when nothing is deferred) and appends one aggregate `elevation_script` item. The interactive re-run of the engine passes `--fix-all` (`bash <plugin_root>/hooks/sessionstart/session-bootstrap.sh --console --fix-all`), and on Windows a `--fix-all` pass with a non-empty queue launches the fix runner itself (`Start-Process -Verb RunAs -Wait` on the engine's interpreter, bounded 10-minute wait), then spawns a re-check pass (without `--fix-all`, so it never re-prompts) so the elevated items clear in the same cycle; decline/failure/timeout falls back to the run-it-yourself shim with the launch outcome. SessionStart passes never carry `--fix-all` and never launch or prompt; Ubuntu/macOS stay manual (no TTY for a foreground sudo or a secret prompt). The aggregate is fix-all eligible exactly where that launch can happen -- the engine attaches a `fix_all_cmd` only on Windows outside an existing fix-all run, and `_is_auto_fixable` treats that field as the signal. Details: [remediation-reference.md](remediation-reference.md#the-fix-queue-and-its-runner).

3. **Fixed phase**: After the user performs a manual action (e.g. restarting an external application), they type `fixed`. This signals Claude to re-trigger the bootstrap script, which should complete the remaining steps without requiring a Claude Code restart. The elevation path is exempt: it never asks for `fixed`, because a non-clean result re-runs those checks every session until they pass (see [remediation-reference.md](remediation-reference.md#what-the-user-sees-when-elevation-is-the-only-issue)).

## First Run Lifecycle

On a clean install (wiping `~/.claude/plugins/`), Claude Code goes through distinct phases across restarts:

### Phase 1: Marketplace Sync

**Trigger**: Claude Code starts with `extraKnownMarketplaces` pointing to the plugins-kit repo.

**What happens**:
- Claude Code clones the marketplace repo to `plugins/marketplaces/plugins-kit/`
- Records it in `plugins/known_marketplaces.json` with source URL, install location, and `lastUpdated` timestamp
- No plugins are installed yet

**State after Phase 1**:
```
plugins/known_marketplaces.json     <- marketplace registered
plugins/marketplaces/plugins-kit/   <- full repo clone
plugins/installed_plugins.json      <- {"version": 2, "plugins": {}}
```

### Phase 2: Plugin Install + Bootstrap Hook

**Trigger**: Claude Code starts again (second run). Marketplace is known; Claude Code installs enabled plugins.

**What happens**:
1. Plugin files copied to `plugins/cache/plugins-kit/bootstrap/0.1.0/`
2. On a registry that records installs, an entry is written to `plugins/installed_plugins.json` (scope, installPath, version, gitCommitSha, projectPath); under registry v2 the `plugins` map can stay empty and the code is found through the registry-v2 cache fallback (Must read when tracing how a plugin is found with an empty registry: [engine-architecture.md](engine-architecture.md#engine-phases))
3. Bootstrap plugin's SessionStart hook fires (`session-bootstrap.sh`)
4. Hook detects no Python 3 -> downloads standalone Python runtime
5. Bootstrap engine runs

**State after Phase 2**:
```
plugins/cache/plugins-kit/bootstrap/0.1.0/   <- plugin files cached
plugins/installed_plugins.json               <- plugins-kit:bootstrap entry (can be empty under registry v2)
~/.local/share/python-standalone/            <- standalone Python runtime
```

## Plugin Cache Lifecycle

The bootstrap engine's marketplace and plugin remediation commands (`claude plugin marketplace update`, `claude plugin update`) interact with Claude Code's plugin cache system. Key behaviors (verified against Claude Code 2.1.74):

- **Version is the sole cache key.** Cache path is `cache/<marketplace>/<plugin>/<version>/`. Same version string = same cached files, even if the marketplace repo has newer commits.
- **Auto-update runs at every session start** when `autoUpdate: true` in `known_marketplaces.json`. There is no cooldown. It only runs at session start -- not mid-session.
- **Version bump required for updates.** Auto-update compares the version string, not the git SHA. A version bump in `plugin.json` (and `marketplace.json`) is required for existing users to receive updates.
- **Fresh installs use HEAD.** A fresh install copies from the marketplace's current HEAD, cached under whatever version `plugin.json` declares. Between releases, this can diverge from what existing users have cached.

## Script (Optional)

A Python module at the manifest's `script.path`, relative to the plugin's install path; the engine calls its `script.entry_point` function (default `bootstrap`) with a context object. Runs after manifest processing. The script:

- Can use the shared library (already on `sys.path` via the engine) or not
- Can read static config from its own directory
- Can read/write dynamic config from its data directory (e.g. `plugins/data/plugins-kit/unreal-kit/`)
- Reports outstanding issues by calling `ctx.add_failure(...)`; the entry point's return value is ignored

Scripts are for logic that can't be expressed declaratively -- domain-specific discovery, conditional branching, multi-step workflows that depend on intermediate results.
