# Code-review md-domain claim: skill-reference carve-out history

Maintainer record for the code-review skills' md-domain integration
(`plugins/git-kit/skills/git-code-review/references/md-domain-review.md` and
`plugins/p4-kit/skills/p4-code-review/references/md-domain-review.md`,
both rendered by `scripts/gen_code_review_skills.py`). The
shipped reference keeps the rule this history produced -- **never claim a shape
no lane can audit** -- and the skill-reference-skew compatibility tier; this file
keeps why the skill-reference shape was once excluded from the claim.

## Why skill references route to the skill lane

Reproduced 2026-07-28. A changed `plugins/bootstrap/skills/bootstrap/references/engine-internals.md`
was claimed and routed by basename to the project-doc audit lane ("every other .md"), whose
criteria explicitly exclude anything inside a skills tree. It declined the file and returned a
passing verdict -- a fake gate. At the time no audit lane read a skill reference's prose, so the
shape was carved out of the claim entirely and returned to the generic reviewers.

That carve-out was a placeholder for the real fix, and the real fix has shipped: the `audit_skill`
lane owns BOTH of the `skill` artifact's subject shapes -- the SKILL.md contract root AND the
skill's `references/*.md` documents, the latter under skill-standards.md section 10 (inbound anchor
integrity, internal consistency, claim calibration, reader fit, plus the shared ancestor-convention
and back-reference checks). The claim is therefore a single `**/*.md` glob again, and the routing in
"The Workflow calls" (in the shipped reference) sends a claimed `references/*.md` to
`skill-detect.js`, not to the project-doc lane.
