# Dispatch cache

`skills/orchestrate/scripts/dispatch.py` stores each request and response in a
cache entry. Run it with the bootstrap interpreter; the script re-execs into
the plugin venv:

```sh
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${AWESOME_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/orchestrate/scripts/dispatch.py" --list
```

A dispatch names its model with
`--model <entry-id>`: the routing row's chosen id (for example `sol`), whose
llm-kit registry entry must have harness `codex`. The script resolves
it to a concrete model id when it dispatches: a shipped entry names a model
family (`sol`), and the model is the newest member of that family the active
Codex CLI's model catalogue lists, read in the dispatch's `--cwd`; an entry
that names an exact id runs that id. When `--effort` is omitted the effort is
the entry's own, else `high`; it is checked against the chosen model's
catalogue menu, and nothing is lowered. A model that cannot be resolved (no
Codex login, a stale or unverified catalogue, no listed member of the family)
or an effort the model does not accept refuses the dispatch (exit 3) with the
reason. The rendered command carries no `-m` for a family entry, because the
rendering reads no catalogue. There is no default model. Without llm-kit the script refuses
(exit 3) and names the plugin to install or update. Its first printed line is the entry
directory handle, prefixed
`CACHE HIT ` when served from cache; the finished run then prints the
`result.md` path. A matching brief, model, effort, sandbox, `--no-commit`
setting, auto-compact limit and scope, absolute cwd, and sorted absolute
add-dirs reuses a non-empty result; `--no-cache` forces a new run. A hit is judged by `result.md` alone -- codex exits 0 on silent failure,
so the -o file, not the exit code, decides whether a cached run counts as a
hit -- but the recorded exit code IS replayed as the cache hit's return
value, so a recorded nonzero exit is not replayed as success. A silent failure
recorded at exit 0, or an interrupted run with no recorded exit code, still
replays as 0: verify the result and the diff.
Entries are swept after the configured TTL, which defaults to seven days.

## Sandbox preflight

Before a launch (not on a cache hit or `--print-only`), dispatch.py runs
`codex sandbox` with the launch's codex binary, its `-c` pairs and
`-c sandbox_mode="<--sandbox>"`. The probe creates and deletes a temporary
file in each root the unit needs: the `-C` root, each `--add-dir`, and, when
the `-C` root is in a git work tree, the git dir and the git common dir that
a commit writes. If one write fails, dispatch.py exits 4, names each blocked
path, and launches nothing. The fix is a writable root in the
bootstrap-managed Codex config (`sandbox_workspace_write.writable_roots`),
never a hand-added per-call flag. A Windows `--no-commit` launch drops those
roots: there, fix the blocked folder's permissions instead.

Measured on codex-cli 0.172.0, macOS: the probe and a real `codex exec` unit
gave the same result for each path. Codex keeps a linked worktree's own git
dir (`<main>/.git/worktrees/<id>`) read-only, even when the main `.git` is a
writable root. Only that exact directory as a root opens it.
A `--sandbox read-only` dispatch skips the preflight: the unit writes nothing,
and on Windows the probe under the read-only sandbox hangs. Each preflight
subprocess is bounded at 60 seconds (a normal probe takes about 0.2 seconds); on
expiry dispatch.py kills the whole process tree, exits 4, and names the command
and the timeout.
`--no-commit` skips the git-dir and git-common-dir write checks (the `-C`
root and every `--add-dir` are still checked). On Windows it also passes
`-c sandbox_workspace_write.writable_roots=[]` to the probe and the unit: the
config's roots are dropped, because large ones stall the sandbox before the
unit runs a command. Other platforms keep them. `--list` accepts `--cwd` to
resolve the same cache dir a dispatch from that directory used (its own cwd
otherwise). After a restart, `--list` prints one
line per entry containing its timestamp, label, model, exit code, result
size, absolute entry directory, and absolute `result.md` path, so either
handle can be recovered from the listing.
