# Bootstrap Engine Design Principles

## Design Principles

**Configuration-driven, not logic-driven.** The hook contains no platform-specific conditional branches for individual tools. It detects the OS once, reads the manifest entries for that OS, and executes what's declared. All platform knowledge lives in the manifests.

**Explicit per-OS installs.** A tool is one entry whose `install` map names the method for each platform it supports; no platform inherits another's method. `curl` is one entry with `windows`, `macos` and `ubuntu` keys. `check` is optional: without it the engine resolves the tool by `installPath`, then by name on PATH.

**Collect independent failures.** System tool checking collects all independent failures rather than failing on the first one, so the user sees everything they need to fix. Consequential failures (e.g., a command that lives in a failed PATH directory) are detected and skipped.

**Two-tier venv management.** First checks if the existing venv is functional (Tier 1: directory exists, Python runs, packages importable) without needing uv. Runs `uv sync` (Tier 2) when the venv is missing or broken, when the dependency declarations changed since the last sync, when a released package is behind its target, or when the caller always syncs (bootstrap's self-setup). This removes the hard uv dependency for sessions where the venv is already good and current.

**Persistent storage.** The venv and cloned git repos live in `~/.claude/plugins/data/<marketplace>/<plugin>/` (outside the plugin cache), so they survive cache refreshes when the plugin updates. The `sync_to_data` manifest operation copies plugin source files to the data directory at the same stable paths, so scripts can reference them via `os.path.expanduser()` without embedding versioned cache paths.

**Commit pinning for git_deps.** Git dependencies can optionally specify a `commit` SHA to pin to a specific version. After cloning, the engine checks out the pinned commit. On subsequent runs, it verifies HEAD matches the expected SHA. If mismatched, it fetches and checks out the correct commit.

**Every check must log its outcome.** An author's
entry also reaches the pass record because the entry lists are
`RecordingList`s. The log and message surfaces are projections.
`bootstrap_events.jsonl` is the complete copy. Do not omit an entry to make the
display quiet. Classify it as `quiet` instead.

The engine has four entry severities: `fail`, `action`, `quiet`, and `ok`.
Every check -- built-in or custom -- must emit at least one outcome entry:

- **detect -> ok (no change needed)** -> append to `ok_entries` (silent unless verbose)
- **detect -> remediate (created, installed, updated)** -> append to `action_entries` (always logged)
- **remediation detail represented by an adjacent summary** -> append to `quiet_entries` (always logged, never displayed)
- **detect -> fail (unresolvable)** -> append to `action_entries` + add to fix-all failures

**The detail rule (`quiet_entries`).** `_ManifestContext.quiet(msg)` appends to
`quiet_entries`. These entries are always written to the log and never rendered
in a display section. Use `quiet` only when another displayed entry in the same
pass summarizes the outcome.

The sanctioned uses are shared-lib events represented by the Step 4c aggregate,
raw CLI output represented by a classified failure clause, and dependency-sync
mechanics represented by a short action or failure. The dependency-sync case
covers `venv`, `project_venv`, and `project_npm` alike: each embeds a package
manager's argv and an absolute project path, so `_process_venv_def` and
`_process_project_npm` route those to `quiet` and display one summary
(`created`, `re-synced`, `installed`, or `FAILED`). The project-config phase
follows display rule 5 (no absolute paths or shell command strings in display text. Must read when writing an entry that reaches a display line: [engine-collated-messages.md](engine-collated-messages.md)) by a different route -- its paths ride an authored `display=`
label rather than `quiet`, because the entry has no separate detail to split
off. A check that uses `quiet` without a displayed summary is a silent
bootstrap operation.

**The precondition exception (a phase that stands down).** A phase whose every operation depends on one unmet precondition emits a single `action` entry and returns, adding **no** fix-all failures -- an exception to the "detect -> fail -> add to fix-all failures" rule above, and a sanctioned deviation from this contract, like `quiet_entries` above and the malformed-config rule below (one `action` entry, no fix-all failure). The sanctioned instances are:

- **The `claude` CLI (whole phase).** `_phase_marketplaces` and `_phase_plugins` both shell out to it for every entry, so they call `resolve_claude_cli()` once up front and stand down together when it returns `None`. `_run_plugin_uninstalls` stands down the same way, with one `action` entry for its pending uninstalls.
- **An unusable marketplace (the installs that depend on it).** When a `marketplace add` fails *and* `check_marketplace_exists` still reports the marketplace absent, `_report_marketplace_add_failure` records the name on `ctx.unusable_marketplaces`; `_phase_plugins` then declines the *install* for any not-yet-installed entry whose ref names it, emitting one `action` line per marketplace after the loop. Those installs are not merely un-reported, they are **not attempted** -- each is a CLI spawn and a network round-trip against a host that already refused us.

  Three constraints, each learned by getting it wrong. **The scope is the install, not the entry:** everything else the loop does for a declared plugin -- disabling it, fixing its scope, enabling it at one -- is local settings work that succeeds whether or not the marketplace is reachable, and an earlier revision that dropped the whole entry meant an `enabled: false` declaration silently never took effect while the line reported only a skip. **The key is "unusable", not "the add failed":** an add can fail while a clone from an earlier session is still on disk and still able to serve installs, and a failed `alwaysUpdate` refresh of a present marketplace is never a cascade root. **The match is exact-name on the marketplace half** of the `<marketplace>:<plugin>` ref, not a prefix test -- it misses when the manifest's `name` differs from the name the CLI registers, and that miss degrades to the previous per-entry behaviour rather than to a wrong skip. A marketplace declared in a different manifest from its plugins is covered: the Step 3c-mkt barrier records an unusable marketplace pass-wide (`_marketplace_pass["unusable"]`), and `_phase_plugins` reads that set as well as its own context's.

The rule it encodes: **the phase that owns a precondition owns its report.** The tools phase already emits the actionable failure for `claude`; a per-entry failure here would add nothing but volume, and each one would be an offer to retry an operation with a known-false precondition. Before this gate, a manifest with ten plugins produced ten identical failures and a fix-all prompt asking permission to attempt all ten -- with the single line naming the actual cause printed *below* its own consequences. The outcome is still logged; what is suppressed is the *fan-out*, not the outcome, exactly as with `quiet_entries`.

Two constraints on writing such a gate, both learned by getting them wrong:

- **The resolver must not be memoized.** `tools` runs before `marketplaces`/`plugins` (see the phase table in `engine.py`), so a pass can install `claude` and PATH-link it in-process after an earlier manifest already stood down. A cached miss would outlive the install that fixed it.
- **CLI-independent state must still be recorded on the way out.** Because the answer can flip mid-pass, a manifest that stands down may be followed by one that runs the loop. The marketplaces gate therefore still records declared pins into `_pinned_marketplaces_this_run` before returning -- without that, the later manifest's *unpinned* entry takes the `load_pin_markers()` branch and silently releases a pin the user declared.

The stand-down is normally self-healing: bootstrap's own manifest declares `claude` as a tool with a native-installer recipe and `installPath: ~/.local/bin`, so the tools phase installs it and the next pass proceeds. It is reachable mainly when that install itself cannot run (offline, proxied, or locked-down machines) -- which is precisely the population least able to diagnose a wall of duplicate errors.

This is the fundamental logging contract. A check that performs work (creates a file, clones a repo, writes config) without emitting an action entry is a bug -- the user loses visibility into what bootstrap did. A check that passes silently without emitting an ok entry is also a bug -- verbose mode becomes incomplete and debugging is harder.

Autodetect functions support this by returning a dict with `{"changed": bool, "actions": [...], "ok": [...]}` instead of a plain bool. The engine routes the messages to the appropriate entry list. Bootstrap scripts route to the same lists via `ctx.log(msg)` (action -- always shown) and `ctx.log_ok(msg)` (ok -- verbose only); a check that performs work calls `log`, a check that confirms steady state calls `log_ok`.

**Project config phase.** When a plugin declares a `project_config` section, the engine runs it before the `config` section: it discovers or reads the per-project file (`<cwd>/<project_config.file>`, by convention under `.local-data/`), runs the optional autodetect, applies declared defaults for any still-missing field (dict-form `required_fields` only -- defaults never override populated values), and emits fix-all entries (`type: project_config`) for any remaining missing fields that lack a default. Final values are synced to the data-dir `config.yaml`. If autodetect returns `None` and no file exists, the engine sets `project_detected = False`, which gates downstream project-scoped primitives (e.g. `ini_settings`) and the `config` section's `required_fields` validation so non-project sessions produce no fix-all noise. Applied defaults always produce an action entry (`project config: applied defaults [...]`) -- no silent file writes.

**Malformed config files.** A `config.yaml` the engine is about to read -- the data-dir file in the `config` phase or the per-project file in the `project_config` phase -- that fails to parse, or whose top level is not a mapping, is reported with ONE action entry naming the file and the parse error, with no fix-all failure, and every write to that file is skipped for the rest of the pass. The engine never replaces an unreadable config with defaults or autodetected values; the user's bytes stay on disk until they fix the file. (`config_check.load_yaml_config` raises `config_resolve.ConfigError`; an absent file still reads as empty.)

**Remediate, then hand off.** The engine applies every safe automatic remediation itself. Anything still unresolved is emitted as structured fix-all directives (the exact command or question) in Claude's `additionalContext`, so the user can fix it or tell Claude to.
