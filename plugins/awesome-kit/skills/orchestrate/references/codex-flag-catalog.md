# Codex flag catalog

The backend record's one-line argv ([codex-dispatch.md](codex-dispatch.md)
"The one invocation") is the whole of what the adapter builds -- the YAML `command:`
slot is an ARGV TEMPLATE, and a list of `-c` options and flags has no way to express a shell
redirect. dispatch.py completes it with stdin and stream capture, the
equivalent of:

  codex exec -s workspace-write \
    -c 'windows.sandbox="unelevated"' \
    -c 'sandbox_workspace_write.network_access=true' \
    -c model_auto_compact_token_limit=400000 \
    -c 'model_auto_compact_token_limit_scope="body_after_prefix"' \
    -C <ABSOLUTE root> \
    --add-dir <ABSOLUTE session scratchpad> \
    --skip-git-repo-check --color never \
    -o <ABSOLUTE result file> - < <ABSOLUTE brief file> \
    > <ABSOLUTE log file> 2>&1

Each element is present for the reason given; several of them fail silently when absent:

  `codex exec`   The NON-INTERACTIVE subcommand. Bare `codex "<prompt>"`
                 launches the TUI, needs a terminal, and dies instantly under
                 run_in_background with `Error: stdin is not a terminal`.
  `-C <ABSOLUTE root>`
                 Sets the working root explicitly, because a `cd` in a
                 backgrounded Bash call does not persist. A relative `-C` with
                 `--add-dir` voids every writable root (see
                 [codex-dispatch.md](codex-dispatch.md) "Absolute paths, always").
  `-s workspace-write`
                 The sandbox is the ONLY control in exec mode (see
                 [codex-dispatch.md](codex-dispatch.md) "Exit 0 is not success").
  `windows.sandbox="unelevated"`
                 Without it, on Windows, `-s workspace-write` silently degrades
                 to read-only: every write is declined and the unit still exits
                 0 with a failure narrative that reads as model incompetence.
                 Verified as the single deciding variable across two otherwise
                 identical runs. Do not assume the user's `~/.codex/config.toml`
                 sets it.
  `sandbox_workspace_write.network_access=true`
                 Without it, egress fails with no error text at all -- `curl`
                 returns HTTP 000 and exit 1.
  `model_auto_compact_token_limit` and
  `model_auto_compact_token_limit_scope`
                 Keep long Codex agent histories within the configured
                 orchestration budget. The policy default is 400000 tokens
                 with `body_after_prefix`; dispatch reads the merged policy
                 and emits neither setting when `token_limit: null`.
  `--add-dir <session scratchpad>`
                 `%TEMP%` is not writable under workspace-write, and the
                 session scratchpad lives there. Naming that one directory is
                 preferred over flipping `exclude_tmpdir_env_var`, which would
                 grant all of TEMP.
  `-o <FILE>`    Writes ONLY the agent's final message. This is the return
                 value; without it you are grepping a transcript that routinely
                 runs thousands of lines.
                 Codex writes its final assistant message to the `-o` path
                 WHEN THE TURN ENDS, overwriting whatever the unit itself wrote
                 to that path during the run. Observed 2026-09-01 on
                 codex-cli 0.150.1: a unit that wrote a 2,000-word report to
                 the `-o` path had it replaced by a one-line "Done" summary.
                 A brief that wants a deliverable file must name a SIBLING
                 path for it and reserve `-o` for the sign-off; judge the run
                 by the deliverable path, and treat `-o` as the summary only.
  `--skip-git-repo-check`  Allows running outside a git repo.
  `--color never`          Keeps ANSI escapes out of the captured log.
  `-` and stdin  The brief comes from a FILE on stdin, never a shell argument.
                 Real briefs are long and full of apostrophes, quotes and
                 backticks; embedding one in an argument reliably produces
                 `unexpected EOF while looking for matching quote` and the
                 dispatch never happens.

Launch each unit as its own Bash tool call with run_in_background: true.

Per-unit knobs on top of that shape. dispatch.py sets `-m` from `--model` and the
effort from `--effort`:

  -m, --model <MODEL>      The provider model value. Routing uses an entry id;
                           the rendered target carries the harness and entry id.
  -c model_reasoning_effort=<low|medium|high|xhigh|max>
                           The effort dial, and a `-c` CONFIG KEY rather than a
                           flag -- `codex exec --help` does not list it, so
                           finding nothing there is expected. Verify a spelling
                           with `--strict-config`, which rejects an unknown key
                           at launch instead of ignoring it.
                           `xhigh` is real but undocumented by the CLI: this
                           list omitted it until a live run on codex-cli 0.149.1
                           echoed `reasoning effort: xhigh` in its session
                           header. Since the CLI documents neither the key nor
                           its values, absence from `--help` is not evidence a
                           level does not exist -- confirm with a run, not with
                           the help text.
  --output-schema <FILE>   JSON Schema for the final response, when you want
                           the return value machine-parseable. A Codex CLI
                           flag that dispatch.py does not expose.
  --json                   Emit events as JSONL, for progress tracking. A
                           Codex CLI flag that dispatch.py does not expose.
