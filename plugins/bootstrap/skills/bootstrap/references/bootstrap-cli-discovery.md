# Engine and data discovery

`BOOTSTRAP_PLUGIN_ROOT` selects an explicit engine tree. Otherwise discovery
prefers the highest cached bootstrap version, with the marketplace clone as
fallback. Version components sort numerically.

Data directories are discovered under
`${CLAUDE_BOOTSTRAP_DATA_ROOT:-~/.claude/plugins/data}`. With multiple marketplaces,
`run` requires `BOOTSTRAP_MARKETPLACE` to choose its engine/data context. Bare status can
report all marketplaces. Reset acts on all marketplaces unless scoped by the
environment.

The SessionStart hook installs the shell shim into `~/.local/bin/bootstrap`.
The shim resolves an existing interpreter and delegates to `bootstrap_cli.py`.
`run` and `profile set` launch `engine/bootstrap_engine.py` under
`BOOTSTRAP_PYTHON` (else the CLI's own interpreter) -- the same entry
`codex-hook` launches -- adding `--console --project-key _global_
--exit-status`. `codex-hook` passes neither `--console` nor `--exit-status`,
and passes an empty `--project-key`, so the engine keys the interpreter record
by the project directory. Without
Python, let Claude's normal lifecycle provision it first. Reset remains
available without Python through its shell delegate.

On Windows the hook also writes `bootstrap.cmd`, `bootstrap-reset-cooldown.cmd`
and `env-reset-cooldown.cmd` beside the extensionless levers. cmd.exe cannot
run an extensionless bash script, and Windows PowerShell 5.1 resolves one but
does not run it: the command returns at once with no output. Both shells run
the `.cmd` instead. It starts the lever under the Git for Windows bash that the
hook ran under, by absolute path, so it never reaches WSL's `System32\bash.exe`.
It forwards all arguments and the exit code. If that bash has moved, the `.cmd`
exits 127 with a message, and the next session start rewrites it. There is no
`.ps1` twin: PowerShell prefers a `.ps1`, and the default Restricted execution
policy refuses it. Source: `hooks/sessionstart/lever-cmd-shim.sh`.
