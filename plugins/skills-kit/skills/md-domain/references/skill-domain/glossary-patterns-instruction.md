# Skill Glossary: Patterns: instruction calibration and workflow control

```yaml
glossary:
  patterns:
    - id: control_tuning
      term: Control tuning
      sub_grouping: Instruction calibration
      keywords: [control tuning, instruction freedom, fragility, consistency, over-constrain, rigid]
      definition: |
        Matching instruction freedom to task fragility. High freedom for open-field work where multiple approaches are valid; low freedom for fragile sequences where consistency is critical. Authors reliably over-constrain because rigid feels safer.
      citation: Anthropic best-practices doc

    - id: explain_the_why
      term: Explain-the-why
      sub_grouping: Instruction calibration
      keywords: [explain-the-why, imperatives, reasoning, generalize, unanticipated cases]
      definition: |
        Replacing imperatives ("MUST do X") with reasoning ("do X because Y") so Claude can generalize the rule to unanticipated cases.
      citation: Generative Programmer 14-pattern synthesis

    - id: template_scaffold
      term: Template scaffold
      sub_grouping: Instruction calibration
      keywords: [template scaffold, output skeleton, placeholders, machine-parsed, human-reviewed]
      definition: |
        Embedding an output skeleton with placeholders that Claude fills. Strict ("ALWAYS use this template") for machine-parsed output; flexible ("sensible default; adapt as needed") for human-reviewed work.
      fulfills: [Inference efficiency]
      citation: Anthropic best-practices doc

    - id: in_skill_examples
      term: In-skill examples
      sub_grouping: Instruction calibration
      keywords: [in-skill examples, input output pairs, convey, tone, format, detail level, style]
      definition: |
        Two or three input/output pairs that convey tone, format, and detail level. Templates show the skeleton; examples show populated instances with style.
      citation: Anthropic best-practices doc

    - id: known_gotchas
      term: Known gotchas
      sub_grouping: Instruction calibration
      keywords: [known gotchas, concrete failure modes, real runs, documented, happy path, valuable]
      definition: |
        Concrete failure modes from real runs, documented alongside the happy path. Often the most valuable content in a mature skill.
      citation: Generative Programmer 14-pattern synthesis

    - id: workflow_checklist
      term: Workflow checklist
      sub_grouping: Workflow control
      keywords: [workflow checklist, copyable, tickable, list, pastes, ticks, procedures, steps]
      definition: |
        A copyable, tickable list provided for procedures with more than three steps. The agent pastes the checklist into its response and ticks off items as it works.
      citation: Anthropic best-practices doc

    - id: self_correcting_loop
      term: Self-correcting loop
      sub_grouping: Workflow control
      keywords: [self-correcting loop, output, validate, fix, revalidate, cycle, repeated, validator]
      definition: |
        The output -> validate -> fix -> revalidate cycle, repeated until the validator passes. The validator can be a script or a documented checklist.
      fulfills: [Inference efficiency]
      citation: Anthropic best-practices doc

    - id: plan_validate_execute
      term: Plan-validate-execute
      sub_grouping: Workflow control
      keywords: [plan-validate-execute, three-step, batch, destructive operations, structured artifact, plan, validate, execute]
      definition: |
        A three-step pattern for batch and destructive operations: produce a plan as a structured artifact, validate the plan, then execute against it. Catches errors before side effects rather than after.
      fulfills: [Inference efficiency]
      citation: Anthropic best-practices doc
```
