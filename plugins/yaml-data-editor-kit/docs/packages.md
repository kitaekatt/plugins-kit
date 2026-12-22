# The four packages

- `schema/` -- the YAML schema dialect: type and shape declarations a
  profile is written against. Owns dialect parsing and validation; owns
  nothing about any specific profile's content.
- `comments/` -- the anchor and comment model. An ANCHOR is the address a
  comment attaches to -- a document, a record, or a field -- not YAML's own
  `&anchor`/`*alias` syntax. A COMMENT is one anchored unit of intent, and
  it is written to be consumed by an LLM rather than threaded by humans;
  its anchor is what supplies its context, so the author never restates
  what the note is about. This package owns the address grammar, the
  persistence of comment records, and detecting that data moved underneath
  an anchor.
- `dispatch/` -- the planner and the llm-kit binding. The
  request loader reads the file seam. `MechanicalCommentPlanner` groups open
  comments into work units: comment count is not unit count, and not agent
  count. `AgenticCommentPlanner` regroups that complete mechanical plan
  through llm-kit when a backend or model declaration is present, with the
  mechanical plan as its fallback; `CommentPlanner`, the default `dispatch()`
  uses, is the agentic planner.
  The inline lane uses llm-kit execution and writes accepted
  results to the `machine` slice of an attributed store; stale anchored slices
  are rejected. The `claude_bg` lane uses the staged
  `prepare_background_dispatch`, `run_background_wave`,
  `get_background_dispatch_status`, and `finalize_background_dispatch`
  functions. `worker_mount.py` provides the plan-authenticated `read`,
  `submit`, and `fail` protocol mount. A terminal `question/1:` failure is
  handed off as a guarded open question. `dispatch()` remains synchronous and
  inline-only and raises `BackgroundStagesRequiredError` for background
  requests. Finalize writes only the `machine` layer and preserves human,
  sourced, and metadata values. This is the only package that imports
  llm-kit, and `pyproject.toml` declares the `katsoft-llm-kit` package it
  imports (extras config, sdk, pipeline) beside `katsoft-contracts`.
- `editor/` -- the web surface, which this kit does NOT build. **Databench**
  owns it: a separate local web workbench that browses and edits a project's
  data files, including the safe-write path that puts bytes on disk. This kit
  supplies what Databench validates and annotates against (`schema/`,
  `comments/`); it ships no editor of its own and no code here imports
  Databench or is imported by it. They meet only at the file seam: files on
  disk -- the corpus, the comment store, and a dispatch request. The package
  survives as the name of that boundary -- do not grow an editor in it; add to
  `schema/` or `comments/` instead.
