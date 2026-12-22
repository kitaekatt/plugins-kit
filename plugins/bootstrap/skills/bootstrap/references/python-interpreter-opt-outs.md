# Python interpreter variables: opt-outs and PowerShell profiles

## Opting out of project interpreter detection

A project's own layered manifest (`<project>/.claude/bootstrap.json` or
`<project>/.claude/bootstrap.local.json`) may declare `project_python`, with
exactly one accepted value:

    { "project_python": false }

The key is honoured only in those project files. In the user layer
(`~/.claude/bootstrap.json`) it is ignored with a log note, and a terminal
never reads it at the home directory. A terminal (the shell hook,
`bootstrap python`) walks up from its working directory; the first directory
that opts out or holds a venv decides.

This is an opt-OUT, not a way to point `BOOTSTRAP_PROJECT_PYTHON` at a
specific path -- no other value is accepted. Once set, bootstrap stops trying
to detect a project interpreter for that project entirely: no `.venv`
walk-up and no `$VIRTUAL_ENV` check. The per-project record file then holds the
marker `opt_out` instead of an interpreter path, so throttled sessions honour
the opt-out too. As a result
`BOOTSTRAP_PROJECT_PYTHON` is **not set at all** for that project -- not in
the engine, not in a Claude session, not in a terminal -- rather than falling
back to `BOOTSTRAP_PYTHON`'s value. `BOOTSTRAP_PYTHON` itself is unaffected.

Use this when a project manages its own interpreter selection by other means
and bootstrap's detection would be wrong or redundant for it; the project's
own tooling and documented commands are then responsible for choosing an
interpreter without bootstrap's help.

## Opting out of persistence and the shell hook

Two independent opt-outs live under the top-level `interpreter_env` key,
read from the USER layers only (`~/.claude/bootstrap.json` and its profile
chain -- a project layer setting this key is ignored, with a note; per-machine
choices belong in the per-user file, not a committed project manifest):

    {
      "interpreter_env": {
        "persist": true,
        "shell_hook": true
      }
    }

Both default to `true`.

- `persist: false` stops bootstrap from writing `BOOTSTRAP_PYTHON` to shell rc
  files or the Windows registry, and removes a previously written value.
- `shell_hook: false` stops bootstrap from adding the per-directory
  `BOOTSTRAP_PROJECT_PYTHON` hook to shell rc files and PowerShell profiles,
  and removes a previously added line.

Neither opt-out affects the engine's own process-scoped export, the
SessionStart hook's per-session write, or the per-project record file --
those are not persistence in the rc-file/registry sense, and no
`interpreter_env` key controls them (`project_python` above governs
`BOOTSTRAP_PROJECT_PYTHON` there).

## PowerShell profiles: existing profiles only, never created

Bootstrap never creates a PowerShell profile file. If `$PROFILE.CurrentUserAllHosts`
(`profile.ps1`, the only profile file bootstrap checks) does not already exist, `BOOTSTRAP_PROJECT_PYTHON` is not available in that shell's
per-directory hook -- only the registry-persisted `BOOTSTRAP_PYTHON` is. Two
independent reasons: PowerShell 5.1's default `Restricted` execution policy
makes a bootstrap-created profile error on every new window, and a session
running under `BOOTSTRAP_SKIP_REGISTRY`-style isolation must never write to a
real user profile.

To get the per-directory hook, create the profile yourself and allow local
scripts to run. Run these steps once in each PowerShell edition you use (5.1
and 7 have separate profiles), on each machine:

    if (!(Test-Path -Path $PROFILE.CurrentUserAllHosts)) { New-Item -ItemType File -Path $PROFILE.CurrentUserAllHosts -Force }
    Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

The next bootstrap pass adds the dot-source line to that `profile.ps1`. It
skips, with a log note, a profile that is signed, has an unrecognised encoding,
or whose execution policy does not run scripts.
