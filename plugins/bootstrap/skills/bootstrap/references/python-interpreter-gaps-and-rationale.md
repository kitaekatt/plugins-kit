# Python interpreter variables: gaps and rationale

## Gaps not covered

- **zsh on Linux, and login-only bash interpreter exports.** Interpreter
  variables and the per-directory hook still target `~/.bashrc` everywhere
  and `~/.zshrc` on macOS. A Linux zsh user, or a Bash setup that reads only a
  login profile, gets neither interpreter name in a fresh terminal. Declared
  `path_entries` are separate: macOS Bash login files receive their guarded
  PATH blocks, while Linux login-only Bash remains unsupported. Add the hook
  line by hand, once, to whichever file that shell actually sources:

      [ -f "$HOME/.claude/plugins/data/plugins-kit/bootstrap/shell/project-python.sh" ] && . "$HOME/.claude/plugins/data/plugins-kit/bootstrap/shell/project-python.sh"

- **pwsh on macOS/Linux.** Profile writes are Windows-only; neither name is
  set in a cross-platform PowerShell terminal outside Windows.
- **A Bash tool call that `cd`s to a different project, inside one Claude
  session.** The names the SessionStart hook wrote for the session's starting
  project stay in effect after a `cd` -- they are not re-resolved per
  directory change inside a single session. The gap is solvable: Claude
  Code fires a `CwdChanged` hook on a Bash-tool `cd`, and the environment file
  that hook writes is sourced after the SessionStart file, so it can replace
  the session's value. Bootstrap registers no `CwdChanged` hook, so the gap
  stands.

## Why not `${python}`

Bootstrap manifests support `${plugin_root}`, `${data_dir}`, and similar
variable substitution (see manifest-reference.md, "Variable Expansion"), but
there is no `${python}` among them and there will not be one. A `tools[].check`
/ `install` command and an `env.json` `env_checks[].check` / `fix` command are
opaque shell strings the engine hands to `bash -c` unsubstituted -- manifest
variable expansion never reaches them. `BOOTSTRAP_PYTHON` and
`BOOTSTRAP_PROJECT_PYTHON` are ordinary environment variables instead, visible
to any command the shell runs, with no substitution step required.

## Why the SessionStart hook writes the session block

Most sessions do not get a full engine pass. A session throttled by the
per-project cooldown runs only the engine's always lane (`cadence: always`
entries), and a repeated session id, such as a resume, exits before the engine
starts; a registry change or a pending alert bypasses both gates. If only a full
pass exported the names, a Bash tool call in such a session could run without
them. The
SessionStart hook prelude therefore computes both names itself -- the
deterministic path for `BOOTSTRAP_PYTHON`, the normative resolution rule
(an opt-out, `$VIRTUAL_ENV`, the per-project record, the `.venv` walk-up,
then the deterministic path) for `BOOTSTRAP_PROJECT_PYTHON`, writing no
project line for an opted-out project -- and writes whichever names are still absent from
the session's environment file, before any skip gate runs. A full pass that
does run afterwards writes its own, verified values; the prelude never
overwrites a name that is already set, so the engine's answer always wins
when there is one.
