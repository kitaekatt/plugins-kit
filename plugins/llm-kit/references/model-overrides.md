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
- `reserve` is a number from 0 to 100 (default 0): the percent of usage the user
  prefers to keep available. The file format reference documents how it affects
  pacing, eligibility and rendered labels, including the binding-window rule:
  [User usage overrides](https://github.com/kitaekatt/katsoft-libs/blob/dev/docs/reference/llm-kit-formats.md#user-usage-overrides-llm-kitmodel-overridesv1).
- The Codex-first example above uses `reserve: 40` on Claude. A positive
  measured balance keeps an otherwise eligible Claude entry usable when Codex
  is out of quota. An observed quota or credit halt still blocks that entry.
- No other key is valid. A file that contains `reset_mode` fails to load.

Use `llm-kit models overrides` to inspect the loaded file, its configured
switches, and effective per-entry settings. `llm-kit models describe` and
`llm-kit models seats` apply the policy on each call. Malformed files, and a
`reserve` outside 0 to 100, fail with an error naming the file and invalid field.
