# claude-ui-kit

Your status line shows how much context and rate-limit headroom you have
left, in color, before you hit a wall -- plus a skill to customize it.
Ships the **statusline** (the bar at the bottom of the prompt) with
threshold-aware default colors and a `/statusline` skill for customizing it,
and a **per-repo desktop theme** (a background color per repository).
The home for UI tweaks (notifications, output formatting, etc.) in this
marketplace.

## Install

```
/plugin marketplace add kitaekatt/plugins-kit
/plugin install claude-ui-kit
```

## Status line

When the plugin is installed (and no other `statusLine` is already configured), it writes a `statusLine` block into the user-global, TRACKED `~/.claude/settings.json` (shared across every machine that syncs it, not the project or a `.local.json` file) pointing at the bundled script. The command is written machine-independently for exactly this reason -- see `scripts/install_statusline.py` for why. The default shows:

```
📁 dirname  │  ▇ Fable  │  🧠 96%  │  🔋 88%  │  📅 62%
```

All percentages are **capacity remaining** -- higher is better, lower triggers warning colors.

- **▇ model + effort** -- model display name (version stripped: "Fable 5" -> "Fable"), prefixed with a meter glyph for the session's reasoning effort: `▁` low, `▃` medium, `▅` high, `▇` xhigh, `█` max. The glyph is omitted for models without the effort parameter. Hide the whole segment with `STATUSLINE_SHOW_MODEL=0` (env var, see below).
- **🧠 context remaining** -- turns orange at or below 70%, red at or below 30%
- **🔋 5-hour budget remaining** -- turns orange at or below 30%, red at or below 10%
- **📅 7-day budget remaining** -- turns orange at or below 30%, red at or below 10%

If a `<cwd>/.local-data/claude-ui-kit/systemmessage.<keyword>.txt` file exists, the most recently modified one is appended to the line as `💬 <message>` (capped at 20 chars). Plugins write these to surface short alerts; deleting the file clears the alert.

Override thresholds via env vars in `settings.json` (values are in "% remaining" -- colors trigger at-or-below):

```json
{
  "env": {
    "STATUSLINE_CTX_ORANGE_AT": "60",
    "STATUSLINE_CTX_RED_AT": "20"
  }
}
```

The full env-var list: `STATUSLINE_CTX_ORANGE_AT` (default `70`), `STATUSLINE_CTX_RED_AT`
(default `30`), `STATUSLINE_SESS_ORANGE_AT` (default `30`), `STATUSLINE_SESS_RED_AT`
(default `10`), `STATUSLINE_WEEK_ORANGE_AT` (default `30`), `STATUSLINE_WEEK_RED_AT`
(default `10`).

The model + effort segment is on by default; disable it the same way:

```json
{
  "env": {
    "STATUSLINE_SHOW_MODEL": "0"
  }
}
```

## On/off

The plugin's installation is the on/off switch for the whole plugin. To use it, add it to your project or user `bootstrap.json`:

```json
{
  "plugins": [
    {"ref": "plugins-kit:claude-ui-kit", "enabled": true}
  ]
}
```

To opt out, set `"enabled": false` (or just don't list it).

To keep the plugin (and its per-repo themes) but turn the status line off, set `CLAUDE_UI_KIT_STATUSLINE` to `0` in the `env` of `~/.claude/settings.json`. The next bootstrap pass removes claude-ui-kit's `statusLine` from that file and installs nothing; a foreign `statusLine` is left alone. Any other value, or no value, keeps it on. Set it in that shared file, not per machine: turning it off edits the shared file, so machines that disagree would rewrite it back and forth.

## Per-repo desktop theme

In the Claude desktop app, each repository can have its own background color. Set it in either of two files; the project file wins when both set a theme.

User level, `~/.claude/ui-kit.json` (or `$CLAUDE_CONFIG_DIR/ui-kit.json`), keyed by the repository's `owner/name`:

```json
{"repos": {"kitaekatt/plugins-kit": {"theme": {"hue": 240}}}}
```

The key comes from the repo's `origin` remote URL (scp-style, `ssh://` or `https://`, `.git` optional), lowercased, so one entry matches the repo on every machine and in every worktree. A repo with no `origin` remote can only use the project file.

Project level, `.claude/ui-kit.json` committed at the repository root:

```json
{"theme": {"hue": 240}}
```

At session start the plugin's hooks module (`hooks/register.ts`) reads the project file from the session's repository root (for a linked worktree, the main working tree), then the user file, and sets a dark look tinted to the hue. A repo set in neither, a project file with no `theme` (the user entry then applies), or a session outside a repo keeps the app's own look. A malformed file shows a toast naming the fault.

`hue` is in HSL degrees (0 to under 360), the same numbers as `~/.claude/config/terminal-colors.yaml`. Only the hue changes between repos; lightness and saturation are fixed, held at one OKLCH lightness and chroma (`hooks/repo-theme.ts`) so every hue looks equally bright and passes the desktop app's contrast check. The look is dark-only and overrides the app's light/dark setting while it stands. The terminal and editors draw no theme.

The theme is one per session, so a second theme plugin (such as theme-examples) would replace it or be replaced; keep only one installed.

## Conflict avoidance

The bootstrap install script:

- **Surfaces a fix-all failure** (not a silent skip) if you already have any foreign `statusLine` configured in `~/.claude/settings.json`, the project's `.claude/settings.json`, or the project's `.claude/settings.local.json` -- UNLESS that statusLine points at this plugin (then it refreshes the path on upgrade). Answer the prompt to keep your existing statusLine or switch to claude-ui-kit's; the answer is remembered so you are not asked again, and you can always type `replace my status line` later to switch.
- **Stays quiet permanently** if the user customizes via `/statusline` (a marker file in the plugin data dir disables further automatic management).

## Segment API (contributing a cell from another plugin)

Other plugins add a cell to the bar WITHOUT touching `statusLine.command`, by
dropping one `*.txt` or `*.sh` entry into the `segments/` directory in this
plugin's data dir. The full contract (ordering, timeouts, the 120-character
visible cap, and when a cell is absent) is in
`skills/statusline/references/segments.md`, which the `/statusline` skill
loads.

## /statusline skill

Run `/statusline` in any session. The skill reads your active statusline script, summarizes what it displays, and asks if you want to change anything. It only acts on what you ask for -- it won't pitch themes, gradients, or other concepts unless you bring them up.

Example interactions:

- *"Change the context % to a yellow progress bar"* -- done.
- *"Drop the 7-day number"* -- done.
- *"Reset to default"* -- restores the plugin default and clears any customization.

When you customize, the skill copies the script to `~/.claude/statusline.sh` (or `<project>/.claude/statusline.sh` for a project-scoped version) and points settings.json there, so bootstrap won't overwrite your edits.

## Layout

```
claude-ui-kit/
  .claude-plugin/
    plugin.json
  bootstrap.json              # sync_to_data + script entry-point
  hooks/
    hooks.json                # names the hooks module
    register.ts               # session.start: applies the repo's theme (project, then user file)
    repo-theme.ts             # config parsers, precedence, repo key, hue palette (pure)
    make-colors.js, .d.ts     # design-system color builder (copied from plugin-authoring;
                              # one em-dash in an error message made ASCII for the repo rule)
  scripts/
    statusline.sh             # the default status line script (synced to data dir)
    install_statusline.py     # bootstrap script: writes settings.json conditionally
  skills/
    statusline/
      SKILL.md                # /statusline skill definition
      references/
        components.md         # what data the script can read
        styling.md            # ANSI palettes, progress bars, gradients, themes
        segments.md           # segment API: contributed cells and their contract
```
