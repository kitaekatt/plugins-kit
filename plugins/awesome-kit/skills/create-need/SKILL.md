---
name: create-need
description: "Use when the user names a need (a gap in the experience to close in steps), or to change, shrink, sync or retire one. Do NOT use for rules, tasks or features."
argument-hint: "<the need, in the user's words> | feedback <the user's words>"
skill-type: technique-skill
disable-model-invocation: true
---

# create-need

A **need** is a gap in the experience of the people who use the product. It says
what must become true, and leaves the solution open. Needs are data, one YAML
file each, and a script writes the open ones into the instruction files of their
area. So an agent meets a need while it does related work.

- **Achievable and concrete.** You can explain in one sentence when a need is
  met, and this team can get there. An ideal is not a need.
- **By consent.** A need never takes over a task. An agent sees that its own work
  and the need both win, offers to help, and starts after the user's yes.
- **It shrinks.** Each contribution takes out of the file what is now met. When
  nothing is left and the user agrees, the need is retired: its file is deleted.

```yaml
technique_skill:
  _schema_version: "1"
  trigger_model: user-only
  identity: Record satisfiable needs as data and keep them visible in the instruction files where work can close them.
  # Only the user starts this skill (user, 2026-12-24: "The needs skill should be user invocable only").
  # An agent that closes a part of a need edits the YAML and runs the sync command in the head of that file.
  scope:
    covers:
      - turning the user's words, or a problem that is not fully solved, into a need with a finish line
      - keeping the instruction files in step with the needs
      - making a need smaller after a contribution, and retiring it
      - improving this skill from the user's feedback on a need
    excludes:
      - rules, tasks, bugs and feature requests
      - doing the work that closes a need
  techniques:
    - id: create_need
      name: Create a need
      keywords: [need, goal, gap, improve the experience, finish line, propose a need, self-improve]
      goal: One need file that agents meet while they work in its area, so that a session can offer to close it, whole or in parts.
      preconditions:
        - The user started this skill. An agent that sees a gap offers it in one sentence, and the user starts the skill to record it.
      steps:
        - n: 1
          action: |
            Sort the user's words. What must always hold is a rule: write it where the project keeps its
            rules, and report a conflict with an existing rule instead of settling it. A named solution is a
            task: keep it out of the need, write no file for it, and name it in the message to the user as
            separate work. A gap is the need.
            Done when every sentence of the user has one place.
        - n: 2
          action: |
            Look before you write. Read the other needs in docs/needs/ and extend one that covers the same
            gap. Read the rules that govern the area. Find the facts that show the gap today, each with its
            source: a file, a count, a report from a person.
            Done when you can point to the gap in the product, or can say that no one has met it yet.
        - n: 3
          action: |
            Set the finish line. This step is a gate: with no finish line, write no need, and tell the user
            what is missing. First finish the sentence "The need is met when ...". Then write 1 to 5 checks.
            Each check is a yes-or-no observation of what a person can do or feel, and says how to look. The
            team can make it true with what it controls, and it stays true when nobody works on it. Each can
            be closed by itself. Ask "all are yes; what would the user still miss?" and add that. Words with
            no end ("better", "always", "faster") become the point where the user would stop asking.
            Mark what is not in the user's words `(reading)`. Ask the user only when two readings give two
            different needs: one question, with your default.
        - n: 4
          action: |
            Choose where agents meet it: the instruction files that an agent reads before work that can
            close the gap, or widen it. Take the lowest file that covers that work, five files at most, and
            the root file only for a need of the whole product.
            Done when three likely tasks in the area each read one of the files, and an unrelated one does not.
        - n: 5
          action: |
            Write docs/needs/<slug>.yaml in the form of references/need-example.yaml. Then sync:
              "${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${CLAUDE_SKILL_DIR}/scripts/needs.py" sync
            It validates every need, writes the generated blocks, and prints each file that it changed.
            Read one changed block as an agent with a task in that area: does it say when to offer help?
        - n: 6
          action: |
            Land it by the project's rules for documents. Then tell the user in six lines or fewer: the gap,
            when it is met, where agents meet it, and each `(reading)`.
      checklist:
        - "[ ] Rules and tasks in the user's words went to their own place"
        - "[ ] No other need covers this gap"
        - "[ ] The need is met at one concrete point that the team can reach"
        - "[ ] Each check is yes or no, says how to look, and can be closed by itself"
        - "[ ] The user's exact words are in source"
        - "[ ] sync ran, and check passes"
      gotchas:
        - A check that names a solution ("a settings page exists") can be met while the gap stays open. Check what the person can do or feel.
        - A need gives no approval. The project's approvals for a product change still apply. A limit such as "build it when it is needed" goes under limits, with the sign that shows the time has come.
        - "Feedback on a need that would also apply to the next one: correct this skill first, in the repository of its plugin (an update overwrites the installed copy), then the need."
    - id: contribute
      name: Make a need smaller, or retire it
      keywords: [contribute, shrink, satisfied, met, retire, expire, sync, check]
      goal: The files say what is still missing, and nothing else.
      preconditions:
        - The user said yes to the contribution.
      steps:
        - n: 1
          action: |
            In the change that closes a part, take out of the YAML each check that is now met, rewrite a
            check that is partly met to what is left of it, and correct gap, met_when and today. Then sync
            (create_need, step 5). Put what you saw that proves it in the commit message, and tell the user.
        - n: 2
          action: |
            When nothing is left, show the user the evidence and ask if the need is met. Yes: delete the
            file and sync, which removes it from every instruction file. No: write what is still missing as
            a check, in the user's words.
      gotchas:
        - The generated blocks are overwritten by the next sync. Change the YAML.
```

The script: `needs.py sync` writes, `needs.py check` exits 1 when a file is out of
step (use it as a gate), and `needs.py list` prints the open needs, for a session
that looks for one to close. All take `--root <repository>`.
