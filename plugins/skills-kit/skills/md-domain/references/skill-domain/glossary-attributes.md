# Skill Glossary: Orthogonal attributes

```yaml
glossary:
  attributes:
    - term: Trigger-model
      keywords: [trigger-model, auto, user-only, auto-invoked, slash command, invocation contract]
      definition: |
        Whether a skill is invoked automatically by the LLM (`trigger: auto`, the default and obra-canonical model) or only by the user via slash command (`trigger: user-only`). The user-only attribute replaces the retired `script-skill` type name -- a slash-command workflow is structurally a technique-skill with a different invocation contract.

    - term: Agent-bundled
      keywords: [agent-bundled, paired agent, auto-load, session start, domain-skill, domain-specific agent]
      definition: |
        The attribute on a skill that is auto-loaded by a paired sub-agent on session start. Most commonly seen on domain-skills paired with a domain-specific agent that wraps the skill's vocabulary and member set.

    - term: Harness-targeted
      keywords: [harness-targeted, claude code harness, agent, audit criterion, project work, harness reflects]
      definition: |
        The attribute on a skill that operates on the Claude Code harness or agent itself rather than on project work. Harness-targeted skills change their audit criterion: success is verified by checking that the harness reflects the change, not by running a project task. Typical examples: `/bootstrap` (interpreting SessionStart bootstrap messages); `/cache-report` (displaying session cache metrics); skills that audit permission rules in settings.

    - term: Integration
      keywords: [integration, third-party system, talks to, submits, returns, perforce, plugin, remote git]
      definition: |
        The attribute on a skill that talks to a third-party system. Typical examples: `/p4-code-review` and `/git-code-review` (run multi-agent reviews against Perforce / Git); `/bootstrap` (manages plugin marketplaces and remote dependencies); skills syncing files to a remote git host.

    - term: Bootstrap
      keywords: [bootstrap, one-time setup, initializes, dependencies, configuration, session start, allowlist]
      definition: |
        The attribute on a skill that performs one-time setup. Typical examples: `/bootstrap` (initializes plugin dependencies and configuration on session start); a skill that scans recent transcripts to seed an allowlist.

    - term: Scheduled / autonomous
      keywords: [scheduled, autonomous, loop, schedule, interactive use, recurring interval]
      definition: |
        The attribute on a skill designed to run via `/loop` or `/schedule` rather than through interactive use.

    - term: Script-bundling
      keywords: [script-bundling, ships executable resources, python, shell, markdown, procedural, technique-skills, utility-bundle]
      definition: |
        The attribute on a skill that ships executable resources (Python, shell) alongside its markdown. Common for technique-skills, the procedural portions of domain-skills, and any skill applying the utility-bundle pattern.
```
