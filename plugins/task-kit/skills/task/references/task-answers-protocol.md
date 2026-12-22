# task-kit answers protocol

## Answers commands

`task-kit answers` computes and serves the answers of the question catalog. It follows the rules of
"Output", "Negotiation and compatibility" and the exit codes in
[task-export-protocol.md](task-export-protocol.md): exactly one JSON document on stdout, human
diagnostics on stderr, `--protocol N` required by every verb except `protocols`, an unsupported protocol
answered with exit 4. These documents
are not covered by `task-export.schema.json`; this section is their contract.

```
task-kit answers protocols --format json
task-kit answers refresh --format json --protocol N [--parent DIR]... [--project DIR]... [--allow CLASSES]
                         [--batch N] [--stop-file PATH] [--deadline-s N]
task-kit answers status  --format json --protocol N [--parent DIR]... [--project DIR]...
task-kit answers prune   --format json --protocol N [--parent DIR]... [--project DIR]...
```

- `--parent` is as for `export tasks`. Tasks are grouped by the git repository that holds the task folder; a
  folder outside git is an `errors[]` entry with code `answers`.
- `--project DIR` (absolute, an existing directory, repeatable; anything else is a `usage` error, exit 2) scopes a
  pass to the task folders of exactly those project checkouts: discovery visits only them, not the children of a
  parent, and finds what `export tasks` finds for them (the `dev/tasks` root, wherever its link resolves; `tmp/`
  tasks are not part of it). A project whose `dev/tasks` is linked into a tasks repository is grouped by that
  repository, so two selected projects that share one tasks repository make one `repositories[]` entry. A folder
  several checkouts reach is owned by the first SELECTED checkout, never dropped because a checkout that is not
  selected would have owned it. Without `--parent`, configured parents are not consulted. With both, the
  selection is their intersection: a project that is not a visible child directory of a `--parent` is left out and
  named in an `errors[]` entry with code `answers`. A selection that reaches no task folders gives an empty
  `repositories[]`.
- `answers protocols` takes `--format json` and nothing else (a `--protocol`, `--parent` or `--project` is a
  `usage` error) and does no discovery. Kind `answers-protocols`, payload `{"protocols": [1], "options": [...]}`:
  `options` lists, as flag names without the leading dashes, the flags the answers verbs accept (`parent`,
  `project`, `allow`, `batch`, `stop-file`, `deadline-s`; a verb takes its own subset, as above). A client tells a
  task-kit with `--project` from one without by running this verb and looking for `project` in `options`. A task-kit
  without the verb answers exit 2: a `usage` error document ("invalid choice") from 0.17.0, an empty stdout from a
  task-kit that predates `answers`. `export protocols` cannot tell these apart, because it answers on every
  task-kit since 0.15.
- `--allow CLASSES` is a comma-separated set of llm-kit cost classes (`local`, `subscription`, `metered`; the
  retired `free`, `usage` and `spend` are refused with a `usage` error naming its replacement class) the pass may use.
  It is the caller's own policy: exactly those classes, nothing added, and llm-kit's consent layer is not read.
  Without it, task-kit opts in to the consent layer with scope `task-kit` (the global policy AND the scope),
  read once, the first time a pass has a model to ask; a disabled `local` class stays disabled, and a malformed
  consent file is a `config_invalid` error naming it. `local` entries are always tried before the others. Do not
  pass `--allow` with a paid class unless the user said so.
- `--batch N` (default 4, at least 1) is the number of TASKS one pass answers per repository, most recently
  modified first (the newest commit touching the task folder outside `answers/`); each kept task has every
  pending question answered.
- `--stop-file PATH`: when the file exists, the pass stops between phases. `--deadline-s N` (at least 0) stops it
  the same way N seconds after it starts. A stop is checked before each phase (prepare, answer, commit) and,
  while answering, before each question; answers already finished are still committed.
- Exit codes: 0 ok (a skipped repository, a refusal and per-task failures are reported in the payload, not as an
  error); 1 `internal`, `discovery_failed` and `config_invalid` (the question catalog, the answers configuration,
  the data directory or this machine's identity cannot be loaded; the message names the file); 2 `usage`; 4
  `protocol_unsupported`.

A pass, per repository: skip it when HEAD is detached or a git operation is in progress; under the repository
lock commit this machine's uncommitted answer files, work out the pending questions, publish when something is
pending or unpublished, and cut the batch; answer without the lock; under the lock revalidate (a task that
changed meanwhile is dropped as superseded), write this machine's answer files, commit exactly them, publish.
The lock is never held across a model call.

`refresh` (kind `answers-pass`), payload:

| Field | Type |
|---|---|
| `allow?` | `{classes: [string], source: "explicit" \| "consent", note: string}`; null when no pass needed a model |
| `stopped?` | `"stop"` or `"deadline"` when a stop request or the deadline ended the run, else null |
| `repositories[]` | one report per repository (below); a stop ends the run after the repository it stopped in |
| `errors[]` | as in the `tasks` payload |

A repository report: `repo` (absolute path), `outcome` (open enum: `completed`, `skipped`, `stopped`,
`refused`), `reason?` (why it was skipped), `stop?`, `stopped_before?` (the phase at which the stop was seen: `prepare`,
`answer` or `commit`; finished answers are still committed whichever it is, and `answer` can also mean the stop
came between questions, so read `phase?` and `commit?` for what ran), `phase?` (the last phase begun), `committed_dirty[]` (answer files committed from an
earlier pass), `pending` (tasks with work), `kept[]` (the batch, project-relative folders), `answered[]`
(`{task, question, entry, tier}`), `dropped[]` (`{task, question, reason}`: superseded or unwritten),
`failed[]` (`{task, question, reason, attempts: [{entry, outcome}]}`), `unattempted[]` (`{task, question}`),
`skipped_tasks[]` (`{task, reason}`: for example uncommitted changes outside `answers/`), `commit?` (sha),
`commit_error?` (written files stay for the next pass), `publish[]` (`{status, message, committed, published,
attempts}` of each publish), `unpublished` (this machine's committed files not yet on the upstream, judged
against the last fetch), `refusal?` (`{state: "absent", message}`: llm-kit cannot answer; nothing
is substituted and the message names the provisioning command), `notes[]`.

`status` (kind `answers-status`) writes nothing, takes no lock and runs git without optional locks. Payload:
`catalog_version`, `questions[]` (ids), `model_answering` (`{available, state: "ok" or "absent",
message?}`), `totals` (`{tasks, applicable, current, pending_tasks, pending_questions, unpublished}`),
`repositories[]` and `errors[]`. A repository entry: `repo`, `skip_reason?` (why a pass would skip it),
`pending_tasks`, `pending_questions`, `own_uncommitted[]`, `unpublished[]`, `notes[]` and `tasks[]`, each
`{task, status, skip?, states: {<question id>: state}, coverage?: {catalog_version, applicable, current},
pending[], notes[]}`.

`prune` (kind `answers-prune`) deletes this machine's answer files of questions the catalog no longer holds
(retired or unknown ids), commits the deletions and publishes them; another machine's file is never touched.
Payload: `repositories[]` of `{repo, outcome, reason?, pruned[], refused: [{path, reason}], commit?,
commit_error?, publish[]}`, and `errors[]`.

Model answering REFUSES when `llm_kit` is not importable. The repository report
carries a refusal naming the provisioning command. Relay it as printed; do not
run it unasked.

## Answer records in the export

Answers (`tasks[].answers`):

- A question is declared data (id, version, the inputs it reads, an answer
  schema, the classifications it applies to); the catalog is the shipped
  questions plus a fleet layer. An answer is current when the fingerprint it
  stored equals the fingerprint of the question definition plus its inputs now.
- `state` is an open enum: `current`, `stale` (an answer exists for older
  inputs), `missing`, `invalid` (answer files exist and none is usable) and
  `not-applicable` (the question does not apply to the task's classification).
  An unusable answer file is also an `errors[]` entry with code `answers`,
  naming the file; it never stops the export.
- `answer` is the chosen answer, an object shaped by the question's answer
  schema, null for `missing`, `invalid` and `not-applicable`. Any machine
  chooses the same one among the records of several machines, using nothing
  machine-local.
- `answerer` is `{kind: "model" | "script", entry?, name?, tier?, effort?,
  attempts: [{entry, outcome}]}`: a model answer names its endpoint entry, cost
  class and effort; a script answer names the script. `tier` is the cost class (`local`,
  `subscription`, `metered`); it holds the value written, and the legacy values `free`, `usage` and `spend`
  are not translated. `as_of` is
  `{task_commit?, code_commit?}`, the commits whose content the answer
  describes. `fingerprint` is the inputs fingerprint a model answer stored,
  null for a script answer.
- A script answer is computed when the export runs and is never stored:
  `activity` reads the clock and the dated entries of the task's `log.md` as it
  is on disk, `task_commits` reads the task folder's git history. The shipped
  script questions are
  `activity` (`days_since`, `last_at`, `last_entry`) and `task_commits`
  (`commits`: `{sha, date, subject}`, newest first, at most 10).
