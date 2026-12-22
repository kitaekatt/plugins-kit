# Audit lane: Step 1 (resolve)

### Step 1 -- Resolve

Resolve the target set from the arguments. Empty -> the cwd artifact if present,
else stop and surface the cwd; do not improvise a target. `list` -> emit a
numbered list via the lane's discover script and stop. On `audit_skill`, pass
`--references` to `discover_skill.py` when the user's request is about
reference documents rather than the skill roster -- the flag adds each skill's
`references/*.md` (the lane's second subject shape) to the listing, attributed
to its owning skill. On `audit_project_doc`, `discover_project_doc.py` lists
only the agent-read group of project documents by default, and every record of
kind `project_doc` carries `readReach`; records of kind `skill_reference` and
`other_claude_artifact` are listed too, without `readReach`, and are not this
lane's subjects; pass `--project-docs unread` or `--project-docs all` only when
the user asks for unread documents. A named path is kept whatever its group, and
size criteria apply to it only when its `readReach` is `agent-read` (PD-3,
PD-7). Integers -> map to paths from the last list output. Path -> use directly.

Strip the flags first:

- non-interactive token (`fast`, `--fast`, `--yes`, `-y`) -> set
  `non_interactive`; also set it when the user's prose expresses the intent
  ("just apply everything, don't ask").
- review token (`review`, `--review`) -> set `review`; also set it on prose
  intent ("review my changes before I submit", "audit the diff"). FALSE by default.
- density token (`density`, `--density`) -> `audit_claude_md` only.

**Reject `review` + `non_interactive`.** "Propose instead of applying, but do not
ask" resolves to doing nothing. Tell the user the two are mutually exclusive and stop.

For each target, also capture `ancestorClaudeMdPaths` (the ancestor-convention
check input): starting from the target's PARENT directory, walk up one directory
at a time until and including the workspace root (the cwd when there is no
enclosing project, otherwise the nearest ancestor containing a `.git` entry),
at each level collect `<dir>/CLAUDE.md`, or `<dir>/AGENTS.md` when that
directory has no CLAUDE.md (precedence: `../standards/claude-md-standards.md`
section 1.0; a shadowed AGENTS.md is skipped), ordered NEAREST-ANCESTOR FIRST, EXCLUDING the target itself. Empty when nothing
sits above it.

`<venvPython>` in the lane documents' commands (for example the mechanical
validator command in `audit-lane-detect.md`) is the skills-kit plugin venv's
interpreter, the one bootstrap provisions with pyyaml. It sits at a path that
does not change across versions:

```
Windows:     "${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}/plugins-kit/skills-kit/.venv/Scripts/python.exe"
macOS/Linux: "${CLAUDE_BOOTSTRAP_DATA_ROOT:-$HOME/.claude/plugins/data}/plugins-kit/skills-kit/.venv/bin/python"
```

The expression is bash/zsh syntax. `CLAUDE_BOOTSTRAP_DATA_ROOT` is set only in a
`claudx` session, where the production venv holds the installed release instead
of the working copy. The venv is absent until bootstrap has provisioned the
plugin; `bootstrap_guard.py` (vendored in `scripts/`) reports a missing
provision with an install message, returns the venv interpreter through
`plugin_venv_python`, and moves a script into the venv through
`reexec_under_plugin_venv`. `scripts/resolve_standards.py`, `scripts/skills_kit_tool.py` and
`skills/md-domain/scripts/discover_all.py` need no venv path, because each calls
the guard's `reexec_under_plugin_venv` and moves itself into the venv at start:
launch them under `"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}"`. Of
the commands in this step and the mechanical pass, only
`-m skills_kit_lib.audit` needs the venv interpreter by name; the equivalent
launcher form is `skills_kit_tool.py audit <path> --json --config`.
`skills/md-domain/scripts/emit_audit_jobs.py` imports `skills_kit_lib` and does
not call `reexec_under_plugin_venv`, so it also runs under `<venvPython>`. This file
is a reference, not a skill body, so `CLAUDE_PLUGIN_ROOT` is not substituted in
it and is unset in the Bash tool; every command here anchors on
`SKILLS_KIT_ROOT` instead.

ONCE per run (not per file), resolve the configurable standards via the plugin venv:

```
(cd "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}" && "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" scripts/resolve_standards.py \
   --project-root <workspace root> --primitive <artifact primitive>)
```

Valid `--primitive` values: `skill_md`, `claude_md`, `reference_doc`, `plain_md`.

Pass the primitive that names the artifact: `skill_md` (a SKILL.md),
`reference_doc` (a skill reference document), `claude_md` (a CLAUDE.md or
AGENTS.md) or `plain_md` (a project doc); the filename-to-subject table is in
`../configuring-standards.md`, "Additive standards files". `--primitive` is
repeatable. `code_directory` (and its former spelling `code_subtree`) is not
valid here: no lane applies authored standards for it, and the script exits 2.

A non-zero exit means STOP: the script wrote nothing to stdout and a single
diagnostic line to stderr. Exit 1 is a malformed config layer, an un-tunable
rule id, or an interpreter without pyyaml (the line names the skills-kit venv
to use); exit 2 is a usage error, such as a `--primitive` no lane consumes.
No audit runs on a partial config -- surface that stderr line and stop rather
than falling back to defaults.

On a zero exit, parse its JSON `{ disabled, thresholds, standards, audit, exclude_paths, lane_models, notes }`.
Keep run-level `disabledCriteria` = `disabled`, and per target
`standardsPaths` = `standards.<primitive>`. Both thread into DETECT, and
`disabledCriteria` is REQUIRED there: pass the list even when it is empty. A
detect workflow called without it throws rather than applying every
criterion. An absent config yields empty lists, so default behavior is
unchanged. A non-empty `notes` array must be surfaced in the report header
verbatim.

Keep run-level `fixMode` = `audit.fix_mode`: `apply` (the default when the
config sets nothing) or `propose`. `scripts/resolve_standards.py` always
emits it, validated by `AUDIT_KEYS` in `skills_kit_lib/standards_resolve.py`.
It is read again in Step 5, where every remediate workflow requires it.
Keep run-level `sizeViolation` = `audit.size_violation`. Size is FAIL by
default; `size_violation: improve` makes every over-threshold size finding
advisory with disposition IMPROVE. The resolved setting is passed to detect
workflows and governs mechanical `audit.py` size rows as well.
