# Tree-scale generation (claude-md)

**Tree-scale generation is the exception to single-invocation-by-default**
(`generation-lane.md`). `claude-md` at tree scale binds
`workflow/claude-md-generate.js` because the runs are not independent: parent
composition (`generation-parent-composition.md`) makes a directory's document an
INPUT to its parent's, so the N runs carry a topological order whose violation is
silent. The lane does not change the producing procedure
(`generation-steps.md`): one agent per directory composes the document, and
separate agents verify and apply its proposed hoists. The lane handles two things
a caller otherwise has to get right by hand every time:

- **The wave order**, derived from the subject set rather than taken on trust, so
  a parent cannot start before its descendants have finished. `parallel()` alone
  is one barrier over one set and `pipeline()` has no barrier between items;
  neither expresses a dependency graph. A LOOP over waves, each wave a
  `parallel()` barrier, does.
- **The lane model** (the `generate` family of `lane_models`, shipped default sonnet + low, passed by the caller as `laneModels`; the lane also takes the optional `maxConcurrent` argument, see audit-lane-models.md, "Bounding fan-out (`maxConcurrent`)"). Without an explicit route a generation run inherits whatever
  model the session happens to be on, which for judgment-heavy work -- placement,
  wording a hoist so it is true as stated at a new depth, de-duplicating against
  the chain -- is silently under- or over-powered.

The caller supplies the inputs the script cannot derive: `subjects` (each with `candidateCount` when it has a `reportPath`), `refs` (`standards`, `lane`, `placement`) and `laneModels` (the resolved `lane_models.generate` entry). Each of these throws when missing. The instruction-file path per directory does not throw, so it needs care. The caller MUST pass the `documentPaths` object from `scripts/discover_composition.py <root> --json` unchanged as `input.documentPaths` of `claude-md-generate.js`. It maps each composition subject to its resolved file (CLAUDE.md, else AGENTS.md; a new document is `<dir>/CLAUDE.md`), so a directory that holds only an AGENTS.md is edited in place instead of receiving a second, competing CLAUDE.md. Omitting it silently falls back to `<dir>/CLAUDE.md` everywhere.

Single-document generation still needs no lane.
