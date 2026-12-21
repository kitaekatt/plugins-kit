# Bootstrap manifest behaviors: lineage notes

Maintainer-only provenance for behaviors documented in
`plugins/bootstrap/skills/bootstrap/references/manifest-reference.md`. That
reference ships to consumers and states each behavior as a current fact; the
origin of each behavior is recorded here, because no consumer needs it.

Several `env.json` behaviors follow, or deliberately depart from, the user's
env-config repository. Each entry below names the manifest-reference section it
annotates.

## `bootstrap.json`

- **Unsupported Linux fails fast** (section "Unsupported Linux fails fast"). The
  `UnsupportedPlatformError` refusal for an unsupported Linux distribution, or a
  host with no readable `/etc/os-release`, is a deliberate, user-ratified
  behavior change.

## `env.json`

- **Hostname resolution** (section "The `machines` registry"). Resolving the
  current host exact-match first, then by the domain-stripped short form, is one
  rule that mirrors terminalcolor-init's precedent.
- **`symlinks`** (section "`symlinks`"). The section implements env-config's
  ConfigLinkManager semantics.
- **`shell_rc` ensure mode** (section "`shell_rc` -- two modes"). The "present
  in every existing rc file" postcondition deliberately tightens env-config's
  weaker grep-any-file check.
- **`shell_rc` carries no PATH lines** (section "`shell_rc` -- two modes"). The
  authoring rule is spec directive 3 of the env.json design.
- **`login_items` missing app** (section "`login_items` -- macOS only"). A
  missing app is a persistent failure; this deviates from env-config, which
  logged a warning and skipped the entry.
- **`env_checks` exit-code grammar** (section "`env_checks` -- the generic
  check/fix contract"). `check` exits 0-or-nonzero only; the old `checks.yaml`
  `exit_0_means` machinery does not carry over.
