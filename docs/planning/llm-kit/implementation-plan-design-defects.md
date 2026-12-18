# llm-kit implementation plan: design defects found

Part of the [llm-kit implementation plan](implementation-plan.md).

## Design defects found

None in the signed architecture; all seven review findings concern
implementation-plan completeness and the architecture remains unchanged. One
scope decision from the I4 join is recorded here:

- The job thread pool and the pipeline `run_graph` are not unified in I4. They
  share no admission algorithm: `job_kit/run.py` submits every job to its pool
  up front and cancels the remainder on the first failure, while the pipeline
  `execution/scheduler.py` `run_graph` admits a unit only into a slot that has
  freed. Both stay unmoved in `_copy`, and `llm_kit.execution` holds only the
  probes, adapters and values the two products demonstrably share.
- The pool and `run_graph` question is closed at I7, with the decision
  do-not-unify. Both runners were built and the two admission semantics were
  compared on the real runners. Evidence: a shared kernel exists, but after
  an unexpected failure the jobs pool started another job in 59 of 60 trials,
  against 5 of 60 for `run_graph`. Unifying would need a scheduler protocol
  in `llm_kit.execution` and would tighten the jobs failure stop. `llm_kit.jobs`
  keeps its own pool and the pipeline keeps `run_graph`.
- The architecture says the CLI injects the configured factory into jobs, pipeline
  runtime and frontdoor. The frontdoor is transport-only: it selects endpoints
  through the registry and `adapters.account` and builds no completion backend,
  so it takes no factory, and `llm-kit frontdoor` hands every argument to
  `llm_kit.frontdoor.main` unchanged. Only jobs and the pipeline runtime receive
  the injected factory. Recorded at the I9 join; the signed edge set is
  unchanged (`frontdoor -> {completion, registry, adapters}`).
