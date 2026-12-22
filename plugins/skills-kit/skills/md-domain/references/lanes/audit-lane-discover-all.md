# Audit lane: auditing a whole repo

## Auditing everything (`discover_all.py`)

"Audit everything" is the menu's name for running the four lanes over a repo.
It is not a lane and has no record in the dispatch table: it is one discovery
run, then one top-level Workflow call per lane. The entry point is
`scripts/discover_all.py`, which re-execs under the plugin venv as
`resolve_standards.py` does:

```
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${SKILLS_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/skills/md-domain/scripts/discover_all.py" \
  [--out FILE] [--max-concurrent N] [--scope SCOPES] [--sources project|all] [--include-dir NAME] \
  [--project-docs agent-read|unread|all]
```

It performs Step 1 for every lane at once: the discoverers of the three
per-file lanes plus the cross-reference scan, under one pruning policy (links,
noise-named directories and VCS-ignored paths are left out and the pruned
directories reported); one `resolve_standards.py` run for all four primitives;
and each file's `ancestorClaudeMdPaths` and `standardsPaths`. A path that
two lanes would take stays with its owner (a skill's reference documents with
`audit_skill`; CLAUDE.md, AGENTS.md and SKILL.md with their own lanes) and the
duplicate claim is listed under `deduplicated` or counted; a path two lanes
claim under no such rule is an error (exit 2). It leaves out `analyze` and
composition, which read one directory and have no whole-repo default.

The JSON it prints has `lanes`, `skipped` (pruned directories, files no lane
took, empty lanes, each with its reason), `deduplicated`, `counts`, `fixMode`,
`sizeViolation`, `notes`, `readReach`, `projectRoot` and `scanRoot`.

Read reach splits the project documents into two groups. The seeds are only
CLAUDE.md, AGENTS.md, SKILL.md and a skill's reference documents. `agent-read`
is every project document a seed reaches through read links in markdown files,
directly or through a chain of markdown documents (project-doc-standards.md
PD-13); `unread` is every other project document. A non-markdown file (YAML,
JSON, a script, a hook, settings) is never a seed and never a link in a chain,
so a document that only such files name is unread. `--project-docs` selects the group that `audit_project_doc` gets:
`agent-read` by default, `unread` only when the user asks for it, `all` for
both. Size criteria do not apply to an unread document (PD-3, PD-7). Each
project-document record carries `readReach`; the output's `readReach` gives the
selected group (`selected`), the number of seed files (`seedFiles`) and the paths
in both groups (`agentRead`, `unread`), and `counts` gives `projectDocAgentRead` and
`projectDocUnread`. `lanes.<lane id>` is the `args` object of
that lane's detect script, to embed unchanged in one staged Workflow call
(`--args-key lanes.<lane id>`):
`workflow/skill-detect.js`, `workflow/claude-md-detect.js`,
`workflow/project-doc-detect.js`, and `workflow/references-classify.js` for
`audit_references`. A lane with no subjects is absent from `lanes`, because the
scripts throw on an empty `files`; its `skipped` entry says so. Keep the
run-level `fixMode` and `sizeViolation` and surface `notes` as Step 1 describes. The output is
never nested into a driver script: each lane is its own top-level call (see
"Passing a lane script to the Workflow tool").

`--max-concurrent N` (a positive integer, otherwise a usage error with exit 2)
becomes `maxConcurrent` in every lane's `args` and is absent when not given; see
"Bounding fan-out". The remediate calls of Step 5 take the same field, which
the caller adds to their `args`, since they are built from decided findings and
not by this script. `--scope` and `--sources` are the `audit_references` flags
of the same names. The script emits `review: false` and `density: false`:
review mode needs per-file pre-images, so a change-scoped audit still starts
from Step 1. After detection, each lane's result goes through Steps 3 to 6 as
for a single-lane run.
