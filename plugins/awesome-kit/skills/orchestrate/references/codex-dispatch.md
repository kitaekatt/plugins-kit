# Codex dispatch mechanics

The exact flags, command shape, and traps for launching a unit on the Codex
CLI backend. Load this when you have already CHOSEN Codex and are composing
the launch -- the rendered policy carries the summary; this carries the detail.

Rendered policy: `scripts/orchestration_guidance.py`. Backend record and the
one-line command: [defaults/orchestration.yaml](../defaults/orchestration.yaml), `backends[id: codex]`.
Command source: `llm_kit.adapters.codex_command.build_codex_exec_argv`, which
both dispatch.py and the policy renderer call directly. It builds argv only.
Should read when adding the launch's stream redirects: [codex-flag-catalog.md](codex-flag-catalog.md).

## One way to launch

Rule: launch every Codex unit that orchestrate dispatches through `scripts/dispatch.py`
([codex-dispatch-cache.md](codex-dispatch-cache.md) "Dispatch cache"). Never write a `codex exec` command by hand, outside the two
exceptions below. The command shapes in this file explain what dispatch.py runs; they are not a recipe.

Tools with their own launcher are outside this rule: skills-kit's md-domain
lanes (`run_lane.py`) and llm-kit's Codex completion backend
(`CodexCliBackend`). Two units need an option dispatch.py does not have, so
write their command by hand: `-s danger-full-access` (only with the user's
explicit sign-off for that unit) and a custom model provider
([codex-custom-providers.md](codex-custom-providers.md)).

Hand-written commands caused two failures on 2026-12-01. A unit run with
`-s read-only` could not write SQLite temporary files. A unit launched
before the main checkout's `.git` was a writable root could not commit.

Permissions come from the bootstrap-managed Codex config
(`sandbox_workspace_write.writable_roots`); no one adds a per-call flag by
hand. On Windows, a `--no-commit` launch drops the config roots, so only `-C`
and each `--add-dir` are writable.
Before each workspace-write launch that is not a cache hit, dispatch.py runs a
sandbox preflight ([codex-dispatch-cache.md](codex-dispatch-cache.md) "Sandbox
preflight"). It refuses the launch when a root the unit needs is not
writable. A Codex unit does not commit by default: dispatch with `--no-commit`
and say in the brief, "do not commit; the orchestrator commits". Only a
repository that lists its `.git` paths as writable roots (Afterplay's
`codex-sandbox-roots`) may let a unit commit.

Should read when deciding whether a unit needs the Codex harness rather than a completions call: [codex-harness-fit.md](codex-harness-fit.md).

## Absolute paths, always

Every path you hand codex -- `-C`, `--add-dir`, `-o` -- is ABSOLUTE. This is a
hard rule, not a style preference. A relative `-C` combined with `--add-dir`
voids the entire writable-root set: every write fails, including writes inside
the root itself. The measured 2x2:

  relative -C, no --add-dir      writes inside the root succeed
  relative -C, --add-dir TEMP    ALL writes fail, root included
  absolute -C, --add-dir any     works, including the add-dir target

And pass `-C` explicitly rather than relying on the process cwd: a `cd` inside a
backgrounded Bash call does not persist.

Must read when composing a launch on Windows (split writable root refusal): [codex-windows-path-casing.md](codex-windows-path-casing.md).

## The one invocation

The backend record's one-line command is:

  codex exec -s workspace-write -c 'windows.sandbox="unelevated"' -c 'sandbox_workspace_write.network_access=true' -c model_auto_compact_token_limit=400000 -c 'model_auto_compact_token_limit_scope="body_after_prefix"' -C <ABSOLUTE root> --add-dir <ABSOLUTE session scratchpad> --skip-git-repo-check --color never -o <ABSOLUTE result file> -

Should read when you need why each flag of the command is present or a per-unit knob: [codex-flag-catalog.md](codex-flag-catalog.md).

## Exit 0 is not success

`codex exec` has no approval channel -- it rejects `-a/--ask-for-approval`
outright. An action the sandbox forbids is AUTO-DENIED, never escalated to
anyone. The denial comes back to the model as a tool error, the model narrates
around it, and the turn completes normally with exit code 0. So `$?` carries no
information about whether the work happened. Read the `-o` file, then verify
against the actual diff: a session's report describes what it intended, not
necessarily what it did.

The same holds for the Bash tool's run_in_background notification -- it tells
you the process EXITED, not that the work succeeded. A session that died on a
bad flag notifies exactly like one that finished.

One corollary is worth stating because it inverts the usual intuition:
"permission spam" is never a reason to relax the sandbox, because there is no
prompting either way. The cost of the sandbox is silent capability loss, not
interruption.

## What the sandbox does and does not bound

It is an INTEGRITY (write) boundary. It bounds the network (exfiltration) only
when network access is off; the launch above turns it on, so a unit that reads
a secret can also send it. It is NOT a
confidentiality boundary: there is no read restriction at any level. Under
`-s read-only`, the most restrictive mode, codex read `~/.codex/config.toml`,
far outside its `-C` root. Assume a codex unit can read anything the invoking
user can -- SSH keys, .env files, any repo on any drive. Brief accordingly, and
do not treat `-C` as containment for secrets.

Read-only work that needs temporary files still needs `-s workspace-write`.
SQLite writes temporary files for large sorts and JSON filters, so under
`-s read-only` a read-only query on a large database fails with "disk I/O
error". Run such a unit with `-s workspace-write`. That mode already makes
`/tmp` (which holds the Claude session scratchpad on macOS and Linux) and
`$TMPDIR` writable, so no extra flag or variable is needed for them.

Never brief a unit to read anything under `~/.claude/projects`. Reads are
unrestricted and outside the `-C` root by design, so a unit told (or left) to
go looking there can reach it -- and a unit was observed grepping the
orchestrating session's own transcript for its brief text, wasting minutes and
exposing other sessions' content to the unit. Give the unit the brief text
directly; never point it at the transcript that already contains it.

Escape hatch: `-s danger-full-access`, for the case where the set of writable
roots genuinely cannot be enumerated up front. It requires the user's explicit
sign-off for that unit. `--dangerously-bypass-approvals-and-sandbox` produced
identical results in testing and is not a separate capability; prefer
`-s danger-full-access`, whose intent is legible in the command line.

Network on Windows: with egress open, HTTP and TLS both work, with one
exception -- clients using the native schannel TLS stack, notably `curl.exe`,
fail with `SEC_E_NO_CREDENTIALS`, because the sandbox's restricted token cannot
reach the credential store. Any OpenSSL-based client is fine, so tell the unit
to use node, python, or MSYS `curl` for HTTPS. Plain `curl.exe` over HTTP is
also fine. (Measured on codex-cli 0.146.0, Windows: HTTP 200, node HTTPS 200,
curl.exe HTTPS SEC_E_NO_CREDENTIALS.)

## Monitoring

Tail each log ONCE after launch. Use Monitor to stream output if you need live
progress. Do not poll with sleep loops.

## Concurrent writers

Writes land under `-C` and each `--add-dir`, so concurrent units given the same
ABSOLUTE `-C` write into one tree and see each other's in-progress edits; state
each unit's file ownership in its brief. A checkout other than the one a
resource was created in contains only TRACKED files, so gitignored paths (a
repo venv, a staged tmp/ directory) are absent there: name where those
resources live in the brief.

## Collecting

Read the `-o` last-message file -- that is the conclusion, and usually the only
thing that belongs in the orchestrating context. Leave the full transcript on
disk; consult it only to verify a specific claim. The gap is large: a routine
unit produced a 1-line result file against a 2248-line transcript.

Must read when pointing Codex at a server other than OpenAI: [codex-custom-providers.md](codex-custom-providers.md).

Must read when running dispatch.py, recovering a result after a restart, or reading a preflight refusal: [codex-dispatch-cache.md](codex-dispatch-cache.md).
