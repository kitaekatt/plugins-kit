# CLAUDE.md -- hue-kit plugin

Guidance for an AI agent working in this plugin. hue-kit models Philips Hue
scenes with the **LAYERED** (painter's-algorithm) model and syncs them with a
bridge. A user may say **"set this up on my bridge"** or **"make Reading
warmer"** -- this file says how. `skills/hue-domain/references/scene-layers.md`
is the full model + verb spec (and `hue-bridge-basics.md` beside it the CLIP v2
fundamentals);
`README.md` is the human quickstart.

Should read for the layered scene model or when locating a hue-kit script, shim or example file: [docs/agent-guide.md](docs/agent-guide.md) (What this is, Layout).

Should read when mapping a hue-kit verb to its scene-layers.py flag or runner: [docs/agent-guide.md](docs/agent-guide.md) (The CLI).

Never commit a user's Hue key. Should read when setting up the bridge connection: [docs/agent-guide.md](docs/agent-guide.md) (First: environment).

## The default entry point: `hue-kit start`

Run `hue-kit start` first for any opening request that names no operation, and branch on its last line, `hue-kit-verdict: <state>`. The eight states and each `do:` are in the domain skill's `default_flow.verdicts` (per-state notes: [docs/agent-guide.md](docs/agent-guide.md), The default entry point). Only `first-run` (both working files absent) writes without asking; every other state writes at most a missing `bridge-fingerprint.txt` baseline.

`export` re-baselines `bridge-fingerprint.txt`; keep that coupling. `groups` refuses to overwrite a registry without `--force`; never pass `--force` for the user, because a changed vocabulary is a conversation (scene-layers.md, "Sync").

## Making scene changes from a conversation

The domain skill's "When to invoke" and `behavioral_guardrails`
(`skills/hue-domain/SKILL.md`) own the operating loop for a conversational
change (edit YAML -> validate -> apply); follow that rather
than re-deriving it here.

## Safety rules

- **Only `apply --yes` writes to the bridge.** Everything else is read-only.
  Always dry-run and show the diff before `--yes`.
- Scene edits change *definitions* only -- visible on the scene's next
  activation, nothing actuates live.
- `apply` writes per-scene JSON backups to `tmp/scene-backup-*-layered-*.json`
  under the working dir (default: the plugin data dir) -- the revert path.
- Colour is **xy-authoritative**; do not hand-edit the `# hsl(...)` annotations
  expecting them to take effect -- edit `xy`.
- A scene light stored on:true, brightness:0 is dark; keep _effectively_off() and the analyzer agreeing. Must read when changing darkness handling: [docs/agent-guide.md](docs/agent-guide.md) (Dark lights).

Do not rename scene-meta-groups.py or scene-layers.py without updating the importlib loader; bootstrap_guard.py is vendored (plugins/CLAUDE.md). Must read when renaming a script or editing a vendored file: [docs/agent-guide.md](docs/agent-guide.md) (Maintenance notes).
