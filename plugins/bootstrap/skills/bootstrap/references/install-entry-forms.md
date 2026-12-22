# Structured managers vs opaque command strings

For the `install` block, prefer the **structured manager object** over an opaque
command string:

- A **plain package** -- anything installed by naming it to Scoop, Homebrew, or
  apt, the only managers with a structured form -- gets the structured form: `{"scoop": "bucket/pkg"}`, `{"brew": "formula"}` /
  `{"brew": {"cask": "..."}}`, `{"apt": "pkg"}`. Structured entries get uniform
  detection, uniform elevation handling, and one obvious spelling -- the "one
  correct way" for the common case.
- An **opaque command string** is for installs with no structured form:
  curl-pipe installers, other package managers (`npm install -g ...`,
  `winget install ...`), `tic` terminfo compilation, a distro's deb-repo setup. When such a command needs
  privileges, spell it as `{"command": "...", "elevated": true}` so it routes
  through the elevation queue instead of being attempted in the non-interactive
  hook. A bare string is `{"command": "...", "elevated": false}`.

The rule of thumb: if you would tell a person "install package X" from
Scoop, Homebrew, or apt, it's a structured manager entry; if you would hand them a command to paste, it's a
`command` string (with `elevated` set when it needs root/admin). Do not add
version pinning or upgrade fields to the manager backends -- pinning is the
`download` block's job, and presence (not version) is what bootstrap checks for
manager-backed tools.

Search when you need the exact forms, precedence, or elevation mechanics: see the per-OS `install` methods section of [manifest-reference.md](manifest-reference.md).
