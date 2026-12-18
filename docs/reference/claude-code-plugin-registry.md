# Claude Code plugin cache and registry reference

Static Claude Code platform facts about the plugin cache and registry layout on disk. Hook output and session environment facts are in [claude-code-plugin-platform.md](claude-code-plugin-platform.md).

## Plugin Cache and Registry Layout

Claude Code stores plugin data under `~/.claude/plugins/`:

| Path | Purpose |
|------|---------|
| `cache/{marketplace}/{plugin}/{version}/` | Cached plugin files (copied from marketplace clone) |
| `marketplaces/{marketplace}/` | Git clone of marketplace repo |
| `installed_plugins.json` | Registry of installed plugins (version, gitCommitSha, installPath, scope) |
| `known_marketplaces.json` | Registry of known marketplaces (source, installLocation, lastUpdated, autoUpdate) |
| `data/{marketplace}/{plugin}/` | Per-plugin runtime data that bootstrap provisions (config, logs, venv) |
| `data/{plugin}-{marketplace}/` | Claude Code's own per-plugin data directory (`CLAUDE_PLUGIN_DATA`) |

### installed_plugins.json format (canonical statement)

Several scripts in this repo parse the registry independently (`scripts/dev-tree.py`, `scripts/cache_status.py`, awesome-kit's `generate.py`, the bootstrap engine); this section is the canonical description of its shape. A consumer that guesses the key format wrong fails with a `KeyError` at runtime (that was cache-kit's X1 bug -- it assumed `plugins-kit:cache-kit`).

```json
{
  "version": 2,
  "plugins": {
    "<plugin>@<marketplace>": [
      {
        "version": "0.16.0",
        "installPath": "~/.claude/plugins/cache/<marketplace>/<plugin>/<version>",
        "installedAt": "2026-04-12T14:28:20.656Z",
        "lastUpdated": "2026-06-09T22:24:00.999Z",
        "scope": "user",
        "gitCommitSha": "488d683b3554..."
      }
    ]
  }
}
```

- **Keys are `<plugin>@<marketplace>`** (e.g. `bootstrap@plugins-kit`) -- *not* `<marketplace>:<plugin>` (that colon form is the *display/settings* ref used by `enabledPlugins` and skill names). Split on the first `@`.
- **Each value is a list** of install entries; the first entry is the active install. Code must index `[0]`, not treat the value as a dict.
- `installPath` points into the version-keyed cache dir -- reading a manifest through `installPath` always sees the *published* content for that version, never the dev tree.
