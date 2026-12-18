# Model usage overrides

The user-scoped model usage policy lives at `~/.config/llm-kit/model-overrides.yaml`.
When `XDG_CONFIG_HOME` is set to an absolute path, llm-kit uses
`$XDG_CONFIG_HOME/llm-kit/model-overrides.yaml` instead. Set
`LLM_KIT_MODEL_OVERRIDES_FILE` to select an explicit file.

The file uses schema version 1. Harness settings apply to every entry on that
harness; an entry's model setting replaces the harness setting field by field.

```yaml
schema_version: 1
harnesses:
  claude:
    reserve: 40
models:
  luna:
    reserve: 0
  opus:
    disabled: true
```

- `disabled: true` excludes an entry from routing and consult seats. llm-kit
  reports it as disabled and never selects it.
- `reserve` is a number from 0 to 100 (default 0): the percent of every usage
  window preferred for the user. llm-kit subtracts it from the entry's
  remaining share in each window (five-hour, weekly, per-model) for pace, and
  the window closest to running out after the reserve binds. At 0 nothing
  changes. A paced entry with actual quota at or below its reserve stays usable
  and ranks after every usable entry above its reserve; for example, it renders
  `20% left, below 40% reserve: preferred last`. Only an actually empty pool is
  unusable. Unpaced entries (no usage pool: local models, metered or API-key
  Claude) ignore it; a Claude entry on a subscription login is paced. llm-kit
  shows both numbers above the reserve, for example
  `80% left (40% reserved), 65% of window   pace 62%`. With a 40 reserve on
  Claude, a Claude entry at 100% of a fresh window reads 60% (pace 60%), so a
  Codex entry at 100% ranks first. An observed dispatch halt still blocks the
  entry.
- No other key is valid. A file that contains `reset_mode` fails to load.

Use `llm-kit models overrides` to inspect the loaded file, its configured
switches, and effective per-entry settings. `llm-kit models describe` and
`llm-kit models seats` apply the policy on each call. Malformed files, and a
`reserve` outside 0 to 100, fail with an error naming the file and invalid field.
