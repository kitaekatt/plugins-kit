# Skill-embedded enabling: reviewer checklist

Reviewer checks for the [skill-embedded enabling](enabling.md) contract.

### Reviewer checks for consent

- Trace every probe caller. A hook, startup path, or unprompted renderer that
  reaches the probe is a consent violation.
- Test present, absent, and too-old states. Absent and too-old stdout must be
  empty, while diagnostics must distinguish them.
- Count non-empty output lines and inspect their content. More than three
  lines, embedded how-to, or reused output violates this contract.

## Reviewer checklist

For every enabling edge that a change adds or edits:

- [ ] EN-1 passes: Q1 answers yes and a consuming `SKILL.md` hosts the probe.
- [ ] The probe lives in the skill's `scripts/` directory, or that script calls
      the probe callable.
- [ ] The skill body states when to run the probe and where to place stdout.
- [ ] Every caller is downstream of a consented skill invocation.
- [ ] Discovery uses the parent mechanics and probes the newest required
      symbol, heading, entry point, subcommand, or flag.
- [ ] Present stdout contains only a disclosure and a resolvable pointer.
- [ ] Present stdout has no more than three non-empty lines.
- [ ] Absent and too-old stdout are byte-empty. No absence message enters the
      skill context.
- [ ] `--explain` or a log distinguishes absent from too old.
- [ ] The no-B artifact passes EN-5. If it does not, apply the parent's REFUSE
      or DEGRADE WITH DISCLOSURE branch.
- [ ] Tests cover present, absent, too old, and stale after uninstall.
- [ ] No probe output is cached across invocations or sessions.
- [ ] No hook, startup path, or unprompted renderer reaches the probe.
