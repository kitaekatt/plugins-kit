#### Declarative reload policy (proposed, unimplemented)

`_reload_advice` *infers* restart-vs-reload from whether the plugin registers a `SessionStart` hook (`_plugin_ships_sessionstart_hook`). A more accurate, author-controlled version is for each plugin to **declare** its reload class in `plugin.json` (the universal manifest the engine already reads):

```json
"reloadPolicy": "restart" | "reload" | "none"
```

- `restart` -- the plugin registers a `SessionStart` hook, or has another surface that `/reload-plugins` cannot make live; changes need a full restart (and an IDE restart when Claude runs in one).
- `reload` -- only skills, commands or event hooks; `/reload-plugins` suffices.
- `none` -- pure library/data (e.g. a `shared_libs` owner) consumed by freshly-spawned subprocesses; nothing Claude Code holds needs reloading.

`_reload_advice` would prefer this field and **fall back to hook-inference when absent** (so the convention is opt-in and backward compatible). It would also unlock safely nagging on *updates* (not just installs): a plugin that declares `restart` can warrant a nag when its hooks may be stale, while `none`/`reload` plugins stay quiet. The "shape of changes -> required action" taxonomy authors use to choose a policy is in the "Practical rule" section of the lifecycle reference. The hook-inference default is in effect.

Must read when choosing a policy: [plugin-reload-lifecycle.md](../../../plugins/bootstrap/skills/bootstrap/references/plugin-reload-lifecycle.md), "Practical rule".
