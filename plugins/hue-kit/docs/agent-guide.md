# hue-kit agent guide

Detail moved out of the plugin's `CLAUDE.md`, which points here. Paths are
relative to the plugin root (`plugins/hue-kit/`).

## What this is

A scene = a default of OFF plus an ordered stack of **layers**, each painting one
**meta-group** (a named light-subset) a colour + brightness; the **topmost**
layer covering a light wins. A lower layer's group may be a superset that higher
layers overpaint, so complement groups vanish. A solver computes the certified
minimum vocabulary size, then emits the lowest-overlap family within one group
of it -- extra group only when it buys a family that maps more cleanly onto the
home's natural structure.

## Layout

- `scripts/scene-layers.py` -- THE tool: the solver + the bi-directional sync
  (export / validate / apply). Driven via the CLI below.
- `scripts/scene-meta-groups.py` -- a READ-ONLY primitives library imported by
  scene-layers.py (bridge I/O, colour math). Not run directly.
- `scripts/hue_kit_cli.py` -- the `hue-kit` verb front-end (discover / pair /
  start / report / groups / export / validate / apply / init).
  Re-execs under the plugin venv via `bootstrap_guard.py` (vendored,
  stdlib-only; canonical in bootstrap's `bootstrap_lib/`).
- `bin/hue-kit`, `bin/hue-kit.cmd` -- Claude Code adds an enabled plugin's
  `bin/` to the Bash tool's PATH, so `hue-kit <verb>` works directly. That
  PATH entry is injected by Claude Code per session and is keyed to the
  installed version, so a bare `hue-kit` resolves in a Claude Code session with
  this plugin enabled; elsewhere run the shim by its path in the plugin's install
  directory. The CLI and `scene-layers.py` both re-exec under the plugin venv.
- `examples/scene-groups.yaml`, `examples/scene-designs.yaml` -- the author's
  home (42 lights, 12 scenes). **Example data**; a user copies it via
  `hue-kit init`.

## The CLI

`hue-kit <verb>` (from PATH in a Claude Code session with this plugin enabled).
Working files default to the plugin data dir (`--dir PATH` relocates them; scene-layers.md, "The two config files").
Verbs map to scene-layers.py flags:
`report` (default report), `groups` (`--export-groups`), `export`
(`--export-designs`), `validate` (`--validate-design`),
`apply [--yes]` (`--apply`).
`start` and `export` compose several scene-layers runs (`export` = `--export-designs` then `--fingerprint`), so they run them as SUBPROCESSES (`_call_scene_layers`). report / groups / validate / apply use the `os.execve` runner (`_run_scene_layers`), which never returns. On Windows that runner also spawns and waits.

## First: environment

The bridge connection comes from `hue-kit discover` (caches the IP) and `hue-kit pair` (stores the key in the plugin data dir); README "Point it at your bridge". `HUE_BRIDGE_IP`, `HUE_APP_KEY` and `HUE_KEY_FILE` override them. With no override, the IP resolves from env, then the cache, then auto-discovery (`_resolve_bridge_ip`), and the key from `HUE_APP_KEY`, then `HUE_KEY_FILE`, then the paired key. Never commit a user's key.

## The default entry point: `hue-kit start`

**Run this first for any opening request that does not already name an
operation** -- including a bare skill invocation. It replaces hand-running the
setup chain, and it decides among eight verdict states rather than making you
infer them (the domain skill's `default_flow.verdicts` is the full list with a
`do:` for each). It prints `hue-kit-verdict: <state>` as its last line; branch
on that.

- `first-run` -- nothing existed, so it built `scene-groups.yaml` +
  `scene-designs.yaml`. This is the ONLY
  state that writes without asking, and it requires BOTH working files to be
  absent -- with one present the verdict is `incomplete` and nothing is
  written. Report it and
  stop: the placeholder group names (`G1..`) are a working default, and asking
  the user to name them at setup -- or proposing names -- hands them a question
  their data cannot answer (see the naming guardrail in the domain skill).
- `clean` -- bridge matches the local design. Ask whether to change a scene.
- `changed` -- they disagree, in SHAPE (light/zone/scene added, removed, or
  renamed -- caught by the stored fingerprint) or in COLOUR (caught by
  `validate`). **No YAML and no scene data is written** -- it may establish a
  missing `bridge-fingerprint.txt` baseline, and nothing else. Surface what
  differs and ask which way to
  sync: a diff cannot distinguish "the bridge moved" from "the YAML holds
  unapplied edits", and pulling vs pushing destroys opposite work. `hue-kit
  start --accept` re-baselines a reviewed shape change without touching YAML.
- `incomplete` -- exactly one of `scene-groups.yaml` / `scene-designs.yaml`
  exists, so this is neither a first run nor an established workdir.
  **Nothing is written**, and no export runs. The command's own diagnostic
  names the missing file and the way forward; relay it (the domain skill's
  `default_flow.verdicts` carries the `do:`).
- `validate-failed` -- the comparison itself failed; fix the diagnostic, do
  not treat it as drift to sync (see the domain skill).
- `bridge-unreachable`, `setup-failed`, `accepted` -- see the
  domain skill for each.

`bridge-fingerprint.txt` in the working dir stores the bridge's shape (lights,
zone membership, scene names). `export` re-baselines it -- that is what closes
the loop after a shape change, so do not remove that coupling.

### Setting it up manually (what `start` automates)

1. `hue-kit report` -- read-only; confirms the bridge is reachable and prints the
   solved group family (certified minimum, or one group more when that buys a
   better-structured family) + each scene as a layer stack.
2. `hue-kit groups` -- writes a starter `scene-groups.yaml` with suggested names
   (zone-derived where a group maps onto whole zones, else `G1..`; the whole
   home is `ALL`). Leave them; rename only when the USER asks (optionally
   adding a `templates:` block naming each stack sequence).
3. `hue-kit export` -- materialises `scene-designs.yaml` from their live scene
   colours + the registry. Verifies the family expresses AND bakes every scene.

`groups` refuses to overwrite an existing `scene-groups.yaml` -- it writes
placeholder names and would destroy the user's renames -- unless `--force` is
given. A changed group vocabulary is a conversation, not a regeneration; do
not pass `--force` to "refresh" a registry on the user's behalf.

## Dark lights

- A dark light may be stored as `on: true, brightness: 0` rather than
  `on: false` (the Hue app writes some scenes this way). `_effectively_off()`
  in scene-layers.py treats both as off, which is what lets `export` ->
  `validate` round-trip cleanly. Before that guard existed, such a scene
  reported the same discrepancies on every run and no amount of `apply` could
  silence it. Keep the analyzer and the diff agreeing on what "dark" means.
- After changing scenes, re-run `hue-kit report` to inspect the solver output.

## Maintenance notes

- `scene-meta-groups.py` is loaded by PATH (via `importlib`), so its hyphenated
  filename is intentional -- do not rename it or scene-layers.py without updating
  the loader.
- `bootstrap_guard.py` here is a **vendored** byte-for-byte copy; edit the
  canonical and re-vendor, never this copy directly -- see "bootstrap_guard.py
  is vendored byte-for-byte" in this repo's `plugins/CLAUDE.md`.
- The example YAML is the author's home. Treat it
  as a worked example, not this plugin's own config.
