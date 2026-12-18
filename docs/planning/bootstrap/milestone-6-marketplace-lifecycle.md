## Milestone 6: Marketplace and Plugin Lifecycle Management

The bootstrap engine can fully manage marketplaces and plugins via Claude Code CLI commands (`claude plugin`), so `update01:bootstrap` can ensure `plugins-kit` is installed end-to-end in a single session.

### Deliverables

#### Marketplace Lifecycle (via CLI)

- [x] Check marketplace exists: reads `~/.claude/plugins/known_marketplaces.json`
- [x] Add marketplace: `claude plugin marketplace add <url>` (clone + register)
- [x] Remove marketplace: `claude plugin marketplace remove <name>`
- [x] Update marketplace: `claude plugin marketplace update [name]`
- [x] Auto-update via `json_entries`: merge `"autoUpdate": true` into `known_marketplaces.json`
- [x] `marketplace_lifecycle.py` lib module with CLI wrappers

#### Plugin Lifecycle (via CLI)

- [x] Check plugin installed: reads `~/.claude/plugins/installed_plugins.json` (handles both `marketplace:plugin` and `plugin@marketplace` key formats)
- [x] Install plugin: `claude plugin install <plugin@marketplace>` (translates from `marketplace:plugin` internal format)
- [x] Uninstall plugin: `claude plugin uninstall <plugin@marketplace>`
- [x] Update plugin: `claude plugin update <plugin@marketplace>`

#### Engine Integration

- [x] `marketplaces` manifest field: checks existence -> auto-adds via CLI if missing -> updates if already present
- [x] `plugins` manifest field: checks installation via global registry -> auto-installs via CLI if missing
- [x] `marketplace` failure type added to `emit_failure_response()`

#### Auto-Update Strategy

- [x] Marketplace auto-update via `json_entries` merging `"autoUpdate": true` into `known_marketplaces.json`
- [x] `plugins-kit:bootstrap`'s `bootstrap.json` includes `json_entries` for plugins-kit marketplace auto-update
- [x] `update01:bootstrap`'s `bootstrap.json` includes `json_entries` for both update01 and plugins-kit marketplace entries

#### Tests

- [x] Unit tests for `check_marketplace_exists` (exists, not exists, no file)
- [x] Unit tests for `check_plugin_installed` (colon format, @-format, not installed, no file)
- [x] Integration tests for cross-marketplace plugin resolution (6 tests in `test_engine_crossmarket.py`)

### Implementation

**CLI approach**: All marketplace and plugin operations use `claude plugin` CLI commands rather than direct JSON manipulation. `marketplace_lifecycle.py` translates between internal `marketplace:plugin` format and CLI's `plugin@marketplace` format.

**Key files**:
- `plugins/bootstrap/bootstrap_lib/marketplace_lifecycle.py` -- CLI wrappers for all operations
- `plugins/bootstrap/bootstrap.json` -- `json_entries` for auto-update, `marketplaces` + `plugins` for lifecycle
- `plugins/bootstrap/known_marketplaces.json` -- reference file for json_entries merge
- `tests/bootstrap/test_marketplace_lifecycle.py` -- unit tests

### Verification

- [x] 192 automated tests pass (includes 7 marketplace lifecycle + 6 cross-marketplace)
- [ ] Manual end-to-end validation: user verifies full flow on Windows

### Notes

- CLI operations delegate all file management to Claude Code -- no direct JSON edits for marketplace/plugin state
- Auto-update is marketplace-level only (not per-plugin) -- Claude Code doesn't support per-plugin auto-update settings
- Format translation: internal format is `marketplace:plugin` (colons), CLI format is `plugin@marketplace` (at-sign)
- This resolves the M4 `plugins-kit:bootstrap: not registered` issue -- the engine installs the plugin directly via CLI

---
