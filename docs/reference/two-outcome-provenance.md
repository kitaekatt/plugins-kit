# Two-outcome rule: provenance of the derived ASK cases

Maintainer note. The shipped rule is in
`plugins/bootstrap/skills/bootstrap/references/remediation-reference.md`
("Two outcomes: auto-fix or ask"). This file records the incidents behind its
two structural ASK cases; consumers of the bootstrap skill do not need it.

## Network + credential classes always ASK

Routing `marketplace`, `plugin` and `git_dep` failures to ASK is why Leon's
SSH-auth marketplace failure must never again arrive as a fix-now directive.

## Scope guard on out-of-`~/.claude` writes

The scope guard on `json`/`ini`/`sync_to_data` fixes whose target is outside
`~/.claude` is the guard against the incident's actual harm -- an unattended
edit to a Perforce-controlled shared file.
