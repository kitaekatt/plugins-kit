# Optional dependency review

How the decision rule in [optional plugin dependencies](optional-plugin-dependencies.md)
applies to the shipped cases, and what a reviewer checks.

## Applying the rule to the shipped cases

| Consumer | Branch | Where the rule holds | Where it does not |
|---|---|---|---|
| git-kit / p4-kit `run_review_lane.py` wrapper (endpoint lane) | REFUSE | Exit 2 with a reason; the review skill's `references/full-review.md` forbids substitution; `## Lane failures` carries the gap into the review; `openai` is pre-flighted by name in `llm_kit.dispatch.review_lane`. `llm_kit` is the pinned `katsoft-llm-kit` package in each kit's venv, so the wrapper diagnoses only absence and names `bootstrap run`; the pin replaces a too-old probe. | The `endpoint-dispatch` extra is not enableable by a consumer, so a transport endpoint is refused rather than provisioned. |
| git-kit / p4-kit (md-domain claim) | DEGRADE | Skill probes for the skill by name, degrades, and notes the degradation in one line of the review. | -- |
| awesome-kit `orchestration_guidance.py` | DEGRADE | `llm_kit` is the pinned `katsoft-llm-kit` package in awesome-kit's venv, so only absence is diagnosed, with `bootstrap run` as the remedy; a member import or discovery call that fails is disclosed with its exception. The config-literal command fallback is disclosed as a note. The notes are rendered into the policy under a `Degraded render.` heading rather than only under `--explain`. | -- |
| workflow-kit `openrouter_run.py` | REQUIRED | `bootstrap.json` declares llm-kit `install: "auto"`; `llm_kit` is the pinned `katsoft-llm-kit` package, so only absence is diagnosed (exit 2 before any model call, remedy `bootstrap run`). For the linked `bootstrap_lib`, the `--events` probe gives absent and too old distinct messages with `claude plugin install` / `update`. | -- |

## Reviewer checklist

For every cross-plugin import a change adds or edits:

An import of a released package (`llm_kit`, `katsoft_contracts`) is pinned in
the consumer's `pyproject.toml` instead of linked: the `shared_lib_imports`,
frontier-probe and too-old items do not apply, and the absent message names
`bootstrap run`.

- [ ] Q1 answered in the change description: REQUIRED, or optional. If
      REQUIRED, the owner is `install: "auto"` in `bootstrap.json` (a
      `plugin.json` dependency may be added but does not replace it) and
      third-party packages are hard dependencies.
- [ ] Q2 answered: REFUSE or DEGRADE, with one sentence on why the artifact
      stays true. "The user asked for it" is not the sentence; the sentence
      says what a reader would wrongly conclude without disclosure.
- [ ] `shared_lib_imports` names the library. For an optional edge,
      `plugin.json` does not name the owner.
- [ ] Third-party packages are declared, and if declared as an extra, the
      extra is enabled somewhere a consumer can reach, or the path is
      reported as unsupported.
- [ ] The import is lazy and guarded with `except ImportError`; calls are
      guarded separately.
- [ ] The probe targets the frontier symbol; the message for a present
      module lacking it says "too old", names the owner version, and gives
      `claude plugin update`; the message for `ModuleNotFoundError` gives
      `claude plugin install`.
- [ ] No message tells a consumer to edit the plugin's own manifest.
- [ ] In DEGRADE, the disclosure line is in the rendered artifact; a test
      asserts it there.
- [ ] In REFUSE, the enclosing artifact names the failed unit and what it
      would have covered; nothing substitutes silently.
- [ ] Tests cover absent AND too-old, as distinct assertions.
