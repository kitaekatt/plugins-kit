# User overrides

Overrides go in the four layered files (priority: project `bootstrap.local.json` > project `bootstrap.json` > `~/.claude/bootstrap.local.json` > `~/.claude/bootstrap.json`). These four deep-merge with each other, so tool entries with the same `name` merge across them. A plugin's own `bootstrap.json` is processed separately and is never merged with them.

When a layer and a plugin declare the same tool, the layered entry runs first and the plugin's entry runs later in the plugin pass. Each one looks for the tool (its `installPath`, its `check` command, then PATH) and installs only when that finds nothing. So a tool that the layered entry installs is found by the plugin's entry, and the plugin's recipe does not run. If the layered entry fails, it reports the failure and the plugin's entry still runs its own recipe. An entry for a plugin's tool must therefore be complete: `name` plus every field its install needs (a download needs both `url` and `sha256`). Put an entry that only some machines can fulfil in their `bootstrap.local.json`.

Common override patterns:

**Point at a personal or internal mirror.** Useful when GitHub is blocked, throttled, or you keep an audited copy of release artifacts inside your network.

```json
{
  "tools": [{
    "name": "jq",
    "download": {
      "ubuntu-amd64": {"url": "https://my-mirror.internal/jq/1.8.1/jq-linux-amd64", "sha256": "..."}
    }
  }]
}
```

Give the `sha256` too: copy it from the plugin's `bootstrap.json`, or use your copy's hash if your mirror re-hashes.

**Force a specific version.** Pin to an older release for reproducibility or to dodge a regression. Declare `url` and `sha256` for the affected `os-arch` keys. Bootstrap compares no versions, so remove an installed copy first.

**Use the system install.** An install on PATH needs no entry: the plugin's entry finds it. For one elsewhere, declare `name` and `installPath`; bootstrap links that directory onto PATH. An empty object or `null` does not remove a download recipe declared in a lower layer.

**Add a new arch the upstream didn't ship.** If you build an arm64 Linux binary yourself, declare it on that machine. The plugin's amd64 recipe is unaffected:

```json
{
  "tools": [{
    "name": "jq",
    "download": {
      "ubuntu-arm64": {"url": "https://my-builds.internal/jq-arm64", "sha256": "..."}
    }
  }]
}
```

Things to know:

- The merge is recursive on dicts. `tools[name=X]` is a dict; `tools[name=X].download` is a dict; `tools[name=X].download.<os-arch>` is a dict -- all deep-merge. A list nested inside a dict (e.g. `venv.check_imports`) is replaced by the higher layer's list, so restate the whole list; the one exception is `project_venv.shared_lib_imports`, which is unioned.
- `bootstrap.local.json` is the per-machine layer, the right place for a personal mirror URL. Bootstrap adds a Git exclusion for the project file only when a `bootstrap profile` command writes it; if you create it by hand, confirm it is ignored with `git check-ignore .claude/bootstrap.local.json` before you put anything private in it.
- Merging applies between the four layers only; it never reaches a plugin's manifest.
