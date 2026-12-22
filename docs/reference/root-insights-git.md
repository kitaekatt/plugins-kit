# Root CLAUDE.md insights: shared-tree git

```yaml
insights:
  - id: never_unstage_another_sessions_work
    keywords: [git reset, git restore --staged, git rm --cached, unstage, shared index, scope my commit, staged set must be exactly my files, another session, concurrent staging, git commit -- paths, index has no reflog, narrow exception, stale re-add, superseded by HEAD]
    summary: Never unstage a file you did not stage, outside one narrow mechanically-checkable exception. Use `git commit -F <msg> -- <your paths>` to scope a commit without touching a shared index -- the index has no history, so undoing someone's staging destroys the only record of their decision.
    detail: |
      See "Anti-pattern: unstaging another session's work to scope your own commit" in
      the root CLAUDE.md Development Workflow.
      [shared-tree-git-discipline.md](shared-tree-git-discipline.md). Search when you need the worked incident behind this rule.
    origin: "2026-08-08 -- a unreal-kit stub staged as 588,614 deletions was `git restore --staged`-ed to scope an orchestrate commit; it was a deliberate `git rm --cached` paired with a staged .gitignore change, and putting it back required inferring that intent by hand."
    added: "2026-08-08"
  - id: never_create_or_switch_branches
    keywords: [branch, git checkout, git switch, feature branch, create a branch, scope a review, cherry-pick branch, shared working tree, concurrent session, stranded commits, worktree, stay on dev]
    summary: Stay on dev -- never create a branch or move the checked-out branch. The working tree is shared with concurrent agent sessions, so a branch switch silently redirects THEIR commits onto your branch.
    detail: |
      See "Anti-pattern: creating a branch, or switching the one that is checked out" in
      the root CLAUDE.md Development Workflow.
      [shared-tree-git-discipline.md](shared-tree-git-discipline.md). Search when you need the stranded-commits incident behind this rule.
    origin: "2026-08-08 -- a review-bootstrap-cli branch was created off origin/master to scope a code review; a concurrent session then committed twice onto it, stranding both commits on a master-based throwaway branch that git branch --contains showed existed nowhere else."
    added: "2026-08-08"
```
