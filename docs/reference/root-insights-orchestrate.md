# Root CLAUDE.md insights: orchestrate and codex dispatch

```yaml
insights:
  - id: orchestrate_yaml_capabilities_are_not_a_duplicate
    keywords: [orchestration.yaml, capabilities block, codex capabilities, adapter advertisement, CODEX_CAPABILITIES, guidance-migration, retire the yaml block, duplicate source of truth, xhigh, CODEX_EFFORT_MENU, display contract, direct dispatch vs completion seam, do not build, refuted]
    summary: orchestration.yaml's per-backend `capabilities:` block is NOT a stale copy of llm-kit's adapter advertisement -- they describe different code paths answering to different validators. Deriving the rendered codex effort menu from the advertisement would ERASE xhigh. Do not re-propose retiring the block.
    detail: |
      Operative: do not re-propose merging orchestration.yaml's capabilities block into
      llm-kit's adapter advertisement (llm_kit.adapters) as a duplicate. Details:
      docs/reference/orchestrate-codex-boundaries.md.
    origin: "2026-09-01 -- the guidance-migration item of the llm-invoke task was investigated (codex/sol, adversarial brief) and returned DO-NOT-BUILD; the decisive claims were re-verified by hand against harness_adapters.py and adapter_capabilities.py. No code changed."
    added: "2026-09-01"
  - id: orchestrate_routing_deferred_evidence
    keywords: [routing, unmeasured assumption, deferred evidence, evidence gaps, orchestration.yaml, tier-principles, orchestrate-2.0, benchmark, pool consumption, fan-out]
    summary: The routing policy in orchestration.yaml rests on seven UNMEASURED assumptions, recorded as a dated ledger in docs/planning/orchestrate/deferred-evidence-experiments.md -- search it when changing a routing row on the strength of an assumption it lists.
    detail: |
      The ledger names each gap (codex capability benchmarks, fable pool
      consumption, multi_agent_v2 scope, usage telemetry, agent-type
      effectiveness, the P0.3 volume threshold, Claude-side fan-out) and the
      experiment that would close it. It replaced section 7 of the deleted
      tier-principles.md (commit 4cb4d96c) and is maintainer material, which
      is why it lives under docs/planning/ rather than in the shipped skill.
      orchestration.yaml is hand-written config.
    origin: "2026-09-04 -- task orchestrate-2.0 could not be retired because its declared durable output had been deleted with the generated policy; the ledger was reconstructed into docs/planning/."
    added: "2026-09-04"
  - id: codex_dispatch_is_silent_on_failure
    keywords: [codex, codex exec, sandbox, workspace-write, windows.sandbox, absolute -C, add-dir, exit 0, no approval channel, permission spam, danger-full-access, reads unrestricted, bootstrap_lib.codex, CodexCliBackend, run_cli_streaming, discovery vs execution, does orchestrate use llm-scripting-kit, who invokes codex, two paths to codex]
    summary: Every way a codex dispatch can be misconfigured fails SILENTLY at exit 0, so codex machinery is built to refuse bad input rather than trust it. There are TWO paths to codex -- the completion seam (CodexCliBackend) and orchestrate rendering a `codex exec` argv for the agent to run -- and orchestrate does not call the seam, but it DOES reach `llm_kit.adapters.codex_command` (the one owner of codex command construction, which `bootstrap_lib.codex` aliases) by calling its `build_codex_exec_argv` directly, from orchestration_guidance.py (rendering) and dispatch.py (launching).
    detail: |
      Operative: judge a codex dispatch by its `-o` output file, not its exit status.
      Details: docs/reference/orchestrate-codex-boundaries.md.
    origin: "2026-08-10 -- empirical probing of codex-cli 0.146.0 while adding codex as a work backend; the shipped policy had hardcoded network-on, no windows.sandbox, and framed the missing approval flag as a mere gotcha."
    added: "2026-08-10"
```
