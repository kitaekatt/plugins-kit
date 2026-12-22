# Configuring orchestration machine records

The machine half (`backends[]` and `capacity`) of [configuration.md](configuration.md).

## `backends[]`

Backend records describe detected tools. An available record renders its name, detection note,
capabilities, model entries for its harness, existing command text, dispatch prose, and
gotchas. A record that fails detection is omitted from the artifact; `--explain` reports its
reason. A `backends[]` record is a routing target only when it yields drivable mechanics: an
adapter-rendered command, a record `command`, or dispatch prose. Registry models resolve in
routing rows only when their active harness record meets that condition (see
[configuration-routing.md](configuration-routing.md)). Request-only records can carry `selection`, which tells the reader to use that backend
only when the stated condition holds. The renderer leaves these backends out of automatic
routing menus and consult seats. Apply the selection condition before choosing one explicitly.

Recognized capability keys, in display order, are:

`isolation`, `effort`, `network`, `concurrency`, and `returns`.

Codex dispatch also reads `backends[codex].auto_compact` from the merged policy:

```yaml
backends:
- id: codex
  auto_compact:
    token_limit: 400000 # positive integer, or null to disable compaction flags
    scope: body_after_prefix
```

The shipped defaults set `token_limit` to `400000` and `scope` to
`body_after_prefix`. Accepted scope values are `total` and `body_after_prefix`.
Each layer validates the keys it sets while loading; an invalid value fails at
load and names the layer and file that contain it. Override either field sparsely in the
machine, user, or project layer. Because `backends` merges by `id` and mappings
merge by key, a layer can set only `backends: [{id: codex, auto_compact: {token_limit: 150000}}]`.
The merged policy must contain `token_limit`, and must contain `scope` whenever
the token limit is not null; a missing value names the shipped defaults file.
Setting `token_limit: null` emits neither Codex `-c` compaction setting.

Quote `yes` and `no` in YAML when a string is intended. `command` is existing machine-half
text. The routing configuration does not author or duplicate it.

Detection rules include:

```yaml
detect: {always: true}
detect: {command: [codex, --version]}
detect: {path: "~/bin/my-runner"}
```

Command detection is fail-closed and resolves bare commands through `PATHEXT` on Windows.
A `detect` mapping must name `always`, `command`, or `path`; an unrecognized mapping fails
closed and omits the backend.

`llm_kit` is the `katsoft-llm-kit` package in awesome-kit's venv, so the install pins its
release range and the renderer probes only for its absence. The renderer reads no Codex
catalogue: a Codex entry that names a model family renders without a model id, and
`dispatch.py` resolves it when a unit is launched. When it is not importable
(for example the script ran outside the venv), registry entries drop from every row and
their model section is removed; the Agent-tool core ids still render, and a row left with no
core id renders the floor.

Consult seats use a separate degradation ladder: no `llm-kit` -> no section; entries without tier
or family are listed as `unclassified`, never `BESIDE`; nothing reachable ->
`none reachable -- decide and say so`. When the library is absent and `--self` was given, the
section is omitted and the rendered policy says so under **Degraded render**; `--explain` also
reports why it was skipped. Without `--self` the section is omitted with no note in the policy.
The backends list claims to be complete, so a missing registry is disclosed there too.

## `capacity`

| Field | Meaning |
|---|---|
| `source` | `auto` reads Claude's live weekly pool through llm-kit; `none` disables reporting. |
| `thresholds.warn_remaining_pct` | Remaining percentage at which a window is `low`. |
| `thresholds.critical_remaining_pct` | Remaining percentage at which a window is `CRITICAL`. |

The renderer reports the binding remaining percentage, window, and source returned by llm-kit.
The `NO_DATA` state includes llm-kit's error text and has no percentage. The reading is
account-wide, not per-model usage. `capacity.source: command`, `capacity.snapshot_path`,
`capacity.max_age_minutes`, and `capacity.command` are retired and ignored. The former
`capacity.tier_overrides` field also has no routing consumer and is retired.
