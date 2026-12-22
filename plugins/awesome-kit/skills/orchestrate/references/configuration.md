# Configuring orchestration policy

The `orchestrate` skill renders its variable policy from configuration. The shipped values
live in [../defaults/orchestration.yaml](../defaults/orchestration.yaml), which is a worked
example. Machine, user, and project files are sparse overrides.

## Two halves

| Half | Keys | What it is |
|---|---|---|
| decision | `resolution`, `lexicon`, `recipient`, `shape`, `routing`, `agent_types`, `effort`, `announce`, `review_overlap` | per-unit policy and its ordered routing rows |
| machine | `backends`, `capacity` | detected tools, launch mechanics, and account-wide usage data |

The decision half renders as numbered blocks in this order: shape, routing, Agent type, effort,
and announcement. Resolution appears above those blocks, and the recipient block, step 0,
appears between them and shape without taking a number. The machine half follows as
`## Dispatch backends` and `## Capacity`.

The decision half is hand-written configuration. `references/lexicon.md` is the consumer-facing
vocabulary reference; it is not a build input. The two policy halves have separate ownership:
routing rows state which model entry to try, while backend records state how a detected harness
is driven.

## Layers

Four layers are merged from lowest to highest precedence:

| Layer | Path | Use for |
|---|---|---|
| shipped | `<plugin>/skills/orchestrate/defaults/orchestration.yaml` | defaults bundled with the plugin |
| machine | `~/.claude/plugins/data/plugins-kit/awesome-kit/orchestration.yaml` | machine-global values, such as observed resource limits |
| user | `~/.claude/config/orchestration.yaml` | this user's policy, across every project |
| project | `<project_root>/.claude/orchestration.yaml` | policy for one repository |

Mappings merge key by key. The record lists `lexicon`, `tests`, `gates`, `pulls`, `items`,
`notes`, `examples`, `backend_notes`, and `backends` merge by `id`; a known id is patched and
an unknown id is appended. A record with `disabled: true` is removed from rendered output.
The `routing` list is a plain list and therefore replaces the value from lower layers in full.
Other lists and scalar values replace outright. Project-layer executable fields are stripped;
the project file cannot select a program for the renderer to execute.

The user layer lives in `~/.claude/config/`, the conventional home for portable user
configuration, so it travels with a config repo. The machine layer lives in the plugin data
directory, which is machine-local by charter. Bootstrap's `manifest-reference.md` describes
the split between the two locations. Use the machine layer for machine-local observations and
machine-specific policy. User and project layers override it when they define the same key. Keep
portable decision-half policy in the user layer; `--explain` notes when the machine file contains
decision-half keys.

Use `--explain` to print layer provenance, detection results, model-discovery notes, routing
notes, and the resolved configuration. Use `--paths` to print the four layer paths.

## Top-level keys

| Key | Type | Meaning |
|---|---|---|
| `schema_version` | int | Schema generation. Shipped configuration uses version `3`. |
| `resolution` | str | Resolution semantics, rendered above the numbered blocks. |
| `lexicon` | list | Controlled vocabulary and glosses. |
| `recipient` | map | Step 0: whether a child session or an agent receives each unit. |
| `shape` | map | Brief-shaping tests and per-machine hole disclosures. |
| `routing` | list | Ordered shape-to-model rows. |
| `agent_types` | map | Agent-tool role guidance. |
| `effort` | map or str | Effort guidance, independent of row matching. |
| `announce` | map | Dispatch announcement form, rule, and examples. |
| `backends` | list | Machine records for detected dispatch tools. |
| `capacity` | map | Account-wide usage reporting. |
| `review_overlap` | map | Review overlap posture; `mode` defaults to `premise-safe`. |

Model usage overrides are user-scoped llm-kit configuration. Use
[`~/.config/llm-kit/model-overrides.yaml`](../../../../llm-kit/references/model-overrides.md)
or set `LLM_KIT_MODEL_OVERRIDES_FILE`; do not put them in `orchestration.yaml`.

## `routing[]`

Must read when writing a routing row, reading a rendered row menu or its status labels, or applying the launch-correction rule: [configuration-routing.md](configuration-routing.md).

## `lexicon[]`

The lexicon is the vocabulary for shape rows and announcements. A term with `kind: skill`
selects a route and renders; a `kind: concept` term explains a choice but does not select a
route. `render: glossed` adds the `gloss` at first occurrence; `render: bare` uses the term as
written. Every glossed term must have a gloss, and bare terms must not.

Prose fields may reference a term as `{term-id}`. The renderer expands it and applies the
first-occurrence gloss. The shape terms in a routing row must resolve to live skill terms.

## `recipient`

`recipient` is step 0 of the rendered decision tree and the single source of the child-session
rule: session-tool detection, the criteria and conditions for giving a unit to a child, the
briefing rules, and the archive rule. `recipient.title` and `recipient.intro` control the
block heading and lead; `recipient.items[]` contains `{id, text}` records rendered as bullets.
The block is printed as `## 0. <title>` and does not advance the block numbering, so `shape`
stays `## 1.`. An item with `disabled: true` or `render_scope: principles-only` is not
rendered; a config without the block renders no step 0. Override an item by id.
[references/parent-sessions.md](parent-sessions.md) points here and restates nothing.

## `shape`

`shape.title` and `shape.intro` control the block heading and lead. `shape.tests[]` contains
`{id, text}` records. `text` may use vocabulary references. A test with
`render_scope: principles-only` stays in the resolved configuration and `--explain` output but
does not consume space in the per-unit artifact. `without_backend` maps a backend id to a
clause shown only when that backend is absent; use it to disclose a real routing hole.

`parallel-development-razor` is the shipped parallelism knob. Override that test record by id
to tune when implementation is split; do not copy the whole `shape.tests` list. The shipped
`[parallel-leaf, known, rule-applying]` row routes each admitted leaf independently. Higher
priority rows keep `unverifiable` or `mutating` leaves on a stronger worker. To use a local
implementation worker, replace the complete `routing` list and put its discovered
llm-kit model-entry id first in that row; keep a second model in the row for machines
where the entry or harness is absent.

## `review_overlap`

`review_overlap.mode` controls whether implementation units may overlap an in-flight review.
The default is `premise-safe`, which preserves the premise-based overlap behavior. Set it to
`strict` when the workflow needs a review gate before implementation units. Both modes still
permit investigation units when their brief meets the selected rule in the rendered policy.

## `agent_types`, `effort`, and `announce`

`agent_types.items[]` contains `{id, name, text}` records rendered as role bullets.

`effort` may contain `title`, `intro`, `backend_notes[]`, `note`, `up_effort_note`,
`raise_when`, and `lower_when`. Backend notes render only when their backend is detected. A
plain string remains renderable as a compact effort block.

`announce` contains `title`, `form`, `rule`, and `examples[]`. The shipped form is:

```
delegating <what> to <target> (<the matched row's shape terms>); recipient: agent (<reason>)
```

The target is the id for a core id and `<harness>/<entry-id>` for a registry entry. The empty
shape uses `(default)`. A choice from a multi-entry row, and every re-selection, is also
announced with the `route:` line the rendered rule gives. Every announcement line, the
`route:` line included, ends with `; recipient: agent (<reason>)` or
`; recipient: child <name> (<criterion>)`, the answer to step 0. Examples may set
`requires_backend: <id>` to disappear when that backend is absent, and `requires_model: <id>`
(or a list) to disappear unless that entry is usable in some row.

Must read when configuring `backends[]` records, detection, Codex `auto_compact`, or `capacity`: [configuration-machine.md](configuration-machine.md).

## Legacy override warning

The renderer warns with **Stale override -- NOT IN FORCE** when the merged configuration
contains one of these retired top-level keys:

`tiers`, `default_tier`, `default_backend`, `backend_selection`, `implementation`,
`pool_economics`, `ladders`, `rungs`, and `backend`.

Those values do not affect schema 3 routing. Port the decision to `routing`; keep vocabulary,
brief shaping, effort, announcement, backend, and capacity concerns in their corresponding
schema-3 sections. The warning names the keys and the override layers involved.
