# Skill-embedded enabling: consent

The consent rules of the [skill-embedded enabling](enabling.md) contract.

## Consent

Consent is a scoped opt-in to a skill's way of operating. Installation alone
does not admit an enabling disclosure into context.

### What grants consent

- A user-invoked skill grants consent to the enabling scripts embedded in that
  skill for that invocation.
- A Claude-invoked skill also qualifies when the current request or a loaded
  instruction file permits that invocation. The invocation does not create or
  enlarge that permission.
- Consent follows an exact child-skill invocation emitted by a consented skill
  as part of the same operation. Skills emitted by `task work` qualify because
  the user selected the workflow that emits them.

### What does not grant consent

SessionStart hooks, UserPromptSubmit injections, and unprompted rendering do
not grant consent because no skill invocation selected them. Running a probe
"just in case" also does not qualify.

Bootstrap's SessionStart output does not receive consent under this model. Its
separate fix-all and notice rules remain out of scope.

### Permitted disclosure

An enabling script can advertise only after it detects the capability and the
discovery-shape evidence that it is current enough: a frontier symbol, a capability
heading or lane entry point, or a CLI subcommand, flag, or entry point.

The complete injected output must contain no more than three non-empty lines.

The output can state that the capability exists and point to its how-to. A
pointer can name a skill, a reference path, or a CLI `--help` command. The
pointer must resolve in the detected capability.

The output must contain no procedure, option catalog, example, or copied manual
text.

### Silence, scope, and revocation

An absent or too-old capability produces zero disclosure lines. The injection
never renders "B is not installed" or an equivalent message.

The probe must distinguish absent from too old in its log or through
`--explain`. That distinction never enters the injected disclosure. This rule
uses the three-state model in
[optional-plugin-dependencies](optional-plugin-dependencies.md).

This silence applies only to enabling advertisements. It does not replace
artifact disclosures required by
[optional-plugin-dependencies](optional-plugin-dependencies.md).

Consent ends when the invocation that granted it ends. A later invocation must
run its own probe.

Probe output must not be cached for reuse across invocations or sessions. When
a skill stops being invoked, its enabling scripts stop admitting disclosures.
