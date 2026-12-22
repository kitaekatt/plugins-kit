# Task folder hand-off self-verify

## Self-verify (before declaring the folder ready)

Read CLAUDE.md and plan.md as if you were the next agent. Verify:

- Can you identify the current goal without reading anything else?
- Do you know what to do next, concretely?
- Do you know what to say back after reading the docs (the opening-response
  protocol)?
- Are the working directory and any non-obvious operational rules stated?
- **Cold-reader self-containment.** Does anything reference conversation
  context a cold reader cannot resolve? If yes, restate the fact in the
  artifact and drop the conversation pointer.
- **Vocabulary coverage.** If a fresh agent read CLAUDE.md and then opened a
  path in `## Relevant files`, would the path's literal name match the prose
  name? If not, `## Project vocabulary` is missing the decoder.

The baton below belongs to a hand-off turn ONLY -- one the user opened with
`/task hand-off <ref>`, `/restart hand-off [<ref>]`, or a plain-words request
to hand off. The self-verify also runs in a user-requested refresh and before
close (`work-and-hand-off.md`, "bring_current"). Do not start a hand-off, or
offer to, on your own initiative: a stopping point that looks like a session
boundary is not a hand-off, and the user decides when a session ends. In that
turn, end with the `hand-off baton` (defined in the communication framework,
`../../../../awesome-kit/skills/verbose-updates/references/communication-framework.md`,
"hand-off baton"). For a task folder the baton is a two-line
block giving the current working directory and the resume command:

```
CWD: <project root directory>
Continue: /task work <CWD-relative task-folder path>
```

The user copies the `Continue:` line into a new session; `/task work <CWD-relative task-folder path>` works the explicitly named folder and loads its working context (better than a bare
`Read <folder>/CLAUDE.md`, which does neither). The `CWD:` line names the
directory that line is relative to; the task-folder path is CWD-relative, never
absolute, so the baton works across machines.
