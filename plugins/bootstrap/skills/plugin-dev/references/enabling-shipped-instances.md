# Skill-embedded enabling: shipped instances

The [skill-embedded enabling](enabling.md) contract applied to the shipped
cross-plugin edges.

## Worked instance: presence probe

The shipped enabling probe uses presence-kit as the owner and
`awesome-kit:orchestrate` as the consuming skill. The probe script lives in
`plugins/awesome-kit/skills/orchestrate/scripts/`. The orchestrate `SKILL.md`
runs it once per invocation, after the policy render,
and keeps any stdout beside the rendered policy. awesome-kit does not depend on
presence-kit.

Discovery uses the skill shape. The probe finds the `presence-kit@plugins-kit`
install record, or the enabled cache entry when the registry is empty. The
capability is current enough when the install's presence reference (`plugins/presence-kit/references/presence.md`)
carries the `## Waiting rule` heading.

Present stdout is three lines: the capability and a pointer to that section.
Absent, too-old, and stale states print nothing and exit 0. `--explain` writes
the distinct diagnosis to stderr. Output is never cached. The rendered policy
makes no claim about presence-kit, so it stays true without it. The probe's
tests in `tests/awesome-kit/` assert each of these states.

### Contrast: consult seats

The `Consult seats` section is not a silent instance. Orchestrate calls llm-kit's
`discover_seats` callable and renders entries as UP or BESIDE relative to the
current agent; an unclassified entry is never BESIDE. When llm-kit is absent the
section does not render, and the policy adds a degraded-render note, because a
render without the section would otherwise read as one where no seat qualified
(`plugins/awesome-kit/skills/orchestrate/scripts/orchestration_guidance.py`).
That is DEGRADE WITH DISCLOSURE under the parent's Q2, like the registry
renderer's disclosed degradation
(`plugins/awesome-kit/skills/orchestrate/references/configuration-machine.md`).

## Applying the contract to the shipped instances

| Surveyed instance | Restatement in contract terms | Finding |
|---|---|---|
| presence-kit -> awesome-kit orchestrate presence probe | The consuming skill's script finds the owner by install record or enabled cache entry and probes the `## Waiting rule` heading in its presence reference (`plugins/presence-kit/references/presence.md`). (`plugins/awesome-kit/skills/orchestrate/scripts/`, `plugins/awesome-kit/skills/orchestrate/SKILL.md`) | Fits. Present discloses three lines; absent, too-old, and stale are byte-empty with distinct `--explain` diagnoses, and nothing is cached. |
| llm-kit -> awesome-kit orchestrate consult seats | The consumer script imports the owner and calls `discover_seats` to render a `Consult seats` section. (`plugins/awesome-kit/skills/orchestrate/scripts/orchestration_guidance.py`) | Does not fit silent enabling. An absent owner adds a degraded-render note, so the parent's DEGRADE WITH DISCLOSURE branch applies. |
| skills-kit -> git-kit md-domain claim | The owner skill is discovered by exact catalog name. The consuming review skill conditionally claims Markdown and uses md-domain lane entry points. (`plugins/git-kit/skills/git-code-review/SKILL.md`, `plugins/git-kit/skills/git-code-review/references/md-domain-review.md`) | Closest exact probe fit. The enabling advertisement is silent when absent. Any review-artifact degradation note remains under the parent's Q2. |
| skills-kit -> p4-kit md-domain claim | The owner skill is discovered by exact catalog name. The consuming review skill conditionally claims Markdown and uses md-domain lane entry points. (`plugins/p4-kit/skills/p4-code-review/SKILL.md`, `plugins/p4-kit/skills/p4-code-review/references/md-domain-review.md`) | Closest exact probe fit. It has the same two-layer contract shape as git-kit. |
| llm-kit -> awesome-kit orchestrate registry render | The consumer script probes owner symbols before it adds registry rows. Agent-tool rows remain without the owner. (`plugins/awesome-kit/skills/orchestrate/scripts/orchestration_guidance.py`, `plugins/awesome-kit/skills/orchestrate/references/configuration-machine.md`) | Near-fit only. The rendered policy claims completeness, so absent and too-old states need an in-artifact disclosure under the parent's Q2. |
| llm-kit -> git-kit and p4-kit endpoint lanes | Each review wrapper distinguishes owner absence from a missing `review_lane.main` frontier and REFUSES the configured lane. (`plugins/git-kit/scripts/run_review_lane.py`, `plugins/p4-kit/scripts/run_review_lane.py`) | Does not fit. A requested lane cannot disappear silently while the review remains true as read. The parent REFUSE branch applies. |
| llm-kit -> workflow-kit OpenRouter node | The runner directly imports the owner for the requested node. (`plugins/workflow-kit/bootstrap.json`, `plugins/workflow-kit/scripts/openrouter_run.py`, `plugins/workflow-kit/skills/workflow-kit/SKILL.md`) | Does not fit. The requested node cannot be omitted, and the runner has no frontier probe. |
| skills-kit and bootstrap -> task-kit task and awesome-kit helper scripts | The task system hard-imports skills-kit APIs. Task-kit and awesome-kit each ship bootstrap guard modules. (`plugins/task-kit/bootstrap.json`, `plugins/task-kit/skills/task/scripts/task_system/task_items.py`, `plugins/awesome-kit/skills/orchestrate/scripts/bootstrap_guard.py`) | Does not fit. These are REQUIRED support edges, not optional skill disclosures. |
| bootstrap -> git-kit and p4-kit review infrastructure | Both review systems use provisioning guards before required review scripts. (`plugins/git-kit/bootstrap.json`, `plugins/git-kit/scripts/prepare_review.py`, `plugins/p4-kit/bootstrap.json`, `plugins/p4-kit/scripts/prepare_review.py`) | Does not fit. Bootstrap is required review infrastructure. |
| bootstrap -> unreal-kit | Unreal helpers import bootstrap configuration and path helpers. (`plugins/unreal-kit/bootstrap.json`, `plugins/unreal-kit/lib/unreal_stub.py`, `plugins/unreal-kit/custom_bootstrap.py`) | Does not fit. These are required infrastructure edges, not optional consuming-skill probes. |

`task-kit:task` emitting `Skill(awesome-kit:orchestrate)` is a skill handoff
across a declared plugin dependency (task-kit depends on awesome-kit). It is not an optional cross-plugin enabling edge.
