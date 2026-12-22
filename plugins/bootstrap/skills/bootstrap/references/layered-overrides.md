# User overrides

Anything in this contract is overridable through the layered `bootstrap.json` hierarchy (priorities: project `bootstrap.local.json` > project `bootstrap.json` > `~/.claude/bootstrap.local.json` > `~/.claude/bootstrap.json` > plugin manifest). Tool entries with the same `name` deep-merge across layers, so users can pin individual fields without restating the whole entry.

Common override patterns:

**Point at a personal or internal mirror.** Useful when GitHub is blocked, throttled, or you keep an audited copy of release artifacts inside your network.

```json
{
  "tools": [{
    "name": "jq",
    "download": {
      "ubuntu-amd64": {"url": "https://my-mirror.internal/jq/1.8.1/jq-linux-amd64"}
    }
  }]
}
```

The plugin's sha256 is preserved; only the URL changes. (If your mirror serves a re-hashed copy, override the `sha256` field too.)

**Force a specific version.** Pin to an older release for reproducibility or to dodge a regression. Override both `url` and `sha256` for the affected `os-arch` keys.

**Disable a download and use the system install.** Drop the recipe by overriding `download` to `{}`; the engine falls through to the `install` block. Or override `installPath` to point at where your system install lives.

```json
{ "tools": [{ "name": "gh", "download": {} }] }
```

**Add a new arch the upstream didn't ship.** If you build an arm64 Linux binary yourself, add it without disturbing the upstream amd64 entry:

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
- The override mechanism is the SAME mechanism that lets plugins layer onto bootstrap and projects layer onto users. There's nothing tool-specific about it.
