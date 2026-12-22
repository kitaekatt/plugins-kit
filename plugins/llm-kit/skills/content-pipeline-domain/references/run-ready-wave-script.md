# The run-ready-wave script

## Invoking the script

Run it by its registered name: `Workflow({name:
"llm-kit:run-ready-wave", args: <the args>})`. The name resolves
the installed plugin's own copy of the script, so the call is the same from
a consumer project, a `--plugin-dir` session, and a plugins-kit checkout.
Never pass a `scriptPath`: the Workflow tool refuses a path inside the plugin
cache, and a repository-relative path resolves only inside a plugins-kit
checkout.

Halt and drain are the invoking session's job, not the script's. A halted
run yields an empty wave from `build_wave_args`; call
`execution.controller.resume_run` once the halt condition has cleared, then
assemble again. A unit left CLAIMED by a dead agent is reaped by the next
`build_wave_args` once its lease has expired, and not before. See the
`workflow-pipeline` skill's "Halted runs and empty waves".

## The args contract

`run-ready-wave.js` receives `args` as a **JSON string**, per the Workflow
tool's runtime, and normalizes it on its first executable line the same way
`compiler.py`'s codegen does: `typeof args === "string" ? JSON.parse(args)
: (args || {})`. Every field after that point is read from the parsed
object. The object's shape:

- `runId`, `batchId` -- both minted by the Python side (`build_wave_args`);
  a workflow script never mints its own identity.
- `maxAgents` -- a positive integer; the script derives its lane count from
  `min(maxAgents, 16, units.length)`.
- `units` -- an ordinal-sorted array of per-unit packs, one entry per unit
  in the wave, each carrying:
  - `unitId`, `ordinal`, `workerId`
  - `claimCmd`, `readCmd`, `submitCmd`, `failCmd` -- the four command
    strings an agent runs verbatim
  - `answerPath`, `writeSubmitPath`, `writeFailPath` -- the three Write
    targets
  - `submitTemplate`, `failTemplate` -- the envelope text an agent authors
    at runtime. In both, the agent substitutes the literal `<FENCING_TOKEN>`
    placeholder from its claim reply; in `failTemplate` it also substitutes
    `<FAILURE_DETAIL_JSON>` with one nonempty JSON string literal, and adds the
    payload member `"code": "env_mismatch"` only when a read or submit reply
    refused it with `WorkerEnvironmentMismatchError`

Every one of those strings is produced by
`llm_kit.pipeline.execution.workerpack` for a given `(runId, unitId,
workerId)`: `readCmd`, `submitCmd`, and `failCmd` are byte-identical to what
the background lane's own pack-building helpers produce for the same
inputs (including that `submitCmd` ends with `--text-file=<answerPath>` in
its `=`-joined form), and `claimCmd` is the one string that has no
background-lane counterpart, because the background lane never gives a
worker a claim command at all. `workerId` is derived as
`wf-<batchId>-<unitId>`, sanitized the same way every other path component
in this system is.

Do not hand-compose any of these strings. A consumer wiring this lane calls
`build_wave_args`, gets the whole `args` object back, and passes it to the
Workflow tool unmodified.

## Lane construction partitions wave positions, not stored ordinals

The stored ordinal on a `UnitRecord` can be holey -- selection, staleness,
and prior completions all remove units from candidacy, so a prepared wave's
ordinals need not be contiguous. This lane's `N`-lane loop divides the
**positions of the ordinal-sorted wave array** into `N` interleaved lanes
(lane `k` takes wave positions `k, k+N, k+2N, ...`), not residue classes of
the stored ordinal values themselves. For a wave holding stored ordinals
`[2, 5, 9]` with `N=2`, the two readings disagree: the position reading
gives lane 0 positions `[0, 2]` (stored ordinals 2 and 9) and lane 1
position `[1]` (stored ordinal 5); a stored-ordinal-residue reading would
give lane 0 stored ordinal 2 and lane 1 stored ordinals 5 and 9, and for a
wave whose ordinals all share one residue (for example `[2, 4, 8]`) it would
silently leave a lane empty -- cutting concurrency below `N` with no error.
`N` itself is derived from the wave's own count
(`min(max_agents, 16, pending)`), which is what makes the position reading
the only one consistent with how `N` was chosen in the first place. A
pack's `ordinal` field carries the stored ordinal for reporting only; it
plays no role in lane assignment.

## Thin-recipient guarantee

`run-ready-wave.js` mutates nothing on its own. Every state change --
`claim`, `submit`, `fail` -- crosses the protocol seam through the mount
into `dispatch`, fenced by the store exactly as any other verb call is.
The script's own job is wave partitioning, invoking agents, and shaping the
advisory aggregate; `prepare`, reap, `status`, `finalize`, and
`pause`/`resume` all stay the invoking session's responsibility through the
same mount, never something the script does for itself. This mirrors the
background lane's own division of labor between the driver (dispatch
mechanics) and the orchestrating skill (prepare/finalize).
