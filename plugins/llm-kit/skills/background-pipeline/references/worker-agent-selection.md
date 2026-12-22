## Selecting a worker agent

`dispatch_wave` also takes `extra_launch_args` -- a sequence of `claude`
flags forwarded verbatim to each worker launch, ahead of the launch prompt.
It defaults to empty, so the dispatcher launches a plain background session
and selects no agent unless you ask for one.

That is the seam for pointing a worker at an agent definition: this plugin's
shipped `agents/pipeline-worker.md`, or one you write yourself. Two things to
know before you rely on it. First, a worker is governed by its launch prompt
regardless: the prompt built for each unit names the run id, unit id, worker
id, and answer path, enumerates the exact invocations the worker may run, and
states the rule against composing a shell construct to satisfy a step.
Second, an agent-selecting flag can be accepted and dropped. The flag works
alone with `claude --bg` on claude CLI 2.1.284 (live probe, 2026-09-29).
Combined with `--setting-sources project` and the plugin enabled only in user
settings, the agent is dropped and the session ends `failed` without running
(see the reference below), while the launcher still exits 0. So choose one:
the agent, or the project-only permission recipe, not both. The launcher exits
0 either way and `dispatch_wave` surfaces its output only on a failed launch,
so observe what a worker actually does. Treat an agent definition as extra discipline on top of the
launch prompt, not as a substitute for it. The same seam carries permission
flags; see "The allowlist your worker needs" in the content-pipeline-domain
[`session-recipients.md`](../../content-pipeline-domain/references/session-recipients.md) reference.
