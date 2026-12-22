# CLAUDE_PLUGIN_ROOT variable sites

Record of the migration of agent-typed `${CLAUDE_PLUGIN_ROOT}` command sites
under `plugins/`: the mechanism that made them broken, the classification the
migration worked from, and the reasons for the replacement contract.
Maintainer material: it lives in `docs/`, not in a skill, because nobody reads
it on a machine that is not ours.

The migration landed in the change that added this file. The guard
`tests/repo-scripts/test_claude_plugin_root_expansion.py` holds the property at
zero offenders (7 tests pass, verified 2026-10-01); a regression is a guard
failure, not an entry to add here.

Line numbers in this file are a snapshot of the tree on the survey date
(2026-10-01) and drift as files change. They were NOT re-derived after the
migration: the taxonomy and the reasons matter, and a reader re-finds any site
with `grep -rn 'CLAUDE_PLUGIN_ROOT' plugins/<name>/` before editing. The
migrated-site lists below are pre-migration locations and serve as a map of
what was touched, not as current coordinates.

## Mechanism

- `CLAUDE_PLUGIN_ROOT` is expanded by Claude Code only in values the harness
  reads before executing them, in three surfaces: a `hooks/hooks.json`
  `command:` field, a skill `!` preload line, and a plugin skill's markdown
  body together with Bash rules in its `allowed-tools` frontmatter (source:
  https://code.claude.com/docs/en/skills, "Available string substitutions",
  verified 2026-10-02; the same page substitutes `${CLAUDE_SKILL_DIR}`, the
  skill's own subdirectory rather than the plugin root, in those two skill
  places). A `references/*.md`, README, `CLAUDE.md` or script is none of the
  three. The preload case is established in
  `plugins/bootstrap/skills/bootstrap/references/python-interpreter.md`
  (section "Skill preload commands"): Claude Code refuses a preload containing
  any shell expansion, and only the names it substitutes itself, such as
  `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_SESSION_ID}`, may appear. The bootstrap
  `SKILL.md` restates it.
- Proof for hooks.json: `plugins/bootstrap/hooks/hooks.json` line 8 launches
  `hooks/sessionstart/session-bootstrap.sh`, the only writer of
  `BOOTSTRAP_PYTHON`, and that variable is set in sessions.
- The variable is UNSET in the Bash tool environment. An agent-typed
  `${CLAUDE_PLUGIN_ROOT}/scripts/x.py` therefore runs as `/scripts/x.py`
  wherever the document carrying it is not one of the three surfaces.
- In a skill body the harness variable is substituted and needs no bootstrap
  pass; the guard enforces the surface-aware rule (harness variable in a skill
  body, `<PLUGIN>_ROOT` form in non-substituted documents). The migration
  recorded below was made on the premise that a skill body was not a
  substituted surface, so its SKILL.md entries describe pre-correction work.

### Replacement

`"${<PLUGIN>_ROOT:?<msg>}/scripts/x.py"`, where the variable name comes from
`plugin_root_env_var_name` in `plugins/bootstrap/bootstrap_lib/env_var_check.py`.
The engine exports it at `plugins/bootstrap/bootstrap_lib/engine.py` line 1962
via `export_env_var`, which calls `session_env.record` and appends to
`$CLAUDE_ENV_FILE`.

That export sits BELOW both SessionStart skip gates, so by itself it reaches
only a session that ran a full pass. Two blocks in
`plugins/bootstrap/hooks/sessionstart/session-bootstrap.sh` sit ABOVE the
gates: the interpreter names (lines 134-137), and, from bootstrap 0.141.0, the
"Recorded env names for this session" block. The second re-emits what a full
pass recorded under bootstrap's data dir -- `<data_dir>/plugin_roots` for
`<PLUGIN>_ROOT`, one `NAME=path` line per entry -- and resolves nothing itself.
The writer is
`engine._maintain_env_records` at Step 4b3, which rewrites the record whole on
every full pass; a `cadence: always` throttled lane returns before Step 4 and
never rewrites it.

A name is re-emitted only while its recorded path still exists: `[ -d ]` for a
plugin root. A path deleted since the recording pass is SKIPPED.

So a gate-skipped session HAS the root variable -- provided a full pass has
recorded it since 0.141.0 reached the machine AND the recorded directory still
exists. `"${<PLUGIN>_ROOT:?<msg>}"` remains the required replacement form, and
the `:?` guard still fails loudly in the narrower remaining cases: before the
first recording pass on a machine, when the recorded directory has been
deleted, and when the plugin has left the registry (its line is dropped on the
next full pass, because the record is rewritten whole). That loud failure is
the intended behaviour; the alternative is a silent run of `/scripts/x.py`.

Record format, the single-quote and newline safety filter, and the write
policy: `plugins/bootstrap/bootstrap_lib/env_var_check.py`, the "pre-gate env
record" comment. Step placement and logging:
`plugins/bootstrap/skills/bootstrap/references/engine-plugin-loop.md`, Step 4b3.

### Rejected anchors

- `CLAUDE_PLUGIN_DATA`: set, but it held ANOTHER plugin's data dir
  (`codex-openai-codex`) when measured, so it cannot locate this plugin.
- Data-dir sync: the data dir is not a general anchor for a shipped script.
  `sync_to_data` is null for git-kit, skills-kit, awesome-kit, hue-kit and
  cache-kit, and unreal-kit syncs only `lib`. claude-ui-kit is the one plugin
  that syncs `scripts` (`plugins/claude-ui-kit/bootstrap.json` declares
  `sync_to_data` with src `scripts`, dst `scripts`), so its data dir does hold
  `install_statusline.py` and `statusline.sh`; the same path under a plugin
  with no such entry does not exist. A repo-wide
  `grep -rn '"sync_to_data"' plugins/*/bootstrap.json` returns exactly those
  two plugins. What the data dir anchors for every plugin is a venv
  interpreter, not a script. Same wording as the gotcha in the root
  `CLAUDE.md` insight `claude_plugin_root_not_in_bash`.
- `bin/` on PATH: only hue-kit, job-kit, llm-scripting-kit and secrets-kit
  ship a `bin/` dir whose versioned path is on the session PATH.

### Rejected mechanisms

- Shell cache scan in the SessionStart hook, to find plugin roots without a
  recorded name. Ruled out because it would be a second plugin-root resolver
  duplicating `plugin_resolve.py` in bash; it would disagree with the engine in
  `claudx` and `--plugin-dir` sessions, which load from disk while the cache
  holds published versions; it must choose among multiple cached version
  directories without the registry, which is permanently empty for marketplace
  installs under registry v2; and it would run unlogged on every SessionStart,
  against the rule that every bootstrap check logs its outcome.

### Shipped mechanism: record-and-re-emit

Bootstrap 0.141.0 records `<PLUGIN>_ROOT` under its data dir on a full pass and
re-emits it in the pre-gate prelude. The plugin-root record was built
to repair a dependence on an exported variable in skill bodies, which harness
substitution there (verified 2026-10-02) makes unnecessary. Its remaining
plugin-root consumers are reference, README and script sites, none of which is
a substituted surface. A parallel `BOOTSTRAP_BIN_<TOOL>` record-and-re-emit was
removed in bootstrap 0.142.0, and the full-pass `BOOTSTRAP_BIN_<TOOL>` session
export in 0.143.0: its one identified consumer,
`plugins/claude-ui-kit/scripts/statusline.sh`, runs as the statusline
process rather than through the Bash tool environment. The admission rule for
every session-env name: `plugins/bootstrap/skills/bootstrap/references/manifest-reference.md`,
"What bootstrap writes to the session env".

[Site survey by class](plugin-root-variable-sites-survey.md): pre-migration site locations, per-plugin counts, and which survey line numbers were verified. Search when you need the class or survey location of a specific `CLAUDE_PLUGIN_ROOT` site.

## Latency evidence

All 44 recorded review bundles under the git-kit reviews data dir show only
native Agent lanes. The `run_review_lane.py` path has therefore never executed
from a skill launcher, and it fails loudly (exit 2) with the variable unset.

Survey claims are artifacts, not evidence. Two survey-derived claims proved wrong
(2026-10-01): a "leave as prose" list that hid two runnable commands, and the
universal "no plugin syncs `scripts/`", refuted by claude-ui-kit (see "Rejected
anchors"). Re-derive any claim in this file before a brief rests on it, and
prefer the guard in `tests/repo-scripts/test_claude_plugin_root_expansion.py`
run over the real files to this enumeration, since the guard's offender list
cannot go stale. Root insight: `a_survey_is_an_artifact_not_evidence`.
