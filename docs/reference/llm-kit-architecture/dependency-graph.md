# llm-kit architecture: dependency graph

Part of [the llm-kit Python package architecture](../llm-kit-architecture.md).

## Exact dependency graph

A -> {B} is the complete inter-component import set. Same-package imports are unrestricted; an omitted edge is forbidden.

~~~text
Layer 8  cli                -> {schema, completion, registry, adapters, dispatch, jobs,
                                pipeline.runtime, pipeline.execution, pipeline.analysis,
                                frontdoor, scaffold, graph, relay, runs}
Layer 7  runs               -> {schema, graph, pipeline.artifacts}
Layer 6  graph              -> {completion, dispatch, registry, schema,
                                pipeline.artifacts, pipeline.execution,
                                pipeline.runtime}
         relay              -> {completion, registry, adapters, dispatch, execution,
                                storage, jobs, schema}
Layer 5  pipeline.execution -> {execution, storage, pipeline.core,
                                pipeline.artifacts, pipeline.runtime, adapters}
Layer 4  jobs               -> {completion, registry, dispatch, execution, storage}
         pipeline.runtime   -> {completion, registry, dispatch, storage,
                                pipeline.core, pipeline.artifacts}
Layer 3  dispatch           -> {completion, registry, adapters}
         frontdoor          -> {completion, registry, adapters}
Layer 2  adapters           -> {completion, registry}
         pipeline.analysis  -> {pipeline.core, pipeline.artifacts}
Layer 1  completion         -> {schema}
         execution          -> {schema}
         pipeline.artifacts -> {pipeline.core}
Layer 0  schema             -> {}
         registry           -> {}
         storage            -> {}
         pipeline.core      -> {}
         scaffold           -> {}
~~~

Deployment-mode support sits outside the 19 components, like `bootstrap_guard`: `llm_kit._runtime` (`mode()`, the routed-contract `load()`, `fleet()`, `require_fleet()`) may be imported by any component, imports no llm_kit module except `llm_kit._deployment`, and `llm_kit._deployment` (the marker the `katsoft-llm-kit` wheel replaces) is imported by `_runtime` alone. The guard `tests/llm-kit/test_import_graph.py` enforces all three. The package deployment, its contracts routing and the features it refuses are in `docs/planning/shared-lib-packaging/implementation-spec.md`, section C.

### Required moves and composition seams

| Legacy source | Destination or rule | Dependency result |
|---|---|---|
| usage_budget Budget, STATUS_*, ConserveSpec, POOL_*, and conserve parsing | registry.conserve | Adapter quota probes depend only on registry values; registry stays below dispatch. |
| declaration._model_declaration and declaration probe | registry.declaration_syntax | Removes lazy registry -> dispatch. |
| Static effort-order tables | registry.effort | Removes lazy registry -> adapters. |
| Raw Claude/Codex usage readers | adapters.usage_sources | Adapters do not import pacing policy. |
| Pacing, session pinning, verdict writes | dispatch.usage_budget | Policy stays above sources. |
| completion.adapter_capabilities filled records | adapters.capabilities | Capability types stay in completion; tables change with adapter emission. |
| account HTTP, decoding, status translation, endpoint probes | adapters.account | Registry keeps credential/config contracts and performs no transport I/O. |
| claude_runner.AgentTimeoutError | completion.halt | Removes completion -> adapters. |
| freshness.seed | pipeline.core.seed | Removes pipeline.core -> artifacts. |
| completion.endpoint_profile | adapters.endpoint_profile | Concrete backends use profiles without adapters -> dispatch; dispatch may re-export them. |
| job_kit and content_pipeline _schema_validator loaders | execution.schema_validator | Both products reach the shared validator through their existing execution edge. |
| content_pipeline.llm.backends concrete construction and endpoint probe | dispatch.pipeline_backends and dispatch.reachability | Runtime wrappers call dispatch, never adapters. |

pipeline.runtime.backends keeps the public pipeline wrappers and every constructor option: endpoint, project root, client, timeout, retry, diagnostics, executable, argv prefix, runner, and model endpoint. Each wrapper passes an immutable construction spec to an injected completion.BackendFactory; the default is dispatch.ConfiguredBackendFactory. ModelEndpointBackend.probe calls dispatch reachability rather than adapters.account. Dispatch maps names to concrete adapter classes. CLI is the composition root and injects the configured factory into jobs, pipeline runtime, and frontdoor. Direct library users either inject the protocol or call the public dispatch builder.

Dispatch requires a new construction builder, not a rename of llm_scripting_kit.completion.factory.create_backend. That factory accepts only endpoint, model, cheap, and project root, then constructs default harness instances. The new builder accepts the full construction spec while preserving content_pipeline's lazy delegate construction. An omitted runner remains omitted from the concrete constructor rather than being passed as None, so each adapter retains its default runner semantics.

The old llm_scripting_kit.completion facade is split, not copied. Neutral result, option, halt, requirement, output-contract, skill-context, and capability TYPE exports move to llm_kit.completion. The other exports move as follows:

- ADAPTER_CAPABILITIES, adapter_capabilities, OpenRouterBackend, ClaudeCliBackend, CodexCliBackend, OpencodeCliBackend, CodexRunError, OpencodeRunError, run_cli_streaming, run_claude_streaming, looks_like_hard_stop, compose_prompt, and their transport constants -> llm_kit.adapters.
- EndpointProfile and endpoint-profile functions -> llm_kit.adapters; llm_kit.dispatch may re-export them for policy callers.
- BackendSelection, create_backend, and create_transport_backend -> llm_kit.dispatch.
- EffortDelivery, EffortPlan, and plan_effort -> llm_kit.registry.effort.

AgentTimeoutError moves to llm_kit.completion.halt as a provider-neutral halt type; the concrete runner imports it from that lower package.

No llm_kit.completion initializer re-export may restore an adapters or dispatch edge. A selected adapter supplies its filled capability record through CapabilityProvider; consumers receive it through the injected factory. The account CLI resolves credentials through registry and injects them into adapters.account. These concrete composition paths, not protocol counts alone, are the SAP mechanism.

### Dependency principles

SDP holds because volatile applications point toward stable contracts and utilities. SAP is limited to actual variation points: backend factories, capability providers, execution ports, and pipeline extension ports. Stable concrete formats are protected by byte and schema fixtures rather than decorative interfaces. The exact edge set and import guard are the sign-off material.

## Cycles removed

The 2026-10-16 inventory found one eager subpackage cycle and five module cycles when lazy imports were included:

1. Root <-> completion: both new namespace initializers are empty.
2. effort -> harness_adapters -> model_endpoints -> effort: effort tables move to registry.
3. swapper <-> _swapper_process: the process primitive imports no service.
4. The ten-module completion/config/declaration cycle: neutral types, concrete tables/transports, registry syntax, and dispatch policy separate as above.
5. workerpack -> controller -> protocol -> workerpack: a private worker-types leaf holds shared values; composition moves to drivers.
6. job_kit.store <-> workspace: workspace calls store; store performs no workspace operations.
