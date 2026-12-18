# task-kit working sessions: decisions

Part of the [task-kit working sessions implementation plan](../working-sessions-plan.md).

## Decisions

1. **Storage: `<task root>/.sessions/<host id>.yaml`, one file per machine per physical task
   root.** task.yaml is untouched. With `dev/tasks` linked into the tasks repository this lands at
   `<tasks repo>/<project>/.sessions/<host id>.yaml`, so the record travels with the tasks' own
   version control, the one repository every machine running the dashboard shares. `.plugin-data/`
   in the project root is the wrong home: the project repository can differ from the task root's
   (plugins-kit is public and ignores its `dev/tasks` link).
2. **Identity.** Key: `CLAUDE_CODE_SESSION_ID`. Process: `CLAUDE_PID`, accepted only when it names
   a live ancestor of the caller. Process stamp: on macOS and Windows the psutil creation time,
   compared within 1 ms (float round-trip only); on Linux the procfs start ticks (`<pid>/stat`, field 22)
   plus the procfs kernel boot id (`sys/kernel/random/boot_id`), compared exactly. Host id: `short_hostname()` lowercased,
   `-wsl` appended under WSL unless the name already ends in `wsl`, or `sessions.host` when set.
   Machine fingerprint: the first 16 hex digits of SHA-256 over `task-kit-machine-v1:` plus the OS
   machine id (macOS `IOPlatformUUID`, Linux and WSL systemd `machine-id`, Windows `MachineGuid`);
   hashed so no hardware identifier is committed; an unreadable machine id refuses registration.
   `transcript_path` is recorded home-relative (decision 15).
3. **Lifetime (ruling).** A registration starts at `/task work` and ends at `/task hand-off`.
   Harness exit, crash and resume do not end it. Nothing removes a record because its process died.
4. **`task.py work` registers, after its validation gate passes** -- mechanically, because a skill
   step depends on the agent remembering it, and the handshake's broken PID went unnoticed because
   nothing mechanical exercised it. **The hand-off procedure releases** with a skill step,
   `task.py sessions release <ref>`, after self-verify and before the baton: hand-off has no CLI
   verb, and release must be the last state change, after `update` has been re-run until its
   findings are clean.
5. **Takeover at `/task work` on the same machine.** For the same task, a record whose session id
   equals the caller's, or whose process stamp equals the caller's process (a `/clear` whose hook
   did not run), is refreshed in place. A record by another session is kept whether its process is
   running or not: the new registration coexists and the old one is reported
   (`sessions.not_running_takeover_policy` refuses takeover). Another machine's record cannot be
   edited by this machine (one writer per file); `work` reports it. Resolution of Q2.
6. **A session may hold several registrations.** Only hand-off ends one, so `/task work` on a second
   task leaves the first registered and prints `session: this session also holds <id>`.
7. **Session-start refresh: matchers `resume` and `clear`** (one SessionStart hook, `async: true`;
   it writes nothing when this machine holds no matching record).
   - `resume` (hypothesis until U0): the session id is kept and `CLAUDE_PID` changes, so every
     record of this machine carrying that session id gets the resumed process's stamp and
     `transcript_path`, then publishes. If U0 shows the id does not survive a plain resume, the
     `resume` half is dropped and the resumed session's `/task work` takes the record over
     (decision 5).
   - `clear`: the session id changes and the process does not, so every record of this machine
     whose process stamp equals the calling process is re-keyed to the post-clear session id, in one
     locked operation ("Lifecycle", re-key), then publishes. Every
     registration of the session moves, not only the next one `/task work` touches.
8. **Publication runs inside the command that changed the record** (work, release, dismiss, reconcile, the
   session-start hook), bounded, with retry on the push race; pending files publish with the
   next publish from this machine in that repository, from the dashboard, or from
   `task sessions publish`.
9. **Git never publishes work that is not this machine's session records, and never rewrites.**
   Integrate upstream (fast-forward, else merge) only when every local-only commit touches only this
   machine's session files; push only when the net diff from upstream names only those files. No
   force, rebase, reset, stash or branch switch.
10. **Durable roots must be publishable; `tmp` roots are local-only; `sessions.record: false`
    turns recording off** (finding 7).
11. **What ends a record**: release at hand-off; `task sessions release <ref> --all-local`, the
    human's explicit cleanup after an interruption ("that is on the human"); a dismissal
    (decision 16); a machine's own records on tasks that are closed, archived or absent, dropped at
    that machine's next write in that root (no workable task remains to work). Re-check reports and
    never releases; the dashboard has no Release button (release is `task sessions release`).
    Nothing ends a record because its process died. Resolution of Q2.
12. **Holds: ONLY this machine's verified-running record holds a task** in its dashboard. This
    machine's not-running records and every other machine's records are display-only and never
    block. User (Q1, verbatim): "We never prevent an action because of an unverifiable state".
13. **Read verbs never write.** `list`, `show`, `status` and `task sessions` (list) stay read-only
    and offline.
14. **No heartbeat commits**; every display shows the record's age. **Item-level "in flight" is
    unchanged**: the `inflight-evidence` item (deferred by the user in
    dev/tasks/task-kit-extraction) keeps its UX review; this feature supplies the evidence it needs.
    **Codex and other harnesses are out of scope** (`harness: claude-code` leaves room).
15. **`transcript_path`**: from the hook input when a hook writes; from `work`, the single file
    matching `${CLAUDE_CONFIG_DIR:-~/.claude}/projects/*/<session id>.jsonl`. Stored home-relative
    (`~/...`); omitted when not under the home directory, or when zero or several files match (a
    `session:` note says which). The project slug inside it encodes the project directory as Claude
    Code names it; recording it follows the user's request to locate the transcript, and
    `sessions.record: false` remains the opt-out.
16. **A dismissal is authoritative.** The owner drops the dismissed record at its next write even
    if its process looks alive; the dismisser drops its tombstone once the target is gone (kept
    while any session file in the root is unreadable). The dashboard's Dismiss, in task details,
    targets unverified markers, which are tinted with "unverified" in title and aria-label. User
    (verbatim): "The human dismissing is contribution of information" and "6 is just a valid
    information signal as the user has visibility across machines." and "We should be able to
    dismiss fields that  are unverified. Unverified can be shown through a tint or other visual
    differentiation".
17. **No machine-local session index and no publish log.** The git-tracked `.sessions` files are
    the only registration state; only information-free OS locks stay local. User (verbatim): "I am
    not convinced we need anything besides global state tracked into git." Principles:
    docs/reference/distributed-truth.md.
