# Bootstrap Manifest Reference (`bootstrap.json`)

A declarative configuration file covering automatable operations. The engine reads the manifest and calls library primitives directly — no plugin code needed.

## Schema

```json
{
  "tools": [
    {"name": "git"},
    {"name": "uv", "install": {"macos": "curl -LsSf https://astral.sh/uv/install.sh | sh", "ubuntu": "curl -LsSf https://astral.sh/uv/install.sh | sh", "windows": "powershell -c \"irm https://astral.sh/uv/install.ps1 | iex\""}},
    {"name": "node", "installPath": "~/.local/share/node", "install": {"macos": "brew install node"}}
  ],
  "fonts": [
    {
      "name": "JetBrainsMono Nerd Font",
      "match": "*JetBrainsMono*NerdFont*",
      "download": {
        "url": "https://github.com/ryanoasis/nerd-fonts/releases/download/v3.4.0/JetBrainsMono.tar.xz",
        "sha256": "ef552a3e638f25125c6ad4c51176a6adcdce295ab1d2ffacf0db060caf8c1582",
        "archive_type": "tar.xz"
      }
    }
  ],
  "path_entries": ["~/.local/bin"],
  "env_vars": [
    {"name": "DEVROOT", "value": "~/Dev"}
  ],
  "venv": {
    "check_imports": ["yaml", "upyrc"]
  },
  "git_deps": [
    {
      "url": "https://github.com/octocat/Hello-World",
      "branch": "master",
      "sparse_paths": ["README"],
      "commit": "abc1234567890abcdef1234567890abcdef123456"
    }
  ],
  "git_config": [
    {"key": "core.hooksPath", "value": ".githooks"}
  ],
  "sync_to_data": [
    {"src": "lib", "dst": "lib"}
  ],
  "shared_libs": [
    {"name": "example_lib", "src": "lib"}
  ],
  "shared_lib_imports": ["example_lib"],
  "json_entries": [
    {
      "reference": "known_marketplaces.json",
      "target": "~/.claude/plugins/known_marketplaces.json",
      "merge_fields": ["source", "autoUpdate"],
      "preserve_fields": ["lastUpdated", "installLocation"]
    }
  ],
  "ini_settings": [
    {
      "file": "${uproject_dir}/Config/UserEngine.ini",
      "section": "/Script/PythonScriptPlugin.PythonScriptPluginSettings",
      "settings": {"bRemoteExecution": "True", "bIsDeveloperMode": "True"}
    }
  ],
  "pypi_packages": [
    {
      "package": "unreal-stub",
      "extract_to": "${data_dir}/stubs/unreal.py",
      "extract_pattern": "*.py"
    }
  ],
  "marketplaces": [
    {"name": "plugins-kit", "source": "https://github.com/user/plugins-kit.git", "alwaysUpdate": true},
    {"name": "team-plugins", "pin": "f7f6276a"}
  ],
  "plugins": [
    {"ref": "plugins-kit:unreal-kit", "enabled": true},
    {"ref": "plugins-kit:bootstrap", "min_version": "0.9.1"}
  ],
  "project_venv": {
    "subdir": "python",
    "extras": ["dev"],
    "check_imports": ["pytest"]
  },
  "project_npm": {
    "ignore_scripts": false
  },
  "project_config": {
    "file": ".local-data/p4-kit/config.yaml",
    "legacy_file": ".claude/p4-kit.yaml",
    "required_fields": {
      "P4PORT": {"user_msg": "Perforce server address", "agent_msg": "Ask the user for P4PORT and write it to {config_path}"},
      "P4USER": {"user_msg": "Perforce username", "agent_msg": "Ask the user for P4USER and write it to {config_path}"},
      "DEFAULT_AGENT": {"user_msg": "Default review agent", "agent_msg": "Ask the user for DEFAULT_AGENT", "default": "claude-opus"}
    },
    "autodetect": "custom_bootstrap.py autodetect"
  },
  "config": {
    "file": "config.yaml",
    "defaults_source": "defaults/config.yaml",
    "required_fields": {
      "uproject_path": {"user_msg": "Set path to your .uproject file", "agent_msg": "Ask user for .uproject path and write it to config.yaml as uproject_path"}
    },
    "autodetect": "scripts/autodetect.py detect"
  },
  "script": {
    "path": "scripts/bootstrap.py",
    "entry_point": "bootstrap"
  }
}
```

Every field is optional — include only what the plugin needs.

Three schema gotchas worth calling out:

- **`install` keys are exactly the `detect_os()` values** — `macos`, `windows`, `ubuntu`. The lookup is exact: a `darwin` or `linux` key silently never matches.
- **`autodetect` is a string**, `"<script_path> <function_name>"` (e.g. `"scripts/autodetect.py detect"`), for both `config` and `project_config`. A dict form is not understood.
- **`python_stub_check` is not a manifest field** — it lives only under `self_setup` in bootstrap's own `config.json` (see its section below).

### Plugin declarations and install scope

A shipped plugin's own `bootstrap.json` must not self-install its own plugin in
`plugins[]`. A self-entry can override a consumer's deliberate project-only
scope when manifests merge and force user-scope installation or enablement.
Install scope belongs to the consumer's enablement and registry contract; the
plugin manifest declares the requirements the plugin needs to run.

Optional provider declarations follow the capability and workspace that need
them. A redirector-only provider such as `plugins-kit:p4-kit` may be declared
as a manual, point-of-need dependency for `fix-up-redirectors`, while the
plugin's unrelated Python and MCP capabilities remain provider-independent.
Detect that need through existing bootstrap contracts such as project config,
autodetection, workspace markers, or a custom bootstrap check. Do not add a
user-maintained VCS preference key or make a specialty provider a top-level
requirement for every consumer.

## `requires_bootstrap` -- Minimum Engine Version

A top-level manifest key naming the oldest bootstrap engine that can process this
manifest. Accepted forms are a bare version (`"1.2.0"`) or a `>=` form
(`">=1.2.0"`); both mean "engine version at least this". Any other spelling
(`"^1.2.0"`, `">1.2.0"`, `"~1.2"`) is never satisfied, so a manifest carrying one
is skipped exactly as an outdated engine would skip it.

When the running engine does not satisfy the constraint, the plugin's manifest is
skipped in its entirety (every phase, and the shared-library convergence sweep
that would otherwise re-link its `shared_lib_imports`), and one action entry says
to update bootstrap. The plugin is processed on the first pass after bootstrap
converges to a satisfying version.

## `venv` — Per-Plugin Python Environment

A plugin declares a `venv` section to request a bootstrap-managed Python environment. The engine creates and syncs `<plugin_data_dir>/.venv` from the plugin's `pyproject.toml` (via `uv sync --project <plugin_root>`), then verifies each listed import works.

```json
{
  "venv": {
    "check_imports": ["yaml", "upyrc"]
  }
}
```

### Reaching a plugin's venv interpreter

A plugin's venv is not exported to the session env (see "What bootstrap writes to the session env" below). Its interpreter lives at a deterministic, version-independent path:

```text
Windows:     ~/.claude/plugins/data/<marketplace>/<plugin>/.venv/Scripts/python.exe
macOS/Linux: ~/.claude/plugins/data/<marketplace>/<plugin>/.venv/bin/python
```

**Consumer pattern** -- a plugin script that needs the plugin's venv is launched under `BOOTSTRAP_PYTHON` and re-execs itself with the vendored `bootstrap_guard.reexec_under_plugin_venv("<plugin>")`, which resolves that path (rules: `plugins/CLAUDE.md`, "Shared-lib scripts must re-exec under the plugin venv"):

```python
from bootstrap_guard import reexec_under_plugin_venv   # vendored, stdlib-only
reexec_under_plugin_venv("unreal-kit")
```

A script without a re-exec guard names the venv interpreter by the path above.

**Fail-fast semantics**: if bootstrap cannot create the venv, the plugin's venv check fails and is reported; nothing is exported either way.

### `<PLUGIN>_ROOT` environment variable export

Every plugin carrying a `bootstrap.json` also gets its **install root** exported, named by uppercasing the plugin name and replacing every character outside `[A-Z0-9_]` with an underscore, then suffixing `_ROOT`:

```sh
export HUE_KIT_ROOT=/Users/<you>/.claude/plugins/cache/plugins-kit/hue-kit/0.9.1
```

This is the pointer that lets a consumer **outside** a plugin invoke the scripts that plugin ships. `CLAUDE_PLUGIN_ROOT` only tells a component where its *own* plugin lives, and an install path is version-stamped, so without this a cross-plugin caller has no way to resolve one short of globbing the cache for a version directory.

```sh
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${HUE_KIT_ROOT:?hue-kit is not provisioned}/scripts/hue_kit_cli.py" report
```

Prefer this over putting a plugin's `bin/` on PATH: PATH would need one entry per plugin per version, and every upgrade would strand the previous one — real cost on Windows, where the engine already repairs PATH bloat that trips `cmd.exe`'s variable-size limit.

**Session-scoped, never persisted.** Unlike `env_vars` entries, this is written only to the live process and `CLAUDE_ENV_FILE` — never to shell rc files or the Windows registry. The value changes on every plugin upgrade, so a persisted copy would point at a version directory that no longer exists.

### What bootstrap writes to the session env

Bootstrap writes `export NAME=value` lines into Claude Code's `$CLAUDE_ENV_FILE`. That file reaches ONLY commands run through the Bash tool; a statusline, a hook, an MCP server and a user terminal never see it. A name therefore earns a line only if all three hold, judged per family (a family with one naming rule for every plugin stands or falls as a unit):

1. **A Bash-tool reader ships in this marketplace.** Some command an agent runs through the Bash tool reads it: a skill example, a reference-doc command, or a shipped script started from Bash. A reader in another process does not count, because the env file never reaches it. A documented contract that nothing of ours uses does not count either.
2. **Nothing else already provides it.** Claude Code does not substitute it on the surface where it is read, and the environment does not already guarantee it.
3. **It is there whenever it is read.** It is re-emitted every session, or its reader has a fallback when it is missing.

**Scope.** The razor governs what bootstrap emits on its own. A user-declared `env_vars` entry in a layered `bootstrap.json` is emitted because the user asked; the razor applies to that manifest entry, which is the user's edit.

**Inventory.** A full pass writes these families, and nothing else:

| Family | Names | Reader and fallback |
|---|---|---|
| Interpreters | `BOOTSTRAP_PYTHON`, `BOOTSTRAP_PROJECT_PYTHON` | The call-site forms in [python-interpreter.md](python-interpreter.md); the SessionStart hook re-emits them before both skip gates. |
| Plugin roots | `<PLUGIN>_ROOT` for every plugin with a `bootstrap.json` | Reference, README and script commands use `"${<PLUGIN>_ROOT:?<msg>}"`; the pre-gate record re-emits the name in a gate-skipped session. |
| User `env_vars` | the names a layered manifest declares | See `env_vars` below. |

`<PLUGIN>_VENV` and `BOOTSTRAP_BIN_<TOOL>` were removed from the session env in bootstrap 0.143.0. Neither had a Bash-tool reader in this marketplace: no shipped command read a `<PLUGIN>_VENV` name, and the one `BOOTSTRAP_BIN_` reader, claude-ui-kit's `statusline.sh`, runs as the statusline process, which never sees the env file. Alternatives:

- The plugin venv interpreter is at the deterministic `~/.claude/plugins/data/<marketplace>/<plugin>/.venv/` path (see "Reaching a plugin's venv interpreter" above).
- Tool paths stay recorded in `tool_paths.json` under bootstrap's data dir and are read through `bootstrap_lib.tool_paths.resolve`; only the session-env export is gone.

The guard `tests/bootstrap/test_session_env_allowlist.py` runs a full pass and fails when any other name is written, so a new export has to pass this razor by editing that test's allowlist.

## `project_venv` — Project's Own Python Environment

A **layered** manifest (`~/.claude/bootstrap.json` or `<project>/.claude/bootstrap.json`) declares `project_venv` to have bootstrap provision the *project's* venv -- synced from the project's own `pyproject.toml` via `uv sync`, verified with `check_imports`. It runs only when the engine has a `--project-dir` (silently skipped otherwise), and the project's interpreter is exposed as `BOOTSTRAP_PROJECT_PYTHON` (references/python-interpreter.md). The `uv sync` runs with a 30-minute (1800 s) timeout so a first sync of large wheels (for example CUDA torch) completes in one pass; plugin venvs keep a 120 s timeout.

Fields (all optional):

- `extras` — dependency extras (`uv sync --extra <name>` each).
- `check_imports` — module names that must import inside the venv. A name that imports only as a namespace package whose directory should hold a regular package (loose modules without `__init__.py`, or a dist-info RECORD that lists its `__init__.py`) fails the check (engine-internals.md, "Venv import check and locked-file sync failures").
- `subdir` — a **project-relative** subdirectory that becomes BOTH the uv-sync project target and the `.venv` parent: `<project>/<subdir>/pyproject.toml` → `<project>/<subdir>/.venv`. Absent = the project root (`<project>/pyproject.toml` → `<project>/.venv`). A `subdir` that is absolute or resolves outside the project is a descriptive `project_venv` failure — no fallback to the root.
- `shared_lib_imports` -- published first-party libraries to link into the project venv, so the project imports them without a `sitecustomize.py` shim. A list whose entries take either of two forms, and the two may be mixed:
  - a library name string, `"content_pipeline"`; or
  - an object `{"name": "content_pipeline", "marketplace": "plugins-kit"}`. `name` is required; `marketplace` is optional and names the marketplace whose `_shared_libs/` holds the library. No other key is accepted.

  An unqualified entry is resolved by scanning `~/.claude/plugins/data/*/_shared_libs/<name>/<name>/`; if two marketplaces publish the name, the entry is reported as `ambiguous` and nothing is linked until it is qualified. **Across layers the lists are unioned**, not replaced: a user-layer list and a project-layer list both apply, with duplicates removed (order preserved). A bare entry and an object with the same `name` and no `marketplace` count as the same entry, and a qualified entry supersedes its unqualified twin of the same name, so declaring the qualified form in any layer resolves an `ambiguous` entry declared in another. The link is written after the owning plugin has published in the same pass, so a first pass converges without a second session. A shared library takes precedence over a same-named package already in the venv, because its `.pth` prepends to `sys.path`. Each entry's outcome (`linked`, `cached`, `skipped`, `failed`, `ambiguous`, `misqualified`), the reporting of a malformed value, and the older-engine caveat: [library-consumption.md](library-consumption.md#mode-3a----project-venv-that-bootstrap-owns). A malformed value is reported as a `project_venv` failure but does not withhold the `BOOTSTRAP_PROJECT_PYTHON` export.

Example — env-config, whose Python package lives under `python/`:

```json
{
  "project_venv": {
    "subdir": "python",
    "extras": ["dev"],
    "check_imports": ["yaml"]
  }
}
```

Example -- a project that links a published shared library into its venv, one entry bare and one qualified:

```json
{
  "project_venv": {
    "shared_lib_imports": [
      "content_pipeline",
      {"name": "example_lib", "marketplace": "plugins-kit"}
    ]
  }
}
```

## `project_npm` — Project's Own Node Modules

A **layered** manifest declares `project_npm` to have bootstrap provision the *project's* `node_modules` — the Node sibling of `project_venv`. Same layering rules, same `--project-dir` requirement (silently skipped without it), same `subdir` validation (project-relative; absolute or resolving outside the project is a descriptive `project_npm` failure, no fallback to the root). It cannot be declared by a shipped plugin — only a layered manifest (`~/.claude/bootstrap.json` or `<project>/.claude/bootstrap.json`) — because it is deliberately not one of the `_MANIFEST_PHASES` any plugin bootstrap.json dispatches through.

Fields (all optional):

- `subdir` — a project-relative subdirectory that becomes the npm working directory: `<project>/<subdir>/package.json` → `<project>/<subdir>/node_modules`. Absent = the project root.
- `ignore_scripts` — pass `--ignore-scripts` to npm. **Defaults to `false`**, i.e. bootstrap does not suppress lifecycle scripts, matching what `npm ci` does at a terminal. This is a deliberate opt-in, not an oversight: `--ignore-scripts` breaks esbuild/sharp/node-gyp/Prisma **silently** — the install still exits 0, leaving a subtly broken tree instead of an honest failure. `false` means bootstrap does not pass the flag; it does not guarantee scripts run. npm 11 added its own `allow-scripts` gate, so npm may still hold a package's install scripts pending `npm approve-scripts` and say so in the captured output. That gate is npm's to answer, not bootstrap's — a session-start hook must not approve arbitrary install scripts on the user's behalf.

The freshness check runs no subprocess: it compares `node_modules/.package-lock.json` (npm's own hidden lockfile, written last by reify) against the visible lockfile's mtime — three `stat` calls. A project that declares no dependencies at all passes with no `node_modules` present.

Three conditions **skip** the phase rather than fail it — a project that does not use npm is not a broken project:

- no `package.json` in the resolved directory;
- another package manager owns the tree (pnpm/yarn/bun, detected by lockfile or a `packageManager` field in `package.json`, searched from the resolved directory **up to the project root** so a workspace package is recognized even though its lockfile lives at the repo root);
- npm is not on PATH (bootstrap does not install Node itself).

When remediation runs, it is `npm ci` if a lockfile exists, else `npm install`, with a 600s timeout. If `npm ci` refuses because `package.json` and the lockfile are out of sync, bootstrap does **not** fall back to `npm install` — a session-start hook must never rewrite a tracked lockfile — and instead reports the mismatch and tells the user to run `npm install` themselves.

Example:

```json
{
  "project_npm": {
    "subdir": "frontend"
  }
}
```

## `project_git_pull` -- Safe Fast-Forward of the Project Checkout

A **layered** manifest declares `project_git_pull` to have bootstrap update the project checkout to its upstream at the start of every pass -- but only when that cannot conflict. Like `project_npm`, it needs `--project-dir` and cannot be declared by a shipped plugin (it is not one of the `_MANIFEST_PHASES`).

```json
{ "project_git_pull": { "gate": "node scripts/update-gate.mjs", "gate_timeout": 120 } }
```

`true` enables a plain safe pull. An object may set `enabled` (default `true`; `{"enabled": false}` in a higher-priority layer such as `<project>/.claude/bootstrap.local.json` opts that machine out), `gate` (a shell command run in the checkout, see below), and `gate_timeout` (whole seconds, 1-3600, default 120). Any other value is a `project_git_pull` failure and nothing is pulled.

**It runs before the manifest phases.** The pull happens right after the layered manifest loads, before `env_vars` and every other manifest phase, so `tools`, `git_config`, `project_venv`, `project_npm` and the project's check/fix entries converge on the updated tree in the same pass. When the update moved HEAD, the manifest is reloaded, so a changed `.claude/bootstrap.json` also applies in that pass. `bootstrap run` does the same.

**The checks, in order.** Each non-update outcome is a fixed code decided from git exit codes and plumbing output, never from git's human-facing messages:

| Code | Meaning | Shown |
|---|---|---|
| `git-unavailable` | git is not installed (a fresh machine whose tools phase has not run yet) | log only |
| `not-a-repository` | the project directory is not in a git checkout | log only |
| `operation-in-progress` | a rebase, merge, cherry-pick, revert, sequence or bisect is under way, or conflicts are unresolved | notice |
| `detached-head` | HEAD is not on a branch | log only |
| `no-upstream` | the branch tracks nothing | log only |
| `fetch-failed` | fetching the branch's remote failed or timed out (60s) | notice |
| `current` | nothing to pull (local-only commits are reported in the log) | log only |
| `diverged` | local commits not on the upstream AND new upstream commits: a fast-forward is impossible | notice |
| `local-changes-overlap` | a staged, unstaged or untracked change sits on a path the update changes, or anything (an ignored file included) sits where the update adds a file or needs a directory | notice |
| `gate-declined` | the project's gate said "not now" | notice |
| `gate-failed` | the gate exited with any other status, timed out, or could not start | notice |
| `unsupported-filter` | an incoming file uses a git filter other than Git LFS: a smudge filter that fails mid-checkout aborts the merge with HEAD unmoved but tracked files already deleted, so a filter bootstrap cannot pre-verify blocks | notice |
| `lfs-unavailable` | an incoming file uses Git LFS and git-lfs is not installed | notice |
| `lfs-fetch-failed` | pre-downloading the incoming LFS content failed (600s limit) | notice |
| `ff-refused` | `git merge --ff-only` refused anyway -- git's own safety check is the backstop for anything the checks above did not predict. A refusal is not proof the tree is untouched, so the detail names any file the attempt left changed that was clean before it | notice |
| `updated` | fast-forwarded | notice |

Local changes on paths the update does not touch do NOT block: git carries them across a fast-forward untouched. The merge runs the repository's hooks exactly as a manual pull would (with a 1200s limit, since a post-merge hook may build); `updated` is decided by reading HEAD afterwards, so a hook that fails or times out after HEAD moved still reports the update.

**The notice.** Every outcome goes to `bootstrap.log` with its full diagnostics (all overlapping paths, git's own output). An update or a blocked update is also shown as one `<label> notice` line -- `project updated: main fast-forwarded 3 commit(s) to a1b2c3d`, or `project not updated [<code>]: <detail>`. It is never a fix-all item: nothing about a blocked update is bootstrap's to remediate, and the next pass simply tries again.

**The gate.** An optional project-owned veto for hazards git cannot see (for example: the update would change native sources whose prebuilt binary is not published yet). It runs after the fast-forward is known to be clean, in the checkout, with `BOOTSTRAP_PULL_FROM` and `BOOTSTRAP_PULL_TO` (full commit SHAs), `BOOTSTRAP_PULL_BRANCH` and `BOOTSTRAP_PULL_UPSTREAM` set. Exit `0` allows the update. Exit `75` declines it, and the last non-empty line of stdout -- reduced to printable ASCII and capped at 200 characters -- becomes the notice's detail, so the project, not bootstrap, owns that classification. Any other exit blocks as `gate-failed`.

## `agent_skills_link` — Codex Skill Discovery Link

A **layered** boolean opt-out for an automatic project-root behavior:
bootstrap links `<project>/.agents/skills` to `<project>/.claude/skills` so
the Codex CLI (which reads project skills from `.agents/skills`) can invoke
the same skills Claude Code reads from `.claude/skills`. Enabled by default
-- there is no opt-in field, only an opt-out.

```json
{
  "agent_skills_link": false
}
```

- **Type**: strict JSON boolean. `type(value) is bool` in the implementation
  (`plugins/bootstrap/bootstrap_lib/agent_skills_check.py`) -- `null`,
  strings, and numbers (including `0`/`1`) are invalid and produce a failure.
- **Absent or `true`**: automatic linking is enabled (the default).
- **`false`**: opt out for the root governed by that manifest layer.
- Layering follows the same 5-layer scalar-replacement precedence as every
  other layered field (project-local > project > user-local > user > legacy
  user), documented under "Layer Priority" below. Project `true` overrides
  user `false`; project `false` overrides user `true`; a user value applies
  only when no project layer overrides it.
- Root-local: this field is NOT dispatched through `_MANIFEST_PHASES` (that
  table's dispatch is truthy-gated, and `false` is the operative,
  meaningful value here), so it cannot be declared by a shipped plugin's
  own `bootstrap.json` -- only by a layered manifest
  (`~/.claude/bootstrap.json` or `<project>/.claude/bootstrap.json`), same
  restriction as `project_npm` above.

**Scope note (v1): current project root only.** The check links only when
the current project directory IS the git repository root (`git rev-parse
--show-toplevel` normalizes to the same path) -- Codex resolves a project
root by walking up from CWD to a `project_root_markers` entry, defaulting to
`.git`, so linking anywhere else would never be discovered by Codex. A
directory that is not a git worktree at all, or that is nested inside one,
is a quick-exit skip, not a failure. This also means a Perforce-only
workspace with no `.git` is skipped for v1, even though the Perforce
exclusion path is implemented in full -- a tree can be both git- and
P4-managed. Plugin install paths are explicitly out of scope: a plugin
cache directory is never a CWD and is not a git repo, so a link created
there would never be discovered by Codex.

Once `<project>/.agents/skills` exists (by any means -- bootstrap's own
link, or anything else), bootstrap performs exactly one `lstat` on later
passes and stops: it will not repair a dangling or misdirected link, will not
update VCS exclusions later, and will not preserve user content on a
user-requested deletion. Delete `.agents/skills` to make bootstrap rebuild it.

The sentinel is that CHILD, not the `.agents` parent. `.agents/` is shared --
Codex also keeps repo-level plugin config at `.agents/plugins/marketplace.json`
-- so an existing `.agents` is adopted (bootstrap creates it only when absent,
and its cleanup removes it only when the same attempt created it) rather than
read as an opt-out. Anything other than a directory at `.agents` is a failure
carrying the OS message, not a silent skip.

See `plugins/bootstrap/skills/bootstrap/references/engine-internals.md` for
the check/fix/re-check flow and `remediation-reference.md` for failure
handling.

## `links` -- Project Links to Ignored Paths

A **project-layer** list. Bootstrap makes each declared project path a
directory symlink (an NTFS junction on Windows when a symlink cannot be
created) to a target outside the project. The case it exists for is a Git
worktree: a path such as `dev/tasks` is an ignored link into a private
repository, so a fresh checkout or worktree has no such link until something
makes it.

```json
{
  "links": [
    {"path": "dev/tasks", "target": "$DEVROOT/tasks/plugins-kit"}
  ]
}
```

- `path`: relative POSIX path inside the project. No empty, `.` or `..`
  component, no backslash, colon or `.git` component.
- `target`: absolute directory, expanded with `$VARS` and `~`
  (`env_features.expand_env_path`). An unresolved variable is an `invalid`
  failure, never a guess. The target must be outside the project.
- Unknown keys in an entry are `invalid`.
- **Provenance.** Only `<project>/.claude/bootstrap.json` is read. A `links`
  value in `~/.claude/bootstrap.json`, in a `.local` layer, or in a plugin
  manifest is ignored, and the pass logs one action entry saying so. The
  merged manifest cannot say which layer a value came from, so the engine
  step (`_run_project_links_check`, Step 3d4) reads the project file
  directly. The step is not in `_MANIFEST_PHASES`.
- **Duplicates are rejected.** Two entries naming the same path (compared
  case-insensitively), or one path inside another, make every entry involved
  `invalid`; none of them is created.
- **Ignored paths only.** Bootstrap creates a link only where
  `git check-ignore` reports the path ignored. A path git does not ignore (or
  a project that is not a Git work tree) is `not_ignored` and untouched.
- **Containment.** Every existing parent directory must be a real directory;
  a parent that is a symlink or junction is `invalid`. Missing parents are
  created and removed again if the link then fails.
- **Nothing is replaced.** A path that links elsewhere is `wrong_target`; a
  path that exists and is not a link is `not_link`. Both are reported and left
  untouched.

Check statuses (`bootstrap_lib/project_links_check.py`): `ok_same`
(already linked; a verbose-only ok entry), `fixable` (created; an action
entry, then re-checked), and the failures `wrong_target`, `not_link`,
`target_missing`, `not_ignored`, `invalid`. Each failure is
`type="project_links"` with `persist_across_sessions=True`, so a declaration
that cannot be satisfied is shown every session until fixed. Every
declaration produces exactly one log entry per pass.

An older bootstrap ignores the `links` key (only `_MANIFEST_PHASES` keys are
dispatched), so a declaration is inert until bootstrap 0.169.0 is installed.

## `shared_libs` / `shared_lib_imports` — Cross-Plugin First-Party Libraries

These two keys let one plugin reuse another plugin's first-party Python library **without declaring a dependency on the owning plugin** (reuse-by-availability). The engine shares the library SOURCE via a `.pth` file; it does NOT install third-party dependencies — each importing plugin declares those itself in its own `pyproject.toml` (a static test, `tests/bootstrap/test_dependency_completeness.py`, catches omissions).

**Owner side — `shared_libs`** (the plugin that owns the library):

```json
{
  "shared_libs": [
    {"name": "example_lib", "src": "lib"}
  ]
}
```

- `name` — the importable top-level package name. Identity key for layered merge.
- `src` — directory (relative to the plugin root) that contains the package; the package itself lives at `<plugin_root>/<src>/<name>/`. Use `"."` when the package sits directly under the plugin root (e.g. `bootstrap_lib`).

For each entry the engine syncs the package source to a **stable, version-independent** location, `~/.claude/plugins/data/plugins-kit/_shared_libs/<name>/<name>/` (a clean re-sync that prunes deleted/renamed modules, content-hash cached); the owner verifies that the published copy imports once per republish in its own venv, and writes a `<name>.pth` (pointing at `_shared_libs/<name>/`) into the **standalone Python's** site-packages. A consumer's cached link is not re-verified each pass; its own `venv.check_imports` guards its environment.

**Invariant: staging must not narrow published access.** A published package must remain traversable/readable by every principal that can traverse/read the marketplace data root; staging must not replace inherited access with a protected owner-only ACL. On Windows, CPython >= 3.12.4 maps `tempfile.mkdtemp`'s explicit `0o700` mode to a protected ACL, and `os.replace` preserves that ACL across the atomic swap into the published location, so a sandboxed principal that only inherits access via the parent's ACEs (e.g. a Codex worker) cannot read the package -- staging instead uses `_make_stage_dir` (`bootstrap_lib/shared_lib.py`), which inherits the parent directory's ACL. Windows regression coverage: `tests/bootstrap/test_shared_lib.py::TestStageDirAcl`.

**Consumer side — `shared_lib_imports`** (a plugin that wants the library on its own venv):

```json
{
  "shared_lib_imports": ["example_lib"]
}
```

A plain string list of library names (deduplicated-unioned across config layers). For each name the engine writes a `<name>.pth` into THIS plugin's own venv (`<plugin_data_dir>/.venv`) pointing at the shared location. The consumer names only the LIBRARY, never the owning plugin -- the location is derived from the name, so reuse stays decoupled from the owner.

**Stable link, no swap under a running process**: the `.pth` names the version-independent `_shared_libs/<name>/`, so an owner version bump never rewrites a `.pth` (standalone or consumer venv). Each publish also lands an immutable generation, `_shared_libs/<name>/.generations/<id>/<name>/`, and points `_shared_libs/<name>/.current` at it; the `.pth` resolves that pointer once, when an interpreter starts. A process that is already running keeps the generation it started with -- a submodule it first imports after the publish still comes from that generation -- and the next process started gets the new version. Superseded generations are kept for 7 days, then pruned by a later publish. The stable `_shared_libs/<name>/<name>/` copy is still updated in place on every publish; see [library-consumption.md](library-consumption.md) for what that means to a consumer that reads it directly.

**Revocation**: a link is removed when its declaration is. Before the venv check, each pass removes every `<name>.pth` that bootstrap wrote into this plugin's venv (content exactly equal to what bootstrap writes for that name) when `shared_lib_imports` no longer lists `<name>` -- including when the key is dropped altogether. The same applies to a `project_venv`'s links against its merged `shared_lib_imports`. The owner's sync records itself in `_shared_libs/<name>/.owner`; the standalone interpreter's `<name>.pth` is removed only when that recorded owner is installed and its `shared_libs` no longer names `<name>`. Each removal is an action entry in the log; a `.pth` bootstrap did not write is never touched, and a published `_shared_libs` tree is never deleted. A malformed `shared_lib_imports` value revokes nothing. Details: [library-consumption.md](library-consumption.md#a-link-is-removed-when-its-declaration-is).

**Ordering / eventual consistency**: the consumer link runs AFTER the `venv` handler (so the venv exists as the `.pth` target) but a consumer may be processed before its owner in a given session. A not-yet-published library is a soft skip (logged, not a failure) that self-heals on the next session; the runtime `bootstrap_guard` covers the installed-but-not-yet-provisioned window.

**Source only**: a `.pth` shares first-party SOURCE, not third-party deps. If `example_lib` needs `openai`, the plugin that imports it (under the interpreter that runs the importing script) must declare `openai` in its own `pyproject.toml` + `venv.check_imports`.

## `fonts` — Per-User Font Installation

A plugin declares a `fonts` array to ensure a font (e.g. a Nerd Font for
statusline glyphs) is installed. Installation is **unprivileged on every
platform** — no UAC, no `sudo` — so it runs silently inside the
non-interactive SessionStart hook:

| OS | Install location | Registration |
|----|------------------|--------------|
| Windows | `%LOCALAPPDATA%\Microsoft\Windows\Fonts` | HKCU `…\CurrentVersion\Fonts` + `AddFontResourceW` |
| macOS | `~/Library/Fonts` | none needed |
| Linux | `~/.local/share/fonts` | `fc-cache -f` |

```json
{
  "fonts": [
    {
      "name": "JetBrainsMono Nerd Font",
      "match": "*JetBrainsMono*NerdFont*",
      "download": {
        "url": "https://github.com/ryanoasis/nerd-fonts/releases/download/v3.4.0/JetBrainsMono.tar.xz",
        "sha256": "ef552a3e638f25125c6ad4c51176a6adcdce295ab1d2ffacf0db060caf8c1582",
        "archive_type": "tar.xz"
      }
    }
  ]
}
```

| Field | Required? | Description |
|-------|-----------|-------------|
| `name` | Yes | Display name; also the merge identity key |
| `match` | No (defaults to `name`) | Case-insensitive glob matched against installed font **filenames** (scanned across per-user and system font dirs). When a match exists, the font is considered installed and nothing is downloaded |
| `download.url` | Yes (to install) | Archive of font faces (`.zip` / `.tar.gz` / `.tar.xz`). All `.ttf`/`.otf` members are extracted and flattened to basename |
| `download.sha256` | Yes (to install) | Verified before extraction; a mismatch installs nothing |
| `download.archive_type` | No | Autodetected from the URL extension when omitted |

**Behavior**: detect → (present) log an ok entry / (absent) download, verify,
extract every face into the per-user font dir, register, re-check. Fonts are
OS-agnostic, so `download` is normally a flat `{url, sha256}`; a per-OS nesting
(`{"windows": {...}, "macos": {...}}`) is still honored for the rare case it's
needed. A missing font is **cosmetic** (glyphs fall back to ASCII/emoji), so a
failed download logs an action line and retries next session rather than
surfacing a blocking fix-all item. After install, restart the terminal so it
picks up the new font.

## `env_vars` — Persistent Environment Variables

Declares environment variables that software provisioned by bootstrap needs.
Valid in every manifest layer; entries merge by `name` (higher layer's value
wins), so a machine-local `bootstrap.local.json` can override a single
variable's value with a one-line entry.

```json
{
  "env_vars": [
    {"name": "DEVROOT", "value": "~/Dev"}
  ]
}
```

Both fields are required strings. A leading `~` in `value` expands to the
user's home at apply time, so committed manifests stay identity-free.

**Processed first.** `env_vars` is the first manifest phase in every pass (only a layered `project_git_pull`, which is not a manifest phase, runs before it) —
install commands in any later phase (e.g. a tool `install` invoking
`$DEVROOT/...`) see the variables.

**Semantics per entry**, every pass:

1. **Live export**: set in the engine process (same-pass install commands
   inherit it) and appended as an export line to `$CLAUDE_ENV_FILE` (same
   reach as the `<PLUGIN>_ROOT` export -- subsequent Bash tool invocations
   in the session see it).
2. **Persistence** (skipped when already in the wanted state, which logs an
   ok entry): on macOS the `export NAME='value'` line (the value shell-quoted,
   so `$`, quotes and spaces round-trip literally) is written/updated
   **in place** in `~/.zshrc` and `~/.bashrc` (Ubuntu: `~/.bashrc`) — a
   value change replaces the existing line rather than appending a stale
   duplicate. On Windows the variable is written to the User-scope registry
   (`HKCU\Environment`), same direct-winreg idiom as the PATH linkage. The
   post-set re-check is authoritative; a persistence failure surfaces as a
   fix-all item.

**PATH is not an env_vars concern**: PATH modification belongs exclusively to
`path_entries` and the tool→PATH linkage. Do not declare PATH (or PATH-like
prepend/append edits) as an `env_vars` entry — the engine rejects an entry
named `PATH` (any case) as a hard failure before any export or write.

**`env_vars` is bootstrap.json's alone.** Environment variables are a
provisioning concern (software can require a variable to run correctly), so
`env_vars` lives here and nowhere else — the sibling `env.json` personalization
manifest (below) has **no** `env_vars` section, and no `env.json` section
touches PATH. This keeps a variable present on every pass where `bootstrap.json`
runs, including passes where the env gate skips `env.json` entirely.

## `profiles` / `profile` -- Named Manifest Bundles

`profiles` (an object, keyed by profile name) declares named bundles of manifest
content; `profile` (a string) selects one of them. Together they let a team ship
several manifest shapes -- an "engineer" profile with a heavier toolchain, a
"designer" profile without it -- from the same set of layered files, with each
machine choosing which one applies.

```json
{
  "profiles": {
    "engineer": {
      "description": "Full toolchain for engine and tools work.",
      "tools": [{"name": "node"}]
    },
    "designer": {
      "description": "Content tools only.",
      "extends": ["base_tools"]
    },
    "base_tools": {
      "tools": [{"name": "git"}]
    }
  }
}
```

**Where `profiles` may be declared.** Any of the four layered `bootstrap.json` /
`bootstrap.local.json` files. Entries deep-merge across layers by profile name,
the same generic object deep-merge every other object-valued section gets -- a higher-priority layer can
add fields to, or override fields of, a profile a lower layer already declared.

**Profile name.** `^[a-z0-9][a-z0-9_-]{0,31}$` -- lower-case letters, digits,
`-` or `_`, 1-32 characters. `none` is reserved (it means "the base manifest,
no profile") and `unset` is reserved (the cleared selection, below); neither
can name a profile.

**A profile entry's fields:**

| Field | Type | Meaning |
|---|---|---|
| `extends` | list of strings | Parent profile names, applied before this one |
| `description` | string | Shown to the user when a profile choice is offered |
| anything else | any manifest section | Overlaid onto the base manifest when this profile is applied |

A profile body may not itself declare `profiles` or `profile` -- profiles do
not nest, and a body that tries is a validation error.

**Applying a profile.** The selected profile's `extends` chain is linearized
depth-first, parents before the child, each name appearing once even when
reached through more than one path (a diamond is applied once, not twice).
Each member of the chain is then overlaid onto the merged base manifest, in
chain order, using the identical merge semantics the four layers use (see
Merge Semantics below) -- arrays union by identity key, objects deep-merge,
scalars override. `profiles` and `profile` are stripped from the effective
manifest regardless of outcome, so no later phase can see or act on them
directly.

**Where `profile` is honored.** Only in the two `bootstrap.local.json` files --
`~/.claude/bootstrap.local.json` (user) and
`<project>/.claude/bootstrap.local.json` (project, wins over user) -- because a
selection is a per-machine choice. A `profile` key in `~/.claude/bootstrap.json`
or `<project>/.claude/bootstrap.json` is ignored, with a visible warning naming
the file that carried it: a committed, checked-in manifest must never decide a
per-checkout choice. The reserved value `"none"` selects the base manifest
explicitly and is never re-prompted.

**Validation errors** (any one of these makes the whole `profiles` declaration
unusable -- the base manifest still provisions, nothing from `profiles` is
applied, and the error is reported):

- an invalid profile name (does not match the name pattern, or is `none`)
- a profile body that is not an object
- a profile body that declares `profiles` or `profile`
- `extends` that is not a list of strings
- `extends` naming a profile that is not declared
- `extends` naming the profile itself
- an inheritance cycle among `extends` (reported as the path around it)
- `profiles` present but not an object

**The six resolution statuses**: `no_profiles`, `unselected`, `none`, `selected`, `unknown`,
`invalid`. `no_profiles` applies whenever the merged `profiles` object is
empty, regardless of what `profile` says -- a project that never adopted
profiles is never warned about, prompted about, or failed for a stale
`profile` key left in someone's local file.

**Where the selection is written.** A new selection (via `bootstrap profile
set`, see bootstrap-cli.md) is written beside the highest layer that declares
`profiles`: if any project layer (`<project>/.claude/bootstrap.json` or its
local sibling) declares `profiles`, the selection is written to
`<project>/.claude/bootstrap.local.json`; otherwise it is written to
`~/.claude/bootstrap.local.json`. A project-local write is also excluded from
Git (an `info/exclude` rule, the same mechanism `agent_skills_link` uses for
its own generated link), because it is a per-machine choice like every other
`bootstrap.local.json` value.

**Reserved `profile: "unset"`.** `bootstrap profile clear --all` writes
`"unset"` to the project-local file. It means "nothing selected" (status
`unselected`) and, being the highest local layer, masks a `profile` left in
`~/.claude/bootstrap.local.json`. It is a stored state, never a selectable
name: `profile set` and `profile apply` refuse it.

**`profile_prompt`.** A boolean in the project's TRACKED
`<project>/.claude/bootstrap.json`. `false` stops bootstrap's built-in profile
prompt for that project, for a team that runs its own profile setup (it can
drive `bootstrap profile choices` / `apply`). It affects only the prompt:
declared profiles, a recorded selection and tier handling still apply. Read
from any other layer it is ignored with a warning naming the file, because it
would switch the prompt off for every project. A non-boolean is ignored with a
warning. `profile_prompt` is stripped from the effective manifest.

### Plugin tiers

A `plugins[]` entry in a profile body (or the base manifest) may carry a tier.
Tiers act only while a profile is `selected`; in every other status a tiered
entry behaves as `install: "manual"`: kept up to date, never installed, never
removed.

| Field | Type | Meaning |
|---|---|---|
| `tier` | string | `required`, `recommended` or `not_recommended` |
| `why_install` | string | One line: the reason to install. Required for `recommended` and `not_recommended` |
| `why_skip` | string | One line: the reason not to install. Required for `recommended` and `not_recommended` |

The why lines must hold printable ASCII, at most 200 characters; they are
shown to the user when the question is asked.

- `required`: installed at local scope on every pass when absent, never asked.
- `recommended`: asked only when not installed. A yes installs it at local
  scope; a no leaves it uninstalled. An answered plugin is not asked again.
- `not_recommended`: never installed. Asked only when installed. A yes keeps
  it; a no uninstalls it.

An entry with `enabled: false` is never installed by a tier.

**Authoring rule: tiered entries are `install: "manual"`.** A tiered entry
must declare `install: "manual"` (and a `ref`); anything else is a lint error.
An engine that predates tiers ignores `tier` and the why fields, so a
`manual` entry is never installed or removed by it. The tier-aware engine
ignores the authored `install` value and decides the mode and scope itself
(`auto` at `local` scope when it installs).

**`plugin_choices`.** The recorded answers, written by `bootstrap profile
apply` into `<project>/.claude/bootstrap.local.json` and honored only there
(any other layer is ignored with a warning). Shape:

```json
{
  "profile": "designer",
  "plugin_choices": {
    "profile": "designer",
    "answers": {
      "mkt:plugin": {"want": false, "decided": "2026-10-16", "scope": "user"}
    }
  }
}
```

`want` is a boolean; `decided` is the answer date; `scope: "user"` appears
only on a `want: false` answer the user confirmed for a user-scope install.
The answers are bound to the profile named in `plugin_choices.profile`. Any
write that changes the selection, or removes it, drops `plugin_choices` in the
same write, so switching away and back never revives earlier answers;
re-writing the same profile keeps them. A malformed record is ignored with a
warning, and the user is asked again.

**Switching profiles retires plugins.** When `bootstrap profile apply`, `profile
set` or `profile clear` (with or without `--all`) changes the selection, the project's
`.claude/bootstrap.local.json` gets `uninstall: true` entries (see
[`uninstall`](#uninstall)) merged into its `plugins` list, in the same atomic
write as the selection when that file is the target:

- **Written:** every plugin the OLD profile's effective chain (its `extends`
  parents included) tiers `required` or `recommended` that the NEW selection
  (the base `plugins[]` included, local layers too) does not WANT installed.
  Wanted is the conflict test below: `install: "auto"`, tier `required`, tier
  `recommended` unless answered no (a `not_recommended` listing also keeps the
  plugin, see the last bullet). Merely being listed is not wanting: a bare
  `install: "manual"` entry
  (what bootstrap self-registers in `~/.claude/bootstrap.local.json` for each
  dependent plugin) does not keep a plugin. The new selection is another
  profile, `none` or `unset`. Re-selecting the same profile, or choosing a
  profile when none was selected, writes none.
- **Removed:** an existing `uninstall: true` entry in that file for a plugin the
  NEW profile tiers `required` or `recommended`. An entry that carries other keys
  only loses its `uninstall` mark.
- Other entries and keys in the file are preserved. Tracked `bootstrap.json`
  and `settings.json` are never written, and project scope is never touched.
- `apply` and `set` then run their pass, which carries the entries out; `clear`
  runs no pass, so the next pass does. A plain `clear` that merely re-exposes
  the same profile from the user-level file writes none. A hand-edited
  `profile` key writes no entries.
- A plugin the new profile lists as `not_recommended` gets no entry: the tier's
  own question and answer decide it.

**Uninstall semantics.** A `want: false` answer on an installed
`not_recommended` plugin is acted on every pass without further confirmation:
- `local` scope installs for this project are uninstalled.
- `user` scope installs are uninstalled only when the answer carries
  `scope: "user"`; otherwise they are reported as unsatisfied.
- `project` scope installs (enabled by the tracked `.claude/settings.json`)
  are never removed; they are reported as unsatisfied.
- Duplicate records of one target collapse to one uninstall.
- Unsatisfied removals are reported on every pass until the inventory agrees.
  Satisfaction is never recorded; each pass recomputes from the installed
  inventory. A failed uninstall is a pass failure and recurs next pass.
- An unreadable inventory for a plugin is a failure for that plugin, never
  taken to mean "not installed".

## Variable Expansion

Variable references are expanded by the engine from plugin context and config:

| Variable | Source |
|----------|--------|
| `${plugin_root}` | Plugin's install path |
| `${data_dir}` | Plugin's data directory |
| `${uproject_dir}` | From plugin config (if applicable) |

## Python inside manifest commands

A `tools[].check`/`install` command, or an `env.json` `env_checks[].check`/`fix`
command, that needs Python must invoke it through the interpreter variables the
engine exports every pass -- never bare `python`/`python3`/`py`, and never a
`${python}` manifest variable (no such variable exists: these commands are
opaque shell strings the engine hands to `bash -c` unsubstituted, so none of
the substitutions in the "Variable Expansion" table above reaches them):

    "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}"

A bare command word is flagged by a manifest lint pass -- a displayed action
entry for a shipped plugin manifest, a log-only entry (never displayed) for a layered or
env.json manifest. Full contract, per-shell forms, and the visibility table
across every call site: references/python-interpreter.md.

## `install` — Per-OS Install Methods

The `install` block answers "how do I install this tool on OS X" per OS. Its
keys are exactly the `detect_os()` values — `macos`, `ubuntu`, `windows` (an
exact-match lookup; a `darwin`/`linux` key silently never fires). Each per-OS
**value** is one of two shapes:

- an **opaque command string** — a shell command run verbatim, or one of the
  two string sentinels, `manual` and `skip`;
- a **structured manager object** — one of `scoop` / `brew` / `apt` / `command`.

Both shapes are normalized to a canonical object at parse time
(`_normalize_tool_entry`, in memory — never rewritten to disk), so a manifest
may mix strings and objects freely and every legacy spelling keeps parsing.

```json
{
  "name": "kitty",
  "install": {
    "macos":   {"brew": {"cask": "kitty"}, "check": "test -d /Applications/kitty.app"},
    "ubuntu":  {"apt": "kitty"},
    "windows": {"scoop": "extras/kitty"}
  }
}
```

### The object forms

| Form | OS | Meaning |
|------|----|---------|
| `{"scoop": "bucket/pkg"}` | windows | Install via Scoop (userspace, no admin). `bucket/pkg` is the existing Scoop grammar. |
| `{"scoop": "bucket/pkg", "elevated": true}` | windows | A Scoop package whose manifest is admin-gated (a `pre_install` `is_admin` check, e.g. `extras/tailscale`). Without privileges the install is **deferred** into the fix queue (a `powershell -Command 'scoop install …'` task the fix runner executes elevated), never attempted unelevated. |
| `{"brew": "formula"}` | macos | `brew install <formula>` (string shorthand = formula name). |
| `{"brew": {"cask": "name"}}` | macos | `brew install --cask <name>`. |
| `{"brew": {"formula": "name", "tap": "user/repo"}}` | macos | `brew install <tap/>name`; `formula` XOR `cask`, `tap` optional. |
| `{"apt": "pkg"}` | ubuntu | `apt-get install -y <pkg>` (string package name only; elevation implied). |
| `{"command": "…", "elevated": true\|false}` | any | Opaque shell command; `elevated: true` routes it through the fix queue when privileges are missing. The command is carried as data and reaches `bash -c` as one argument, so it may contain double quotes and may spell `~` / `$HOME` (the runner restores the invoking user's `HOME` inside the sudo, so a tilde means *your* home, not root's). |
| `"…"` (bare string) | any | Exactly equivalent to `{"command": "…", "elevated": false}`. |
| `"manual"` (sentinel) | any | No unattended installer: bootstrap **verifies** the tool resolves on PATH but never tries to install it. Not a fix-all item. |
| `"skip"` (sentinel) | any | Not applicable on this OS: the entry is skipped entirely (no check, no install, verbose-only log line). Use for tools wanted only on some OSes. Omitting the OS key instead means "must already resolve on this OS" and surfaces a FAILED item when it does not. Canonical object form: `{"skip": true}`. Do not declare both `"skip"` and a same-OS `download` block. |

Set `"timeout"` in a command object to shorten the 600-second default deadline.
Use a whole number of seconds from 1 to 600. For example,
`{"command": "npm ci", "timeout": 120}` gives the installer two minutes.
Bootstrap stops the installer on timeout and checks whether the tool is
available. The deadline applies to commands Bootstrap runs directly.

**Legacy `download.<os-arch>.scoop` is deprecated but still read.** The
normalizer promotes the host-resolved `download.…​.scoop` entry to
`install.<os>.scoop` in memory (and strips it from the `download` block), so old
manifests behave identically. New manifests should declare `install.<os>.scoop`
directly. Scoop takes precedence over any command spelled at the same
`install.<os>` key (this matches the dispatch order below), so an entry that
declares both `install.windows: "manual"` and a scoop package installs via
Scoop.

### Runtime precedence

For a tool that is not already resolvable, the engine dispatches an ordered
strategy table (`_INSTALL_STRATEGIES`), taking the **first** that applies:

0. **skip** (`install.<os> == "skip"`) — the entry is not processed on this OS
   (no check, no install, no failure; a verbose-only log line).
1. **resolve** — `installPath` candidates → `check` command → `which` (see Tool
   resolution below). A resolved tool records its path, is linked onto PATH, and
   nothing is installed.
2. **scoop** (`install.<os>.scoop`) — Windows only.
3. **brew** (`install.macos.brew`) — macOS only.
4. **apt** (`install.ubuntu.apt`) — Ubuntu only.
5. **url download** (`download.url` + `download.sha256`) — our own copy under
   `~/.local`. A failed download **falls through** to step 6.
6. **install command** (`install.<os>.command`, or the `manual` sentinel).

The three managers (scoop/brew/apt) are **mutually exclusive by OS** — each
strategy reads only its own host's install value — and all run **before** url
download, matching the per-OS ladder "manager > download > command". After any
install attempt the tool is re-checked regardless of the installer's exit code.

### Manager availability

- **scoop** is provisioned **lazily** — the first scoop-backed entry installs
  Scoop (no admin, no UAC). A scoop failure surfaces a per-item `scoop_failed`.
  Failure detection does **not** trust scoop's exit code alone: `scoop install`
  can exit 0 after an `ERROR …` line (e.g. an admin-gated `pre_install` that
  `error`s and `break`s, leaving a broken `~/scoop/apps/<pkg>` behind with no
  shim), so error/`install failed` text in the output — or a missing shim after
  an otherwise-clean install — is reported as a failed install carrying the
  captured scoop error. Admin-gated packages must declare
  `{"scoop": …, "elevated": true}` (see the object forms above) so the install
  defers to the fix queue instead of failing unelevated.
- **brew** is **never auto-installed** (`ensure_brew` is detect-only). When brew
  is missing while a brew-backed entry is pending, the entry surfaces a
  `brew_failed` item AND signals the fix queue to lead the macOS queue with a
  `brew_installer` task running the official Homebrew installer (one user-run
  step; brew entries then install unattended on the next pass).
- **A cask whose install needs root is never attempted in the hook.** Before
  installing a cask the engine asks `brew info --json=v2 --cask <token>` whether
  its artifacts include a `pkg` (installed with `sudo /usr/sbin/installer`) or a
  `sudo: true` `installer` script. If so the entry defers immediately with a
  `brew_cask` descriptor instead of running an install that cannot possibly
  succeed without a terminal. The query is metadata-only (it reads the cloned
  cask tap and downloads no payload) and **fails open** -- an unrecognised cask
  installs inline exactly as before. The backstop for anything the query misses
  is the sudo/TTY failure signature: a cask install that dies with `a terminal
  is required to read the password` is re-routed to the same descriptor and
  brew's raw transcript is suppressed from the failure message.
- **apt** always needs root — see elevation below. The backend runs `apt-get
  update` **once per pass**, immediately before the first *direct* apt install it
  performs, so a stale/empty package index does not fail an installable package.
  It is a single per-pass guard — not per package, and not on the deferred path
  (there the runner's own `apt` task opens with the update instead).

**Declare a `check` command on cask entries.** A GUI cask (e.g.
`google-chrome`, `kitty`) usually has no CLI binary on PATH, so the resolve step
can't detect it and the re-check after `brew install --cask` also can't. For a
cask the engine therefore **trusts brew's success without a passing re-check**
(cask-only leniency; a *formula* whose re-check fails is still a `brew_failed`).
The consequence: a cask **without** a `check` re-runs `brew install --cask …`
on **every** post-cooldown pass (a slow no-op). Add a `check` (e.g.
`"test -d /Applications/kitty.app"`) so the resolve step short-circuits once the
app is present.

### Elevation behavior

Bootstrap runs as a **non-interactive SessionStart hook**, so it must never
prompt for a sudo password or trigger a UAC dialog. Before running any operation
that needs privileges it probes: `sudo -n true` (root/passwordless-sudo) on
Ubuntu/macOS, an admin-token check on Windows.

- **Privileges available** → the operation runs **directly** (unchanged
  behavior). On Christina's Ubuntu machines env-config's sudoers rules make
  `sudo -n` pass, so apt entries install silently in the hook.
- **Privileges missing** → the strategy **defers** instead of attempting. It
  records a persistent per-item `needs_elevation` failure carrying a structured
  `elevation` descriptor (`{method: apt|command|brew_cask|brew_installer|path_prune,
  os, id, label}`). Not every descriptor is about privilege: `path_prune` needs none
  (`HKCU` is the user's own hive) and is deferred for **consent**, because it
  deletes PATH entries.

A `command` or `path_prune` descriptor may also carry **`opportunistic: true`**:
piggyback-only housekeeping. The task rides the queue and executes whenever the
runner is launched for other work, but a queue containing only opportunistic
tasks surfaces **no nag at all** (no aggregate item, no fix-all offer) — the
queue just waits on disk for the next real deferral. The dead-PATH prune is the
built-in example; see the fix-queue section of remediation-reference.md.

The descriptor's **`label`** is the one field a human reads — it is what the
session message lists and what the runner's plan prints, so it must stand alone
without the surrounding prose. Its source: an entry's optional `description`,
else the entry's `name` (tools read `Install <name>`).

At the end of the pass the engine harvests every `elevation` descriptor for the
current OS into **ONE queue file**, plus a small launcher shim:

- **Location**: `<data_dir>/elevate/queue.json`, with
  `<data_dir>/elevate/bootstrap-fix.{sh|bat}` beside it.
- **Regenerated every pass** from the current descriptors; **both are deleted**
  when nothing is deferred — the offer disappears once the deferred ops succeed.
- **Contents**: typed tasks, not shell text. Each carries `id`, `kind`
  (`command` | `apt` | `brew_installer` | `path_prune`), `label` and
  `elevated`, plus its payload (`command`, `packages`, `entries`, …), and the
  `bash` path the engine resolved at write time (an elevated console's PATH may
  lack Git's bin dir). Tasks are ordered **quickest first** (`cost: quick|slow`),
  so the local config fixes land while the user watches instead of queueing
  behind a multi-GB download.
  Order: the Homebrew installer first when macOS needs it, then **one** `apt`
  task carrying all queued packages (a single `apt-get install` resolves
  co-dependent packages that would fail installed one at a time), then the
  deferred commands in pass order.
- **An env.json-derived task (`env_check:<name>`, `symlink:<name>`) carries
  `entry_sha256`**, the fingerprint of the entry it came from. A later rewrite
  drops it, and the runner refuses it, once its origin's env.json no longer
  declares that entry unchanged -- see
  [remediation-reference.md](./remediation-reference.md#the-fix-queue-and-its-runner).
- **The runnable is `bootstrap_lib/fix_runner.py`**, not a generated script. It
  prints the plan, executes each task, continues past a failure, and reports a
  summary. The shim just invokes it. Full behavior — task kinds, the plan, exit
  codes — is in
  [remediation-reference.md](./remediation-reference.md#the-fix-queue-and-its-runner).
- **Privilege is per task, not per run.** On Unix the runner runs **as you** and
  wraps only `elevated` tasks in `sudo`; on Windows the engine launches the whole
  runner elevated in one UAC hop (UAC preserves the user profile, so `elevated`
  is effectively advisory there). `brew_installer` is never elevated — the
  Homebrew installer refuses to run as root and elevates itself where it needs to.
  A `brew_cask` task is likewise **not** elevated: `brew` refuses to run as root,
  so it runs as you and elevates only its own install step.
- **A task may carry an `explain` briefing.** The one-line plan label is enough
  for a symlink; it is not enough for an operation about to ask for the user's
  password. A task with `explain` gets its full briefing printed after the plan
  and **before any task runs** -- the exact command, what needs root and by what
  mechanism, why bootstrap could not do it unattended, and the cask's own
  caveats -- followed by a hold: `Press ENTER to continue, or Ctrl-C to abort.
  Nothing has run yet, and aborting changes nothing.` Ctrl-C (or no console to
  confirm on) exits `EXIT_ABORTED` (4) with nothing attempted; the queue stays
  on disk and is re-offered next session.

Because the commands are **data**, they reach bash as a single argv element
(`bash -c <command>`) and are parsed exactly once, never spliced into shell text.
Two constraints of the code generator this replaced are therefore gone: a queued
command **may contain double quotes** (the old renderer rejected them outright),
and `~` / `$HOME` are **not** pre-expanded at write time (nothing runs under
`sudo bash` with `HOME=/root` any more).

One aggregate `elevation_script` fix-all item names the queued labels and how to
run them; the per-item `needs_elevation` failures persist alongside it but are
**suppressed from the message's numbered list** while the aggregate exists — it
speaks for them. (If no aggregate was written they surface raw, so nothing
vanishes silently.) All of them clear via the normal re-check on the next session
once the queue has run. There is **no `fixed` ritual on this path**: a non-clean
result re-runs the checks every session until they pass, so confirming would be
redundant.

**fix-all runs the queue itself (Windows).** Typing `fix-all` is user consent for
elevation: the interactive re-run of the engine carries the `--fix-all` flag
(`bash <plugin_root>/hooks/sessionstart/session-bootstrap.sh --console
--fix-all`), and on Windows an engine pass in that mode with a non-empty queue
**launches the fix runner itself** via `Start-Process -Verb RunAs -Wait` on the
engine's own interpreter — the UAC prompt is then a direct consequence of the
user's typed command, not a "go double-click this file" errand. Launching the
runner elevated up front means the shim's own UAC self-relaunch never fires, so
the wait covers the real elevated process. The wait is bounded by what the queue
declares (the sum of the tasks' `timeout`s, plus grace for answering UAC and for
the runner's closing keypress — never less than ~15 minutes). On
success the engine spawns a re-check pass (without `--fix-all`, so it can never
re-prompt) and the elevated items clear in the same fix-all cycle; on
decline/failure/timeout the item reports the outcome and falls back to the
run-it-yourself shim.

**The runner's window narrates, and waits.** It prints the plan (numbered,
quickest first, with the downloads flagged), then per task a `[n/N]` header, the
command, and an explicit `-> done` / `-> FAILED` verdict — a step with no verdict
is indistinguishable from a skipped one to the person watching. It then holds
until the user presses **Space or Enter**, on success as well as failure: this
window is the only account the user gets of what ran elevated on their machine,
and it is spawned detached, so closing it on success would hide exactly the runs
that had nothing to complain about. SessionStart passes never carry `--fix-all` and never
launch or prompt. Ubuntu/macOS keep the shim instruction even under `fix-all`:
the run has no TTY for a foreground `sudo` prompt.

### Non-Ubuntu Linux fails fast

`detect_os()` confirms Ubuntu via `/etc/os-release` (any `ID`/`ID_LIKE`
mentioning `ubuntu`, which keeps Ubuntu-on-WSL and apt-based derivatives
working). A genuinely different Linux distribution — or a host with no readable
`/etc/os-release` — raises `UnsupportedPlatformError` with a descriptive message
rather than silently receiving Ubuntu/apt install commands that would be wrong
for it. This is a deliberate, user-ratified behavior change.

## Tool resolution: `installPath`, `check`, and PATH linkage

A tool entry is resolved in this order: **`installPath` candidates** (file
exists) → **`check` command** (exit 0) → **`shutil.which(name)`** (on PATH).
First hit wins. A tool that resolves on disk but whose directory is not on PATH
is **auto-linked onto PATH** by the engine (see "Tool → PATH linkage" below) —
"installed but not reachable by name" is treated as actionable, not done.

### `installPath` — one dir or a list

Tells the engine where the binary lives (or will live after install). Solves the
chicken-and-egg case where a tool is installed to a known directory not yet on
PATH at check time. Accepts a single string **or a list of candidate dirs**
(tried in order — useful when an installer may land in more than one place):

```json
{"name": "node", "installPath": "~/.local/share/node", "install": {"windows": "..."}}
{"name": "draw.io", "installPath": ["/c/Program Files/draw.io", "$LOCALAPPDATA/Programs/draw.io"]}
```

- Supports `~` and `$VAR` / `${VAR}` expansion.
- The engine checks `<dir>/<name>` (and `<dir>/<name>.exe` on Windows) for each
  candidate before falling back to the `check` command, then `shutil.which()`.
- The same `installPath` is used for the recheck after install.

### `check` — a presence command

Optional shell command whose **exit code 0 means "present."** Use it when a
tool's presence can't be expressed as name-on-PATH or a fixed install dir (app
bundles, a `--version` smoke test, multiple acceptable locations). Runs via the
same bash-on-Windows shim as `install`, so Unix syntax works regardless of the
launching shell. That bash is never WSL's `System32\bash.exe`:
`tool_check.resolve_bash()` skips it even when PATH lists System32 first, and falls
back to Git for Windows' bash. WSL's launcher would run the command inside a Linux
distro, with the disk at `/mnt/c`.

```json
{"name": "draw.io",
 "check": "command -v draw.io || test -f \"/c/Program Files/draw.io/draw.io.exe\"",
 "install": {"windows": "winget install --id JGraph.Draw"}}
```

A `check`-resolved tool yields no concrete binary path, so it is not recorded in
`tool_paths.json` and gets no PATH auto-link (the engine has no directory to add)
— prefer `installPath` when you know the directory, since that path *is*
recorded and linked.

### Tool → PATH linkage

When a tool resolves via `installPath` (or `which` from a dir off the persistent
PATH) but its directory isn't on PATH, the engine adds that directory to PATH
itself -- shell RC files (Windows: the User PATH registry instead) + the live process PATH --
and logs `tool: on disk but not on PATH — added <dir>`. This is the linkage
between `tools[]` and `path_entries[]`: a resolved tool pulls its own dir onto
PATH, so you don't have to declare a separate `path_entries` entry, and a tool
that's present-but-unreachable becomes reachable without any "restart your shell"
instruction (per dependency-philosophy.md principle 4).

For both `path_entries` and tool-to-PATH linkage, `add_path_to_shell_config`
writes the Windows User PATH (registry) on Windows and no shell RC line: Git
Bash inherits that PATH, so an RC line as well would put the directory on
PATH twice in every shell. It falls back to an RC line only when the registry
write does not persist (a failed write, or `BOOTSTRAP_SKIP_REGISTRY`). That
fallback block is in Git Bash form: forward slashes and
`/<lowercase-drive-letter>/...`. Windows User PATH registry writes retain
native Windows paths.

Shell persistence uses a bootstrap-marked POSIX `case` guard. The guard quotes
literal path characters, retains intentional `$HOME` expansion, handles an
unset PATH, and prepends only when the exact colon-delimited entry is absent.
On macOS bootstrap writes the guard to `.zshrc`, `.bashrc`, and Bash's effective
login file: the first existing readable file among `.bash_profile`,
`.bash_login`, and `.profile`, or `.profile` when none is readable. Linux
continues to target `.bashrc`; the Git Bash registry fallback also targets
`.bashrc`. Linux login-only Bash is not covered.

For each entry that remains declared, bootstrap replaces its marked block and
recognizable adjacent legacy `# Added by bootstrap`/exact-export pair in every
active target. After every active target verifies coverage, it removes those
owned forms from inactive macOS Bash-login candidates. File-identity checks
protect symlink aliases, and unmarked user lines are never removed. Removing a
`path_entries` declaration does not revoke an already persisted PATH entry.

### Install exit codes are advisory

After running a tool's `install` command, the engine **re-checks regardless of
the installer's exit code.** Some installers exit non-zero for "already
installed / no upgrade available" (winget exit 43); the re-check, not the exit
code, decides whether the tool is present. Only when the re-check still fails is
a failure recorded (`install_failed` if the installer also errored,
`installed_but_path_stale` if it reported success but the binary is still
unfindable, or `check_failed_after_install` if the entry has a `check` command
and that check still fails: the failure message carries the check's output and
the agent fixes what the check names, with no PATH advice and no question to the
user).

## `self_setup.python_stub_check`

A Windows-only check that detects Microsoft Store Python stubs (or any other shadowing `python.exe`) sitting in front of the bootstrap-installed standalone Python on PATH. When a stub is detected, bootstrap writes a self-elevating `fix_python_path.bat` script to the user's Desktop and surfaces a friendly fix-all message instructing the user to run it as administrator. The check is a no-op on non-Windows and on Windows machines whose first `python.exe` is already the standalone one.

This field lives only under `self_setup` (in `defaults/config.json` for the bootstrap plugin) — it is not a per-plugin manifest entry.

| Key | Default | Description |
|-----|---------|-------------|
| `good_python_dir` | `~/.local/share/python-standalone/python` | Directory that should win on PATH. The check passes when the first `python.exe` resolved by `shutil.which` lives here. |
| `stub_markers` | `["WindowsApps"]` | Substrings that identify a shadowing stub. If the first `python.exe` on PATH contains any of these (case-insensitive), the check fails and a remediation script is written. |
| `script_output_dir` | `~/Desktop` | Where to write `fix_python_path.bat`. Created if missing. The script is overwritten on every run so template updates land. |

The fix script self-elevates via UAC (`powershell Start-Process -Verb RunAs`), prepends `good_python_dir` to the **System** PATH (HKLM Environment), and is idempotent — re-running it after the fix is in place is a no-op. Modifying System PATH requires administrator privileges, which is why the engine cannot do this itself.

## `project_config` Section

A per-project config file (under `<cwd>/.local-data/<plugin>/config.yaml`) discovered or populated by an autodetect script. Runs before the `config` section so discovered values can be synced into the data-dir config. If autodetect returns `None` and the file is absent, downstream project-scoped phases (e.g. `ini_settings`) are skipped for that plugin.

```json
{
  "project_config": {
    "file": ".local-data/p4-kit/config.yaml",
    "legacy_file": ".claude/p4-kit.yaml",
    "required_fields": {
      "P4PORT": {"user_msg": "Perforce server", "agent_msg": "Ask for P4PORT, write to {config_path}"},
      "DEFAULT_AGENT": {"user_msg": "Review agent", "agent_msg": "Ask for DEFAULT_AGENT", "default": "claude-opus"}
    },
    "autodetect": "custom_bootstrap.py autodetect"
  }
}
```

### `legacy_file` — one-shot path migration

If the manifest declares `legacy_file`, the engine checks whether `<cwd>/<legacy_file>` exists at session start, and reconciles it against `<cwd>/<file>` before the downstream load/autodetect/required-fields flow runs against the new path:

- **Only the legacy path exists** -- the engine moves the file to the new path (creating parent dirs as needed) and emits a `project config: migrated <old> -> <new>` action entry.
- **Both paths exist** -- mtime decides which copy wins, since this is the shape left behind by a session that ran before `legacy_file` was honored: the engine had already created a new file from defaults/autodetect, leaving the legacy file orphaned alongside it. If the legacy file is no newer than the new path, the legacy file is deleted and a `project config: removed stale legacy <old> (new path <new> is fresher)` action entry is emitted. If the legacy file is newer, it overwrites the new path (same move as the only-legacy case) and the action entry notes `(overwrote stale new path)`.
- **Only the new path exists, or neither exists** -- no-op; downstream logic handles creation.

Whenever a move or deletion actually reconciles the two paths, the engine also removes the legacy file's directory if that removal leaves it empty. The migration is idempotent -- once the file lives at the new path (and the legacy path is gone or is not newer), subsequent sessions see nothing left to reconcile and skip the move.

Use `legacy_file` only when an existing path is being relocated (e.g. moving project config out of `.claude/` and into `.local-data/`); it is not a general-purpose alias.

### `required_fields` — two forms

Both forms are supported; the dict form is preferred for new plugins.

**Dict form** (preferred) — mirrors `config.required_fields`:

| Key | Required? | Description |
|-----|-----------|-------------|
| `user_msg` | Yes (for fix-all) | User-facing description shown when the field is missing |
| `agent_msg` | Yes (for fix-all) | Instructions to the agent. `{config_path}` is expanded to the absolute per-project file path |
| `default` | No | If set, used when the field is absent from both the file and autodetect output. Never overrides an already-populated value |

**String-list form** (legacy) — a flat list of field names. Fields populated by autodetect are synced to the data-dir config; missing fields are left to the separate `config` section for fix-all handling.

### Defaulting behavior (dict form)

1. Autodetect runs (if declared) and contributes any fields it discovers.
2. For any declared field still missing, if a `default` is set, the engine writes it to the project file and logs a `project config: applied defaults [...]` action entry (never silent — see "Every check must log its outcome" in engine-internals).
3. Any field that is still missing **and** has no default becomes a fix-all entry using its `user_msg`/`agent_msg`. The `type` on the failure record is `project_config`.
4. Final values are synced to the plugin's data-dir `config.yaml` so host-side tools can read a single location.

### When to use `project_config` vs `config`

- **`project_config`** holds per-project values that are machine- or developer-specific (the `.uproject` path on this developer's box, this developer's Perforce username), so they live under `<project>/.local-data/<plugin>/config.yaml` and are gitignored. Good for: project-scoped identifiers each developer fills in for themselves, and any per-project default the user may want to override (e.g. `DEFAULT_AGENT`).
- **`config`** holds machine-global values that don't belong in version control (API keys, local install paths). Lives in `~/.claude/plugins/data/<marketplace>/<plugin>/config.yaml`.
- The razor has two axes -- scope (project or user) and durability (tracked or not) -- so there are four homes, not three:

| | Checked into source control | Not checked in |
|---|---|---|
| **Project-scoped** | `<project>/.claude/` | `<project>/.local-data/<plugin>/` |
| **User-scoped** | `~/.claude/config/` | `~/.claude/plugins/data/<marketplace>/<plugin>/` |

- **`~/.claude/config/<thing>.yaml` is the home for portable user configuration** -- hand-authored policy the user would want on every machine and would be sorry to lose. It is a plain directory the user's own config repo tracks; a plugin reads a file there by convention rather than through a manifest phase. `awesome-kit`'s orchestration policy (`~/.claude/config/orchestration.yaml`) and `llm-scripting-kit`'s fleet configuration layer (`~/.claude/config/llm-scripting-kit.yaml`) live there. llm-kit's endpoint registry is not among them: it lives under `$XDG_CONFIG_HOME/llm-kit/model-endpoints.yaml` (`~/.config/llm-kit/` when `XDG_CONFIG_HOME` is unset or not absolute) and reads the old `~/.claude/config/model-endpoints.yaml` only when that file is absent.
- A plugin's data directory is the **opposite** charter: machine-global values that deliberately stay out of version control. A user config repo can reasonably gitignore its whole `plugins/` subtree on exactly that basis, so anything durable placed there is untracked by construction, not by oversight -- and the loss is silent, because the file keeps working on the machine that wrote it.
- Ask which column before which row. The common mistake is picking a location by scope alone, landing in the data directory because the value is user-scoped, and only discovering the durability half when a machine is rebuilt.

Values set in `project_config` are automatically mirrored into the data-dir config after the project_config phase, so downstream code that reads the data-dir config (e.g. for simple getenv-style lookups) works unchanged.

## `marketplaces` Entry Fields

Each entry in the `marketplaces` array declares a marketplace the engine should ensure is registered (and optionally kept fresh or pinned).

| Field | Required? | Description |
|-------|-----------|-------------|
| `name` | Yes | Marketplace name; also the merge identity key |
| `source` | For registration | Git URL passed to `claude plugin marketplace add` when the marketplace is not yet registered. Optional when it is already registered — the common case for a pin-only override in a user layer |
| `remove` | No | When truthy (or `enabled: false`), deregister the marketplace via `claude plugin marketplace remove` (which also uninstalls its plugins). **Takes precedence over every other field** — `source`/`pin`/`alwaysUpdate` are meaningless for a marketplace being torn down. Idempotent: an already-absent marketplace is a verbose-only ok, so the directive can live in a checked-in layer forever without erroring once the removal has happened. See below |
| `alwaysUpdate` | No | Refresh the marketplace **clone/listing** against its remote on every pass. Every refresh runs before any plugin version check of the pass, so a plugin with a `plugins[]` entry (declared, or self-registered by bootstrap for a bootstrap-dependent plugin) is updated to a newly published version in the **same** pass. A plugin with no `plugins[]` entry anywhere moves only through Claude Code's `autoUpdate: true` (set via an `extraKnownMarketplaces` block in a settings.json); for it, `alwaysUpdate` keeps only the listing fresh (update mechanics: references/plugin-reload-lifecycle.md) -- **Ignored while `pin` is set** (a one-line warning action is emitted) |
| `pin` | No | Git committish (SHA or tag) that snapshots the ENTIRE marketplace repo at a moment in time — see below |
| `auth_help` | No | Short string (e.g. `run /git-setup`) naming the project's fix for repository access. Appended to the failure message, `user_msg` and `agent_msg` when the marketplace add fails, and to the failure message when an `alwaysUpdate` refresh fails, with an access cause: SSH authentication failed, authentication failed, or repository not found (a private repository without access reports "not found"). Any other cause (network, disk, already exists) and an absent field change nothing. Merges by `name` like every other field |
| `https_fallback` | No | Boolean, default false. Opt-in SSH-to-HTTPS fallback for a `source` that is a GitHub SSH address (`git@github.com:<owner>/<repo>[.git]` or `ssh://git@github.com/<owner>/<repo>[.git]`); ignored for any other source. When the add or an `alwaysUpdate` refresh fails with SSH authentication failed (or `Host key verification failed`) and `gh auth status --hostname github.com` succeeds, bootstrap runs `gh auth setup-git --hostname github.com`, adds `url."https://github.com/<owner>/".insteadOf` = `git@github.com:<owner>/` (the `ssh://git@github.com/<owner>/` form for an `ssh://` source) to the global git config unless that exact value is present, and retries once in the same pass. Teammates whose SSH works never reach it. **It writes the user's global git config (`~/.gitconfig`): two entries, the gh credential helper for github.com and the owner-scoped insteadOf rewrite.** The rewrite also makes existing SSH clones of that owner fetch over HTTPS and Claude Code's own autoUpdate clone honor it. No whole-host rewrite is ever written. To undo: `git config --global --unset-all "url.https://github.com/<owner>/.insteadOf"` and, if no other tool needs it, `git config --global --unset-all credential.https://github.com.helper` (and `credential.https://gist.github.com.helper`). If gh is missing or logged out, or the retry fails, the failure is reported as before, with `auth_help` appended |

### `remove`

Deregisters a marketplace and uninstalls the plugins that came from it. The
canonical use is **tearing down a stray or superseded marketplace across a team**
— declare the removal in a checked-in layer (e.g. `<project>/.claude/bootstrap.json`)
and every teammate's next bootstrap pass removes it through the normal process,
no manual `claude plugin marketplace remove` on each machine.

```json
{
  "marketplaces": [
    {"name": "old-fork", "remove": true}
  ]
}
```

**Behavior**: if the marketplace is not registered, the engine logs a verbose-only
`already removed` ok and does nothing (idempotent — safe to leave the directive in
place permanently). If it is registered, the engine runs `claude plugin marketplace
remove <name>`, logs a `removed` action on success, or records a fix-all failure on
error. `enabled: false` is accepted as a synonym for `remove: true` (mirrors the
`plugins[]` entry's `enabled` field).

**Resurrection**: a `remove` directive only deregisters; it does not block a later
re-add. If some other manifest layer (or a manual `marketplace add`) re-registers
the same marketplace, it comes back. Removal is durable only when nothing else
re-adds it — confirm no bootstrap manifest declares the marketplace before relying
on a one-time teardown.

**Cooldown note**: when the directive lives in a *layered* `bootstrap.json`
(`~/.claude/bootstrap.json` or `<project>/.claude/bootstrap.json`), editing it does
not auto-bypass the per-project cooldown, so run `bash
plugins/bootstrap/scripts/bootstrap-reset-cooldown.sh` (or wait out the cooldown)
for the removal to apply on the next session.

### `pin`

A `pin` checks the marketplace clone out at a fixed commit, so routine publishes stop trickling in. Pinning the whole repo (rather than per-plugin versions) keeps shared libraries and inter-plugin dependencies mutually consistent by construction — every plugin version the engine sees comes from one coherent snapshot of `marketplace.json`.

```json
{
  "marketplaces": [
    {"name": "plugins-kit", "pin": "f7f6276a"}
  ]
}
```

**Behavior**: the engine resolves the committish in the clone (`git rev-parse`, with a `git fetch` + retry when the commit/tag postdates the clone's last fetch), then `git checkout --detach`s the resolved SHA when HEAD differs. It also forces `autoUpdate: false` in `known_marketplaces.json` (so Claude Code's own refresh doesn't pull the clone off the pin) and records the pin — including the pre-pin `autoUpdate` value — in `~/.claude/plugins/data/plugins-kit/bootstrap/marketplace_pins.json`. An unresolvable pin (bad SHA, missing clone) surfaces as a fix-all failure.

**Unpin**: remove the `pin` field. On the next bootstrap pass the engine restores the clone's default branch, runs the normal marketplace update, restores the recorded `autoUpdate` value, and removes the marker entry.

**Recommended placement**: the user layer, `~/.claude/bootstrap.json`. Marketplaces merge by `name` across layers, so a pin-only entry (no `source`) is a one-line override on top of whatever plugin manifest registered the marketplace. A pin declared by any layer wins for the whole engine run — an unpinned entry for the same marketplace in a plugin's own `bootstrap.json` (e.g. bootstrap's `alwaysUpdate` entry) will not unpin or update past it.

**The pin workflow**:

1. Pin to a known-good snapshot (`"pin": "<sha-or-tag>"` in `~/.claude/bootstrap.json`).
2. When ready to take updates, drop the `pin` field — the next pass restores the branch and updates everything.
3. Test the updated state.
4. Re-pin to the new HEAD SHA.

**Cooldown note**: editing a *layered* `bootstrap.json` does not auto-bypass the per-project cooldown (it touches neither plugin registry file), so after changing a pin run `bash plugins/bootstrap/scripts/bootstrap-reset-cooldown.sh` (or wait out the cooldown) for the change to apply.

**Semantics worth knowing**:

- A pin freezes FUTURE drift but **never downgrades** plugins already past the snapshot (the version check is directional). A plugin ahead of the pinned marketplace logs a verbose-only "ahead of the pinned marketplace" notice and is left alone.
- A `min_version` constraint that the pinned snapshot cannot satisfy fails with a message saying so and suggesting you drop the pin.
- The first session after pinning can race Claude Code's own marketplace auto-update once (CC may refresh the clone before the engine forces `autoUpdate: false`); the pin re-checkout self-heals on the next pass.

## `plugins` Entry Fields

Each entry in the `plugins` array declares a plugin the engine should ensure is installed and enabled.

| Field | Required? | Description |
|-------|-----------|-------------|
| `ref` | Yes | Plugin reference in `marketplace:plugin` format |
| `enabled` | No (default `true`) | If `false`, the engine disables the plugin |
| `scope` | No (default `"user"`) | Installation scope (`user` or `project`) |
| `min_version` | No | Minimum required installed version — see below |
| `install` | No (default `"auto"`) | `"auto"` (default) or `"manual"` — see below |
| `uninstall` | No | `true` uninstalls the plugin's local-scope install for this project -- see [`uninstall`](#uninstall) |

### `install`

Declares how the engine should treat the plugin's installation lifecycle.

- **`"auto"`** (default) — the engine ensures the plugin is installed, scoped, enabled, and up to date on every run. Existing behavior; entries without this field behave identically to before.
- **`"manual"`** — the engine **never installs, enables, disables, or moves scope** for this plugin. The user is expected to opt in with `claude plugin install <plugin>@<marketplace>`. Once installed, the engine still keeps the plugin up to date via `claude plugin update`. The user owns install state; bootstrap owns version freshness.

Use `"manual"` for plugins that should be available in the marketplace but opt-in per developer. Common cases:

- Admin/utility plugins (e.g. `claude-admin`, `claude-sandbox`) — installed only by team members who actually use them.
- Plugins gated by access (license keys, private credentials) — installing them for someone who can't authenticate creates noisy failures.

**Output examples** (install: manual):

When not installed:
```
plugin private-plugins:claude-admin: not installed (install: manual; run `claude plugin install claude-admin@private-plugins` to enable)
```

When installed and up to date:
```
plugin private-plugins:claude-admin: up to date (install: manual)
```

When installed and a new version is available:
```
plugin private-plugins:claude-admin: updated 0.1.0 -> 0.2.0 (install: manual)
```

**Interactions:**

- `enabled` and `scope` are ignored when `install: "manual"` — the user owns those decisions.
- `min_version` is currently honored only for `install: "auto"` entries. If you need a minimum version on a manual plugin, that constraint has to be communicated to the user out-of-band; the engine does not force-update a manual plugin to satisfy it (would defeat the purpose of "user owns install").

### `uninstall`

`uninstall: true` is a declarative order to remove the plugin's **local-scope**
registry record for the current project, whether the plugin is enabled or dormant
(registered but enabled in no settings file). It is valid in any layered `bootstrap.json` and
is how a profile switch retires the previous profile's plugins: `bootstrap
profile apply`, `profile set` and `profile clear --all` write the entries to
`<project>/.claude/bootstrap.local.json` (see Plugin tiers below). You can also
write one by hand:

```json
{"plugins": [{"ref": "spryfox-plugins:designer", "uninstall": true}]}
```

Entries merge across layers by `ref`, so a local `uninstall` entry and the same
plugin's tiered or `install` entry are one effective entry. Each engine pass,
after the plugin tiers have run:

- **Local record present (enabled or dormant)** -- uninstalled through `claude plugin uninstall
  --scope local`, run from the project root. A failed uninstall is a pass
  failure and recurs next pass while the record remains. On Windows only, a
  local record whose project path differs from this project only in letter case
  (`D:\Dev\x` for `D:\dev\x`, which Claude Code keys as a separate project) is
  removed too, each run from the record's own spelling; tiers and every other
  scope check still match the path exactly.
- **No registry record matching this project** -- the entry is satisfied: a
  verbose ok line, no failure, no fix-all item. Nothing is recorded; every pass
  recomputes from the installed inventory, so the entry is idempotent and can
  stay in the file indefinitely. Plugin tiers (`want: false` answers) still
  ignore dormant records.
- **Only a user- or project-scope record (enabled or dormant)** -- never
  touched. A one-line notice names the scope and says bootstrap uninstalls at
  local scope only. A project
  install is the tracked `.claude/settings.json`, which the runtime never writes.
- **Conflict** -- when the effective entry is also wanted installed, nothing is
  uninstalled and a warning names the conflict, every pass, so a plugin is
  never installed and removed in turn. Wanted means: `install: "auto"` written
  on the entry, tier `required`, tier `recommended` unless the recorded answer is
  no, or tier `not_recommended` with a yes answer. Tiers count only while a
  profile is selected. An entry that omits `install` is not "wanted".

The plugin phase never installs a plugin whose `uninstall: true` entry is acting
(the engine rewrites it to `install: "manual"`). `uninstall` must be a boolean;
anything else is a failure naming the entry. To undo an entry, delete it (or set
`uninstall` to `false`).

### Self-registration (automatic `install: "manual"` entries)

You normally do not have to write `plugins[]` entries for auto-update at all. The engine only manages plugins DECLARED in a `plugins[]` list; undeclared plugins used to fall back to Claude Code's own autoUpdate, which reads the marketplace clone at session start *before* bootstrap refreshes it -- so every publish converged one restart late. Since bootstrap 0.52.0 the engine closes this itself: after the per-plugin pass, every processed plugin that ships a `bootstrap.json` but has no `plugins[]` entry anywhere (merged user/project layers or another plugin's manifest) is appended to `~/.claude/bootstrap.local.json` as `{"ref": "<mkt>:<name>", "install": "manual", "self_registered": true}`.

- **Update-only, never install**: the entries use `install: "manual"`, so an uninstalled plugin stays uninstalled. Uninstalling is the only opt-out — a hand-deleted entry is re-added on the next pass (deliberate: no tombstones).
- **Write target is the per-machine local file**, never the tracked `~/.claude/bootstrap.json`: re-registration is unconditional, and an unconditional writer to a git-synced file would keep it permanently dirty across machines. Each machine self-heals independently; nothing enters git.
- **Non-destructive and quiet**: unrelated keys and existing entries in `bootstrap.local.json` are preserved; an unparseable file is left untouched; steady state emits only a verbose-level ok line. A written entry takes effect from the next pass (the plugin was just provisioned in the current one, so nothing is stale in the gap).
- Hand-written entries anywhere in the layer hierarchy take precedence -- self-registration only fills gaps, so declaring a plugin yourself (e.g. with `install: "auto"` or a `min_version`) suppresses the automatic entry. This holds when the declaration arrives AFTER the entry was written: a self-registered entry (marked `"self_registered": true`, or the exact unmarked `{"ref", "install": "manual"}` shape earlier releases wrote) is ignored whenever any other layer declares the same ref. Only a user-wide declaration (`~/.claude/bootstrap.json`) removes it from the file, with a `self-register: removed <ref>` action line; a project layer leaves the file alone, because the file serves every project. Any other entry shape in `bootstrap.local.json` is treated as hand-written and is never removed.
- **Skipped in a redirected test session** (`CLAUDE_BOOTSTRAP_DATA_ROOT` set, as `claudx` does): the redirect moves the data root but not `$HOME`, so the step would otherwise write the real `~/.claude/bootstrap.local.json`; a file under the redirected root would never be read as a layer. A verbose ok line records the skip.

Mechanism and rationale: `bootstrap_lib/self_register.py` (module docstring).

### `min_version`

Declares that the installed plugin must be at least this version. When the constraint is not satisfied, the engine runs `claude plugin update <ref>` and rechecks. If the update succeeds and the installed version now satisfies the constraint, processing continues. If the constraint remains unsatisfied (e.g. the marketplace does not yet have a version new enough), the engine records a failure that surfaces as a fix-all item.

**Output examples**:
```
plugin plugins-kit:bootstrap: installed 0.8.3 < required 0.9.1, running `claude plugin update bootstrap@plugins-kit`
plugin plugins-kit:bootstrap: updated to 0.9.1 (satisfies >= 0.9.1)
```
```
plugin plugins-kit:bootstrap: installed 0.8.3 < required 0.9.1, update failed - <reason>
```

**Comparison semantics**: Numeric dotted versions only (e.g. `0.9.1`, `1.2.3`). Non-numeric parts coerce to 0, so pre-release suffixes like `0.9.1-rc1` are not handled reliably. If you need full specifier grammar (`~=`, `<`), file an issue — this starts as minimum-only.

**Chicken-and-egg for bootstrap itself**: A plugin may declare `plugins-kit:bootstrap` with a `min_version`. This only takes effect once an engine new enough to read the `min_version` field is already running. Older bootstrap engines ignore the field (forward-compatible). If bootstrap itself is too old to recognize the field, the constraint is silently not enforced — consumers should treat the field as advisory in that scenario.

**Layering**: `min_version` participates in the standard merge-by-identity rule (identity key `ref`). If the same plugin ref appears in multiple layers with different `min_version` values, the highest-priority layer wins (it is a scalar field, not a list).

## Script Section

The `script` field declares an optional Python module that runs after manifest processing:

```json
{
  "script": {
    "path": "scripts/bootstrap.py",
    "entry_point": "bootstrap"
  }
}
```

The engine imports the module and calls the entry point function. The script runs in-process within a try/except. See [engine-internals.md](./engine-internals.md) for details on script execution.

**Caveat — `script.path` in a layered (user/project) manifest resolves against
bootstrap's plugin root, not the project.** `_run_script_phase` computes
`script_path = os.path.join(plugin_root, script_def["path"])`
(`bootstrap_lib/engine.py`), and when the layered user/project manifest is
processed the engine passes bootstrap's own `--plugin-root` as `plugin_root`
(not the project directory). So a `script` declared in a `<project>/.claude/bootstrap.json`
or `~/.claude/bootstrap.json` cannot reference a project-relative file — its
`path` is joined onto bootstrap's install directory and, unless a file happens
to exist there, the phase logs `script: skipped (<path> not found)`. The
`script` field is reliable only inside a **per-plugin** `bootstrap.json`, where
`plugin_root` is that plugin's own install directory. (Layered-manifest scripts
receive `project_dir` on their `_ScriptContext`, but the *module path itself* is
still resolved against bootstrap's root.)

## Layered Config Model

The engine supports a 4-layer `bootstrap.json` model — following the same pattern as Claude Code's `settings.json` / `settings.local.json`. This lets users and projects declare bootstrap requirements without creating a plugin.

### Layer Priority

| Priority | File | Scope | Checked in? |
|----------|------|-------|-------------|
| 4 (highest) | `<project>/.claude/bootstrap.local.json` | Project-local | No (gitignored) |
| 3 | `<project>/.claude/bootstrap.json` | Project | Yes |
| 2 | `~/.claude/bootstrap.local.json` | User-local | N/A |
| 1 (lowest) | `~/.claude/bootstrap.json` | User | N/A |

### Merge Semantics

- **Arrays** (plugins, marketplaces, tools, etc.): Unioned by identity key (`ref` for plugins, `name` for marketplaces/tools). When the same identity appears in multiple layers, higher-priority layer's fields win.
- **Objects** (venv, config, project_venv, project_npm, etc.): Deep-merged, higher priority wins for conflicting keys.
- **path_entries**: Simple string list union (deduplicated, order preserved).
- **Scalars**: Higher priority wins.
- **Explicit `null` is treated as absent**, not as a value — a higher-priority layer cannot null-out a key declared by a lower layer; it can only override it with a non-null value.

### Identity Keys

Each array type below has an identity key used for deduplication during merge.
This table is the exact set of identity-keyed sections in
`bootstrap_lib/manifest_merge.py::_IDENTITY_KEYS` (code is authoritative):

| Array | Identity key |
|-------|-------------|
| `tools` | `name` |
| `env_vars` | `name` |
| `marketplaces` | `name` |
| `plugins` | `ref` |
| `fonts` | `name` |
| `json_entries` | `reference` + `target` (composite) |
| `ini_settings` | `file` + `section` (composite) |
| `pypi_packages` | `package` |
| `shared_libs` | `name` |
| `git_config` | `key` |

`path_entries` and `shared_lib_imports` are plain string lists — unioned and
deduplicated (order preserved), not identity-keyed. `project_venv.shared_lib_imports`
is the one nested list that is unioned the same way inside an otherwise
deep-merged object, and its entries may be strings or `{name, marketplace}`
objects.

**Sections NOT identity-keyed** (e.g. `git_deps`, `sync_to_data`): they are
absent from `_IDENTITY_KEYS`, so `merge_manifests` falls through to plain list
**concatenation** across layers — entries are appended, not deduplicated or
merged by any key. If the same `git_deps`/`sync_to_data` entry is declared in
two layers it appears twice in the merged result. Declare such entries in a
single layer to avoid duplicates.

> Note: `json_entries` merges by the `file` key, but the phase itself reads the
> entry's `target` field (see the json_entries schema above); the merge and the
> phase use different field names. This is the current code behavior, documented
> here so the table matches `_IDENTITY_KEYS` exactly.

### Example

User-level `~/.claude/bootstrap.json` — personal tools across all projects:
```json
{
  "tools": [
    {"name": "uv"},
    {"name": "git"},
    {"name": "gh"}
  ],
  "path_entries": ["~/.local/bin"]
}
```

Project-level `<project>/.claude/bootstrap.json` — project-specific requirements:
```json
{
  "tools": [
    {"name": "node", "install": {"macos": "brew install node"}}
  ],
  "marketplaces": [
    {"name": "team-plugins", "source": "https://github.com/team/plugins.git"}
  ]
}
```

The engine merges these layers before processing plugin `bootstrap.json` files (step 4). Layered configs set up the ecosystem (what marketplaces and plugins to use); plugin bootstrap.json files configure individual plugins.

### Migration from user-bootstrap.json

The legacy `user-bootstrap.json` in the data dir is still processed (lowest priority) but emits a deprecation notice. Move its contents to `~/.claude/bootstrap.json`.

---

# The `env.json` Personalization Manifest (sibling file)

`env.json` is a **separate manifest file** processed by the same engine, in the
same SessionStart pass, immediately **after** the layered `bootstrap.json`
manifest (so `env_vars` → tools → fonts → path → project_venv → project_npm have
all run — every variable and binary a personalization references already
exists) and **before**
the per-plugin manifests. It is `bootstrap.json`'s *identity-bearing* sibling:
where `bootstrap.json` stays deliberately identity-free (any unseen client can
read it), `env.json` requires a `machines` registry and refuses to run on a
machine it does not recognize. It is where a single user's personal machine
configuration lives — symlinked dotfiles, shell-rc lines, macOS preferences,
login items, and the bespoke check/fix scripts that finish a machine's setup.

Three traits distinguish it from `bootstrap.json`:

1. A **required `machines` registry** and per-entry `os`/`hosts` filters — entries
   are keyed by machine identity, and an unknown machine is a hard error.
2. It is **gated** by a dedicated `env_state.json` stamp, one record per project:
   unlike `bootstrap.json` (re-checked every session because upstream software
   drifts underneath it), `env.json` runs only when its merged content changed,
   its last pass for that project was not clean, the engine was upgraded, the
   record is a day old, or a reset was requested.
3. **Backwards-readable from v1** (same discipline as `bootstrap.json`): unknown
   top-level sections are ignored with a verbose log line, user files are never
   rewritten on disk, and an engine too old to know `env.json` skips the file
   entirely.

Most of `env.json`'s failure types are **manual-attention** items: the engine has
*already* run each fix in the same pass, and what surfaces is the residue that the
fix could not resolve -- a persistent failure that keeps the phase re-running (via
the gate) every session until it converges. Two conditions are the exception and
route into the **fix-all queue** instead, exactly like an elevated `bootstrap.json`
strategy: an `env_checks` entry's `elevated: true` fix when privileges are missing,
and a `symlinks` entry whose creation fails with Windows' WinError 1314 (no
Developer Mode). Both are deferred `{method: "command"}` tasks the fix-all runner
can execute elevated -- see the `env_checks` dispatch table and the `symlinks`
section below. `env.json` failures never block `bootstrap.json` provisioning
(tools, fonts, venvs); failure isolation is per-item, as everywhere in the engine.

## File homes and 4-layer precedence

`env.json` uses the same four-layer model as `bootstrap.json`, lowest priority
first:

| Priority | File | Checked in? |
|----------|------|-------------|
| 4 (highest) | `<project>/.claude/env.local.json` | No (gitignored) |
| 3 | `<project>/.claude/env.json` | Yes |
| 2 | `~/.claude/env.local.json` | No (per-machine) |
| 1 (lowest) | `~/.claude/env.json` | Yes |

The **primary tracked home is `~/.claude/env.json`** (the user layer). "It is my
configuration" — a single user's machine setup, tracked in the claude-settings
repo, applied on every session on every machine. The project layers are supported
by the engine as a generic capability; a project may add its own `env.json`, but
the personal fleet content rides in the user layer.

The four layers are merged (via `merge_env_manifests`) before processing, exactly
like `bootstrap.json`'s layers; the merged manifest is what the gate hashes and
the phase processes.

## Merge semantics and identity keys

`env.json` follows the **same merge discipline** as `bootstrap.json` (see *Merge
Semantics* above): identity-keyed array union, dict deep-merge, `path_entries`-style
string-list union, scalar override, and **explicit `null` is treated as absent**
(a higher layer can override a value but cannot null-out a lower layer's key). Only
the identity keys differ — this is the exact set from
`bootstrap_lib/manifest_merge.py::_ENV_IDENTITY_KEYS` (code is authoritative):

| Section | Identity key |
|---------|--------------|
| `symlinks` | `name` |
| `shell_rc` | `name` |
| `macos_defaults` | `domain` + `key` (composite) |
| `macos_hotkeys` | `id` |
| `login_items` | `name` |
| `env_checks` | `name` |

`env.json` has **no** string-list sections. The `machines` registry is a plain
dict keyed by hostname, so it deep-merges generically — a higher layer can add a
machine or override one machine's fields without disturbing the rest.

## The `machines` registry

Any `env.json` that declares entries **must** carry a `machines` registry;
entries are keyed by machine identity, so processing on an unrecognized machine
is refused rather than guessed.

```json
{
  "machines": {
    "christina-mac.local": {"os": "macos"},
    "5090RTX":  {"os": "ubuntu"},
    "2060S":    {"os": "ubuntu"},
    "RTX5090W": {"os": "windows",
                 "skip_repos": ["llm-dev", "claude-settings"]},
    "ricoprime": {"os": "ubuntu", "skip_repos": ["llm-dev"]}
  }
}
```

- **Keys are hostnames.** The current host (`socket.gethostname()`) resolves
  **exact-match first, then the domain-stripped short form**
  (`hostname.split(".", 1)[0]`) — one rule, mirroring terminalcolor-init's
  precedent. The resolved *registry key* is what `hosts` filters name.
- **`os` is required per machine** and cross-checked against the engine's
  `detect_os()`. A declared-vs-detected mismatch is a hard error — it catches a
  hostname collision across dual-boot installs (same hostname, different OS) or a
  registry typo, before any personalization runs.
- **Unknown machine = hard error, no fallback.** If the current hostname resolves
  to no registry entry, the whole env phase fails with one descriptive item
  (`Unknown machine '<h>'. Known machines: ... Add it to ~/.claude/env.json under
  'machines'.`). `bootstrap.json` provisioning is unaffected — software still
  installs; personalization refuses to guess.
- **`hosts`-filter validation (typo protection).** Every hostname referenced by
  *any* entry's `hosts` filter, in any section, must exist as a `machines` key.
  This is validated section-agnostically at parse time — including filters in
  sections this engine version does not yet handle (hostnames are registry facts,
  not section semantics) — and runs *before* host resolution, so a filter typo
  surfaces even on a machine that is itself unregistered.
- **Per-host data fields ride along** for env-config's own consumers: `skip_repos`
  (the repo-sync host axis), `kitty_shortcuts` (setup-ssh-keys display). These are
  opaque to the engine — it reads only `os` — but travel with the registry so a
  single source of truth serves both.

Each registry violation (missing registry, non-list `os`/`hosts` filter value,
hosts-filter typo, unknown machine, os mismatch) is a single descriptive persistent
failure with an agent-facing `fix-all` message; none is auto-fixable — the registry
is the user's to correct.

## Entry filters: `os` and `hosts`

Every entry in every `env.json` array accepts two optional filters:

- `os: ["macos", "ubuntu", ...]` — apply only on these OSes.
- `hosts: ["5090RTX", ...]` — apply only on these machines (names are `machines`
  registry keys, not raw hostnames — they are the resolved key).

Omitted = applies everywhere `env.json` applies. Both present = **intersection**.
An entry filtered out on this machine logs a verbose skip line (it is *not* a
failure and does not affect the pass result). These are hostname lists, not tags
(a five-machine fleet; tags would be YAGNI). Filter values must be lists — a
scalar (e.g. `"os": "macos"`) is a validation failure, surfaced with the same
registry-level machinery as a hosts-filter typo.

## The env gate (`env_state.json`)

`env.json` runs only when it needs to. The engine keeps a dedicated stamp,
`env_state.json`, in bootstrap's data dir, holding ONE RECORD PER ORIGIN --
keyed by the pass's project key (the sha1 of the project directory the hook
derives for its cooldown, or `_global_` for a pass with no project):

```json
{"version": 2, "projects": {"<project key>": {
  "manifest_sha256": "<hash>", "engine_version": "<v>",
  "last_result": "clean|failed", "written_at": <epoch seconds>}}}
```

Per-origin keying is what makes the gate safe for the fix queue: under one
machine-wide record, a clean pass from project B (whose check happened to pass)
closed the gate for project A, A's next pass skipped the phase, reported no env
failures, and its queue rewrite dropped A's still-failing elevated fix. Each
origin now closes only its own gate. The costs, accepted: the 24h TTL and the
engine-version trigger fire once per project, so a cwd-independent check runs
once per project visited per day; and a stamp written before per-origin keying
(a single top-level record) reads as "no stamp" for every key, so each project
re-runs the phase once after the update.

- `manifest_sha256` — sha256 of the **canonical merged manifest** (sorted-key,
  compact JSON over the *full* merged dict, unknown keys included). "Modified"
  therefore means the merged content changed in any way — an edit, an addition, or
  a removal in *any* of the four layers.
- `engine_version` — the engine that last stamped.
- `last_result` — `clean` (every applicable entry ended ok) or `failed` (any
  failure at all, including a deferred `needs_elevation` or a check-only
  manual-attention item).

**The phase RUNS iff any of** (else it logs one verbose `env: up to date` line and
is skipped -- except `env_checks` entries declaring `cadence: "always"`, which
still run on that closed-gate path, logged to `bootstrap.log` and never displayed,
without restamping `env_state.json`; see the `cadence` row under `env_checks`):

1. **no stamp** — first run (an explicit reset recreates this state by deleting the
   stamp);
2. **the merged-manifest hash differs** from the stamp (any layer changed);
3. **the last result was not `clean`** — any failure, including `needs_elevation`,
   re-runs the phase every session until green, which is what makes the
   fix-queue convergence loop work ("run the queue, next session's re-check
   clears it" — and why that path needs no `fixed` confirmation);
4. **the engine version changed** — a new engine may understand a section the old
   one ignored, so re-interpret;
5. **the stamp is older than the periodic re-check TTL** (24h,
   `ENV_STATE_MAX_AGE_SECONDS`) — a clean, unchanged machine still re-runs the
   phase about once a day, which bounds the out-of-band-drift window (see the
   drift tradeoff below). The record's own `written_at` is the clock (not the
   file mtime, which every origin's write moves): every real run rewrites the
   record, so the TTL measures time since the phase last ran for that origin,
   not time since anything changed;
6. **a reset was requested** (below).

A **parse error** in any layer also forces the pass and stamps it `failed`, so a
broken `env.json` re-runs every session until the JSON is fixed. A missing/corrupt
stamp is treated as absent (reopen the gate and re-converge). When no `env.json`
exists in any layer, there is nothing to gate or stamp — the phase is a no-op.

**Which passes write the stamp.** Every SessionStart/background pass, a
`--fix-all` pass, and the re-check pass a fix-all spawns. A plain `--console`
pass (`bootstrap run`, a debug run) reads the gate but writes **no** stamp, for
the same reason it writes no fix queue: the console "no file writes" contract.
A console pass that stamped the gate without rewriting the queue would leave
the two disagreeing about whether an elevated check still fails.

### `env-reset-cooldown.sh` — the "re-converge my machine" lever

`plugins/bootstrap/scripts/env-reset-cooldown.sh` deletes the env stamp -- every
origin's record, since they share the one file -- so the next session runs the
phase. Because the per-project **bootstrap cooldown** gates the
*whole* SessionStart pass (env phase included), the reset script **also clears that
cooldown** (by calling `bootstrap-reset-cooldown.sh`) — otherwise "next session runs
the env phase" would not hold inside the cooldown window. `--status` prints the
current stamp without writing. This is the explicit "check everything now" command;
env-config's thin `update.sh` may wrap it.

Note the env stamp is **independent** of the bootstrap cooldown and is the **only**
gate for the env phase — editing `env.json` never needs `bootstrap-reset-cooldown.sh`
(the merged-hash gate self-detects the edit).

### The drift tradeoff, stated

The stamp records the *manifest hash*, not the *machine's observed state*, and
**the hostname is deliberately NOT part of the stamp**. Two consequences, both by
design:

- **Out-of-band drift is not auto-healed immediately** — only an `env.json` edit,
  a failure, an engine upgrade, a reset, or the 24h periodic re-check TTL opens
  the gate. A hand-edited rc line, a deleted symlink, or a remote repo that
  drifted ahead (the repo-sync case) sits un-reconverged for at most a day. This
  is the deliberate trade: personalization changes rarely, so it does not warrant
  `bootstrap.json`'s every-session cadence; the reset script is the explicit lever
  when you want a full re-check *now*.
- **A machine rename with an unchanged manifest stays gated** (until the TTL).
  Because the hostname is not in the stamp, renaming the host does not by itself
  reopen the phase — the merged manifest is identical, so the gate still reads
  "up to date." That is out-of-band drift like any other, healed by a manifest
  edit, an explicit reset, or the next periodic re-check.

## The five declarative feature sections

Five sections carry personal data as **pure configuration**; the engine implements
each mechanism exactly once as a check → fix → **authoritative re-check** pair
(env_var_check's shape). Common contract across all five:

- **Checks are unprivileged and side-effect free.** The gate is an *optimization,
  never a semantic guarantee* — checks still run repeatedly during failure
  convergence, after every manifest edit, and on every reset, so a check that
  mutates state or prompts is a defect regardless of how rarely the gate opens.
- **Fixes are idempotent** — a second pass performs no writes.
- **The re-check is authoritative**, with no trust exceptions (unlike
  `bootstrap.json`'s brew-cask leniency). A fix's own success/failure is advisory;
  the post-fix re-check decides.
- **Per-entry filters** (`os`/`hosts`) and **per-item failure isolation** apply
  throughout; every failure persists across sessions (keeping the gate open).
- Each entry is validated: a malformed entry is a descriptive persistent failure,
  not a crash and not a guess.

### `symlinks`

Ensure `target` is a symlink resolving to `source` (env-config's
ConfigLinkManager semantics).

```json
{"name": "starship-config",
 "source": "~/.claude/dotfiles/starship.toml",
 "target": "~/.config/starship.toml", "backup": true}
```

| Field | Required? | Meaning |
|-------|-----------|---------|
| `name` | Yes | Identity key |
| `source` | Yes | The tracked file the link points at. Must exist — a link "pointing at" a missing source **fails** (a dangling link means the manifest references a file not on disk, a content error to surface) |
| `target` | Yes | Where the link is created |
| `backup` | No (default false) | A **real file** already sitting at `target` is always moved aside to a timestamped `.backup_<ts>` sibling before linking, and restored if the link attempt fails, whatever `backup` says. Once the link succeeds, `backup` decides only whether that aside copy is kept and reported (true) or removed (false) |

Paths expand `~` and `$VARS` (an unresolved `$VAR` is an error — declare it via
`bootstrap.json` `env_vars`). A **directory** at `target` is never replaced (a
descriptive failure). An existing symlink (wrong or dangling) is replaced without
backup — a link carries no content worth keeping. A `source == target` entry is
refused (it would self-reference).

**Windows elevation (WinError 1314).** Unelevated symlink creation on Windows
requires Developer Mode (or `SeCreateSymbolicLinkPrivilege`). When creation
fails with WinError 1314 the entry is **deferred** into the fix queue as a
`command` task -- a real (non-link) file at `<target>` is first moved aside to a
timestamped `<target>.backup_<ts>` sibling (the in-pass attempt restored it before
deferring, and `ln -sfn` would otherwise replace it with no copy; this aside copy
is kept, whatever `backup` says, because nothing runs after the elevated command
to remove it), then `MSYS=winsymlinks:nativestrict ln -sfn '<source>' '<target>'`,
which the runner executes elevated through Git Bash (where
`winsymlinks:nativestrict` makes `ln -s` create a real Windows symlink rather
than copy) -- instead of surfacing a raw failure. The task's label is the entry's
`description`, else `Link <name>`. Alternatively the user can enable Developer Mode
(Settings > System > For developers) and type `fix-all`; the re-check then
creates the link unelevated.

### `shell_rc` — two modes: `ensure` and `forbid`

Assert things about `~/.bashrc` and `~/.zshrc`. Exactly one mode per entry
(`content` XOR `forbid`); declaring both, or neither, is a descriptive failure.

**ensure (`content`)** — the block must be present in **every existing** rc file
(the fix appends to every one, so this is the honest postcondition; env-config's
weaker grep-any-file check is deliberately tightened here). The literal
`SHELL_NAME` is substituted per file (`bash` in `.bashrc`, `zsh` in `.zshrc`), so
`starship init SHELL_NAME` renders correctly in each. On a **fresh machine** (no rc
file at all), the fix creates the platform default first — `~/.zshrc` on macOS,
`~/.bashrc` elsewhere — then appends. A block is only ever appended when absent, so
it never doubles.

```json
{"name": "starship-init", "content": "eval \"$(starship init SHELL_NAME)\""}
```

**forbid (`forbid`)** — a regex that must **not** match any line of any existing rc
file; the fix comments matching lines out (`# ` prefix), never deleting them. No rc
file = trivially clean.

```json
{"name": "no-term-override", "forbid": "^\\s*(export\\s+)?TERM=",
 "os": ["macos", "ubuntu"]}
```

> **The `forbid` pattern owns comment-exclusion.** The fix comments out a matching
> line by prefixing `# `. If the *pattern itself* also matches an already-commented
> line, the next pass would re-mutate it (prepending another `# `). The engine does
> **not** special-case comments — the pattern must. Anchor it so a commented line
> cannot match, exactly as the canonical `TERM` example does:
> `^\s*(export\s+)?TERM=` cannot match a `#`-prefixed line because `^\s*` is
> followed by an optional `export` and then `TERM=`, none of which admit a leading
> `#`. Write every `forbid` pattern to exclude comments this way.

**Authoring rule (spec directive 3): `shell_rc` never carries PATH lines** — PATH
belongs exclusively to `bootstrap.json` (`path_entries` + tool→PATH linkage).

### `macos_defaults` — macOS only

`defaults read`/`write` assertions. On any non-macOS host the entire section
no-ops with a verbose skip line (entries may also carry `os` filters, but the
mechanism itself only exists on macOS).

```json
{"domain": "NSGlobalDomain", "key": "InitialKeyRepeat", "value": 25}
```

| Field | Required? | Meaning |
|-------|-----------|---------|
| `domain` | Yes | `defaults` domain |
| `key` | Yes | Preference key |
| `value` | Yes | `bool` (written `-bool`, read as `0`/`1`), `int` (`-int`), or `string` (`-string`). Any other type is an invalid entry |

`domain` + `key` is the composite identity key. After **any** successful write in
the section, the standard preference-cache flush (`killall cfprefsd SystemUIServer`)
runs once for the pass — best-effort (the writes are already committed and
re-checked; the flush only nudges running apps).

### `macos_hotkeys` — macOS only

Remap symbolic hotkeys (the `com.apple.symbolichotkeys` domain).

```json
{"id": 28, "parameters": [48, 29, 1179648], "enabled": true,
 "description": "Screenshot: save screen to file (cmd+shift+0)"}
```

| Field | Required? | Meaning |
|-------|-----------|---------|
| `id` | Yes | Integer hotkey id; the identity key |
| `parameters` | Yes | Non-empty list of ints (key code, modifiers) |
| `enabled` | No (default true) | Whether the hotkey is active |
| `description` | No | Used as the log label |

Check is one side-effect-free plist export compare. Fix is **one**
export → mutate → import round-trip for the whole failing batch, then the cache
flush / process restarts, then a fresh export re-checks each fixed entry (the
re-check is authoritative). An `id` **absent** from the plist is repaired the
same way a mismatch is: the fix **creates** the slot. macOS records only hotkeys
that have been *changed* from factory, so a missing `id` is the normal state on a
freshly installed machine rather than an anomaly — refusing to create it left
those entries permanently unfixable.

### `login_items` — macOS only

Register an app to launch at login (via System Events).

```json
{"name": "Tailscale", "path": "/Applications/Tailscale.app",
 "hidden": false, "os": ["macos"]}
```

| Field | Required? | Meaning |
|-------|-----------|---------|
| `name` | Yes | Login-item name (identity key) and the name checked against the current login-item list |
| `path` | Yes | App bundle path (expands `~`/`$VARS`) |
| `hidden` | No (default false) | Start hidden |

> **Deviation from env-config:** a **missing app** (path not on disk) is a
> **persistent failure**, not env-config's warning-skip. Under the gate a silent
> skip would stamp the pass `clean` and never converge once the app is later
> installed; a failure keeps the phase re-running until the app appears (bootstrap
> tools run earlier in the same pass) — the gate's convergence loop working as
> designed.

## `env_checks` — the generic check/fix contract

One mechanism covers every non-declarative item — the escape hatch for anything the
five declarative features do not model (gpu-stack, ssh-server, sudoers, plank,
repo-sync, a perforce rider, check-only reminders). An entry is a named `check`
command with an optional `fix` command.

```json
{"name": "ssh-key",
 "check": "test -f ~/.ssh/id_ed25519 -o -f ~/.ssh/id_rsa",
 "fix":   "ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N '' -C \"$USER@$(hostname)\""}
```

| Field | Required? | Meaning |
|-------|-----------|---------|
| `name` | Yes | Identity key |
| `check` | Yes | Command; **exit 0 = configured**, non-zero = not configured. Must be unprivileged and side-effect free |
| `fix` | No | Command run when the check fails. Omitted = a **check-only** entry (manual-attention only) |
| `os` / `hosts` | No | The standard entry filters |
| `elevated` | No (default false) | The fix needs privileges — routed through the fix queue, never attempted in-pass without privileges |
| `opportunistic` | No (default false) | Piggyback-only housekeeping: when the fix is deferred to the queue, it rides along with the next real deferral but never generates an admin nag on its own (a queue of only opportunistic tasks surfaces nothing). Use for tidy-ups worth doing under elevation but not worth interrupting the user for |
| `timeout` | No (default 600s) | Per-**command** timeout in seconds (positive int). Contract scripts may drive real installs (gpu-stack), so the bound is generous but never absent |
| `cost` | No (inferred) | `quick` or `slow` — whether the **fix** downloads. Orders the fix queue (quick first) and drives the runner's "this can take several minutes" note. **Usually omit it**: an entry whose `timeout` exceeds the 600s default is inferred `slow`, which already classifies a real install correctly. Declare it only to correct that inference |
| `description` | No | The user-facing instruction for a check-only entry's manual-attention item. Doubles as the **label** when an `elevated` entry is deferred to the fix queue (else the label is `name`) |
| `agent_instructions` | No | Agent-facing protocol text (non-empty string) surfaced ONLY to Claude on a runtime-state failure of this check. Rides in the hook's `additionalContext` (the message *to the agent*) as the failure's `agent_msg`, combined with the failure detail — the user-facing log is unchanged. Use it to tell Claude how to handle a specific check's failure (investigate, then offer a fix via `AskUserQuestion` with "do nothing" as the default). Attached on the check-could-not-run, check-only-manual, and fix-failed-recheck paths; NOT on manifest-validation errors (those are authoring bugs). Absent = `agent_msg` stays unset and the numbered item falls back to `message` (unchanged) |
| `cadence` | No | The only accepted value is `"always"` (an unrecognized value is a persistent manifest-validation failure naming the field and the accepted value). When set, the entry ALSO runs -- beyond the ordinary full-pass dispatch above -- on the throttled always lane (the tiny pass that runs INSTEAD of a full pass in a session the per-project cooldown would otherwise have skipped) and on the closed-gate path of a full pass whose env gate is closed. On both of those paths the entry's outcome is logged to `bootstrap.log` and never displayed to the user; env_state.json, the cooldown stamp, and bootstrap_display.pending are untouched from either path. On a full pass whose gate is OPEN, a `cadence: "always"` entry runs through the ordinary reporting path like any other entry. Use it for a check that must stay current every session (e.g. a repo pulled to head) rather than only once per gate window |

**Dispatch per applicable entry:**

1. Run `check`. **Exit 0** → configured (verbose ok, done).
2. **The check could not run at all** — timeout, missing shell, OS error (returncode
   is `None`, not a non-zero exit): a **persistent failure**, and the **fix is NEVER
   attempted**. State is unknown; a check that hangs or cannot run is a
   contract-script defect to surface, not a "not configured" to converge on. (This
   is the third check outcome, distinct from the exit-0 / exit-nonzero grammar.)
3. **Failing and no `fix`** — a **check-only** manual-attention item (`name` +
   `description` + the check's last output line). It keeps the pass `failed`, so the
   phase re-runs until resolved. (Consumers: cuda-toolkit on RTX5090W, reboot-flag.)
4. **`elevated: true` and privileges are missing** — the fix is **never attempted**.
   It is deferred into the fix queue with the standard
   `{method: "command", command: "<fix>"}` descriptor, so it lands in the same per-OS
   `queue.json` the `bootstrap.json` strategies already feed, labeled by the entry's
   `description` (else its `name`).
   Because a failed pass reopens the gate, the next session's re-check picks up
   out-of-band completion — no new surfacing channel. **Elevated fixes go through the
   queue, never self-elevate in-pass.**
5. **Otherwise run `fix`** (its exit code is **advisory**), then **RE-RUN `check`**.
   The re-check is authoritative, with **no trust exceptions**. Passing → fixed;
   still failing → a persistent failure whose message is the fix's last non-empty
   stdout/stderr line (descriptive errors are the script's job).

> **Odd-reading message, by design:** because the re-check is the sole authority, a
> `fix` that *times out* (returncode `None`, detail `timed out after 600s`) but whose
> **re-check nonetheless passes** counts as **fixed** — and the success line echoes
> the fix's last detail, so it can read `env_check <name>: fixed - timed out after
> 600s`. That is correct: the fix's own outcome is advisory; the passing re-check is
> what "fixed" means.

**A "contract script" is the recommended packaging** for a multi-step item — one file
implementing `check` and `fix` verbs — not a separate engine feature. It lives in
claude-settings under `scripts/env/` and is invoked via a `~`-anchored command.
Conventions (enforced by review, not the engine): idempotent under repeated fix;
`check` exits 0-or-nonzero only (no inverted or tri-state grammar — the old
`checks.yaml` `exit_0_means` machinery does not carry over); multi-step fixes stop at
natural barriers (a reboot) with a clear message and rely on the reopened gate +
re-check to continue next session; print what you did.

### Script resolution: opaque shell strings, not plugin-rooted paths

This is the deliberate contrast with `bootstrap.json`'s `script` phase (whose
`script.path` is joined onto bootstrap's plugin root). `env_checks` `check`/`fix`
values are **opaque shell strings run verbatim through the engine's bash shim** —
there is **no engine-side path joining at all**. A command like
`bash ~/.claude/scripts/env/sudoers.sh check` is resolved **by the shell**
(tilde-anchored to the user's home), not by the engine. On Windows/MSYS the command
runs via Git Bash when available, so Unix syntax works everywhere. This sidesteps the
layered-`script` plugin-root caveat by construction: an `env_checks` command can
reference any file the shell can find, because the engine never tries to locate it.
